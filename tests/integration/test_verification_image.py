"""Check the image consumed by the integration job, including its optional drill and load helpers."""
import hashlib
import json
import os
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(os.getenv("INTEGRATION") != "1", reason="Run in the isolated verification image")


def test_verification_image_preserves_the_app_and_only_adds_component_inputs():
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "source-fingerprint.json").read_bytes())
    assert {"alembic.ini", "pyproject.toml", "uv.lock", "backend/worker.py"} <= manifest.keys()
    assert "backend/core/research_command_contract.json" in manifest
    assert "backend/Dockerfile" not in manifest
    assert not (root / "backend/Dockerfile").exists()
    for name, digest in manifest.items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name

    files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    added = files - manifest.keys() - {"source-fingerprint.json"}
    expected = {
        "scripts/component_fixture.py",
        "scripts/component_probe.py",
        "scripts/load_business.py",
        "scripts/check_postgres_lexical.py",
        "scripts/production_load.py",
        "eval/research_closure_cases.json",
        "tests/conftest.py",
        "tests/integration/test_components.py",
        "tests/integration/test_postgres_lexical.py",
        "tests/integration/test_verification_image.py",
    }
    assert not expected - added, f"Missing verification inputs: {sorted(expected - added)}"
    # Report only a count in case a local path has accidentally entered the image.
    if added - expected:
        pytest.fail(f"Unexpected files in verification image: {len(added - expected)}")
    # component_fixture tolerates a missing corpus by returning empty data.
    corpus = json.loads((root / "eval/research_closure_cases.json").read_bytes())
    assert corpus["cases"] and corpus["sources"]
