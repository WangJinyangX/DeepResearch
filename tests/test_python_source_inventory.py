"""Raw inventory checks run on both full current locks, without invoking the scanner."""
from copy import deepcopy
from pathlib import Path
import shutil
import tomllib

import pytest

from scripts.python_source_inventory import reviewed_pillow_source, verify_source_inventory


ROOT = Path(__file__).resolve().parents[1]
CARGO = "deployment/vendors/meteorjson-3.13.0/Cargo.lock"
PILLOW = "deployment/vendors/pillow-13.0.0/pillow-13.0.0.tar.gz"


@pytest.fixture
def scan():
    results = []
    for target, kind, ecosystem in (("uv.lock", "uv", "pypi"), (CARGO, "cargo", "cargo")):
        packages = tomllib.loads((ROOT / target).read_text("utf-8"))["package"]
        rows = []
        for package in reversed(packages):
            name, version = package["name"], package["version"]
            rows.append({"Name": name, "Version": version, "ID": f"{name}@{version}",
                         "Identifier": {"PURL": f"pkg:{ecosystem}/{name}@{version}"}})
        results.append({"Target": target, "Class": "lang-pkgs", "Type": kind, "Packages": rows})
    results[0]["Vulnerabilities"] = [{
        "VulnerabilityID": "CVE-2026-137940", "DataSource": {"ID": "ghsa"},
        "Severity": "MEDIUM", "Status": "affected",
        "PkgName": "pillow", "InstalledVersion": "13.0.0", "PkgID": "pillow@13.0.0",
        "PkgIdentifier": {"PURL": "pkg:pypi/pillow@13.0.0"},
    }]
    return {"Results": results}


def test_complete_source_inventories_preserve_raw_report(scan):
    original = deepcopy(scan)
    assert verify_source_inventory(ROOT, scan) == {
        "uv.lock": "90c7fc8504ddec52bb3f5d509e2883b7365b292c532384f453de580e28e5e84b",
        CARGO: "20933bf69d09669121d409320e16abf433f7116f99d63a72e299002c7fb5f3a0",
    }
    assert scan == original


@pytest.mark.parametrize("name, old_version", [
    ("cryptography", "50.0.1"),
    ("pydantic", "2.13.5"), ("pydantic-core", "2.46.5"), ("ruff", "0.16.6"),
])
def test_matching_identity_from_previous_lock_is_rejected(scan, name, old_version):
    package = next(p for p in scan["Results"][0]["Packages"] if p["Name"] == name)
    identity = f"{name}@{old_version}"
    package.update(Version=old_version, ID=identity, Identifier={"PURL": f"pkg:pypi/{identity}"})
    with pytest.raises(ValueError, match="inventory"):
        verify_source_inventory(ROOT, scan)


@pytest.mark.parametrize("index, name", [
    (0, "meteorjson"), (0, "pillow"), (0, "numpy"), (0, "ruff"), (0, "deepresearch-workspace"),
    (1, "pyo3-ffi"), (1, "meteorjson"),
])
def test_no_missing_packages_even_for_a_second_version_or_dev_dependency(scan, index, name):
    packages = scan["Results"][index]["Packages"]
    packages.remove(next(p for p in packages if p["Name"] == name))
    with pytest.raises(ValueError, match="inventory"):
        verify_source_inventory(ROOT, scan)


@pytest.mark.parametrize("change", ["duplicate", "version", "extra", "purl", "id", "finding"])
def test_raw_inventory_rejects_identity_drift(scan, change):
    result = scan["Results"][0]
    packages = result["Packages"]
    source = next(p for p in packages if p["Name"] == "meteorjson")
    if change == "duplicate":
        packages.append(source)
    elif change == "version":
        source.update(Version="3.13.1", ID="meteorjson@3.13.1", Identifier={"PURL": "pkg:pypi/meteorjson@3.13.1"})
    elif change == "extra":
        packages.append({"Name": "extra", "Version": "1", "ID": "extra@1", "Identifier": {"PURL": "pkg:pypi/extra@1"}})
    elif change == "purl":
        source["Identifier"]["PURL"] = "pkg:cargo/meteorjson@3.13.0"
    elif change == "id":
        source.pop("ID")
    else:
        result["Vulnerabilities"][0].pop("PkgIdentifier")
    with pytest.raises(ValueError, match="inventory|identity"):
        verify_source_inventory(ROOT, scan)


@pytest.mark.parametrize("change", ["missing", "duplicate", "moved", "wrong_type"])
def test_raw_cargo_target_is_bound_to_the_exported_lock(scan, change):
    results = scan["Results"]
    if change == "missing":
        results.pop()
    elif change == "duplicate":
        results.append(results[-1])
    elif change == "moved":
        results[-1]["Target"] = "Cargo.lock"
    else:
        results[-1]["Type"] = "gomod"
    with pytest.raises(ValueError, match="raw cargo inventory"):
        verify_source_inventory(ROOT, scan)


@pytest.fixture
def exported(tmp_path):
    root = tmp_path / "source"
    for name in ("pyproject.toml", "uv.lock", CARGO, PILLOW,
                 "deployment/vendors/pillow-13.0.0/build.py", "deployment/vendors/pillow-13.0.0/src/_imagingmath.c",
                 "deployment/vendors/pillow-13.0.0/wheels.json",
                 "deployment/vendors/meteorjson-3.13.0/meteorjson-3.13.0.tar.gz"):
        target = root / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, target)
    return root


@pytest.mark.parametrize("path, issue", [
    ("pyproject.toml", "path sources"), ("uv.lock", "path requirements"),
    (PILLOW, "locked source archive"), (CARGO, "Exported Cargo.lock"),
    ("deployment/vendors/pillow-13.0.0/wheels.json", "Exported wheels.json"),
])
def test_source_consistency_is_checked_in_the_given_export(exported, scan, path, issue):
    target = exported / path
    original = target.read_bytes()
    if path in ("pyproject.toml", "uv.lock"):
        target.write_bytes(original.replace(PILLOW.encode(), b"pillow-13.0.0.tar.gz", 1))
    else:
        target.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match=issue):
        verify_source_inventory(exported, scan)


def test_same_version_registry_fallback_is_not_a_valid_source(exported, scan):
    target = exported / "uv.lock"
    content = target.read_text("utf-8")
    source = 'source = { path = "' + PILLOW + '" }'
    target.write_text(content.replace(source, 'source = { registry = "https://pypi.org/simple" }'), "utf-8")
    with pytest.raises(ValueError, match="pillow path"):
        verify_source_inventory(exported, scan)


def test_backport_keeps_the_exact_raw_manifest_finding(exported, scan):
    original = deepcopy(scan)
    assert reviewed_pillow_source(exported, scan) == {
        "id": "CVE-2026-137940", "target": "uv.lock", "version": "13.0.0",
        "package": "pillow", "severity": "MEDIUM",
    }
    assert scan == original


@pytest.mark.parametrize("field, value", [
    ("VulnerabilityID", "other"), ("InstalledVersion", "13.1.0"), ("Severity", "HIGH"),
    ("Status", "fixed"), ("FixedVersion", "13.1.0"), ("DataSource", {"ID": "other"}),
])
def test_backport_requires_review_when_advisory_changes(scan, field, value):
    scan["Results"][0]["Vulnerabilities"][0][field] = value
    with pytest.raises(ValueError, match="Pillow advisory"):
        reviewed_pillow_source(ROOT, scan)


@pytest.mark.parametrize("name", ["src/_imagingmath.c", "build.py", "pillow-13.0.0.tar.gz"])
def test_backport_cannot_be_applied_to_different_code(exported, scan, name):
    target = exported / "deployment/vendors/pillow-13.0.0" / name
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="ImageMath backport input changed"):
        reviewed_pillow_source(exported, scan)


@pytest.mark.parametrize("path", ["pyproject.toml", "uv.lock"])
def test_backport_rejects_unreviewed_workspace_source_input(exported, scan, path):
    target = exported / path
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="ImageMath backport input changed"):
        reviewed_pillow_source(exported, scan)

def test_psycopg_old_binary_source_inventory_is_not_the_current_lock(scan):
    result = next(result for result in scan["Results"] if result["Target"] == "uv.lock")
    previous = [item for item in result["Packages"] if item["Name"] in {"psycopg", "psycopg-binary"}]
    assert len(previous) == 2 and all(item["Version"] == "3.3.11" for item in previous)
    for item in previous:
        item["Version"] = "3.3.5"
        item["ID"] = item["Name"] + "@3.3.5"
        item["Identifier"]["PURL"] = "pkg:pypi/" + item["ID"]
    with pytest.raises(ValueError, match="Incomplete or unexpected package inventory"):
        verify_source_inventory(ROOT, scan)
