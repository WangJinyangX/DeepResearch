"""Match raw source inventories to the exported Python and bundled Rust locks."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tarfile
import tomllib

from scripts.check_fs_source_applicability import inventory, require
from scripts.image_disposition import canonical, checked_file, file_hash


LOCAL = {"meteorjson": "3.13.0", "pillow": "13.0.0"}
CARGO = "deployment/vendors/meteorjson-3.13.0/Cargo.lock"


def _verify_archive(root, package):
    name, version = package["name"], package["version"]
    stem = f"{name}-{version}"
    source = checked_file(root, package["source"]["path"])
    require(package.get("sdist") == {"hash": "sha256:" + file_hash(source)} and "wheels" not in package,
            f"{name} must resolve only to its locked source archive")
    # The Pillow build archive has a project table and base wheel manifest, no PKG-INFO.
    companion = "Cargo.lock" if name == "meteorjson" else "wheels.json"
    project_path = f"{stem}/pyproject.toml"
    companion_path = f"{stem}/{companion}"
    try:
        with tarfile.open(source, "r:gz") as archive:
            for path in (project_path, companion_path):
                members = [m for m in archive.getmembers() if m.name == path]
                require(len(members) == 1 and members[0].isfile(), f"Missing or ambiguous {path}")
            project = tomllib.loads(archive.extractfile(project_path).read().decode()).get("project")
            require(isinstance(project, dict) and (project.get("name"), project.get("version")) == (name, version),
                    f"Archive project differs from the locked {name} identity")
            require(archive.extractfile(companion_path).read()
                    == checked_file(root, f"deployment/vendors/{companion_path}").read_bytes(),
                    f"Exported {companion} differs from the {name} build input")
    except tarfile.TarError as exc:
        raise ValueError(f"Invalid {name} source archive") from exc


def _uv_packages(root):
    project = tomllib.loads(checked_file(root, "pyproject.toml").read_text("utf-8"))
    packages = tomllib.loads(checked_file(root, "uv.lock").read_text("utf-8"))["package"]
    sources = {name: {"path": f"deployment/vendors/{name}-{version}/{name}-{version}.tar.gz"}
               for name, version in LOCAL.items()}
    require(project["tool"]["uv"].get("sources") == sources, "Unexpected uv path sources in pyproject.toml")
    workspace = project["project"]
    roots = [p for p in packages if p["name"] == workspace["name"]]
    require(len(roots) == 1 and roots[0]["source"] == {"virtual": "."}
            and roots[0]["version"] == workspace["version"], "Expected the locked virtual workspace")
    requirements = roots[0]["metadata"]["requires-dist"]
    paths = [r for r in requirements if "path" in r or r["name"] in LOCAL]
    require(sorted(paths, key=lambda r: r["name"]) == [{"name": k, **v} for k, v in sorted(sources.items())],
            "Workspace path requirements differ from the reviewed sources")
    local = [p for p in packages if p["name"] in LOCAL]
    require(sorted((p["name"], p["version"]) for p in local) == sorted(LOCAL.items()),
            "Missing, duplicate or unexpected local package version")
    for package in packages:
        name = package["name"]
        if name in LOCAL:
            require(package["source"] == sources[name], f"Unexpected {name} path source")
        elif name != workspace["name"]:
            require(package["source"] == {"registry": "https://pypi.org/simple"},
                    f"Unreviewed uv package source for {name}")
    return packages


def _verify_identity(target, ecosystem, pair, package_id, identifier):
    identity = f"{pair[0]}@{pair[1]}"
    require(package_id == identity and isinstance(identifier, dict)
            and identifier.get("PURL") == f"pkg:{ecosystem}/{identity}",
            f"Raw identity or PURL differs for {target}: {identity}")


def _inventory(results, target, kind, ecosystem, packages):
    matches = [r for r in results if r.get("Target") == target or r.get("Type") == kind]
    require(len(matches) == 1 and matches[0].get("Target") == target
            and matches[0].get("Class") == "lang-pkgs" and matches[0].get("Type") == kind,
            f"Expected one raw {kind} inventory at {target}")
    result = matches[0]
    rows = inventory(result.get("Packages"))
    # Match the entire sorted multiset, including dev, virtual and marker-specific versions.
    require(rows == sorted((p["name"], p["version"]) for p in packages),
            f"Incomplete or unexpected package inventory for {target}")
    for package in result["Packages"]:
        _verify_identity(target, ecosystem, (package["Name"], package["Version"]),
                         package.get("ID"), package.get("Identifier"))
    findings = result.get("Vulnerabilities", [])
    require(isinstance(findings, list), f"Invalid findings for {target}")
    for finding in findings:
        require(isinstance(finding, dict), f"Invalid finding for {target}")
        pair = finding.get("PkgName"), finding.get("InstalledVersion")
        require(pair in rows, f"Finding absent from raw package inventory for {target}")
        _verify_identity(target, ecosystem, pair, finding.get("PkgID"), finding.get("PkgIdentifier"))
    return hashlib.sha256(canonical(rows)).hexdigest()


def verify_source_inventory(root: Path, scan: dict) -> dict[str, str]:
    """Verify the two current raw targets without modifying the report or deriving any missing rows."""
    results = scan.get("Results")
    require(isinstance(results, list) and all(isinstance(r, dict) for r in results), "Invalid raw results")
    python = _uv_packages(root)
    cargo = tomllib.loads(checked_file(root, CARGO).read_text("utf-8"))["package"]
    digests = {
        "uv.lock": _inventory(results, "uv.lock", "uv", "pypi", python),
        CARGO: _inventory(results, CARGO, "cargo", "cargo", cargo),
    }
    for package in python:
        if package["name"] in LOCAL:
            _verify_archive(root, package)
    return digests


def reviewed_pillow_source(root: Path, scan: dict) -> dict:
    """Bind the version-only report to the reviewed package recipe, never a stock 13.0.0 wheel."""
    # python-pillow/Pillow@f1d7ae17507a9131ee5f7599dd045a6ef4d40e08
    # Reviewed pypdf and Psycopg-only input continuations; Pillow source and advisory checks remain exact.
    directory = "deployment/vendors/pillow-13.0.0/"
    inputs = {
        "pyproject.toml": "1001326e58a7467ae92ead11a3a114714cdb67644ed17c8b77d3b8cbea1ff4a5",
        "uv.lock": "748ba068d66422afbfe70b4579b38ef798fc1402e496d32ccb3c359ef4009842",
        directory + "pillow-13.0.0.tar.gz": "b045f7453365936027e5343ddedda685917d1fce4c170aede273dfed2a2b783c",
        directory + "src/_imagingmath.c": "d697d3af7939a965bd9d1d8778b4e5a65d9393cbaa9b74f8146e1f6a3de7d1dc",
        directory + "build.py": "ae08d67810560b724a31560b4228847b03f38d39e3c707b170ba1af68b7a3a29",
    }
    for name, digest in inputs.items():
        require(file_hash(checked_file(root, name)) == digest, f"ImageMath backport input changed: {name}")
    matches = [
        item for result in scan["Results"] if result["Target"] == "uv.lock"
        for item in result.get("Vulnerabilities", [])
        if item["VulnerabilityID"] == "CVE-2026-137940" and item["PkgName"] == "pillow"
    ]
    require(len(matches) == 1 and matches[0].get("Status") == "affected"
            and matches[0].get("InstalledVersion") == "13.0.0" and matches[0].get("Severity") == "MEDIUM"
            and matches[0].get("DataSource", {}).get("ID") == "ghsa" and not matches[0].get("FixedVersion"),
            "Review the complete Pillow advisory and availability of an upstream fix")
    return {"target": "uv.lock", "package": "pillow", "version": "13.0.0",
            "id": "CVE-2026-137940", "severity": "MEDIUM"}
