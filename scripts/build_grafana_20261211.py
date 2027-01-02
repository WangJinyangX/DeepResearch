"""Rebuild the Grafana 13.2.9 security profile from pinned publisher inputs."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import build_minio_alpine_20261121 as shell  # noqa: E402
from scripts import check_minio_alpine_20261121 as shell_review  # noqa: E402
from scripts.check_grafana_source_build_20261114 import runtime_config  # noqa: E402
from scripts.go_stdlib_rebuild_20261112 import require  # noqa: E402
from scripts.grafana_source_build_facts_20261110 import capture  # noqa: E402
from scripts.verify_grafana_source_archive_20261122 import tree_fingerprint  # noqa: E402

PUBLIC_BUILD = 'usr/share/grafana/public/build/'
CSV_ASSETS = {
    PUBLIC_BUILD + '6026.d5d1a0356af9ae41bb1f.js': 'a198529ba44735f16b5251e409ce29d60ef5c4122a2766e81a9986750e214b54',
    PUBLIC_BUILD + '6026.d5d1a0356af9ae41bb1f.js.map': 'f4a07951c4d4c10773528ea6cbd72d84d4236015ad9b6dcb9cea22fab278002e',
    PUBLIC_BUILD + 'assets-manifest.json': '08887ff1fda5ef669c51ae0e8c72b83f38202372eab7615d0dcdefd9f3712dde',
    'usr/share/doc/papaparse/LICENSE': '99aa68e4b42758b09828a46515f70369e5463458ab7a990189f641af2b8d9b4e',
}
MAIN = 'usr/share/grafana/bin/grafana'
EMPTY_LAYER = 'sha256:5f70bf18a086007016e948b04aed3b82103a36bea41755b6cddfaf10ace3c6ef'
PROFILE = 'grafana-source-20270102'
IMAGE = 'deepresearch-grafana-source:20270102'
DOCKERFILE = 'deployment/docker/Dockerfile.grafana-20261211'
VERSION = '13.2.9'
COMMIT = 'f90462b4df7762d4c6b5b2d7216dca927829c919'
SOURCE_URL = 'https://codeload.github.com/grafana/grafana/tar.gz/' + COMMIT
SOURCE_MAX_BYTES = 60 * 1024 * 1024
SOURCE_TREE = (26842, '3acd6a3c9c45f9699dfbe9ce9cbef370453fae5fe56f774cacbbe485d9e19910')
INPUTS = 'deployment/vendors/grafana-20261211'
EVIDENCE_PATH = 'usr/share/deepresearch/grafana-13.2.9-candidate/'
REVIEW = 'deployment/security/grafana-1328-20261211-security.json'

MODULES = [
    ('github.com/!azure/azure-sdk-for-go', 'v68.0.0+incompatible'),
    ('github.com/!yiling-!j/theine-go', 'v0.6.2'),
    ('github.com/apache/arrow-go/v18', 'v18.8.0'),
    ('github.com/blevesearch/bleve/v2', 'v2.5.7'),
    ('github.com/cloudflare/circl', 'v1.6.5'),
    ('github.com/emicklei/go-restful', 'v0.0.0-20170410110728-ff4f55a20633'),
    ('github.com/emirpasic/gods', 'v1.18.1'),
    ('github.com/go-openapi/strfmt', 'v0.27.4'),
    ('github.com/grafana/grafana-cloud-migration-snapshot', 'v1.11.0'),
    ('github.com/grafana/grafana-cloudmonitoring-datasource', 'v0.0.0-20261021111639-8ef6e781f032'),
    ('github.com/grafana/grafana-mysql-datasource', 'v0.0.0-20261008182016-453ec30a1245'),
    ('github.com/grafana/grafana-plugin-sdk-go', 'v0.296.3'),
    ('github.com/grafana/grafana-prometheus-datasource', 'v0.0.0-20261022085610-7d5bbc86bd38'),
    ('github.com/grafana/loki/v3', 'v3.7.7'),
    ('github.com/grafana/nanogit', 'v1.7.0'),
    ('github.com/grafana/schemads', 'v0.2.2'),
    ('github.com/hashicorp/go-msgpack', 'v0.5.5'),
    ('github.com/jmespath-community/go-jmespath', 'v1.1.1'),
    ('github.com/lib/pq', 'v1.12.3'),
    ('github.com/mithrandie/csvq', 'v1.18.1'),
    ('github.com/pierrec/lz4/v4', 'v4.1.29'),
    ('github.com/pierrec/lz4/v4', 'v4.1.33'),
    ('github.com/thomaspoignant/go-feature-flag', 'v1.42.0'),
    ('github.com/xrash/smetrics', 'v0.0.0-20240521201337-686a1a2994c1'),
    ('go.etcd.io/etcd/client/v3', 'v3.6.9'),
    ('golang.org/x/exp', 'v0.0.0-20260908205506-85c1c2202aba'),
    ('google.golang.org/api', 'v0.288.0'),
    ('google.golang.org/api', 'v0.293.0'),
    ('google.golang.org/genproto', 'v0.0.0-20210630183607-d20f26d13c79'),
    ('k8s.io/apimachinery', 'v0.0.0-20190809020650-423f5d784010'),
]


def fetch_module(context, item):
    module, version = item
    path = context / module / '@v'
    path.mkdir(parents=True, exist_ok=True)
    for ext in ('.info', '.mod', '.zip'):
        name = version + ext
        url = 'https://proxy.golang.org/' + quote(module, safe='/') + '/@v/' + name
        command = ['curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
                   '--max-time', '180', '--silent', '--show-error']
        if ext != '.zip':
            subprocess.run([*command, '--retry', '2', '--retry-all-errors',
                            url, '--output', str(path / name)], check=True)
            continue
        # Large signed module transfers can close midstream. Retain the received
        # prefix for HTTP resume. The readonly Go build verifies the module h1.
        temporary = path / (name + '.partial')
        for attempt in range(5):
            result = subprocess.run([*command, '--continue-at', '-', url, '--output', str(temporary)], check=False)
            if result.returncode == 0:
                temporary.rename(path / name)
                break
            if attempt == 4 or result.returncode not in (18, 28, 35, 52, 56):
                result.check_returncode()


def prepare(output, source_archive, module_transport):
    source = output / 'source-input'
    source.mkdir()
    receipt = output / 'source-receipts'
    receipt.mkdir()
    archive = source / 'source.tar.gz'
    partial = archive.with_suffix('.gz.partial')
    try:
        if source_archive is not None:
            require(0 < source_archive.stat().st_size <= SOURCE_MAX_BYTES, 'Grafana source size outside limit')
            shutil.copyfile(source_archive, partial)
        else:
            # The official codeload endpoint may ignore Range. Give a complete GET
            # time to finish; never append an unconfirmed range or retry a bad tree.
            subprocess.run(['curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
                            '--max-redirs', '3', '--retry', '1', '--retry-all-errors', '--retry-max-time', '600',
                            '--connect-timeout', '20', '--max-time', '600', '--speed-limit', '8192',
                            '--speed-time', '120', '--max-filesize', str(SOURCE_MAX_BYTES),
                            '--silent', '--show-error', SOURCE_URL, '--output', str(partial)], check=True)
        size = partial.stat().st_size
        require(0 < size <= SOURCE_MAX_BYTES, 'Grafana source size outside limit')
        require(tree_fingerprint(partial) == SOURCE_TREE, 'Grafana publisher source tree differs')
        # TAR ends before the gzip trailer. Check the complete gzip stream, including CRC/size.
        with gzip.open(partial, 'rb') as stream:
            while stream.read(1024 * 1024):
                pass
        with partial.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        partial.replace(archive)
    finally:
        partial.unlink(missing_ok=True)
    (receipt / 'source.json').write_text(json.dumps({
        'official_source_url': SOURCE_URL, 'upstream_commit': COMMIT,
        'archive_bytes': size, 'archive_sha256': digest,
        'source_members': SOURCE_TREE[0], 'source_tree_sha256': SOURCE_TREE[1],
    }, indent=2) + '\n', encoding='utf-8')
    if module_transport is None:
        module_transport = output / 'module-transport'
        module_transport.mkdir()
        # The checked Go sums and default SumDB authenticate this transport.
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda item: fetch_module(module_transport, item), MODULES))
    return source, module_transport


def export_shell(archive, destination):
    # Select only verified outputs from the builder rootfs, including corresponding source.
    expected = shell.shell_payload()
    members = {'out/busybox': 'bin/busybox'}
    members.update({'out/' + path.removeprefix(shell.SHELL_SOURCE): path
                    for path in expected if path.startswith(shell.SHELL_SOURCE)})
    destination.mkdir()
    for entry in archive:
        if not entry.name.startswith('out/') or entry.isdir() or entry.name.startswith('out/metadata/'):
            continue
        require(entry.isfile() and entry.name in members, 'Unexpected or duplicate Grafana shell output')
        path = members.pop(entry.name)
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.extractfile(entry) as stream, target.open('xb') as output:
            shutil.copyfileobj(stream, output)
        require(hashlib.sha256(target.read_bytes()).hexdigest() == expected[path], 'Grafana shell output differs: ' + path)
    require(not members, 'Incomplete Grafana shell or corresponding source')


def prepare_shell(output, input_dir):
    locked = json.loads(shell.transport.frozen.LOCK.read_bytes())['inputs']
    shared = [row for row in locked + shell.apk_inputs(shell.CURL_UPDATED_APKS)
              if row['name'] in shell.SHELL_SHARED_APKS]
    require({row['name'] for row in shared} == shell.SHELL_SHARED_APKS and
            len(shared) == len(shell.SHELL_SHARED_APKS), 'Grafana shell toolchain differs')
    rows = shared + shell.apk_inputs(shell.SHELL_EXTRA_APKS)
    inputs = shell.prepare_inputs(output, 'shell', rows, input_dir)
    destination = output / 'shell'
    with tempfile.TemporaryDirectory(dir=output) as temp:
        archive = Path(temp).resolve() / 'shell.tar'
        subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '--file', shell.DOCKERFILE,
                        '--target', 'fixed-shell', '--build-context', f'shell-inputs={inputs.resolve()}',
                        '--output', f'type=tar,dest={archive}', '.'], cwd=ROOT, check=True)
        with tarfile.open(archive) as source:
            export_shell(source, destination)
    (output / 'source-receipts/shell.json').write_text(json.dumps({
        'inputs': {row['name']: row['sha256'] for row in rows},
        'payload': shell.shell_payload(),
    }, indent=2) + '\n', encoding='utf-8')
    return destination


def verify_shell_payload(image):
    shell.verify_shell_payload(image, shell.shell_payload())
    shell_review.verify_busybox_scope(image)


def verify_csv_assets(files):
    for path, digest in CSV_ASSETS.items():
        require(files.get(path) == digest, 'Grafana CSV asset differs: ' + path)
    require(not any(path.startswith(PUBLIC_BUILD + '6026.') and path not in CSV_ASSETS for path in files),
            'Unexpected Grafana CSV bundle or source map')


def verify_image(output):
    proof = json.loads((ROOT / REVIEW).read_bytes())
    facts = capture(IMAGE, output / 'actual-payload', save_config=True)
    inspection = facts['inspection']
    config = inspection['Config']
    rows = {row['path']: row for row in facts['runtime_manifest']}
    verify_csv_assets({name: row.get('sha256') for name, row in rows.items()})
    require(facts['diff_ids'][1:] in ([], [EMPTY_LAYER]) and facts['diff_ids'][0] != EMPTY_LAYER
            and inspection['Architecture'] == 'amd64' and inspection['Os'] == 'linux'
            and config['Entrypoint'] == ['/run.sh'] and config['User'] == '472'
            and config['WorkingDir'] == '/usr/share/grafana' and set(config['ExposedPorts']) == {'3000/tcp'}
            and config['Labels']['org.opencontainers.image.version'] == VERSION + '-source-maintenance-20270102'
            and config['Labels']['org.deepresearch.upstream.grafana_revision'] == COMMIT
            and config['Labels']['org.deepresearch.binary-redistribution-approved'] == 'false',
            'Grafana platform, runtime contract or source revision differs')
    with tarfile.open(output / 'actual-payload/rootfs.tar') as image:
        verify_shell_payload(image)
    natives = {name: rows[name]['sha256'] for name in proof['native_sha256']}
    require(len(natives) == 14 and MAIN in natives and natives == proof['native_sha256']
            and rows['bin/busybox']['sha256'] == proof['busybox_sha256']
            and not any(row['type'] != 'directory' and Path(name).name in {'libssl.so.3', 'libcrypto.so.3', 'apk'}
                        for name, row in rows.items()),
            'The Grafana main, fixed BusyBox, or reviewed backend bytes differ')
    receipt = {key: facts[key] for key in ('image_id', 'config_digest', 'diff_ids', 'runtime_manifest_sha256')}
    receipt.update(profile=PROFILE, image=IMAGE, native_sha256=natives,
                   runtime_config=runtime_config(config), binary_redistribution_approved=False)
    for name, value in (('build-receipt.json', receipt), ('image-inspect.json', inspection)):
        (output / name).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / '.cache/eval' / ('grafana-1328-' + uuid.uuid4().hex))
    parser.add_argument('--source-archive', type=Path)
    parser.add_argument('--module-transport', type=Path)
    parser.add_argument('--shell-input-dir', type=Path)
    parser.add_argument('--no-build', action='store_true')
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    if not args.no_build:
        source, modules = prepare(args.output_dir, args.source_archive, args.module_transport)
        fixed_shell = prepare_shell(args.output_dir, args.shell_input_dir)
        subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '--file', DOCKERFILE,
                        '--build-context', f'grafana-source={source.resolve()}',
                        '--build-context', f'grafana-shell={fixed_shell.resolve()}',
                        '--build-context', f'grafana-module-transport={modules.resolve()}',
                        '--tag', IMAGE, '.'], cwd=ROOT, check=True)
    result = verify_image(args.output_dir)
    print(json.dumps({key: result[key] for key in ('profile', 'image_id', 'config_digest')}))


if __name__ == '__main__':
    main()
