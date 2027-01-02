"""The current donor adapter retains the exact original build and verify boundaries."""
from types import SimpleNamespace

import pytest

from scripts import build_current_grafana_donor as current


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    cache = root / ".cache"
    cache.mkdir()
    transport = tmp_path / "transport"
    transport.mkdir()
    original = current.original
    sources = {"reviewed-recipe": "exact synthetic source identity"}
    calls = []
    writes = []
    profile = {"source_inputs": sources}
    gate = SimpleNamespace(IMAGE="synthetic-reviewed-donor", DOCKERFILE="synthetic-fixed-recipe")
    args = SimpleNamespace(artifact="grafana", output_dir=cache / "run", no_build=True)
    monkeypatch.setattr(current, "ROOT", root)
    monkeypatch.setattr(original, "CACHE", cache)
    monkeypatch.setattr(current, "load_exact_grafana_profile",
                        lambda actual: calls.append(("profile", actual)) or profile)
    monkeypatch.setattr(original, "consumer", lambda artifact: gate)
    monkeypatch.setattr(original, "source_inputs", lambda artifact: sources.copy())
    monkeypatch.setattr(current, "plugin_inputs", lambda root: {})
    monkeypatch.setattr(current, "check_plugins", lambda locks, digest: None)
    monkeypatch.setattr(current, "stage_inputs", lambda *a, **kw: {})
    monkeypatch.setattr(current, "verify_staged", lambda *a: None)
    profile.update(image=gate.IMAGE, dockerfile=gate.DOCKERFILE)
    monkeypatch.setattr(current, "prepare_contexts",
                        lambda a, out: calls.append(("prepare", out)) or {"native": transport})
    monkeypatch.setattr(original, "logged",
                        lambda command, output, key: calls.append(("build", command, output, key)))
    collect_facts = original.image_facts
    monkeypatch.setattr(original, "image_facts",
                        lambda artifact, output, inputs: calls.append(("facts", artifact, inputs))
                        or {"image_id": "actual-synthetic-image"})
    monkeypatch.setattr(original, "write", lambda path, data: writes.append((path, data.copy())))

    def check_output(command, **kwargs):
        if command[:2] == ["git", "rev-parse"]:
            assert kwargs["cwd"] == root
            return b"actual-current-commit"
        assert command == ["docker", "image", "inspect", gate.IMAGE]
        return b'[{"Id":"actual-synthetic-image"}]'

    def verify(receipt, inspection, bound, *, root):
        assert bound == profile and receipt["preparation_only"] is False
        assert inspection["Id"] == receipt["image_id"]
        calls.append(("verify", root))

    monkeypatch.setattr(current.subprocess, "check_output", check_output)
    gate.verify_receipt = verify
    return SimpleNamespace(root=root, cache=cache, transport=transport, original=original,
                           profile=profile, sources=sources, gate=gate, args=args,
                           calls=calls, writes=writes, collect_facts=collect_facts)


@pytest.mark.parametrize("hit", [False, True])
def test_fixed_current_donor_uses_actual_root_and_original_verification(isolated, hit):
    i = isolated
    i.args.no_build = hit
    receipt = current.build(i.args)
    assert receipt["preparation_only"] is False
    assert i.calls[0] == ("profile", i.root)
    assert i.calls[-1] == ("verify", i.root)
    expected = [i.args.output_dir / "build-receipt.json", i.original.CACHE / "grafana" / "build-receipt.json"]
    if not hit:
        expected.insert(0, i.args.output_dir / "input-manifest.json")
        assert i.writes[0][1]["revision"] == "actual-current-commit"
        assert i.writes[0][1]["new_runtime_approved"] is False
    assert [path for path, _ in i.writes] == expected
    builds = [row for row in i.calls if row[0] == "build"]
    if hit:
        assert not builds and not any(row[0] == "prepare" for row in i.calls)
    else:
        assert len(builds) == 1
        cmd = builds[0][1]
        assert cmd == ["docker", "buildx", "build", "--progress", "plain", "--load", "--pull=false",
                       "--metadata-file", str(i.args.output_dir.resolve() / "build-metadata.json"),
                       "--build-context", "native=" + str(i.transport.resolve()),
                       "--build-arg", "PROJECT_SOURCE_REVISION=actual-current-commit",
                       "--build-arg", "PROJECT_INPUTS_SHA256=" + i.original.old.manifest_hash(i.sources),
                       "--tag", i.gate.IMAGE, "--file", str(i.args.output_dir / "context" / i.gate.DOCKERFILE),
                       str(i.args.output_dir / "context")]


def test_current_donor_rejects_changed_source_before_image_facts(isolated, monkeypatch):
    i = isolated
    monkeypatch.setattr(i.original, "source_inputs", lambda artifact: {"unexpected": "new"})
    with pytest.raises(ValueError, match="Current build inputs differ"):
        current.build(i.args)
    assert not i.writes and not any(row[0] == "facts" for row in i.calls)


def test_rejected_donor_keeps_only_local_measurements(isolated, monkeypatch):
    i = isolated
    monkeypatch.setattr(i.original, "image_facts", i.collect_facts)
    previous = {name: "unchanged" for name in i.original.common.UNCHANGED_TARGETS}
    previous["grafana"] = "old"
    monkeypatch.setattr(i.original.common, "prior_profile", lambda root: {"expected": {"native_sha256": previous}})
    manifest = [{"path": name, "sha256": value} for name, value in (previous | {"grafana": "new"}).items()]
    monkeypatch.setattr(i.original, "capture", lambda *args, **kwargs: {
        "runtime_manifest": manifest, "runtime_manifest_sha256": "measured", "inspection": {"Config": {}},
        "image_id": "actual-synthetic-image", "diff_ids": [], "config_digest": "digest",
    })

    def reject(*args, **kwargs):
        raise ValueError("actual payload not reviewed")

    i.gate.verify_receipt = reject
    with pytest.raises(ValueError, match="actual payload not reviewed"):
        current.build(i.args)
    assert [path for path, _ in i.writes] == [
        i.args.output_dir / "image-inspect.json", i.args.output_dir / "build-receipt.json",
    ]
    assert i.writes[-1][1]["native_sha256"]["grafana"] == "new"
    assert "preparation_only" not in i.writes[-1][1]
    assert i.writes[-1][1]["binary_redistribution_approved"] is False
