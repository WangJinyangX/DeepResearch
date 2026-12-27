"""Replay the original source review outside the build and the user's worktrees."""
from functools import cache
from pathlib import Path
import tempfile

import pytest

from scripts import check_grafana_source_build_20261110 as grafana
from scripts import review_snapshot as snapshots
from scripts.historical_evidence import HistoryVerificationError, _git

ROOT = Path(__file__).resolve().parents[1]


def test_review_rejects_unlisted_revision():
    with pytest.raises(HistoryVerificationError, match="Unknown historical source"):
        snapshots.review_snapshot(ROOT, "HEAD")


@pytest.fixture
def isolated_snapshots(monkeypatch):
    # Never mutate or evict a snapshot held by another review in this process.
    local = cache(snapshots._materialize.__wrapped__)
    monkeypatch.setattr(snapshots, "_materialize", local)
    return local


def test_rejects_in_tree_temporary_directory_and_leaves_no_snapshot(monkeypatch, isolated_snapshots):
    with tempfile.TemporaryDirectory(dir=ROOT) as inside:
        monkeypatch.setattr(tempfile, "tempdir", inside)
        with pytest.raises(HistoryVerificationError, match="outside the source checkout"):
            snapshots.review_snapshot(ROOT, snapshots.GRAFANA_SOURCE)
        assert not list(Path(inside).iterdir())


def test_historical_grafana_review_rejects_a_changed_archived_dependency(isolated_snapshots):
    before = _git(ROOT, "worktree", "list", "--porcelain")
    view = snapshots.review_snapshot(ROOT, snapshots.GRAFANA_SOURCE)
    try:
        assert view != ROOT and not view.is_relative_to(ROOT)
        profile = grafana.load_profile(view)
        name = "deployment/security/grafana-source-20261110-evidence/extra22/source-ce471/package.json"
        assert name in profile["evidence_sha256"]
        assert _git(ROOT, "worktree", "list", "--porcelain") == before
        (view / name).write_bytes(b"{}\n")
        with pytest.raises(ValueError, match="Reviewed source/evidence bytes changed"):
            grafana.load_profile(view)
        with pytest.raises(HistoryVerificationError, match="review changed"):
            snapshots.review_snapshot(ROOT, snapshots.GRAFANA_SOURCE)
    finally:
        isolated_snapshots.cache_clear()
    assert not view.exists()
    assert _git(ROOT, "worktree", "list", "--porcelain") == before
