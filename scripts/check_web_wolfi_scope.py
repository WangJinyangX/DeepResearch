"""Read the actual accepted Web image DB without starting a container."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frontend.docker.wolfi_build import (  # noqa: E402
    KEY_NAME, LOCK, exact_lock, verify_installed, verify_package_scan, verify_runtime_repository,
)
from scripts.check_image_secrets import assess  # noqa: E402

IMAGE_ID = re.compile(r'^sha256:[0-9a-f]{64}$')
AUDIT_LABEL = 'org.deepresearch.web-package-audit-id'
CONTAINER_ID = re.compile(r'^[0-9a-f]{64}$')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def capture(args):
    result = subprocess.run(['docker', *args], capture_output=True, timeout=120, check=False)
    if result.returncode:
        raise ValueError('Actual accepted Web image inspection failed; private output withheld')
    return result.stdout


def copied_file(data, filename, max_bytes):
    require(len(data) <= max_bytes + 64 * 1024, 'Unexpected Docker copy archive size')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        members = archive.getmembers()
        require(len(members) == 1, 'Expected one actual image file')
        entry = members[0]
        path = PurePosixPath(entry.name)
        require(not path.is_absolute() and '..' not in path.parts and path.name == filename
                and entry.isfile() and 0 < entry.size <= max_bytes,
                'Actual image copy did not produce the expected regular file')
        return archive.extractfile(entry).read()


def copied_runtime_keyring(data):
    require(len(data) <= 16384 + 64 * 1024, 'Unexpected Docker keyring archive size')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        members = archive.getmembers()
        expected_key = PurePosixPath('keys') / KEY_NAME
        by_path = {PurePosixPath(entry.name): entry for entry in members}
        require(len(members) == len(by_path) == 2
                and set(by_path) == {PurePosixPath('keys'), expected_key},
                'Actual image keyring has unexpected or duplicate entries')
        directory = by_path[PurePosixPath('keys')]
        key = by_path[expected_key]
        require(directory.isdir() and key.isfile() and 0 < key.size <= 16384,
                'Actual image keyring is not the exact directory and regular signing key')
        return archive.extractfile(key).read()


def owned_container(reference, image_id, name, owner, run):
    rows = json.loads(run(['inspect', '--type', 'container', reference]))
    require(isinstance(rows, list) and len(rows) == 1, 'Exact Web audit-container identity is missing')
    row = rows[0]
    require(isinstance(row.get('Id'), str) and CONTAINER_ID.fullmatch(row['Id'])
            and row.get('Image') == image_id and row.get('Name') == '/' + name
            and row.get('Config', {}).get('Labels', {}).get(AUDIT_LABEL) == owner
            and row.get('State', {}).get('Status') == 'created'
            and row.get('State', {}).get('Running') is False
            and row.get('HostConfig', {}).get('NetworkMode') == 'none',
            'Web audit container is not uniquely owned, stopped, and network-isolated')
    return row


@contextmanager
def temporary_web_container(image_id, run):
    owner = uuid.uuid4().hex
    name = 'dr-web-package-audit-' + owner
    try:
        identifier = run(['create', '--name', name, '--label', AUDIT_LABEL + '=' + owner,
                          '--network', 'none', '--entrypoint', '/usr/bin/busybox',
                          image_id, 'true']).decode().strip()
        require(CONTAINER_ID.fullmatch(identifier), 'Could not identify isolated created Web container')
        container = owned_container(name, image_id, name, owner, run)
        require(container['Id'] == identifier, 'Web audit create acknowledgement differs')
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as create_error:
        # Never remove a container merely because a create failed. Match this
        # specific random owner, name, immutable image, stopped state and network.
        try:
            owned = owned_container(name, image_id, name, owner, run)
            require(run(['rm', owned['Id']]).decode().strip() == owned['Id'],
                    'Isolated Web audit cleanup not confirmed')
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as cleanup_error:
            raise ValueError('Web audit creation failed and owned cleanup could not be confirmed') from cleanup_error
        raise ValueError('Web audit creation failed; exact owned container removed') from create_error
    try:
        yield container
    finally:
        check = owned_container(identifier, image_id, name, owner, run)
        require(check['Id'] == identifier, 'Web audit cleanup identity differs')
        require(run(['rm', identifier]).decode().strip() == identifier, 'Isolated inspection container cleanup not confirmed')


def verify_loaded_web_database(image_id, expected_diff_ids, *, run=capture):
    """The caller retains exact archive identity, fresh unfiltered Trivy and release gates."""
    require(IMAGE_ID.fullmatch(image_id) and expected_diff_ids and
            all(IMAGE_ID.fullmatch(value) for value in expected_diff_ids), 'Invalid accepted image identity')
    actual, = json.loads(run(['image', 'inspect', image_id]))
    require(actual['Id'] == image_id and actual['Os'] == 'linux' and actual['Architecture'] == 'amd64'
            and actual['RootFS']['Layers'] == expected_diff_ids and not actual['Config'].get('Volumes'),
            'Loaded Web differs from accepted archive identity or declares unexpected volumes')
    with temporary_web_container(image_id, run) as container:
        identifier = container['Id']
        require(not container.get('Mounts'), 'Unexpected mounts in isolated created Web container')
        database = copied_file(run(['cp', '-L', identifier + ':/lib/apk/db/installed', '-']),
                               'installed', 16 * 1024 * 1024)
        os_release = copied_file(run(['cp', '-L', identifier + ':/etc/os-release', '-']),
                                 'os-release', 16384)
        fields = dict(line.split('=', 1) for line in os_release.decode().splitlines()
                      if '=' in line and not line.startswith('#'))
        require(fields.get('ID', '').strip('"') == 'wolfi', 'Actual Web OS identity is not Wolfi')
        verified = verify_installed(database, exact_lock())
        repositories = copied_file(run(['cp', '-L', identifier + ':/etc/apk/repositories', '-']),
                                   'repositories', 16384)
        signing_key = copied_runtime_keyring(run(['cp', identifier + ':/etc/apk/keys', '-']))
        repository_evidence = verify_runtime_repository(repositories, signing_key)
        after, = json.loads(run(['image', 'inspect', image_id]))
        require(after['Id'] == actual['Id'] and after['RootFS'] == actual['RootFS']
                and after['Config'] == actual['Config'], 'Accepted loaded Web image changed while inspecting')
        return {'passed': True, 'accepted_image_id': image_id, 'diff_ids': expected_diff_ids,
                'package_count': len(verified), 'exact_lock_sha256': hashlib.sha256(LOCK.read_bytes()).hexdigest(),
                'installed_db_sha256': hashlib.sha256(database).hexdigest(),
                'os_release_sha256': hashlib.sha256(os_release).hexdigest(),
                **repository_evidence, 'container_started': False}

def verify_standard_web_scope(raw, image_tag, *, run=capture):
    require(image_tag == 'deepresearch-scan-web:ci', 'Unexpected standard Web CI image reference')
    require(isinstance(raw, bytes) and 0 < len(raw) <= 64 * 1024**2, 'Incomplete or oversized actual Web scan')
    report = json.loads(raw)
    require(assess(report)['passed'], 'Actual Web raw scan contains a secret or invalid result')
    for result in report['Results']:
        findings = result.get('Vulnerabilities', [])
        require(isinstance(findings, list) and not findings, 'Original all-severity Web scan is not zero-finding')
    row, = json.loads(run(['image', 'inspect', image_tag]))
    meta = report['Metadata']
    require(row.get('Os') == 'linux' and row.get('Architecture') == 'amd64'
            and meta.get('ImageID') == row.get('Id')
            and meta.get('DiffIDs') == row['RootFS']['Layers']
            and meta.get('ImageConfig', {}).get('os') == 'linux'
            and meta.get('ImageConfig', {}).get('architecture') == 'amd64'
            and isinstance(report.get('ReportID'), str) and report['ReportID'],
            'Actual full Web scan does not match the standard built image identity')
    count = len(verify_package_scan(report, exact_lock()))
    evidence = verify_loaded_web_database(row['Id'], row['RootFS']['Layers'], run=run)
    after, = json.loads(run(['image', 'inspect', image_tag]))
    require(all(after[k] == row[k] for k in ('Id', 'RootFS', 'Config')),
            'Standard Web image changed during exact installed package verification')
    require(count == evidence['package_count'] == 29, 'Actual Web scanner/database package scope differs')
    return {**evidence, 'raw_scan_sha256': hashlib.sha256(raw).hexdigest(),
            'scanner_package_count': count, 'raw_report_modified': False, 'raw_findings': 0,
            'unresolved_secret_count': 0, 'risk_acceptance': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        require(args.report.is_file() and not args.report.is_symlink()
                and 0 < args.report.stat().st_size <= 64*1024**2, 'Missing exact actual raw Web report')
        result = verify_standard_web_scope(args.report.read_bytes(), args.image)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        result = {'passed': False, 'error_type': type(error).__name__}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
