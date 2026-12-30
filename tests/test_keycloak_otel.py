"""Bind the Keycloak OTel build and the image check to the same reviewed correction."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from deployment.vendors.keycloak import backport_otel as build
from scripts import check_keycloak_zlib_20261113 as gate


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reviewed_inputs_and_runtime_identity():
    recipe = Path(build.__file__)
    lock = json.loads(recipe.with_name("otel.lock.json").read_bytes())
    assert digest(recipe) == lock["recipe_sha256"]
    assert digest(recipe.with_name("opentelemetry.LICENSE")) == lock["license_sha256"] == build.LICENSE
    assert lock["inputs_sha256"]["opentelemetry-api-1.62.0.jar"] == build.ORIGINAL
    assert lock["inputs_sha256"]["opentelemetry-api-1.67.0.jar"] == build.UPSTREAM
    assert lock["member"] + ".class" == build.ENCODING
    assert lock["derived_sha256"] == gate.OTEL_SHA256
    assert lock["runtime_path"] == "/" + gate.OTEL_PATH


def test_package_keeps_bom_and_replaces_only_the_reviewed_class(tmp_path, monkeypatch):
    base, upstream, fixed = (tmp_path / name for name in ("base.jar", "upstream.jar", "fixed.jar"))
    for jar, version in ((base, "base"), (upstream, "upstream")):
        with ZipFile(jar, "x") as archive:
            archive.writestr(build.ENCODING, version)
            archive.writestr("META-INF/MANIFEST.MF", version)
            archive.writestr("other.class", version)
    monkeypatch.setattr(build, "ORIGINAL", digest(base))
    monkeypatch.setattr(build, "UPSTREAM", digest(upstream))
    for pair in ((upstream, upstream), (base, base)):
        with pytest.raises(ValueError, match="Unexpected OpenTelemetry"):
            build.backport(*pair, fixed)
        assert not fixed.exists()

    build.backport(base, upstream, fixed)
    with ZipFile(fixed) as archive:
        properties = archive.read("META-INF/maven/io.opentelemetry/opentelemetry-api/pom.properties")
        assert dict(line.split("=", 1) for line in properties.decode("ascii").splitlines()) == {
            "groupId": "io.opentelemetry", "artifactId": "opentelemetry-api", "version": "1.62.0"
        }
        assert len(archive.namelist()) == 6
        assert archive.read("META-INF/MANIFEST.MF") == archive.read("other.class") == b"base"
        assert archive.read(build.ENCODING) == b"upstream"
        assert b"The OpenTelemetry Authors" in archive.read("META-INF/DEEPRESEARCH-NOTICE.txt")
        assert hashlib.sha256(archive.read("META-INF/LICENSE")).hexdigest() == build.LICENSE

    monkeypatch.setattr(gate, "OTEL_SHA256", digest(fixed))
    package = {"Name": "io.opentelemetry:opentelemetry-api", "Version": "1.62.0", "FilePath": gate.OTEL_PATH}
    scan = {"Results": [{"Type": "jar", "Packages": [package]}]}
    gate.verify_otel(scan, fixed)
    for old in (base, upstream):
        with pytest.raises(ValueError, match="backport"):
            gate.verify_otel(scan, old)
    for items in ([], [package, package], [dict(package, FilePath="elsewhere")], [dict(package, Version="1.67.0")]):
        with pytest.raises(ValueError, match="inventory"):
            gate.verify_otel({"Results": [{"Type": "jar", "Packages": items}]}, fixed)
