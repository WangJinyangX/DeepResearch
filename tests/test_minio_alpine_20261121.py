"""Alpine 3.24.4 base inventory after the signed, offline MinIO runtime transaction."""
import hashlib
import io
import json
import tarfile

import pytest

from scripts import build_minio_alpine_20261121 as runtime
from scripts import check_minio_alpine_20261121 as gate


# Package records from the base and signed APKs, independent of the scanner gate.
PACKAGES = (
    'alpine-baselayout 3.7.2-r1', 'alpine-baselayout-data 3.7.2-r1', 'alpine-keys 2.6-r0',
    'alpine-release 3.24.4-r0', 'busybox 1.37.0-r35', 'busybox-binsh 1.37.0-r35',
    'ca-certificates-bundle 20261020-r0', 'libcap-ng 0.8.5-r2', 'libeconf 0.8.3-r0',
    'musl 1.2.6-r5', 'musl-utils 1.2.6-r5', 'scanelf 1.3.9-r1', 'setpriv 2.42.3-r1', 'tzdata 2026f-r0',
)


def rootfs(tmp_path, packages):
    data = ''.join(f'P:{name}\nV:{version}\nF:usr\nF:lib\n\n'
                   for name, version in (row.split() for row in packages)).encode()
    path = tmp_path / 'rootfs.tar'
    with tarfile.open(path, 'w') as archive:
        db = tarfile.TarInfo('lib/apk/db/installed')
        db.size = len(data)
        archive.addfile(db, io.BytesIO(data))
    return path


def test_offline_minio_runtime_accepts_the_exact_apks_in_any_order(tmp_path):
    runtime.verify_runtime_apks(rootfs(tmp_path, reversed(PACKAGES)))


@pytest.mark.parametrize('packages', [
    [p.replace('3.24.4-r0', '3.24.3-r0') for p in PACKAGES],
    [p.replace('musl 1.2.6-r5', 'musl 1.2.6-r3') for p in PACKAGES],
    PACKAGES[:-1],
    (*PACKAGES, 'ssl_client 1.37.0-r31'),
    (*PACKAGES, PACKAGES[-1]),
    (*PACKAGES[:-1], PACKAGES[0]),
])
def test_offline_minio_runtime_rejects_stale_or_incomplete_apks(tmp_path, packages):
    with pytest.raises(ValueError, match='MinIO runtime APK inventory'):
        runtime.verify_runtime_apks(rootfs(tmp_path, packages))


@pytest.mark.parametrize('changed', [None, 'busybox-1.37.0-r35.apk', 'pyc-3.14.11-r0.apk'])
def test_signed_shell_inputs_recheck_shared_and_local_artifacts(tmp_path, changed):
    shared = tmp_path / 'verified-curl'
    shared.mkdir()
    local = tmp_path / 'packages'
    local.mkdir()
    names = ['busybox-1.37.0-r35.apk', 'pyc-3.14.11-r0.apk']
    for path in (shared / names[0], local / names[1]):
        path.write_bytes(b'bad' if path.name == changed else b'abc')
    (local / 'unrelated.apk').write_bytes(b'unrelated')
    rows = runtime.apk_inputs({name: (3, 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
                               for name in names})
    if changed:
        with pytest.raises(ValueError, match='Existing native input differs'):
            runtime.prepare_inputs(tmp_path, 'shell', rows, local, shared)
    else:
        result = runtime.prepare_inputs(tmp_path, 'shell', rows, local, shared)
        assert {p.name: p.read_bytes() for p in result.iterdir()} == {name: b'abc' for name in names}


def test_build_cli_separates_curl_and_busybox_inputs(tmp_path, monkeypatch):
    output = tmp_path / 'candidate'
    curl = tmp_path / 'curl'
    shell = tmp_path / 'shell'
    monkeypatch.setattr(runtime.sys, 'argv', ['build', '--output-dir', str(output)])
    monkeypatch.setattr(runtime, 'build_go_programs', lambda _args: None)
    monkeypatch.setattr(runtime, 'prepare_build_inputs', lambda *_: (curl, shell))

    def build(args, **kwargs):
        assert args[:2] == ['docker', 'build'] and kwargs['check']
        contexts = [args[i + 1] for i, value in enumerate(args) if value == '--build-context']
        assert sorted(contexts) == [f'curl-inputs={curl.resolve()}', f'shell-inputs={shell.resolve()}']
        raise RuntimeError('stop at Docker boundary')

    monkeypatch.setattr(runtime.subprocess, 'run', build)
    with pytest.raises(RuntimeError, match='stop at Docker boundary'):
        runtime.main()


@pytest.mark.parametrize('change', [None, 'stale-shell', 'missing-config', 'missing-license',
                                    'stale-script', 'duplicate', 'link', 'extra'])
def test_shell_requires_exact_binary_source_and_license(tmp_path, change):
    prefix = 'usr/share/deepresearch/minio-busybox/'
    shell = 'bin/busybox'
    license_path = prefix + 'licenses/busybox-LICENSE'
    script = prefix + 'corresponding-source/r35/build.sh'
    config = prefix + 'corresponding-source/minio.config'
    files = {shell: b'shell', license_path: b'license', script: b'build', config: b'config'}
    expected = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    if change == 'stale-shell':
        files[shell] = b'backend'
    elif change == 'missing-license':
        del files[license_path]
    elif change == 'missing-config':
        del files[config]
    elif change == 'stale-script':
        files[script] = b'unpatched'
    elif change == 'extra':
        files[prefix + 'extra'] = b'unbound'
    path = tmp_path / 'rootfs.tar'
    with tarfile.open(path, 'w') as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            if change == 'link' and name == shell:
                entry.type = tarfile.SYMTYPE
                entry.linkname = 'elsewhere'
                archive.addfile(entry)
                continue
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
            if change == 'duplicate' and name == shell:
                archive.addfile(entry, io.BytesIO(data))
    with tarfile.open(path) as root:
        if change is None:
            runtime.verify_shell_payload(root, expected)
        else:
            with pytest.raises(ValueError, match='MinIO BusyBox payload'):
                runtime.verify_shell_payload(root, expected)


def test_shell_manifest_binds_minio_patch_and_keeps_the_shared_license():
    manifest = runtime.shell_payload()
    prefix = 'usr/share/deepresearch/minio-busybox/'
    original = json.loads(runtime.backend.BUSYBOX_R35.read_bytes())
    license_file = 'licenses/busybox-LICENSE'
    patch = runtime.ROOT / 'deployment/vendors/minio/busybox-wget.patch'
    assert manifest['bin/busybox'] != original['busybox']['sha256']
    assert manifest[prefix + license_file] == original['legal_source_files'][license_file]['sha256']
    assert manifest[prefix + 'corresponding-source/minio-wget.patch'] == hashlib.sha256(patch.read_bytes()).hexdigest()
    assert prefix + 'corresponding-source/minio.config' in manifest


@pytest.mark.parametrize('old_receipt', [True, False])
def test_scan_rejects_missing_or_mixed_export_before_reading_payload(tmp_path, old_receipt):
    archive = rootfs(tmp_path, PACKAGES)
    receipt = {} if old_receipt else {'rootfs_sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
    rootfs(tmp_path, PACKAGES[:-1])
    with pytest.raises(ValueError, match='MinIO filesystem export'):
        gate.verify_payload(archive, receipt)


@pytest.mark.parametrize('change', [None, 'missing', 'duplicate', 'advisory', 'package', 'version',
                                    'type', 'namespace', 'severity', 'locations'])
def test_complete_busybox_review_rejects_any_report_drift(change):
    rows = [
        {'id': 'CVE-2026-' + suffix, 'namespace': 'nvd:cpe', 'package': package,
         'version': '1.37.0-r35', 'type': 'apk', 'severity': severity, 'locations': ['/lib/apk/db/installed']}
        for package in ('busybox-binsh', 'busybox')
        for suffix, severity in (('157325', 'Medium'), ('157324', 'High'))
    ]
    if change is None:
        gate.verify_grype_rows(rows)
        return
    if change == 'missing':
        rows.pop()
    elif change == 'duplicate':
        rows.append(rows[0])
    elif change == 'advisory':
        rows[0]['id'] = 'different'
    else:
        rows[0][change] = ['/bin/other'] if change == 'locations' else 'other'
    with pytest.raises(ValueError, match='Grype raw findings'):
        gate.verify_grype_rows(rows)


@pytest.mark.parametrize('change', [None, 'httpd', 'authentication', 'ftp', 'shell', 'wget'])
def test_busybox_scope_checks_applet_links_and_effective_configuration(tmp_path, change):
    archive = tmp_path / 'rootfs.tar'
    config = ['CONFIG_WGET=y', '# CONFIG_HTTPD is not set', '# CONFIG_FEATURE_WGET_FTP is not set',
              '# CONFIG_FEATURE_WGET_AUTHENTICATION is not set']
    if change in ('authentication', 'ftp'):
        flag = 'CONFIG_FEATURE_WGET_' + change.upper()
        config[config.index('# ' + flag + ' is not set')] = flag + '=y'
    with tarfile.open(archive, 'w') as fs:
        for name in ['bin/ash', 'bin/sh', 'usr/bin/wget'] + (['usr/sbin/httpd'] if change == 'httpd' else []):
            item = tarfile.TarInfo(name)
            item.type = tarfile.SYMTYPE
            item.linkname = '/bin/other' if name == {'shell': 'bin/sh', 'wget': 'usr/bin/wget'}.get(change) else '/bin/busybox'
            fs.addfile(item)
        raw = '\n'.join(config).encode()
        entry = tarfile.TarInfo('usr/share/deepresearch/minio-busybox/corresponding-source/minio.config')
        entry.size = len(raw)
        fs.addfile(entry, io.BytesIO(raw))
    with tarfile.open(archive) as fs:
        if change is None:
            gate.verify_busybox_scope(fs)
        else:
            with pytest.raises(ValueError, match='BusyBox'):
                gate.verify_busybox_scope(fs)
