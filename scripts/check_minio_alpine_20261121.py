"""Apply exact Go and fixed BusyBox dispositions to the complete Alpine image scans."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import build_minio_alpine_20261121 as runtime  # noqa: E402
from scripts import check_minio_otel_20261115 as minio  # noqa: E402
from scripts import check_minio_os_20261113 as prior  # noqa: E402
from scripts.check_native_jvm import validate_source  # noqa: E402

TRIVY_INVENTORY = {
    'os:alpine': '33e9437c792496a7daa2dccc74c550315fcc45060eb124e086a8630754741d9f',
    'usr/bin/mcli': '5fa01988ea046ec257c087242b07de7c36a765e47b421fd1fa9d7b7c792a2bff',
    'usr/bin/silo': '8e3d350b9b87fc7fc231d682a5f6183ed443296101bfc3d6d3df630bf9d6d809',
}


def verify_busybox_scope(exported):
    """The two APK names resolve to the same, separately verified MinIO binary."""
    names = {'bin/ash', 'bin/sh', 'usr/bin/wget'}
    found = set()
    for member in exported.getmembers():
        if member.name in names:
            prior.common.require(member.issym() and member.linkname == '/bin/busybox' and member.name not in found,
                                 'MinIO BusyBox applet target changed')
            found.add(member.name)
        prior.common.require(member.name.rsplit('/', 1)[-1] != 'httpd', 'Unexpected BusyBox httpd path')
    prior.common.require(found == names, 'Missing MinIO BusyBox applet link')
    config = exported.extractfile(runtime.SHELL_SOURCE + 'corresponding-source/minio.config').read().splitlines()
    prior.common.require({b'CONFIG_WGET=y', b'# CONFIG_HTTPD is not set',
                          b'# CONFIG_FEATURE_WGET_AUTHENTICATION is not set',
                          b'# CONFIG_FEATURE_WGET_FTP is not set'}.issubset(config),
                         'BusyBox compiled feature set changed')


def verify_grype_rows(rows):
    # APK metadata still describes the original packages. Only the reviewed
    # replacement and its actual feature set establish non-applicability.
    expected = [{'id': advisory, 'namespace': 'nvd:cpe', 'package': package,
                 'version': '1.37.0-r35', 'type': 'apk', 'severity': level,
                 'locations': ['/lib/apk/db/installed']}
                for advisory, level in [('CVE-2026-157324', 'High'), ('CVE-2026-157325', 'Medium')]
                for package in ('busybox', 'busybox-binsh')]
    prior.common.require(prior.row_counter(rows) == prior.row_counter(expected),
                         'Grype raw findings differ from the exact technical review')


def verify_payload(archive, receipt):
    with archive.open('rb') as stream:
        prior.common.require(hashlib.file_digest(stream, 'sha256').hexdigest() == receipt.get('rootfs_sha256'),
                             'MinIO filesystem export differs from the build receipt')
        stream.seek(0)
        with tarfile.open(fileobj=stream) as exported:
            verify_contents(exported)


def verify_contents(exported):
    shell = runtime.shell_payload()
    runtime.verify_shell_payload(exported, shell)
    # Keep the technical review independent of future builder lock updates.
    prior.common.require(shell['bin/busybox'] == 'd220e0853d1889907257266156ad922f1246fc17ebd145908c0c5a37cbb4e0f7'
                         and shell[runtime.SHELL_SOURCE + 'corresponding-source/minio.config']
                         == '1640fcedef964400658150767259b6dec712a3293bcb8785f03dfb6edfb62dea',
                         'MinIO BusyBox binary or configuration needs a new review')
    verify_busybox_scope(exported)
    for binary, expected in runtime.GRAPH_SHA256.items():
        prefix = f'usr/share/deepresearch-build/{binary}'
        raw = exported.extractfile(prefix + '-graph.json').read()
        prior.common.require(hashlib.sha256(raw).hexdigest() == expected, 'MinIO compiled graph changed')
        graph = prior.common.decode_graph(raw)
        native_path = prefix + '-native.json'
        native_raw = exported.extractfile(native_path).read()
        native = json.loads(native_raw)
        prior.common.require(native['GoVersion'] == 'go1.27.5' and
                             hashlib.sha256(native_raw).hexdigest() == runtime.GO_PAYLOAD_SHA256[native_path],
                             'MinIO native Go module closure changed')
        minio.verify_graph_native(graph, native)
        affected = ('golang.org/x/net/html', 'golang.org/x/crypto/openpgp', 'github.com/nats-io/nats-server/v2')
        prior.common.require(not any(p == name or p.startswith(name + '/')
                                     for p in graph for name in affected),
                             'MinIO compiled graph contains an excluded parser, OpenPGP package or NATS Server')
        if binary == 'silo':
            prior.common.require('reader.go' in graph['github.com/minio/minio/internal/s3select/csv']['GoFiles'],
                                 'The reviewed source-fixed CSV reader is absent from the executable')


def assess(args):
    receipt = prior.read(args.build_dir / 'build-receipt.json')
    inspection = prior.read(args.build_dir / 'image-inspect.json')
    trivy, grype, sbom = (prior.read(path) for path in (args.trivy, args.grype, args.sbom))
    prior.common.require(receipt['profile'] == runtime.PROFILE and receipt['image'] == runtime.IMAGE,
                         'Wrong MinIO build subject')
    prior.common.require(receipt['image_id'] == inspection['Id']
                         and receipt['diff_ids'] == inspection['RootFS']['Layers']
                         and receipt['runtime_config'] == prior.shared.runtime_config(inspection['Config']),
                         'MinIO build receipt and inspected image differ')
    prior.common.require(trivy.get('SchemaVersion') == 2 and not trivy.get('Errors')
                         and trivy.get('Trivy') == {'Version': '0.75.0'}
                         and trivy.get('ArtifactType') == 'container_image'
                         and prior.assess_secrets(trivy)['passed'], 'MinIO Trivy or secret gate failed')
    prior.common.verify_trivy_source(trivy, inspection, receipt)
    validate_source(sbom, inspection)
    config = base64.b64decode(sbom['source']['metadata']['config'], validate=True)
    prior.common.require(grype['source']['target']['imageID'] == receipt['config_digest']
                         and 'sha256:' + hashlib.sha256(config).hexdigest() == receipt['config_digest']
                         and prior.shared.runtime_config(json.loads(config)['config']) == receipt['runtime_config']
                         and grype['descriptor']['db']['status']['valid'] is True
                         and not grype.get('ignoredMatches') and not grype.get('errors'),
                         'Grype result is filtered or bound to another image')
    old = prior.load_profile(runtime.go_locks.previous_source(ROOT))
    prior.common.require(prior.current_scanner_controls(grype, sbom) == old['expected']['scanner_controls'],
                         'MinIO native scanner controls changed')
    prior.bind_matches(grype, sbom)
    verify_payload(args.build_dir / 'actual-payload/rootfs.tar', receipt)

    packages = [(p['name'], p['version']) for p in sbom['artifacts'] if p['type'] == 'apk']
    prior.common.require(len(packages) == len(runtime.APK_PACKAGES)
                         and dict(packages) == runtime.APK_PACKAGES
                         and not any(p['type'] == 'rpm' for p in sbom['artifacts']),
                         'Expected complete Alpine APK inventory differs')
    reviewed = old['reviewed_findings']
    expected_trivy = [r for r in reviewed['Trivy']
                      if r['target'] == 'usr/bin/silo' and r['id'] == 'CVE-2026-39414']
    trivy_rows, targets = prior.trivy_rows(trivy)
    prior.common.require(targets == TRIVY_INVENTORY, 'MinIO complete Trivy inventories differ')
    prior.common.require(prior.row_counter(trivy_rows) == prior.row_counter(expected_trivy),
                         'Trivy raw findings differ from the exact technical review')
    grype_rows = prior.grype_rows(grype)
    verify_grype_rows(grype_rows)
    return {'passed': True, 'actual_image_id': receipt['image_id'], 'raw_findings': {
        'Trivy': len(trivy_rows), 'Grype': len(grype_rows),
    }, 'busybox_not_applicable': grype_rows, 'risk_acceptance': False,
        'unresolved': 0, 'raw_reports_modified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build-dir', 'trivy', 'grype', 'sbom', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    try:
        result = assess(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = {'passed': False, 'error': str(error)}
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
