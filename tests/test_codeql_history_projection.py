"""Synthetic current-vs-historical CodeQL/API proof cases. No exploit reproduction."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from scripts import check_codeql_results as gate  # noqa: E402
import test_historical_evidence as fixture  # noqa: E402


class CurrentReviewHistoryTests(unittest.TestCase):
    def setUp(self):
        self.b = fixture.HistoryContract()
        self.b.setUp()
        self.addCleanup(self.b.doCleanups)
        self.history = self.b.verifier()
        self.finding = {
            "sarif": "synthetic.sarif",
            "rule_id": "fixture/reviewed",
            "result": {
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": self.b.current},
                    "region": {"startLine": 1, "startColumn": 1, "endColumn": 4},
                }}],
                "message": {"text": "Synthetic review identity"},
            },
        }
        self.record = {
            "schema": "codeql-exact-reviewed-findings-v1",
            "historical_projection_manifest_sha256": self.history.manifest_sha256,
            "findings": [{
                "reason": "false positive",
                "justification": "Synthetic exact source and separate historical proof contract",
                "identity": gate.finding_identity(self.finding),
                "evidence_sha256": {
                    self.b.current: fixture.sha(self.b.new_current),
                    self.b.history: fixture.sha(self.b.old),
                },
                "historical_evidence_paths": [self.b.history],
            }],
        }

    def verify(self, findings=None, *, with_history=True):
        review = self.b.root / "fixture-review.json"
        review.write_text(json.dumps(self.record), encoding="utf-8")
        return gate.reviewed_findings(
            [self.finding] if findings is None else findings,
            review,
            self.b.root,
            history=self.history if with_history else None,
        )

    def test_only_exact_identity_reviewed_new_result_remains_unresolved(self):
        unknown = deepcopy(self.finding)
        unknown["result"]["locations"][0]["physicalLocation"]["region"]["startLine"] = 2
        original = deepcopy([self.finding, unknown])
        result = self.verify([self.finding, unknown])
        self.assertEqual(result, ([self.finding], [unknown]))
        self.assertEqual([self.finding, unknown], original)

    def test_missing_explicit_history_mode_fails(self):
        with self.assertRaises(ValueError):
            self.verify(with_history=False)

    def test_missing_or_extra_declared_history_fails(self):
        for declared in ([], [self.b.history, self.b.current], [self.b.history] * 2):
            self.record["findings"][0]["historical_evidence_paths"] = declared
            with self.subTest(declared=declared), self.assertRaises(ValueError):
                self.verify()

    def test_current_finding_source_cannot_be_history(self):
        self.finding["result"]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] = self.b.history
        self.record["findings"][0]["identity"] = gate.finding_identity(self.finding)
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_original_digest_fails(self):
        self.record["findings"][0]["evidence_sha256"][self.b.history] = "0" * 64
        with self.assertRaises(ValueError):
            self.verify()

    def test_current_source_drift_fails(self):
        self.b.write(self.b.current, b"changed current source")
        with self.assertRaises(ValueError):
            self.verify()

    def test_current_projection_drift_fails(self):
        self.b.write(self.b.history, b"changed public projection")
        with self.assertRaises(ValueError):
            self.verify()

    def test_unresolved_risk_reason_still_fails(self):
        self.record["findings"][0]["reason"] = "risk accepted"
        with self.assertRaises(ValueError):
            self.verify()


    def test_actual_draft_cli_threshold_and_missing_history_fail_closed(self):
        directory = self.b.root / "scan"
        directory.mkdir()
        review = self.b.root / "empty-review.json"
        review.write_text(json.dumps({"schema": "codeql-exact-reviewed-findings-v1", "findings": []}), encoding="utf-8")
        scan = directory / "synthetic.sarif"
        result = deepcopy(self.finding["result"])
        result["ruleId"] = "fixture/reviewed"
        document = {
            "version": "2.1.0",
            "runs": [{
                "tool": {"driver": {"rules": [{
                    "id": "fixture/reviewed",
                    "properties": {"tags": ["security"], "security-severity": "8.0"},
                }]}},
                "results": [result],
            }],
        }
        scan.write_text(json.dumps(document), encoding="utf-8")
        cmd = [sys.executable, str(Path(gate.__file__).resolve()), str(directory), "--reviewed-findings", str(review)]
        blocked = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("security findings: 1", blocked.stdout)
        document["runs"][0]["results"] = []
        scan.write_text(json.dumps(document), encoding="utf-8")
        clean = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(clean.returncode, 0)
        self.assertIn("security findings: 0", clean.stdout)
        missing_proof = subprocess.run([*cmd, "--verified-historical-evidence"], capture_output=True, text=True)
        self.assertNotEqual(missing_proof.returncode, 0)

    def test_manifest_scope_mismatch_fails(self):
        self.record["historical_projection_manifest_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main(verbosity=2)
