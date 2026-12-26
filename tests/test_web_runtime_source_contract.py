"""Pure contract tests for exact current Web source and dist coverage."""
import hashlib
import subprocess

import pytest

from scripts import verify_runtime_source as source


def digest(value):
    return hashlib.sha256(value).hexdigest()


def minimal_source(base):
    files = set(source.WEB_FIXED_BUILD_INPUTS) | {'tsconfig.json','tsconfig.node.json',
        'src/main.ts','public/icon.svg','docker/apko-source-tool-signature.json','docker/wolfi-packages.lock.json'}
    for name in files:
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(name.encode())
    return {name: digest(name.encode()) for name in files}


def test_exact_all_current_web_build_inputs_and_contents(tmp_path):
    manifest = minimal_source(tmp_path)
    assert source.expected_web_inputs(tmp_path) == set(manifest)
    assert source.verify_web_input_manifest(manifest,tmp_path) == []
    (tmp_path/'docker/apko-source-tool-signature.json').write_bytes(b'changed')
    assert source.verify_web_input_manifest(manifest,tmp_path) == ['docker/apko-source-tool-signature.json']


@pytest.mark.parametrize('change',['missing','unexpected','extra-actual-source','missing-fixed','missing-tsconfig'])
def test_manifest_cannot_hide_an_actual_or_required_web_input(tmp_path,change):
    manifest=minimal_source(tmp_path)
    if change=='missing':
        manifest.pop('docker/apko-source-tool-signature.json')
    elif change=='unexpected':
        manifest['unexpected.txt']=digest(b'x')
    elif change=='extra-actual-source':
        (tmp_path/'docker/new-config').write_bytes(b'x')
    elif change=='missing-fixed':
        (tmp_path/'Dockerfile').unlink()
    else:
        (tmp_path/'tsconfig.json').unlink()
        (tmp_path/'tsconfig.node.json').unlink()
    with pytest.raises(ValueError):
        source.verify_web_input_manifest(manifest,tmp_path)


def test_only_generated_web_python_cache_does_not_change_source_membership(tmp_path):
    manifest = minimal_source(tmp_path)
    cache = tmp_path / 'docker/__pycache__'
    cache.mkdir()
    (cache / 'wolfi_build.cpython-312.pyc').write_bytes(b'generated')
    (cache / 'wolfi_build.cpython-312.opt-1.pyo').write_bytes(b'generated')
    (tmp_path / 'docker/wolfi_build.pyc').write_bytes(b'generated')
    assert source.expected_web_inputs(tmp_path) == set(manifest)
    assert source.verify_web_input_manifest(manifest, tmp_path) == []
    manifest['docker/__pycache__/wolfi_build.cpython-312.pyc'] = digest(b'generated')
    with pytest.raises(ValueError):
        source.verify_web_input_manifest(manifest, tmp_path)


@pytest.mark.parametrize('entry,is_directory', [
    ('docker/__pycache__/actual_config.json', False),
    ('docker/hidden.pyc', True),
    ('docker/__pycache__/nested', True),
])
def test_normal_source_or_unusual_cache_asset_cannot_be_silently_excluded(tmp_path, entry, is_directory):
    manifest = minimal_source(tmp_path)
    unexpected = tmp_path / entry
    unexpected.parent.mkdir(parents=True, exist_ok=True)
    if is_directory:
        unexpected.mkdir()
    else:
        unexpected.write_bytes(b'actual source, not bytecode')
    with pytest.raises(ValueError):
        source.verify_web_input_manifest(manifest, tmp_path)


@pytest.mark.parametrize('change',[None,'extra','missing','duplicate','special','wrong-path','missing-hash','changed-bytes','wrong-prefix'])
def test_actual_complete_web_static_files_and_exact_hash_paths(change):
    manifest={'dist/index.html':digest(b'index'),'dist/assets/app.js':digest(b'js')}
    if change=='wrong-prefix':
        manifest={'other/index.html':digest(b'index')}
    root=source.WEB_STATIC_ROOT
    files=[root+'/index.html',root+'/assets/app.js']
    contents={files[0]:b'index',files[1]:b'js'}
    def fake(args, *, timeout):
        assert args[:3]==['docker','exec','synthetic-owned-web'] and timeout==30
        if args[3:]==['/usr/bin/busybox','find',root,'-type','f','-print0']:
            actual=list(files)
            if change=='extra':
                actual.append(root+'/extra.html')
            if change=='missing':
                actual.pop()
            if change=='duplicate':
                actual.append(actual[0])
            return ('\0'.join(actual)+'\0').encode()
        if args[3:]==['/usr/bin/busybox','find',root,'!','-type','f','!','-type','d','-print0']:
            return (root+'/extra-link\0').encode() if change=='special' else b''
        assert args[3]=='sha256sum' and set(args[4:])==set(files)
        lines=[digest(b'changed' if change=='changed-bytes' and path==files[0] else contents[path])+'  '+path
               for path in args[4:]]
        if change=='wrong-path':
            lines[0]=lines[0].replace(root,root+'/wrong',1)
        if change=='missing-hash':
            lines.pop()
        return ('\n'.join(lines)+'\n').encode()
    if change in (None,'changed-bytes'):
        result=source.verify_web_static_dist('synthetic-owned-web',manifest,run=fake)
        assert result==(['dist/index.html'] if change else [])
    else:
        with pytest.raises(ValueError):
            source.verify_web_static_dist('synthetic-owned-web',manifest,run=fake)


def test_exact_five_source_roles_each_once_not_just_count():
    rows=[{'service':role,'passed':True} for role in sorted(source.EXPECTED_SOURCE_ROLES)]
    assert source.exact_source_roles_pass(rows)
    duplicate=[*rows[:-1],dict(rows[0])]
    assert len(duplicate)==5 and not source.exact_source_roles_pass(duplicate)
    assert not source.exact_source_roles_pass(rows[:-1])
    assert not source.exact_source_roles_pass([dict(rows[0],passed=False),*rows[1:]])


def test_actual_runtime_default_device_and_stdio_contract():
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, b'deepresearch-runtime-stdout\n',
                                           b'deepresearch-runtime-stderr\n')

    assert source.verify_web_runtime_devices('synthetic-container', run=run) == {
        'default_character_devices': 4, 'stdout_stderr_verified': True}
    command, options = calls[0]
    assert command[:6] == ['docker', 'exec', 'synthetic-container', '/usr/bin/busybox', 'sh', '-ec']
    assert '/dev/console' not in command[-1]
    assert all(path in command[-1] for path in ('/dev/null', '/dev/zero', '/dev/random', '/dev/urandom',
                                                '/dev/stdout', '/dev/stderr'))
    assert options['timeout'] == 30 and options['capture_output'] and not options['check']
    for ret, stdout, stderr in ((1, b'', b''), (0, b'wrong', b'deepresearch-runtime-stderr\n'),
                                (0, b'deepresearch-runtime-stdout\n', b'wrong')):
        with pytest.raises(ValueError, match='runtime /dev defaults or process streams'):
            source.verify_web_runtime_devices('synthetic-container',
                run=lambda command, **kwargs: subprocess.CompletedProcess(command, ret, stdout, stderr))
