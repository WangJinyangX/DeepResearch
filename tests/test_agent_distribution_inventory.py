import csv
import hashlib

import pytest

from scripts.agent_distribution_inventory import inventory, validate


def fixture(tmp_path):
    root = tmp_path / "venv"
    site = root / "lib/python3.11/site-packages"
    dist = site / "demo-1.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text("Name: Demo\nVersion: 1.0\n", encoding="utf-8")
    (dist / "WHEEL").write_text(
        "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n", encoding="utf-8")
    (site / "demo.py").write_bytes(b"ordinary data")
    record = dist / "RECORD"
    with record.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        for path in ("demo.py", "demo-1.0.dist-info/METADATA",
                     "demo-1.0.dist-info/WHEEL", "demo-1.0.dist-info/RECORD"):
            writer.writerow([path, "", ""])
    return root, site, dist, record


def test_inventory_matches_actual_bytes_not_stale_record(tmp_path):
    root, site, dist, _ = fixture(tmp_path)
    first = inventory(root, site)
    validate(first)
    assert first[0]["name"] == "demo"
    assert first[0]["version"] == "1.0"
    assert first[0]["wheel_tags"] == ["py3-none-any"]
    assert first[0]["record_files"] == 4
    assert first[0]["metadata_sha256"] == hashlib.sha256(
        (dist / "METADATA").read_bytes()).hexdigest()
    (site / "demo.py").write_bytes(b"updated ordinary data")
    second = inventory(root, site)
    assert first[0]["record_sha256"] == second[0]["record_sha256"]
    assert first[0]["actual_record_payload_sha256"] != second[0]["actual_record_payload_sha256"]


@pytest.mark.parametrize("path", ["absent.py", "../../../../outside.txt", "demo.py"])
def test_invalid_record_rejected(tmp_path, path):
    root, site, _, record = fixture(tmp_path)
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    with record.open("a", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerow([path, "", ""])
    with pytest.raises((ValueError, FileNotFoundError)):
        inventory(root, site)


def test_metadata_must_be_allowlisted(tmp_path):
    root, site, dist, _ = fixture(tmp_path)
    (dist / "METADATA").write_text("Name: demo/path\nVersion: 1.0\n", encoding="utf-8")
    with pytest.raises(ValueError):
        inventory(root, site)


def test_host_rejects_unknown_output_field(tmp_path):
    root, site, _, _ = fixture(tmp_path)
    result = inventory(root, site)
    result[0]["unapproved"] = "not allowed"
    with pytest.raises(ValueError):
        validate(result)
