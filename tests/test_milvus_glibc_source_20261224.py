"""Exact signed Ubuntu source continuation; no package installation or service startup."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "deployment/vendors/milvus/runtime-20261202"
NEW = ROOT / "deployment/vendors/milvus/runtime-20261224"


def load_verifier():
    spec = importlib.util.spec_from_file_location("milvus_glibc_source", NEW / "verify_glibc_source.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inputs(verifier):
    return {name: (OLD / "glibc" / name if name == "glibc_2.39.orig.tar.xz"
                   else NEW / "glibc" / name) for name in verifier.SOURCE_FILES}


def test_exact_signed_source_index_binds_all_three_complete_source_members():
    verifier = load_verifier()
    files = inputs(verifier)
    actual = verifier.verify(NEW / "noble-security-index/Sources.xz", files)
    assert actual == {
        "glibc_2.39.orig.tar.xz": "f77bd47cf8170c57365ae7bf86696c118adb3b120d3259c64c502d3dc1e2d926",
        "glibc_2.39-0ubuntu8.14.dsc": "9db037d32a855ec75008ffa69c049b6e6f9c554e51556afaf018f5ef63b7dcd1",
        "glibc_2.39-0ubuntu8.14.debian.tar.xz": "fa738c986c5d63cfa82f3f184f52e9b779dff5c914d26bf3af58bd79077b9b3c",
    }


@pytest.mark.parametrize("mutation", ["wrong-index", "missing-source", "changed-source"])
def test_wrong_source_evidence_rejected(tmp_path, mutation):
    verifier = load_verifier()
    index = NEW / "noble-security-index/Sources.xz"
    files = inputs(verifier)
    if mutation == "wrong-index":
        index = NEW / "noble-security-index/Packages.xz"
    elif mutation == "missing-source":
        files.pop("glibc_2.39.orig.tar.xz")
    else:
        name = "glibc_2.39-0ubuntu8.14.dsc"
        modified = tmp_path / name
        modified.write_bytes(files[name].read_bytes() + b"\n")
        files[name] = modified
    with pytest.raises(ValueError):
        verifier.verify(index, files)


def test_only_remaining_original_production_section_is_retained_byte_for_byte():
    before = (ROOT / "deployment/vendors/agent-native-20261122/glibc-local-production-only.patch").read_bytes()
    kept = (NEW / "glibc-121757-retained.patch").read_bytes()
    assert before.endswith(kept)
    assert hashlib.sha256(kept).hexdigest() == "b2ec36a979437996083806fc3b73d492fc9fce25306c438839b924733f483cdf"
    assert not any(NEW.rglob("*.deb"))


def test_current_recipe_keeps_signed_source_and_exact_two_package_upgrade_contract():
    recipe = (ROOT / "deployment/docker/Dockerfile.milvus-noble-20261122").read_text(encoding="utf-8")
    assert "2.39-0ubuntu8.12" not in recipe
    assert "gpgv --keyring /usr/share/keyrings/ubuntu-archive-keyring.gpg /input/ubuntu-security-index/InRelease" in recipe
    assert "python3 /input/verify_glibc_source.py" in recipe
    assert "patch -d /glibc-src/glibc-2.39 -p1 --fuzz=0" in recipe
    assert "make -j4 > /build/make.log" in recipe
    assert "runtime-20261224/glibc-121757-retained.patch" in recipe
    assert "agent-native-20261122/glibc-regex-regs.patch" in recipe
    assert 'gpgv --keyring "$archive_key" "$glibc_release"' in recipe
    assert "apt_snapshot -s install -y --only-upgrade libc6=2.39-0ubuntu8.14 libc-bin=2.39-0ubuntu8.14" in recipe
    assert "apt_snapshot install -y --only-upgrade libc6=2.39-0ubuntu8.14 libc-bin=2.39-0ubuntu8.14" in recipe
    assert "milvus-glibc-source.sha256" in recipe
