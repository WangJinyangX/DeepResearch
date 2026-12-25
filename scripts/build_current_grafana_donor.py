"""Build or verify the fixed Grafana donor from the actual current checkout.

The original donor recipe, source inputs and payload verification are unchanged.
Only the original pure historical profile read is adapted to the fixed proof view.
The proof view is never a build context, image root or source revision.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import build_go_otel_security_20261114 as original  # noqa: E402
from scripts.current_historical_profiles import load_exact_grafana_profile  # noqa: E402


def build(args):
    if args.artifact != "grafana":
        raise ValueError("Only the fixed Grafana donor can use this current entry")
    output = args.output_dir.resolve()
    if output.exists() or output.is_symlink() or not output.is_relative_to((ROOT / ".cache").resolve()):
        raise ValueError("Use a new evidence directory under this checkout .cache")
    output.mkdir(parents=True)
    gate = original.consumer("grafana")
    profile = load_exact_grafana_profile(ROOT)
    sources = original.source_inputs("grafana")
    if profile["source_inputs"] != sources:
        raise ValueError("Current build inputs differ from the exact reviewed source profile")
    if not args.no_build:
        contexts = original.prepare_contexts(args, output)
        command = ["docker", "buildx", "build", "--progress", "plain", "--load", "--pull=false",
                   "--metadata-file", str(output / "build-metadata.json")]
        for name, path in contexts.items():
            if not path.is_dir() or path.is_symlink():
                raise ValueError("An explicit source transport is unavailable")
            command += ["--build-context", name + "=" + str(path.resolve())]
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
        command += ["--build-arg", "PROJECT_SOURCE_REVISION=" + revision,
                    "--build-arg", "PROJECT_INPUTS_SHA256=" + original.old.manifest_hash(sources),
                    "--tag", gate.IMAGE, "--file", gate.DOCKERFILE, "."]
        original.logged(command, output, "build")
    if original.source_inputs("grafana") != sources:
        raise ValueError("Build inputs changed during the build; no receipt was issued")
    receipt = original.image_facts("grafana", output, sources)
    receipt["preparation_only"] = False
    inspection, = json.loads(subprocess.check_output(["docker", "image", "inspect", gate.IMAGE]))
    gate.verify_receipt(receipt, inspection, profile, root=ROOT)
    original.write(output / "build-receipt.json", receipt)
    original.write(original.CACHE / "grafana" / "build-receipt.json", receipt)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", choices=("grafana",), required=True)
    parser.add_argument("--output-dir", type=Path, default=original.CACHE / ("run-" + uuid.uuid4().hex[:12]))
    parser.add_argument("--no-build", action="store_true")
    for name in ("source-repository", "module-transport", "retained-module-transport", "thrift-transport"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args(argv)
    try:
        receipt = build(args)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"passed": False, "error_type": type(error).__name__,
                          "error": str(error)[:240] if isinstance(error, ValueError) else "Build failed; logs retained"}))
        return 1
    print(json.dumps({"passed": True, "operational_build": True, "preparation_only": False,
                      "image_id": receipt["image_id"], "binary_redistribution_approved": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
