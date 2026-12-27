"""A stale approval must never skip a required quality or accounting step."""
import json
from pathlib import Path

import pytest
import yaml

from scripts.write_delivery_receipt import write_receipt

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("marker", [
    {"quality_evidence": "reused", "target_sha": "a" * 40},
    {"quality_evidence": "reused", "target_sha": "b" * 40},
    {"source_sha": "c" * 40, "summary": {"passed": True}},
    {},
    None,
])
def test_previous_answers_never_authorize_a_current_run(tmp_path, marker):
    output = tmp_path / ".cache/eval"
    output.mkdir(parents=True)
    if marker is None:
        (output / "reused-source").mkdir()
    else:
        (output / "quality-reuse.json").write_text(json.dumps(marker), encoding="utf-8")
    run = {"GITHUB_SHA": "a" * 40, "GITHUB_SERVER_URL": "https://github.com",
           "GITHUB_REPOSITORY": "example/project", "GITHUB_RUN_ID": "123", "EVALUATION_JOB_STATUS": "success"}
    with pytest.raises(ValueError, match="cannot reuse"):
        write_receipt(tmp_path, run)
    recorded = json.loads((output / "delivery.json").read_bytes())
    assert recorded["receipt_status"] == recorded["ci_receipt"]["quality_evidence"] == "invalid-reuse"
    assert "historical_deployment_reference" not in recorded


def test_manual_run_unconditionally_requires_budget_runtime_and_paid_stages():
    workflow = yaml.load((ROOT / ".github/workflows/answer-quality.yml").read_bytes(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"workflow_dispatch"}
    steps = workflow["jobs"]["answer-quality"]["steps"]
    for command, count in [
        ("reconcile_ci_budget.py reconcile --accounting-only", 1),
        ("check_ci_evaluation_budget.py", 1),
        ("--file backend/Dockerfile", 1),
        ("run_ci_evaluation.py preflight", 1),
        ("reconcile_ci_budget.py bind", 1),
        ("reconcile_ci_budget.py gate", 1),
        ("reconcile_ci_budget.py start", 1),
        ("run_ci_evaluation.py paid", 4),
    ]:
        matches = [step for step in steps if command in step.get("run", "")]
        assert len(matches) == count
        assert all("if" not in step and not step.get("continue-on-error") for step in matches)
    seal, = [step for step in steps if "reconcile_ci_budget.py seal" in step.get("run", "")]
    assert seal["if"] == "always() && steps.cumulative-ledger.outcome == 'success'"
