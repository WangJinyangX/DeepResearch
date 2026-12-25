"""Synthetic artifact ancestor/context proof tests; no network or Docker."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from scripts import check_artifact_source_reuse as gate  # noqa: E402
import test_historical_evidence as fixture  # noqa: E402


class ArtifactHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dr-reuse-projection-fixture-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        fixture.git(self.root, "init", "-q")
        fixture.git(self.root, "config", "user.name", "Synthetic fixture")
        fixture.git(self.root, "config", "user.email", "fixture@example.invalid")
        fixture.git(self.root, "config", "core.autocrlf", "false")
        fixture.git(self.root, "config", "commit.gpgsign", "false")
        self.proofs = sorted(gate.HISTORICAL_REUSE_EVIDENCE)
        self.recipe = "deployment/docker/synthetic-recipe"
        self.manifest = "deployment/security/historical-evidence-projections.json"
        fake_path = "/".join(("Q:", "Users", "Synthetic", "fixture"))
        self.originals = {
            name: json.dumps({"synthetic_record": index, "path": fake_path}).encode()
            for index, name in enumerate(self.proofs)
        }
        self.recipe_bytes = b"immutable synthetic recipe\n"
        for name, raw in self.originals.items():
            self.write(name, raw)
        self.write(self.recipe, self.recipe_bytes)
        self.commit()
        self.ancestor = fixture.git(self.root, "rev-parse", "HEAD")
        self.tree = fixture.git(self.root, "rev-parse", "HEAD^{tree}")
        fixture.git(self.root, "tag", "fixed-artifact", self.ancestor)
        self.expected = {name: fixture.sha(raw) for name, raw in self.originals.items()}
        self.expected[self.recipe] = fixture.sha(self.recipe_bytes)
        self.projections = {
            name: json.dumps({"synthetic_record": index, "path": "[historical local value redacted]"}).encode()
            for index, name in enumerate(self.proofs)
        }
        rows = [
            {
                "path": name,
                "historical_verifier_may_need_original": True,
                "original_git_blob": fixture.git(self.root, "rev-parse", self.ancestor + ":" + name),
                "original_sha256": self.expected[name],
                "original_bytes": len(self.originals[name]),
                "public_projection_sha256": fixture.sha(self.projections[name]),
                "public_projection_bytes": len(self.projections[name]),
            }
            for name in self.proofs
        ]
        manifest = {
            "schema": "deepresearch-historical-evidence-projection/1",
            "immutable_original_commit": self.ancestor,
            "immutable_original_tree": self.tree,
            "entries": rows,
        }
        self.manifest_bytes = json.dumps(manifest, sort_keys=True).encode()
        for name, data in self.projections.items():
            self.write(name, data)
        self.write(self.manifest, self.manifest_bytes)
        self.commit()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def commit(self):
        fixture.git(self.root, "add", "--", ".")
        fixture.git(self.root, "commit", "-qm", "Synthetic fixture")

    def verify(self, *, with_history=True):
        history = None
        if with_history:
            history = fixture.H.ExactHistory(
                self.root,
                source_commit=self.ancestor,
                source_tree=self.tree,
                manifest_path=self.manifest,
                manifest_sha256=fixture.sha(self.manifest_bytes),
                projection_rows=2,
                historical_rows=2,
            )
        return gate.verify_snapshot(
            self.root, self.expected, built_from=self.ancestor, tags=("fixed-artifact",), history=history,
        )

    def test_exact_ancestor_two_history_projections_and_current_recipe(self):
        result = self.verify()
        self.assertTrue(result["passed"])
        self.assertEqual(result["unchanged_frozen_files"], 1)
        self.assertEqual(result["verified_exact_historical_originals_and_current_public_projections"], 2)
        for name in self.proofs:
            self.assertEqual((self.root / name).read_bytes(), self.projections[name])

    def test_legacy_mode_must_not_accept_projected_proofs(self):
        with self.assertRaises(ValueError):
            self.verify(with_history=False)

    def test_current_recipe_working_drift_fails(self):
        self.write(self.recipe, b"changed recipe")
        with self.assertRaises(ValueError):
            self.verify()

    def test_current_recipe_committed_drift_fails(self):
        self.write(self.recipe, b"changed recipe")
        self.commit()
        with self.assertRaises(ValueError):
            self.verify()

    def test_current_recipe_index_drift_fails(self):
        self.write(self.recipe, b"changed index recipe")
        fixture.git(self.root, "add", "--", self.recipe)
        self.write(self.recipe, self.recipe_bytes)
        with self.assertRaises(ValueError):
            self.verify()

    def test_projection_working_drift_fails(self):
        self.write(self.proofs[0], b"changed projection")
        with self.assertRaises(ValueError):
            self.verify()

    def test_historical_original_digest_cannot_change(self):
        self.expected[self.proofs[0]] = "0" * 64
        with self.assertRaises(ValueError):
            self.verify()

    def test_moved_original_artifact_tag_fails(self):
        fixture.git(self.root, "tag", "-f", "fixed-artifact", "HEAD")
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main(verbosity=2)
