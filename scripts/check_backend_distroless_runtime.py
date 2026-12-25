"""Verify the current exact official Distroless Backend and unmodified native/full scans.

The historical Alpine/BusyBox checks remain separately intact for their actual source/image.
A new official base is not an exception to the original complete zero-finding runtime gate.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
from threading import Event, Timer
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import check_native_jvm as native  # noqa: E402
from scripts.go_native_database_transport_20261112 import prepare_database  # noqa: E402

PROFILE = ROOT / 'deployment/security/backend-distroless-runtime-20261226.json'
REPOSITORY = 'gcr.io/distroless/java21-debian13'
CERT_ID = 'keyless@distroless.iam.gserviceaccount.com'
CERT_ISSUER = 'https://accounts.google.com'


def require(value, message):
    if not value:
        raise ValueError(message)


def verify_official_identity(profile):
    require(profile.get('schema') == 'deepresearch-backend-distroless-debian13-exact-runtime-v1'
            and profile.get('risk_acceptance') is False and profile.get('raw_report_modified') is False
            and profile.get('public_official_base_repository') == REPOSITORY,
            'Unexpected current Backend source profile')
    # A private draft or source metadata without a real keyless verification receipt cannot pass.
    require(profile.get('official_signature_verified') is True
            and profile.get('official_signature_receipt_path') == 'deployment/security/backend-distroless-official-signature-receipt.json',
            'Official Distroless signature verification has not been established')
    receipt_path = ROOT / profile['official_signature_receipt_path']
    require(receipt_path.is_file() and native.digest(receipt_path) == profile['official_signature_receipt_sha256'],
            'Pinned actual official signature receipt differs')
    receipt = json.loads(receipt_path.read_bytes())
    require(receipt.get('schema') == 'deepresearch-official-distroless-signature-identity-v1'
            and receipt.get('reference') == REPOSITORY and receipt.get('index_sha256') == profile['index_sha256']
            and receipt.get('amd64_manifest_sha256') == profile['amd64_manifest_sha256']
            and receipt.get('amd64_config_sha256') == profile['amd64_config_sha256']
            and receipt.get('spdx_payload_sha256') == profile['spdx_payload_sha256']
            and receipt.get('verified_cert_identity') == CERT_ID and receipt.get('verified_cert_issuer') == CERT_ISSUER
            and receipt.get('cosign_version') == 'v3.1.7'
            and receipt.get('cosign_installer_commit') == '881c63bd87e38389154debd8331404ce7ca8a3ab'
            and receipt.get('cosign_executable_sha256') == '51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe'
            and receipt.get('cosign_executable_bytes') == 147611357
            and receipt.get('attestation_cosign_version') == 'v2.6.6'
            and receipt.get('attestation_cosign_release_commit') == '75f97a8b8b2e018b75b53bf7ecfa1afce63a0213'
            and receipt.get('attestation_cosign_executable_sha256') == '5fa3aa8eb78b8bdb29f129ee080a7581b411fa2240e270174f8b0ce18ef78905'
            and receipt.get('attestation_cosign_executable_bytes') == 136565882
            and receipt.get('attestation_predicate_uri') == 'https://spdx.dev/Document'
            and receipt.get('independent_exact_signed_payload_validation') is True
            and isinstance(receipt.get('control_commit'), str) and re.fullmatch(r'[0-9a-f]{40}', receipt['control_commit'])
            and receipt.get('control_commit') == profile.get('official_signature_control_commit')
            and isinstance(receipt.get('run_id'), str) and re.fullmatch(r'[0-9]{1,20}', receipt['run_id'])
            and receipt.get('run_id') == profile.get('official_signature_run_id')
            and receipt.get('corresponding_source_legal_approval') is False
            and type(receipt.get('verified_image_claims')) is int and receipt['verified_image_claims'] > 0
            and type(receipt.get('verified_exact_spdx_attestations')) is int and receipt['verified_exact_spdx_attestations'] > 0
            and receipt.get('signature_and_exact_metadata_verified') is True
            and receipt.get('production_runtime_built') is False and receipt.get('release_approval') is False,
            'Official signature verification receipt identity differs')
    config_path = ROOT / 'deployment/security/backend-distroless-official-amd64-config.json'
    require(profile.get('official_amd64_config_path') == config_path.relative_to(ROOT).as_posix()
            and native.digest(config_path) == profile['amd64_config_sha256'], 'Official signed child config bytes differ')
    config = json.loads(config_path.read_bytes())
    require(config.get('architecture') == 'amd64' and config.get('os') == 'linux'
            and config.get('rootfs', {}).get('diff_ids') == profile['base_diff_ids']
            and config.get('config', {}).get('Env') == profile['base_environment'],
            'Current profile base layers/environment do not match the signed official config bytes')
    return native.digest(receipt_path)


def verify_base_config(inspection, profile):
    config = inspection['Config']
    layers = inspection['RootFS']['Layers']
    expected = profile['base_diff_ids']
    require(inspection.get('Architecture') == 'amd64' and inspection.get('Os') == 'linux'
            and isinstance(layers, list) and len(expected) == 34 and len(layers) > len(expected)
            and layers[:len(expected)] == expected,
            'Backend image does not retain the exact verified official base layers')
    require(config.get('User') == profile['current_user'] and config.get('Entrypoint') == profile['current_entrypoint']
            and config.get('WorkingDir') == profile['current_working_dir'] and config.get('Env') == profile['base_environment'],
            'Actual Backend image configuration differs from its reviewed profile')
    return {'official_base_layer_count': len(expected), 'actual_application_layer_count': len(layers)-len(expected),
            'base_layer_prefix_exact': True, 'ordered_actual_diff_ids': layers}


def one_payload(archive_bytes, basename):
    require(0 < len(archive_bytes) <= 8*1024**2, 'Unexpected exact base file archive size')
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode='r:*') as archive:
        rows = archive.getmembers()
        require(len(rows) == 1 and rows[0].name.removeprefix('./') == basename, 'Unexpected exact base file archive member')
        member = rows[0]
        if member.issym():
            return {'type': 'symlink', 'target': member.linkname}
        require(member.isfile() and member.size <= 4*1024**2, 'Unexpected base payload file type or size')
        raw = archive.extractfile(member).read()
        require(len(raw) == member.size, 'Truncated base payload')
        return {'type': 'file', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def verify_base_files(container, profile):
    actual = {}
    for path, expected in profile['actual_selected_base_files'].items():
        raw = native.run(['docker', 'cp', container + ':' + path, '-'])
        payload = one_payload(raw, PurePosixPath(path).name)
        require(payload == expected, 'Reviewed official base payload differs: ' + path)
        actual[path] = payload
    status = native.run(['docker', 'cp', container + ':/var/lib/dpkg/status.d/.', '-'])
    require(0 < len(status) <= 4*1024**2, 'Actual Debian package status archive missing or oversized')
    pkgdb = native.verify_jre_tar(io.BytesIO(status), profile['actual_base_dpkg_status_files'])
    return {'selected_base_files': actual, 'actual_package_status_exact': pkgdb, 'expected_package_count': len(profile['actual_base_dpkg_packages'])}


def verify_full_inventory(sbom, report, profile):
    native.validate_full_inventory(sbom, profile)
    deb = sorted((row['name'], row['version'], row['metadata']['architecture'])
                 for row in sbom['artifacts'] if row.get('type') == 'deb')
    expected = sorted(tuple(row) for row in profile['actual_base_dpkg_packages'])
    require(len(expected) == 25 and deb == expected, 'Complete actual Debian package identity differs from exact official base')
    removed = {'/bin/sh','/usr/bin/sh','/bin/busybox','/usr/bin/busybox','/usr/bin/apk','/sbin/apk',
               '/usr/bin/dpkg','/usr/bin/openssl','/usr/bin/ssl_client'}
    require(isinstance(sbom.get('files'), list) and sbom['files'], 'Complete actual native file inventory is missing')
    for row in sbom['files']:
        path = row['location']['path']
        name = PurePosixPath(path).name
        imports = (row.get('executable') or {}).get('importedLibraries', [])
        require(path not in removed and name not in {'libcrypto.so', 'libssl.so'} and not name.startswith(('libcrypto.so.', 'libssl.so.'))
                and not any(lib in {'libcrypto.so', 'libssl.so'} or lib.startswith(('libcrypto.so.', 'libssl.so.')) for lib in imports),
                'Backend still contains an unexpected shell/package tool or native TLS component')
    # Exact replacement does not adjudicate, ignore or permit any new raw scanner finding.
    require(report.get('matches') == [] and not report.get('ignoredMatches'),
            'Backend complete Grype scan contains a finding at an original required severity')
    return {'raw_findings': 0, 'verified_fixed': 0, 'unresolved': 0, 'risk_acceptance': False,
            'complete_package_identity_exact': True, 'actual_debian_package_count': len(deb)}


def verify_jre_copy(container, path, expected):
    require(path == '/usr/lib/jvm/temurin-21-jre-amd64', 'Unexpected current JRE path')
    with subprocess.Popen(['docker', 'cp', container + ':' + path + '/.', '-'],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as stream:
        timed_out = Event()

        def stop_copy():
            if stream.poll() is None:
                timed_out.set()
                try:
                    stream.kill()
                except ProcessLookupError:
                    pass

        watchdog = Timer(120, stop_copy)
        watchdog.daemon = True
        watchdog.start()
        try:
            result = native.verify_jre_tar(stream.stdout, expected)
            trailing = 0
            while chunk := stream.stdout.read(65536):
                trailing += len(chunk)
                require(trailing <= 1024**2, 'Exact JRE archive trailing data exceeds its bound')
            require(stream.wait(timeout=5) == 0, 'Backend exact JRE export failed')
            return result
        finally:
            watchdog.cancel()
            stream.stdout.close()
            if stream.poll() is None:
                stream.kill()
                stream.wait(timeout=5)
            if timed_out.is_set():
                raise ValueError('Backend exact JRE copy exceeded its whole-operation timeout')


AUDIT_LABEL = 'org.deepresearch.backend-runtime-audit-id'


def owned_audit_container(reference, name, owner, image):
    rows = json.loads(native.run(['docker', 'inspect', '--type', 'container', reference], timeout=30))
    require(isinstance(rows, list) and len(rows) == 1, 'Exact audit container inspection is incomplete')
    row = rows[0]
    require(isinstance(row.get('Id'), str) and re.fullmatch(r'[0-9a-f]{64}', row['Id'])
            and row.get('Name') == '/' + name and row.get('Image') == image
            and row.get('Config', {}).get('Labels', {}).get(AUDIT_LABEL) == owner
            and row.get('State', {}).get('Running') is False
            and row.get('HostConfig', {}).get('NetworkMode') == 'none',
            'Audit container is not the exact owned stopped container')
    return row['Id']


@contextmanager
def temporary_backend_container(image):
    require(isinstance(image, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', image),
            'Audit requires the immutable inspected Backend image identity')
    owner = uuid.uuid4().hex
    name = 'dr-backend-distroless-runtime-audit-' + owner
    try:
        raw = native.run(['docker', 'create', '--name', name, '--label', AUDIT_LABEL + '=' + owner,
                          '--network', 'none', '--entrypoint', '/usr/bin/java', image], timeout=30)
        container = raw.decode('ascii').strip()
        require(re.fullmatch(r'[0-9a-f]{64}', container), 'Backend audit create acknowledgement is invalid')
        require(owned_audit_container(name, name, owner, image) == container,
                'Backend audit create acknowledgement does not match its owned identity')
    except (OSError, ValueError, subprocess.SubprocessError) as create_error:
        # A failed or malformed create acknowledgement may still have produced a
        # stopped container. Only the unique own label/name/image may be removed.
        # Missing or unverified identity is still a failed gate, never global cleanup.
        try:
            own = owned_audit_container(name, name, owner, image)
            native.run(['docker', 'rm', own], timeout=30)
        except (OSError, ValueError, subprocess.SubprocessError) as cleanup_error:
            raise ValueError('Backend audit creation failed and owned cleanup could not be confirmed') from cleanup_error
        raise ValueError('Backend audit creation failed; exact owned container was removed') from create_error
    try:
        yield container
    finally:
        require(owned_audit_container(container, name, owner, image) == container,
                'Backend audit cleanup identity differs')
        native.run(['docker', 'rm', container], timeout=30)


def check(args):
    args.output_dir.mkdir(parents=True, exist_ok=False)
    profile = json.loads(PROFILE.read_bytes())
    signature = verify_official_identity(profile)
    lock = json.loads(native.LOCK.read_bytes())
    manifest = ROOT / profile['file_manifest']
    require(native.digest(manifest) == profile['file_manifest_sha256'], 'Reviewed exact official JRE manifest differs')
    syft, grype = (native.executable(tool, lock, args.tool_dir, args.tool_dir) for tool in ('syft', 'grype'))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('SYFT_', 'GRYPE_'))}
    database = {}
    prepared = prepare_database(grype, lock['database'], args.db_cache, args.output_dir, env, database,
                                archive_transport=args.database_archive)
    syft_config, grype_config = (args.output_dir / name for name in ('syft-config.json', 'grype-config.json'))
    syft_config.write_bytes(b'{"exclude":[],"check-for-app-update":false}\n')
    grype_config.write_bytes(b'{"ignore":[],"only-fixed":false,"only-notfixed":false,"check-for-app-update":false}\n')
    inspection, = json.loads(native.run(['docker', 'image', 'inspect', args.image]))
    image = inspection['Id']
    base = verify_base_config(inspection, profile)
    result = {'actual_image_id': image, 'database': database, 'raw_report_modified': False,
              'official_signature_receipt_sha256': signature, 'current_profile_sha256': native.digest(PROFILE),
              'official_base': base, 'complete_legal_corresponding_sources_requires_separate_release_review': True}
    with temporary_backend_container(image) as container:
        result['actual_JRE_bytes'] = verify_jre_copy(container, profile['jre_path'], json.loads(manifest.read_bytes())['entries'])
        result['actual_base_files'] = verify_base_files(container, profile)
        for mode in ('native','full'):
            sbom_path = args.output_dir / (mode + '-syft.json')
            report_path = args.output_dir / (mode + '-grype.json')
            scan = [syft, '--config', syft_config, 'scan', 'docker:' + image, '-o', 'syft-json=' + str(sbom_path), '--quiet']
            if mode == 'native':
                scan += ['--override-default-catalogers', 'java-jvm-cataloger']
            native.run(scan, env=prepared.env)
            sbom = json.loads(sbom_path.read_bytes())
            native.validate_source(sbom, inspection)
            native.run([grype, '--config', grype_config, 'sbom:' + str(sbom_path), '-o', 'json', '--file', report_path, '--quiet'], env=prepared.env)
            prepared.assert_unchanged('after-' + mode + '-scan')
            report = json.loads(report_path.read_bytes())
            result[mode] = {'raw_counts': native.validate_scan(report, sbom), 'report_sha256': native.digest(report_path)}
            if mode == 'native':
                result['JVM'] = native.validate_jvm(sbom, profile, profile['expected_jvm'])
            else:
                result['runtime'] = verify_full_inventory(sbom, report, profile)
        after, = json.loads(native.run(['docker', 'image', 'inspect', args.image]))
        require(all(after[k] == inspection[k] for k in ('Id','RootFS','Config')), 'Backend image changed during native/full verification')
    return {**result, 'passed': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--tool-dir', type=Path, default=ROOT / '.cache/native-jvm/tools')
    parser.add_argument('--db-cache', type=Path, default=ROOT / '.cache/native-jvm/grype-db')
    parser.add_argument('--database-archive', type=Path)
    args = parser.parse_args()
    try:
        result = check(args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        result = {'passed': False, 'error_type': type(error).__name__}
        if isinstance(error, ValueError):
            result['error'] = str(error)
    (args.output_dir / 'summary.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k,v in result.items() if k != 'database'}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
