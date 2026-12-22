"""Source, distribution and consumer contracts for the pinned native JSON dependency."""
import hashlib
from importlib import metadata, util
import json
from pathlib import Path
import tarfile
import tomllib
import zipfile

from langgraph_sdk.sse import SSEDecoder
from langsmith._internal._serde import dumps_json
import meteorjson

from scripts import check_fs_source_applicability, run_fs_source_scan


ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "deployment/vendors/meteorjson-3.13.0"
SOURCE = VENDOR / "meteorjson-3.13.0.tar.gz"
NOTICES = VENDOR / "meteorjson-notices.zip"
SOURCE_SHA = "abd4cb150f31cc086040f7100c93c1a58ab92f5de761ed4b3c81d6b9e13a335b"
NOTICE_SHA = "532d710a7923400d553d46365667f53a8e3e2ef30331e4a6b14bbb54c3916e68"


def test_lock_requires_reviewed_source_without_alias_or_registry_fallback():
    packages = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))["package"]
    names = {p["name"] for p in packages}
    assert names.isdisjoint({"orjson", "meteorjson-orjson"})
    entry, = (p for p in packages if p["name"] == "meteorjson")
    assert entry["source"] == {"path": SOURCE.relative_to(ROOT).as_posix()}
    assert entry["sdist"] == {"hash": "sha256:" + SOURCE_SHA}
    assert not entry.get("wheels")
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    assert util.find_spec("orjson") is None


def test_source_and_distributed_notices_cover_backport_and_scanned_rust_lock():
    assert hashlib.sha256(NOTICES.read_bytes()).hexdigest() == NOTICE_SHA
    with tarfile.open(SOURCE) as archive, zipfile.ZipFile(NOTICES) as notices:
        assert notices.testzip() is None
        assert json.loads(notices.read("source.json"))["candidate_sha256"] == SOURCE_SHA
        for change in json.loads(notices.read("changes.json")):
            data = archive.extractfile(f"meteorjson-3.13.0/{change['path']}").read()
            assert hashlib.sha256(data).hexdigest() == change["current"] != change["previous"]
        lock = archive.extractfile("meteorjson-3.13.0/Cargo.lock").read()
        assert lock == (VENDOR / "Cargo.lock").read_bytes()
        crates = json.loads(notices.read("crates.json"))
    for mapping in (run_fs_source_scan.MANIFESTS, check_fs_source_applicability.MANIFEST_TYPES):
        assert mapping["Cargo.lock"] == "cargo"
    packages = tomllib.loads(lock.decode("utf-8"))["package"]
    assert {(p["name"], p["version"], p["checksum"]) for p in packages if "checksum" in p} == {
        (c["name"], c["version"], c["sha256"]) for c in crates
    }


def test_native_build_cyclonedx_matches_the_reviewed_component_set():
    dist = metadata.distribution("meteorjson")
    sbom, = (p for p in dist.files if p.name == "meteorjson.cyclonedx.json")
    components = json.loads(dist.locate_file(sbom).read_bytes())["components"]
    with zipfile.ZipFile(NOTICES) as notices:
        crates = json.loads(notices.read("crates.json"))
    assert sorted((item["name"], item["version"]) for item in components) == sorted(
        (c["name"], c["version"]) for c in crates if c["in_cyclonedx"]
    )


def test_trace_and_stream_consumers_preserve_unicode_citations():
    event = {"topic": "研究", "references": [1, 3, 2], "reviewed": True}
    raw = dumps_json(event)
    assert json.loads(raw) == meteorjson.loads(raw) == event
    sse = SSEDecoder()
    sse.decode(b"event: values")
    sse.decode(b"data: " + raw)
    part = sse.decode(b"")
    assert part.event == "values"
    assert part.data == event
