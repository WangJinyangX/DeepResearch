import hashlib
import json
from pathlib import Path

import pytest
import yaml

from scripts import agent_native_file_inventory as inventory
from scripts import agent_passive_receipt as passive


def selected_fixture(tmp_path):
    for name in ("first.so", "second.so"):
        (tmp_path / name).write_bytes(b"\x7fELF" + name.encode())
    (tmp_path / "not-native.so").write_bytes(b"ordinary file")
    (tmp_path / ".hidden.so").write_bytes(b"\x7fELF")
    roots = (str(tmp_path),)
    rows = inventory.native_rows(roots)
    paths = sorted(hashlib.sha256(row["path"].encode()).hexdigest() for row in rows)
    return roots, rows, inventory.canonical(paths)


def test_exact_native_selection_matches_existing_passive_gate_and_omits_path(tmp_path):
    roots, rows, path_set = selected_fixture(tmp_path)
    result = inventory.opaque_inventory(rows, expected_count=2, expected_path_set=path_set)
    assert passive.closure(roots, python=False) == {"files": 2, "sha256": result["native_sha256"]}
    assert all(set(row) == {"path_sha256", "content_sha256"} for row in result["rows"])
    assert "first.so" not in json.dumps(result) and str(tmp_path) not in json.dumps(result)
    assert result["path_set_sha256"] == path_set


@pytest.mark.parametrize("mutation", ["add", "remove", "replace"])
def test_changed_native_path_set_is_not_emitted(tmp_path, mutation):
    roots, rows, path_set = selected_fixture(tmp_path)
    if mutation in {"remove", "replace"}:
        (tmp_path / "first.so").unlink()
    if mutation in {"add", "replace"}:
        (tmp_path / "new.so").write_bytes(b"\x7fELF")
    with pytest.raises(ValueError, match="identity or shape differs"):
        inventory.opaque_inventory(inventory.native_rows(roots), expected_count=len(rows), expected_path_set=path_set)


@pytest.mark.parametrize("mutation", ["row-content", "raw-path", "wrong-aggregate", "wrong-path-set", "duplicate"])
def test_host_rejects_changed_or_raw_inventory(tmp_path, monkeypatch, mutation):
    _, rows, path_set = selected_fixture(tmp_path)
    monkeypatch.setattr(inventory, "EXPECTED_FILES", 2)
    monkeypatch.setattr(inventory, "EXPECTED_PATH_SET_SHA256", path_set)
    report = inventory.opaque_inventory(rows, expected_count=2, expected_path_set=path_set)
    native = {"files": 2, "sha256": report["native_sha256"]}
    assert inventory.validate_inventory(report, native) == report
    if mutation == "row-content":
        report["rows"][0]["content_sha256"] = "0" * 64
    elif mutation == "raw-path":
        report["rows"][0]["path"] = "unapproved"
    elif mutation == "wrong-aggregate":
        report["native_sha256"] = "0" * 64
    elif mutation == "wrong-path-set":
        report["path_set_sha256"] = "0" * 64
    else:
        report["rows"][1] = dict(report["rows"][0])
    with pytest.raises(ValueError, match="identity or shape differs"):
        inventory.validate_inventory(report, native)


def test_current_same_build_passive_receipt_and_original_gate_contract():
    source, tree, run_id, attempt, image, layers = "a" * 40, "b" * 40, "1", "1", "sha256:" + "c" * 64, "d" * 64
    passive_receipt = {"source": source, "tree": tree, "run_id": run_id, "run_attempt": attempt,
                       "image": image, "layers_sha256": layers, "approval": False,
                       "closures": {"native_selected": {"files": 513, "sha256": "e" * 64}}}
    assert inventory.validate_passive(passive_receipt, source, tree, run_id, attempt, image, layers) == {
        "files": 513, "sha256": "e" * 64}
    for name in ("source", "tree", "run_id", "run_attempt", "image", "layers_sha256"):
        bad = passive_receipt | {name: "wrong"}
        with pytest.raises(ValueError, match="identity or shape differs"):
            inventory.validate_passive(bad, source, tree, run_id, attempt, image, layers)
    with pytest.raises(ValueError, match="identity or shape differs"):
        inventory.validate_passive(passive_receipt | {"approval": True}, source, tree, run_id, attempt, image, layers)
    root = Path(__file__).resolve().parents[1]
    steps = yaml.safe_load((root / ".github/workflows/security.yml").read_text())["jobs"]["application-image-scan"]["steps"]
    original = next(i for i, step in enumerate(steps) if step.get("name") == "Verify every Agent finding and the complete rebuilt runtime")
    collect = next(i for i, step in enumerate(steps) if step.get("id") == "agent-native-file-inventory")
    upload = next(i for i, step in enumerate(steps) if step.get("name") == "Upload fixed native file correspondence")
    assert original < collect < upload
    assert steps[original]["if"] == "matrix.name == 'agent'" and not steps[original].get("continue-on-error")
    assert "--review-profile agent-openssl-psycopg-20261225-sqlite-verified-source-followup" in steps[original]["run"]
    assert steps[collect]["if"] == (
        "always() && !cancelled() && matrix.name == 'agent' && steps.standard-build.outcome == 'success' "
        "&& steps.agent-passive-receipt.outcome == 'success'")
    assert steps[upload]["if"] == "always() && !cancelled() && matrix.name == 'agent' && steps.agent-native-file-inventory.outcome == 'success'"
    assert steps[upload]["with"]["path"] == inventory.OUTPUT.as_posix()
    assert steps[upload]["with"]["if-no-files-found"] == "error"

def test_host_collection_uses_same_immutable_read_only_image_and_exact_output(tmp_path, monkeypatch):
    _, rows, path_set = selected_fixture(tmp_path)
    monkeypatch.setattr(inventory, "EXPECTED_FILES", 2)
    monkeypatch.setattr(inventory, "EXPECTED_PATH_SET_SHA256", path_set)
    part = inventory.opaque_inventory(rows, expected_count=2, expected_path_set=path_set)
    source, tree, job, attempt = "a" * 40, "b" * 40, "1", "1"
    image, layers = "sha256:" + "c" * 64, ["sha256:" + "d" * 64]
    identity = {"image": image, "layers": layers}
    passive_receipt = {"source": source, "tree": tree, "run_id": job, "run_attempt": attempt,
                       "image": image, "layers_sha256": passive.canonical(layers), "approval": False,
                       "closures": {"native_selected": {"files": 2, "sha256": part["native_sha256"]}}}
    receipt = tmp_path / "passive.json"
    receipt.write_text(json.dumps(passive_receipt), encoding="utf-8")
    output = tmp_path / "inventory.json"
    lock = tmp_path / "uv.lock"
    lock.write_bytes(b"exact frozen lock")
    monkeypatch.setattr(inventory, "LOCK", lock)
    monkeypatch.setattr(inventory, "EXPECTED_LOCK_SHA256", hashlib.sha256(lock.read_bytes()).hexdigest())
    monkeypatch.setattr(inventory, "PASSIVE", receipt)
    monkeypatch.setattr(inventory, "OUTPUT", output)
    monkeypatch.setattr(passive, "checkout_identity", lambda: (source, tree, job, attempt))
    monkeypatch.setattr(passive, "identity", lambda reference: identity if reference == passive.IMAGE else None)
    def run(*args, stdin):
        assert args[-6:] == (image, "-I", "-S", "-B", "-", "--inside")
        assert "--read-only" in args and args[args.index("--network") + 1] == "none"
        assert args[args.index("--pull") + 1] == "never"
        assert args[args.index("--user") + 1] == "10001:10001"
        assert args[args.index("--cap-drop") + 1] == "ALL"
        assert "--mount" not in args and "-v" not in args
        assert stdin == Path(inventory.__file__).read_bytes()
        return json.dumps(part).encode()
    monkeypatch.setattr(passive, "run", run)
    monkeypatch.setattr(passive, "recheck_image", lambda before: None if before == identity else pytest.fail("wrong image"))
    inventory.collect()
    result = json.loads(output.read_bytes())
    assert result["approval"] is False and result["native_inventory"] == part
    assert set(result) == {"purpose", "scope", "source", "tree", "run_id", "run_attempt", "image",
                           "layers_sha256", "baseline_native_sha256", "baseline_files", "baseline_path_set_sha256",
                           "expected_lock_sha256", "native_inventory", "approval"}
    assert set(result["native_inventory"]) == {"files", "native_sha256", "path_set_sha256", "opaque_rows_sha256", "rows"}
    assert all(set(row) == {"path_sha256", "content_sha256"} for row in result["native_inventory"]["rows"])
    with pytest.raises(FileExistsError):
        inventory.collect()

def test_wrong_dependency_lock_is_rejected_before_docker(tmp_path, monkeypatch):
    lock = tmp_path / "uv.lock"
    lock.write_text("different lock", encoding="utf-8")
    monkeypatch.setattr(inventory, "LOCK", lock)
    monkeypatch.setattr(passive, "checkout_identity", lambda: pytest.fail("must not start collection"))
    with pytest.raises(ValueError, match="identity or shape differs"):
        inventory.collect()
