from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import base64
import json
import io
import tarfile

import pytest

from scripts.check_native_jvm import NativeGateError, validate_database, validate_jvm, validate_scan, verify_jre_tar, validate_full_inventory, validate_source


def jvm_fixture():
    expected = {"java_version":"21.0.13","semantic_version":"21.0.13+9","implementor":"Eclipse Adoptium","source_repo":"https://github.com/adoptium/jdk21u.git","cpe":"cpe:2.3:a:oracle:openjdk:21.0.13:*:*:*:*:*:*:*","version":"21.0.13+9-LTS"}
    profile = {"release_path":"/opt/java/openjdk/release","libc":"musl"}
    artifact = {"name":"openjdk","type":"binary","metadataType":"java-jvm-installation","foundBy":"java-jvm-cataloger","version":expected["version"],"metadata":{"release":{"javaVersion":"21.0.13","semanticVersion":"21.0.13+9","implementor":"Eclipse Adoptium","sourceRepo":expected["source_repo"],"libc":"musl","osArch":"x86_64","osName":"Linux","imageType":"JRE"}},"locations":[{"path":profile["release_path"]}],"cpes":[{"cpe":expected["cpe"],"source":"declared"}]}
    return {"artifacts":[artifact]}, profile, expected


def test_actual_jvm_requires_one_runtime_and_exact_version_source_abi_and_cpe():
    sbom, profile, expected = jvm_fixture()
    assert validate_jvm(sbom,profile,expected)["version"]=="21.0.13+9-LTS"
    mutants=[]
    for field,value in [("javaVersion","21.0.12.1"),("sourceRepo","https://attacker.invalid"),("libc","gnu")]:
        changed=deepcopy(sbom)
        changed["artifacts"][0]["metadata"]["release"][field]=value
        mutants.append(changed)
    changed=deepcopy(sbom)
    changed["artifacts"][0]["cpes"]=[]
    mutants.extend([changed,{"artifacts":[]},{"artifacts":sbom["artifacts"]*2}])
    for changed in mutants:
        with pytest.raises(NativeGateError):
            validate_jvm(changed,profile,expected)


def tar_bytes(files):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode="w") as tar:
        for name,data in files.items():
            member=tarfile.TarInfo(name)
            member.size=len(data)
            tar.addfile(member,io.BytesIO(data))
    stream.seek(0)
    return stream


def test_a_forged_release_version_cannot_hide_old_or_extra_binary_bytes():
    files={"release":b"JAVA_VERSION=21.0.13", "bin/java":b"actual-fixed-ELF"}
    expected={name:{"type":"file","sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data)} for name,data in files.items()}
    assert verify_jre_tar(tar_bytes(files),expected)["verified_entries"]==2
    for changed in [dict(files,**{"bin/java":b"old-vulnerable-ELF"}),dict(files,**{"lib/old.so":b"extra"}),dict(files,**{"../escape":b"unsafe"})]:
        with pytest.raises(NativeGateError):
            verify_jre_tar(tar_bytes(changed),expected)


def test_pinned_database_rejects_stale_missing_and_changed_bytes(tmp_path):
    path=tmp_path/"db"
    path.write_bytes(b"fixed-advisory-db")
    now=datetime(2026,10,26,tzinfo=timezone.utc)
    spec={"built":now.isoformat(),"max_snapshot_age_days":7,"db_bytes":path.stat().st_size,"db_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    validate_database(path,spec,now=now)
    with pytest.raises(NativeGateError):
        validate_database(path,spec,now=now+timedelta(days=8))
    path.write_bytes(b"tampered")
    with pytest.raises(NativeGateError):
        validate_database(path,spec,now=now)
    with pytest.raises(NativeGateError):
        validate_database(tmp_path/"missing",spec,now=now)


def test_native_and_full_scan_reject_os_high_unknown_ignored_or_missing_report():
    sbom={"source":{"metadata":{"imageID":"sha256:" + "a" * 64}}}
    good={"source":{"target":{"imageID":"sha256:" + "a" * 64}},"descriptor":{"name":"grype","version":"0.124.0","db":{"status":{"valid":True}}},"matches":[{"vulnerability":{"severity":"Medium"}}]}
    sbom.update(descriptor={"name": "syft", "version": "1.58.0"}, schema={"version": "16.1.13"})
    assert validate_scan(good,sbom)["Medium"]==1
    for change in [{"descriptor": {"name": "syft", "version": "1.55.0"}},
                   {"descriptor": {"name": "other", "version": "1.58.0"}},
                   {"schema": {"version": "16.1.11"}}, {"schema": {}}]:
        with pytest.raises(NativeGateError, match="Syft"):
            validate_scan(good, {**sbom, **change})
    with pytest.raises(NativeGateError):
        validate_scan(dict(good, descriptor=dict(good["descriptor"], version="0.121.0")), sbom)
    for changed in [{},dict(good,ignoredMatches=[{"id":"ignored"}]),dict(good,source={"target":{"imageID":"sha256:other"}})]+[dict(good,matches=[{"artifact":{"type":"apk","name":"openssl"},"vulnerability":{"severity":s}}]) for s in ["High","Critical","Unknown","unexpected",None]]:
        with pytest.raises(NativeGateError):
            validate_scan(changed,sbom)


def test_full_inventory_cannot_drop_os_packages_or_unknown_versions():
    sbom={"artifacts":[{"name":"openjdk","version":"21.0.13+9-LTS","type":"binary"},{"name":"openssl","version":"3.5.9","type":"apk"}]}
    profile={"minimum_packages":{"binary":1,"apk":1}}
    validate_full_inventory(sbom,profile)
    for altered in [{"artifacts":sbom["artifacts"][:1]}, {"artifacts":[dict(sbom["artifacts"][0],version="unknown"),sbom["artifacts"][1]]}]:
        with pytest.raises(NativeGateError):
            validate_full_inventory(altered,profile)


def test_rpm_inventory_rejects_substitutions_even_when_the_count_matches():
    profile = {
        "minimum_packages": {"rpm": 2},
        "rpm_packages": [["key", "1", ""], ["lib", "1:2-3", "x86_64"]],
    }
    packages = [
        {"type": "rpm", "name": "lib", "version": "1:2-3", "metadata": {"architecture": "x86_64"}},
        {"type": "rpm", "name": "key", "version": "1", "metadata": {"architecture": ""}},
    ]
    validate_full_inventory({"artifacts": packages}, profile)
    for replacement in (packages[1], dict(packages[0], version="2-3"),
                        dict(packages[0], metadata={"architecture": "aarch64"}),
                        dict(packages[0], name="other")):
        with pytest.raises(NativeGateError, match="RPM inventory"):
            validate_full_inventory({"artifacts": [replacement, packages[1]]}, profile)
    with pytest.raises(NativeGateError, match="RPM inventory"):
        validate_full_inventory({"artifacts": [*packages, packages[0]]}, profile)


def test_oci_index_and_config_identity_bind_through_real_manifest_and_diffids():
    config={"architecture":"amd64","os":"linux","config":{"User":"app"},"rootfs":{"diff_ids":["sha256:layer"]}}
    raw=json.dumps(config).encode()
    config_id="sha256:"+hashlib.sha256(raw).hexdigest()
    manifest=json.dumps({"config":{"digest":config_id}}).encode()
    inspection={"Id":"sha256:"+"b"*64,"Architecture":"amd64","Os":"linux","RootFS":{"Layers":["sha256:layer"]},"Config":{"User":"app"}}
    sbom={"source":{"type":"image","metadata":{"userInput":inspection["Id"],"imageID":config_id,"manifestDigest":"sha256:"+hashlib.sha256(manifest).hexdigest(),"config":base64.b64encode(raw).decode(),"manifest":base64.b64encode(manifest).decode()}}}
    validate_source(sbom,inspection)
    for key,value in [("imageID","sha256:"+"c"*64),("userInput","sha256:"+"d"*64),("config",""),("manifestDigest","sha256:"+"e"*64)]:
        changed=deepcopy(sbom)
        changed["source"]["metadata"][key]=value
        with pytest.raises(NativeGateError):
            validate_source(changed,inspection)
    with pytest.raises(NativeGateError):
        validate_source(sbom,dict(inspection,RootFS={"Layers":["sha256:changed"]}))


def test_current_keycloak_source_and_inventory_contract():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    vendor = root / "deployment/vendors/keycloak"
    source = json.loads((vendor / "source.lock.json").read_bytes())
    profile = json.loads((root / "deployment/security/native-jvm-tools.json").read_bytes())["profiles"]["keycloak"]
    inventory = source["current_upstream_inventory"]
    assert source["keycloak"] == "26.8.4"
    dockerfile = (root / "deployment/docker/Dockerfile.keycloak").read_text(encoding="utf-8")
    assert f"FROM quay.io/keycloak/keycloak@{source['original_platform_manifest']} AS original" in dockerfile
    assert inventory["historical_built_java_archive_count"] - len(inventory["upstream_removed_java_archives"]) == inventory["upstream_java_archive_count"]
    assert profile["minimum_packages"]["java-archive"] == inventory["expected_java_archive_count_after_verified_jre_replacement"] == 517
    assert len(profile["rpm_packages"]) == inventory["expected_rpm_count_after_verified_replacement_and_key_import"] == 38
    assert ["libgcc", inventory["actual_upstream_component_versions"]["libgcc"], "x86_64"] in profile["rpm_packages"]
    zlib = json.loads((vendor / "zlib/source.lock.json").read_bytes())
    assert f"FROM {zlib['build_base']} AS zlib-fixed" in dockerfile.splitlines()
    assert f"ADD --checksum=sha256:{zlib['source']['sha256']} " in dockerfile
    guava = json.loads((vendor / "guava.lock.json").read_bytes())
    assert guava["runtime_path"] in dockerfile and guava["sha256"] in dockerfile
    h2 = json.loads((vendor / "h2-official-fingerprint.json").read_bytes())
    cdx = json.loads((vendor / "h2-verified.cdx.json").read_bytes())["components"][0]
    assert h2["classes_byte_identical"] == 1068
    assert h2["coordinates"] == cdx["purl"]
    assert h2["actual_image_jar_sha256"] == cdx["hashes"][0]["content"]
    for filename in ("h2-official-fingerprint.json", "h2-verified.cdx.json", "h2-manifest.diff"):
        assert hashlib.sha256((vendor / filename).read_bytes()).hexdigest() == source["files"][filename]
    packages = [
        {"type": "rpm", "name": name, "version": version, "metadata": {"architecture": architecture}}
        for name, version, architecture in profile["rpm_packages"]
    ]
    packages += [{"type": "binary", "name": "jvm", "version": "21.0.13"}]
    packages += [{"type": "java-archive", "name": f"fixture-{i}", "version": "1"} for i in range(517)]
    validate_full_inventory({"artifacts": packages}, profile)
    with pytest.raises(NativeGateError, match="coverage"):
        validate_full_inventory({"artifacts": packages[:-1]}, profile)


def test_keycloak_jre_binds_the_signed_gnu_release_and_publisher_inventory():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    vendor = root / "deployment/vendors/keycloak"
    source = json.loads((vendor / "source.lock.json").read_bytes())
    jre = source["jre"]
    archive = "OpenJDK21U-jre_x64_linux_hotspot_21.0.13.1_2.tar.gz"
    sbom = "OpenJDK21U-sbom_x64_linux_hotspot_21.0.13.1_2.json"
    assert jre["archive"] == archive and jre["jre_version"] == "21.0.13.1+2"
    artifacts = {entry["name"]: entry for entry in jre["artifacts"]}
    assert len(jre["artifacts"]) == len(artifacts) == 6
    assert set(artifacts) == {archive, archive + ".json", archive + ".sha256.txt",
                              archive + ".sig", sbom, sbom + ".sig"}
    for name in (archive + ".sha256.txt", archive + ".sig", sbom, sbom + ".sig"):
        data = (vendor / name).read_bytes()
        assert len(data) == artifacts[name]["size"]
        assert hashlib.sha256(data).hexdigest() == source["files"][name] == artifacts[name]["sha256"]
    for artifact in artifacts.values():
        assert artifact["github_digest"] == "sha256:" + artifact["sha256"]
    assert (vendor / (archive + ".sha256.txt")).read_text().split() == [jre["sha256"], archive]
    assert jre["sha256"] == artifacts[archive]["sha256"]
    signatures = source["signatures"]
    key = root / "business-backend/runtime/adoptium-public.asc"
    assert hashlib.sha256(key.read_bytes()).hexdigest() == signatures["public_key_sha256"]
    assert {row["artifact"] for row in signatures["signatures"]} == {archive, sbom}
    for row in signatures["signatures"]:
        assert "[GNUPG:] VALIDSIG " + signatures["fingerprint"] + " " in row["status"]
    recipe = (root / "deployment/docker/Dockerfile.keycloak").read_text()
    assert artifacts[archive]["url"] in recipe and jre["sha256"] + "  /tmp/jre.tar.gz" in recipe
    profile = json.loads((root / "deployment/security/native-jvm-tools.json").read_bytes())["profiles"]["keycloak"]
    assert profile["libc"] == "gnu"
    assert profile["expected_jvm"]["semantic_version"] == jre["jre_version"]
    assert profile["expected_jvm"]["cpe"] == "cpe:2.3:a:oracle:openjdk:21.0.13.1:*:*:*:*:*:*:*"
    data = (root / profile["file_manifest"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == profile["file_manifest_sha256"]
    manifest = json.loads(data)
    assert manifest["archive_url"] == artifacts[archive]["url"]
    assert manifest["archive_sha256"] == jre["sha256"]
    assert {"NOTICE", "bin/java", "lib/modules", "release"} <= manifest["entries"].keys()
    component, = [item for item in json.loads((vendor / sbom).read_bytes())["components"]
                  if item["name"] == "JRE Component"]
    assert component["version"] == profile["expected_jvm"]["version"]
    assert [row["content"] for row in component["hashes"] if row["alg"] == "SHA-256"] == [jre["sha256"]]
