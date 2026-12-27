"""Synthetic exact-current history view tests; never build or execute original artifacts."""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import unittest

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from scripts import historical_evidence_view as V  # noqa: E402
import test_historical_evidence as fixture  # noqa: E402

ERRORS = (fixture.H.HistoryVerificationError, V.HistoryVerificationError)


def test_archived_reports_never_replace_current_inputs(tmp_path):
    target = tmp_path / "review" / "facts.json"
    V._restore_reports(tmp_path, {"review/facts.json": b"original"})
    with pytest.raises(ERRORS, match="overlaps a current input"):
        V._restore_reports(tmp_path, {"review/facts.json": b"replacement"})
    assert target.read_bytes() == b"original"
    with pytest.raises(ERRORS, match="relative evidence path"):
        V._restore_reports(tmp_path, {"../outside": b"outside"})


def test_report_catalog_rejects_missing_and_substituted_bytes(monkeypatch):
    rows = {f"deployment/security/grafana-fixed-evidence/{i}.json": ("100644", "a" * 40, 1)
            for i in range(532)}
    monkeypatch.setattr(V, "_tree_entries", lambda root, revision: rows)
    monkeypatch.setattr(V, "_read_blobs", lambda root, sizes: {"a" * 40: b"x"})
    with pytest.raises(ERRORS, match="report inventory"):
        V._archived_reports(ROOT, {next(iter(rows))})
    with pytest.raises(ERRORS, match="names or content changed"):
        V._archived_reports(ROOT, {})


class ViewContract(unittest.TestCase):
    def setUp(self):
        self.base = fixture.HistoryContract()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def test_verified_view_restores_only_approved_real_history(self):
        b = self.base
        h = b.verifier()
        expected = {b.history: fixture.sha(b.old)}
        with V.historical_proof_view(h, expected) as proof:
            self.assertFalse(proof.root.is_relative_to(b.root))
            self.assertEqual(fixture.git(proof.root, "rev-parse", "HEAD"), fixture.git(b.root, "rev-parse", "HEAD"))
            self.assertEqual((proof.root / b.history).read_bytes(), b.old)
            self.assertEqual((proof.root / b.current).read_bytes(), b.new_current)
            self.assertEqual((proof.root / b.ordinary).read_bytes(), b.projected_doc)
            self.assertEqual(proof.recovered_historical_proofs, (b.history,))
            self.assertEqual((b.root / b.history).read_bytes(), b.projected)
            self.assertEqual((b.root / b.current).read_bytes(), b.new_current)
            self.assertEqual(hashlib.sha256((proof.root / b.history).read_bytes()).hexdigest(), expected[b.history])
        self.assertFalse(proof.root.exists())

    def test_unknown_and_nonhistorical_scope_fails_before_view(self):
        b = self.base
        h = b.verifier()
        for paths in (
            {},
            {b.current: fixture.sha(b.old_current)},
            {b.ordinary: fixture.sha(b.old_doc)},
            {b.history: "0" * 64},
        ):
            with self.subTest(scope=tuple(paths)), self.assertRaises(ERRORS):
                with V.historical_proof_view(h, paths):
                    self.fail("unapproved historical scope unexpectedly opened")

    def test_current_source_working_drift_fails(self):
        b = self.base
        h = b.verifier()
        b.write(b.current, b"dirty new source")
        with self.assertRaises(ERRORS):
            with V.historical_proof_view(h, {b.history: fixture.sha(b.old)}):
                self.fail("current source working drift unexpectedly entered proof view")

    def test_current_source_index_drift_fails(self):
        b = self.base
        h = b.verifier()
        b.write(b.current, b"dirty staged source")
        fixture.git(b.root, "add", "--", b.current)
        b.write(b.current, b.new_current)
        with self.assertRaises(ERRORS):
            with V.historical_proof_view(h, {b.history: fixture.sha(b.old)}):
                self.fail("current source index drift unexpectedly entered proof view")

    def test_current_source_drift_during_proof_fails(self):
        b = self.base
        h = b.verifier()
        opened = False
        with self.assertRaises(ERRORS):
            with V.historical_proof_view(h, {b.history: fixture.sha(b.old)}) as proof:
                opened = True
                self.assertEqual((proof.root / b.current).read_bytes(), b.new_current)
                b.write(b.current, b"synthetically modified source during proof")
        self.assertTrue(opened, "proof view must actually have opened before drift is introduced")
        self.assertFalse(proof.root.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
