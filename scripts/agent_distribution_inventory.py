"""Allowlisted installed Python distribution inventory; never a release approval."""

from __future__ import annotations

import csv
from email import policy
from email.parser import BytesParser
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys

OUTPUT = Path(".cache/eval/agent-distribution-inventory.json")
VENV = Path("/opt/venv")
SITE = VENV / "lib/python3.11/site-packages"
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?\Z")
VERSION = re.compile(r"[A-Za-z0-9.!+_-]{1,128}\Z")
TAG = re.compile(r"[A-Za-z0-9_.]+-[A-Za-z0-9_.]+-[A-Za-z0-9_.]+\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
FIELDS = {"name", "version", "wheel_tags", "purelib", "metadata_sha256",
          "wheel_sha256", "record_sha256", "record_files", "record_bytes",
          "actual_record_payload_sha256"}


def require(condition):
    if not condition:
        raise ValueError("Invalid installed distribution inventory")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def metadata_value(data, key):
    values = BytesParser(policy=policy.compat32).parsebytes(data).get_all(key, [])
    require(len(values) == 1 and isinstance(values[0], str))
    return values[0]


def confined(root, target):
    resolved = target.resolve(strict=True)
    require(resolved.is_relative_to(root) and resolved.is_file())
    return resolved


def digest_file(path):
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            h.update(block)
    return size, h.hexdigest()


def distribution(root, site, descriptor):
    # Only inspect wheel metadata and files its RECORD identifies inside this venv.
    meta = confined(root, descriptor / "METADATA").read_bytes()
    wheel = confined(root, descriptor / "WHEEL").read_bytes()
    record = confined(root, descriptor / "RECORD").read_bytes()
    name = metadata_value(meta, "Name")
    version = metadata_value(meta, "Version")
    require(NAME.fullmatch(name) and VERSION.fullmatch(version))
    normalized = re.sub(r"[-_.]+", "-", name).lower()
    wheel_message = BytesParser(policy=policy.compat32).parsebytes(wheel)
    tags = wheel_message.get_all("Tag", [])
    pure = metadata_value(wheel, "Root-Is-Purelib").lower()
    require(tags and len(tags) <= 64 and all(TAG.fullmatch(t) for t in tags)
            and len(set(tags)) == len(tags) and pure in ("true", "false"))
    rows = []
    seen = set()
    byte_count = 0
    for row in csv.reader(io.StringIO(record.decode("utf-8"), newline=""), strict=True):
        require(len(row) == 3 and row[0] and len(rows) < 100000)
        path = Path(row[0])
        require(not path.is_absolute())
        target = confined(root, site / path)
        # Keep only a digest of the sorted canonical paths and actual bytes; never emit paths.
        relative = target.relative_to(root).as_posix()
        require(relative not in seen)
        seen.add(relative)
        size, content_sha = digest_file(target)
        byte_count += size
        rows.append([relative, size, content_sha])
    required = {confined(root, descriptor / f).relative_to(root).as_posix()
                for f in ("METADATA", "WHEEL", "RECORD")}
    require(required <= seen)
    return {"name": normalized, "version": version, "wheel_tags": sorted(tags),
            "purelib": pure == "true", "metadata_sha256": sha(meta),
            "wheel_sha256": sha(wheel), "record_sha256": sha(record),
            "record_files": len(rows), "record_bytes": byte_count,
            "actual_record_payload_sha256": sha(canonical(sorted(rows)))}


def inventory(root, site):
    root = root.resolve(strict=True)
    site = site.resolve(strict=True)
    require(site.is_relative_to(root) and site.is_dir())
    require(not list(site.glob("*.egg-info")))
    descriptors = sorted(site.glob("*.dist-info"))
    require(0 < len(descriptors) <= 1000)
    rows = [distribution(root, site, item) for item in descriptors]
    require(len({r["name"] for r in rows}) == len(rows))
    return sorted(rows, key=lambda r: r["name"])


def validate(rows):
    require(isinstance(rows, list) and 0 < len(rows) <= 1000)
    names = []
    for row in rows:
        require(isinstance(row, dict) and set(row) == FIELDS)
        require(isinstance(row["name"], str) and NAME.fullmatch(row["name"])
                and re.sub(r"[-_.]+", "-", row["name"]).lower() == row["name"])
        require(isinstance(row["version"], str) and VERSION.fullmatch(row["version"]))
        tags = row["wheel_tags"]
        require(isinstance(tags, list) and 0 < len(tags) <= 64
                and all(isinstance(t, str) and TAG.fullmatch(t) for t in tags)
                and tags == sorted(set(tags)))
        require(type(row["purelib"]) is bool)
        for field in ("metadata_sha256", "wheel_sha256", "record_sha256",
                      "actual_record_payload_sha256"):
            require(isinstance(row[field], str) and HEX.fullmatch(row[field]))
        require(type(row["record_files"]) is int and 0 < row["record_files"] <= 100000)
        require(type(row["record_bytes"]) is int and row["record_bytes"] > 0)
        names.append(row["name"])
    require(names == sorted(set(names)))


def inside():
    require(sys.platform == "linux" and sys.version_info[:2] == (3, 11)
            and os.uname().machine == "x86_64")
    rows = inventory(VENV, SITE)
    validate(rows)
    print(json.dumps({"python": list(sys.version_info[:3]), "packages": rows}))


def collect():
    # Reuse exact checkout and immutable image identity checks from the existing passive receipt.
    from agent_passive_receipt import IMAGE, checkout_identity, identity, recheck_image

    source, tree, run_id, attempt = checkout_identity()
    lock = Path("uv.lock").read_bytes()
    require(lock == subprocess.check_output(["git", "show", "HEAD:uv.lock"]))
    before = identity(IMAGE)
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
               "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--user", "10001:10001", "-i", "--entrypoint", "/opt/venv/bin/python",
               before["image"], "-I", "-S", "-B", "-", "--inside"]
    result = subprocess.run(command, input=Path(__file__).read_bytes(),
                            capture_output=True, check=True, timeout=120)
    require(len(result.stdout) < 2_000_000)
    value = json.loads(result.stdout)
    require(isinstance(value, dict) and set(value) == {"python", "packages"})
    version = value["python"]
    require(isinstance(version, list) and len(version) == 3 and version[:2] == [3, 11]
            and all(type(i) is int and 0 <= i <= 1000 for i in version))
    validate(value["packages"])
    recheck_image(before)
    receipt = {"schema": "agent-installed-distribution-inventory-v1",
               "scope": "installed_RECORD_files_not_full_native_or_source_approval",
               "approval": False, "source": source, "tree": tree,
               "run_id": run_id, "run_attempt": attempt,
               "lock_sha256": sha(lock), "image": before["image"],
               "layers_sha256": sha(canonical(before["layers"])),
               "platform": "linux/amd64", "python": version,
               "packages": value["packages"]}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--inside"]:
            inside()
        else:
            require(not sys.argv[1:])
            collect()
    except Exception:
        # Never emit metadata content, native path, container output or diagnostics.
        print("Agent distribution inventory unavailable", file=sys.stderr)
        sys.exit(1)
