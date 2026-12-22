"""Install the reviewed extension before the venv is copied into the runtime."""
import base64
import hashlib
from importlib.metadata import distribution
from pathlib import Path


wheel = distribution("pillow")
extension = "PIL/_imagingmath.cpython-311-x86_64-linux-gnu.so"
target = wheel.locate_file(extension)
record = wheel.locate_file("pillow-13.0.0.dist-info/RECORD")
replacement = Path("/tmp/imagemath.so").read_bytes()
original = target.read_bytes()


def row(payload):
    digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
    return f"{extension},sha256={digest},{len(payload)}"


if wheel.version != "13.0.0" or hashlib.sha256(original).hexdigest() != (
    "96ae71e30d176fbf291607d873add7628b7de4a58f57358489a9036b5ff20e11"
):
    raise RuntimeError("Re-evaluate the ImageMath backport for this Pillow wheel")
lines = record.read_text(encoding="utf-8").splitlines()
if [line for line in lines if line.startswith(extension + ",")] != [row(original)]:
    raise RuntimeError("Unexpected Pillow ImageMath RECORD entry")
lines[lines.index(row(original))] = row(replacement)
target.write_bytes(replacement)
record.write_text("\n".join(lines) + "\n", encoding="utf-8")
