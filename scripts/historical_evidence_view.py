"""Isolated exact-current source view for historical-proof-only verification.

The view is never a Docker build context or current source/scan collection
root. It uses the already available, fixed Git objects and keeps recovered raw
history outside the actual checkout and any public output directory.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

from scripts.historical_evidence import (
    HistoryVerificationError as HistoryVerificationError,
    SHA1,
    _git,
    _git_env,
    _normal_working_file,
    _relative,
    _require,
)

CHUNK = 1024 * 1024


@dataclass(frozen=True)
class HistoricalProofView:
    root: Path
    current_head: str
    current_tree: str
    verified_current_source_files: int
    recovered_historical_proofs: tuple[str, ...]


def _tree_entries(root, head):
    rows = {}
    portable_names = set()
    for raw in _git(root, "ls-tree", "-r", "-z", "-l", head).split(b"\0"):
        if not raw:
            continue
        header, raw_path = raw.split(b"\t", 1)
        mode, kind, oid, size = header.split()
        path = _relative(raw_path.decode("utf-8")).as_posix()
        _require(
            kind == b"blob"
            and mode in (b"100644", b"100755")
            and SHA1.fullmatch(oid.decode("ascii")) is not None
            and path.casefold() not in portable_names
            and all(part.casefold() != ".git" for part in _relative(path).parts),
            "Audit source tree must contain only exact regular tracked blobs",
        )
        rows[path] = (mode.decode("ascii"), oid.decode("ascii"), int(size))
        portable_names.add(path.casefold())
    _require(bool(rows), "Current source tree is empty")
    return rows


def _verify_current_index(root, rows):
    actual = {}
    for raw in _git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not raw:
            continue
        header, raw_path = raw.split(b"\t", 1)
        mode, oid, stage = header.split()
        path = _relative(raw_path.decode("utf-8")).as_posix()
        _require(stage == b"0" and path not in actual, "Current source index is not a unique stage-zero tree")
        actual[path] = (mode.decode("ascii"), oid.decode("ascii"))
    expected = {name: (mode, oid) for name, (mode, oid, _) in rows.items()}
    _require(actual == expected, "Actual current source index differs from the current Git tree")


def _read_exact(reader, size):
    data = reader.read(size)
    _require(len(data) == size, "Truncated current Git blob")
    return data


def _materialize_current_source(root, view, rows):
    # Source repository and working files are read-only. Construct the separate
    # verification view directly from current Git objects, without Git filters
    # or Git archive export substitutions, and verify every actual current
    # working byte against those objects before using the view.
    proc = subprocess.Popen(
        ["git", "-C", str(root), "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_git_env(),
    )
    try:
        for name, (mode, oid, size) in rows.items():
            proc.stdin.write((oid + "\n").encode("ascii"))
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            _require(
                header == [oid.encode("ascii"), b"blob", str(size).encode("ascii")],
                "Unexpected Git blob identity in current source tree",
            )
            source = _normal_working_file(root, name)
            destination = view / _relative(name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha1()
            h.update(f"blob {size}\0".encode("ascii"))
            remaining = size
            with source.open("rb") as actual, destination.open("xb") as out:
                while remaining:
                    chunk = _read_exact(proc.stdout, min(remaining, CHUNK))
                    _require(actual.read(len(chunk)) == chunk, "Actual current source working bytes differ")
                    h.update(chunk)
                    out.write(chunk)
                    remaining -= len(chunk)
                _require(actual.read(1) == b"", "Actual current source working length differs")
            _require(h.hexdigest() == oid and _read_exact(proc.stdout, 1) == b"\n", "Current source blob digest changed")
            if mode == "100755":
                destination.chmod(0o755)
        proc.stdin.close()
        _require(proc.stdout.read(1) == b"" and proc.wait() == 0, "Unexpected Git source stream")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()


def _verify_current_working_sources(root, rows):
    for name, (_, oid, size) in rows.items():
        actual = _normal_working_file(root, name)
        h = hashlib.sha1()
        h.update(f"blob {size}\0".encode("ascii"))
        count = 0
        with actual.open("rb") as f:
            while block := f.read(CHUNK):
                h.update(block)
                count += len(block)
        _require(count == size and h.hexdigest() == oid, "Actual current source changed during proof validation")


def _init_proof_git(source, view, head, tags):
    # Only exact local immutable object history is available, no fetching,
    # copying user working files, remote connection or source index modification.
    _git(view, "init", "--quiet", "--template=")
    _git(view, "config", "--local", "core.autocrlf", "false")
    _git(view, "config", "--local", "core.longpaths", "true")
    common = Path(
        _git(source, "rev-parse", "--path-format=absolute", "--git-common-dir").decode("utf-8").strip()
    ).resolve(strict=True)
    objects = (common / "objects").resolve(strict=True)
    _require(objects.is_dir() and "\n" not in objects.as_posix(), "Local exact Git object directory unavailable")
    alternate = view / ".git" / "objects" / "info" / "alternates"
    alternate.write_bytes((objects.as_posix() + "\n").encode("utf-8"))
    _git(view, "update-ref", "--no-deref", "HEAD", head)
    _git(view, "read-tree", head)
    for tag in tags:
        _require(re.fullmatch(r"[A-Za-z0-9._-]+", tag) is not None, "Invalid exact historical tag")
        ref = "refs/tags/" + tag
        oid = _git(source, "rev-parse", "--verify", ref).decode("ascii").strip()
        _require(SHA1.fullmatch(oid) is not None, "Historical tag object identity invalid")
        _git(view, "update-ref", ref, oid)


@contextmanager
def historical_proof_view(history, expected_originals, *, tags=()):
    """Build an ephemeral exact-current D verification view with bounded S proofs.

    expected_originals is an explicit mapping of old independent technical
    review SHA-256 values; no arbitrary source path or implicit fallback. This
    view is strictly for proof validation. Current actual runtime builds and
    scanners must continue to use the real current checkout, not this view.
    """
    _require(isinstance(expected_originals, dict) and bool(expected_originals), "Explicit historical proof set is required")
    history.verify_all()
    for path, expected in expected_originals.items():
        entry = history.entries.get(path)
        _require(
            entry is not None and entry.historical and entry.original_sha256 == expected,
            "Required proof is not an exact reviewed historical evidence entry",
        )
    root = history.root
    head = history.head
    tree = _git(root, "rev-parse", head + "^{tree}").decode("ascii").strip()
    rows = _tree_entries(root, head)
    _verify_current_index(root, rows)
    with tempfile.TemporaryDirectory(prefix="deepresearch-proof-only-") as directory:
        view = Path(directory).resolve(strict=True)
        _require(not view.is_relative_to(root), "Historical proof workspace must be outside the current build context")
        _init_proof_git(root, view, head, tags)
        _materialize_current_source(root, view, rows)
        retired_paths = set()
        for path, expected in sorted(expected_originals.items()):
            original = history.original_bytes(path, expected)
            if history.entries[path].retired:
                # The lone retired compiled cache is materialized only for exact
                # historical file-hash verification. The proof runner redirects
                # Python cache lookup away from this strictly data-only view.
                target = view / path
                _require(not target.exists() and not target.is_symlink()
                         and target.resolve().is_relative_to(view),
                         "Retired exact historic proof target is not an absent safe path")
                target.parent.mkdir(parents=True, exist_ok=True)
                _require(_git(view, "check-ignore", "--no-index", "--", path).strip().decode("utf-8") == path,
                         "Retired compiled cache must remain an ignored proof-only file")
                retired_paths.add(path)
            else:
                target = _normal_working_file(view, path)
            target.write_bytes(original)
            _require(hashlib.sha256(target.read_bytes()).hexdigest() == expected, "Historical view proof bytes changed")
        changed = {
            path.decode("utf-8")
            for path in _git(view, "diff", "--name-only", "-z", "HEAD", "--").split(b"\0")
            if path
        }
        _require(changed == set(expected_originals) - retired_paths,
                 "Historical view differs outside its exact historical proof scope")
        for path in retired_paths:
            _require(hashlib.sha256(_normal_working_file(view, path).read_bytes()).hexdigest()
                     == expected_originals[path], "Retired exact proof bytes changed")
        _require(_git(view, "rev-parse", "HEAD").decode("ascii").strip() == head, "Current source identity differs")
        history._same_head()
        try:
            yield HistoricalProofView(view, head, tree, len(rows), tuple(sorted(expected_originals)))
        finally:
            # Confirm every real current source byte and the exact current
            # public projections were never replaced. Never copy history back.
            _verify_current_index(root, rows)
            _verify_current_working_sources(root, rows)
            history.verify_all()
