"""Alpine 3.24.4 base inventory after the signed, offline MinIO runtime transaction."""
import io
import tarfile

import pytest

from scripts import build_minio_alpine_20261121 as runtime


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
