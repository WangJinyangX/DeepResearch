"""Build the isolated signed Wolfi Backend rootfs; no registry or runtime publication."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tarfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zlib

from frontend.docker import wolfi_build as common

LOCK = Path(__file__).with_name('wolfi-backend-packages.lock.json')
JRE_MANIFEST = Path(__file__).with_name('wolfi-backend-jre-manifest.json')
LOCK_SHA = '584b0cdff52a54acd32582e3b75c8025c8c9ee0936197fe74531314eeedc5a8e'
JRE_MANIFEST_SHA = 'c9d9a09db9ba6d81c661cd5a626717514738342bd2d9260eb2dbd8ffc1e0d0b4'
JRE_PACKAGE = 'openjdk-21-jre-headless'
JRE_COMPRESSED_BYTES = 55281495
JRE_EXPANDED_BYTES = 165176832
JRE_PATH = '/usr/lib/jvm/java-21-openjdk'
JRE_VERSION = '21.0.13.1-r3'
JRE_TRUST_SHA = '75674fb7f341e521d793419a546e0fd847374a5da280c17ca89433f89aa3c6e8'
SOURCE_PATHS = (
    'business-backend/Dockerfile',
    'business-backend/runtime/wolfi-backend-packages.lock.json',
    'business-backend/runtime/wolfi-backend.apko.yaml',
    'business-backend/runtime/wolfi-backend-jre-manifest.json',
    'business-backend/runtime/wolfi_backend_build.py',
    'frontend/docker/wolfi_build.py',
    'frontend/docker/apko-source-tool-signature.json',
)

require = common.require


def file_sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def exact_backend_lock(path=LOCK):
    raw = path.read_bytes()
    require(common.digest(raw) == LOCK_SHA, 'Backend exact signed-input lock differs')
    data = json.loads(raw)
    require(isinstance(data, list) and len(data) == 35, 'Expected exact 35 Backend packages')
    lock = {}
    for row in data:
        require(set(row) == set(common.LOCK_FIELDS) and row['A'] == 'x86_64',
                'Malformed Backend package lock identity')
        name = row['P']
        require(name not in lock and common.TOKEN.fullmatch(name)
                and common.TOKEN.fullmatch(row['V']) and row['C'].startswith('Q1')
                and len(base64.b64decode(row['C'][2:], validate=True)) == 20
                and common.SHA256.fullmatch(row['apk_sha256']), 'Invalid locked Backend package identity')
        size = int(row['S'])
        require(0 < int(row['I']), 'Invalid locked Backend package installed size')
        if name == JRE_PACKAGE:
            require(size == JRE_COMPRESSED_BYTES and row['V'] == JRE_VERSION,
                    'The one separately bounded JRE package identity differs')
        else:
            require(0 < size <= 32 * 1024**2, 'Unexpected large Backend non-JRE package')
        lock[name] = row
    require(JRE_PACKAGE in lock and sum(int(row['S']) for row in lock.values()) == 76598558,
            'Backend package byte count differs')
    return lock


def download_exact_apk(path, row):
    """One normal public request; exact signed identity and byte count, no retries or fallback."""
    url = common.BASE + '/x86_64/' + path.name
    expected = int(row['S'])
    if common.using_snapshot():
        source = common.INPUTS / path.name
        require(not source.is_symlink() and source.is_file() and source.stat().st_size == expected,
                f'Missing or invalid Backend package: {path.name}')
        with source.open('rb') as stream, path.open('xb') as out:
            while block := stream.read(65536):
                out.write(block)
        # verify_backend_apk checks the whole file hash and signed control/payload next.
        return
    request = Request(url, headers={'User-Agent': 'DeepResearch fixed Backend build inputs',
                                    'Accept-Encoding': 'identity'})
    h = hashlib.sha256()
    count = 0
    partial = path.with_suffix('.partial')
    with urlopen(request, timeout=60) as response, partial.open('xb') as out:
        final = urlsplit(response.geturl())
        require(response.status == 200 and final.scheme == 'https'
                and final.hostname == 'packages.wolfi.dev', 'Unexpected official package response')
        claimed = response.headers.get('Content-Length')
        require(not claimed or int(claimed) == expected, 'Official package length changed')
        while block := response.read(65536):
            count += len(block)
            require(count <= expected, 'Official package exceeds its fixed length')
            h.update(block)
            out.write(block)
    require(count == expected and h.hexdigest() == row['apk_sha256'], f"Backend APK {path.name} differs from lock (received {count} of {expected} bytes)")
    partial.rename(path)


def streamed_members(path, *, large_jre=False):
    """Validate gzip CRC and bounded expansion without retaining a large JRE payload."""
    result = []
    total = path.stat().st_size
    with path.open('rb') as stream:
        while stream.tell() < total:
            require(len(result) < 3, 'Unexpected gzip package member')
            start = stream.tell()
            dec = zlib.decompressobj(31)
            raw_parts = []
            expanded = 0
            digest = hashlib.sha256()
            while not dec.eof:
                block = stream.read(8192)
                require(bool(block), 'Incomplete compressed package member')
                raw = dec.decompress(block)
                used = len(block)
                if dec.eof and dec.unused_data:
                    used -= len(dec.unused_data)
                    stream.seek(-len(dec.unused_data), os.SEEK_CUR)
                require(used > 0, 'Invalid compressed package boundary')
                digest.update(block[:used])
                expanded += len(raw)
                limit = JRE_EXPANDED_BYTES if large_jre else 64 * 1024**2
                require(expanded <= limit, 'Unexpected expanded package bytes')
                if raw_parts is not None:
                    if expanded <= 4 * 1024**2:
                        raw_parts.append(raw)
                    else:
                        raw_parts = None
            require(stream.tell() > start, 'Empty compressed package member')
            result.append((start, stream.tell() - start, digest.hexdigest(), expanded,
                           None if raw_parts is None else b''.join(raw_parts)))
    require(len(result) in (2, 3), 'Missing signed control or payload member')
    if large_jre:
        require(result[-1][3] == JRE_EXPANDED_BYTES, 'Exact observed JRE payload length changed')
    return result


def verify_backend_apk(path, key, row):
    require(path.stat().st_size == int(row['S']) and file_sha(path) == row['apk_sha256'],
            'Exact Backend whole APK differs')
    members = streamed_members(path, large_jre=row['P'] == JRE_PACKAGE)
    control, payload = members[-2:]
    require(control[4] is not None and control[1] <= 4 * 1024**2, 'Oversize Backend control data')
    with path.open('rb') as stream:
        stream.seek(control[0])
        compressed_control = stream.read(control[1])
    require(common.digest(compressed_control) == control[2], 'Backend compressed control changed')
    if len(members) == 3:
        require(members[0][4] is not None, 'Invalid package signature member')
        common.verify_signature(members[0][4], compressed_control, key)
    actual_c = 'Q1' + base64.b64encode(hashlib.sha1(compressed_control, usedforsecurity=False).digest()).decode()
    require(actual_c == row['C'], 'Signed index control checksum differs')
    info = {}
    wanted = {'pkgname': 'P', 'pkgver': 'V', 'arch': 'A', 'origin': 'o',
              'license': 'L', 'commit': 'c', 'size': 'I'}
    for line in common.get_tar_file(control[4], '.PKGINFO').decode().splitlines():
        if ' = ' in line:
            k, v = line.split(' = ', 1)
            if k in wanted or k == 'datahash':
                require(k not in info, 'Duplicate APK identity')
                info[k] = v
    require(all(info.get(k) == row[v] for k, v in wanted.items())
            and info.get('datahash') == payload[2], 'Backend authenticated control or payload differs')
    return {'package': row['P'], 'version': row['V'], 'apk_sha256': row['apk_sha256'],
            'payload_sha256': payload[2], 'actual_gzip_member_count': len(members)}


def fetch(work=Path('/work')):
    lock = exact_backend_lock()
    common.verify_apko_receipt(common.APKO_RECEIPT)
    repo = work / 'wolfi-snapshot' / 'x86_64'
    repo.mkdir(parents=True, exist_ok=False)
    key = work / common.KEY_NAME
    key.write_bytes(common.obtain(common.BASE + '/' + common.KEY_NAME, 16384, expected_sha=common.KEY_SHA))
    index = common.obtain(common.BASE + '/x86_64/APKINDEX.tar.gz', 32 * 1024**2)
    common.verify_index(index, key, lock)
    (repo / 'APKINDEX.tar.gz').write_bytes(index)
    results = []
    for name, row in sorted(lock.items()):
        path = repo / (name + '-' + row['V'] + '.apk')
        download_exact_apk(path, row)
        results.append(verify_backend_apk(path, key, row))
    apko = common.obtain(common.APKO_URL, common.APKO_SIZE, expected_size=common.APKO_SIZE,
                         expected_sha=common.APKO_SHA)
    binary = common.apko_binary(apko)
    (work / common.APKO_SOURCE_ARCHIVE).write_bytes(apko)
    (work / 'apko').write_bytes(binary)
    (work / 'apko').chmod(0o755)
    identity = common.verify_apko_executable(work)
    (work / 'fetch-receipt.json').write_text(json.dumps({
        'signed_index_sha256': common.digest(index), **identity, 'packages': results,
    }, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def confined_path(root, relative):
    """Resolve runtime-root absolute/relative links inside the isolated root, never host links."""
    pending = list(PurePosixPath(relative).parts)
    if pending and pending[0] == '/':
        pending.pop(0)
    parts = []
    links = 0
    while pending:
        entry = pending.pop(0)
        if entry in ('', '.'):
            continue
        if entry == '..':
            require(bool(parts), 'Runtime path escapes the isolated root')
            parts.pop()
            continue
        path = root.joinpath(*parts, entry)
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            links += 1
            require(links <= 40, 'Too many runtime-root links')
            target = PurePosixPath(os.readlink(path))
            if target.is_absolute():
                parts.clear()
            pending = [p for p in target.parts if p != '/'] + pending
        else:
            require(not pending or stat.S_ISDIR(mode), 'Non-directory runtime path component')
            parts.append(entry)
    return root.joinpath(*parts)


def regular_bytes(root, relative, limit):
    path = confined_path(root, relative)
    require(path.is_file() and path.stat().st_size <= limit, 'Missing or oversized runtime identity file')
    return path.read_bytes()


def exact_jre_manifest(path=JRE_MANIFEST):
    raw = path.read_bytes()
    require(common.digest(raw) == JRE_MANIFEST_SHA, 'Backend JRE expected signed-package manifest differs')
    return json.loads(raw)


def jre_tree(root):
    require(root.is_dir() and not root.is_symlink(), 'Actual JRE path is not a regular directory')
    result = {}
    for current, dirs, files in os.walk(root, followlinks=False):
        for name in list(dirs) + files:
            path = Path(current) / name
            mode = path.lstat().st_mode
            relative = path.relative_to(root).as_posix()
            if stat.S_ISLNK(mode):
                result[relative] = {'type': 'symlink', 'mode': stat.S_IMODE(mode), 'target': os.readlink(path)}
                if name in dirs:
                    dirs.remove(name)
            elif stat.S_ISREG(mode):
                result[relative] = {'type': 'file', 'bytes': path.stat().st_size,
                                    'mode': stat.S_IMODE(mode), 'sha256': file_sha(path)}
            elif not stat.S_ISDIR(mode):
                raise ValueError('Unexpected JRE file type')
    return result


def verify_rootfs(root, lock):
    db = regular_bytes(root, '/lib/apk/db/installed', 16 * 1024**2)
    common.verify_installed(db, lock)
    os_release = regular_bytes(root, '/etc/os-release', 16384)
    fields = dict(item.split('=', 1) for item in os_release.decode().splitlines()
                  if '=' in item and not item.startswith('#'))
    require(fields.get('ID', '').strip('"') == 'wolfi', 'Actual Backend packaged OS differs')
    repository = root / 'etc/apk/repositories'
    require(confined_path(root, '/etc/apk/repositories') == repository and repository.is_file(),
            'Runtime repository is not an exact ordinary file')
    ring = root / 'etc/apk/keys'
    require(confined_path(root, '/etc/apk/keys') == ring and ring.is_dir()
            and sorted(p.name for p in ring.iterdir()) == [common.KEY_NAME],
            'Unexpected Backend runtime keyring entries')
    key = ring / common.KEY_NAME
    require(key.is_file() and not key.is_symlink() and key.stat().st_size <= 16384,
            'Runtime key is not the exact ordinary file')
    repo = common.verify_runtime_repository(repository.read_bytes(), key.read_bytes())
    java = confined_path(root, '/usr/bin/java')
    jre_dir = confined_path(root, JRE_PATH)
    manifest = exact_jre_manifest()
    require(java == jre_dir / 'bin/java' and jre_tree(jre_dir) == manifest['entries'],
            'Actual complete Backend JRE differs from authenticated package contents')
    trust = confined_path(root, '/etc/ssl/certs/java/cacerts')
    require(trust.is_file() and confined_path(root, JRE_PATH + '/lib/security/cacerts') == trust
            and file_sha(trust) == JRE_TRUST_SHA, 'Actual JRE CA trust bytes or link differ')
    for path in ('/bin/sh', '/usr/bin/sh', '/bin/busybox', '/usr/bin/busybox',
                 '/usr/bin/apk', '/sbin/apk', '/usr/bin/dpkg', '/usr/bin/openssl', '/usr/bin/ssl_client'):
        try:
            parent = confined_path(root, str(PurePosixPath(path).parent))
            (parent / PurePosixPath(path).name).lstat()
        except FileNotFoundError:
            continue
        raise ValueError('Unexpected shell or package-manager path in Backend rootfs')
    passwd = regular_bytes(root, '/etc/passwd', 2**20).decode()
    group = regular_bytes(root, '/etc/group', 2**20).decode()
    users = [line.split(':') for line in passwd.splitlines() if line.split(':', 1)[0] == 'nonroot']
    groups = [line.split(':') for line in group.splitlines() if line.split(':', 1)[0] == 'nonroot']
    require(len(users) == len(groups) == 1 and len(users[0]) == 7 and len(groups[0]) == 4
            and users[0][2:4] == ['65532', '65532'] and users[0][6] == '/sbin/nologin'
            and groups[0][2] == '65532', 'Actual nonroot account differs')
    return {'installed_db_sha256': common.digest(db), 'package_count': len(lock),
            'os_release_sha256': common.digest(os_release), **repo,
            'actual_jre_manifest_sha256': JRE_MANIFEST_SHA,
            'actual_jre_trust_sha256': JRE_TRUST_SHA}


def materialize(work=Path('/work'), root=Path('/out/rootfs')):
    import gzip
    lock = exact_backend_lock()
    layout = work / 'oci'
    index = json.loads((layout / 'index.json').read_bytes())
    manifests = index['manifests']
    require(len(manifests) == 1, 'Backend base must have one manifest')
    manifest = json.loads(common.descriptor(layout, manifests[0]).read_bytes())
    config = json.loads(common.descriptor(layout, manifest['config']).read_bytes())
    require(config.get('os') == 'linux' and config.get('architecture') == 'amd64', 'Wrong OCI platform')
    layers = manifest['layers']
    diff_ids = config['rootfs']['diff_ids']
    require(len(layers) == len(diff_ids) == 1 and layers[0]['mediaType'] in {
        'application/vnd.oci.image.layer.v1.tar+gzip',
        'application/vnd.docker.image.rootfs.diff.tar.gzip',
    }, 'Unexpected freshly resolved Backend layer')
    layer = common.descriptor(layout, layers[0])
    with gzip.open(layer, 'rb') as stream:
        require('sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest() == diff_ids[0],
                'Actual Backend base uncompressed layer identity differs')
    with tarfile.open(layer, 'r:gz') as archive:
        omitted = common.safe_rootfs(archive, root, apko_runtime_device_templates=True)
    require(omitted == sorted(path.as_posix() for path in common.APKO_RUNTIME_DEVICE_TEMPLATES),
            'Actual Backend APKO runtime device template set differs')
    actual = verify_rootfs(root, lock)
    # Public dependency provenance only; no scanner raw data, real user information or host path.
    (work / 'backend-base-identity.json').write_text(json.dumps({
        **actual, 'apko_base_diff_id': diff_ids[0], 'backend_apk_lock_sha256': LOCK_SHA,
        'apko_runtime_device_templates_not_materialized': omitted,
        'actual_runtime_device_supply_and_health_still_required': True,
    }, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    (work / 'backend-runtime-source-fingerprint.txt').write_text(''.join(
        file_sha(work / path) + '  ' + path + '\n' for path in SOURCE_PATHS
    ), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=('fetch', 'verify-apko', 'materialize'))
    args = parser.parse_args()
    {'fetch': fetch, 'verify-apko': lambda: common.verify_apko_executable(Path('/work')),
     'materialize': materialize}[args.step]()
