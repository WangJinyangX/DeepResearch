import io
import hashlib
import json
import tarfile

import pytest

from scripts import check_backend_distroless_runtime as gate


@pytest.fixture
def profile():
    return json.loads(gate.PROFILE.read_bytes())


def sample_image(profile):
    return {"Architecture": "amd64", "Os": "linux", "RootFS": {"Layers": profile["base_diff_ids"] + ["sha256:" + "b"*64]},
            "Config": {"User": profile["current_user"], "Entrypoint": profile["current_entrypoint"],
                       "WorkingDir": profile["current_working_dir"], "Env": profile["base_environment"]}}


def sample_full_inventory(profile):
    artifacts = [{"name": name, "version": version, "type": "deb", "metadata": {"architecture": arch}}
                 for name, version, arch in profile["actual_base_dpkg_packages"]]
    artifacts += [{"name": "test-archive-" + str(i), "version": "1", "type": "java-archive"}
                  for i in range(profile["minimum_packages"]["java-archive"])]
    artifacts += [{"name": "test-jvm", "version": "21", "type": "binary"}]
    return {"artifacts": artifacts, "files": [{"location": {"path": "/usr/bin/java"}, "executable": {"importedLibraries": []}}]}


def tar(rows):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, body, link in rows:
            member = tarfile.TarInfo(name)
            if link:
                member.type = tarfile.SYMTYPE
                member.linkname = link
                archive.addfile(member)
            else:
                member.size = len(body)
                archive.addfile(member, io.BytesIO(body))
    return out.getvalue()


def test_unbound_or_missing_official_signature_must_fail(profile):
    profile["official_signature_verified"] = False
    with pytest.raises(ValueError, match="signature verification"):
        gate.verify_official_identity(profile)
    profile["official_signature_verified"] = True
    profile["official_signature_receipt_path"] = "wrong.json"
    with pytest.raises(ValueError, match="signature verification"):
        gate.verify_official_identity(profile)


def test_exact_base_config(profile):
    value = gate.verify_base_config(sample_image(profile), profile)
    assert value["base_layer_prefix_exact"] and value["official_base_layer_count"] == 34


@pytest.mark.parametrize("field", ["base-diff", "base-only", "user", "entrypoint", "env", "platform"])
def test_base_identity_mismatch_rejected(profile, field):
    image = sample_image(profile)
    if field == "base-diff":
        image["RootFS"]["Layers"][1] = "sha256:" + "c"*64
    elif field == "base-only":
        image["RootFS"]["Layers"] = profile["base_diff_ids"]
    elif field == "user":
        image["Config"]["User"] = "root"
    elif field == "entrypoint":
        image["Config"]["Entrypoint"] = ["/bin/sh"]
    elif field == "env":
        image["Config"]["Env"] = []
    elif field == "platform":
        image["Architecture"] = "arm64"
    with pytest.raises(ValueError):
        gate.verify_base_config(image, profile)


def test_single_payload_file_and_link():
    actual = gate.one_payload(tar([("release", b"actual bytes", None)]), "release")
    assert actual["type"] == "file" and actual["bytes"] == 12
    assert gate.one_payload(tar([("java", b"", "/fixed/java")]), "java") == {"type": "symlink", "target": "/fixed/java"}


@pytest.mark.parametrize("rows", [[], [("different", b"x", None)], [("release",b"x",None),("second",b"y",None)]])
def test_ambiguous_base_payload_rejected(rows):
    with pytest.raises(ValueError):
        gate.one_payload(tar(rows), "release")


def test_exact_full_package_identity_and_zero_raw_findings(profile):
    value = gate.verify_full_inventory(sample_full_inventory(profile), {"matches": []}, profile)
    assert value["raw_findings"] == value["verified_fixed"] == value["unresolved"] == 0
    assert value["actual_debian_package_count"] == 25 and value["risk_acceptance"] is False


@pytest.mark.parametrize("condition", ["extra", "missing", "version", "arch", "shell", "tls", "finding", "ignored", "coverage"])
def test_unknown_changed_or_incomplete_runtime_never_passes(profile, condition):
    sbom = sample_full_inventory(profile)
    report = {"matches": []}
    if condition == "extra":
        sbom["artifacts"].append({"name":"unexpected", "version":"1", "type":"deb", "metadata":{"architecture":"amd64"}})
    elif condition == "missing":
        sbom["artifacts"].pop(0)
    elif condition == "version":
        sbom["artifacts"][0]["version"] += "-other"
    elif condition == "arch":
        sbom["artifacts"][0]["metadata"]["architecture"] = "arm64"
    elif condition == "shell":
        sbom["files"].append({"location":{"path":"/bin/sh"}})
    elif condition == "tls":
        sbom["files"][0]["executable"]["importedLibraries"] = ["libssl.so.3"]
    elif condition == "finding":
        report["matches"] = [{"synthetic_unreviewed_record":True}]
    elif condition == "ignored":
        report["ignoredMatches"] = [{"synthetic_ignored_record":True}]
    elif condition == "coverage":
        sbom["artifacts"] = [x for x in sbom["artifacts"] if x["type"] != "java-archive"]
    with pytest.raises(ValueError):
        gate.verify_full_inventory(sbom, report, profile)

def synthetic_signed_receipt(profile):
    # This is only a pure contract fixture; the actual private current profile remains UNBOUND.
    return {"schema": "deepresearch-official-distroless-signature-identity-v1", "reference": gate.REPOSITORY,
            "index_sha256": profile["index_sha256"], "amd64_manifest_sha256": profile["amd64_manifest_sha256"],
            "amd64_config_sha256": profile["amd64_config_sha256"], "spdx_payload_sha256": profile["spdx_payload_sha256"],
            "verified_cert_identity": gate.CERT_ID, "verified_cert_issuer": gate.CERT_ISSUER,
            "cosign_version": "v3.1.7", "cosign_installer_commit": "881c63bd87e38389154debd8331404ce7ca8a3ab",
            "cosign_executable_sha256": "51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe",
            "cosign_executable_bytes": 147611357, "attestation_cosign_version": "v2.6.6",
            "attestation_cosign_release_commit": "75f97a8b8b2e018b75b53bf7ecfa1afce63a0213",
            "attestation_cosign_executable_sha256": "5fa3aa8eb78b8bdb29f129ee080a7581b411fa2240e270174f8b0ce18ef78905",
            "attestation_cosign_executable_bytes": 136565882, "attestation_predicate_uri": "https://spdx.dev/Document",
            "independent_exact_signed_payload_validation": True, "verified_image_claims": 1,
            "verified_exact_spdx_attestations": 1, "signature_and_exact_metadata_verified": True,
            "control_commit": "a"*40, "run_id": "123456789", "production_runtime_built": False,
            "corresponding_source_legal_approval": False, "release_approval": False}


@pytest.mark.parametrize("changed", [None, "attestation_cosign_version", "cosign_installer_commit",
    "attestation_cosign_executable_sha256", "attestation_predicate_uri", "control_commit", "run_id",
    "independent_exact_signed_payload_validation", "verified_exact_spdx_attestations",
    "signature_and_exact_metadata_verified"])
def test_two_pinned_official_tools_and_actual_receipt_identity_are_required(profile, tmp_path, monkeypatch, changed):
    original = gate.ROOT / profile["official_amd64_config_path"]
    base = tmp_path / "deployment/security"
    base.mkdir(parents=True)
    (base / "backend-distroless-official-amd64-config.json").write_bytes(original.read_bytes())
    receipt_path = base / "backend-distroless-official-signature-receipt.json"
    payload = synthetic_signed_receipt(profile)
    profile.update(official_signature_verified=True,
                   official_signature_receipt_path=receipt_path.relative_to(tmp_path).as_posix(),
                   official_signature_control_commit=payload["control_commit"], official_signature_run_id=payload["run_id"])
    if changed:
        payload[changed] = "unexpected"
    raw = json.dumps(payload).encode()
    receipt_path.write_bytes(raw)
    profile["official_signature_receipt_sha256"] = hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    if changed:
        with pytest.raises(ValueError):
            gate.verify_official_identity(profile)
    else:
        assert gate.verify_official_identity(profile) == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("case", ["success","body-failure","ambiguous-create","create-wrong-id",
    "wrong-label","wrong-image","running","wrong-network","cleanup-failure"])
def test_exact_owned_audit_container_lifecycle_is_fail_closed(monkeypatch, case):
    # Pure synthetic Docker metadata. The real Docker daemon is never called.
    img = "sha256:" + "a"*64
    cid = "b"*64
    state = {"name": None, "owner": None, "calls": [], "removed": False}

    def fake_run(args, *, timeout=30):
        assert args[0] == "docker" and timeout == 30
        state["calls"].append(tuple(args))
        cmd = args[1]
        if cmd == "create":
            assert args[2] == "--name" and args[4] == "--label"
            name = args[3]
            owner = args[5].split("=",1)[1]
            assert args[5].startswith(gate.AUDIT_LABEL+"=") and name.endswith(owner)
            assert args[6:] == ["--network", "none", "--entrypoint", "/usr/bin/java", img]
            state.update(name=name, owner=owner)
            if case == "ambiguous-create":
                raise gate.native.NativeGateError("synthetic acknowledgement failure")
            return (("c"*64 if case == "create-wrong-id" else cid)+"\n").encode()
        if cmd == "inspect":
            assert args[2:4] == ["--type","container"] and args[4] in [state["name"],cid]
            row={"Id":cid,"Name":"/"+state["name"],"Image":img,
                 "Config":{"Labels":{gate.AUDIT_LABEL:state["owner"]}},
                 "State":{"Running":False},"HostConfig":{"NetworkMode":"none"}}
            if case == "wrong-label":
                row["Config"]["Labels"][gate.AUDIT_LABEL]="other"
            if case == "wrong-image":
                row["Image"]="sha256:"+"d"*64
            if case == "running":
                row["State"]["Running"]=True
            if case == "wrong-network":
                row["HostConfig"]["NetworkMode"]="bridge"
            return json.dumps([row]).encode()
        if cmd == "rm":
            assert args == ["docker","rm",cid]
            if case == "cleanup-failure":
                raise gate.native.NativeGateError("synthetic cleanup failure")
            state["removed"]=True
            return cid.encode()
        raise AssertionError("unexpected real operation")

    monkeypatch.setattr(gate.native, "run", fake_run)
    def use():
        with gate.temporary_backend_container(img) as received:
            assert received == cid
            if case == "body-failure":
                raise ValueError("synthetic body failure")
    if case == "success":
        use()
    else:
        with pytest.raises(ValueError):
            use()
    assert state["removed"] == (case in {"success","body-failure","ambiguous-create","create-wrong-id"})
