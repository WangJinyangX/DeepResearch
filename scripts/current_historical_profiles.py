"""Current consumers of exact historical security records.

Current runtime paths always use the actual checked Git source and exact old
SHA-256. Only the isolated full quality test runner can establish an explicit
proof-view context, and its raw history is independently checked again here.
No environment setting, generic fallback, or scanner/build execution exists.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
from pathlib import Path
import sys

from scripts.historical_evidence import (
    SHA256, SOURCE_COMMIT, _checkout, _current_bytes, _git, _normal_working_file, _relative,
    _require, project_history,
)
from scripts.historical_evidence_view import (
    _archived_reports, _tree_entries, _verify_current_index, _verify_current_working_sources,
    historical_proof_view,
)


@dataclass(frozen=True)
class _QualityProofContext:
    source_root: Path
    proof_root: Path
    fixture_root: Path
    history: object


_QUALITY_PROOF = ContextVar("verified_quality_proof_root", default=None)


@contextmanager
def quality_test_proof_context(actual_root, proof_root, fixture_root):
    """Internal test-runner boundary; never called by a production/runtime gate."""
    history = project_history(actual_root)
    actual = history.root
    view = _checkout(proof_root)
    fixtures = Path(fixture_root).resolve(strict=True)
    _require(view != actual and not view.is_relative_to(actual) and not actual.is_relative_to(view)
             and fixtures != actual and not fixtures.is_relative_to(actual) and not actual.is_relative_to(fixtures)
             and fixtures != view and not fixtures.is_relative_to(view) and not view.is_relative_to(fixtures),
             "Quality proof source, actual checkout and test fixtures must be separate")
    _require(sys.dont_write_bytecode and sys.pycache_prefix is not None
             and Path(sys.pycache_prefix).resolve().is_relative_to(fixtures)
             and not Path(sys.pycache_prefix).resolve().is_relative_to(view)
             and not Path(sys.pycache_prefix).resolve().is_relative_to(actual),
             "Quality proof must not load the retired Python cache")
    _require(_git(view, "rev-parse", "HEAD").decode("ascii").strip() == history.head
             and _git(view, "rev-parse", "HEAD^{tree}") == _git(actual, "rev-parse", "HEAD^{tree}"),
             "Quality proof root differs from actual current source")
    history.verify_all()
    rows = _tree_entries(actual, history.head)
    _verify_current_index(actual, rows)
    _verify_current_index(view, rows)
    _verify_current_working_sources(actual, rows)
    historical = {name: entry for name, entry in history.entries.items() if entry.historical}
    _verify_current_working_sources(view, {name: row for name, row in rows.items() if name not in historical})
    for name, entry in historical.items():
        data = _normal_working_file(view, name).read_bytes()
        _require(hashlib.sha256(data).hexdigest() == entry.original_sha256,
                 "Quality proof root contains changed original historic bytes")
    if history.source_commit == SOURCE_COMMIT:
        for name, data in _archived_reports(actual, rows).items():
            _require(_normal_working_file(view, name).read_bytes() == data,
                     "Quality proof contains changed archived reports")
    token = _QUALITY_PROOF.set(_QualityProofContext(actual, view, fixtures, history))
    try:
        yield
    finally:
        _QUALITY_PROOF.reset(token)
        history._same_head()


def _quality_root(root):
    context = _QUALITY_PROOF.get()
    if context is None:
        return False
    context.history._same_head()
    if root == context.proof_root:
        _require(_git(root, "rev-parse", "HEAD").decode("ascii").strip() == context.history.head,
                 "Existing quality proof source changed")
        return True
    # The existing test suite also has bounded synthetic fixtures, never a
    # production source. These roots may use the original raw-fixture logic.
    return ((root.is_relative_to(context.fixture_root)
             or root.is_relative_to(context.proof_root / "tests" / "fixtures"))
            and root != context.source_root)


def load_exact_grafana_profile(root):
    """Run only the original pure Grafana profile validator against exact proofs."""
    from scripts import check_grafana_source_build_20261114 as original

    root = Path(root).resolve(strict=True)
    if _quality_root(root):
        return original.load_profile(root)
    history = project_history(root)
    originals = {name: entry.original_sha256 for name, entry in history.entries.items() if entry.historical}
    with historical_proof_view(history, originals) as proof:
        # The fixed original pure load_profile function cannot select an arbitrary
        # callback. Production build/scan callers continue with their actual root.
        return original.load_profile(proof.root)


@contextmanager
def historical_review_files(root):
    """Isolate old technical evidence from current source, receipts and images."""
    root = Path(root).resolve(strict=True)
    if _quality_root(root):
        yield root
        return
    history = project_history(root)
    originals = {name: entry.original_sha256 for name, entry in history.entries.items() if entry.historical}
    with historical_proof_view(history, originals) as proof:
        yield proof.root


def load_exact_legacy_source_scope(root, policy_path, now):
    """Verify the original binding, graph and ELF inventory in the same view."""
    from scripts import check_fs_source_applicability as original

    _require(policy_path == original.POLICY, "Only the fixed legacy source scope is authorized")
    with historical_review_files(root) as view:
        policy, scope, binding = original.load_scope(view, policy_path, now)
        original.verify_legacy_compiled_scope(view, scope, binding)
        return policy, scope, binding


class ExactReviewedEvidence:
    """Bound path/digest reads: current tracked bytes or explicitly old proof."""
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.test_only = _quality_root(self.root)
        self.history = None if self.test_only else project_history(self.root)

    def read(self, name, expected):
        path = _relative(name).as_posix()
        _require(isinstance(expected, str) and SHA256.fullmatch(expected) is not None,
                 "An exact independent evidence SHA-256 is required")
        if self.test_only:
            _require(_quality_root(self.root), "Verified quality test context was lost")
            data = _normal_working_file(self.root, path).read_bytes()
        else:
            self.history._same_head()
            entry = self.history.entries.get(path)
            if entry is not None and entry.historical:
                return self.history.original_bytes(path, expected)
            data = _current_bytes(self.root, self.history.head, path, expected)
        _require(hashlib.sha256(data).hexdigest() == expected,
                 "The exact independently reviewed evidence bytes changed")
        return data
