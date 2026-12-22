import json
import sys
from unittest.mock import patch

import pytest

from scripts.verification import alert_delivery, reliability_postgres, service_privileges, storage_identity
from scripts.verification import usage_postgres


@pytest.mark.parametrize(('script', 'name', 'args'), [
    (alert_delivery, 'alert-delivery', []),
    (service_privileges, 'privileges', ['--container', 'dr-opt-privileges-test']),
    (storage_identity, 'storage', ['--container', 'dr-opt-storage-test']),
])
def test_repeated_checks_keep_history_and_each_new_result(script, name, args, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, 'argv', [script.__name__, *args])
    history = tmp_path / 'docs/evidence/optimization-20261026' / f'{name}-isolated.json'
    history.parent.mkdir(parents=True)
    history.write_bytes(b'original evidence')
    reports = [{'attempt': 1}, {'attempt': 2}]
    with patch.object(script, 'verify', side_effect=reports):
        script.main()
        script.main()
    assert history.read_bytes() == b'original evidence'
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == reports
    files = (tmp_path / '.cache/verification').glob('*.json')
    assert sorted(json.loads(path.read_text(encoding='utf-8'))['attempt'] for path in files) == [1, 2]


@pytest.mark.parametrize('script', [service_privileges, storage_identity])
def test_explicit_output_is_created_once(script, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / 'custom.json'
    monkeypatch.setattr(sys, 'argv', [script.__name__, '--container', 'fixture', '--output', str(path)])
    with patch.object(script, 'verify', return_value={'attempt': 1}) as verify:
        script.main()
        with pytest.raises(FileExistsError):
            script.main()
        verify.assert_called_once_with('fixture')
    assert json.loads(path.read_text(encoding='utf-8')) == {'attempt': 1}


@pytest.fixture
def isolated_reliability_cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ISOLATED_RELIABILITY_PROBE', 'dr-opt-acceptance')
    monkeypatch.setenv('POSTGRES_PASSWORD', 'fixture')
    monkeypatch.setenv('DATABASE_URL', 'unused')
    monkeypatch.setattr(sys, 'argv', [reliability_postgres.__name__])


def test_reliability_defaults_to_stdout_only(isolated_reliability_cli, tmp_path, capsys):
    with patch.object(reliability_postgres, 'verify', return_value={'scope': '隔离'}) as verify:
        reliability_postgres.main()
        verify.assert_awaited_once_with()
    stdout = capsys.readouterr().out
    assert json.loads(stdout) == {'scope': '隔离'} and '隔离' in stdout
    assert not list(tmp_path.iterdir())


def test_reliability_refuses_existing_output_before_initialization(isolated_reliability_cli, tmp_path, capsys):
    path = tmp_path / 'custom' / 'result.json'
    sys.argv.extend(['--output', str(path)])
    with patch.object(reliability_postgres, 'verify', return_value={'attempt': 1}) as verify:
        reliability_postgres.main()
        sys.argv.append('--initialize')
        with patch.object(reliability_postgres.subprocess, 'run', side_effect=AssertionError) as migrate:
            with pytest.raises(FileExistsError):
                reliability_postgres.main()
            migrate.assert_not_called()
        verify.assert_awaited_once_with()
    assert json.loads(path.read_text(encoding='utf-8')) == {'attempt': 1}
    assert json.loads(capsys.readouterr().out) == {'attempt': 1}


def test_reliability_preserves_concurrent_report(isolated_reliability_cli, tmp_path, capsys):
    path = tmp_path / 'race.json'
    sys.argv.extend(['--output', str(path)])

    async def concurrent_result():
        path.write_bytes(b'concurrent report')
        return {'attempt': 2}

    with patch.object(reliability_postgres, 'verify', concurrent_result):
        with pytest.raises(FileExistsError):
            reliability_postgres.main()
    assert path.read_bytes() == b'concurrent report'
    assert not capsys.readouterr().out


@pytest.mark.parametrize('missing', ['ISOLATED_USAGE_PROBE', 'ISOLATED_USAGE_DB_PASSWORD'])
async def test_usage_probe_rejects_ambient_database(missing, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.env').write_text('ISOLATED_USAGE_PROBE=dr-opt-acceptance\nISOLATED_USAGE_DB_PASSWORD=fixture\n')
    monkeypatch.setenv('DATABASE_URL', 'postgresql://dr_python@dr-opt-acceptance/deepresearch')
    monkeypatch.setenv('ISOLATED_USAGE_PROBE', 'dr-opt-acceptance')
    monkeypatch.setenv('ISOLATED_USAGE_DB_PASSWORD', 'fixture')
    monkeypatch.delenv(missing)
    with patch.object(usage_postgres, 'PostgresDatabase') as database:
        with pytest.raises(ValueError, match='marker|ISOLATED_USAGE_DB_PASSWORD'):
            await usage_postgres.verify('author')
        database.assert_not_called()


@pytest.mark.parametrize(('database_name', 'role', 'error'), [
    ('deepresearch', 'dr_python', 'dr_opt_usage'),
    ('dr_opt_usage', 'dr_migrator', 'least-privilege'),
    ('dr_opt_usage', 'dr_python', 'author fixture'),
])
async def test_usage_probe_checks_live_target_before_writes(database_name, role, error, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.env').write_text('USAGE_PERIOD_SECONDS=invalid\n')
    monkeypatch.delenv('USAGE_PERIOD_SECONDS', raising=False)
    monkeypatch.setenv('DATABASE_URL', 'postgresql://dr_python@other/deepresearch')
    monkeypatch.setenv('ISOLATED_USAGE_PROBE', 'dr-opt-acceptance')
    monkeypatch.setenv('ISOLATED_USAGE_DB_PASSWORD', 'fixture@/')
    with patch.object(usage_postgres, 'PostgresDatabase', autospec=True) as database:
        db = database.return_value
        db.one.return_value = {'db_name': database_name, 'role': role}
        db.membership.return_value = None
        with pytest.raises(ValueError, match=error):
            await usage_postgres.verify('author')
        database.assert_called_once_with('postgresql://dr_python:fixture%40%2F@postgres:5432/dr_opt_usage')
        db.connection.assert_not_called()
        db.close.assert_awaited_once()
