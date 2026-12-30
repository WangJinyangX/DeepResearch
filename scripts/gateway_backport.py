"""Bind the upstream gateway backport to each current Go build and its runtime graph."""
import gzip
import hashlib
from pathlib import Path
import tarfile

from scripts.go_stdlib_rebuild_20261112 import decode_graph, require

MODULE = 'github.com/grpc-ecosystem/grpc-gateway'
VERSION = 'v1.16.0'
MODULE_SUM = 'h1:gmcG1KaJ57LophUzW0Hy8NmPhnMZb4M0+kPpLofRdBo='
CORRECTION = 'CVE-2026-37236'
MUX = '8c905184cd2f07bdb9ede57a9c855f65abd5ee3f979577340ca71ff577610c0d'
ETCD_RECIPE = 'deployment/docker/Dockerfile.etcd'
PREVIOUS_ETCD = '1ddbd673a2ca5253d0195c71b1d3a846a753cb61f15046c1fcacb5c0ea8c3822'
BUILD_INPUTS = {
    ETCD_RECIPE: '694e92fef3417916cb08267833e884e747a862e3f8a0b3e8a790adbba7d33e03',
    'deployment/docker/Dockerfile.milvus': '5f2f080c248e2fdb14c0e5da5ec8662376d87d2b25c407c9260643284d2e62bb',
    'deployment/vendors/grpc-gateway/prepare.sh': '6cf669566f4f22ffe25e4e67b39f45af5637503df26f711b40543bade5343711',
    'deployment/vendors/grpc-gateway/disable-method-override.patch':
        '6b9310dc67795df24602093df87f95165631029ae31b4fb034c92a9ff12bfad0',
}
MANIFESTS = (
    'etcd/modules/api', 'etcd/modules', 'etcd/modules/server', 'etcd/modules/tests',
    'etcd/modules/tools/mod', 'milvus/modules', 'milvus/modules/pkg', 'milvus/modules/examples/telemetry_demo',
)
RUNTIMES = {'usr/local/bin/etcd', 'milvus/bin/milvus', 'milvus/lib/libmilvus-planparser.so'}


def verify_build(root):
    for name, digest in BUILD_INPUTS.items():
        path = root / name
        require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
                'Gateway build input changed: ' + name)


def reviewed_sources(root):
    verify_build(root)
    rows = []
    for module in MANIFESTS:
        path = f'deployment/vendors/{module}/go.mod'
        require(any(line.split()[:2] == [MODULE, VERSION] for line in (root / path).read_text().splitlines()),
                'Gateway lock changed: ' + path)
        rows.append(dict(id=CORRECTION, package=MODULE, version=VERSION, severity='CRITICAL', target=path))
    return rows


def verify_package(packages):
    runtime = packages.get(MODULE + '/runtime', {})
    module = runtime.get('Module', {})
    require(module.get('Path') == MODULE and module.get('Version') == VERSION and module.get('Sum') == MODULE_SUM
            and 'Replace' not in module and 'mux.go' in runtime.get('GoFiles', [])
            and runtime.get('Dir') == f'/tmp/build-modules/{MODULE}@{VERSION}/runtime',
            'The patched gateway was not compiled from the isolated build directory')


def project_packages(packages):
    # Compare the same fields as the frozen collect_source_contexts_20261115 projection.
    def module(row):
        data = {k: row[k] for k in ('Path', 'Version', 'Sum', 'GoModSum', 'Main', 'GoVersion') if k in row}
        if 'Replace' in row:
            data['Replace'] = module(row['Replace'])
        return data

    fields = ('ImportPath', 'Name', 'Imports', 'Deps', 'ImportMap', 'Standard', 'ForTest', 'DepOnly', 'Match')
    result = {}
    for name, row in packages.items():
        result[name] = {k: row[k] for k in fields if k in row}
        if 'Module' in row:
            result[name]['Module'] = module(row['Module'])
    return result


def etcd_graphs(rootfs, expected):
    directory = 'usr/share/deepresearch/etcd-go/'
    payload = {Path(path).name: digest for path, digest in expected.items()}
    require(set(payload) == {'etcd', 'etcdctl', 'etcdutl'}, 'Incomplete etcd executable set')
    with tarfile.open(rootfs) as archive:
        graphs = {name: archive.extractfile(directory + name + '.json.gz').read() for name in payload}
        receipt = archive.extractfile(directory + 'payload.sha256').read().decode('ascii').splitlines()
    payload.update({'go-context/' + name + '.json.gz': hashlib.sha256(content).hexdigest()
                    for name, content in graphs.items()})
    payload['go-context/mux.go'] = MUX
    require(sorted(receipt) == sorted(sha + '  ' + path for path, sha in payload.items()),
            'The etcd executable, graph or gateway backport differs from the build receipt')
    return {name: decode_graph(gzip.decompress(content)) for name, content in graphs.items()}
