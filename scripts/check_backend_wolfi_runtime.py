"""Verify the signed Wolfi runtime, actual JRE, Trivy report and both native inventories."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
from threading import Event, Timer
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frontend.docker import wolfi_build as common  # noqa: E402
from scripts import check_agent_full_scope, check_native_jvm as native  # noqa: E402
from scripts.check_image_secrets import assess  # noqa: E402
from scripts.check_web_wolfi_scope import copied_runtime_keyring  # noqa: E402
from scripts.go_native_database_transport_20261112 import prepare_database  # noqa: E402
from scripts.verify_runtime_source import (  # noqa: E402
    BACKEND_RUNTIME_INPUTS as SOURCE_PATHS, backend_file, compare, copy_one_file, parse_manifest,
)

PROFILE = ROOT / 'deployment/security/backend-wolfi-runtime.json'
AUDIT_LABEL = 'org.deepresearch.backend-wolfi-candidate-audit'
IMAGE_ID = re.compile(r'^sha256:[0-9a-f]{64}$')
CID = re.compile(r'^[0-9a-f]{64}$')
require = common.require

# Diagnostic-only enum and public, fixed categories. Never output arbitrary exception text or scan rows.
DIAGNOSTIC_STAGES = {
    'profile', 'image-identity', 'raw-input', 'raw-structure', 'raw-image', 'raw-zero',
    'raw-os', 'raw-java', 'owned-container', 'installed-db', 'repo-keyring', 'runtime-source',
    'app-source', 'java-probe', 'jre', 'trust', 'jar', 'build-provenance', 'owned-cleanup',
    'native-tools', 'native-db', 'native-syft', 'native-grype', 'native-report',
    'native-identity', 'full-syft', 'full-grype', 'full-report', 'full-identity', 'final-image'
}
DIAGNOSTIC_CATEGORIES = {
    'Actual unfiltered Backend report is not the inspected immutable image': 'raw-image-identity',
    'Mandatory complete Backend raw finding gate failed': 'raw-zero-gate',
    'Scanned package inventory differs from exact frozen package set': 'raw-os-inventory',
    'Full Wolfi package scanner inventory is incomplete': 'raw-os-missing',
    'Backend raw Java package coverage differs from unchanged application baseline': 'raw-java-inventory',
    'Actual Backend runtime source inputs differ from this exact checkout': 'runtime-source-identity',
    'Actual original Backend Java build source set differs': 'app-source-identity',
    'Actual original HealthProbe class bytes differ': 'java-probe-identity',
    'Actual JRE byte/mode/link set differs from authenticated official package': 'jre-file-identity',
    'Unexpected JRE archive member type': 'jre-entry-type',
    'Actual Java trust file differs from its authenticated package': 'trust-identity',
    'Actual candidate image package/build provenance differs': 'build-provenance',
    'Actual complete candidate native/full Grype finding gate failed': 'native-raw-zero-gate',
    'Actual Grype report DB identity differs from original validated database status': 'native-db-identity',
    'Full installed APK identity differs from lock': 'apk-db-identity',
    'Full ELF origin identity differs from signed files': 'elf-origin-identity',
    'Unexpected full inventory source': 'unrecognized-cataloger',
    'ELF ownership differs from installed DB': 'elf-file-owner',
    'ELF bytes differ from signed package': 'elf-file-content',
    'ELF file coverage differs from signed package': 'elf-file-paths',
    'Candidate image changed': 'final-image-identity',
    'Full inventory package/version is unknown': 'full-inventory-unknown-identity',
    'Full JVM/image inventory coverage is below its reviewed package baseline': 'full-inventory-below-minimum',
    'Full scanner cataloged JVM identity differs from the exact native scanner': 'full-native-jvm-identity',
    'Complete actual same-source Java coverage fell below the previous observed inventory': 'full-previous-java-coverage',
}


def diagnostic_mark(info, stage):
    if info is not None:
        require(stage in DIAGNOSTIC_STAGES, 'Unknown fixed diagnostic stage')
        info['stage'] = stage


def bounded_failure_diagnostic(error, info):
    stage = info.get('stage')
    category = DIAGNOSTIC_CATEGORIES.get(str(error), 'other-ordinary-validation-error')
    result = {'failed_stage': stage if stage in DIAGNOSTIC_STAGES else 'unknown',
              'failure_category': category}
    for key in ('raw_actual_OS_package_count', 'raw_actual_Java_package_count'):
        value = info.get(key)
        if type(value) is int and 0 <= value <= 100000:
            result[key] = value
    for key in ('actual_full_inventory_counts', 'actual_native_metadata_booleans'):
        if key in info:
            result[key] = info[key]  # Constructed exclusively by fixed bounded diagnostics below.
    value = info.get('actual_native_exact_metadata_passed')
    if type(value) is bool:
        result['actual_native_exact_metadata_passed'] = value
    return result



def exact_profile():
    data = json.loads(PROFILE.read_bytes())
    require(data['schema'] == 'deepresearch-backend-wolfi-runtime-v1'
            # Syft 1.58 records the resolved cacerts target. Both the link and target bytes are checked below.
            and data['verified_native_identity_sha256'] == '95dff1f7abff68fd01e88d3e12b552c47506afb6e95a11d21f275be17beecc97',
            'Unrecognized Backend JVM identity')
    lock_path = ROOT / data['apk_lock_path']
    manifest_path = ROOT / data['jre_manifest_path']
    require(native.digest(lock_path) == data['apk_lock_sha256']
            and native.digest(manifest_path) == data['jre_manifest_sha256'],
            'Exact authenticated Backend input profile bytes changed')
    rows = json.loads(lock_path.read_bytes())
    lock = {row['P']: row for row in rows}
    require(len(rows) == len(lock) == data['package_count'] == 35, 'Unexpected Backend APK lock coverage')
    manifest = json.loads(manifest_path.read_bytes())
    require(manifest['canonical_jre_path'] == data['jre_path']
            and len(manifest['entries']) == manifest['verified_entries'] == 249,
            'Actual signed-package JRE manifest identity changed')
    require(common.digest(json.dumps(data['elf_files'], sort_keys=True).encode())
            == '5e5242818b45e654f283c76fa0d9af20f02d1d3e81853063029a093cd56611f2',
            'Signed ELF file inventory changed')
    return data, lock, manifest


def check_raw(report, inspection, lock, profile, diagnostic=None, *, report_id):
    diagnostic_mark(diagnostic, 'raw-structure')
    require(assess(report)['passed'], 'Complete actual Backend raw scan secrets or structure failed')
    diagnostic_mark(diagnostic, 'raw-image')
    meta = report['Metadata']
    require(meta.get('ImageID') == report_id and meta.get('DiffIDs') == inspection['RootFS']['Layers']
            and meta.get('ImageConfig', {}).get('os') == 'linux'
            and meta.get('ImageConfig', {}).get('architecture') == 'amd64',
            'Actual unfiltered Backend report is not the inspected immutable image')
    diagnostic_mark(diagnostic, 'raw-zero')
    for result in report['Results']:
        findings = result.get('Vulnerabilities', [])
        require(isinstance(findings, list) and not findings, 'Mandatory complete Backend raw finding gate failed')
    diagnostic_mark(diagnostic, 'raw-os')
    actual_os_count = len(common.verify_package_scan(report, lock))
    if diagnostic is not None:
        diagnostic['raw_actual_OS_package_count'] = actual_os_count
    diagnostic_mark(diagnostic, 'raw-java')
    jars = [package for result in report['Results'] if result.get('Type') == 'jar'
            for package in result.get('Packages', [])]
    if diagnostic is not None:
        diagnostic['raw_actual_Java_package_count'] = len(jars)
    require(len(jars) == profile['existing_actual_unchanged_application_jar_inventory_count']
            and all(p.get('Name') and p.get('Version') for p in jars),
            'Backend raw Java package coverage differs from unchanged application baseline')
    return {'scanner_actual_OS_packages': actual_os_count, 'scanner_actual_Java_packages': len(jars),
            'raw_findings': 0, 'raw_secrets': 0}


def owned(reference, name, owner, image):
    row, = json.loads(native.run(['docker', 'inspect', '--type', 'container', reference], timeout=30))
    require(CID.fullmatch(row.get('Id', '')) and row.get('Name') == '/' + name
            and row.get('Image') == image and row.get('Config', {}).get('Labels', {}).get(AUDIT_LABEL) == owner
            and row.get('State', {}).get('Running') is False and row.get('State', {}).get('Status') == 'created'
            and row.get('HostConfig', {}).get('NetworkMode') == 'none' and not row.get('Mounts'),
            'Unexpected audit ownership, startup, mounts or network')
    return row['Id']


@contextmanager
def stopped_audit_container(image):
    require(IMAGE_ID.fullmatch(image), 'Audit requires an immutable inspected image')
    owner = uuid.uuid4().hex
    name = 'dr-backend-wolfi-candidate-' + owner
    try:
        identifier = native.run(['docker', 'create', '--name', name, '--label', AUDIT_LABEL + '=' + owner,
                                 '--network', 'none', '--entrypoint', '/usr/bin/java', image],
                                timeout=30).decode().strip()
        require(CID.fullmatch(identifier) and owned(name, name, owner, image) == identifier,
                'Audit container acknowledgement differs')
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        try:
            identifier = owned(name, name, owner, image)
            removed = native.run(['docker', 'rm', identifier], timeout=30).decode().strip()
            require(removed == identifier, 'Owned container cleanup not confirmed')
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as cleanup:
            raise ValueError('Creation failed; owned cleanup cannot be confirmed') from cleanup
        raise ValueError('Creation failed; exact owned stopped container removed') from error
    try:
        yield identifier
    finally:
        require(owned(identifier, name, owner, image) == identifier, 'Owned cleanup identity differs')
        removed = native.run(['docker', 'rm', identifier], timeout=30).decode().strip()
        require(removed == identifier, 'Owned audit container cleanup missing')


def verify_jre_stream(stream, expected):
    observed = {}
    total = 0
    with tarfile.open(fileobj=stream, mode='r|*') as archive:
        for member in archive:
            name = member.name.removeprefix('./').rstrip('/')
            if member.isdir() or name in ('', '.'):
                continue
            require(not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts
                    and name not in observed and len(observed) < 2000, 'Ambiguous or oversized JRE entry set')
            if member.issym():
                observed[name] = {'type': 'symlink', 'mode': member.mode, 'target': member.linkname}
            elif member.isfile():
                total += member.size
                require(total <= 400 * 1024**2, 'Actual JRE exceeds original whole-file byte bound')
                source = archive.extractfile(member)
                digest = hashlib.file_digest(source, 'sha256').hexdigest()
                observed[name] = {'type': 'file', 'mode': member.mode, 'bytes': member.size, 'sha256': digest}
            else:
                raise ValueError('Unexpected JRE archive member type')
    require(observed == expected, 'Actual JRE byte/mode/link set differs from authenticated official package')
    return {'verified_entries': len(observed), 'verified_regular_bytes': total}


def verify_jre_copy(container, path, manifest):
    require(path == '/usr/lib/jvm/java-21-openjdk', 'Unexpected candidate JRE path')
    with subprocess.Popen(['docker', 'cp', container + ':' + path + '/.', '-'],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as stream:
        timed_out = Event()

        def stop():
            if stream.poll() is None:
                timed_out.set()
                try:
                    stream.kill()
                except ProcessLookupError:
                    pass

        watchdog = Timer(120, stop)
        watchdog.daemon = True
        watchdog.start()
        try:
            evidence = verify_jre_stream(stream.stdout, manifest['entries'])
            trailing = 0
            while chunk := stream.stdout.read(65536):
                trailing += len(chunk)
                require(trailing <= 1024**2, 'Unexpected JRE export trailing data')
            require(stream.wait(timeout=5) == 0, 'Actual JRE export failed')
            return evidence
        finally:
            watchdog.cancel()
            stream.stdout.close()
            if stream.poll() is None:
                stream.kill()
                stream.wait(timeout=5)
            require(not timed_out.is_set(), 'JRE copy exceeded original whole-operation timeout')


# Additional identities in the Wolfi runtime.
# The original public Backend app-file copier and its five-path allowlist do not change.
CANDIDATE_IDENTITY_FILES = {
    '/lib/apk/db/installed': (16 * 1024**2, True),
    '/etc/apk/repositories': (16384, True),
    '/app/backend-runtime-source-fingerprint.txt': (1024**2, True),
    '/etc/ssl/certs/java/cacerts': (1024**2, False),
    '/app/backend-base-identity.json': (16384, True),
}


def candidate_identity_file(container, path):
    require(isinstance(container, str) and CID.fullmatch(container) and path in CANDIDATE_IDENTITY_FILES,
            'Unexpected exact candidate identity copy target')
    limit, need_bytes = CANDIDATE_IDENTITY_FILES[path]
    return copy_identity_file(container, path, limit, need_bytes)


def copy_identity_file(container, path, limit, need_bytes):
    # No -L: the actual file itself must be a regular single tar member, not a followed link.
    with subprocess.Popen(['docker', 'cp', container + ':' + path, '-'], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        timed_out = Event()

        def stop_copy():
            if process.poll() is None:
                timed_out.set()
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

        watchdog = Timer(30, stop_copy)
        watchdog.daemon = True
        watchdog.start()
        try:
            result = copy_one_file(process.stdout, PurePosixPath(path).name,
                                   limit=limit, need_bytes=need_bytes)
            trailing = 0
            while chunk := process.stdout.read(65536):
                trailing += len(chunk)
                require(trailing <= 1024**2, 'Candidate identity file trailing tar data exceeds its bound')
            require(process.wait(timeout=5) == 0, 'Candidate identity file copy failed')
            return result
        finally:
            watchdog.cancel()
            process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            require(not timed_out.is_set(), 'Candidate identity file copy exceeded whole-operation timeout')


def verify_elf_files(container, db, profile, manifest):
    # Signed APK payloads also cover the two multi-note glibc files Syft 1.55 cannot decode.
    files = profile['elf_files']
    owners = {}
    for block in db.decode().split('\n\n'):
        directory = owner = None
        for line in block.splitlines():
            if line.startswith('P:'):
                owner = line[2:]
            elif line.startswith('F:'):
                directory = '/' + line[2:].strip('/')
            elif line.startswith('R:'):
                path = directory.rstrip('/') + '/' + line[2:]
                if path in files:
                    require(path not in owners, 'ELF ownership differs from installed DB')
                    owners[path] = owner
    require(owners == {path: item['owner'] for path, item in files.items()},
            'ELF ownership differs from installed DB')
    for path, item in files.items():
        if path.startswith(profile['jre_path'] + '/'):
            # verify_jre_copy has already compared the entire tree with this manifest.
            actual = manifest['entries'][path.removeprefix(profile['jre_path'] + '/')]['sha256']
        else:
            actual = copy_identity_file(container, path, 32 * 1024**2, False)
        require(actual == item['sha256'], 'ELF bytes differ from signed package')
    return len(owners)


def read_identity(container, lock, profile, manifest, diagnostic=None):
    diagnostic_mark(diagnostic, 'installed-db')
    db = candidate_identity_file(container, '/lib/apk/db/installed')
    common.verify_installed(db, lock)
    diagnostic_mark(diagnostic, 'repo-keyring')
    repositories = candidate_identity_file(container, '/etc/apk/repositories')
    key_tar = native.run(['docker', 'cp', container + ':/etc/apk/keys', '-'], timeout=30)
    repo_evidence = common.verify_runtime_repository(repositories, copied_runtime_keyring(key_tar))
    diagnostic_mark(diagnostic, 'runtime-source')
    runtime_source = parse_manifest(candidate_identity_file(
        container, '/app/backend-runtime-source-fingerprint.txt'))
    require(set(runtime_source) == SOURCE_PATHS and not compare(runtime_source, ROOT),
            'Actual Backend runtime source inputs differ from this exact checkout')
    diagnostic_mark(diagnostic, 'app-source')
    application = parse_manifest(backend_file(
        container, '/app/source-fingerprint.txt', limit=4 * 1024**2, need_bytes=True))
    base = ROOT / 'business-backend'
    expected_app = {'pom.xml', 'Dockerfile', 'maven-container-settings.xml', 'runtime/HealthProbe.java',
                    'runtime/HealthProbeTest.java'} | {p.relative_to(base).as_posix()
                    for p in (base / 'src/main').rglob('*') if p.is_file()}
    require(set(application) == expected_app and not compare(application, base),
            'Actual original Backend Java build source set differs')
    diagnostic_mark(diagnostic, 'java-probe')
    probes = parse_manifest(backend_file(container, '/app/runtime-probe-fingerprint.txt',
                                         limit=4096, need_bytes=True))
    require(set(probes) == {'HealthProbe.class', 'HealthProbe$Check.class'}
            and all(backend_file(container, '/app/runtime-probe/' + n, limit=1024**2) == digest
                    for n, digest in probes.items()), 'Actual original HealthProbe class bytes differ')
    diagnostic_mark(diagnostic, 'jre')
    jre = verify_jre_copy(container, profile['jre_path'], manifest)
    jre['verified_elf_owners_and_files'] = verify_elf_files(container, db, profile, manifest)
    diagnostic_mark(diagnostic, 'trust')
    require(candidate_identity_file(container, '/etc/ssl/certs/java/cacerts')
            == '75674fb7f341e521d793419a546e0fd847374a5da280c17ca89433f89aa3c6e8',
            'Actual Java trust file differs from its authenticated package')
    diagnostic_mark(diagnostic, 'jar')
    jar = backend_file(container, '/app/app.jar', limit=512 * 1024**2)
    diagnostic_mark(diagnostic, 'build-provenance')
    provenance = json.loads(candidate_identity_file(container, '/app/backend-base-identity.json'))
    require(provenance.get('installed_db_sha256') == common.digest(db)
            and provenance.get('backend_apk_lock_sha256') == profile['apk_lock_sha256']
            and provenance.get('actual_jre_manifest_sha256') == profile['jre_manifest_sha256']
            and IMAGE_ID.fullmatch(provenance.get('apko_base_diff_id', ''))
            and provenance.get('apko_runtime_device_templates_not_materialized')
                == sorted(path.as_posix() for path in common.APKO_RUNTIME_DEVICE_TEMPLATES)
            and provenance.get('actual_runtime_device_supply_and_health_still_required') is True
            and all(provenance.get(k) == v for k, v in repo_evidence.items()),
            'Actual candidate image package/build provenance differs')
    return {'jre': jre, 'actual_installed_DB_sha256': common.digest(db), 'application_jar_sha256': jar,
            'actual_application_source_files': len(application), 'actual_runtime_source_files': len(runtime_source),
            **repo_evidence}


def public_token(value):
    if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9._+~-]{1,128}', value):
        return value
    return None


def native_observation(sbom, profile):
    """Validate the declared JVM identity before comparing all cataloged metadata."""
    artifacts = sbom.get('artifacts', [])
    require(len(artifacts) == 1 and artifacts[0].get('foundBy') == 'java-jvm-cataloger',
            'Original exact native JVM detector coverage failed')
    a = artifacts[0]
    rel = a.get('metadata', {}).get('release', {})
    required = profile['expected_actual_signed_release_identity']
    require(a.get('type') == 'binary' and a.get('metadataType') == 'java-jvm-installation'
            and a.get('version') not in ('', None, 'unknown', '(devel)')
            and all(rel.get(k) == v for k, v in required.items())
            and any(c.get('cpe') == profile['expected_declared_openjdk_cpe'] and c.get('source') == 'declared'
                    for c in a.get('cpes', []))
            and any(p.get('path') == profile['jre_release_file'] for p in a.get('locations', [])),
            'Actual JVM cataloger lacks required signed-release identity, declared CPE or location')
    return {'name': public_token(a.get('name')), 'version': public_token(a.get('version')),
            'release': {k: public_token(rel.get(k)) for k in ('javaVersion', 'semanticVersion', 'implementor',
                                                               'libc', 'osArch', 'osName', 'imageType')},
            'source_repo_present': isinstance(rel.get('sourceRepo'), str) and bool(rel['sourceRepo']),
            'source_repo_sha256': common.digest(rel['sourceRepo'].encode()) if
                isinstance(rel.get('sourceRepo'), str) and rel['sourceRepo'] else None,
            'declared_openjdk_cpe': profile['expected_declared_openjdk_cpe'],
            'identity_verified_separately': True}


def scanner_config_bytes(mode):
    if mode == 'native':
        return b'{"exclude":[],"check-for-app-update":false}\n'
    require(mode == 'full', 'Unexpected scanner role')
    # Keep all owned binaries, without disabling ownership relationships or other defaults.
    return (b'{"exclude":[],"check-for-app-update":false,'
            b'"package":{"exclude-binary-overlap-by-ownership":false},'
            b'"relationships":{"package-file-ownership":true,"package-file-ownership-overlap":true}}\n')


def require_current_full_java_coverage(sbom):
    # Preserve the original independent 79 floor and the actual same-source r5/r6 coverage.
    count = sum(a.get('type') == 'java-archive' for a in sbom['artifacts'])
    require(count >= 144, 'Complete actual same-source Java coverage fell below the previous observed inventory')
    return count


def scan_cataloger_selection(mode):
    # Official Syft additive selection keeps the original image defaults.
    if mode == 'native':
        return ['--override-default-catalogers', 'java-jvm-cataloger']
    require(mode == 'full', 'Unexpected scanner role')
    return ['--select-catalogers', '+java-jvm-cataloger']


def actual_cataloged_jvm_identity(sbom, profile):
    # Validate the real detector row, not a synthetic merge of two SBOMs.
    rows = [a for a in sbom.get('artifacts', []) if a.get('foundBy') == 'java-jvm-cataloger']
    native_observation({'artifacts': rows}, profile)
    row, = rows
    # Ignore only report ordering, not the declared identity or release metadata.
    fields = {k: row.get(k) for k in ('name', 'version', 'type', 'foundBy', 'metadataType', 'metadata', 'purl')}
    fields['cpes'] = sorted(json.dumps(c, sort_keys=True, separators=(',', ':')) for c in row['cpes'])
    fields['release_locations'] = sorted(p.get('path') for p in row['locations'] if isinstance(p.get('path'), str))
    return common.digest(json.dumps(fields, sort_keys=True, separators=(',', ':')).encode())


def require_same_actual_cataloged_jvm(sbom, profile, native_identity):
    require(isinstance(native_identity, str) and re.fullmatch(r'[0-9a-f]{64}', native_identity)
            and actual_cataloged_jvm_identity(sbom, profile) == native_identity,
            'Full scanner cataloged JVM identity differs from the exact native scanner')


def record_full_inventory_diagnostic(sbom, diagnostic):
    if diagnostic is None:
        return
    rows = sbom.get('artifacts')
    if not isinstance(rows, list) or len(rows) > 100000:
        return
    buckets = {name: {'count': 0, 'unknown_name': 0, 'unknown_version': 0}
               for name in ('apk', 'binary', 'java-archive', 'other')}
    for entry in rows:
        item = entry if isinstance(entry, dict) else {}
        category = item.get('type')
        bucket = buckets[category] if isinstance(category, str) and category in ('apk', 'binary', 'java-archive') else buckets['other']
        bucket['count'] += 1
        if not isinstance(item.get('name'), str) or not item.get('name'):
            bucket['unknown_name'] += 1
        version = item.get('version')
        if not isinstance(version, str) or version in ('', 'unknown', '(devel)'):
            bucket['unknown_version'] += 1
    diagnostic['actual_full_inventory_counts'] = buckets


def record_native_metadata_diagnostic(sbom, profile, diagnostic):
    if diagnostic is None:
        return
    rows = sbom.get('artifacts')
    report = {'exactly_one_artifact': isinstance(rows, list) and len(rows) == 1}
    if report['exactly_one_artifact'] and isinstance(rows[0], dict):
        item = rows[0]
        metadata = item.get('metadata')
        rel = metadata.get('release') if isinstance(metadata, dict) else None
        release = rel if isinstance(rel, dict) else {}
        required = profile['expected_actual_signed_release_identity']
        report.update({'original_cataloger': item.get('foundBy') == 'java-jvm-cataloger',
                       'binary_type': item.get('type') == 'binary',
                       'metadata_type': item.get('metadataType') == 'java-jvm-installation',
                       'known_version': isinstance(item.get('version'), str)
                            and item['version'] not in ('', 'unknown', '(devel)'),
                       'required_release_fields_match': {key: release.get(key) == required.get(key)
                            for key in ('javaVersion', 'implementor', 'libc', 'osArch', 'osName') if key in required},
                       'expected_declared_CPE': any(isinstance(c, dict) and c.get('cpe') == profile['expected_declared_openjdk_cpe']
                            and c.get('source') == 'declared' for c in item.get('cpes', []) or []),
                       'expected_release_location': any(isinstance(v, dict) and v.get('path') == profile['jre_release_file']
                            for v in item.get('locations', []) or [])})
    diagnostic['actual_native_metadata_booleans'] = report



def full_scope(sbom, lock, profile, diagnostic=None):
    record_full_inventory_diagnostic(sbom, diagnostic)
    native.validate_full_inventory(sbom, {'minimum_packages': profile['original_minimum_inventory']})
    # Syft's APK database cataloger reports subpackages. The ELF cataloger groups
    # .note.package evidence by origin, including multiple subpackages per origin.
    origins = {}
    for path, item in profile['elf_files'].items():
        if item['cataloged']:
            package = lock[item['owner']]
            key = (package['o'], package['V'], package['A'])
            origins.setdefault(key, []).append(path)
    installed = set()
    seen = set()
    for row in sbom['artifacts']:
        if row['type'] != 'apk':
            require(row['type'] == 'java-archive' or
                    (row['type'] == 'binary' and row['foundBy'] == 'java-jvm-cataloger'),
                    'Unexpected full inventory source')
            continue
        name = row['name']
        key = (name, row['version'], row['metadata']['architecture'])
        locations = sorted(place['path'] for place in row['locations'])
        if row['foundBy'] == 'apk-db-cataloger':
            require(name in lock and name not in installed, 'Full installed APK identity differs from lock')
            pkg = lock[name]
            purl = f"pkg:apk/wolfi/{name}@{pkg['V']}?arch={pkg['A']}&distro=wolfi-20230201"
            if name != pkg['o']:
                purl += '&upstream=' + pkg['o']
            require(key == (name, pkg['V'], pkg['A']) and row['metadataType'] == 'apk-db-entry'
                    and locations == ['/usr/lib/apk/db/installed'] and row['purl'] == purl,
                    'Full installed APK identity differs from lock')
            installed.add(name)
        elif row['foundBy'] == 'elf-binary-package-cataloger':
            require(key in origins and key not in seen and row['metadataType'] == 'elf-binary-package-note-json-payload'
                    and row['purl'] == f"pkg:apk/wolfi/{name}@{row['version']}?distro=wolfi",
                    'Full ELF origin identity differs from signed files')
            require(locations == sorted(origins[key]), 'ELF file coverage differs from signed package')
            seen.add(key)
        else:
            raise ValueError('Unexpected full inventory source')
    require(installed == lock.keys(), 'Full installed APK identity differs from lock')
    require(seen == origins.keys(), 'Full ELF origin identity differs from signed files')
    require(isinstance(sbom.get('files'), list) and sbom['files'], 'Complete native file inventory absent')
    removed = {'/bin/sh', '/usr/bin/sh', '/bin/busybox', '/usr/bin/busybox', '/usr/bin/apk', '/sbin/apk',
               '/usr/bin/dpkg', '/usr/bin/openssl', '/usr/bin/ssl_client'}
    for entry in sbom['files']:
        path = entry['location']['path']
        require(path not in removed, 'Unexpected shell/package-manager executable in actual candidate')
        # Only the signed CA helper imports libcrypto. Other TLS libraries and consumers are unexpected.
        if PurePosixPath(path).name.startswith(('libssl.so', 'libcrypto.so')):
            require(path == '/usr/lib/libcrypto.so.4' and path in profile['elf_files'], 'Unexpected native TLS library')
        for lib in (entry.get('executable') or {}).get('importedLibraries', []):
            if PurePosixPath(lib).name.startswith(('libssl.so', 'libcrypto.so')):
                require(path == '/usr/bin/c_rehash' and lib == 'libcrypto.so.4' and path in profile['elf_files'],
                        'Unexpected native TLS dependency')
    return {'actual_complete_APK_scope': len(installed), 'verified_elf_origins': len(seen),
            'original_java_archive_coverage_retained': True}


def check(args, diagnostic=None):
    diagnostic_mark(diagnostic, 'profile')
    profile, lock, manifest = exact_profile()
    archive = args.archive_config is not None
    if archive:
        require(IMAGE_ID.fullmatch(args.archive_config)
                and re.fullmatch(r'dr-package-candidate-backend:v[0-9]+[.][0-9]+[.][0-9]+(?:-[a-f0-9]{12})?', args.image),
                'Invalid archive configuration identity or Backend tag')
    else:
        require(args.image == 'deepresearch-scan-backend:ci', 'Unexpected CI image tag')
    diagnostic_mark(diagnostic, 'image-identity')
    inspect, = json.loads(native.run(['docker', 'image', 'inspect', args.image]))
    image = inspect['Id']
    require(IMAGE_ID.fullmatch(image) and inspect['Os'] == 'linux' and inspect['Architecture'] == 'amd64'
            and inspect['Config'].get('User') == '65532:65532'
            and inspect['Config'].get('Entrypoint') == ['/usr/bin/java', '-XX:MaxRAMPercentage=75', '-jar', '/app/app.jar']
            and inspect['Config'].get('WorkingDir') == '/app'
            and inspect['Config'].get('Env') == ['PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin']
            and not inspect['Config'].get('Cmd') and not inspect['Config'].get('Volumes'), 'Actual intended nonroot candidate image differs')
    diagnostic_mark(diagnostic, 'raw-input')
    raw = args.report.read_bytes()
    require(0 < len(raw) <= 64 * 1024**2, 'Missing complete actual candidate raw scan')
    report_id = image
    if archive:
        report_id = 'sha256:' + common.digest(check_agent_full_scope.capture_actual_config(inspect))
        require(report_id == args.archive_config, 'Actual Backend archive config differs')
    result = {'actual_image_id': image, 'ordered_actual_diff_ids': inspect['RootFS']['Layers'],
              'current_profile_sha256': native.digest(PROFILE), 'apk_lock_sha256': profile['apk_lock_sha256'],
              'scan_image_id': report_id, 'raw_scan_sha256': common.digest(raw),
              'raw_scope': check_raw(json.loads(raw), inspect, lock, profile, diagnostic, report_id=report_id)}
    diagnostic_mark(diagnostic, 'owned-container')
    with stopped_audit_container(image) as container:
        result['actual_source_and_JRE'] = read_identity(container, lock, profile, manifest, diagnostic)
        diagnostic_mark(diagnostic, 'owned-cleanup')
    diagnostic_mark(diagnostic, 'native-tools')
    scanner_lock = json.loads(native.LOCK.read_bytes())
    syft, grype = (native.executable(tool, scanner_lock, args.tool_dir, args.tool_dir)
                   for tool in ('syft', 'grype'))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('SYFT_', 'GRYPE_'))}
    database = {}
    result['database'] = database
    diagnostic_mark(diagnostic, 'native-db')
    prepared = prepare_database(grype, scanner_lock['database'], args.db_cache,
                                args.output_dir, env, database, archive_transport=args.database_archive)
    syft_config, full_syft_config, grype_config = (
        args.output_dir / name for name in ('syft-config.json', 'syft-full-config.json', 'grype-config.json'))
    syft_config.write_bytes(scanner_config_bytes('native'))
    full_syft_config.write_bytes(scanner_config_bytes('full'))
    grype_config.write_bytes(b'{"ignore":[],"only-fixed":false,"only-notfixed":false,"check-for-app-update":false}\n')
    native_jvm_identity = None
    for mode in ('native', 'full'):
        sbom_path = args.output_dir / (mode + '-syft.json')
        report_path = args.output_dir / (mode + '-grype.json')
        current_syft_config = syft_config if mode == 'native' else full_syft_config
        command = [syft, '--config', current_syft_config, 'scan', 'docker:' + image,
                   '-o', 'syft-json=' + str(sbom_path), '--quiet']
        command += scan_cataloger_selection(mode)
        diagnostic_mark(diagnostic, mode + '-syft')
        native.run(command, env=prepared.env)
        require(current_syft_config.read_bytes() == scanner_config_bytes(mode), 'Actual scanner config changed')
        sbom = json.loads(sbom_path.read_bytes())
        native.validate_source(sbom, inspect)
        diagnostic_mark(diagnostic, mode + '-grype')
        native.run([grype, '--config', grype_config, 'sbom:' + str(sbom_path),
                    '-o', 'json', '--file', report_path, '--quiet'], env=prepared.env)
        prepared.assert_unchanged('after-' + mode + '-scan')
        diagnostic_mark(diagnostic, mode + '-report')
        report = json.loads(report_path.read_bytes())
        counts = native.validate_scan(report, sbom)
        require(report.get('matches') == [] and not report.get('ignoredMatches'),
                'Actual complete candidate native/full Grype finding gate failed')
        status = report['descriptor']['db']['status']
        validated = database.get('validated_status', {})
        observed = [k for k in ('schemaVersion', 'built', 'from', 'path') if k in status]
        require(len(observed) == 4 and all(k in validated and status[k] == validated[k] for k in observed),
                'Actual Grype report DB identity differs from original validated database status')
        result[mode] = {'raw_counts': counts, 'sbom_sha256': native.digest(sbom_path),
                        'syft_config_sha256': native.digest(current_syft_config),
                        'report_sha256': native.digest(report_path),
                        'actual_report_DB_identity_fields_checked': observed}
        diagnostic_mark(diagnostic, mode + '-identity')
        if mode == 'native':
            record_native_metadata_diagnostic(sbom, profile, diagnostic)
            try:
                result['actual_native_scanner_metadata'] = native_observation(sbom, profile)
                native_jvm_identity = actual_cataloged_jvm_identity(sbom, profile)
                require(native_jvm_identity == profile['verified_native_identity_sha256'],
                        'Independent native JVM metadata changed')
                result['actual_required_native_cataloger_identity'] = True
                if diagnostic is not None:
                    diagnostic['actual_native_exact_metadata_passed'] = True
            except ValueError:
                # The complete full scanner must still run. Never call this a passed candidate.
                result['actual_required_native_cataloger_identity'] = False
                if diagnostic is not None:
                    diagnostic['actual_native_exact_metadata_passed'] = False
                result['native_identity_error'] = 'candidate exact native metadata did not satisfy full identity'
        else:
            result['actual_full_scope'] = full_scope(sbom, lock, profile, diagnostic)
            result['actual_full_scope']['same_source_Java_archive_coverage'] = require_current_full_java_coverage(sbom)
            require_same_actual_cataloged_jvm(sbom, profile, native_jvm_identity)
            result['actual_full_scope']['same_native_JVM_identity_sha256'] = native_jvm_identity
    diagnostic_mark(diagnostic, 'final-image')
    after, = json.loads(native.run(['docker', 'image', 'inspect', args.image]))
    require(all(after[k] == inspect[k] for k in ('Id', 'RootFS', 'Config')), 'Candidate image changed')
    require(native.digest(args.report) == result['raw_scan_sha256'], 'Trivy report changed')
    return {**result, 'passed': result['actual_required_native_cataloger_identity'] is True, 'raw_report_modified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--archive-config')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--tool-dir', type=Path, default=ROOT / '.cache/native-jvm/tools')
    parser.add_argument('--db-cache', type=Path, default=ROOT / '.cache/native-jvm/grype-db')
    parser.add_argument('--database-archive', type=Path, default=None)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    diagnostic = {}
    try:
        result = check(args, diagnostic)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, native.NativeGateError) as error:
        result = {'passed': False,
                  'formal_release_approved': False, 'error_type': type(error).__name__,
                  'diagnostic': bounded_failure_diagnostic(error, diagnostic)}
    (args.output_dir / 'summary.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': True} if result.get('passed') else result))
    return 0 if result.get('passed') else 1


if __name__ == '__main__':
    raise SystemExit(main())
