"""Synthetic negative tests for exact historical proof, not vulnerability reproduction."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

P = Path(__file__).resolve().parents[1] / "scripts" / "historical_evidence.py"
SPEC = importlib.util.spec_from_file_location("historical_evidence", P)
H = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = H
SPEC.loader.exec_module(H)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], stderr=subprocess.PIPE, env=H._git_env()
    ).decode().strip()


class HistoryContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dr-historical-proof-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.name", "Synthetic fixture")
        git(self.root, "config", "user.email", "fixture@example.invalid")
        git(self.root, "config", "core.autocrlf", "false")
        git(self.root, "config", "commit.gpgsign", "false")
        self.history = "deployment/security/fixture-history.json"
        self.current = "backend/synthetic-current.py"
        self.ordinary = "docs/fixture-summary.md"
        self.manifest = "deployment/security/historical-evidence-projections.json"
        # Construct explicitly synthetic Windows path without embedding any real local path.
        synthetic_host_path = "/".join(("Q:", "Users", "Synthetic", "fixture"))
        self.old = json.dumps({"artifact": "synthetic", "path": synthetic_host_path}, sort_keys=True).encode()
        self.projected = b'{"artifact":"synthetic","path":"[historical local value redacted 0001]"}\n'
        self.old_doc = b"historical synthetic document\n"
        self.projected_doc = b"historical summary only\n"
        self.old_current = b"def value():\n    return 1\n"
        self.new_current = b"def value():\n    return 2\n"
        for p, b in {
            self.history: self.old,
            self.current: self.old_current,
            self.ordinary: self.old_doc,
        }.items():
            self.write(p, b)
        self.commit()
        self.source = git(self.root, "rev-parse", "HEAD")
        self.tree = git(self.root, "rev-parse", "HEAD^{tree}")
        self.rows = [
            self.row(self.history, self.old, self.projected, True),
            self.row(self.ordinary, self.old_doc, self.projected_doc, False),
        ]
        self.write(self.history, self.projected)
        self.write(self.ordinary, self.projected_doc)
        self.write(self.current, self.new_current)
        self.manifest_bytes = self.write_manifest()
        self.commit()

    def write(self, name, data):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def commit(self):
        git(self.root, "add", "--", ".")
        git(self.root, "commit", "-qm", "Synthetic fixture")

    def row(self, name, original, projection, historical):
        return {
            "path": name,
            "historical_verifier_may_need_original": historical,
            "original_git_blob": git(self.root, "rev-parse", self.source + ":" + name),
            "original_sha256": sha(original),
            "public_projection_sha256": sha(projection),
            "original_bytes": len(original),
            "public_projection_bytes": len(projection),
        }

    def write_manifest(self):
        b = json.dumps(
            {
                "schema": "deepresearch-historical-evidence-projection/1",
                "immutable_original_commit": self.source,
                "immutable_original_tree": self.tree,
                "entries": self.rows,
            },
            sort_keys=True,
        ).encode()
        self.write(self.manifest, b)
        return b

    def verifier(self, manifest=None):
        return H.ExactHistory(
            self.root,
            source_commit=self.source,
            source_tree=self.tree,
            manifest_path=self.manifest,
            manifest_sha256=sha(self.manifest_bytes if manifest is None else manifest),
            projection_rows=len(self.rows),
            historical_rows=sum(r["historical_verifier_may_need_original"] for r in self.rows),
        )

    def test_exact_original_and_current_projection(self):
        h = self.verifier()
        self.assertEqual(h.original_bytes(self.history, sha(self.old)), self.old)
        self.assertEqual(h.verify_all(), {"projection_count": 2, "historical_proof_count": 1})
        self.assertEqual((self.root / self.history).read_bytes(), self.projected)
        self.assertEqual((self.root / self.current).read_bytes(), self.new_current)

    def test_batch_returns_only_exact_requested_originals(self):
        history = self.verifier()
        self.assertEqual(history.verified_originals({self.history: sha(self.old)}), {self.history: self.old})
        for path, digest in ((self.history, sha(self.old_doc)), (self.current, sha(self.old_current)),
                             (self.ordinary, sha(self.old_doc))):
            with self.subTest(path=path), self.assertRaises(H.HistoryVerificationError):
                history.verified_originals({path: digest})

    def test_batch_rechecks_unrequested_projection_and_index(self):
        history = self.verifier()
        request = {self.history: sha(self.old)}
        self.write(self.ordinary, b"altered summary")
        with self.assertRaises(H.HistoryVerificationError):
            history.verified_originals(request)
        git(self.root, "add", "--", self.ordinary)
        self.write(self.ordinary, self.projected_doc)
        with self.assertRaises(H.HistoryVerificationError):
            history.verified_originals(request)

    def test_unknown_old_digest_is_not_accepted(self):
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.history, "0" * 64)

    def test_other_current_source_cannot_be_read_as_history(self):
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.current, sha(self.old_current))

    def test_ordinary_document_cannot_be_read_as_security_history(self):
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.ordinary, sha(self.old_doc))

    def test_modified_working_projection_fails(self):
        self.write(self.history, b"substituted public evidence")
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.history, sha(self.old))

    def test_modified_index_fails_even_with_restored_working_projection(self):
        self.write(self.history, b"substituted index evidence")
        git(self.root, "add", "--", self.history)
        self.write(self.history, self.projected)
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.history, sha(self.old))

    def test_modified_committed_projection_fails(self):
        self.write(self.history, b"substituted committed evidence")
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.history, sha(self.old))

    def test_changed_manifest_fails_even_if_commit_contains_it(self):
        self.write(self.manifest, b"changed manifest")
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier()

    def test_wrong_original_blob_or_hash_fails(self):
        for key, value in (("original_git_blob", "0" * 40), ("original_sha256", "0" * 64)):
            with self.subTest(key=key):
                previous = self.rows[0][key]
                self.rows[0][key] = value
                manifest = self.write_manifest()
                self.commit()
                with self.assertRaises(H.HistoryVerificationError):
                    self.verifier(manifest).original_bytes(self.history, self.rows[0]["original_sha256"])
                self.rows[0][key] = previous

    def test_production_source_cannot_be_reclassified_as_historical(self):
        self.rows.append(self.row(self.current, self.old_current, self.new_current, True))
        manifest = self.write_manifest()
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier(manifest)

    def test_manifest_path_traversal_rejected(self):
        self.rows[0]["path"] = "../escape.json"
        manifest = self.write_manifest()
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier(manifest)

    def test_head_drift_rejected_after_initialization(self):
        h = self.verifier()
        self.write(self.current, b"changed current source")
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            h.original_bytes(self.history, sha(self.old))

    def test_missing_working_projection_fails(self):
        (self.root / self.history).unlink()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier().original_bytes(self.history, sha(self.old))

    def test_reintroduced_machine_root_rejected_even_if_manifest_lists_its_hash(self):
        fake_root = "/".join(("Q:", "project", "Synthetic"))
        reintroduced = json.dumps({"path": fake_root}).encode()
        self.write(self.history, reintroduced)
        self.rows[0]["public_projection_sha256"] = sha(reintroduced)
        self.rows[0]["public_projection_bytes"] = len(reintroduced)
        manifest = self.write_manifest()
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier(manifest).original_bytes(self.history, sha(self.old))

    def test_duplicate_manifest_entry_rejected(self):
        self.rows.append(dict(self.rows[0]))
        manifest = self.write_manifest()
        self.commit()
        with self.assertRaises(H.HistoryVerificationError):
            self.verifier(manifest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
