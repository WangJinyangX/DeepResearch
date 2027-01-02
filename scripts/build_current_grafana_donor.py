"""Build or verify the fixed Grafana donor from the actual current checkout.

The original recipes, profile and payload verification are unchanged.
Extract only their checked inputs and plugin locks from the corresponding Git trees.
Historical profile views are never used as Docker build contexts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import build_go_otel_security_20261114 as original  # noqa: E402
from scripts.current_historical_profiles import load_exact_grafana_profile  # noqa: E402
from scripts.historical_evidence import _git, _normal_working_file, _read_blobs  # noqa: E402
from scripts.historical_evidence_view import _tree_entries  # noqa: E402
from scripts.review_snapshot import GRAFANA_SOURCE, review_snapshot  # noqa: E402


PLUGIN_ROOT = "deployment/vendors/grafana-20261107/plugins"
RETAINED_TREE = "2ab0fe42f71462b2145e0cbe75583f55abc86070"
RETAINED_LOCKS = "2c6da808a7b67fdb60a54b272910ad28cf16ce9e94b5dafaed7a3dcfb7afdc31"
CURRENT_LOCKS = "b1e84be099afd4fe5e250fc26e16a15644d1df7a4a673d07e6b8c72c41fc63c1"


def plugin_inputs(root):
    directory = root / PLUGIN_ROOT
    files = [path for path in directory.rglob("*") if not path.is_dir()]
    names = [path.relative_to(root).as_posix() for path in files]
    return {name: hashlib.sha256(_normal_working_file(root, name).read_bytes()).hexdigest() for name in sorted(names)}


def check_plugins(plugins, expected):
    manifest = "".join(f"{name} {plugins[name]}\n" for name in sorted(plugins))
    if len(plugins) != 28 or hashlib.sha256(manifest.encode()).hexdigest() != expected:
        raise ValueError("Grafana donor plugin lock inventory changed")


def stage_inputs(revision, sources, dest, *, retained):
    # Never expose an old proof view, personal files or an unrelated checkout to Docker.
    if retained:
        if revision != original.RETAINED_20261112_SOURCE:
            raise ValueError("Unexpected retained Grafana revision")
        _git(ROOT, "merge-base", "--is-ancestor", revision, "HEAD")
        if _git(ROOT, "rev-parse", revision + "^{tree}").decode().strip() != RETAINED_TREE:
            raise ValueError("Retained Grafana tree changed")
    elif revision != _git(ROOT, "rev-parse", "HEAD").decode().strip():
        raise ValueError("Current Grafana revision changed")
    tree = _tree_entries(ROOT, revision)
    selected = {k: v for k, v in tree.items() if k in sources or k.startswith(PLUGIN_ROOT + "/")}
    objects = _read_blobs(ROOT, {oid: size for _, oid, size in selected.values()})
    hashes = {k: hashlib.sha256(objects[oid]).hexdigest() for k, (_, oid, _) in selected.items()}
    plugins = {k: v for k, v in hashes.items() if k.startswith(PLUGIN_ROOT + "/")}
    check_plugins(plugins, RETAINED_LOCKS if retained else CURRENT_LOCKS)
    if hashes != sources | plugins:
        raise ValueError("Grafana context differs from the exact source profile")
    dest.mkdir()
    for name, (mode, oid, _) in selected.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(objects[oid])
        path.chmod(int(mode, 8) & 0o777)
    return hashes


def verify_staged(dest, expected):
    if dest.is_symlink() or any(p.is_symlink() for p in dest.rglob("*")):
        raise ValueError("Linked Grafana build input")
    actual = {p.relative_to(dest).as_posix(): original.old.digest(p) for p in dest.rglob("*") if p.is_file()}
    if actual != expected:
        raise ValueError("Grafana staged source changed")


def verified_runtime(profile, output):
    facts = original.capture(profile["image"], output)
    expected = profile["expected"]
    if (facts["runtime_manifest_sha256"] != expected["runtime_manifest_sha256"]
            or original.old.runtime_config(facts["inspection"]["Config"]) != expected["runtime_config"]):
        raise ValueError("The retained Grafana runtime differs from its complete verified payload")
    original.write(output.parent / (output.name + "-identity.json"),
                   {key: facts[key] for key in ("image_id", "diff_ids", "runtime_manifest_sha256")})


def build_from_inputs(output, contexts, profile, revision, *, retained):
    inputs = profile["source_inputs"]
    dest = output / "context"
    hashes = stage_inputs(revision, inputs, dest, retained=retained)
    original.write(output / "input-manifest.json", {"revision": revision, "inputs": hashes,
                   "input_only": retained, "new_runtime_approved": False})
    command = ["docker", "buildx", "build", "--progress", "plain", "--load", "--pull=false",
               "--metadata-file", str(output / "build-metadata.json")]
    for name, path in contexts.items():
        if not path.is_dir() or path.is_symlink():
            raise ValueError("An explicit source transport is unavailable")
        command += ["--build-context", name + "=" + str(path.resolve())]
    label = revision + ("+uncommitted-validation-inputs" if retained else "")
    command += ["--build-arg", "PROJECT_SOURCE_REVISION=" + label,
                "--build-arg", "PROJECT_INPUTS_SHA256=" + original.old.manifest_hash(inputs),
                "--tag", profile["image"], "--file", str(dest / profile["dockerfile"]), str(dest)]
    verify_staged(dest, hashes)
    original.logged(command, output, "build")
    verify_staged(dest, hashes)


def prepare_contexts(args, output):
    transport = args.module_transport or original.CACHE / "module-transport"
    original.logged([sys.executable, "-B", ROOT / "scripts/prefetch_go_security_modules_20261112.py",
                     "--output", transport, "--receipt", output / "module-transport.json"], output, "module-prefetch")
    source = args.source_repository or original.CACHE / "grafana-source.git"
    original.logged([sys.executable, "-B", ROOT / "deployment/vendors/grafana-20261110/prefetch_source.py",
                     "--output", source, "--evidence", output / "source-transport"], output, "source-prefetch")
    empty = output / "empty-module-transport"
    empty.mkdir()
    contexts = dict(securitymodules=transport, grafanasource=source,
                    moduletransport=args.retained_module_transport or empty, thrifttransport=args.thrift_transport or empty)
    baseline = original.common.prior_profile(ROOT)
    if original.old.digest(ROOT / original.common.PRIOR_PROFILE_PATH) != (
        "383bd7313a93158fd7ea970595f5df605cc18eb7ed86c31288f0c01ebd3430bc"
    ):
        raise ValueError("Retained Grafana profile changed")
    if subprocess.run(["docker", "image", "inspect", baseline["image"]], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        # The CI entry prepares 20261110 first. Its immutable profile is a read-only proof, never a build root.
        prior = original.old.load_profile(review_snapshot(ROOT, GRAFANA_SOURCE))
        verified_runtime(prior, output / "previous-20261110")
        retained = output / "retained-20261112-build"
        retained.mkdir()
        build_from_inputs(retained, contexts, baseline, original.RETAINED_20261112_SOURCE, retained=True)
    verified_runtime(baseline, output / "previous-runtime-actual")
    return contexts


def build(args):
    if args.artifact != "grafana":
        raise ValueError("Only the fixed Grafana donor can use this current entry")
    output = args.output_dir.resolve()
    if output.exists() or args.output_dir.is_symlink() or not output.is_relative_to(ROOT / ".cache"):
        raise ValueError("Use a new evidence directory under this checkout .cache")
    output.mkdir(parents=True)
    gate = original.consumer("grafana")
    profile = load_exact_grafana_profile(ROOT)
    sources = original.source_inputs("grafana")
    if profile["source_inputs"] != sources:
        raise ValueError("Current build inputs differ from the exact reviewed source profile")
    check_plugins(plugin_inputs(ROOT), CURRENT_LOCKS)
    if not args.no_build:
        contexts = prepare_contexts(args, output)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
        build_from_inputs(output, contexts, profile, revision, retained=False)
    check_plugins(plugin_inputs(ROOT), CURRENT_LOCKS)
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
