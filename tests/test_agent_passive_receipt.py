"""Synthetic-only checks; this suite never starts a container."""
import tempfile
import unittest
from pathlib import Path

from scripts import agent_passive_receipt as receipt


class PassiveReceiptTests(unittest.TestCase):
    def setUp(self):
        self.image = "sha256:" + "a" * 64
        self.layers = ["sha256:" + "b" * 64]
        self.scan = {"Metadata": {"ImageID": self.image, "DiffIDs": self.layers,
                                  "ImageConfig": {"Env": ["SYNTHETIC_SECRET=test"]}},
                     "Results": [{"Class": "os-pkgs", "Type": "debian",
                                  "Packages": [{"Name": "synthetic", "Version": "1", "Arch": "amd64"}]}]}

    def test_package_summary_whitelists_output(self):
        result = receipt.package_receipt(self.scan, self.image, self.layers)
        self.assertEqual(set(result), {"count", "sha256"})
        self.assertEqual(result["count"], 1)
        self.assertNotIn("SYNTHETIC_SECRET", str(result))
        self.scan["Results"][0]["Packages"][0]["Version"] = "2"
        self.assertNotEqual(result["sha256"], receipt.package_receipt(self.scan, self.image, self.layers)["sha256"])

    def test_wrong_image_or_layer_is_rejected(self):
        with self.assertRaises(ValueError):
            receipt.package_receipt(self.scan, "sha256:" + "c" * 64, self.layers)
        with self.assertRaises(ValueError):
            receipt.package_receipt(self.scan, self.image, [])

    def test_missing_package_inventory_is_rejected(self):
        self.scan["Results"] = []
        with self.assertRaises(ValueError):
            receipt.package_receipt(self.scan, self.image, self.layers)

    def test_closure_summary_rejects_extra_fields(self):
        row = {"files": 1, "sha256": "a" * 64}
        result = {"native_selected": dict(row), "python_selected": dict(row)}
        self.assertEqual(receipt.safe_closures(result), result)
        result["python_selected"]["raw_private"] = "synthetic"
        with self.assertRaises(ValueError):
            receipt.safe_closures(result)

    def test_selected_python_metadata_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "fake.py").write_text("print('synthetic')", encoding="utf-8")
            (root / ".env").write_text("FAKE_SECRET=synthetic", encoding="utf-8")
            first = receipt.closure([directory], python=True)
            self.assertEqual(set(first), {"files", "sha256"})
            self.assertEqual(first["files"], 1)
            (root / ".env").write_text("CHANGED=synthetic", encoding="utf-8")
            self.assertEqual(first, receipt.closure([directory], python=True))
            (root / "fake.py").write_text("print('updated')", encoding="utf-8")
            self.assertNotEqual(first, receipt.closure([directory], python=True))

    def test_exact_checked_out_source_must_match_ci_identity(self):
        source, tree = "a" * 40, "b" * 40
        receipt.source_identity(source, tree, source)
        for expected in ("c" * 40, "", "bad"):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                receipt.source_identity(source, tree, expected)

    def test_container_command_disallows_pulls_and_tag_identity(self):
        arguments = receipt.container_command(self.image)
        self.assertEqual(arguments[arguments.index("--pull") + 1], "never")
        self.assertIn(self.image, arguments)
        with self.assertRaises(ValueError):
            receipt.container_command("missing:latest")

    def test_workflow_uses_separate_evidence_only_artifact(self):
        import yaml
        workflow = yaml.safe_load(Path(".github/workflows/security.yml").read_bytes())
        steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
        raw = next(step for step in steps if step.get("with", {}).get("name", "").startswith("application-security-"))
        upload = next(step for step in steps if step.get("name") == "Upload selected Agent evidence-only receipt")
        self.assertNotIn("agent-passive-receipt", raw["with"]["path"])
        self.assertEqual(upload["with"]["path"], ".cache/eval/agent-passive-receipt.json")
        self.assertIs(upload["with"]["include-hidden-files"], True)
        self.assertTrue(upload["with"]["name"].startswith("agent-passive-evidence-only-"))

    def test_phase_errors_never_include_input_values(self):
        def fail():
            raise ValueError("SYNTHETIC_PRIVATE_VALUE")
        with self.assertRaises(receipt.EvidenceUnavailable) as error:
            receipt.stage("scan_identity_inventory", fail)
        self.assertEqual(error.exception.stage, "scan_identity_inventory")
        self.assertEqual(error.exception.error_type, "ValueError")
        self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", str(error.exception))
        with self.assertRaises(ValueError):
            receipt.stage("unreviewed_arbitrary_phase", fail)

    def test_optional_docker_entrypoint_and_command_counts(self):
        import json
        from unittest.mock import patch
        fields = [self.image, "linux", "amd64", self.layers, "10001:10001", "/app", 0, 0]
        with patch.object(receipt, "run", return_value=b"\t".join(json.dumps(x).encode() for x in fields)) as run:
            result = receipt.identity(self.image)
        fmt = run.call_args.args[-2]
        self.assertIn("{{json .ID}}", fmt)
        self.assertNotIn("{{json .Id}}", fmt)
        self.assertIn("{{if .Config.Entrypoint}}{{len .Config.Entrypoint}}{{else}}0{{end}}", fmt)
        self.assertIn("{{if .Config.Cmd}}{{len .Config.Cmd}}{{else}}0{{end}}", fmt)
        self.assertNotIn("Config.Env", fmt)
        self.assertEqual(result["entrypoint_count"], 0)
        self.assertEqual(result["command_count"], 0)
        self.assertNotIn("10001:10001", str(result))
        self.assertNotIn("/app", str(result))
