"""Evidence-only correspondence for the previously measured Agent native file set."""

import hashlib
import json
import os
from pathlib import Path
import re
import sys

NATIVE_ROOTS = ("/usr/bin", "/usr/sbin", "/usr/lib", "/usr/local", "/opt/venv")
BASELINE_FILES = 514
BASELINE_PATH_SET_SHA256 = "456fcb021c6874044dfb7656b182107ae809b75bca0e2d69d97fed1433bf597c"
BASELINE_NATIVE_SHA256 = "250250f448b3e6d4a1f156960a18239c103f8c3fee936241562da8cc9682d763"
# Planned set: remove the 17 exact measured old wheel ELF members, add the 16 exact new
# official wheel ELF member locations. The real selected set must still match precisely.
EXPECTED_FILES = 513
EXPECTED_PATH_SET_SHA256 = "8e6316a21cc2a29351b411f7bf2576aa026fb115907f40f44663963d0fb8eb2b"
EXPECTED_LOCK_SHA256 = "748ba068d66422afbfe70b4579b38ef798fc1402e496d32ccb3c359ef4009842"
LOCK = Path("uv.lock")
HEX = re.compile(r"[0-9a-f]{64}\Z")
OUTPUT = Path(".cache/eval/agent-native-file-inventory.json")
PASSIVE = Path(".cache/eval/agent-passive-receipt.json")


def require(condition):
    if not condition:
        raise ValueError("Native correspondence identity or shape differs")


def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def native_rows(paths):
    """Match the existing gate's selected native ELF file definition."""
    rows = []
    for root in paths:
        target = Path(root)
        require(target.is_dir() and not target.is_symlink())

        def unreadable(_):
            raise ValueError("Selected native directory could not be inventoried")

        for directory, folders, files in os.walk(target, followlinks=False, onerror=unreadable):
            folders[:] = sorted(folder for folder in folders if not folder.startswith(".") and folder != "__pycache__")
            for name in sorted(files):
                path = Path(directory) / name
                if (name.startswith(".") or path.is_symlink() or not path.is_file()
                        or not (".so" in name or path.stat().st_mode & 0o111)):
                    continue
                with path.open("rb") as stream:
                    if stream.read(4) != b"\x7fELF":
                        continue
                    stream.seek(0)
                    rows.append({"path": str(path), "sha256": hashlib.file_digest(stream, "sha256").hexdigest()})
    rows.sort(key=lambda row: row["path"])
    require(bool(rows) and len({row["path"] for row in rows}) == len(rows))
    return rows


def opaque_inventory(rows, *, expected_count=EXPECTED_FILES, expected_path_set=EXPECTED_PATH_SET_SHA256):
    opaque = sorted(
        ({"path_sha256": hashlib.sha256(row["path"].encode()).hexdigest(), "content_sha256": row["sha256"]}
         for row in rows), key=lambda row: row["path_sha256"])
    paths = [row["path_sha256"] for row in opaque]
    require(len(rows) == expected_count and len(set(paths)) == expected_count and canonical(paths) == expected_path_set)
    return {"files": len(rows), "native_sha256": canonical(rows), "path_set_sha256": canonical(paths),
            "opaque_rows_sha256": canonical(opaque), "rows": opaque}


def validate_inventory(data, native):
    require(isinstance(data, dict)
            and set(data) == {"files", "native_sha256", "path_set_sha256", "opaque_rows_sha256", "rows"})
    require(type(data["files"]) is int and data["files"] == EXPECTED_FILES == native["files"])
    for field in ("native_sha256", "path_set_sha256", "opaque_rows_sha256"):
        require(isinstance(data[field], str) and HEX.fullmatch(data[field]))
    require(data["native_sha256"] == native["sha256"] and data["path_set_sha256"] == EXPECTED_PATH_SET_SHA256)
    rows = data["rows"]
    require(isinstance(rows, list) and len(rows) == EXPECTED_FILES)
    for row in rows:
        require(isinstance(row, dict) and set(row) == {"path_sha256", "content_sha256"})
        require(all(isinstance(value, str) and HEX.fullmatch(value) for value in row.values()))
    paths = [row["path_sha256"] for row in rows]
    require(paths == sorted(set(paths)) and canonical(paths) == EXPECTED_PATH_SET_SHA256)
    require(canonical(rows) == data["opaque_rows_sha256"])
    return data


def validate_passive(receipt, source, tree, run_id, attempt, image, layers_sha256):
    require(isinstance(receipt, dict) and receipt.get("approval") is False)
    require((receipt["source"], receipt["tree"], receipt["run_id"], receipt["run_attempt"], receipt["image"],
             receipt["layers_sha256"]) == (source, tree, run_id, attempt, image, layers_sha256))
    native = receipt["closures"]["native_selected"]
    require(type(native["files"]) is int and native["files"] == EXPECTED_FILES)
    require(isinstance(native["sha256"], str) and HEX.fullmatch(native["sha256"]))
    return native


def digest_lock():
    return hashlib.sha256(LOCK.read_bytes()).hexdigest()


def collect():
    # Import only on the host; the exact collector source is the container stdin.
    if __package__:
        from . import agent_passive_receipt as passive
    else:
        import agent_passive_receipt as passive
    require(digest_lock() == EXPECTED_LOCK_SHA256)
    source, tree, run_id, attempt = passive.checkout_identity()
    before = passive.identity(passive.IMAGE)
    receipt = json.loads(PASSIVE.read_bytes())
    layers_sha256 = passive.canonical(before["layers"])
    native = validate_passive(receipt, source, tree, run_id, attempt, before["image"], layers_sha256)
    command = passive.container_command(before["image"])
    require(command[-4:] == ("python", before["image"], "-", "--inside"))
    command = (*command[:-2], "-I", "-S", "-B", "-", "--inside")
    raw = passive.run(*command, stdin=Path(__file__).read_bytes())
    measured = validate_inventory(json.loads(raw), native)
    passive.recheck_image(before)
    result = {"purpose": "evidence_only", "scope": "fixed_planned_native_path_set_no_raw_paths_or_bytes",
              "source": source, "tree": tree, "run_id": run_id, "run_attempt": attempt,
              "image": before["image"], "layers_sha256": layers_sha256,
              "baseline_native_sha256": BASELINE_NATIVE_SHA256, "baseline_files": BASELINE_FILES,
              "baseline_path_set_sha256": BASELINE_PATH_SET_SHA256, "expected_lock_sha256": EXPECTED_LOCK_SHA256,
              "native_inventory": measured, "approval": False}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


def main():
    try:
        if sys.argv[1:] == ["--inside"]:
            require(os.name == "posix" and os.getuid() == 10001)
            print(json.dumps(opaque_inventory(native_rows(NATIVE_ROOTS)), separators=(",", ":")))
        elif not sys.argv[1:]:
            collect()
        else:
            require(False)
    except Exception:
        # Never print filesystem paths, process output, config, or scan contents.
        raise SystemExit("Agent native correspondence evidence unavailable; original gate unchanged") from None


if __name__ == "__main__":
    main()
