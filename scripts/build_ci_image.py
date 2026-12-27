"""Build one inventory-selected image with structured arguments, never shell interpolation."""
import json
import os
from pathlib import Path
import re
import subprocess

root = Path(__file__).resolve().parents[1]
context = (root / os.environ['SCAN_BUILD_CONTEXT']).resolve()
dockerfile = (context / os.environ['SCAN_DOCKERFILE']).resolve()
name = os.environ['SCAN_BUILD_NAME']
if (not re.fullmatch(r'[a-z][a-z0-9-]{0,63}', name) or not context.is_relative_to(root)
        or not dockerfile.is_relative_to(root) or not dockerfile.is_file()):
    raise SystemExit('Invalid inventory build target')
# BuildKit records the resolved materials and output descriptors of this exact build.
metadata = root / 'build-metadata.json'
if metadata.is_symlink() or metadata.exists():
    raise SystemExit('Expected a fresh metadata path in this checkout')
image = 'deepresearch-scan-' + name + ':ci'
subprocess.run(
    ['docker', 'build', '--metadata-file', str(metadata), '-f', str(dockerfile),
     '-t', image, str(context)],
    env={**os.environ, 'BUILDX_METADATA_PROVENANCE': 'min'}, cwd=root, check=True,
)
if not metadata.is_file() or metadata.is_symlink():
    raise SystemExit('Missing BuildKit receipt')
receipt = json.loads(metadata.read_bytes())
materials = receipt['buildx.build.provenance']['materials']
if not any(item['uri'].startswith('pkg:docker/') and re.fullmatch('[0-9a-f]{64}', item['digest']['sha256'])
           for item in materials):
    raise SystemExit('Missing resolved Docker build materials')
# The classic image store reports the config ID. The containerd store can report the index digest.
outputs = [receipt['containerimage.digest']]
if 'containerimage.config.digest' in receipt:
    outputs.append(receipt['containerimage.config.digest'])
identity = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', image], text=True).strip()
if not all(re.fullmatch('sha256:[0-9a-f]{64}', value) for value in outputs) or identity not in outputs:
    raise SystemExit('BuildKit output differs from the image selected for inspection')
