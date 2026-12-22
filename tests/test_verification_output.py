import json
import sys
from unittest.mock import patch

import pytest

from scripts import verify_alert_delivery, verify_service_privileges, verify_storage_identity


@pytest.mark.parametrize(('script', 'name', 'args'), [
    (verify_alert_delivery, 'alert-delivery', []),
    (verify_service_privileges, 'privileges', ['--container', 'dr-opt-privileges-test']),
    (verify_storage_identity, 'storage', ['--container', 'dr-opt-storage-test']),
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


@pytest.mark.parametrize('script', [verify_service_privileges, verify_storage_identity])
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
