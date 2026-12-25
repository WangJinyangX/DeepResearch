"""Read the actual accepted Web image DB without starting a container."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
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
HEALTH_PROBE = '/usr/local/bin/deepresearch-web-health-probe'
PROBE_BUILD_NAME = '/out/deepresearch-web-health-probe'
PROBE_GO_VERSION = 'go1.27.5'
PROBE_GO_SOURCE_SHA256 = '72b8bac669666b1a72706f0703babf8936f316183afd4cdc479adb2a59b34779'
PROBE_SOURCE_NAMES = {'web_health_probe.go', 'web_health_probe_test.go', 'web_health_probe_go_licenses.sha256'}
PROBE_META_NAMES = {'/out/web-health-probe-buildinfo.txt', '/out/web-health-probe-stdlib.txt'}
NOTICE_ROOT = 'deepresearch-web-health-probe'
PROBE_NOTICE_PATH = '/usr/share/licenses/' + NOTICE_ROOT
HEX_SHA = re.compile(r'^[0-9a-f]{64}$')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def capture(args):
    result = subprocess.run(['docker', *args], capture_output=True, timeout=120, check=False)
    if result.returncode:
        raise ValueError('Actual accepted Web image inspection failed; private output withheld')
    return result.stdout


def copied_file(data, filename, max_bytes, *, expected_mode=None):
    require(len(data) <= max_bytes + 64 * 1024, 'Unexpected Docker copy archive size')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        members = archive.getmembers()
        require(len(members) == 1, 'Expected one actual image file')
        entry = members[0]
        path = PurePosixPath(entry.name)
        require(not path.is_absolute() and '..' not in path.parts and path.name == filename
                and entry.isfile() and 0 < entry.size <= max_bytes
                and (expected_mode is None or entry.mode == expected_mode),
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


def strict_sha_lines(raw):
    rows = {}
    require(len(raw) <= 32768, 'Oversized Web probe identity or license manifest')
    for line in raw.decode('ascii').splitlines():
        digest, separator, name = line.partition('  ')
        require(separator and HEX_SHA.fullmatch(digest) and name and name not in rows,
                'Malformed Web probe manifest')
        rows[name] = digest
    return rows


def probe_source_and_notice_hashes(source_dir=None):
    root = source_dir if source_dir is not None else ROOT / 'frontend/docker'
    source = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in PROBE_SOURCE_NAMES}
    notices = strict_sha_lines((root / 'web_health_probe_go_licenses.sha256').read_bytes())
    expected = {'LICENSE', 'PATENTS', 'src/crypto/internal/boring/LICENSE'} | {
        'src/vendor/golang.org/x/' + package + '/' + name
        for package in ('crypto', 'net', 'sys', 'text') for name in ('LICENSE', 'PATENTS')}
    require(set(notices) == expected, 'Actual official Go original-license scope differs')
    return source, notices


def verify_probe_static_elf(data):
    require(64 <= len(data) <= 16 * 1024**2 and data[:6] == b'\x7fELF\x02\x01',
            'Web health probe is not bounded ELF64 little endian')
    kind, machine, version, _, phoff, _, _, ehsize, phsize, phcount, _, _, _ = struct.unpack_from(
        '<HHIQQQIHHHHHH', data, 16)
    require(kind == 2 and machine == 62 and version == 1 and ehsize == 64 and phsize == 56
            and 1 <= phcount <= 128 and phoff >= 64 and phoff + phsize * phcount <= len(data),
            'Web health probe does not have the fixed Linux/amd64 executable ELF header')
    types = {struct.unpack_from('<I', data, phoff + phsize * i)[0] for i in range(phcount)}
    require(1 in types and not {2, 3} & types, 'Web health probe unexpectedly has a dynamic ELF dependency')


def verify_probe_buildinfo(raw):
    require(0 < len(raw) <= 8192, 'Missing complete Web Go build metadata')
    lines = raw.decode('ascii').splitlines()
    require(lines[0] == PROBE_BUILD_NAME + ': ' + PROBE_GO_VERSION,
            'Actual Web probe Go toolchain differs')
    fields = {}
    path_seen = False
    for line in lines[1:]:
        parts = line.split('\t')
        require(len(parts) == 3 and parts[0] == '', 'Unexpected actual Go build metadata')
        if parts[1] == 'path':
            require(not path_seen and parts[2] == 'command-line-arguments', 'Unexpected Go main module')
            path_seen = True
        else:
            require(parts[1] == 'build', 'External Go module in Web probe build metadata')
            key, separator, value = parts[2].partition('=')
            require(separator and key not in fields, 'Duplicate Go build setting')
            fields[key] = value
    expected = {'-buildmode': 'exe', '-compiler': 'gc', '-trimpath': 'true', 'CGO_ENABLED': '0',
                'GOOS': 'linux', 'GOARCH': 'amd64'}
    require(path_seen and all(fields.get(k) == v for k, v in expected.items()),
            'Actual Web probe Go build settings differ')


def verify_probe_stdlib(raw):
    require(0 < len(raw) <= 65536, 'Missing complete Web Go stdlib scope')
    lines = raw.decode('ascii').splitlines()
    require(lines == sorted(lines) and 1 < len(lines) <= 1024, 'Ambiguous Go package dependency list')
    packages = {}
    for line in lines:
        name, separator, standard = line.partition(' ')
        require(separator and re.fullmatch(r'[A-Za-z0-9_./-]+', name)
                and '..' not in PurePosixPath(name).parts and name not in packages
                and standard in ('true', 'false'), 'Invalid Go standard package identity')
        require((name == 'command-line-arguments') == (standard == 'false'),
                'External Go dependency in Web probe source scope')
        if name.startswith('vendor/'):
            require(any(name.startswith('vendor/golang.org/x/' + p + '/')
                        for p in ('crypto', 'net', 'sys', 'text')), 'Unreviewed Go vendor license scope')
        packages[name] = standard
    require({'command-line-arguments', 'runtime', 'net', 'net/http', 'io', 'os'} <= packages.keys(),
            'Incomplete Web probe standard library HTTP scope')
    return len(packages) - 1


def verify_probe_notices(raw, expected):
    require(0 < len(raw) <= 512 * 1024, 'Missing bounded Web Go original-license archive')
    files = {}
    directories = {PurePosixPath(NOTICE_ROOT)}
    for name in expected:
        directories.update((PurePosixPath(NOTICE_ROOT) / name).parents)
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
        for entry in archive:
            path = PurePosixPath(entry.name)
            require(not path.is_absolute() and '..' not in path.parts and path not in seen,
                    'Ambiguous Web Go original-license member')
            seen.add(path)
            if entry.isdir():
                require(path in directories, 'Unexpected Web Go notice directory')
            else:
                name = path.relative_to(NOTICE_ROOT).as_posix() if path.is_relative_to(NOTICE_ROOT) else ''
                require(entry.isfile() and name in expected and 0 < entry.size <= 65536,
                        'Unexpected Web Go notice member')
                files[name] = hashlib.sha256(archive.extractfile(entry).read()).hexdigest()
    require(files == expected, 'Actual Web Go original-license bytes differ or are incomplete')


def verify_probe_materials(binary, identity, buildinfo, stdlib, notice_archive, source_dir=None):
    source, notices = probe_source_and_notice_hashes(source_dir)
    hashes = strict_sha_lines(identity)
    actual = {**source, PROBE_BUILD_NAME: hashlib.sha256(binary).hexdigest(),
              '/out/web-health-probe-buildinfo.txt': hashlib.sha256(buildinfo).hexdigest(),
              '/out/web-health-probe-stdlib.txt': hashlib.sha256(stdlib).hexdigest()}
    require(hashes == actual, 'Actual Web health-probe source/binary/build receipt differs')
    verify_probe_static_elf(binary)
    verify_probe_buildinfo(buildinfo)
    count = verify_probe_stdlib(stdlib)
    verify_probe_notices(notice_archive, notices)
    return {'web_health_probe_sha256': actual[PROBE_BUILD_NAME], 'web_health_probe_bytes': len(binary),
            'web_health_probe_go_version': PROBE_GO_VERSION, 'web_health_probe_stdlib_packages': count,
            'web_health_probe_buildinfo_sha256': actual['/out/web-health-probe-buildinfo.txt'],
            'web_health_probe_stdlib_sha256': actual['/out/web-health-probe-stdlib.txt'],
            'web_health_probe_source_manifest_sha256': hashlib.sha256(identity).hexdigest(),
            'web_health_probe_original_notice_count': len(notices),
            'web_health_probe_official_Go_source_sha256': PROBE_GO_SOURCE_SHA256}


def verify_probe_go_scan(scan):
    results = [r for r in scan.get('Results', []) if r.get('Type') == 'gobinary']
    require(len(results) == 1 and results[0].get('Class') == 'lang-pkgs'
            and results[0].get('Target', '').lstrip('/') == HEALTH_PROBE.lstrip('/'),
            'Actual Web Go scanner target coverage differs')
    packages = results[0].get('Packages')
    require(isinstance(packages, list) and len(packages) == 1 and isinstance(packages[0], dict)
            and packages[0].get('Name') == 'stdlib' and packages[0].get('Version') == 'v' + PROBE_GO_VERSION[2:],
            'Actual Web Go scanner standard-library identity differs')
    return {'web_health_probe_go_scanner_package_count': 1}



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
        repositories = copied_file(run(['cp', identifier + ':/etc/apk/repositories', '-']),
                                   'repositories', 16384)
        signing_key = copied_runtime_keyring(run(['cp', identifier + ':/etc/apk/keys', '-']))
        repository_evidence = verify_runtime_repository(repositories, signing_key)
        binary = copied_file(run(['cp', identifier + ':' + HEALTH_PROBE, '-']),
                             PurePosixPath(HEALTH_PROBE).name, 16 * 1024**2, expected_mode=0o755)
        probe_inputs = [copied_file(run(['cp', identifier + ':/etc/deepresearch/' + name, '-']),
                                   name, 65536) for name in ('web-health-probe-identity.txt',
                                   'web-health-probe-buildinfo.txt', 'web-health-probe-stdlib.txt')]
        probe_evidence = verify_probe_materials(binary, *probe_inputs,
                          run(['cp', identifier + ':' + PROBE_NOTICE_PATH, '-']))
        after, = json.loads(run(['image', 'inspect', image_id]))
        require(after['Id'] == actual['Id'] and after['RootFS'] == actual['RootFS']
                and after['Config'] == actual['Config'], 'Accepted loaded Web image changed while inspecting')
        return {'passed': True, 'accepted_image_id': image_id, 'diff_ids': expected_diff_ids,
                'package_count': len(verified), 'exact_lock_sha256': hashlib.sha256(LOCK.read_bytes()).hexdigest(),
                'installed_db_sha256': hashlib.sha256(database).hexdigest(),
                'os_release_sha256': hashlib.sha256(os_release).hexdigest(),
                **repository_evidence, **probe_evidence, 'container_started': False}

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
    scan_probe = verify_probe_go_scan(report)
    evidence = verify_loaded_web_database(row['Id'], row['RootFS']['Layers'], run=run)
    after, = json.loads(run(['image', 'inspect', image_tag]))
    require(all(after[k] == row[k] for k in ('Id', 'RootFS', 'Config')),
            'Standard Web image changed during exact installed package verification')
    require(count == evidence['package_count'] == 29, 'Actual Web scanner/database package scope differs')
    return {**evidence, **scan_probe, 'raw_scan_sha256': hashlib.sha256(raw).hexdigest(),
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
