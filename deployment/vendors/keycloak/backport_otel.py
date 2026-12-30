"""Apply the upstream W3C fix while retaining the Keycloak 26.8.4 BOM and module path."""

import hashlib
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ORIGINAL = "d58143928c049233653e6bf1282ff8a767ebdd5e6a82b3f336158c30e40b431d"
UPSTREAM = "538d1dff2f9a37aecbc0ef98fd17273a3affb058e734e6763a3a07a38a5fdc59"
ENCODING = "io/opentelemetry/api/trace/propagation/internal/W3CTraceContextEncoding.class"
LICENSE = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
NOTICE = b"""Copyright The OpenTelemetry Authors
DeepResearch modification to OpenTelemetry Java API 1.62.0 (Apache-2.0).
W3CTraceContextEncoding.class is from the official 1.67.0 release.
https://github.com/open-telemetry/opentelemetry-java/security/advisories/GHSA-ccrj-gw8r-854m
"""


def backport(original: Path, upstream: Path, output: Path) -> None:
    license_file = Path(__file__).with_name("opentelemetry.LICENSE")
    for path, expected in ((original, ORIGINAL), (upstream, UPSTREAM), (license_file, LICENSE)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected OpenTelemetry artifact: {path.name}")

    with ZipFile(original) as base, ZipFile(upstream) as fixed, ZipFile(output, "x") as result:
        # Stable timestamps and uncompressed entries keep the output independent of host and zlib.
        entries = {name: base.read(name) for name in base.namelist()}
        entries[ENCODING] = fixed.read(ENCODING)
        entries["META-INF/DEEPRESEARCH-NOTICE.txt"] = NOTICE
        entries["META-INF/LICENSE"] = license_file.read_bytes()
        # A rebuilt JAR no longer matches the scanner's upstream digest. Keep the original BOM coordinates.
        entries["META-INF/maven/io.opentelemetry/opentelemetry-api/pom.properties"] = (
            b"groupId=io.opentelemetry\nartifactId=opentelemetry-api\nversion=1.62.0\n"
        )
        for name, data in entries.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = (0o40755 if name.endswith("/") else 0o100644) << 16
            result.writestr(entry, data)


if __name__ == "__main__":
    backport(*map(Path, sys.argv[1:]))
