"""Verify the Pillow backport's locked inputs and the installed ImageMath extension."""
from base64 import urlsafe_b64encode
from email.parser import Parser
import hashlib
from importlib import metadata
from importlib.machinery import EXTENSION_SUFFIXES
import json
from pathlib import Path
import tarfile
import tomllib

from PIL import Image, ImageMath, _imagingmath


ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "deployment/vendors/pillow-13.0.0"
SOURCE = VENDOR / "pillow-13.0.0.tar.gz"
# The 13.0.0 sdist with only the production change from python-pillow/Pillow@f1d7ae1.
UPSTREAM_INPUTS = {
    "LICENSE": "15181e7363dca9aed78b79bebebc7fde7f1814b8bd311ea3b87ae8ccadfc185b",
    "src/_imagingmath.c": "d697d3af7939a965bd9d1d8778b4e5a65d9393cbaa9b74f8146e1f6a3de7d1dc",
    "src/libImaging/Arrow.h": "315bfb6a03c1fbb77e6fdb510b9f005f53666a33267c42f2b6c9eb43daa5c262",
    "src/libImaging/ImPlatform.h": "441db8f7397de39c812f69d8cfdb0724722259997891084281c7f9ef2440d0d0",
    "src/libImaging/Imaging.h": "afb08dabaf9a40b6ed1a3476130988534c02b79cdf18c9188080438a299f1645",
    "src/libImaging/ImagingUtils.h": "55a2a5ad26065921169c60d4f7abb940bcc0d9bd5511f6fb053b9c96a49aa3c6",
    "src/libImaging/Mode.h": "175e3ee2ca704ad881e6e4719681ba4c86ad8d6fdd7651a4bb7636ca73023ce2",
}
# Canonical URL/hash pairs from the Pillow entry in 00cf073:uv.lock.
WHEEL_SET_SHA256 = "8f6b7c5cb5e6bdc162e77c0a12c7c4a3bac0ebaa4106f7ccd04ee785a262e105"


def test_pillow_lock_selects_only_the_reviewed_build_archive():
    packages = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))["package"]
    entry, = (p for p in packages if p["name"] == "pillow")
    assert entry["version"] == "13.0.0"
    assert entry["source"] == {"path": SOURCE.relative_to(ROOT).as_posix()}
    assert entry["sdist"] == {"hash": "sha256:" + hashlib.sha256(SOURCE.read_bytes()).hexdigest()}
    assert not entry.get("wheels")

    inputs = UPSTREAM_INPUTS.keys() | {"build.py", "pyproject.toml", "wheels.json"}
    with tarfile.open(SOURCE) as archive:
        members = archive.getmembers()
        assert all(member.isfile() for member in members)
        assert sorted(m.name for m in members) == sorted(f"{VENDOR.name}/{name}" for name in inputs)
        for name in inputs:
            data = archive.extractfile(f"{VENDOR.name}/{name}").read()
            assert data == (VENDOR / name).read_bytes(), name
            if name in UPSTREAM_INPUTS:
                assert hashlib.sha256(data).hexdigest() == UPSTREAM_INPUTS[name], name


def test_pillow_base_wheels_match_the_original_lock():
    wheels = json.loads((VENDOR / "wheels.json").read_bytes())
    pairs = sorted((wheel["url"], wheel["hash"]) for wheel in wheels)
    assert len(pairs) == len(set(pairs)) == 40
    canonical = json.dumps(pairs, separators=(",", ":")).encode()
    assert hashlib.sha256(canonical).hexdigest() == WHEEL_SET_SHA256


def test_installed_pillow_backport_loads_the_recorded_extension():
    dist = metadata.distribution("pillow")
    assert dist.version == Image.__version__ == "13.0.0"
    assert Parser().parsestr(dist.read_text("WHEEL"))["Build"] == "1dr"
    extensions = {"PIL/_imagingmath" + suffix for suffix in EXTENSION_SUFFIXES}
    record, = (p for p in dist.files if p.as_posix() in extensions)
    loaded = Path(_imagingmath.__file__).resolve()
    assert loaded == dist.locate_file(record).resolve()
    payload = loaded.read_bytes()
    assert record.size == len(payload)
    assert record.hash.mode == "sha256"
    assert record.hash.value == urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
    license_file, = (p for p in dist.files if p.as_posix().endswith(".dist-info/licenses/LICENSE"))
    notice = dist.locate_file(license_file).read_bytes().replace(b"\r\n", b"\n")
    assert notice.startswith((VENDOR / "LICENSE").read_bytes())


def test_imagemath_integer_and_float_pixel_operations():
    pixels = Image.new("I", (2, 2))
    pixels.putdata([1, 2, 3, 4])
    other = Image.new("I", (2, 2))
    other.putdata([4, 8, 12, 16])
    added = ImageMath.lambda_eval(lambda v: v["a"] + v["b"], a=pixels, b=other)
    negated = ImageMath.lambda_eval(lambda v: -v["a"], a=pixels)
    scaled = ImageMath.lambda_eval(lambda v: v["a"] * 2, a=Image.new("F", (2, 2), 1.25))
    assert added.get_flattened_data() == (5, 10, 15, 20)
    assert negated.get_flattened_data() == (-1, -2, -3, -4)
    assert scaled.get_flattened_data() == (2.5, 2.5, 2.5, 2.5)
