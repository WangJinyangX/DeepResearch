"""Exact, bounded original-history verification for privacy-safe public evidence.

This is an independently reviewable adapter proposal, not an authorization to
accept a finding. Current source and current scan inputs must still pass the
original gates. No network fetch, history rewrite or checkout mutation.
"""
from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

SOURCE_COMMIT = "467dc7672c0381ddc2333c89c6825260a4a49125"
SOURCE_TREE = "e1b42174c50ca3ab563cf58a50650e0eeb691628"
MANIFEST_PATH = "deployment/security/historical-evidence-projections.json"
MANIFEST_SHA256 = "171469d6917e92777b8a361c5cf307b4a3f4c6230ff643152926d56303c17033"
MANIFEST_ROWS = 94
HISTORICAL_ROWS = 85
SCANNER_FIXTURE = "tests/fixtures/minio-native-20261113/scanner-controls.json"
COMPRESSED_SCANNER_FIXTURES = frozenset({
    "tests/fixtures/grafana-fixed-20261107/source-77.raw.json.gz",
    "tests/fixtures/source-gate-20261115/completion.json.gz",
    "tests/fixtures/source-gate-20261115/raw.json.gz",
})
RETIRED_CACHE = "deployment/vendors/grafana/__pycache__/prepare_rebuild.cpython-311.pyc"
SHA1 = re.compile(r"^[a-f0-9]{40}$")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
HOST_ROOT = re.compile(rb"(?i)[A-Z]:[\\/]{1,8}(?:Users|project|download)[\\/]{1,8}")
HISTORICAL_SUFFIXES = {".json", ".md", ".txt", ".stdout", ".stderr"}


class HistoryVerificationError(ValueError):
    """An exact historical proof or its current public projection is unavailable."""


def _require(condition, message):
    if not condition:
        raise HistoryVerificationError(message)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _relative(name):
    _require(isinstance(name, str) and bool(name), "Invalid repository-relative evidence path")
    path = PurePosixPath(name)
    _require(
        name == path.as_posix()
        and bool(path.parts)
        and not path.is_absolute()
        and ".." not in path.parts
        and "." not in path.parts
        and "\\" not in name
        and ":" not in name
        and all(ord(char) >= 32 for char in name),
        "Invalid repository-relative evidence path",
    )
    return path


def _historical_path(name):
    path = _relative(name)
    return name in {SCANNER_FIXTURE, RETIRED_CACHE, *COMPRESSED_SCANNER_FIXTURES} or (
        name.startswith("deployment/security/")
        and (path.suffix in HISTORICAL_SUFFIXES or path.name.endswith(".json.gz"))
    )


def _git_env():
    # No inherited alternate worktree/index/object location, replacement refs or
    # injected Git config. Use only the deliberately selected local repository.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return env


def _git(root, *args, stdin=None):
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HistoryVerificationError("Required local immutable Git evidence is unavailable") from exc
    return result.stdout


def _checkout(root):
    root = Path(root).resolve(strict=True)
    actual = Path(_git(root, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve(strict=True)
    _require(actual == root, "Historical proof root must be the exact selected Git checkout")
    return root


def _normal_working_file(root, name):
    relative = _relative(name)
    path = root
    for part in relative.parts:
        path /= part
        _require(not path.is_symlink(), "Symlink not allowed in historical evidence path")
    _require(path.is_file() and path.resolve().is_relative_to(root), "Required public projection is missing")
    return path


def _git_object(root, commit, name):
    _require(SHA1.fullmatch(commit) is not None, "Invalid exact historical commit")
    _relative(name)
    entries = _git(root, "ls-tree", "-z", commit, "--", name).split(b"\0")
    _require(len(entries) == 2 and not entries[1], "Required exact Git blob path missing or ambiguous")
    header, actual_path = entries[0].split(b"\t", 1)
    mode, kind, oid_bytes = header.split()
    oid = oid_bytes.decode("ascii")
    _require(
        mode == b"100644"
        and kind == b"blob"
        and SHA1.fullmatch(oid) is not None
        and actual_path.decode("utf-8") == name,
        "Historical evidence must be the declared regular tracked Git blob",
    )
    return oid, _git(root, "cat-file", "blob", oid)


def _current_bytes(root, head, name, expected):
    _require(SHA256.fullmatch(expected) is not None, "Invalid projection digest")
    _, committed = _git_object(root, head, name)
    indexed = _git(root, "cat-file", "blob", ":" + name)
    actual = _normal_working_file(root, name).read_bytes()
    _require(
        _sha256(committed) == expected and indexed == committed and actual == committed,
        "Current public projection/manifest commit, index or working bytes changed",
    )
    return actual


def _current_absence(root, head, name):
    relative = _relative(name)
    path = root
    for part in relative.parts:
        path /= part
        _require(not path.is_symlink(), "Symlink not allowed in retired historical evidence path")
    _require(not path.exists(), "Retired historical cache is present in the current working tree")
    _require(not _git(root, "ls-tree", "-z", head, "--", name)
             and not _git(root, "ls-files", "--stage", "-z", "--", name),
             "Retired historical cache must be absent from current Git tree and index")


def _evidence_oids(root, revision, names):
    """Select regular files by literal path, including only stage zero in the index."""
    args = ("ls-tree", "-r", "-z", revision) if revision else ("ls-files", "--stage", "-z")
    selected = {}
    for row in _git(root, *args).split(b"\0"):
        if not row:
            continue
        header, raw_path = row.split(b"\t", 1)
        name = raw_path.decode("utf-8")
        if name not in names:
            continue
        mode, middle, last = header.split()
        oid = (last if revision else middle).decode("ascii")
        _require(mode == b"100644" and (middle == b"blob" if revision else last == b"0")
                 and SHA1.fullmatch(oid) and name not in selected, "Invalid or ambiguous historical evidence file")
        selected[name] = oid
    _require(selected.keys() == names, "Required exact historical evidence path missing")
    return selected


def _read_blobs(root, sizes):
    request = "".join(oid + "\n" for oid in sizes).encode("ascii")
    raw = io.BytesIO(_git(root, "cat-file", "--batch", stdin=request))
    blobs = {}
    for oid, size in sizes.items():
        _require(raw.readline() == f"{oid} blob {size}\n".encode("ascii"), "Unexpected evidence object or size")
        blobs[oid] = raw.read(size)
        _require(len(blobs[oid]) == size and raw.read(1) == b"\n", "Truncated evidence blob")
    _require(not raw.read(1), "Unexpected trailing evidence bytes")
    return blobs


def _strict_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, "Duplicate historical evidence manifest key")
            result[key] = value
        return result

    try:
        return json.loads(data, object_pairs_hook=pairs)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise HistoryVerificationError("Invalid historical evidence manifest") from exc


@dataclass(frozen=True)
class Projection:
    path: str
    historical: bool
    original_blob: str
    original_sha256: str
    original_bytes: int
    projection_sha256: str | None
    projection_bytes: int
    representation: str = "file"
    original_uncompressed_sha256: str | None = None
    original_uncompressed_bytes: int | None = None

    @property
    def retired(self):
        return self.representation == "absent-current-tree"


def verify_original_blob(root, source_commit, source_tree, entry):
    """Authentication of original Git bytes only; not current candidate approval."""
    root = _checkout(root)
    _require(SHA1.fullmatch(source_commit) is not None, "Invalid immutable original commit")
    _require(SHA1.fullmatch(source_tree) is not None, "Invalid immutable original tree")
    _require(
        _git(root, "rev-parse", source_commit + "^{tree}").decode("ascii").strip() == source_tree,
        "Immutable original Git source tree changed",
    )
    return _verify_original(entry, *_git_object(root, source_commit, entry.path))


def _verify_original(entry, oid, original):
    _require(
        oid == entry.original_blob
        and _sha256(original) == entry.original_sha256
        and len(original) == entry.original_bytes,
        "Immutable original evidence blob or bytes changed",
    )
    if entry.representation == "gzip-summary-only":
        digest = hashlib.sha256()
        length = 0
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(original), mode="rb") as stream:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    length += len(chunk)
                    _require(length <= entry.original_uncompressed_bytes,
                             "Original compressed historical evidence exceeded its exact payload size")
                    digest.update(chunk)
        except (OSError, EOFError) as exc:
            raise HistoryVerificationError("Unreadable original compressed historical evidence") from exc
        _require(length == entry.original_uncompressed_bytes
                 and digest.hexdigest() == entry.original_uncompressed_sha256,
                 "Original compressed historical raw payload identity differs")
    return original


class ExactHistory:
    """Explicitly pinned history ledger; use project_history for real repository gates."""

    def __init__(
        self,
        root,
        *,
        source_commit,
        source_tree,
        manifest_path,
        manifest_sha256,
        projection_rows,
        historical_rows,
    ):
        self.root = _checkout(root)
        _require(SHA1.fullmatch(source_commit) is not None, "Invalid immutable original commit")
        _require(SHA1.fullmatch(source_tree) is not None, "Invalid immutable original tree")
        self.source_commit = source_commit
        self.source_tree = source_tree
        self.head = _git(self.root, "rev-parse", "HEAD").decode("ascii").strip()
        _require(SHA1.fullmatch(self.head) is not None, "Invalid current Git identity")
        _git(self.root, "merge-base", "--is-ancestor", self.source_commit, self.head)
        _require(
            _git(self.root, "rev-parse", self.source_commit + "^{tree}").decode("ascii").strip()
            == self.source_tree,
            "Immutable original Git source tree changed",
        )
        self.manifest_path = _relative(manifest_path).as_posix()
        self.manifest_sha256 = manifest_sha256
        raw = _current_bytes(self.root, self.head, self.manifest_path, manifest_sha256)
        manifest = _strict_json(raw)
        _require(
            manifest.get("schema") == "deepresearch-historical-evidence-projection/1"
            and manifest.get("immutable_original_commit") == self.source_commit
            and manifest.get("immutable_original_tree") == self.source_tree
            and isinstance(manifest.get("entries"), list),
            "Historical projection manifest has incorrect source identity/schema",
        )
        entries = {}
        for row in manifest["entries"]:
            path = _relative(row["path"]).as_posix()
            historical = row["historical_verifier_may_need_original"]
            _require(type(historical) is bool, "Historical proof class is not explicit")
            _require(
                not historical or _historical_path(path),
                "Current source or a nonhistorical path cannot resolve via original evidence",
            )
            _require(path != self.manifest_path and path not in entries, "Duplicate historical projection")
            representation = row.get("public_representation", "file")
            _require(representation in {"file", "gzip-summary-only", "absent-current-tree"},
                     "Unknown historical public representation")
            retired = representation == "absent-current-tree"
            compressed = representation == "gzip-summary-only"
            _require(not retired or (path == RETIRED_CACHE and historical
                                     and row.get("kind") == "historical-compiled-cache-retirement"),
                     "Only the exact declared historical compiled cache may be retired")
            _require(path != RETIRED_CACHE or retired, "Current compiled-cache material cannot be a projection")
            _require(path.endswith(".json.gz") == compressed,
                     "Compressed historical evidence requires its explicit summary representation")
            _require(not compressed or (historical and row.get("kind") == "historical-security-gzip-summary"
                     and SHA256.fullmatch(row.get("original_uncompressed_sha256", "")) is not None
                     and type(row.get("original_uncompressed_bytes")) is int
                     and 0 < row["original_uncompressed_bytes"] <= 512 * 1024 ** 2),
                     "Compressed historical evidence must bind the original raw payload identity")
            _require(
                SHA1.fullmatch(row["original_git_blob"]) is not None
                and SHA256.fullmatch(row["original_sha256"]) is not None
                and type(row["original_bytes"]) is int
                and row["original_bytes"] > 0
                and type(row["public_projection_bytes"]) is int
                and (row["public_projection_sha256"] is None and row["public_projection_bytes"] == 0
                     if retired else isinstance(row["public_projection_sha256"], str)
                     and SHA256.fullmatch(row["public_projection_sha256"]) is not None
                     and row["original_sha256"] != row["public_projection_sha256"]
                     and row["public_projection_bytes"] > 0),
                "Historical projection manifest contains invalid or unchanged identities",
            )
            entries[path] = Projection(
                path,
                historical,
                row["original_git_blob"],
                row["original_sha256"],
                row["original_bytes"],
                row["public_projection_sha256"],
                row["public_projection_bytes"],
                representation,
                row.get("original_uncompressed_sha256"),
                row.get("original_uncompressed_bytes"),
            )
        _require(
            len(entries) == projection_rows and sum(entry.historical for entry in entries.values()) == historical_rows,
            "Historical projection scope differs from the reviewed manifest",
        )
        self.entries = entries

    def _same_head(self):
        _require(
            _git(self.root, "rev-parse", "HEAD").decode("ascii").strip() == self.head,
            "Current source changed during historical verification",
        )
        _current_bytes(self.root, self.head, self.manifest_path, self.manifest_sha256)

    def verify_projection(self, path):
        self._same_head()
        entry = self.entries.get(path)
        _require(entry is not None, "Path is not a declared current projection")
        if entry.retired:
            _current_absence(self.root, self.head, path)
            return entry
        actual = _current_bytes(self.root, self.head, path, entry.projection_sha256)
        return self._check_projection(entry, actual)

    def _check_projection(self, entry, actual):
        _require(
            len(actual) == entry.projection_bytes and not HOST_ROOT.search(actual),
            "Public projection has wrong length or a local host root",
        )
        if entry.representation == "gzip-summary-only":
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(actual), mode="rb") as stream:
                    payload = stream.read(65537)
            except (OSError, EOFError) as exc:
                raise HistoryVerificationError("Unreadable public compressed historical summary") from exc
            _require(len(payload) <= 65536 and not HOST_ROOT.search(payload),
                     "Public compressed summary has a local host root or is not bounded")
            summary = _strict_json(payload)
            _require(isinstance(summary, dict)
                     and summary.get("schema") == "historical-private-evidence-summary/1"
                     and summary.get("original_git_commit") == self.source_commit
                     and summary.get("original_git_blob") == entry.original_blob
                     and summary.get("original_compressed_bytes") == entry.original_bytes
                     and summary.get("original_compressed_sha256") == entry.original_sha256
                     and summary.get("original_uncompressed_bytes") == entry.original_uncompressed_bytes
                     and summary.get("original_uncompressed_sha256") == entry.original_uncompressed_sha256
                     and summary.get("current_scan_passed") is False
                     and summary.get("review_approvals_changed") is False,
                     "Public compressed summary cannot change the historical identity or approval")
        return entry

    def original_bytes(self, path, expected_original_sha256):
        """Read an explicitly historical proof, never an arbitrary/current-source input.

        The caller must declare the old exact expected digest from the original
        technical review. A missing or changed current projection, changed
        original object, unknown path or unexpected digest fails closed.
        """
        entry = self.verify_projection(path)
        _require(entry.historical and _historical_path(path), "Ordinary/current source cannot use historical proof")
        _require(
            expected_original_sha256 == entry.original_sha256,
            "The original independent technical evidence digest does not match the historical object",
        )
        return verify_original_blob(self.root, self.source_commit, self.source_tree, entry)

    def verified_originals(self, expected):
        """Verify the entire manifest together, returning only explicitly requested historical proofs."""
        _require(isinstance(expected, dict) and expected.keys() <= self.entries.keys(), "Unknown evidence request")
        self._same_head()
        _require(_checkout(self.root) == self.root and
                 _git(self.root, "rev-parse", self.source_commit + "^{tree}").decode().strip() == self.source_tree,
                 "Immutable original Git source tree changed")
        current = {name for name, entry in self.entries.items() if not entry.retired}
        original = _evidence_oids(self.root, self.source_commit, self.entries.keys())
        _require(all(original[n] == entry.original_blob for n, entry in self.entries.items()),
                 "Immutable original evidence blob changed")
        committed = _evidence_oids(self.root, self.head, current)
        _require(committed == _evidence_oids(self.root, None, current), "Historical projection index changed")
        sizes = {original[name]: entry.original_bytes for name, entry in self.entries.items()}
        sizes.update({committed[name]: self.entries[name].projection_bytes for name in current})
        blobs = _read_blobs(self.root, sizes)
        result = {}
        for name, entry in self.entries.items():
            if entry.retired:
                _current_absence(self.root, self.head, name)
            else:
                actual = _normal_working_file(self.root, name).read_bytes()
                _require(actual == blobs[committed[name]] and _sha256(actual) == entry.projection_sha256,
                         "Current public projection commit, index or working bytes changed")
                self._check_projection(entry, actual)
            data = _verify_original(entry, original[name], blobs[original[name]])
            if name in expected:
                _require(entry.historical and _historical_path(name) and expected[name] == entry.original_sha256,
                         "Required proof is not an exact reviewed historical evidence entry")
                result[name] = data
        self._same_head()
        _require(committed == _evidence_oids(self.root, None, current), "Historical projection index changed")
        return result

    def verify_all(self):
        self.verified_originals({})
        return {"projection_count": len(self.entries), "historical_proof_count": sum(e.historical for e in self.entries.values())}


def project_history(root):
    """Only the fixed reviewed DeepResearch S and 94-entry projection manifest."""
    return ExactHistory(
        root,
        source_commit=SOURCE_COMMIT,
        source_tree=SOURCE_TREE,
        manifest_path=MANIFEST_PATH,
        manifest_sha256=MANIFEST_SHA256,
        projection_rows=MANIFEST_ROWS,
        historical_rows=HISTORICAL_ROWS,
    )
