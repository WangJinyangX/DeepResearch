"""Cache only an image archive; the original builder always verifies its payload."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ACTION = '.github/actions/reviewed-source-image/action.yml'
SCHEMA = 'reviewed-source-image-v1'


def source_inputs(artifact):
    if artifact == 'minio':
        from scripts.build_minio_otel_20261115 import source_inputs as inputs
        return inputs()
    from scripts.build_go_otel_security_20261114 import source_inputs as inputs
    return inputs('grafana')


def cache_key(artifact, inputs, helper_bytes, action_bytes):
    identity = {'schema': SCHEMA, 'platform': 'linux/amd64', 'artifact': artifact,
                'source_inputs': inputs, 'helper_sha256': hashlib.sha256(helper_bytes).hexdigest(),
                'action_sha256': hashlib.sha256(action_bytes).hexdigest()}
    if artifact == 'grafana':
        from scripts.build_current_grafana_donor import plugin_inputs

        identity['donor_plugin_inputs'] = plugin_inputs(ROOT)
        # The source-input receipt remains the immutable original builder subject.
        # A changed current verifier changes the cache control identity, not that subject.
        identity['current_grafana_entry_sha256'] = hashlib.sha256(
            (ROOT / 'scripts/build_current_grafana_donor.py').read_bytes()).hexdigest()
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return SCHEMA + '-' + artifact + '-linux-amd64-' + digest


def builder_command(artifact, output, *, hit):
    command = [sys.executable, '-B', str(ROOT / ('scripts/build_minio_otel_20261115.py' if artifact == 'minio'
               else 'scripts/build_current_grafana_donor.py'))]
    if artifact == 'grafana':
        command += ['--artifact', 'grafana']
    command += ['--output-dir', str(output)]
    if hit:
        command.append('--no-build')
    if artifact == 'minio' and os.environ.get('MINIO_NATIVE_INPUT_DIR'):
        command += ['--input-dir', os.environ['MINIO_NATIVE_INPUT_DIR']]
    return command


def stage_grafana_input(directory):
    from scripts.retained_source_review_20261112 import SOURCE

    # Build the original donor with its own dependency locks. Only the two
    # transport clients need today's GitHub owner for live publication checks.
    directory.mkdir()
    with subprocess.Popen(['git', 'archive', SOURCE], cwd=ROOT, stdout=subprocess.PIPE) as process:
        with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
            archive.extractall(directory, filter='data')
        if process.wait():
            raise ValueError('Cannot export the reviewed Grafana source')
    for name in ('fetch_approved_image.py', 'fetch_grafana_candidate.py'):
        shutil.copyfile(ROOT / 'scripts' / name, directory / 'scripts' / name)


def use_retained_busybox(root):
    # Alpine removed several locked APKs. Backend v0.1.4 shipped this exact
    # binary and its corresponding source. Keep the original mode fixups,
    # offline regression suite and the downstream full runtime comparison.
    path = root / 'deployment/docker/Dockerfile.grafana-20261110'
    recipe = path.read_text(encoding='utf-8')
    start = recipe.index('FROM alpine:3.24.3@')
    end = recipe.index('RUN find /out/licenses', start)
    stage = """FROM ghcr.io/wangjinyangx/deepresearch-backend@sha256:ec7efa7d1207c848ba46cc35a91ae3bfc14df436570125093daaf0a7f6a786aa AS busybox-source
FROM toolchain AS busybox-fix
COPY deployment/vendors/grafana-20261110/busybox/regression.py /recipe/regression.py
COPY --from=busybox-source /bin/busybox /out/busybox
COPY --from=busybox-source /usr/share/deepresearch/backend-busybox/licenses/ /out/licenses/
COPY --from=busybox-source /usr/share/deepresearch/backend-busybox/corresponding-source/ /out/corresponding-source/
COPY --from=busybox-source /usr/share/deepresearch/backend-busybox/metadata/build.json /out/metadata/build.json
RUN mv /out/corresponding-source/backend-integration /tmp/backend-integration
RUN echo '68dba7ae251db2ecca77e6ef405bf781111dc41f87c93c30205745fdbe2c697e  /out/busybox' | sha256sum -c -
"""
    path.write_text(recipe[:start] + stage + recipe[end:], encoding='utf-8', newline='\n')


def prefetch_grafana_source(staging):
    # Run the frozen CLI in process to distinguish a Git timeout from a failed
    # source check. A fresh invocation rechecks the tree and fetches only missing blobs.
    script = ROOT / 'deployment/vendors/grafana-20261110/prefetch_source.py'
    source = staging / 'upstream.git'
    original_argv = sys.argv
    try:
        for attempt in (1, 2):
            sys.argv = [str(script), '--output', str(source), '--evidence', str(staging / f'fetch-{attempt}')]
            try:
                runpy.run_path(str(script), run_name='__main__')
                return source
            except subprocess.TimeoutExpired as error:
                if (attempt == 2 or error.cmd[0] != 'git' or 'fetch' not in error.cmd
                        or error.cmd[-2:] != ['origin', '--stdin']):
                    raise
                print('Grafana Git blob fetch timed out; retrying missing objects once.', file=sys.stderr, flush=True)
    finally:
        sys.argv = original_argv


def build_grafana_donor(staging, source, output):
    # Free the donor export before the strict builder verifies the complete runtime.
    with tempfile.TemporaryDirectory(dir=staging) as donor:
        root = Path(donor) / 'source'
        stage_grafana_input(root)
        use_retained_busybox(root)
        try:
            subprocess.run([sys.executable, '-B', 'scripts/build_grafana_source_20261110.py',
                            '--prepare', '--output-dir', '.cache/donor', '--source-repository', str(source)],
                           cwd=root, check=True)
        except subprocess.CalledProcessError:
            output.mkdir(parents=True, exist_ok=True)
            for log in (root / '.cache/donor').glob('*.log'):
                shutil.copyfile(log, output / ('donor-' + log.name))
            raise


def execute(artifact, output, archive, *, hit):
    command = builder_command(artifact, output, hit=hit)
    if artifact == 'grafana' and not hit:
        with tempfile.TemporaryDirectory(dir=archive.parent) as staging:
            source = prefetch_grafana_source(Path(staging))
            build_grafana_donor(staging, source, output)
            subprocess.run(command + ['--source-repository', str(source)], cwd=ROOT, check=True)
    else:
        if hit:
            if not archive.is_file() or archive.is_symlink():
                raise ValueError('An exact cache hit requires its regular image archive')
            subprocess.run(['docker', 'image', 'load', '--input', str(archive)], check=True)
        # A corrupt cache or failed current profile is an error, never a cold fallback.
        subprocess.run(command, cwd=ROOT, check=True)
    receipt = json.loads((output / 'build-receipt.json').read_bytes())
    inspection = json.loads((output / 'image-inspect.json').read_bytes())
    if (receipt['preparation_only'] is not False or receipt['image_id'] != inspection['Id']
            or inspection['Os'] != 'linux' or inspection['Architecture'] != 'amd64'
            or receipt['source_inputs'] != source_inputs(artifact)):
        raise ValueError('Verified image receipt differs from the requested cache subject')
    labels = inspection['Config'].get('Labels') or {}
    result = {'schema': SCHEMA, 'exact_cache_hit': hit, 'image_id': receipt['image_id'],
              'portable_config_digest': receipt['config_digest'], 'diff_ids': receipt['diff_ids'],
              'original_builder_current_profile_verified': True,
              'source_revision_label_preserved': labels.get('org.deepresearch.project.source_revision',
                                                           labels.get('org.opencontainers.image.revision')),
              'new_native_compilation_claimed': False, 'original_builder_build_requested': not hit,
              'reuse_statement': 'Existing runtime bytes were loaded and re-exported by the original strict builder.'
                                if hit else 'Original builder build requested; Docker may reuse layers. Archive eligible only after verification.'}
    (output.parent / (output.name + '-cache.json')).write_bytes((json.dumps(result, indent=2) + '\n').encode())
    print(json.dumps(result))


def pack(output, archive):
    source = output / 'actual-payload/image.tar'
    if not source.is_file() or source.is_symlink() or archive.exists():
        raise ValueError('Use the completed verified image export and a new cache archive')
    with source.open('rb') as incoming, archive.open('xb') as target:
        with gzip.GzipFile(filename='', mode='wb', compresslevel=1, fileobj=target, mtime=0) as compressed:
            shutil.copyfileobj(incoming, compressed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('key', 'run', 'pack'))
    parser.add_argument('--artifact', choices=('minio', 'grafana'), required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--cache-hit', choices=('true', 'false'), default='false')
    args = parser.parse_args(argv)
    output = args.output_dir.resolve()
    if not output.is_relative_to(ROOT / '.cache') or output.is_symlink():
        raise ValueError('Build output must remain inside the workspace cache')
    directory = ROOT / '.cache/reviewed-source-image-cache' / args.artifact
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / 'image.tar.gz'
    if args.operation == 'key':
        key = cache_key(args.artifact, source_inputs(args.artifact), Path(__file__).read_bytes(),
                        (ROOT / ACTION).read_bytes())
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as stream:
            stream.write('key=' + key + '\narchive=' + str(archive) + '\n')
    elif args.operation == 'run':
        execute(args.artifact, output, archive, hit=args.cache_hit == 'true')
    else:
        pack(output, archive)


if __name__ == '__main__':
    main()
