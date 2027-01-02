"""Build the Alpine MinIO runtime and verify the actual retained executables."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from urllib.error import HTTPError
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frontend.docker.wolfi_build import records  # noqa: E402
from scripts import check_backend_busybox_20261113 as busybox  # noqa: E402
from scripts import check_backend_runtime_20261121 as backend  # noqa: E402
from scripts import build_minio_otel_20261115 as go_recipe  # noqa: E402
from scripts import check_minio_otel_20261115 as minio  # noqa: E402
from scripts import go_lock_upgrade_20261122 as go_locks  # noqa: E402
from scripts import prefetch_minio_verified_20261115 as transport  # noqa: E402
from scripts.grafana_source_build_facts_20261110 import capture  # noqa: E402

IMAGE = 'deepresearch-minio-alpine:20261121'
PROFILE = 'minio-alpine-source-20261121'
DOCKERFILE = 'deployment/docker/Dockerfile.minio-alpine-20261121'
GO_IMAGE = 'deepresearch-minio-go-build:20261122'
ENTRYPOINT_SHA256 = '77bebe7e478412a9f54b1e02fa605764b8cb4e33818ec2efe82fee6c73f61fc0'
CURL_SHA256 = 'dd31c30674fe61d4f38e4d8fe3e5b64d5baf7c251e3ce5cd224508a642e46218'
SHELL_SOURCE = 'usr/share/deepresearch/minio-busybox/'
CURL_SOURCE_INPUTS = (
    {'name': 'curl-8.24.0.tar.xz', 'bytes': 3043492,
     'sha256': 'fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174',
     'url': 'https://curl.se/download/curl-8.24.0.tar.xz'},
    {'name': 'curl-8.24.0.tar.xz.asc', 'bytes': 488,
     'sha256': 'a015edb44530b3ddd28e32aeb4db316bf37e075a0d0cda32e9d3be0849a6b8d9',
     'url': 'https://curl.se/download/curl-8.24.0.tar.xz.asc'},
)
CURL_UPDATED_APKS = {
    'busybox-1.37.0-r35.apk': (505165, 'a3b1ce37f7196f6996a01815b530cbabbef2240880d453302b5a6e5bc9f24dc2'),
    'busybox-binsh-1.37.0-r35.apk': (1567, 'be137b9cc3e728ce2535d1f32eaeb7700865e7595562c61a2962913e21bf7b6e'),
    'gnutls-3.8.14-r0.apk': (971430, '1dbdcd27b41ec454a533b188fda278763d1dfb579ec0c474d16ebbd6547dc463'),
    'libffi-3.8.3-r0.apk': (22833, 'b20cb6ad84888133688e3b90e3bf10dcb11d2264e74465bcda9b728f2ffacbe4'),
    'musl-1.2.6-r5.apk': (415529, '68a66da8e260dfc2b9e9e79ca7dc27a86761f2ef37ce528691e4f703fd8b004a'),
    'musl-dev-1.2.6-r5.apk': (3422739, '4e328d5efa22ae7826d08fa7f81fb799c5c5c2a9e64c4a408c537552dbd563e6'),
    'sqlite-libs-3.54.1-r2.apk': (892013, '93d16d4a173b7aedc8942e3601a097ecab66968d51ab6b7155e9e5052836f64e'),
    'ssl_client-1.37.0-r35.apk': (4685, '80d68aab6e9dbab419e3c0b1db4ad09ba3bd383fcb70661508fc2f1a2625bbcf'),
    'libcrypto3-3.5.10-r0.apk': (1981271, '4d83ddbbfb98473a7a203abcef0388a1ded210d9e08d9605cc3efb1f5904c817'),
    'libssl3-3.5.10-r0.apk': (383411, 'f854b75592662f5cf4057386deda2af70b88cf24c688ab516c45bb08039534a4'),
    'openssl-dev-3.5.10-r0.apk': (366038, '6f9fcaff7887ca5bb899b3007c2460a0f2dcc9bfd904a9d065a9a740f7ee32dd'),
    'openssl-libs-static-3.5.10-r0.apk': (14286476, 'd0acceefa665d3768f7d1628586c73d8f15391b9d062aeddebf150312beac433'),
    'zstd-1.6.0-r1.apk': (134428, 'e749f6f01fe4196e9f5ac2491e18e4623271743ca64a2119252d19433717ff4c'),
    'zstd-dev-1.6.0-r1.apk': (56963, '843c998d7db06681476fc2ec31d38c33789abaca3aa93a4e4428bed4ce4bf5e2'),
    'zstd-libs-1.6.0-r1.apk': (347838, '69243fd7b0633f20fee47ccf566ecfe2802a7a9d18700f10abc54aa8060774ab'),
    'zstd-static-1.6.0-r1.apk': (3361466, '24cea37ba49c1fa57309b2414d5f3eece279d38a244d81c121070e97f686d140'),
}

# Reuse the exact curl toolchain files without installing unrelated curl dependencies.
SHELL_SHARED_APKS = {
    'binutils-2.45.1-r1.apk', 'build-base-0.5-r4.apk', 'busybox-1.37.0-r35.apk',
    'busybox-binsh-1.37.0-r35.apk', 'file-5.47-r2.apk', 'fortify-headers-3.0.1-r2.apk', 'g++-15.2.0-r5.apk',
    'gcc-15.2.0-r5.apk', 'gdbm-1.26-r0.apk', 'gmp-6.3.0-r4.apk', 'isl26-0.26-r2.apk', 'jansson-2.15.0-r0.apk',
    'libatomic-15.2.0-r5.apk', 'libbz2-1.0.8-r6.apk', 'libcrypto3-3.5.10-r0.apk', 'libffi-3.8.3-r0.apk',
    'libgcc-15.2.0-r5.apk', 'libgcc-static-15.2.0-r5.apk', 'libgomp-15.2.0-r5.apk', 'libmagic-5.47-r2.apk',
    'libncursesw-6.6_p20260516-r0.apk', 'libssl3-3.5.10-r0.apk', 'libstdc++-15.2.0-r5.apk',
    'libstdc++-dev-15.2.0-r5.apk', 'make-4.4.1-r4.apk', 'mpc1-1.3.1-r1.apk', 'mpfr4-4.2.2-r0.apk',
    'musl-1.2.6-r5.apk', 'musl-dev-1.2.6-r5.apk', 'ncurses-terminfo-base-6.6_p20260516-r0.apk',
    'openssl-dev-3.5.10-r0.apk', 'patch-2.8.1-r0.apk', 'pkgconf-2.5.1-r0.apk', 'sqlite-libs-3.54.1-r2.apk',
    'ssl_client-1.37.0-r35.apk', 'zlib-1.4-r0.apk', 'zstd-libs-1.6.0-r1.apk',
}
SHELL_EXTRA_APKS = {
    'libexpat-2.11.0-r0.apk': (65235, '3779d8b0dfac33f82fd4ca0749318066e6beabe77cd788aa2d9f502e74a87b07'),
    'libpanelw-6.6_p20260516-r0.apk': (5563, '057be8b1b788580f4cb72c382a6dcc03467d15bd69700f32192bd709e7a57a12'),
    'linux-headers-7.0.0-r1.apk': (2000169, 'c4535f3f0dc6fd4d80efa7ff2a7a72a2d3f8dae31e2587c0785cc3243889cdf2'),
    'mpdecimal-4.0.1-r0.apk': (78803, '1278f374bbc8b4aad674244458cca5fc63e0780a921138eef400d5db64381a31'),
    'pyc-3.14.11-r0.apk': (1267, '4c5dc09b9d1331df7516ecdd96beecdbab7cbb7e4c721f32ef9d91059fb3cf60'),
    'python3-3.14.11-r0.apk': (8615590, '3dc2d992ef64c95061ce07b0c555dcedfeb422360f08d65bec919e59bdcaa5d6'),
    'python3-ndbm-3.14.11-r0.apk': (7189, '9437bd9e653be9a8ee3c2373175438c431c181563c5bb08845da6d705a26a466'),
    'python3-pyc-3.14.11-r0.apk': (1326, '74c1f91332eeccdcc34639ac0e5b4f807216f56ccbd69db677bf6b733cec5373'),
    'python3-pycache-pyc0-3.14.11-r0.apk': (4651471, '1906b02879e4be11816c114b7416ccbfeddb238aa389dc849be28a3811e9876c'),
    'readline-8.3.3-r1.apk': (127194, '766911ecb986a6c5cf0841a6b556cd1e9dbbf22b3559726de32416486cd15c81'),
    'skalibs-dev-2.15.0.0-r0.apk': (47508, '6923ac4dafbf0678b2d473e2d969afe1044a5164ef87416ea9fa83988d99b109'),
    'skalibs-libs-2.15.0.0-r0.apk': (84969, '3301f6ccbeaea49cdd966c7e636898a8612fb8fe964a15f24f6d204b3944c3f3'),
    'skalibs-static-2.15.0.0-r0.apk': (167018, '946fa230323c1819bb2f5c603427ac7ca94d6be3fb60f5d3aab72d12eb4ee084'),
    'utmps-dev-0.1.3.3-r0.apk': (3725, '002b767fd49e0ee01b51e26e1e9d2e46aed3972e9e5ece7a8ef5cc513f20c2c2'),
    'utmps-libs-0.1.3.3-r0.apk': (5206, '497f0f1cb51f0e6c1acc338fded0dc7722b1d43ea17bdb749f0d556794f8b2d8'),
    'utmps-static-0.1.3.3-r0.apk': (6341, '0443037abdbddbd55430394cb899066c614d401cc49ec9c24ea438c8e5f52a25'),
    'xz-libs-5.8.5-r0.apk': (120375, '5cd1ac132a17db86562fa5858331739d54e07186981595dd7e878e25f9f7af2c'),
}

APK_PACKAGES = {
    'alpine-baselayout': '3.7.2-r1', 'alpine-baselayout-data': '3.7.2-r1', 'alpine-keys': '2.6-r0',
    'alpine-release': '3.24.4-r0', 'busybox': '1.37.0-r35', 'busybox-binsh': '1.37.0-r35',
    'ca-certificates-bundle': '20261020-r0', 'libcap-ng': '0.8.5-r2', 'libeconf': '0.8.3-r0',
    'musl': '1.2.6-r5', 'musl-utils': '1.2.6-r5', 'scanelf': '1.3.9-r1', 'setpriv': '2.42.3-r1',
    'tzdata': '2026f-r0',
}

GRAPH_SHA256 = {
    'silo': '8847010f24144036997f084235c0c085cbc35671a3e391f77b8a93530119b7bf',
    'mcli': 'e4d37fe8e4d04b563fc60b2f34bf64abc87a274b55d1a0169699ebdb11a171b0',
}
GO_PAYLOAD_SHA256 = {
    'usr/bin/silo': '1e091d8cc6ffb3c5b9ccfdc49cd81e2692235215f3a68fa4236a19dbd0f286b5',
    'usr/bin/mcli': '00167d1b99f024bfc53354522e76540522a356e93876664050ddc467e7e0e844',
    'usr/share/deepresearch-build/silo-native.json': 'ea328bc39cd75401967175ea19a8115dd4d9268fa81e52673e0dd50f1603dd1b',
    'usr/share/deepresearch-build/mcli-native.json': '2890766590f819d5b4d3cec0c11bb4b6291c62ca72f22740fe4558e88226e6f1',
}


def fetch_build_input(row, directory, evidence):
    name = row['name']
    alpine_url = 'https://dl-cdn.alpinelinux.org/alpine' + transport.ALPINE_APK_PATH + name
    try:
        return transport.fetch_one(row, directory, evidence)
    except transport.NativeTransferExhausted:
        if not name.endswith('.apk') or row['url'] != alpine_url:
            raise
        return transport.resume_locked_alpine_apk(row, directory / name, evidence)
    except HTTPError as error:
        if error.code != 404 or row['url'] != alpine_url or not name.endswith('.apk'):
            raise ValueError(f'Locked MinIO build input failed: {name} (HTTP {error.code})') from error

    for index, mirror in enumerate(transport.ALPINE_ARCHIVE_MIRRORS, start=1):
        mirror_evidence = evidence / f'alpine-mirror-{index}'
        mirror_evidence.mkdir(exist_ok=True)
        try:
            return transport.fetch_url(row, mirror + transport.ALPINE_APK_PATH + name,
                                       directory / name, mirror_evidence)
        except HTTPError as error:
            if error.code != 404 or index == len(transport.ALPINE_ARCHIVE_MIRRORS):
                raise ValueError(f'Locked Alpine MinIO input failed: {name} (HTTP {error.code})') from error
    raise AssertionError('No official Alpine mirrors configured')


def apk_inputs(packages):
    return [{'name': name, 'bytes': size, 'sha256': digest,
             'url': 'https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/' + name}
            for name, (size, digest) in packages.items()]


def prepare_inputs(output, stage, rows, input_dir, shared_dir=None):
    directory, evidence = output / (stage + '-inputs'), output / (stage + '-input-receipts')
    directory.mkdir()
    evidence.mkdir()
    for row in rows:
        name = row['name']
        if shared_dir is not None and name in SHELL_SHARED_APKS:
            shutil.copyfile(shared_dir / name, directory / name)
        elif input_dir is not None and (input_dir / name).is_file():
            shutil.copyfile(input_dir / name, directory / name)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda row: fetch_build_input(row, directory, evidence), rows))
    transport.frozen.verify(directory, {'inputs': rows})
    return directory


def prepare_build_inputs(output, input_dir):
    previous = minio.prior.read(transport.frozen.LOCK)
    replaced = transport.FROZEN_OPENSSL_APKS | {
        'zstd-1.5.7-r2.apk', 'zstd-dev-1.5.7-r2.apk', 'zstd-libs-1.5.7-r2.apk', 'zstd-static-1.5.7-r2.apk',
        'busybox-1.37.0-r31.apk', 'busybox-binsh-1.37.0-r31.apk', 'ssl_client-1.37.0-r31.apk',
        'musl-1.2.6-r3.apk', 'musl-dev-1.2.6-r3.apk', 'gnutls-3.8.13-r0.apk', 'libffi-3.5.2-r1.apk',
        'sqlite-libs-3.53.4-r0.apk',
    }
    rows = [row for row in previous['inputs'] if
            (row['name'].endswith('.apk') and row['name'] not in replaced)
            or row['name'] == 'daniel-stenberg.asc']
    rows.extend(CURL_SOURCE_INPUTS)
    rows.extend(apk_inputs(CURL_UPDATED_APKS))
    curl = prepare_inputs(output, 'curl', rows, input_dir)
    shared = [row for row in rows if row['name'] in SHELL_SHARED_APKS]
    if {row['name'] for row in shared} != SHELL_SHARED_APKS:
        raise ValueError('MinIO shared shell toolchain differs from curl inputs')
    shell = prepare_inputs(output, 'shell', shared + apk_inputs(SHELL_EXTRA_APKS), input_dir, curl)
    return curl, shell


def build_go_programs(args):
    transport_args = argparse.Namespace(artifact='minio', module_transport=args.module_transport,
                                        source_repository=args.source_repository)
    inputs = go_recipe.retained.baseline.prepare_contexts(transport_args, args.output_dir / 'go-source-inputs')
    build = ['docker', 'build', '--platform', 'linux/amd64', '--file', go_recipe.DOCKERFILE,
             '--target', 'go-repair-build', '--tag', GO_IMAGE]
    for name, path in inputs.items():
        build += ['--build-context', f'{name}={path.resolve()}']
    subprocess.run([*build, '.'], cwd=ROOT, check=True)


def verify_runtime_apks(archive):
    # The local --no-build path reuses a tag without running the CI scanners.
    with tarfile.open(archive) as rootfs:
        db = rootfs.getmember('lib/apk/db/installed')
        busybox.require(db.isfile(), 'Expected a regular Alpine APK database')
        packages = records(rootfs.extractfile(db).read(), installed=True)
    busybox.require(len(packages) == len(APK_PACKAGES)
                    and {row.get('P'): row.get('V') for row in packages} == APK_PACKAGES,
                    'MinIO runtime APK inventory differs')


def shell_payload():
    busybox_profile = backend.BUSYBOX_R35.read_bytes()
    busybox.require(busybox.sha(busybox_profile) == backend.BUSYBOX_R35_SHA256,
                    'Reviewed BusyBox r35 proof differs')
    # Only source and licenses are shared. MinIO has its own build script and config.
    files = {path: row['sha256'] for path, row in json.loads(busybox_profile)['legal_source_files'].items()
             if path.startswith(('corresponding-source/', 'licenses/'))
             and not path.startswith('corresponding-source/backend-integration/')}
    files['corresponding-source/r35/build.sh'] = '21725257dc9cf7d8b1cab62e22d9404b289e3bee4fa7b2028ebaa51f0b0e055d'
    files['corresponding-source/minio-wget.patch'] = '6dbc8b025aa85e41987872dfef24cdfa995e6733f71bc80a33049e0ad67901d1'
    files['corresponding-source/minio.config'] = '1640fcedef964400658150767259b6dec712a3293bcb8785f03dfb6edfb62dea'
    return {'bin/busybox': 'd220e0853d1889907257266156ad922f1246fc17ebd145908c0c5a37cbb4e0f7',
            **{SHELL_SOURCE + path: digest for path, digest in files.items()}}


def verify_shell_payload(rootfs, expected):
    """Check the shell and its complete source and license set on both receipt and scan paths."""
    found = set()
    for member in rootfs:
        path = member.name
        if path != 'bin/busybox' and not path.startswith(SHELL_SOURCE):
            continue
        if member.isdir():
            continue
        busybox.require(path in expected and path not in found and member.isfile(),
                        'Unexpected MinIO BusyBox payload: ' + path)
        digest = busybox.sha(rootfs.extractfile(member).read())
        busybox.require(digest == expected[path], 'MinIO BusyBox payload differs: ' + path)
        found.add(path)
    busybox.require(found == expected.keys(), 'Incomplete MinIO BusyBox payload')


def receipt(output):
    go_locks.verify_locks(ROOT)
    shell = shell_payload()
    expected = {**GO_PAYLOAD_SHA256,
                'usr/bin/curl': CURL_SHA256,
                'etc/alpine-release': 'ebb5a99add24e36b1e381fcc0ccabe226be23a3d6aaa464e6ae2032166d8402f',
                'bin/busybox': shell['bin/busybox'], 'usr/bin/docker-entrypoint.sh': ENTRYPOINT_SHA256,
                'licenses/curl/COPYING': '82f2f4427d6545ee5aaac4f0b80428da6cc8ba41c2cf5da3a03680ec327b9681',
                'licenses/curl/curl-signature.txt': '67aaede12e9562bc4fd891c5a1609e56a56e1bd1ebad13449748772d32d35806',
                'licenses/curl/apk-sha256.txt': 'df2270a02e45a2899d725398df49294752ee7d0a452a69d08980d562e8adbbfd',
                'licenses/curl/build-packages.txt': 'e748d66b59d5e7d66ebb946a3ccebe6bed3df4a32c65c5a28dcde3eacc8eb1c4'}
    facts = capture(IMAGE, output / 'actual-payload', save_config=True)
    paths = {row['path']: row for row in facts['runtime_manifest']}
    for name, digest in expected.items():
        current = paths.get(name, {})
        busybox.require(current.get('type') == 'file' and current.get('sha256') == digest,
                        'Alpine MinIO pinned payload differs: ' + name)
    for binary, digest in GRAPH_SHA256.items():
        graph = paths.get(f'usr/share/deepresearch-build/{binary}-graph.json', {})
        busybox.require(graph.get('type') == 'file' and graph.get('sha256') == digest,
                        'MinIO retained compiled import graph differs: ' + binary)

    archive = output / 'actual-payload/rootfs.tar'
    verify_runtime_apks(archive)
    with tarfile.open(archive) as rootfs:
        verify_shell_payload(rootfs, shell)
    inspection = facts['inspection']
    config = inspection['Config']
    busybox.require(inspection['Os'] == 'linux' and inspection['Architecture'] == 'amd64'
                    and len(facts['diff_ids']) == 1
                    and config['Entrypoint'] == ['/usr/bin/docker-entrypoint.sh'] and config['Cmd'] == ['silo']
                    and set(config['Volumes']) == {'/data'} and set(config['ExposedPorts']) == {'9000/tcp', '9001/tcp'}
                    and 'lib/ld-musl-x86_64.so.1' in paths and 'var/lib/rpm/rpmdb.sqlite' not in paths,
                    'MinIO runtime launch configuration or distro boundary differs')
    for name in paths:
        leaf = Path(name).name
        busybox.require(leaf not in {'libc.so.6', 'ld-linux-x86-64.so.2', 'libcrypto.so.3', 'libssl.so.3'},
                        'MinIO runtime contains a replaced native component: ' + name)
    result = {key: facts[key] for key in ('image_id', 'config_digest', 'diff_ids', 'runtime_manifest_sha256')}
    with archive.open('rb') as stream:
        result['rootfs_sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    result.update(profile=PROFILE, image=IMAGE, payload_sha256=expected,
                  runtime_config=minio.prior.shared.runtime_config(config), binary_redistribution_approved=False)
    for name, value in [('build-receipt.json', result), ('image-inspect.json', inspection)]:
        (output / name).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / '.cache/eval' / ('minio-alpine-' + uuid.uuid4().hex))
    parser.add_argument('--curl-input-dir', type=Path)
    parser.add_argument('--module-transport', type=Path)
    parser.add_argument('--source-repository', type=Path)
    parser.add_argument('--no-build', action='store_true')
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    if not args.no_build:
        go_locks.verify_locks(ROOT)
        build_go_programs(args)
        curl_inputs, shell_inputs = prepare_build_inputs(args.output_dir, args.curl_input_dir)
        subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '--build-context',
                        f'curl-inputs={curl_inputs.resolve()}', '--build-context', f'shell-inputs={shell_inputs.resolve()}',
                        '--file', DOCKERFILE, '--tag', IMAGE, '.'],
                       cwd=ROOT, check=True)
    result = receipt(args.output_dir)
    print(json.dumps({'profile': PROFILE, 'image_id': result['image_id'], 'config_digest': result['config_digest']}))


if __name__ == '__main__':
    main()
