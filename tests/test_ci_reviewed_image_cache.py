import gzip
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from scripts import ci_reviewed_image_cache as cache


def test_exact_key_binds_all_compilation_inputs_helper_and_platform_but_not_app_only_profile():
    key = cache.cache_key('grafana', {'source': 'a', 'lock': 'b'}, b'helper', b'action')
    assert key == cache.cache_key('grafana', {'lock': 'b', 'source': 'a'}, b'helper', b'action')
    assert 'grafana-linux-amd64' in key
    for args in [('grafana', {'source': 'changed', 'lock': 'b'}, b'helper', b'action'),
                 ('grafana', {'source': 'a', 'lock': 'b'}, b'changed', b'action'),
                 ('grafana', {'source': 'a', 'lock': 'b'}, b'helper', b'changed'),
                 ('minio', {'source': 'a', 'lock': 'b'}, b'helper', b'action')]:
        assert key != cache.cache_key(*args)


@pytest.mark.parametrize('artifact', ['minio', 'grafana'])
def test_cold_and_hit_always_use_the_same_original_strict_builder(artifact, tmp_path):
    cold = cache.builder_command(artifact, tmp_path, hit=False)
    hit = cache.builder_command(artifact, tmp_path, hit=True)
    assert hit == cold + ['--no-build']
    assert cold[0] == cache.sys.executable and '--prepare' not in cold
    assert Path(cold[2]).name == ('build_minio_otel_20261115.py' if artifact == 'minio'
                                  else 'build_current_grafana_donor.py')


def test_failed_cache_load_does_not_fall_back_to_a_cold_build(tmp_path, monkeypatch):
    archive = tmp_path / 'image.tar.gz'
    archive.write_bytes(b'corrupt')
    calls = []

    def fail(command, **kwargs):
        calls.append(command)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(cache.subprocess, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        cache.execute('minio', tmp_path / 'new-build', archive, hit=True)
    assert len(calls) == 1 and calls[0][:3] == ['docker', 'image', 'load']


def test_explicit_verified_native_inputs_reach_only_minio_original_builder(tmp_path, monkeypatch):
    monkeypatch.setenv('MINIO_NATIVE_INPUT_DIR', str(tmp_path))
    command = cache.builder_command('minio', tmp_path / 'build', hit=False)
    assert command[-2:] == ['--input-dir', str(tmp_path)]
    assert '--input-dir' not in cache.builder_command('grafana', tmp_path / 'build', hit=False)


@pytest.mark.parametrize('artifact', ['minio', 'grafana'])
def test_hit_runs_current_builder_before_accepting_receipt_and_preserves_old_source_label(tmp_path, monkeypatch, artifact):
    archive = tmp_path / 'image.tar.gz'
    archive.write_bytes(b'restored-archive')
    output = tmp_path / 'new-build'
    calls = []
    inputs = {'source': 'actual'}

    def run(command, **kwargs):
        calls.append(command)
        if len(calls) == 2:
            output.mkdir()
            receipt = {'preparation_only': False, 'image_id': 'actual-image', 'config_digest': 'portable',
                       'diff_ids': ['actual-layer'], 'source_inputs': inputs}
            inspection = {'Id': 'actual-image', 'Os': 'linux', 'Architecture': 'amd64',
                          'Config': {'Labels': {'org.opencontainers.image.revision': 'original-source'}}}
            (output / 'build-receipt.json').write_text(json.dumps(receipt))
            (output / 'image-inspect.json').write_text(json.dumps(inspection))

    monkeypatch.setattr(cache.subprocess, 'run', run)
    monkeypatch.setattr(cache, 'source_inputs', lambda artifact: inputs)
    cache.execute(artifact, output, archive, hit=True)
    assert calls[1] == cache.builder_command(artifact, output, hit=True)
    result = json.loads((tmp_path / 'new-build-cache.json').read_bytes())
    assert result['source_revision_label_preserved'] == 'original-source'
    assert result['new_native_compilation_claimed'] is False


def test_pack_contains_only_completed_image_bytes(tmp_path):
    output = tmp_path / 'verified'
    (output / 'actual-payload').mkdir(parents=True)
    (output / 'actual-payload/image.tar').write_bytes(b'closed verified image bytes')
    (output / 'private.env').write_bytes(b'not cached')
    archive = tmp_path / 'image.tar.gz'
    cache.pack(output, archive)
    assert gzip.decompress(archive.read_bytes()) == b'closed verified image bytes'


def test_action_has_exact_restore_and_only_successful_main_push_cache_writes():
    root = Path(__file__).resolve().parents[1]
    action = yaml.safe_load((root / cache.ACTION).read_bytes())
    steps = action['runs']['steps']
    restore = next(s for s in steps if s.get('id') == 'cache')
    assert set(restore['with']) == {'path', 'key'}
    for step in steps:
        assert not step.get('continue-on-error')
        if step.get('uses', '').startswith('actions/cache/save@') or ' pack ' in step.get('run', ''):
            assert step['if'] == ("steps.cache.outputs.cache-hit != 'true' && "
                                  "github.event_name == 'push' && github.ref == 'refs/heads/main'")
    calls = [s for name in ('ci.yml', 'security.yml')
             for job in yaml.safe_load((root / '.github/workflows' / name).read_bytes())['jobs'].values()
             for s in job['steps'] if s.get('uses') == './.github/actions/reviewed-source-image']
    assert [s['with']['artifact'] for s in calls].count('minio') == 1
    assert [s['with']['artifact'] for s in calls].count('grafana') == 2


@pytest.mark.parametrize("hit", [True, False])
def test_grafana_donor_runs_only_on_cache_miss_and_failure_stops_build(tmp_path, monkeypatch, hit):
    archive = tmp_path / 'cached.tar'
    archive.write_bytes(b'cache')
    calls = []

    def run(command, **options):
        calls.append(command)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(cache.subprocess, 'run', run)
    monkeypatch.setattr(cache, 'prefetch_grafana_source', lambda staging: staging / 'source.git')
    monkeypatch.setattr(cache, 'stage_grafana_input', lambda root: root.mkdir())
    monkeypatch.setattr(cache, 'use_retained_busybox', lambda root: None)
    with pytest.raises(subprocess.CalledProcessError):
        cache.execute('grafana', tmp_path / 'output', archive, hit=hit)
    assert len(calls) == 1
    if hit:
        assert calls[0][:3] == ['docker', 'image', 'load']
    else:
        assert 'scripts/build_grafana_source_20261110.py' in calls[0]
        assert '--prepare' in calls[0]


def test_cold_grafana_retries_missing_objects_then_shares_the_checked_repository(tmp_path, monkeypatch):
    attempts = []
    builders = []
    original = sys.argv
    output = tmp_path / 'output'

    def fetch(script, run_name):
        assert run_name == '__main__' and sys.argv[0] == script
        repo = Path(sys.argv[sys.argv.index('--output') + 1])
        evidence = Path(sys.argv[sys.argv.index('--evidence') + 1])
        evidence.mkdir()
        attempts.append(repo)
        if len(attempts) == 1:
            repo.mkdir()
            raise subprocess.TimeoutExpired(['git', '--git-dir', str(repo), 'fetch', 'origin', '--stdin'], 90)
        assert repo.is_dir()

    def run(command, *, cwd, check):
        assert check and sys.argv is original
        assert Path(command[command.index('--source-repository') + 1]) == attempts[0]
        assert attempts[0].is_dir()
        builders.append(command)
        if len(builders) == 2:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(cache.runpy, 'run_path', fetch)
    monkeypatch.setattr(cache.subprocess, 'run', run)
    monkeypatch.setattr(cache, 'stage_grafana_input', lambda root: root.mkdir())
    monkeypatch.setattr(cache, 'use_retained_busybox', lambda root: None)
    with pytest.raises(subprocess.CalledProcessError):
        cache.execute('grafana', output, tmp_path / 'archive', hit=False)
    assert len(attempts) == 2 and attempts[0] == attempts[1] and not attempts[0].exists()
    assert len(builders) == 2 and '--prepare' in builders[0]
    assert builders[1] == cache.builder_command('grafana', output, hit=False) + ['--source-repository', str(attempts[0])]


@pytest.mark.parametrize('failure, count', [
    (subprocess.TimeoutExpired(['git', 'fetch', 'origin', '--stdin'], 90), 2),
    (subprocess.TimeoutExpired(['git', 'fetch', 'origin', 'tag'], 90), 1),
    (subprocess.CalledProcessError(1, ['git', 'fetch', 'origin', '--stdin']), 1),
    (ValueError('Fixed upstream tree identity changed'), 1),
])
def test_failed_prefetch_stops_before_grafana_build(tmp_path, monkeypatch, failure, count):
    attempts = []
    original = sys.argv

    def fail(script, run_name):
        attempts.append(script)
        raise failure

    monkeypatch.setattr(cache.runpy, 'run_path', fail)
    monkeypatch.setattr(cache, 'stage_grafana_input', lambda root: pytest.fail('Donor must not start'))
    with pytest.raises(type(failure)) as error:
        cache.execute('grafana', tmp_path / 'output', tmp_path / 'archive', hit=False)
    assert error.value is failure and len(attempts) == count
    assert sys.argv is original


def test_frozen_grafana_prefetch_still_rejects_other_upstream(tmp_path):
    repo = tmp_path / 'upstream.git'
    subprocess.run(['git', 'init', '--bare', str(repo)], check=True)
    subprocess.run(['git', '--git-dir', str(repo), 'remote', 'add', 'origin', str(tmp_path)], check=True)
    with pytest.raises(ValueError, match='fixed official upstream'):
        cache.prefetch_grafana_source(tmp_path)


def test_grafana_historical_inputs_accept_only_current_release_metadata(tmp_path):
    root = tmp_path / 'source'
    cache.stage_grafana_input(root)
    subprocess.run([sys.executable, '-B', '-c', """
import io
import json
from unittest.mock import patch
from scripts import build_grafana_source_20261110 as donor
from scripts.fetch_grafana_fixed_20261107 import ROOT, common, loader_profile

assert donor.source_inputs() == donor.gate.load_profile()['source_inputs']
profile = loader_profile()
binding = common.authorized_request(ROOT, profile=profile)['binding']
transport = common.load_transport(ROOT, binding, profile=profile)
base = 'https://api.github.com/repos/WangJinyangX/DeepResearch/releases/'
release = dict(id=transport['release_id'], tag_name=profile.release_tag, draft=False,
               published_at='2026-11-07T11:37:42Z', assets=[
                   dict(id=p['asset_id'], name=p['asset_name'], size=p['bytes'], digest=p['remote_digest'],
                        state='uploaded', url=base + 'assets/' + str(p['asset_id'])) for p in transport['parts']])
with patch.object(common, 'build_opener') as opener:
    response = io.BytesIO(json.dumps(release).encode())
    response.getcode = lambda: 200
    opener.return_value.open.return_value = response
    result = common.verify_publication(transport, binding, profile=profile)
    assert result['verified_asset_count'] == len(transport['parts'])
    assert opener.return_value.open.call_args.args[0].full_url == base + str(release['id'])
    release['assets'][0]['url'] = transport['parts'][0]['api_url']
    stale = io.BytesIO(json.dumps(release).encode())
    stale.getcode = lambda: 200
    opener.return_value.open.return_value = stale
    try:
        common.verify_publication(transport, binding, profile=profile)
    except common.FetchError as error:
        assert 'asset metadata' in str(error)
    else:
        raise AssertionError('Old account URL was accepted as live metadata')
"""], cwd=root, check=True)
    cache.use_retained_busybox(root)
    subprocess.run([sys.executable, '-B', '-c', """
from scripts import build_grafana_source_20261110 as donor

reviewed = donor.gate.read(donor.ROOT / donor.gate.PROFILE_PATH)['source_inputs']
actual = donor.source_inputs()
assert actual.keys() == reviewed.keys()
assert [k for k in actual if actual[k] != reviewed[k]] == [donor.gate.DOCKERFILE]
"""], cwd=root, check=True)


def test_changed_current_grafana_entry_changes_cache_key_without_changing_original_subject(monkeypatch):
    initial = cache.cache_key('grafana', {'original-source': 'fixed'}, b'helper', b'action')
    minio = cache.cache_key('minio', {'original-source': 'fixed'}, b'helper', b'action')
    expected_path = cache.ROOT / 'scripts/build_current_grafana_donor.py'
    original = Path.read_bytes

    def changed(path):
        data = original(path)
        return data + b"\n" if path == expected_path else data

    monkeypatch.setattr(Path, 'read_bytes', changed)
    assert cache.cache_key('grafana', {'original-source': 'fixed'}, b'helper', b'action') != initial
    assert cache.cache_key('minio', {'original-source': 'fixed'}, b'helper', b'action') == minio


def test_donor_cache_covers_all_historical_plugin_locks_but_keeps_original_receipt(monkeypatch):
    from scripts import build_current_grafana_donor as donor

    sources = cache.source_inputs('grafana')
    locks = donor.plugin_inputs(cache.ROOT)
    assert len(locks) == 28 and not sources.keys() & locks.keys()
    initial = cache.cache_key('grafana', sources, b'helper', b'action')
    original = Path.read_bytes
    for lock in locks:
        def altered(path, target=cache.ROOT / lock):
            data = original(path)
            return data + b'\n' if path == target else data

        with monkeypatch.context() as change:
            change.setattr(Path, 'read_bytes', altered)
            assert cache.cache_key('grafana', sources, b'helper', b'action') != initial
            with pytest.raises(ValueError, match='plugin lock inventory'):
                donor.check_plugins(donor.plugin_inputs(cache.ROOT), donor.CURRENT_LOCKS)
