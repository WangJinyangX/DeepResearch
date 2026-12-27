"""Synthetic compressed historical proof and retired-cache contracts; no real data."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import sys
import types

import pytest

from scripts import historical_evidence as H
from scripts import current_historical_profiles as C
from scripts import historical_evidence_view as V
import test_historical_evidence as fixture


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def compressed_history(tmp_path):
    class Fixture:
        def __init__(self):
            self.root = tmp_path / "source"
            self.root.mkdir()
            fixture.git(self.root, "init", "-q")
            fixture.git(self.root, "config", "user.name", "Synthetic fixture")
            fixture.git(self.root, "config", "user.email", "fixture@example.invalid")
            fixture.git(self.root, "config", "core.autocrlf", "false")
            fixture.git(self.root, "config", "commit.gpgsign", "false")
            self.gz = "deployment/security/synthetic-proof.json.gz"
            self.cache = H.RETIRED_CACHE
            self.current = "backend/current.txt"
            data = json.dumps({"origin": "/".join(("Q:", "Users", "Synthetic", "proof"))}).encode()
            self.raw = gzip.compress(data, mtime=0)
            self.raw_payload = data
            self.cache_bytes = b"synthetic non-executable historical byte sequence"
            self.current_bytes = b"current synthetic source"
            self.write(".gitignore", b"__pycache__/\n")
            for name, content in ((self.gz, self.raw), (self.cache, self.cache_bytes), (self.current, self.current_bytes)):
                self.write(name, content)
            fixture.git(self.root, "add", "-f", "--", self.cache)
            self.commit()
            self.source = fixture.git(self.root, "rev-parse", "HEAD")
            self.tree = fixture.git(self.root, "rev-parse", "HEAD^{tree}")
            self.gz_oid = fixture.git(self.root, "rev-parse", self.source + ":" + self.gz)
            self.summary = {
                "schema": "historical-private-evidence-summary/1",
                "original_git_commit": self.source,
                "original_git_blob": self.gz_oid,
                "original_compressed_bytes": len(self.raw),
                "original_compressed_sha256": sha(self.raw),
                "original_uncompressed_bytes": len(data),
                "original_uncompressed_sha256": sha(data),
                "current_scan_passed": False,
                "review_approvals_changed": False,
            }
            self.rows = [{
                "path": self.gz,
                "kind": "historical-security-gzip-summary",
                "historical_verifier_may_need_original": True,
                "original_sha256": sha(self.raw),
                "original_git_blob": self.gz_oid,
                "original_bytes": len(self.raw),
                "original_uncompressed_bytes": len(data),
                "original_uncompressed_sha256": sha(data),
                "public_representation": "gzip-summary-only",
            }, {
                "path": self.cache,
                "kind": "historical-compiled-cache-retirement",
                "historical_verifier_may_need_original": True,
                "original_sha256": sha(self.cache_bytes),
                "original_git_blob": fixture.git(self.root, "rev-parse", self.source + ":" + self.cache),
                "original_bytes": len(self.cache_bytes),
                "public_representation": "absent-current-tree",
                "public_projection_sha256": None,
                "public_projection_bytes": 0,
            }]
            fixture.git(self.root, "rm", "--", self.cache)
            self.rewrite_projection()

        def write(self, name, content):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        def commit(self):
            fixture.git(self.root, "add", "--", ".")
            fixture.git(self.root, "commit", "-qm", "Synthetic evidence")

        def rewrite_projection(self):
            self.projected = gzip.compress(json.dumps(self.summary, sort_keys=True).encode(), mtime=0)
            self.write(self.gz, self.projected)
            self.rows[0]["public_projection_sha256"] = sha(self.projected)
            self.rows[0]["public_projection_bytes"] = len(self.projected)
            self.manifest = json.dumps({"schema": "deepresearch-historical-evidence-projection/1",
                                        "immutable_original_commit": self.source,
                                        "immutable_original_tree": self.tree,
                                        "entries": self.rows}, sort_keys=True).encode()
            self.write(H.MANIFEST_PATH, self.manifest)
            self.commit()

        def verify(self):
            return H.ExactHistory(self.root, source_commit=self.source, source_tree=self.tree,
                                  manifest_path=H.MANIFEST_PATH, manifest_sha256=sha(self.manifest),
                                  projection_rows=2, historical_rows=2)

        def project(self, root):
            if Path(root).resolve() != self.root.resolve():
                raise H.HistoryVerificationError("Unknown actual synthetic source root")
            return self.verify()

        @property
        def originals(self):
            return {self.gz: sha(self.raw), self.cache: sha(self.cache_bytes)}

    # These contracts deliberately exercise the production-default consumer
    # boundary, even when the full suite itself is running inside an approved
    # outer quality proof context. Only this synthetic fixture owns the reset.
    token = C._QUALITY_PROOF.set(None)
    try:
        yield Fixture()
    finally:
        C._QUALITY_PROOF.reset(token)


def test_compressed_original_and_exact_retired_cache(compressed_history):
    b = compressed_history
    history = b.verify()
    assert history.verify_all() == {"projection_count": 2, "historical_proof_count": 2}
    assert history.original_bytes(b.gz, sha(b.raw)) == b.raw
    assert history.original_bytes(b.cache, sha(b.cache_bytes)) == b.cache_bytes
    assert not (b.root / b.cache).exists()
    with V.historical_proof_view(history, b.originals) as proof:
        assert (proof.root / b.gz).read_bytes() == b.raw
        assert (proof.root / b.cache).read_bytes() == b.cache_bytes
        assert (b.root / b.gz).read_bytes() == b.projected
        assert not (b.root / b.cache).exists()
    assert not proof.root.exists()


def test_original_uncompressed_digest_must_match_even_with_manifest_and_summary_bound(compressed_history):
    b = compressed_history
    b.summary["original_uncompressed_sha256"] = "0" * 64
    b.rows[0]["original_uncompressed_sha256"] = "0" * 64
    b.rewrite_projection()
    with pytest.raises(H.HistoryVerificationError, match="raw payload identity"):
        b.verify().original_bytes(b.gz, sha(b.raw))


def test_public_gzip_must_not_restore_local_value_even_if_digest_is_pinned(compressed_history):
    b = compressed_history
    b.summary["local"] = "/".join(("Q:", "project", "Synthetic"))
    b.rewrite_projection()
    with pytest.raises(H.HistoryVerificationError, match="local host root"):
        b.verify().verify_projection(b.gz)


def test_public_gzip_cannot_claim_current_scan(compressed_history):
    b = compressed_history
    b.summary["current_scan_passed"] = True
    b.rewrite_projection()
    with pytest.raises(H.HistoryVerificationError, match="identity or approval"):
        b.verify().verify_projection(b.gz)


def test_retired_cache_reintroduction_even_if_ignored_is_rejected(compressed_history):
    b = compressed_history
    b.write(b.cache, b.cache_bytes)
    with pytest.raises(H.HistoryVerificationError, match="current working tree"):
        b.verify().original_bytes(b.cache, sha(b.cache_bytes))


def test_retirement_cannot_reclassify_an_arbitrary_current_path(compressed_history):
    b = compressed_history
    b.rows[1]["path"] = b.current
    b.rewrite_projection()
    with pytest.raises(H.HistoryVerificationError):
        b.verify()


def test_current_consumers_do_not_fall_back_to_restored_raw_or_unknown_root(compressed_history, monkeypatch, tmp_path):
    b = compressed_history
    monkeypatch.setattr(C, "project_history", b.project)
    evidence = C.ExactReviewedEvidence(b.root)
    assert evidence.read(b.gz, sha(b.raw)) == b.raw
    assert evidence.read(b.current, sha(b.current_bytes)) == b.current_bytes
    with pytest.raises(H.HistoryVerificationError):
        evidence.read(b.gz, "0" * 64)
    unknown = tmp_path / "unknown"
    unknown.mkdir()
    with pytest.raises(H.HistoryVerificationError, match="Unknown actual"):
        C.ExactReviewedEvidence(unknown)
    b.write(b.gz, b.raw)
    with pytest.raises(H.HistoryVerificationError, match="working bytes changed"):
        C.ExactReviewedEvidence(b.root).read(b.gz, sha(b.raw))


def test_quality_context_exact_proof_only_and_bounded_fixture(compressed_history, monkeypatch, tmp_path):
    b = compressed_history
    monkeypatch.setattr(C, "project_history", b.project)
    fixture_dir = tmp_path / "test-fixtures"
    fixture_dir.mkdir()
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "pycache_prefix", str(fixture_dir / "cache"))
    outside = tmp_path / "unknown"
    outside.mkdir()
    with V.historical_proof_view(b.verify(), b.originals) as proof:
        with C.quality_test_proof_context(b.root, proof.root, fixture_dir):
            assert C.ExactReviewedEvidence(proof.root).read(b.gz, sha(b.raw)) == b.raw
            assert C.ExactReviewedEvidence(b.root).read(b.gz, sha(b.raw)) == b.raw
            (fixture_dir / "synthetic.txt").write_bytes(b"synthetic")
            assert C.ExactReviewedEvidence(fixture_dir).read("synthetic.txt", sha(b"synthetic")) == b"synthetic"
            with pytest.raises(H.HistoryVerificationError, match="Unknown actual"):
                C.ExactReviewedEvidence(outside)
        with pytest.raises(H.HistoryVerificationError, match="Unknown actual"):
            C.ExactReviewedEvidence(proof.root)


def test_quality_context_rejects_forged_raw_historical_view(compressed_history, monkeypatch, tmp_path):
    b = compressed_history
    monkeypatch.setattr(C, "project_history", b.project)
    fixtures = tmp_path / "test-fixtures"
    fixtures.mkdir()
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "pycache_prefix", str(fixtures / "cache"))
    with V.historical_proof_view(b.verify(), b.originals) as proof:
        (proof.root / b.gz).write_bytes(b"forged synthetic data")
        with pytest.raises(H.HistoryVerificationError, match="changed original historic"):
            with C.quality_test_proof_context(b.root, proof.root, fixtures):
                pytest.fail("forged historical proof entered")


def test_fixed_grafana_loader_uses_separate_exact_proof_without_changing_source(compressed_history, monkeypatch):
    b = compressed_history
    monkeypatch.setattr(C, "project_history", b.project)
    module = types.ModuleType("scripts.check_grafana_source_build_20261114")
    called = []
    def original_pure_loader(root):
        called.append(root)
        assert root != b.root and not root.is_relative_to(b.root)
        assert (root / b.gz).read_bytes() == b.raw
        assert (root / b.current).read_bytes() == b.current_bytes
        assert (b.root / b.gz).read_bytes() == b.projected
        return {"checked": True}
    module.load_profile = original_pure_loader
    # The fixed original package attribute is also the existing suite's
    # synthetic mock boundary. No production callback is injectable.
    import scripts
    monkeypatch.setattr(scripts, "check_grafana_source_build_20261114", module, raising=False)
    assert C.load_exact_grafana_profile(b.root) == {"checked": True}
    assert len(called) == 1 and not called[0].exists()


def test_fixed_legacy_scope_checks_only_the_historical_view(compressed_history, monkeypatch):
    b = compressed_history
    monkeypatch.setattr(C, "project_history", b.project)
    import scripts

    module = types.ModuleType("scripts.check_fs_source_applicability")
    module.POLICY = "synthetic-fixed-source-scope.json"
    called = []

    def original_pure_scope(root, policy, now):
        called.append(root)
        assert policy == module.POLICY and now == "exact synthetic time"
        assert root != b.root and not root.is_relative_to(b.root)
        assert (root / b.gz).read_bytes() == b.raw
        assert (root / b.current).read_bytes() == b.current_bytes
        assert (b.root / b.gz).read_bytes() == b.projected
        return ("original policy", "original scope", "original binding")

    verified = []

    def check_graph(root, scope, binding):
        assert root == called[0] and (root / b.gz).read_bytes() == b.raw
        verified.append((scope, binding))

    module.load_scope = original_pure_scope
    module.verify_legacy_compiled_scope = check_graph
    monkeypatch.setattr(scripts, "check_fs_source_applicability", module, raising=False)
    assert C.load_exact_legacy_source_scope(b.root, module.POLICY, "exact synthetic time") == (
        "original policy", "original scope", "original binding")
    assert len(called) == 1 and not called[0].exists()
    assert verified == [("original scope", "original binding")]
    with pytest.raises(H.HistoryVerificationError, match="fixed legacy source scope"):
        C.load_exact_legacy_source_scope(b.root, "changed-policy.json", "exact synthetic time")
    assert len(called) == 1
    (b.root / b.gz).write_bytes(b"forged synthetic current projection")
    with pytest.raises(H.HistoryVerificationError):
        C.load_exact_legacy_source_scope(b.root, module.POLICY, "exact synthetic time")
    assert len(called) == 1
