"""Cold Grafana inputs must reproduce the frozen source rather than current locks."""
import hashlib
import io
import json
import subprocess
import zipfile

import pytest

from scripts import build_go_otel_security_20261114 as builder


def test_retained_revision_contains_the_complete_frozen_build_inputs():
    profile = builder.common.prior_profile(builder.ROOT)
    archive = subprocess.check_output([
        'git', 'archive', '--format=zip', builder.RETAINED_20261112_SOURCE,
        '--', *profile['source_inputs'],
    ], cwd=builder.ROOT)
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        for name, expected in profile['source_inputs'].items():
            assert hashlib.sha256(source.read(name)).hexdigest() == expected
        script = source.read('scripts/build_go_stdlib_security_20261112.py')
        assert b'build_historical_grafana_input(output, snapshot(ROOT))' in script


@pytest.mark.parametrize('failed', [False, True])
def test_retained_build_uses_clean_ancestor_and_keeps_failure_diagnostics(tmp_path, monkeypatch, failed):
    from scripts import build_current_grafana_donor as current

    profile = builder.common.prior_profile(builder.ROOT)
    revision = builder.RETAINED_20261112_SOURCE
    output = tmp_path / 'retained-20261112-build'
    output.mkdir()
    before = subprocess.check_output(['git', 'worktree', 'list', '--porcelain'], cwd=builder.ROOT)
    calls = []

    def logged(command, target, name):
        calls.append(command)
        assert target == output and name == 'build'
        assert command[-1] == str(output / 'context')
        assert command[-2] == str(output / 'context' / profile['dockerfile'])
        assert 'PROJECT_SOURCE_REVISION=' + revision + '+uncommitted-validation-inputs' in command
        (target / 'build.log').write_bytes(b'actual compiler output\n')
        if failed:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(builder, 'logged', logged)
    if failed:
        with pytest.raises(subprocess.CalledProcessError):
            current.build_from_inputs(output, {}, profile, revision, retained=True)
    else:
        current.build_from_inputs(output, {}, profile, revision, retained=True)
    record = json.loads((output / 'input-manifest.json').read_bytes())
    assert record['revision'] == revision
    assert record['input_only'] and record['new_runtime_approved'] is False
    assert (output / 'build.log').read_bytes() == b'actual compiler output\n'
    assert not (output / 'large.tar').exists()
    context = output / 'context'
    assert not (context / '.git').exists()
    assert len(record['inputs']) == len(profile['source_inputs']) + 28
    for name, digest in record['inputs'].items():
        assert hashlib.sha256((context / name).read_bytes()).hexdigest() == digest
    changed = context / current.PLUGIN_ROOT / 'loki/go.mod'
    assert changed.read_bytes() != (builder.ROOT / current.PLUGIN_ROOT / 'loki/go.mod').read_bytes()
    changed.write_bytes(b'unreviewed change\n')
    with pytest.raises(ValueError, match='staged source changed'):
        current.verify_staged(context, record['inputs'])
    assert len(calls) == 1
    assert subprocess.check_output(['git', 'worktree', 'list', '--porcelain'], cwd=builder.ROOT) == before


def test_current_context_uses_its_own_plugin_graph_and_rejects_extra_files(tmp_path):
    from scripts import build_current_grafana_donor as current

    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=builder.ROOT).decode().strip()
    sources = builder.source_inputs('grafana')
    dest = tmp_path / 'current'
    expected = current.stage_inputs(revision, sources, dest, retained=False)
    assert expected == sources | current.plugin_inputs(builder.ROOT)
    assert len(expected) == len(sources) + 28
    current.verify_staged(dest, expected)
    (dest / '.local').mkdir()
    (dest / '.local' / 'fixture').write_bytes(b'unrelated')
    with pytest.raises(ValueError, match='staged source changed'):
        current.verify_staged(dest, expected)
    with pytest.raises(ValueError, match='Unexpected retained'):
        current.stage_inputs(revision, sources, tmp_path / 'other', retained=True)
