"""Pack the reviewed ImageMath sources and local uv build recipe."""
import gzip
import io
from pathlib import Path
import tarfile


ROOT = Path(__file__).resolve().parent


def main():
    files = [ROOT / name for name in ("LICENSE", "pyproject.toml", "wheels.json", "build.py", "src/_imagingmath.c")]
    files.extend((ROOT / "src/libImaging").glob("*.h"))
    with (ROOT / "pillow-13.0.0.tar.gz").open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as archive:
                for path in sorted(files):
                    data = path.read_bytes()
                    info = tarfile.TarInfo(path.relative_to(ROOT.parent).as_posix())
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))


if __name__ == "__main__":
    main()
