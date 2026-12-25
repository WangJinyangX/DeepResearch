"""Verify exact Ubuntu source membership in the separately signature-checked index."""
from __future__ import annotations

import hashlib
import lzma
from pathlib import Path

VERSION = "2.39-0ubuntu8.14"
INDEX_SHA256 = "94478825b28f5e4325b82fdce2343a107fe617eae8aa5066fd590583329df5ef"
SOURCE_FILES = ("glibc_2.39.orig.tar.xz", f"glibc_{VERSION}.dsc", f"glibc_{VERSION}.debian.tar.xz")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while data := handle.read(1024 * 1024):
            digest.update(data)
    return digest.hexdigest()


def fields(text):
    result = {}
    previous = None
    for line in text.splitlines():
        if line.startswith((" ", "\t")) and previous is not None:
            result[previous] += "\n" + line.strip()
        elif ": " in line or line.endswith(":"):
            previous, _, value = line.partition(":")
            require(previous not in result, "Duplicate Ubuntu source index field")
            result[previous] = value.strip()
    return result


def verify(index, files):
    require(index.is_file() and sha256(index) == INDEX_SHA256,
            "The Ubuntu source index differs from the signature-checked digest")
    require(set(files) == set(SOURCE_FILES), "Exact glibc source file set required")
    with lzma.open(index, "rt", encoding="utf-8") as handle:
        text = handle.read(64 * 1024 * 1024 + 1)
    require(len(text) <= 64 * 1024 * 1024, "Ubuntu source index exceeds its bound")
    candidates = [fields(block) for block in text.split("\n\n") if block.startswith("Package: glibc\n")]
    candidates = [row for row in candidates if row.get("Version") == VERSION]
    require(len(candidates) == 1 and candidates[0]["Directory"] == "pool/main/g/glibc",
            "The exact Ubuntu Noble source package is absent or ambiguous")
    checksums = {}
    for line in candidates[0]["Checksums-Sha256"].splitlines():
        if not line.strip():
            continue
        digest, size, name = line.split()
        require(name not in checksums and len(digest) == 64 and digest == digest.lower(),
                "Invalid or ambiguous source checksum")
        checksums[name] = (digest, int(size))
    for name, file in files.items():
        require(name in checksums and file.is_file() and file.name == name
                and (sha256(file), file.stat().st_size) == checksums[name],
                "The exact signed Ubuntu source member differs")
    return {name: checksums[name][0] for name in SOURCE_FILES}


if __name__ == "__main__":
    root = Path("/input")
    verify(root / "ubuntu-security-index" / "Sources.xz", {name: root / name for name in SOURCE_FILES})
