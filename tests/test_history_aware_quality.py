"""Check the full offline quality invocation and confidential proof-only status."""
from __future__ import annotations

import ast
import ipaddress
import shlex
from pathlib import Path
import subprocess
import tempfile

import pytest
import yaml

from scripts.run_history_aware_quality import ORIGINAL_PYTEST_ARGS, RUNNER, public_test_status

ROOT = Path(__file__).resolve().parents[1]


def test_quality_step_keeps_original_full_pytest_and_required_history():
    doc = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    quality = doc["jobs"]["quality"]["steps"]
    checkout = next(s for s in quality if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["fetch-tags"] is True
    matches = [s for s in quality if s.get("run") == "uv run python scripts/run_history_aware_quality.py"]
    assert len(matches) == 1
    assert matches[0].get("if") is None and not matches[0].get("continue-on-error")
    assert ORIGINAL_PYTEST_ARGS == ("-q", "--tb=line")
    tree = ast.parse(RUNNER)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "main"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "pytest"]
    assert len(calls) == 1
    assert isinstance(calls[0].args[0], ast.Call)
    assert ast.unparse(calls[0].args[0]) == "list(sys.argv[4:])"
    # The three preceding runner arguments are the actual/proof/fixture roots,
    # not test filters. Cache lookup must be outside the raw historical view.
    assert 'quality_test_proof_context(Path(sys.argv[2]), root, Path(sys.argv[3]))' in RUNNER
    assert 'sys.pycache_prefix' in RUNNER


def test_status_prints_failure_identity_but_not_historical_values():
    raw = b"FAILED tests/test_example.py::test_scope[private-value] - historical value must not be printed"
    assert public_test_status(raw) == "FAILED tests/test_example.py::test_scope"
    assert public_test_status(b"private internal raw review contents") is None
    assert public_test_status(b"12 passed, 1 failed in 5.20s") == "12 passed, 1 failed in 5.20s"
    assert public_test_status(b"....F.. [ 50%]") == "....F.. [ 50%]"


def test_real_shallow_clone_cannot_supply_pinned_history_but_full_clone_can():
    # Synthetic local commits only; no external network, real repository access,
    # private data, or vulnerability reproduction.
    import test_historical_evidence as fixture

    base = fixture.HistoryContract()
    base.setUp()
    try:
        with tempfile.TemporaryDirectory(prefix="historical-checkout-contract-") as temp:
            root = Path(temp)
            shallow = root / "shallow"
            full = root / "full"
            source = str(base.root)
            for path, args in ((shallow, ("--no-local", "--depth=1")), (full, ("--no-local",))):
                subprocess.run(
                    ["git", "-c", "core.autocrlf=false", "clone", "--quiet", *args, source, str(path)],
                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
            assert fixture.git(shallow, "rev-parse", "--is-shallow-repository") == "true"
            assert fixture.git(full, "rev-parse", "--is-shallow-repository") == "false"
            def verify(path):
                return fixture.H.ExactHistory(
                    path, source_commit=base.source, source_tree=base.tree,
                    manifest_path=base.manifest,
                    manifest_sha256=fixture.sha(base.manifest_bytes),
                    projection_rows=2, historical_rows=1,
                )
            with pytest.raises(fixture.H.HistoryVerificationError):
                verify(shallow)
            history = verify(full)
            assert history.verify_all() == {"projection_count": 2, "historical_proof_count": 1}
            assert history.original_bytes(base.history, fixture.sha(base.old)) == base.old
    finally:
        base.doCleanups()


def test_windows_native_subprocess_audit_preserves_original_forbidden_operations():
    # Only synthetic audit event arguments, never start a process or send data.
    tree = ast.parse(RUNNER)
    audit = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "audit")
    namespace = {"Path": Path, "ipaddress": ipaddress, "shlex": shlex}
    exec(compile(ast.Module(body=[audit], type_ignores=[]), "synthetic-audit", "exec"), namespace)
    check = namespace["audit"]
    check("subprocess.Popen", ("git", ["git", "rev-parse", "HEAD"], None, {}))
    check("subprocess.Popen", (None, 'git rev-parse HEAD', None, {}))
    check("subprocess.Popen", (None, '"Q:/Synthetic Tool/docker.exe" compose config --format json', None, {}))
    check("subprocess.Popen", (None, ["docker", "compose", "config", "--format", "json"], None, {}))
    check("subprocess.Popen", (None, ["docker", "compose", "--env-file", "empty.env", "-f", "compose.yaml",
                                      "-p", "dr-ci-inventory", "config", "--format", "json"], None, {}))
    check("subprocess.Popen", (None, ["docker", "compose", "--project-directory", "fixture", "--env-file",
                                      ".env.example", "--profile", "*", "-f", "compose.yaml", "-f", "overlay.yaml",
                                      "config", "--format", "json"], None, {}))
    for command in ('"Q:/Synthetic Tool/docker.exe" build .',
                    r'"Q:\Synthetic Tool\docker.exe" build .',
                    'docker compose up', 'docker compose config',
                    'docker compose config --format json --output synthetic-file',
                    'docker --context synthetic compose config --format json',
                    'docker compose --env-file config up --format json',
                    'docker compose --unknown fixture config --format json',
                    'podman compose config --format json',
                    'docker compose -f --profile config --format json',
                    'curl harmless.invalid',
                    ["wget", "harmless.invalid"], "unterminated \"", None, []):
        with pytest.raises(RuntimeError):
            check("subprocess.Popen", (None, command, None, {}))
