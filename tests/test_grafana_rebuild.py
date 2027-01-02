import hashlib
import io
import tarfile
import json
from pathlib import Path
import types

import pytest


def helper():
    path = Path(__file__).resolve().parents[1] / "deployment/vendors/grafana/prepare_rebuild.py"
    # The approved recipe inventory includes exact frozen bytes. Importing via
    # SourceFileLoader can rewrite its timestamped cache on a new checkout.
    # Compile the actual source in memory so this reader cannot mutate inputs.
    module = types.ModuleType("grafana_rebuild")
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


def test_reader_preserves_all_frozen_recipe_bytes():
    root = Path(__file__).resolve().parents[1] / "deployment/vendors/grafana"
    def fingerprint():
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}
    before = fingerprint()
    helper()
    assert fingerprint() == before


def inputs(tmp_path):
    modules = []
    for i in range(8):
        name, binary = f"fixture{i}", "gpx_fixture_linux_amd64"
        upstream, rebuilt = tmp_path / "upstream" / name, tmp_path / "rebuilt" / name
        upstream.mkdir(parents=True)
        rebuilt.mkdir(parents=True)
        manifest = {"plugin": name, "files": {binary: hashlib.sha256(b"original").hexdigest()}}
        (upstream / "MANIFEST.txt").write_text("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n" + json.dumps(manifest) + "\n-----BEGIN PGP SIGNATURE-----\nfixture", encoding="utf-8")
        (rebuilt / binary).write_bytes(b"\x7fELFfixture")
        modules.append({"plugin_directory": name, "binary": binary, "module": "official/fixture", "version": "fixed"})
    inventory = tmp_path / "modules.json"
    inventory.write_text(json.dumps(modules), encoding="utf-8")
    source = tmp_path / "manifest.go"
    source.write_text("\tmanifestFiles := make(map[string]struct{}, len(manifest.Files))\n"
                      "\t\terr = verifyHash(s.log, plugin, p, hash)\n\t\tif err != nil {\n"
                      "\treturn plugins.Signature{\n\t\tStatus:     plugins.SignatureStatusValid,\n\t\tType:       manifest.SignatureType,\n\t\tSigningOrg: manifest.SignedByOrgName,\n\t}, nil", encoding="utf-8")
    return inventory, tmp_path / "upstream", tmp_path / "rebuilt", source, tmp_path / "out"


def test_rebuild_maps_exact_manifest_backend_and_maintainer_identity(tmp_path):
    args = inputs(tmp_path)
    helper().generate(*args)
    result = json.loads((args[-1] / "rebuild-provenance.json").read_text())
    assert len(result["backends"]) == 8
    entry = result["backends"][0]
    assert entry["rebuilt_backend_sha256"] == hashlib.sha256(b"\x7fELFfixture").hexdigest()
    assert entry["original_manifest_sha256"] == hashlib.sha256((args[1] / "fixture0/MANIFEST.txt").read_bytes()).hexdigest()
    assert 'result.SigningOrg = "DeepResearch maintainer rebuild"' in (args[-1] / "manifest.go").read_text()


def test_rebuild_fails_on_unreviewed_upstream_source(tmp_path):
    args = inputs(tmp_path)
    args[-2].write_text("new upstream implementation", encoding="utf-8")
    with pytest.raises(ValueError, match="source shape"):
        helper().generate(*args)


def test_rebuild_fails_on_missing_or_non_executable_backend(tmp_path):
    args = inputs(tmp_path)
    (args[2] / "fixture0/gpx_fixture_linux_amd64").write_bytes(b"not an ELF")
    with pytest.raises(ValueError, match="ELF"):
        helper().generate(*args)


@pytest.mark.parametrize('change', ['manifest', 'source_map', 'bundle', 'license', 'superseded'])
def test_csv_assets_must_match_the_rebuilt_module(change):
    from scripts.build_grafana_20261211 import CSV_ASSETS, PUBLIC_BUILD, verify_csv_assets

    files = dict(CSV_ASSETS)
    verify_csv_assets(files)
    if change == 'superseded':
        files[PUBLIC_BUILD + '6026.a4f4422139da1648ec9b.js'] = 'superseded'
    else:
        suffix = {'manifest': 'assets-manifest.json', 'source_map': '.js.map',
                  'bundle': '.js', 'license': '/LICENSE'}[change]
        path, = (name for name in files if name.endswith(suffix))
        files[path] = 'changed'
    with pytest.raises(ValueError, match='Grafana CSV'):
        verify_csv_assets(files)


@pytest.mark.parametrize("change", ["valid", "missing", "different", "duplicate", "link", "unexpected"])
def test_grafana_shell_export_requires_complete_matching_artifacts(tmp_path, monkeypatch, change):
    from scripts import build_grafana_20261211 as grafana

    license_path = grafana.shell.SHELL_SOURCE + "licenses/LICENSE"
    expected = {"bin/busybox": hashlib.sha256(b"shell").hexdigest(),
                license_path: hashlib.sha256(b"license").hexdigest()}
    monkeypatch.setattr(grafana.shell, "shell_payload", lambda: expected)
    entries = [("bin/sh", b"toolchain"), ("out/metadata/build.json", b"builder"), ("out/busybox", b"shell")]
    if change != "missing":
        entries.append(("out/licenses/LICENSE", b"other" if change == "different" else b"license"))
    if change == "duplicate":
        entries.append(entries[-1])
    if change == "unexpected":
        entries.append(("out/other", b"unreviewed"))
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as writer:
        for name, content in entries:
            info = tarfile.TarInfo(name)
            if change == "link" and name == "out/busybox":
                info.type = tarfile.SYMTYPE
                info.linkname = "bin/sh"
            else:
                info.size = len(content)
            writer.addfile(info, io.BytesIO(content))
    buffer.seek(0)
    folder = tmp_path / "shell"
    with tarfile.open(fileobj=buffer) as archive:
        if change == "valid":
            grafana.export_shell(archive, folder)
            assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == {
                "bin/busybox": b"shell", license_path: b"license",
            }
        else:
            with pytest.raises(ValueError, match="Grafana shell"):
                grafana.export_shell(archive, folder)


def test_grafana_prefetch_preserves_both_reviewed_lz4_versions():
    import ast

    path = Path(__file__).resolve().parents[1] / "scripts/build_grafana_20261211.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == "MODULES" for target in node.targets))
    pairs = ast.literal_eval(modules)
    assert ("github.com/pierrec/lz4/v4", "v4.1.29") in pairs
    assert ("github.com/pierrec/lz4/v4", "v4.1.33") in pairs
    assert len(pairs) == len(set(pairs))


def test_retained_grafana_locks_and_rebuilt_plugin_modules_are_separate():
    from scripts import check_grafana_20261211 as gate

    proof = gate.load_proof()
    assert len(gate.retained_source_findings(proof)) == 470
    review = proof['retained_source_inputs']['review_20270102']
    review['groups'][0]['targets'].pop()
    with pytest.raises(ValueError, match='Retained Grafana'):
        gate.retained_source_findings(proof)
    artifacts = [{'type': 'go-module', 'name': row['package'], 'version': row['version'],
                  'locations': [{'path': '/' + path}]} for row in review['rebuilt_modules'] for path in row['paths']]
    gate.verify_rebuilt_modules({'artifacts': artifacts}, proof)
    first = artifacts[0]
    for changed in ([*artifacts, first], artifacts[1:], [{**first, 'version': 'v1.2.2'}, *artifacts[1:]],
                    [{**first, 'locations': [{'path': '/wrong'}]}, *artifacts[1:]]):
        with pytest.raises(ValueError, match='Rebuilt Grafana'):
            gate.verify_rebuilt_modules({'artifacts': changed}, proof)
