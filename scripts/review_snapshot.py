"""Process-owned snapshots of the two reviewed dependency baselines."""
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.historical_evidence import _checkout, _git, _require
from scripts.historical_evidence_view import _init_proof_git, _tree_entries, _verify_current_working_sources

GRAFANA_SOURCE = "78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8"
GO_SOURCE = "083fe5272cd0670e13d198bf5d774bfa5267248c"
TREES = {
    GRAFANA_SOURCE: "0583a42ab009974e6d329dc11e7b1f2aa7a052d9",
    GO_SOURCE: "2e3913ae8974585dfb4285e73d08429d76eb66a8",
}


@cache
def _materialize(root, commit):
    # Only the view owns these files. No persistent worktree registration or writable source index.
    directory = TemporaryDirectory(prefix="deepresearch-review-")
    try:
        view = Path(directory.name).resolve(strict=True)
        _require(not view.is_relative_to(root), "Review snapshot must stay outside the source checkout")
        rows = _tree_entries(root, commit)
        _init_proof_git(root, view, commit, ())
        _git(view, "checkout-index", "--all")
        _verify_current_working_sources(view, rows)
        return directory
    except BaseException:
        directory.cleanup()
        raise


def review_snapshot(root, commit):
    root = _checkout(Path(root))
    _require(commit in TREES, "Unknown historical source review")
    _git(root, "merge-base", "--is-ancestor", commit, "HEAD")
    _require(_git(root, "rev-parse", commit + "^{tree}").decode().strip() == TREES[commit],
             "Historical source tree changed")
    view = Path(_materialize(root, commit).name).resolve(strict=True)
    _require(_git(view, "rev-parse", "HEAD").decode().strip() == commit
             and not _git(view, "status", "--porcelain=v1", "--untracked-files=no"),
             "Historical source or dependency review changed")
    return view


if __name__ == "__main__":
    from scripts.check_grafana_source_build_20261110 import load_profile
    from scripts.check_grafana_source_scan_20261110 import verify_compiled

    snapshot = review_snapshot(Path(__file__).resolve().parents[1], GRAFANA_SOURCE)
    targets = verify_compiled(snapshot, load_profile(snapshot))
    print(f"Verified {len(targets)} historical Grafana targets at {GRAFANA_SOURCE}")
