"""Evidence-only summary of selected packaged Agent files; never an approval gate."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


IMAGE = "deepresearch-scan-agent:ci"
REPORT = Path("application-image.json")
OUTPUT = Path(".cache/eval/agent-passive-receipt.json")
NATIVE_ROOTS = ("/usr/bin", "/usr/sbin", "/usr/lib", "/usr/local", "/opt/venv")
PYTHON_ROOTS = ("/app", "/opt/venv/lib/python3.11/site-packages", "/usr/local/lib/python3.11")
HEX = re.compile(r"[0-9a-f]{64}\Z")
OCI = re.compile(r"sha256:[0-9a-f]{64}\Z")


def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check(condition):
    if not condition:
        raise ValueError("Evidence identity or structure differs")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package_receipt(scan, image, layers):
    metadata = scan["Metadata"]
    check(metadata["ImageID"] == image and metadata["DiffIDs"] == layers)
    rows = []
    for result in scan["Results"]:
        for package in result.get("Packages", []):
            row = [result["Class"], result["Type"], package["Name"], package["Version"], package.get("Arch", "")]
            check(all(isinstance(field, str) and len(field) <= 4096 for field in row))
            rows.append(row)
    check(bool(rows))
    return {"count": len(rows), "sha256": canonical(sorted(rows))}


def closure(paths, *, python):
    rows = []
    for root in paths:
        target = Path(root)
        check(target.is_dir() and not target.is_symlink())
        def unreadable(_):
            raise ValueError("Packaged directory could not be inventoried")
        for directory, folders, files in os.walk(target, followlinks=False, onerror=unreadable):
            folders[:] = sorted(folder for folder in folders if not folder.startswith(".") and folder != "__pycache__")
            for name in sorted(files):
                path = Path(directory) / name
                if name.startswith(".") or path.is_symlink() or not path.is_file():
                    continue
                if python:
                    selected = name.endswith(".py")
                else:
                    selected = ".so" in name or bool(path.stat().st_mode & 0o111)
                    if selected:
                        with path.open("rb") as stream:
                            selected = stream.read(4) == b"\x7fELF"
                if selected:
                    rows.append({"path": str(path), "sha256": digest(path)})
    rows.sort(key=lambda row: row["path"])
    check(bool(rows) and len({row["path"] for row in rows}) == len(rows))
    return {"files": len(rows), "sha256": canonical(rows)}


def inside():
    check(os.name == "posix" and os.getuid() == 10001)
    return {"native_selected": closure(NATIVE_ROOTS, python=False),
            "python_selected": closure(PYTHON_ROOTS, python=True)}


def run(*args, stdin=None):
    result = subprocess.run(args, input=stdin, capture_output=True, timeout=180, check=False)
    check(result.returncode == 0)
    return result.stdout


def identity(image):
    # Select only fixed fields. Never request Config.Env or the raw config.
    fmt = ("{{json .Id}}\t{{json .Os}}\t{{json .Architecture}}\t"
           "{{json .RootFS.Layers}}\t{{json .Config.User}}\t"
           "{{json .Config.WorkingDir}}\t{{len .Config.Entrypoint}}\t{{len .Config.Cmd}}")
    fields = [json.loads(field) for field in run("docker", "image", "inspect", "--format", fmt, image).split(b"\t")]
    check(len(fields) == 8)
    ident, os_name, architecture, layers, user, workdir, entry, cmd = fields
    check(OCI.fullmatch(ident) and os_name == "linux" and architecture == "amd64")
    check(isinstance(layers, list) and layers and all(OCI.fullmatch(layer) for layer in layers))
    check(isinstance(user, str) and isinstance(workdir, str) and type(entry) is int and type(cmd) is int)
    return {"image": ident, "layers": layers, "user_nonempty": bool(user), "workdir_absolute": workdir.startswith("/"),
            "entrypoint_count": entry, "command_count": cmd}


def safe_closures(value):
    check(isinstance(value, dict) and set(value) == {"native_selected", "python_selected"})
    for item in value.values():
        check(isinstance(item, dict) and set(item) == {"files", "sha256"})
        check(type(item["files"]) is int and item["files"] > 0 and HEX.fullmatch(item["sha256"]))
    return value


def source_identity(source, tree, expected):
    check(re.fullmatch(r"[0-9a-f]{40}", source) and re.fullmatch(r"[0-9a-f]{40}", tree))
    check(source == expected)


def container_command(image):
    check(OCI.fullmatch(image))
    return ("docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m", "--user", "10001:10001", "--cap-drop", "ALL",
            "-i", "--entrypoint", "python", image, "-", "--inside")


def collect():
    check(os.environ.get("GITHUB_ACTIONS") == "true")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    check(run_id.isdecimal() and attempt.isdecimal())
    source = run("git", "rev-parse", "HEAD").decode().strip()
    tree = run("git", "rev-parse", "HEAD^{tree}").decode().strip()
    source_identity(source, tree, os.environ.get("GITHUB_SHA", ""))
    before = identity(IMAGE)
    raw = REPORT.read_bytes()
    packages = package_receipt(json.loads(raw), before["image"], before["layers"])
    measured = json.loads(run(*container_command(before["image"]), stdin=Path(__file__).read_bytes()))
    check(identity(before["image"]) == before)
    result = {"purpose": "evidence_only", "scope": "selected_packaged_paths_not_full_runtime_approval",
              "source": source, "tree": tree, "run_id": run_id, "run_attempt": attempt, "image": before["image"],
              "scan_sha256": hashlib.sha256(raw).hexdigest(), "packages": packages,
              "layer_count": len(before["layers"]), "layers_sha256": canonical(before["layers"]),
              "config_structure": {k: v for k, v in before.items() if k not in {"image", "layers"}},
              "closures": safe_closures(measured), "approval": False}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--inside"]:
            print(json.dumps(inside()))
        else:
            check(not sys.argv[1:])
            collect()
    except Exception as exc:
        # Do not leak scanner/config/subprocess values on failure.
        print("Agent passive evidence unavailable (" + type(exc).__name__ + ")", file=sys.stderr)
        sys.exit(1)
