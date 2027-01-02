"""Exact source-only backend continuation must retain the historical inventory chain."""
import json
from pathlib import Path
import shutil

import pytest

from scripts import check_grafana_source_scan_20261121 as gate


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def reviewed_backend(tmp_path):
    paths = (gate.BACKEND_INVENTORY_REVIEW, gate.BACKEND_INVENTORY_CONTINUATION,
             gate.BACKEND_PLUGIN_INVENTORY, "business-backend/pom.xml")
    for name in paths:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    previous = json.loads((tmp_path / gate.BACKEND_INVENTORY_REVIEW).read_bytes())
    actual = {previous["target"]: "7c8971c5ef0e3599db4f47e32406d1e569dee1faba30e9818cd2e12ec43e6773"}
    observed = {"target_inventory_sha256": actual, "findings": []}
    inventories = {previous["target"]: previous["previous_inventory_sha256"]}
    return tmp_path, inventories, observed, previous


def test_exact_backend_parent_maintenance_continuation(reviewed_backend):
    root, inventories, observed, previous = reviewed_backend
    target, digest = gate.reviewed_backend_inventory(root, inventories, observed)
    assert target == previous["target"]
    assert digest == observed["target_inventory_sha256"][target]
    assert inventories[target] == previous["previous_inventory_sha256"]


@pytest.mark.parametrize("change", ["previous_review", "continuation", "plugins", "pom", "old_inventory",
                                    "new_inventory", "finding"])
def test_backend_source_continuation_does_not_waive_or_accept_changed_data(reviewed_backend, change):
    root, inventories, observed, previous = reviewed_backend
    target = previous["target"]
    if change in ("previous_review", "continuation", "plugins", "pom"):
        name = {"previous_review": gate.BACKEND_INVENTORY_REVIEW,
                "continuation": gate.BACKEND_INVENTORY_CONTINUATION,
                "plugins": gate.BACKEND_PLUGIN_INVENTORY, "pom": target}[change]
        path = root / name
        path.write_bytes(path.read_bytes() + b"\n")
    elif change == "old_inventory":
        inventories[target] = "0" * 64
    elif change == "new_inventory":
        observed["target_inventory_sha256"][target] = "1" * 64
    else:
        observed["findings"] = [{"target": target}]
    with pytest.raises(ValueError, match="inventory|POM|finding"):
        gate.reviewed_backend_inventory(root, inventories, observed)


def test_previous_pom_digest_is_stale_even_with_identical_inventory(reviewed_backend, monkeypatch):
    root, inventories, observed, previous = reviewed_backend
    digest = gate.current.digest
    old = json.loads((root / gate.BACKEND_INVENTORY_CONTINUATION).read_bytes())
    pom = root / previous["target"]
    monkeypatch.setattr(gate.current, "digest", lambda path: old["pom_sha256"] if path == pom else digest(path))
    with pytest.raises(ValueError, match="POM"):
        gate.reviewed_backend_inventory(root, inventories, observed)
