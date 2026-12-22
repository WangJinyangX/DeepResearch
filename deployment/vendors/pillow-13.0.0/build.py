"""Build the upstream wheel with only its ImageMath extension recompiled."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import sysconfig
import zipfile

from packaging.tags import sys_tags
from packaging.utils import parse_wheel_filename


def upstream():
    wheels = json.loads(Path("wheels.json").read_bytes())
    by_tag = {}
    for wheel in wheels:
        filename = wheel["url"].rsplit("/", 1)[1]
        for tag in parse_wheel_filename(filename)[-1]:
            by_tag[tag] = wheel
    for tag in sys_tags():
        if tag in by_tag:
            return by_tag[tag]
    raise RuntimeError("No pinned upstream Pillow wheel matches this Python and platform")


def get_requires_for_build_wheel(config_settings=None):
    wheel = upstream()
    # A prebuilt upstream wheel supplies the original codecs. Its digest comes from the reviewed lock.
    return ["pillow @ " + wheel["url"] + "#" + wheel["hash"].replace(":", "=")]


def compile_extension(output):
    source = "src/_imagingmath.c"
    include = sysconfig.get_path("include")
    if sys.platform == "win32":
        lib = Path(sys.base_prefix) / "libs" / ("python%d%d.lib" % sys.version_info[:2])
        cc = os.environ.get("CC", "cl")
        if Path(cc).stem.lower() == "cl":
            cmd = [cc, "/LD", "/O2", "/MD", "/I" + include, "/Isrc/libImaging", source,
                   "/link", str(lib), "/OUT:" + output]
        else:
            cmd = [cc, "-O2", "-shared", "-fstack-protector-strong",
                   "-Wl,--no-insert-timestamp,--dynamicbase,--nxcompat,--high-entropy-va",
                   "-I" + include, "-Isrc/libImaging", source, str(lib), "-o", output]
    else:
        cc = shlex.split(os.environ.get("CC") or sysconfig.get_config_var("CC"))
        linker = ["-bundle", "-undefined", "dynamic_lookup"] if sys.platform == "darwin" else [
            "-shared", "-Wl,-z,relro,-z,now"]
        cmd = [*cc, "-O2", "-fPIC", *linker, "-fstack-protector-strong", "-D_FORTIFY_SOURCE=2",
               "-I" + include, "-Isrc/libImaging", source, "-o", output, "-lm"]
    subprocess.run(cmd, check=True)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    base = distribution("pillow")
    if base.version != "13.0.0":
        raise ValueError("Recheck the Pillow backport")
    extension = "PIL/_imagingmath" + sysconfig.get_config_var("EXT_SUFFIX")
    files = {p.as_posix(): base.locate_file(p) for p in base.files}
    if not files[extension].is_file():
        raise FileNotFoundError(extension)
    output = Path(extension).name
    compile_extension(output)
    files[extension] = Path(output)
    name = upstream()["url"].rsplit("/", 1)[1].replace("13.0.0-", "13.0.0-1dr-")
    info = "pillow-13.0.0.dist-info/"
    generated = {info + f for f in ("RECORD", "INSTALLER", "direct_url.json", "REQUESTED",
                                     "uv_cache.json", "uv_build.json")}
    rows = []
    with zipfile.ZipFile(Path(wheel_directory) / name, "x", zipfile.ZIP_DEFLATED) as out:
        for path, source in sorted(files.items()):
            if path in generated or "__pycache__" in path.split("/"):
                continue
            if not path.startswith(("PIL/", "pillow.libs/", info)) or ".." in path.split("/"):
                raise ValueError("Unexpected Pillow distribution file: " + path)
            data = source.read_bytes()
            if path == info + "WHEEL":
                lines = [line for line in data.splitlines() if not line.startswith(b"Generator:")]
                data = b"\n".join(lines).rstrip() + b"\nGenerator: DeepResearch ImageMath backport\nBuild: 1dr\n\n"
            digest = urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            out.writestr(zipfile.ZipInfo(path), data, compress_type=zipfile.ZIP_DEFLATED)
            rows.append(f"{path},sha256={digest},{len(data)}\n")
        out.writestr(zipfile.ZipInfo(info + "RECORD"), "".join(rows) + info + "RECORD,,\n")
    return name
