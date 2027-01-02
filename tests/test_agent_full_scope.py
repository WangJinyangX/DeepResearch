import copy
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

import pytest

from scripts import check_agent_full_scope as gate


def retained_review(tmp_path_factory, name, revision):
    root = tmp_path_factory.mktemp(name)
    profile = json.loads(gate.profile_identity(name)[0].read_bytes())
    evidence = profile["source_review_evidence"]["path"]
    review = json.loads((gate.ROOT / evidence).read_bytes())
    names = [evidence, *(item["path"] for item in review["additional_evidence_files"])]
    if name == gate.SEARCH_STOP_PROFILE_NAME:
        # The recipe moved after the original review. Replay the shipped layout and
        # let the same production validator check its two exact COPY changes.
        names[names.index("Dockerfile")] = "backend/Dockerfile"
        names.append(review["prior_exact_review"]["evidence"]["path"])
    raw = subprocess.check_output(["git", "archive", revision, "--", *names], cwd=gate.ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for name in names:
            destination = root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(name) as source:
                destination.write_bytes(source.read())
    return root


@pytest.fixture(scope="session")
def retained_native_backport_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.NATIVE_BACKPORT_PROFILE_NAME,
                           "5d44d44d0731b8e273fc96fd0c7e869a1ec0bcc2")


@pytest.fixture(scope="session")
def retained_research_root(tmp_path_factory):
    # The research profile predates the two glibc patches in the final v0.1.13 image.
    return retained_review(tmp_path_factory, gate.RESEARCH_V0113_PROFILE_NAME,
                           "4eeb4bbc105c6cfd18c0ffe666a17b9da8aee1e7")


@pytest.fixture(scope="session")
def retained_v100_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.RESEARCH_V100_PROFILE_NAME,
                           "866fa26267a0ab4cb25c34e75193697223293543")


@pytest.fixture(scope="session")
def retained_sqlite_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.SQLITE_PROFILE_NAME,
                           "29e1596cf808f9254f3affe5a01b1eef9a0172b1")


@pytest.fixture(scope="session")
def retained_fts5_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.FTS5_PROFILE_NAME,
                           "8bb5ad03cd4ffdf97e89f017644824abce2992cf")


@pytest.fixture(scope="session")
def retained_sqlite355_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.SQLITE355_PROFILE_NAME,
                           "90b2e44f84a887d43401ed348d95318efb13f466")


@pytest.fixture(scope="session")
def retained_research_contracts_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.RESEARCH_CONTRACTS_PROFILE_NAME,
                           "10ef36886f2c7216db64a735c14ddd6645d8b794")


@pytest.fixture(scope="session")
def retained_json_runtime_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.JSON_RUNTIME_PROFILE_NAME,
                           "d3eccaa38afdc148bf36e8fd92ddbeb7e784ade2")


@pytest.fixture(scope="session")
def retained_partial_sources_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.PARTIAL_SOURCES_PROFILE_NAME,
                           "00cf073e805abbbeefda6a1db172ee74c7c7d5a7")


@pytest.fixture(scope="session")
def retained_meteorjson_root(tmp_path_factory):
    # This historical source review predates the integration pypdf upgrade.
    return retained_review(tmp_path_factory, gate.METEORJSON_PROFILE_NAME,
                           "cd7364361369fd1a567f01c4450538037edcf559")


@pytest.fixture(scope="module")
def retained_pypdf_root(tmp_path_factory):
    # The exact PYPDF source review precedes the later native OpenSSL backport.
    return retained_review(tmp_path_factory, gate.PYPDF_PROFILE_NAME,
                           "ed1780223db6fd07ed53c2e735c6d5c6f112f925")


@pytest.fixture(scope="module")
def retained_scanner_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME,
                           "085b7f13b6a8cde537023e47d28b7ed582fbe1f3")


@pytest.fixture
def prior_scanner_sources(monkeypatch, retained_scanner_root):
    monkeypatch.setattr(gate, "ROOT", retained_scanner_root)


@pytest.fixture(params=[name for name in gate.PROFILE_NAMES if name != gate.PREVIOUS_SOUP_PROFILE_NAME])
def reviewed_inputs(request, monkeypatch, retained_agent_record_root):
    if request.param == gate.SEARCH_STOP_PROFILE_NAME:
        request.getfixturevalue("search_stop_sources")
    elif request.param == gate.RESEARCH_SCOPE_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_scope_root"))
    if request.param == gate.SOUP_PROFILE_NAME:
        monkeypatch.setattr(gate, 'ROOT', retained_agent_record_root)
    elif request.param == gate.NATIVE_BACKPORT_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_native_backport_root"))
    elif request.param == gate.RESEARCH_V0113_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_research_root"))
    elif request.param == gate.RESEARCH_V100_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_v100_root"))
    elif request.param == gate.SQLITE_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_sqlite_root"))
    elif request.param == gate.FTS5_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_fts5_root"))
    elif request.param == gate.SQLITE355_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_sqlite355_root"))
    elif request.param == gate.RESEARCH_CONTRACTS_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_research_contracts_root"))
    elif request.param == gate.JSON_RUNTIME_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_json_runtime_root"))
    elif request.param == gate.PARTIAL_SOURCES_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_partial_sources_root"))
    elif request.param == gate.METEORJSON_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_meteorjson_root"))
    elif request.param == gate.PYPDF_PROFILE_NAME:
        monkeypatch.setattr(gate, "ROOT", request.getfixturevalue("retained_pypdf_root"))
    elif request.param in {
        gate.OPENSSL_PSYCOPG_PROFILE_NAME, gate.PRIVACY_PROFILE_NAME, gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME,
        gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME, gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME,
    }:
        request.getfixturevalue("prior_scanner_sources")
    profile = gate.load_profile(request.param)
    now = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)
    config = copy.deepcopy(profile["runtime_config"])
    image_id = "sha256:" + "a" * 64
    diff_ids = ["sha256:" + "b" * 64]
    inspection = {
        "Id": image_id,
        "Os": "linux",
        "Architecture": "amd64",
        "RootFS": {"Layers": diff_ids},
        "Config": config,
    }
    results = []
    for scope in ["os-pkgs", "lang-pkgs"]:
        package_type = "debian" if scope == "os-pkgs" else "python-pkg"
        packages = [
            {
                "Name": item["name"],
                "Version": item["version"],
                "Identifier": {"PURL": item["purl"]},
                "Arch": item["architecture"],
                "SrcName": item["source"],
                "SrcVersion": item["source_version"],
                "FilePath": item["file_path"],
            }
            for item in profile["packages"]
            if item["class"] == scope
        ]
        findings = [
            {
                "VulnerabilityID": item["tuple"]["id"],
                "PkgName": item["tuple"]["package"],
                "InstalledVersion": item["tuple"]["version"],
                "PkgID": item["tuple"]["package_id"],
                "PkgIdentifier": {"PURL": item["tuple"]["purl"]},
                "Severity": item["tuple"]["severity"],
                "Status": item["tuple"]["status"],
                "DataSource": item["tuple"]["data_source"],
            }
            for item in profile["findings"]
            if item["tuple"]["class"] == scope
        ]
        results.append(
            {
                "Target": scope,
                "Class": scope,
                "Type": package_type,
                "Packages": packages,
                "Vulnerabilities": findings,
            }
        )
    report = {
        "SchemaVersion": 2,
        "ArtifactType": "container_image",
        "ReportID": "review-fixture",
        "CreatedAt": now.isoformat(),
        "Trivy": {"Version": "0.75.0"},
        "Metadata": {
            "ImageID": image_id,
            "DiffIDs": diff_ids,
            "ImageConfig": {
                "os": "linux",
                "architecture": "amd64",
                "config": config,
                "rootfs": {"type": "layers", "diff_ids": diff_ids},
            },
        },
        "Results": results,
    }
    sqlite = profile["sqlite"]
    runtime = {
        "native_elf_closure": profile["native_elf_closure"],
        "python_source_closure": profile["python_source_closure"],
        "official_glibc_items": len(profile["official_glibc_payload"]),
        "official_glibc_mismatches": [],
        "locale_trees": [],
        "lc_messages": "C",
        "lc_ctype": "C",
        "ctype_encoding": "ANSI_X3.4-1968",
        "locpath": None,
        "bzip2recover": [],
        "uid": 10001,
        "sqlite": {
            "version": sqlite["version"],
            "loaded": [{"path": sqlite["library"], "sha256": sqlite["sha256"]}],
            "extension_errors": ["no such table: zipfile", "no such function: zipfile", "not authorized"],
        },
    }
    actual_raw = json.dumps(report["Metadata"]["ImageConfig"]).encode()
    return [
        copy.deepcopy(report),
        copy.deepcopy(inspection),
        copy.deepcopy(runtime),
        profile,
        now,
        actual_raw,
    ]


def decide(inputs, *, scan_source="docker"):
    report, inspection, runtime, profile, now, actual_raw = inputs
    return gate.adjudicate(
        report, inspection, runtime, profile, actual_config_raw=actual_raw, scan_source=scan_source, now=now
    )


def test_exact_review_keeps_original_findings_and_is_not_raw_zero(reviewed_inputs):
    verdict = decide(reviewed_inputs)
    expected_count = {
        gate.SOUP_PROFILE_NAME: 94,
        gate.PROFILE_NAME: 88,
        gate.NATIVE_BACKPORT_PROFILE_NAME: 89,
        gate.RESEARCH_V0113_PROFILE_NAME: 89,
        gate.RESEARCH_V100_PROFILE_NAME: 85,
        gate.SQLITE_PROFILE_NAME: 87,
        gate.FTS5_PROFILE_NAME: 91,
        gate.SQLITE355_PROFILE_NAME: 100,
        gate.RESEARCH_CONTRACTS_PROFILE_NAME: 100,
        gate.JSON_RUNTIME_PROFILE_NAME: 100,
        gate.PARTIAL_SOURCES_PROFILE_NAME: 100,
        gate.METEORJSON_PROFILE_NAME: 101,
        gate.PYPDF_PROFILE_NAME: 101,
        gate.OPENSSL_PSYCOPG_PROFILE_NAME: 102,
        gate.PRIVACY_PROFILE_NAME: 102,
        gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME: 105,
        gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME: 121,
        gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME: 121,
        gate.RESEARCH_SCOPE_PROFILE_NAME: 121,
        gate.SEARCH_STOP_PROFILE_NAME: 121,
        gate.BUILD_INPUTS_PROFILE_NAME: 133,
    }.get(reviewed_inputs[3]['name'], 92)
    assert verdict["passed"] and verdict["raw_findings"] == expected_count
    assert verdict["unresolved_applicable_findings"] == 0
    assert not verdict["raw_zero_claim"] and not verdict["risk_acceptance"]


@pytest.mark.parametrize(
    "change", ["add-low", "remove-low", "severity", "package-version", "purl", "data-source", "status"]
)
def test_every_new_or_changed_full_severity_tuple_blocks(reviewed_inputs, change):
    findings = reviewed_inputs[0]["Results"][0]["Vulnerabilities"]
    low = next(item for item in findings if item["Severity"] == "LOW")
    if change == "add-low":
        findings.append(low | {"VulnerabilityID": "CVE-2099-0001"})
    elif change == "remove-low":
        findings.remove(low)
    elif change == "severity":
        low["Severity"] = "MEDIUM"
    elif change == "package-version":
        low["InstalledVersion"] = "unreviewed"
    elif change == "purl":
        low["PkgIdentifier"]["PURL"] = "pkg:generic/unreviewed"
    elif change == "status":
        low["Status"] = "fix_deferred" if low["Status"] != "fix_deferred" else "affected"
    else:
        low["DataSource"]["ID"] = "unreviewed"
    with pytest.raises(ValueError, match="finding tuple"):
        decide(reviewed_inputs)


def test_any_secret_blocks_even_with_all_reviewed_vulnerabilities(reviewed_inputs):
    reviewed_inputs[0]["Results"][0]["Secrets"] = [{"Severity": "LOW", "Match": "synthetic-secret"}]
    with pytest.raises(ValueError, match="secret"):
        decide(reviewed_inputs)


@pytest.mark.parametrize(
    "field", ["ImageID", "DiffIDs", "scanner", "package-inventory", "scan-coverage", "stale"]
)
def test_fresh_complete_scan_must_bind_the_actual_image(reviewed_inputs, field):
    report = reviewed_inputs[0]
    if field == "ImageID":
        report["Metadata"]["ImageID"] = "sha256:" + "f" * 64
    elif field == "DiffIDs":
        report["Metadata"]["DiffIDs"] = []
    elif field == "scanner":
        report["Trivy"]["Version"] = "unreviewed"
    elif field == "package-inventory":
        report["Results"][1]["Packages"][0]["Version"] = "unreviewed"
    elif field == "scan-coverage":
        report["Results"].pop()
    else:
        report["CreatedAt"] = (reviewed_inputs[4] - timedelta(days=2)).isoformat()
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


@pytest.mark.parametrize(
    "change", ["native", "python", "glibc", "locale", "recover", "sqlite", "extension", "root"]
)
def test_actual_runtime_changes_require_new_review(reviewed_inputs, change):
    runtime = reviewed_inputs[2]
    if change == "native":
        runtime["native_elf_closure"]["sha256"] = "f" * 64
    elif change == "python":
        runtime["python_source_closure"]["files"] += 1
    elif change == "glibc":
        runtime["official_glibc_mismatches"] = ["/usr/lib/x86_64-linux-gnu/libc.so.6"]
    elif change == "locale":
        runtime["locale_trees"] = ["/usr/lib/locale"]
    elif change == "recover":
        runtime["bzip2recover"] = ["/usr/bin/bzip2recover"]
    elif change == "sqlite":
        runtime["sqlite"]["loaded"][0]["sha256"] = "f" * 64
    elif change == "extension":
        runtime["sqlite"]["extension_errors"][0] = "UNEXPECTED_SUCCESS"
    else:
        runtime["uid"] = 0
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


def test_new_image_identity_requires_its_own_scan_binding_and_same_runtime(reviewed_inputs):
    report, inspection, runtime, profile, _, _ = reviewed_inputs
    replacement_id = "sha256:" + "e" * 64
    assert replacement_id not in profile["baseline_evidence_only"].values()
    inspection["Id"] = report["Metadata"]["ImageID"] = replacement_id
    inspection["RootFS"]["Layers"] = report["Metadata"]["DiffIDs"] = ["sha256:" + "d" * 64]
    report["Metadata"]["ImageConfig"]["rootfs"]["diff_ids"] = inspection["RootFS"]["Layers"]
    reviewed_inputs[5] = json.dumps(report["Metadata"]["ImageConfig"]).encode()
    assert decide(reviewed_inputs)["image_id"] == replacement_id
    runtime["native_elf_closure"]["files"] += 1
    with pytest.raises(ValueError, match="ELF"):
        decide(reviewed_inputs)


def test_changed_runtime_command_is_not_just_release_metadata(reviewed_inputs):
    reviewed_inputs[1]["Config"]["Cmd"] = ["python", "-c", "arbitrary_code()"]
    with pytest.raises(ValueError, match="config"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.FTS5_PROFILE_NAME], indirect=True)
def test_fts5_review_rejects_previous_library_with_same_package_version(reviewed_inputs):
    current = reviewed_inputs[3]
    previous = json.loads(gate.SQLITE_PROFILE_PATH.read_bytes())
    assert current["packages"] == previous["packages"]
    assert current["python_source_closure"] == previous["python_source_closure"]
    assert current["sqlite"]["version"] == previous["sqlite"]["version"]
    reviewed_inputs[2]["sqlite"]["loaded"][0]["sha256"] = previous["sqlite"]["sha256"]
    with pytest.raises(ValueError, match="SQLite library identity"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.SQLITE355_PROFILE_NAME], indirect=True)
def test_sqlite_upgrade_rejects_previous_loaded_library(reviewed_inputs):
    previous = json.loads(gate.FTS5_PROFILE_PATH.read_bytes())["sqlite"]
    reviewed_inputs[2]["sqlite"].update(
        version=previous["version"], loaded=[{"path": previous["library"], "sha256": previous["sha256"]}]
    )
    with pytest.raises(ValueError, match="SQLite library identity"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.RESEARCH_CONTRACTS_PROFILE_NAME], indirect=True)
def test_research_contracts_reject_previous_application_sources(reviewed_inputs):
    previous = json.loads(gate.SQLITE355_PROFILE_PATH.read_bytes())
    reviewed_inputs[2]["python_source_closure"] = previous["python_source_closure"]
    with pytest.raises(ValueError, match="application/Python source closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.JSON_RUNTIME_PROFILE_NAME], indirect=True)
def test_json_runtime_rejects_the_previous_extension(reviewed_inputs):
    previous = json.loads(gate.RESEARCH_CONTRACTS_PROFILE_PATH.read_bytes())
    reviewed_inputs[2]["native_elf_closure"] = previous["native_elf_closure"]
    with pytest.raises(ValueError, match="whole ELF closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.PARTIAL_SOURCES_PROFILE_NAME], indirect=True)
def test_partial_report_review_rejects_the_previous_application(reviewed_inputs):
    previous = json.loads(gate.JSON_RUNTIME_PROFILE_PATH.read_bytes())
    reviewed_inputs[2]["python_source_closure"] = previous["python_source_closure"]
    with pytest.raises(ValueError, match="application/Python source closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.METEORJSON_PROFILE_NAME], indirect=True)
def test_meteorjson_review_rejects_the_previous_application(reviewed_inputs):
    previous = json.loads(gate.PARTIAL_SOURCES_PROFILE_PATH.read_bytes())
    reviewed_inputs[2]["native_elf_closure"] = previous["native_elf_closure"]
    with pytest.raises(ValueError, match="Reviewed whole ELF closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.METEORJSON_PROFILE_NAME], indirect=True)
def test_agent_rejects_the_same_meteorjson_build_with_stock_imagemath(reviewed_inputs):
    # Measured with the same Python package versions, before applying the ImageMath correction.
    reviewed_inputs[2]["native_elf_closure"] = {
        "files": 514, "sha256": "78d066bdbf452638528cc90c9b6c8adb203d44dedafda6ca2613cacdf6cd48a1",
    }
    with pytest.raises(ValueError, match="Reviewed whole ELF closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.METEORJSON_PROFILE_NAME, gate.PYPDF_PROFILE_NAME, gate.OPENSSL_PSYCOPG_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("field,value", [
    ("lc_ctype", "en_US.UTF-8"), ("ctype_encoding", "UTF-8"), ("locpath", "/mnt/locales"),
])
def test_character_locale_changes_require_a_new_review(reviewed_inputs, field, value):
    reviewed_inputs[2][field] = value
    with pytest.raises(ValueError, match="Character locale"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.METEORJSON_PROFILE_NAME, gate.PYPDF_PROFILE_NAME, gate.OPENSSL_PSYCOPG_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("package", ["libc6", "libc-gconv-modules-extra", "pillow"])
def test_agent_requires_review_when_a_fixed_release_becomes_available(reviewed_inputs, package):
    issue = "CVE-2026-137940" if package == "pillow" else "CVE-2026-146838"
    finding, = (
        row for result in reviewed_inputs[0]["Results"] for row in result["Vulnerabilities"]
        if row["VulnerabilityID"] == issue and row["PkgName"] == package
    )
    finding["FixedVersion"] = "13.1.0" if package == "pillow" else "2.43-10"
    with pytest.raises(ValueError, match="New upstream fix"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.METEORJSON_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("previous", [
    # Earlier application builds with the same native libraries and Python dependencies.
    "1d2cd9b3c4b48815dd2f328fa945317984af84a6f57c82f67d9fecc19bb75c16",
    "a340f3c11cc68ec74436d4610c14b9ee9242ef471bf0a4d2684d569c918b86ae",
    "64cef034ef9fc6b27adb37e9ffc2ccf4a4f9a01255579e47fa701d4ebc4bb459",
    "85e2dbb104f96a10e6d439b0183539460623a429ca3db978b4a7495b0091297f",
])
def test_rejects_previous_application_with_current_dependencies(reviewed_inputs, previous):
    reviewed_inputs[2]["python_source_closure"] = {**reviewed_inputs[2]["python_source_closure"], "sha256": previous}
    with pytest.raises(ValueError, match="application/Python source closure changed"):
        decide(reviewed_inputs)


def test_profile_is_explicit_and_source_evidence_is_pinned(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Unknown"):
        gate.load_profile("arbitrary-waiver")
    changed = tmp_path / "profile.json"
    changed.write_text(json.dumps({"risk_acceptance": True}))
    monkeypatch.setattr(gate, "PROFILE_PATH", changed)
    with pytest.raises(ValueError, match="profile changed"):
        gate.load_profile(gate.PROFILE_NAME)


def test_retained_soupsieve_profile_rejects_changed_current_consumer():
    assert hashlib.sha256(gate.PREVIOUS_SOUP_PROFILE_PATH.read_bytes()).hexdigest() == gate.PREVIOUS_SOUP_PROFILE_SHA256
    historical = json.loads(gate.PREVIOUS_SOUP_PROFILE_PATH.read_bytes())
    evidence = historical['source_review_evidence']
    assert hashlib.sha256((gate.ROOT / evidence['path']).read_bytes()).hexdigest() == evidence['sha256']
    with pytest.raises(ValueError, match='supporting source evidence changed'):
        gate.load_profile(gate.PREVIOUS_SOUP_PROFILE_NAME)


@pytest.mark.parametrize('reviewed_inputs', [gate.SOUP_PROFILE_NAME], indirect=True)
def test_record_metadata_profile_preserves_security_scope_and_rejects_previous_python(reviewed_inputs):
    current = reviewed_inputs[3]
    historical = json.loads(gate.PREVIOUS_SOUP_PROFILE_PATH.read_bytes())
    for field in ('findings', 'packages', 'native_elf_closure', 'runtime_config', 'official_glibc_payload', 'sqlite'):
        assert current[field] == historical[field]
    assert decide(reviewed_inputs)['passed']
    reviewed_inputs[2]['python_source_closure'] = historical['python_source_closure']
    with pytest.raises(ValueError, match='Python source closure'):
        decide(reviewed_inputs)


def test_ordinary_profile_preserves_findings_and_rejects_the_old_python_closure(
    reviewed_inputs, monkeypatch, retained_agent_prompt_parent_root,
):
    with monkeypatch.context() as historical:
        historical.setattr(gate, "ROOT", retained_agent_prompt_parent_root)
        ordinary = gate.load_profile(gate.ORDINARY_PROFILE_NAME)
        original = gate.load_profile(gate.PROFILE_NAME)
    assert ordinary['findings'][:88] == original['findings']
    assert {(row['tuple']['id'], row['tuple']['package'], row['tuple']['severity'])
            for row in ordinary['findings'][88:]} == {
        (cve, package, 'UNKNOWN')
        for cve in ('CVE-2026-100290', 'CVE-2026-115819')
        for package in ('libc6', 'libc-gconv-modules-extra')
    }
    assert all(row['upstream_package_affected'] and not row['binary_fixed_claim']
               and not row['risk_acceptance'] for row in ordinary['findings'][88:])
    assert ordinary['packages'] == original['packages']
    assert ordinary['native_elf_closure'] == original['native_elf_closure']
    other = ordinary if reviewed_inputs[3]['name'] == gate.PROFILE_NAME else original
    reviewed_inputs[2]['python_source_closure'] = copy.deepcopy(other['python_source_closure'])
    with pytest.raises(ValueError, match='Python source closure'):
        decide(reviewed_inputs)


def test_ordinary_profile_source_snapshot_matches_historical_runtime_manifest():
    profile = gate.load_profile(gate.ORDINARY_PROFILE_NAME)
    review = json.loads((gate.ROOT / profile['source_review_evidence']['path']).read_bytes())
    change = review['source_change']
    snapshot = change['source_snapshot']
    assert change['runtime_path'] == '/app/' + change['path']
    assert snapshot['git_path'] == change['path']
    assert Path(snapshot['path']).suffix == '.txt'
    assert hashlib.sha256((gate.ROOT / snapshot['path']).read_bytes()).hexdigest() == snapshot['sha256']
    assert snapshot['sha256'] == change['after_sha256'] == review['complete_backend_manifest'][change['path']]
    assert {'path': snapshot['path'], 'sha256': snapshot['sha256']} in review['additional_evidence_files']
    assert not any(row['path'] == change['path'] for row in review['additional_evidence_files'])
    assert profile['python_source_closure'] == review['actual_snapshot']['python_source_closure']


def test_current_profile_preserves_exact_five_observed_severity_transitions():
    previous = gate.load_profile(gate.ORDINARY_PROFILE_NAME)
    current = gate.load_profile(gate.CURRENT_PROFILE_NAME)
    changes = []
    for before, after in zip(previous['findings'], current['findings'], strict=True):
        if before != after:
            expected = copy.deepcopy(before)
            expected['tuple']['severity'] = 'MEDIUM'
            expected['raw_severity_unchanged'] = 'MEDIUM'
            assert before['tuple']['severity'] == 'UNKNOWN'
            assert before['tuple']['package'] == 'libssl3t64'
            assert before['tuple']['version'] == '3.5.7-1~deb13u3'
            assert after == expected
            changes.append(before['tuple']['id'])
    assert set(changes) == {
        'CVE-2026-107496', 'CVE-2026-88822', 'CVE-2026-88823',
        'CVE-2026-95691', 'CVE-2026-95692',
    }
    assert len(changes) == 5
    assert current['packages'] == previous['packages']
    assert current['native_elf_closure'] == previous['native_elf_closure']
    assert current['python_source_closure'] != previous['python_source_closure']


@pytest.mark.parametrize('change', ['old-severity', 'new-status', 'old-python'])
@pytest.mark.parametrize('reviewed_inputs', [gate.CURRENT_PROFILE_NAME], indirect=True)
def test_current_profile_cannot_accept_old_or_unreviewed_metadata(reviewed_inputs, change):
    if change == 'old-python':
        reviewed_inputs[2]['python_source_closure'] = gate.load_profile(
            gate.ORDINARY_PROFILE_NAME)['python_source_closure']
    else:
        row = next(v for r in reviewed_inputs[0]['Results'] for v in r['Vulnerabilities']
                   if v['VulnerabilityID'] == 'CVE-2026-107496')
        if change == 'old-severity':
            row['Severity'] = 'UNKNOWN'
        else:
            row['Status'] = 'fixed'
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


def test_current_source_review_binds_complete_closure_and_two_source_snapshots():
    profile = gate.load_profile(gate.PROVIDER_PROFILE_NAME)
    review = json.loads((gate.ROOT / profile['source_review_evidence']['path']).read_bytes())
    assert review['inherited_native_and_ffi_review']['python_source_closure'] == profile['python_source_closure']
    assert review['inherited_native_and_ffi_review']['native_elf_closure'] == profile['native_elf_closure']
    assert set(review['source_changes']) == {
        '/app/backend/infrastructure/providers.py', '/app/backend/research/evidence_policy.py',
    }
    assert review['inherited_native_and_ffi_review']['unchanged_python_files'] == 5970
    for path, delta in review['source_changes'].items():
        source = next(item for item in review['additional_evidence_files']
                      if item['path'].endswith(Path(path).name + '.txt'))
        assert source['sha256'] == delta['after']
        assert hashlib.sha256((gate.ROOT / source['path']).read_bytes()).hexdigest() == delta['after']


def test_reference_locator_profile_preserves_all_retained_technical_facts():
    previous = gate.load_profile(gate.PROVIDER_PROFILE_NAME)
    current = gate.load_profile(gate.REFERENCE_PROFILE_NAME)
    expected = copy.deepcopy(previous)
    for field in ('name', 'python_source_closure', 'source_review_evidence', 'review_scope', 'baseline_evidence_only'):
        expected[field] = current[field]
    assert current == expected
    review = json.loads((gate.ROOT / current['source_review_evidence']['path']).read_bytes())
    assert set(review['source_changes']) == {'/app/backend/research/evidence_policy.py'}
    assert review['inherited_native_and_ffi_review']['unchanged_python_files'] == 5971
    assert review['inherited_native_and_ffi_review']['complete_python_feature_matches_exact_equal'] is True
    change = review['source_changes']['/app/backend/research/evidence_policy.py']
    source = next(item for item in review['additional_evidence_files']
                  if item['path'].startswith('deployment/security/agent-reference-locator-20261113-evidence/')
                  and item['path'].endswith('evidence_policy.py.txt'))
    assert source['sha256'] == change['after']
    assert hashlib.sha256((gate.ROOT / source['path']).read_bytes()).hexdigest() == change['after']
    assert current['python_source_closure']['files'] == previous['python_source_closure']['files'] == 5972
    assert current['python_source_closure'] != previous['python_source_closure']


@pytest.mark.parametrize('reviewed_inputs', [gate.REFERENCE_PROFILE_NAME], indirect=True)
def test_reference_locator_review_rejects_previous_python_closure(reviewed_inputs):
    reviewed_inputs[2]['python_source_closure'] = gate.load_profile(gate.PROVIDER_PROFILE_NAME)['python_source_closure']
    with pytest.raises(ValueError, match='Python source closure'):
        decide(reviewed_inputs)


def test_structured_locator_profile_retains_exact_technical_facts_and_bounds():
    previous = gate.load_profile(gate.REFERENCE_PROFILE_NAME)
    current = gate.load_profile(gate.STRUCTURED_PROFILE_NAME)
    expected = copy.deepcopy(previous)
    for field in ('name', 'python_source_closure', 'source_review_evidence', 'review_scope', 'baseline_evidence_only'):
        expected[field] = current[field]
    assert current == expected
    review = json.loads((gate.ROOT / current['source_review_evidence']['path']).read_bytes())
    assert set(review['source_changes']) == {'/app/backend/research/evidence_policy.py'}
    assert review['inherited_native_and_ffi_review']['unchanged_python_files'] == 5971
    comparison_file = next(item for item in review['additional_evidence_files']
                           if item['path'].startswith('deployment/security/agent-structured-locator-20261113-evidence/')
                           and item['path'].endswith('source-native-comparison.json'))
    comparison = json.loads((gate.ROOT / comparison_file['path']).read_bytes())
    assert comparison['complete_python_feature_matches_exact_equal'] is True
    assert comparison['all_515_native_files_exact_equal'] is True
    assert comparison['structured_delta_AST_review']['replaced_assignments'] == ['locator', 'citation_field']
    assert comparison['structured_delta_AST_review']['new_imports_or_native_FFI_calls'] is False
    assert current['python_source_closure']['files'] == previous['python_source_closure']['files'] == 5972
    assert current['python_source_closure'] != previous['python_source_closure']


@pytest.mark.parametrize('reviewed_inputs', [gate.STRUCTURED_PROFILE_NAME], indirect=True)
def test_structured_locator_review_rejects_previous_python_closure(reviewed_inputs):
    reviewed_inputs[2]['python_source_closure'] = gate.load_profile(gate.REFERENCE_PROFILE_NAME)['python_source_closure']
    with pytest.raises(ValueError, match='Python source closure'):
        decide(reviewed_inputs)


def test_local_attribution_profile_keeps_all_prior_technical_facts():
    previous = gate.load_profile(gate.STRUCTURED_PROFILE_NAME)
    current = gate.load_profile(gate.CURRENT_PROFILE_NAME)
    expected = copy.deepcopy(previous)
    for field in ('name', 'python_source_closure', 'source_review_evidence', 'review_scope', 'baseline_evidence_only'):
        expected[field] = current[field]
    assert current == expected
    review = json.loads((gate.ROOT / current['source_review_evidence']['path']).read_bytes())
    assert set(review['source_changes']) == {'/app/backend/research/evidence_policy.py'}
    assert review['inherited_native_and_ffi_review']['unchanged_python_files'] == 5971
    assert current['native_elf_closure']['files'] == 515
    assert current['python_source_closure']['files'] == 5972
    assert current['python_source_closure'] != previous['python_source_closure']


def test_ordinary_profile_rejects_modified_historical_source_snapshot(monkeypatch):
    profile = gate.load_profile(gate.ORDINARY_PROFILE_NAME)
    review = json.loads((gate.ROOT / profile['source_review_evidence']['path']).read_bytes())
    snapshot = gate.ROOT / review['source_change']['source_snapshot']['path']
    original = Path.read_bytes

    def read_bytes(path):
        raw = original(path)
        return raw + b'changed historical snapshot' if path == snapshot else raw

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    with pytest.raises(ValueError, match='supporting source evidence changed'):
        gate.load_profile(gate.ORDINARY_PROFILE_NAME)


def test_ordinary_profile_does_not_pin_the_moving_checkout_as_old_runtime_evidence(monkeypatch):
    profile = gate.load_profile(gate.ORDINARY_PROFILE_NAME)
    original = Path.read_bytes
    current_policy = gate.ROOT / 'backend/research/evidence_policy.py'

    def read_bytes(path):
        raw = original(path)
        return raw + b'legitimate later checkout change' if path == current_policy else raw

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    assert gate.load_profile(gate.ORDINARY_PROFILE_NAME) == profile


@pytest.mark.parametrize('reviewed_inputs', [gate.ORDINARY_PROFILE_NAME], indirect=True)
def test_changed_policy_in_the_measured_python_manifest_cannot_use_old_review(reviewed_inputs):
    profile = reviewed_inputs[3]
    review = json.loads((gate.ROOT / profile['source_review_evidence']['path']).read_bytes())
    projection = review['source_change']['unapproved_policy_projection']
    assert not projection['candidate_built'] and not projection['model_tested'] and not projection['security_approved']
    assert projection['policy_sha256'] != review['source_change']['after_sha256']
    assert projection['python_source_closure']['files'] == profile['python_source_closure']['files'] == 5972
    reviewed_inputs[2]['python_source_closure'] = projection['python_source_closure']
    with pytest.raises(ValueError, match='Python source closure'):
        decide(reviewed_inputs)


@pytest.mark.parametrize("target", ["review", "support"])
def test_new_openssl_review_and_supporting_evidence_are_pinned(monkeypatch, target):
    profile = gate.load_profile(gate.PROFILE_NAME)
    review_path = gate.ROOT / profile["source_review_evidence"]["path"]
    review = json.loads(review_path.read_bytes())
    changed = review_path if target == "review" else gate.ROOT / review["additional_evidence_files"][0]["path"]
    original = Path.read_bytes

    def read_bytes(path):
        raw = original(path)
        return raw + b"changed" if path == changed else raw

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(ValueError, match="source evidence changed"):
        gate.load_profile(gate.PROFILE_NAME)


@pytest.mark.parametrize("where", ["report", "result"])
@pytest.mark.parametrize("marker", ["Errors", "ModifiedFindings", "SuppressedFindings"])
@pytest.mark.parametrize("value", [["synthetic error or filtered finding"], None, False])
def test_error_and_suppression_markers_cannot_pass(reviewed_inputs, where, marker, value):
    report = reviewed_inputs[0]
    record = report if where == "report" else report["Results"][0]
    record[marker] = value
    with pytest.raises(ValueError, match="Incomplete|filtered"):
        decide(reviewed_inputs)


@pytest.mark.parametrize(
    "field,value", [("ArtifactType", "filesystem"), ("ReportID", ""), ("ReportID", None)]
)
def test_original_container_report_identity_is_required(reviewed_inputs, field, value):
    reviewed_inputs[0][field] = value
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


def test_dependency_errors_do_not_disappear_in_package_tuple_projection(reviewed_inputs):
    reviewed_inputs[0]["Results"][0]["Packages"][0]["DepsErrors"] = ["incomplete"]
    with pytest.raises(ValueError, match="dependency"):
        decide(reviewed_inputs)


@pytest.mark.parametrize(
    "change", [None, "name", "image", "actual-image", "purpose", "project", "network", "business-bind"]
)
def test_probe_cleanup_checks_exact_ownership_before_removing(monkeypatch, change):
    name, image = "dr-agent-fullscope-test", "sha256:" + "a" * 64
    container = {
        "Id": "owned-container-id",
        "Image": image,
        "Name": "/" + name,
        "Config": {
            "Image": image,
            "Labels": {"org.deepresearch.purpose": gate.PROBE_PURPOSE, "com.docker.compose.project": name},
        },
        "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "Binds": []},
        "Mounts": [{"Type": "tmpfs", "Destination": "/tmp"}],
    }
    if change == "name":
        container["Name"] = "/daily-container"
    elif change == "image":
        container["Config"]["Image"] = "another-image"
    elif change == "actual-image":
        container["Image"] = "another-image"
    elif change == "purpose":
        container["Config"]["Labels"]["org.deepresearch.purpose"] = "daily"
    elif change == "project":
        container["Config"]["Labels"]["com.docker.compose.project"] = "deepresearch"
    elif change == "network":
        container["HostConfig"]["NetworkMode"] = "daily-network"
    elif change == "business-bind":
        container["Mounts"] = [{"Type": "bind", "Destination": "/data"}]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps([container]), stderr="")

    monkeypatch.setattr(gate.subprocess, "run", run)
    if change:
        with pytest.raises(ValueError, match="Refusing cleanup"):
            gate.cleanup_probe(name, image)
        assert len(calls) == 1
    else:
        gate.cleanup_probe(name, image)
        assert calls[-1] == ["docker", "rm", "-f", "owned-container-id"]


def test_already_removed_probe_is_not_removed_by_name(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="No such container: own-probe")

    monkeypatch.setattr(gate.subprocess, "run", run)
    gate.cleanup_probe("own-probe", "sha256:" + "a" * 64)
    assert len(calls) == 1


def test_archive_scan_uses_actual_portable_config_identity_without_rewriting_engine_id(reviewed_inputs):
    inspection = copy.deepcopy(reviewed_inputs[1])
    portable = "sha256:" + hashlib.sha256(reviewed_inputs[5]).hexdigest()
    reviewed_inputs[0]["Metadata"]["ImageID"] = portable
    verdict = decide(reviewed_inputs, scan_source="archive")
    assert verdict["image_id"] == inspection["Id"] != portable
    assert verdict["portable_config_digest"] == portable
    assert reviewed_inputs[1] == inspection


@pytest.mark.parametrize(
    "change", ["raw-user", "raw-diffs", "raw-platform", "report-history", "claimed-digest"]
)
def test_raw_config_and_decoded_scan_identity_cannot_drift(reviewed_inputs, change):
    report = reviewed_inputs[0]
    actual = json.loads(reviewed_inputs[5])
    if change == "raw-user":
        actual["config"]["User"] = "0"
    elif change == "raw-diffs":
        actual["rootfs"]["diff_ids"] = []
    elif change == "raw-platform":
        actual["architecture"] = "arm64"
    elif change == "report-history":
        report["Metadata"]["ImageConfig"]["history"] = [{"created_by": "unreviewed"}]
    else:
        report["Metadata"]["ImageID"] = "sha256:" + "f" * 64
    reviewed_inputs[5] = json.dumps(actual).encode()
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


@pytest.mark.parametrize("layout", ["classic", "containerd", "wrong-name"])
def test_actual_config_capture_reads_manifest_and_hashes_original_bytes(reviewed_inputs, monkeypatch, layout):
    raw, inspection = reviewed_inputs[5], reviewed_inputs[1]
    digest = hashlib.sha256(raw).hexdigest()
    name = digest + ".json" if layout == "classic" else "blobs/sha256/" + digest
    if layout == "wrong-name":
        name = "claimed-wrong-config.json"
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w") as archive:
        for path, data in [(name, raw), ("manifest.json", json.dumps([{"Config": name}]).encode())]:
            info = tarfile.TarInfo(path)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))

    class SaveProcess:
        def __init__(self, command, **kwargs):
            assert command == ["docker", "image", "save", inspection["Id"]]
            self.stdout = io.BytesIO(content.getvalue())
            self.stderr = io.BytesIO()

        def wait(self, **kwargs):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(gate.subprocess, "Popen", SaveProcess)
    monkeypatch.setattr(
        gate.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, json.dumps(inspection), ""),
    )
    if layout == "wrong-name":
        with pytest.raises(ValueError, match="archive digest"):
            gate.capture_actual_config(inspection)
    else:
        assert gate.capture_actual_config(inspection) == raw


@pytest.mark.parametrize("mode", ["docker", "archive"])
def test_history_precision_is_source_specific_and_preserves_actual_raw_bytes(reviewed_inputs, mode):
    actual = json.loads(reviewed_inputs[5])
    actual["created"] = "2026-11-10T10:11:12.987654321Z"
    actual["history"] = [{"created": "2026-11-10T10:11:12.123456789Z", "created_by": "known"}]
    raw = json.dumps(actual).encode()
    reviewed_inputs[5] = raw
    reviewed_inputs[0]["Metadata"]["ImageConfig"] = copy.deepcopy(actual)
    if mode == "docker":
        reviewed_inputs[0]["Metadata"]["ImageConfig"]["history"][0]["created"] = "2026-11-10T10:11:12Z"
    else:
        reviewed_inputs[0]["Metadata"]["ImageID"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    assert decide(reviewed_inputs, scan_source=mode)["passed"]
    assert reviewed_inputs[5] == raw


@pytest.mark.parametrize("change", ["docker-second", "docker-field", "top-created", "archive-truncation"])
def test_history_projection_does_not_ignore_any_other_field_or_time(reviewed_inputs, change):
    actual = json.loads(reviewed_inputs[5])
    actual["created"] = "2026-11-10T10:11:12.987654321Z"
    actual["history"] = [{"created": "2026-11-10T10:11:12.123456789Z", "created_by": "known"}]
    reviewed_inputs[5] = json.dumps(actual).encode()
    reported = copy.deepcopy(actual)
    reported["history"][0]["created"] = "2026-11-10T10:11:12Z"
    mode = "docker"
    if change == "docker-second":
        reported["history"][0]["created"] = "2026-11-10T10:11:13Z"
    elif change == "docker-field":
        reported["history"][0]["comment"] = "unreviewed-field"
    elif change == "top-created":
        reported["created"] = "2026-11-10T10:11:12Z"
    else:
        mode = "archive"
        reviewed_inputs[0]["Metadata"]["ImageID"] = "sha256:" + hashlib.sha256(reviewed_inputs[5]).hexdigest()
    reviewed_inputs[0]["Metadata"]["ImageConfig"] = reported
    with pytest.raises(ValueError, match="Raw scan"):
        decide(reviewed_inputs, scan_source=mode)

def test_pypdf_continuation_preserves_prior_findings_and_exact_source_delta(monkeypatch, retained_pypdf_root):
    monkeypatch.setattr(gate, "ROOT", retained_pypdf_root)
    prior = json.loads(gate.METEORJSON_PROFILE_PATH.read_bytes())
    current = gate.load_profile(gate.PYPDF_PROFILE_NAME)
    old_evidence = json.loads((gate.ROOT / prior["source_review_evidence"]["path"]).read_bytes())
    new_evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    assert current["findings"] == prior["findings"]
    assert current["native_elf_closure"] == prior["native_elf_closure"]
    assert current["runtime_config"] == prior["runtime_config"]
    assert current["scanner"] == prior["scanner"]
    assert not current["risk_acceptance"]
    expected = copy.deepcopy(prior["packages"])
    package = next(item for item in expected if item["name"] == "pypdf")
    for key in ("version", "purl", "file_path"):
        package[key] = package[key].replace("6.21.4", "7.4.2")
    assert current["packages"] == expected
    old_bindings = {item["path"]: item["sha256"] for item in old_evidence["additional_evidence_files"]}
    new_bindings = {item["path"]: item["sha256"] for item in new_evidence["additional_evidence_files"]}
    assert old_bindings.keys() <= new_bindings.keys()
    assert {path for path in old_bindings if old_bindings[path] != new_bindings[path]} == {
        "pyproject.toml", "uv.lock",
    }
    assert new_evidence["review"] == old_evidence["review"]
    observation = new_evidence["source_continuation"]["findings_observation"]
    assert (observation["prior_review_count"], observation["actual_count"]) == (101, 102)
    assert observation["unreviewed_additional"] == 1 and not observation["new_finding_approved"]
    assert not new_evidence["source_continuation"]["approval"]


@pytest.mark.parametrize("path", ["pyproject.toml", "uv.lock"])
def test_pypdf_continuation_rejects_changed_source_binding(monkeypatch, path, retained_pypdf_root):
    monkeypatch.setattr(gate, "ROOT", retained_pypdf_root)
    original = Path.read_bytes

    def read_file(file):
        content = original(file)
        return content + b"\n" if file == gate.ROOT / path else content

    monkeypatch.setattr(Path, "read_bytes", read_file)
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.PYPDF_PROFILE_NAME)


@pytest.mark.parametrize("reviewed_inputs", [gate.PYPDF_PROFILE_NAME], indirect=True)
def test_pypdf_continuation_does_not_accept_a_new_finding(reviewed_inputs):
    findings = reviewed_inputs[0]["Results"][0]["Vulnerabilities"]
    findings.append(findings[0] | {"VulnerabilityID": "CVE-2099-0001"})
    with pytest.raises(ValueError, match="finding tuple"):
        decide(reviewed_inputs)

def test_pypdf_historical_review_does_not_approve_current_native_source():
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.PYPDF_PROFILE_NAME)


@pytest.mark.usefixtures("prior_scanner_sources")
def test_current_openssl_psycopg_profile_preserves_prior_exact_review():
    previous = json.loads(gate.PYPDF_PROFILE_PATH.read_bytes())
    current = gate.load_profile(gate.OPENSSL_PSYCOPG_PROFILE_NAME)
    assert current["findings"][:101] == previous["findings"]
    assert len(current["findings"]) == 102
    assert current["findings"][-1]["disposition"] == "FIXED_IN_VERIFIED_SOURCE_BACKPORT"
    assert not current["risk_acceptance"]
    for key in ("runtime_config", "official_glibc_payload", "sqlite", "scanner", "architecture", "os"):
        assert current[key] == previous[key]
    expected = copy.deepcopy(previous["packages"])
    for row in expected:
        if row["name"] in {"psycopg", "psycopg-binary"}:
            for key in ("version", "purl", "file_path"):
                if isinstance(row.get(key), str):
                    row[key] = row[key].replace("3.3.5", "3.3.11")
    assert current["packages"] == expected
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    continuation = evidence["openssl_psycopg_continuation"]
    assert continuation["source_head"] == "4ecc7799b9002c47bea816d484386a99089838e3"
    assert continuation["previous_exact_findings"] == 101
    assert continuation["additional_fixed_source_count"] == 1
    assert continuation["other_new_findings_approved"] is False
    assert continuation["full_runtime_approval"] is continuation["release_approval"] is False
    assert continuation["actual_exact_native_scope"]["other_changed_files"] == 0
    assert current["native_elf_closure"]["files"] == 513
    assert current["python_source_closure"]["files"] == 6403


@pytest.mark.parametrize("path", [
    "Dockerfile", "deployment/vendors/agent-native-20261122/source.lock.json",
    "deployment/vendors/agent-native-20261122/CVE-2026-120664.patch", "pyproject.toml", "uv.lock",
])
@pytest.mark.usefixtures("prior_scanner_sources")
def test_current_openssl_psycopg_profile_rejects_changed_bound_source(monkeypatch, path):
    original = Path.read_bytes

    def modified_bytes(file):
        content = original(file)
        return content + b"\n" if file == gate.ROOT / path else content

    monkeypatch.setattr(Path, "read_bytes", modified_bytes)
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.OPENSSL_PSYCOPG_PROFILE_NAME)


@pytest.mark.parametrize("reviewed_inputs", [gate.OPENSSL_PSYCOPG_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("changed", ["native", "python", "old-wheel", "locale", "new-finding"])
def test_current_openssl_psycopg_requires_the_complete_original_contract(reviewed_inputs, changed):
    if changed == "native":
        reviewed_inputs[2]["native_elf_closure"]["sha256"] = "0" * 64
    elif changed == "python":
        reviewed_inputs[2]["python_source_closure"]["sha256"] = "0" * 64
    elif changed == "old-wheel":
        package = next(p for p in reviewed_inputs[0]["Results"][1]["Packages"] if p["Name"] == "psycopg-binary")
        package["Version"] = "3.3.5"
    elif changed == "locale":
        reviewed_inputs[2]["locpath"] = "/unreviewed"
    else:
        findings = reviewed_inputs[0]["Results"][0]["Vulnerabilities"]
        findings.append(findings[0] | {"VulnerabilityID": "CVE-2099-0001"})
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


@pytest.mark.usefixtures("prior_scanner_sources")
def test_current_privacy_profile_continues_only_the_observed_fixed_source_metadata():
    previous = gate.load_profile(gate.OPENSSL_PSYCOPG_PROFILE_NAME)
    current = gate.load_profile(gate.PRIVACY_PROFILE_NAME)
    expected = copy.deepcopy(previous["findings"])
    assert len(expected) == 102
    matches = [row for row in expected if row["tuple"]["id"] == "CVE-2026-120664"
               and row["tuple"]["package"] == "libssl3t64"]
    assert len(matches) == 1 and matches[0]["tuple"]["severity"] == "UNKNOWN"
    assert matches[0]["disposition"] == "FIXED_IN_VERIFIED_SOURCE_BACKPORT"
    matches[0]["tuple"]["severity"] = "MEDIUM"
    assert current["findings"] == expected
    for key in previous.keys() - {"name", "source_review_evidence", "review_scope", "findings"}:
        assert current[key] == previous[key]
    assert len(current["packages"]) == 125 and not current["risk_acceptance"]
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    previous_evidence = json.loads((gate.ROOT / previous["source_review_evidence"]["path"]).read_bytes())
    assert evidence["additional_evidence_files"][:152] == previous_evidence["additional_evidence_files"]
    assert len(evidence["additional_evidence_files"]) == 154
    review = evidence["current_scanner_metadata_continuation"]
    assert review["observations"] == {"current": 102, "previous_reviewed": 102,
                                     "unchanged_normalized_tuples": 101, "changed_normalized_tuples": 1,
                                     "new_component_or_advisory_identities": 0}
    assert review["complete_native_count"] == 513
    assert review["risk_acceptance"] is review["binary_redistribution_approved"] is False


@pytest.mark.parametrize("reviewed_inputs", [gate.PRIVACY_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("severity", ["UNKNOWN", "HIGH"])
def test_new_fixed_source_metadata_still_rejects_any_other_precise_severity(reviewed_inputs, severity):
    matches = [row for result in reviewed_inputs[0]["Results"]
               for row in result["Vulnerabilities"]
               if row["VulnerabilityID"] == "CVE-2026-120664" and row["PkgName"] == "libssl3t64"]
    assert len(matches) == 1 and matches[0]["Severity"] == "MEDIUM"
    matches[0]["Severity"] = severity
    with pytest.raises(ValueError, match="Unreviewed, changed or missing full-severity finding tuple"):
        decide(reviewed_inputs)


@pytest.mark.usefixtures("prior_scanner_sources")
def test_sqlite_verified_source_current_profile_keeps_exact_existing_contract():
    previous = gate.load_profile(gate.PRIVACY_PROFILE_NAME)
    current = gate.load_profile(gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME)
    assert len(previous["findings"]) == 102
    assert current["findings"][:102] == previous["findings"]
    reviewed = current["findings"][102:]
    assert len(reviewed) == 3
    assert all(row["disposition"] == "FIXED_IN_VERIFIED_SOURCE" for row in reviewed)
    assert all(row["tuple"]["package"] == "libsqlite3-0" and row["tuple"]["version"] == "3.55.0-1" for row in reviewed)
    hashes = sorted(hashlib.sha256(json.dumps(row["tuple"], sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=True).encode()).hexdigest() for row in reviewed)
    assert hashes == ['8f486ad25d2f9b9eb5d71bf46dc9c95b2b7d3a1128f967bce36a32215bea6ee5', 'aef0a8e629d3a8c790048760c326b9b82586045ab19212ef65d68d3869538ca5', 'da1967d4916d913c07d236021adbea1775425230c5f63a91323dcc94f517fb52']
    for key in previous.keys() - {"name", "source_review_evidence", "review_scope", "findings"}:
        assert current[key] == previous[key]
    assert len(current["packages"]) == 125 and current["risk_acceptance"] is False
    old_evidence = json.loads((gate.ROOT / previous["source_review_evidence"]["path"]).read_bytes())
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    assert evidence["additional_evidence_files"][:154] == old_evidence["additional_evidence_files"]
    assert len(evidence["additional_evidence_files"]) == 156
    review = evidence["sqlite_verified_source_continuation_20261225"]
    assert sorted(item["tuple_sha256"] for item in review["exact_source_facts"]) == hashes
    assert all(item["official_fixed_source_record"]["declared_fixed_version"] == "3.55.0-1"
               for item in review["exact_source_facts"])
    assert review["actual_standard_build"]["actual_export_manifest_list"] == review["actual_standard_build"]["actual_scanned_image_id"]
    assert review["current_independent_native_passive_readback_complete"] is False
    assert review["full_current_runtime_gate_claimed"] is review["risk_acceptance"] is False
    assert review["binary_redistribution_approved"] is review["other_new_findings_approved"] is False


@pytest.mark.parametrize("reviewed_inputs", [gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME], indirect=True)
def test_sqlite_verified_source_metadata_fixture_keeps_raw_observations(reviewed_inputs):
    result = decide(reviewed_inputs)
    assert result["passed"] is True
    assert result["review_profile"] == gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME
    assert result["raw_findings"] == 105
    assert result["raw_report_modified"] is result["raw_zero_claim"] is result["risk_acceptance"] is False


@pytest.mark.parametrize("reviewed_inputs", [gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME,
                                             gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME,
                                             gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME,
                                             gate.RESEARCH_SCOPE_PROFILE_NAME, gate.SEARCH_STOP_PROFILE_NAME,
                                             gate.BUILD_INPUTS_PROFILE_NAME], indirect=True)
@pytest.mark.parametrize("changed", ["missing", "unknown", "changed-metadata", "old-package", "sqlite", "native", "python", "locale"])
def test_sqlite_verified_source_exact_metadata_and_runtime_contract_rejects_changes(reviewed_inputs, changed):
    report, _, runtime, _, _, _ = reviewed_inputs
    findings = report["Results"][0]["Vulnerabilities"]
    if changed == "missing":
        findings.pop()
    elif changed == "unknown":
        findings.append(findings[-1] | {"VulnerabilityID": "SYNTHETIC-UNKNOWN-METADATA"})
    elif changed == "changed-metadata":
        findings[-1]["Severity"] = "HIGH" if findings[-1]["Severity"] != "HIGH" else "MEDIUM"
    elif changed == "old-package":
        package = next(row for row in report["Results"][0]["Packages"] if row["Name"] == "libsqlite3-0")
        package["Version"] = "unverified-version"
    elif changed == "sqlite":
        runtime["sqlite"]["loaded"][0]["sha256"] = "0" * 64
    elif changed == "native":
        runtime["native_elf_closure"]["sha256"] = "0" * 64
    elif changed == "python":
        runtime["python_source_closure"]["sha256"] = "0" * 64
    elif changed == "locale":
        runtime["locpath"] = "/unreviewed"
    with pytest.raises(ValueError):
        decide(reviewed_inputs)


@pytest.mark.parametrize("reviewed_inputs", [gate.PRIVACY_PROFILE_NAME, gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME,
                                             gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME], indirect=True)
def test_source_continuations_preserve_predecessor_character_locale_review(reviewed_inputs):
    reviewed_inputs[2]["locpath"] = "/unreviewed"
    with pytest.raises(ValueError, match="Character locale"):
        decide(reviewed_inputs)


@pytest.mark.usefixtures("prior_scanner_sources")
def test_sqlite_verified_source_followup_keeps_current_detailed_contract():
    previous = gate.load_profile(gate.SQLITE_VERIFIED_SOURCE_PROFILE_NAME)
    current = gate.load_profile(gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME)
    assert len(previous["findings"]) == 105
    assert current["findings"][:105] == previous["findings"]
    reviewed = current["findings"][105:]
    assert len(reviewed) == 16
    assert all(row["disposition"] == "FIXED_IN_VERIFIED_SOURCE" for row in reviewed)
    assert all(row["tuple"]["package"] == "libsqlite3-0" and row["tuple"]["version"] == "3.55.0-1"
               and row["tuple"]["severity"] == "UNKNOWN" for row in reviewed)
    hashes = sorted(hashlib.sha256(json.dumps(row["tuple"], sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=True).encode()).hexdigest() for row in reviewed)
    assert hashes == ['1633a0938f33ace7a3d43c24f12de444c67e893aad67967e63f82c3e63ad7ff4', '270efac34c7c01597f386c8bc44ae4b5928309f249cab0f7427e6949ba7a5fca', '3554be8cab944a2be81fff84bd7f6eeaffacd9214ea3845c487984b5286cd802', '3a69edaaa39efbc2f51182ade5f838bb5d3a0e1ed20d24b34fe52c81ffbdc2fe', '4372ad31bb427bc16251d819ef55a0c6730721db989bc74042bbc599a3a79451', '5e02d8f514b642f5dff260c4ab61b2582f9e8893b4318a6313c87c3f8501a123', '6fa0d65e223c27af337d7c7d16a43b6d9c7fc89a4841428cab5f4e2047d4894b', '773976e75f468cedfde2c9e94ad349f4c1b1a31c19916cb2e0bdb95557b19c13', 'a4869fba8032f2df4bd6fa106f67fd31e93e44180c8e8c25cb6e3574f0f476df', 'a4f760334e54c9e707715db94eb1a826f4592f0da6d837f2f31a3a445671ff26', 'a8177e7e93347bf38bb31705ae9e7cfd8fdb1d04a8ef2703edfeac381a2c7749', 'cb1b798b948f79ebf3ce10806a623633ea2baa74fe562bc2fd806e8b14c69ded', 'cd819bd2a87f61fa3179f4a24c0ee4c1b52940307cd69165a147157da22a389c', 'e189c11703187f76c6ca48f3ed99f12e552b8b995c402fa62c0e23c5143953a6', 'f2f2e3bf5381ca986acc071a317ff4477198c743566ede897785d699a2e4cf42', 'f305fcf75f533fc9442792e3c770e5643b6e9a38f9fbb14c6dcae77c80228c02']
    for key in previous.keys() - {"name", "source_review_evidence", "review_scope", "findings"}:
        assert current[key] == previous[key]
    assert len(current["packages"]) == 125 and current["risk_acceptance"] is False
    prior = json.loads((gate.ROOT / previous["source_review_evidence"]["path"]).read_bytes())
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    assert evidence["additional_evidence_files"][:156] == prior["additional_evidence_files"]
    assert len(evidence["additional_evidence_files"]) == 158
    review = evidence["sqlite_verified_source_followup_20261225"]
    assert sorted(item["tuple_sha256"] for item in review["exact_source_facts"]) == hashes
    assert all(item["official_fixed_source_record"]["declared_fixed_version"] == "3.55.0-1"
               for item in review["exact_source_facts"])
    assert review["actual_standard_build"]["actual_export_manifest_list"] == review["actual_standard_build"]["actual_scanned_image_id"]
    assert review["current_independent_native_passive_readback_complete"] is False
    assert review["full_current_runtime_gate_claimed"] is review["risk_acceptance"] is False
    assert review["binary_redistribution_approved"] is review["other_new_findings_approved"] is False


@pytest.mark.parametrize("reviewed_inputs", [gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME], indirect=True)
def test_sqlite_verified_source_followup_fixture_keeps_all_raw_observations(reviewed_inputs):
    result = decide(reviewed_inputs)
    assert result["passed"] is True
    assert result["review_profile"] == gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME
    assert result["raw_findings"] == 121
    assert result["raw_report_modified"] is result["raw_zero_claim"] is result["risk_acceptance"] is False


@pytest.mark.usefixtures("prior_scanner_sources")
def test_sqlite_scanner_severity_continuation_changes_only_nine_exact_reviewed_tuples():
    previous = gate.load_profile(gate.SQLITE_SOURCE_FOLLOWUP_PROFILE_NAME)
    current = gate.load_profile(gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME)
    for key in previous.keys() - {"name", "source_review_evidence", "review_scope", "findings"}:
        assert current[key] == previous[key]
    changed = []
    for i, (old, new) in enumerate(zip(previous["findings"], current["findings"], strict=True), 1):
        if old != new:
            assert old["disposition"] == new["disposition"] == "FIXED_IN_VERIFIED_SOURCE"
            assert {k: v for k, v in old["tuple"].items() if k != "severity"} == {
                k: v for k, v in new["tuple"].items() if k != "severity"}
            assert old["tuple"]["severity"] == "UNKNOWN" and new["tuple"]["severity"] == "MEDIUM"
            changed.append(i)
    assert changed == list(range(92, 101))
    prior_evidence = json.loads((gate.ROOT / previous["source_review_evidence"]["path"]).read_bytes())
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    assert evidence["additional_evidence_files"][:158] == prior_evidence["additional_evidence_files"]
    assert len(evidence["additional_evidence_files"]) == 161
    identity = evidence["sqlite_scanner_severity_continuation_20261226"]
    assert [row["prior_profile_1_based_ordinal"] for row in identity["exact_severity_only_identity_changes"]] == changed
    for row in identity["exact_severity_only_identity_changes"]:
        index = row["prior_profile_1_based_ordinal"] - 1
        old_tuple = previous["findings"][index]["tuple"]
        new_tuple = current["findings"][index]["tuple"]
        assert hashlib.sha256(json.dumps(old_tuple, sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False).encode()).hexdigest() == row["previous_exact_tuple_sha256"]
        assert hashlib.sha256(json.dumps(new_tuple, sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False).encode()).hexdigest() == row["actual_current_exact_tuple_sha256"]
        for name, digest in identity["original_bound_review_reason_documents"].items():
            reason_bytes = (gate.ROOT / name).read_bytes()
            assert hashlib.sha256(reason_bytes).hexdigest() == digest
            reason = json.loads(reason_bytes)["review"][old_tuple["id"]]
            assert hashlib.sha256(reason.encode()).hexdigest() == row["same_original_two_review_reason_sha256"]
    assert identity["risk_acceptance"] is identity["new_findings_approved"] is False
    assert identity["current_native_passive_readback_complete"] is identity["current_full_runtime_gate_passed"] is False
    assert len(current["packages"]) == 125


@pytest.mark.parametrize("reviewed_inputs", [gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME,
                                             gate.RESEARCH_SCOPE_PROFILE_NAME, gate.SEARCH_STOP_PROFILE_NAME], indirect=True)
def test_sqlite_scanner_severity_retains_actual_medium_and_old_unknown_no_longer_matches(reviewed_inputs):
    verdict = decide(reviewed_inputs)
    assert verdict["passed"] and verdict["raw_findings"] == 121
    assert verdict["risk_acceptance"] is verdict["raw_zero_claim"] is verdict["raw_report_modified"] is False
    reviewed = reviewed_inputs[3]["findings"][91]["tuple"]
    findings = [item for result in reviewed_inputs[0]["Results"] for item in result.get("Vulnerabilities", [])]
    target = next(item for item in findings if item["VulnerabilityID"] == reviewed["id"]
                  and item["PkgName"] == reviewed["package"] and item["InstalledVersion"] == reviewed["version"])
    assert target["Severity"] == "MEDIUM"
    target["Severity"] = "UNKNOWN"
    with pytest.raises(ValueError, match="Unreviewed, changed or missing"):
        decide(reviewed_inputs)


@pytest.fixture(scope="session")
def retained_scope_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.RESEARCH_SCOPE_PROFILE_NAME,
                           "5e7549fad41bfb00e3224c08fa1043196caf6832")


@pytest.fixture(scope="session")
def retained_search_stop_root(tmp_path_factory):
    return retained_review(tmp_path_factory, gate.SEARCH_STOP_PROFILE_NAME,
                           "6b1592de8842275e91b3f9d6f3cde84c0e3b5567")


@pytest.fixture
def search_stop_sources(monkeypatch, retained_search_stop_root):
    monkeypatch.setattr(gate, "ROOT", retained_search_stop_root)


def test_previous_search_stop_review_rejects_the_current_build():
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.SEARCH_STOP_PROFILE_NAME)


@pytest.mark.parametrize("change", ["missing", "duplicate", "missing_filter", "wide_filter", "unrelated"])
def test_search_stop_rejects_unreviewed_recipe_changes(search_stop_sources, monkeypatch, change):
    path = gate.ROOT / "backend/Dockerfile"
    original = path.read_bytes()
    copy = b"COPY --from=runtime-package /agent-source/ ./backend\n"
    filter_line = b"RUN rm -f /agent-source/Dockerfile\n"
    changed = {
        "missing": original.replace(copy, b"COPY backend ./backend\n"),
        "duplicate": original + copy,
        "missing_filter": original.replace(filter_line, b""),
        "wide_filter": original.replace(filter_line, b"RUN rm -f /agent-source/*\n"),
        "unrelated": original + b"USER root\n",
    }[change]
    read = type(path).read_bytes
    monkeypatch.setattr(type(path), "read_bytes", lambda p: changed if p == path else read(p))
    with pytest.raises(ValueError, match="Agent recipe exclusion|Reviewed supporting source evidence changed"):
        gate.load_profile(gate.SEARCH_STOP_PROFILE_NAME)


def test_search_stop_review_changes_only_the_provider_and_measured_python_closure(search_stop_sources):
    import hashlib

    current = gate.load_profile(gate.SEARCH_STOP_PROFILE_NAME)
    previous = json.loads(gate.RESEARCH_SCOPE_PROFILE_PATH.read_bytes())
    for key in previous.keys() - {"name", "source_review_evidence", "review_scope", "python_source_closure"}:
        assert current[key] == previous[key]
    before = json.loads((gate.ROOT / previous["source_review_evidence"]["path"]).read_bytes())
    after = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    source = after["prior_exact_review"]
    assert source["revision"] == "5e7549fad41bfb00e3224c08fa1043196caf6832"
    assert source["evidence"] == previous["source_review_evidence"]
    assert source["profile"] == {
        "path": gate.RESEARCH_SCOPE_PROFILE_PATH.relative_to(Path(__file__).resolve().parents[1]).as_posix(),
        "sha256": hashlib.sha256(gate.RESEARCH_SCOPE_PROFILE_PATH.read_bytes()).hexdigest(),
    }
    provider = "backend/infrastructure/providers.py"
    files = {item["path"]: item["sha256"] for item in before["additional_evidence_files"]}
    delta = after["source_delta"]
    assert set(delta) == {provider}
    assert files[provider] == delta[provider]["before"] != delta[provider]["after"]
    files[provider] = hashlib.sha256((gate.ROOT / provider).read_bytes()).hexdigest()
    assert files[provider] == delta[provider]["after"]
    assert files == {item["path"]: item["sha256"] for item in after["additional_evidence_files"]}
    assert current["native_elf_closure"] == after["verification"]["native_elf_closure"]
    assert len(current["packages"]) == after["verification"]["packages"]
    assert len(current["findings"]) == after["verification"]["findings"]
    assert current["python_source_closure"] == after["verification"]["python_source_closure"]
    assert current["python_source_closure"] != previous["python_source_closure"]
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.RESEARCH_SCOPE_PROFILE_NAME)


@pytest.mark.parametrize("reviewed_inputs", [gate.SEARCH_STOP_PROFILE_NAME,
                                             gate.RESEARCH_SCOPE_PROFILE_NAME], indirect=True)
def test_search_stop_and_research_images_are_not_interchangeable(reviewed_inputs):
    _, _, runtime, profile, _, _ = reviewed_inputs
    alternate = (gate.RESEARCH_SCOPE_PROFILE_PATH if profile["name"] == gate.SEARCH_STOP_PROFILE_NAME
                 else gate.SEARCH_STOP_PROFILE_PATH)
    runtime["python_source_closure"] = json.loads(alternate.read_bytes())["python_source_closure"]
    with pytest.raises(ValueError, match="Reviewed application/Python source closure changed"):
        decide(reviewed_inputs)


def test_research_scope_preserves_all_reviewed_components_and_binds_the_current_graph(
        retained_scanner_root, retained_scope_root, monkeypatch):
    monkeypatch.setattr(gate, "ROOT", retained_scope_root)
    import hashlib

    current = gate.load_profile(gate.RESEARCH_SCOPE_PROFILE_NAME)
    prior = json.loads(gate.SQLITE_SCANNER_SEVERITY_PROFILE_PATH.read_bytes())
    for key in prior.keys() - {"name", "source_review_evidence", "review_scope", "python_source_closure"}:
        assert current[key] == prior[key]
    assert current["python_source_closure"]["files"] == prior["python_source_closure"]["files"]
    assert current["python_source_closure"]["sha256"] != prior["python_source_closure"]["sha256"]
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME)

    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    graph = "backend/research/graph.py"
    assert set(evidence["runtime_file_delta"]) == {"app/" + graph, "app/source-fingerprint.json"}
    change = evidence["runtime_file_delta"]["app/" + graph]
    assert change[0]["sha256"] == hashlib.sha256((retained_scanner_root / graph).read_bytes()).hexdigest()
    assert change[1]["sha256"] == hashlib.sha256((gate.ROOT / graph).read_bytes()).hexdigest()
    assert change[0]["sha256"] != change[1]["sha256"]
    assert evidence["reviewed_inventory"]["native_elf_closure"] == current["native_elf_closure"]
    assert evidence["reviewed_inventory"]["python_source_closure"] == current["python_source_closure"]


@pytest.mark.parametrize("reviewed_inputs", [gate.RESEARCH_SCOPE_PROFILE_NAME,
                                             gate.SQLITE_SCANNER_SEVERITY_PROFILE_NAME], indirect=True)
def test_research_scope_and_previous_image_are_not_interchangeable(reviewed_inputs):
    _, _, runtime, profile, _, _ = reviewed_inputs
    alternate = (gate.SQLITE_SCANNER_SEVERITY_PROFILE_PATH if profile["name"] == gate.RESEARCH_SCOPE_PROFILE_NAME
                 else gate.RESEARCH_SCOPE_PROFILE_PATH)
    runtime["python_source_closure"] = json.loads(alternate.read_bytes())["python_source_closure"]
    with pytest.raises(ValueError, match="Reviewed application/Python source closure changed"):
        decide(reviewed_inputs)


@pytest.mark.parametrize("changed", ["backend/Dockerfile", "deployment/vendors/sqlite-3.55.0/maintenance.patch",
                                     "deployment/vendors/agent-native-20261122/CVE-2026-133887.patch",
                                     "deployment/vendors/python311/release-key.asc", "scripts/prepare_python_runtime.py"])
def test_build_inputs_review_rejects_changed_production_material(changed, monkeypatch):
    profile = gate.load_profile(gate.BUILD_INPUTS_PROFILE_NAME)
    assert profile["name"] == gate.BUILD_INPUTS_PROFILE_NAME
    original = Path.read_bytes

    def altered(path):
        data = original(path)
        return data + b"\n" if path == gate.ROOT / changed else data

    monkeypatch.setattr(Path, "read_bytes", altered)
    with pytest.raises(ValueError, match="Reviewed supporting source evidence changed"):
        gate.load_profile(gate.BUILD_INPUTS_PROFILE_NAME)


def test_build_inputs_review_retains_every_previous_advisory():
    previous = json.loads(gate.SEARCH_STOP_PROFILE_PATH.read_bytes())
    current = gate.load_profile(gate.BUILD_INPUTS_PROFILE_NAME)

    def by_advisory(profile):
        return {(row["tuple"]["package"], row["tuple"]["id"]): row for row in profile["findings"]}

    before, after = map(by_advisory, [previous, current])
    assert len(before) == 121 and len(after) == 133
    for key, old in before.items():
        assert after[key]["disposition"] == old["disposition"]
        assert after[key]["tuple"] == old["tuple"] | {"severity": after[key]["tuple"]["severity"]}
    evidence = json.loads((gate.ROOT / current["source_review_evidence"]["path"]).read_bytes())
    assert after.keys() - before.keys() == {
        (item["package"], advisory) for advisory, item in evidence["backports"].items()
    }
    assert {advisory for _, advisory in after.keys() - before.keys()} == {
        "CVE-2026-" + suffix for suffix in (
            "161338", "161339", "162305", "162306", "162307", "162312", "162442", "162672",
            "107495", "133887", "136763", "72896",
        )
    }
    assert all(after[key]["disposition"] == "FIXED_IN_VERIFIED_SOURCE_BACKPORT"
               for key in after.keys() - before.keys())

    changed = {
        (row["package"], row["id"]): (row["previous"], row["current"])
        for row in evidence["verification"]["severity_changes"]
    }
    assert len(changed) == 17
    assert changed == {
        key: (old["tuple"]["severity"], after[key]["tuple"]["severity"])
        for key, old in before.items()
        if old["tuple"]["severity"] != after[key]["tuple"]["severity"]
    }


def test_build_inputs_review_distinguishes_historical_bindings_from_git_sources():
    profile = gate.load_profile(gate.BUILD_INPUTS_PROFILE_NAME)
    evidence = json.loads((gate.ROOT / profile["source_review_evidence"]["path"]).read_bytes())
    base = evidence["prior_exact_review"]
    assert base["revision"] == "6b1592de8842275e91b3f9d6f3cde84c0e3b5567"
    prior = json.loads((gate.ROOT / base["evidence"]["path"]).read_bytes())
    historical = {row["path"]: row["sha256"] for row in prior["additional_evidence_files"]}
    normalized = historical.pop("Dockerfile")
    historical["backend/Dockerfile"] = normalized
    current = {row["path"]: row["sha256"] for row in evidence["additional_evidence_files"]}
    assert len(current) == 173 and historical.keys() <= current.keys()
    assert evidence["binding_delta"] == {
        path: {"before": historical.get(path), "after": digest}
        for path, digest in current.items() if historical.get(path) != digest
    }
    # Git contains the relocated recipe and five files that had no previous binding.
    available = set(subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", base["revision"]], cwd=gate.ROOT, text=True,
    ).splitlines())
    archive = subprocess.check_output(
        ["git", "archive", base["revision"], "--", *sorted(current.keys() & available)],
        cwd=gate.ROOT,
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        actual = {
            item.name: hashlib.sha256(files.extractfile(item).read()).hexdigest()
            for item in files if item.isfile() and item.name in current
        }
    assert actual["backend/Dockerfile"] != normalized
    assert evidence["source_delta"] == {
        path: {"before": actual.get(path), "after": digest}
        for path, digest in current.items() if actual.get(path) != digest
    }
