"""Prepare fixed, signed Wolfi inputs and materialize a verified single-layer apko OCI rootfs.

This is an isolated build-time helper. No registry publication or runtime APK installation.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen
import zlib

BASE = 'https://packages.wolfi.dev/os'
INPUTS = Path('/wolfi-inputs')
KEY_NAME = 'wolfi-signing.rsa.pub'
KEY_SHA = 'f0031424cf46f7db780ce63a45f0fd6aa6f85f601e6bb3b7a91fe3d4d5b7d2cc'
APKO_URL = ('https://github.com/chainguard-dev/apko/releases/download/v1.5.26/'
            'apko_1.5.26_linux_amd64.tar.gz')
APKO_SHA = 'c5720c5914f6c671a6d5c22ffdad50774eb194cc59bb01a2f41e215cd9e76af1'
APKO_SIZE = 22728590
APKO_RECEIPT = Path(__file__).with_name('apko-source-tool-signature.json')
APKO_RECEIPT_SHA = '043839339e36dc2ac0c7116d5e15c14e320ace048de52de50aad14cc308f99dc'
APKO_SOURCE_ARCHIVE = 'apko-source-tool.tar.gz'
LOCK = Path(__file__).with_name('wolfi-packages.lock.json')
INDEX_FIELDS = ('P', 'V', 'A', 'C', 'o', 'L', 'c', 'S', 'I')
LOCK_FIELDS = (*INDEX_FIELDS, 'apk_sha256')
INSTALLED_FIELDS = ('P', 'V', 'A', 'C', 'o')
SHA256 = re.compile(r'^[0-9a-f]{64}$')
TOKEN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+~-]*$')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact_lock(path=LOCK):
    rows = json.loads(path.read_bytes())
    require(isinstance(rows, list) and len(rows) == 29, 'Expected exactly 29 frozen packages')
    result = {}
    for row in rows:
        require(set(row) == set(LOCK_FIELDS) and row['A'] == 'x86_64', 'Malformed package lock')
        require(TOKEN.fullmatch(row['P']) and TOKEN.fullmatch(row['V']), 'Invalid package identity')
        require(row['P'] not in result and row['C'].startswith('Q1'), 'Duplicate/invalid package lock')
        require(len(base64.b64decode(row['C'][2:], validate=True)) == 20, 'Invalid control checksum')
        require(SHA256.fullmatch(row['apk_sha256']), 'Full APK SHA256 is not frozen')
        require(0 < int(row['S']) <= 32 * 1024 * 1024 and int(row['I']) > 0, 'Invalid package size')
        result[row['P']] = row
    require(sum(int(row['S']) for row in rows) == 9598671, 'Frozen package byte count changed')
    return result


def using_snapshot():
    return INPUTS.is_dir() and any(INPUTS.iterdir())


def obtain(url, limit, expected_size=None, expected_sha=None):
    if using_snapshot():
        # A supplied snapshot must be complete. Never mix it with live downloads.
        path = INPUTS / url.rsplit('/', 1)[-1]
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= limit,
                f'Missing or invalid Wolfi build input: {path.name}')
        data = path.read_bytes()
    else:
        request = Request(url, headers={'User-Agent': 'DeepResearch fixed build inputs', 'Accept-Encoding': 'identity'})
        # urllib wraps resets while connecting, but a reset during read
        # propagates directly. Discard partial bytes and repeat only this GET.
        for attempt in range(3):
            try:
                with urlopen(request, timeout=60) as response:
                    require(response.status == 200 and response.geturl().startswith('https://'), 'Input not obtained over HTTPS')
                    claimed = response.headers.get('Content-Length')
                    if claimed:
                        require(int(claimed) <= limit, 'Input exceeds limit')
                    data = response.read(limit + 1)
                break
            except (ConnectionResetError, URLError) as exc:
                cause = exc.reason if isinstance(exc, URLError) else exc
                if attempt == 2 or not isinstance(cause, ConnectionResetError):
                    raise
                time.sleep(2 ** attempt)
    require(len(data) <= limit, 'Input exceeds limit')
    if expected_size is not None:
        require(len(data) == expected_size, 'Fixed input size mismatch')
    if expected_sha is not None:
        require(digest(data) == expected_sha, 'Fixed input hash mismatch')
    return data


def gzip_members(data, count, expanded_limit):
    parts = []
    counts = (count,) if isinstance(count, int) else count
    todo = data
    while todo:
        require(len(parts) < max(counts), 'Unexpected gzip member')
        decompressor = zlib.decompressobj(31)
        unpacked = decompressor.decompress(todo, expanded_limit + 1)
        require(decompressor.eof and len(unpacked) <= expanded_limit,
                'Incomplete/oversized gzip member')
        size = len(todo) - len(decompressor.unused_data)
        require(size > 0, 'Invalid gzip member')
        parts.append((todo[:size], unpacked))
        todo = decompressor.unused_data
    require(len(parts) in counts, 'Missing gzip member')
    return parts


def get_tar_file(data, name):
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        hits = [m for m in archive.getmembers() if m.name.removeprefix('./') == name]
        require(len(hits) == 1 and hits[0].isfile(), 'Missing/duplicate archive member')
        return archive.extractfile(hits[0]).read()


def verify_signature(signature_tar, body, key):
    signature = get_tar_file(signature_tar, '.SIGN.RSA256.' + KEY_NAME)
    with tempfile.TemporaryDirectory(prefix='dr-wolfi-verify-') as directory:
        signature_path = Path(directory) / 'signature'
        body_path = Path(directory) / 'body'
        signature_path.write_bytes(signature)
        body_path.write_bytes(body)
        done = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', str(key),
                               '-signature', str(signature_path), str(body_path)],
                              capture_output=True, timeout=30)
        require(done.returncode == 0, 'Official Wolfi RSA256 signature not verified')


def records(data, *, installed=False):
    result = []
    for block in data.decode('utf-8', errors='strict').split('\n\n'):
        if not block.strip():
            continue
        row = {}
        for line in block.splitlines():
            if not line:
                continue
            require(len(line) >= 2 and line[1] == ':', 'Malformed APK database/index record')
            key = line[0]
            if installed and key not in INSTALLED_FIELDS:
                continue
            # APK DB file rows repeat, but package identity fields may not.
            require(key not in row, 'Duplicate APK package field')
            row[key] = line[2:]
        result.append(row)
    return result


def verify_index(data, key, lock):
    parts = gzip_members(data, 2, 192 * 1024 * 1024)
    verify_signature(parts[0][1], parts[1][0], key)
    rows = records(get_tar_file(parts[1][1], 'APKINDEX'))
    matches = {}
    for row in rows:
        name = row.get('P')
        if name not in lock or row.get('V') != lock[name]['V']:
            continue
        require(name not in matches and all(row.get(k) == lock[name][k] for k in INDEX_FIELDS),
                'Signed index differs from frozen package identity')
        matches[name] = row
    require(set(matches) == set(lock), 'Signed index does not contain every exact frozen package')
    return matches


def verify_apk(data, key, row):
    require(len(data) == int(row['S']) and digest(data) == row['apk_sha256'],
            'APK full compressed size/SHA256 mismatch')
    parts = gzip_members(data, (2, 3), 64 * 1024 * 1024)
    if len(parts) == 3:
        signature, control, payload = parts
        verify_signature(signature[1], control[0], key)
        signature_mode = 'RSA256 package and index'
    else:
        # Actual official Wolfi artifacts can contain only control/data members.
        # The independently verified RSA256 index binds the compressed control,
        # which commits to SHA256(payload), and the full byte SHA256 is pinned.
        # No standalone signature is invented or skipped when present.
        control, payload = parts
        signature_mode = 'RSA256 index plus pinned full APK'
    control_c = 'Q1' + base64.b64encode(hashlib.sha1(control[0], usedforsecurity=False).digest()).decode()
    require(control_c == row['C'], 'APK compressed control differs from signed index')
    info = {}
    wanted = {'pkgname': 'P', 'pkgver': 'V', 'arch': 'A', 'origin': 'o',
              'license': 'L', 'commit': 'c', 'size': 'I'}
    for line in get_tar_file(control[1], '.PKGINFO').decode().splitlines():
        if ' = ' not in line:
            continue
        k, value = line.split(' = ', 1)
        if k in wanted or k == 'datahash':
            require(k not in info, 'Duplicate APK scalar identity')
            info[k] = value
    require(all(info.get(k) == row[v] for k, v in wanted.items()), 'APK control identity differs from lock')
    require(info.get('datahash') == digest(payload[0]), 'APK signed payload SHA256 mismatch')
    return {'package': row['P'], 'version': row['V'], 'bytes': len(data),
            'apk_sha256': digest(data), 'control': control_c,
            'payload_sha256': info['datahash'], 'actual_gzip_members': len(parts),
            'signature_mode': signature_mode}


def verify_installed(data, lock):
    rows = records(data, installed=True)
    actual = {}
    for row in rows:
        name = row.get('P')
        require(name in lock and name not in actual, 'Unexpected or duplicate installed APK')
        require(all(row.get(k) == lock[name][k] for k in INSTALLED_FIELDS),
                'Installed APK identity differs from frozen signed lock')
        actual[name] = row
    require(set(actual) == set(lock), 'Installed APK database is incomplete')
    return actual


def verify_runtime_keyring_paths(all_paths, regular_files):
    root = b'/etc/apk/keys'
    key_path = root + b'/' + KEY_NAME.encode('ascii')
    expected_paths = [root, key_path]
    require(isinstance(all_paths, bytes) and all_paths.endswith(b'\0')
            and sorted(all_paths[:-1].split(b'\0')) == sorted(expected_paths),
            'Actual Wolfi rootfs contains unexpected signing-key entries')
    require(regular_files == key_path + b'\0',
            'Actual Wolfi rootfs signing key is not the exact regular file')


def verify_runtime_repository(repository, key):
    """The runtime records the official source, never a builder-local repository."""
    require(isinstance(repository, bytes) and repository == (BASE + '\n').encode('ascii'),
            'Actual Wolfi runtime repository differs from the single official repository')
    require(isinstance(key, bytes) and digest(key) == KEY_SHA,
            'Actual Wolfi runtime signing key differs from the fixed official key')
    return {'runtime_repositories_sha256': digest(repository), 'runtime_signing_key_sha256': digest(key)}


def verify_package_scan(scan, lock):
    """Independent current-image scope check; caller retains original full raw finding/secret gate."""
    require(scan.get('Metadata', {}).get('OS', {}).get('Family') == 'wolfi',
            'Actual image scan OS family is not Wolfi')
    results = [r for r in scan.get('Results', []) if
               r.get('Class') == 'os-pkgs' and r.get('Type') == 'wolfi']
    require(len(results) == 1, 'Expected exactly one actual Wolfi OS scan')
    seen = {}
    for item in results[0].get('Packages', []):
        name = item.get('Name')
        version = ((str(item['Epoch']) + ':') if item.get('Epoch') else '') + item['Version']
        if item.get('Release'):
            version += '-' + item['Release']
        require(name in lock and name not in seen and version == lock[name]['V'],
                'Scanned package inventory differs from exact frozen package set')
        seen[name] = version
    require(set(seen) == set(lock), 'Full Wolfi package scanner inventory is incomplete')
    return seen


def verify_apko_receipt(path=APKO_RECEIPT):
    require(path.is_file() and not path.is_symlink(), 'Exact official APKO signature receipt missing')
    raw = path.read_bytes()
    require(0 < len(raw) <= 4096 and digest(raw) == APKO_RECEIPT_SHA,
            'Exact official APKO signed source-tool receipt differs')
    result = json.loads(raw)
    require(result.get('schema') == 'deepresearch-official-apko-source-tool-signature-v1'
            and result.get('version') == 'v1.5.26' and result.get('release_id') == 494763200
            and result.get('archive') == 'apko_1.5.26_linux_amd64.tar.gz'
            and result.get('archive_bytes') == APKO_SIZE and result.get('archive_sha256') == APKO_SHA
            and result.get('certificate_sha256') == 'a43c4910aa71c87ae93122c9b79179d51b74f52f3c06beb6235bb7846d5e1c91'
            and result.get('signature_sha256') == '901175b914e42bdf011a146f02bb4f056f81856e972d19b27a4fc892d7dac386'
            and result.get('leaf_certificate_sha256') == '07e4c616650e25c89baad0a5ced71ec11cd09483529786d41f9d1334bd86434f'
            and result.get('verified_certificate_identity') == 'https://github.com/chainguard-dev/apko/.github/workflows/release.yaml@refs/heads/main'
            and result.get('verified_certificate_oidc_issuer') == 'https://token.actions.githubusercontent.com'
            and result.get('cosign_version') == 'v3.1.7'
            and result.get('cosign_installer_commit') == '881c63bd87e38389154debd8331404ce7ca8a3ab'
            and result.get('cosign_bytes') == 147611357
            and result.get('cosign_sha256') == '51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe'
            and result.get('control_commit') == '603d323ae4af38df908b790d7f56d193eecd1131'
            and result.get('run_id') == '51824850287'
            and result.get('verified_signature_and_transparency_threshold_1') is True
            and result.get('all_exact_objects_before_and_after_verified') is True
            and result.get('apko_extracted_or_executed') is False and result.get('runtime_built') is False
            and result.get('release_approval') is False,
            'Exact verified official APKO source-tool identity is incomplete')
    return digest(raw)


def apko_binary(archive_bytes):
    require(len(archive_bytes) == APKO_SIZE and digest(archive_bytes) == APKO_SHA,
            'Official signed APKO archive identity differs')
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode='r:gz') as archive:
        hits = [m for m in archive if PurePosixPath(m.name).name == 'apko' and m.isfile()]
        require(len(hits) == 1 and 0 < hits[0].size < 100 * 1024 * 1024
                and not PurePosixPath(hits[0].name).is_absolute()
                and '..' not in PurePosixPath(hits[0].name).parts, 'Unexpected fixed official APKO archive member')
        binary = archive.extractfile(hits[0]).read()
        require(len(binary) == hits[0].size, 'Fixed official APKO executable is truncated')
        return binary


def verify_apko_executable(work=Path('/work')):
    receipt = verify_apko_receipt(work / APKO_RECEIPT.name)
    source = work / APKO_SOURCE_ARCHIVE
    require(source.is_file() and not source.is_symlink() and source.stat().st_size == APKO_SIZE,
            'Fixed verified APKO source-tool archive missing from builder')
    binary = apko_binary(source.read_bytes())
    executable = work / 'apko'
    require(executable.is_file() and not executable.is_symlink()
            and executable.stat().st_size == len(binary)
            and digest(executable.read_bytes()) == digest(binary),
            'APKO executable differs from original verified signed archive')
    return {'apko_signature_receipt_sha256':receipt,'apko_archive_sha256':APKO_SHA,
            'apko_archive_bytes':APKO_SIZE,'apko_binary_sha256':digest(binary),
            'apko_binary_bytes':len(binary)}


def fetch(work=Path('/work')):
    verify_apko_receipt(work / APKO_RECEIPT.name)
    lock = exact_lock(work / LOCK.name)
    repo = work / 'wolfi-snapshot' / 'x86_64'
    repo.mkdir(parents=True, exist_ok=False)
    key = work / KEY_NAME
    key.write_bytes(obtain(BASE + '/' + KEY_NAME, 16384, expected_sha=KEY_SHA))
    index = obtain(BASE + '/x86_64/APKINDEX.tar.gz', 32 * 1024 * 1024)
    verify_index(index, key, lock)
    (repo / 'APKINDEX.tar.gz').write_bytes(index)
    receipts = []
    for name, row in sorted(lock.items()):
        filename = name + '-' + row['V'] + '.apk'
        data = obtain(BASE + '/x86_64/' + filename, int(row['S']), expected_size=int(row['S']),
                      expected_sha=row['apk_sha256'])
        receipts.append(verify_apk(data, key, row))
        (repo / filename).write_bytes(data)
    apko = obtain(APKO_URL, APKO_SIZE, expected_size=APKO_SIZE, expected_sha=APKO_SHA)
    binary = apko_binary(apko)
    (work / APKO_SOURCE_ARCHIVE).write_bytes(apko)
    (work / 'apko').write_bytes(binary)
    (work / 'apko').chmod(0o755)
    tool_identity = verify_apko_executable(work)
    # Build evidence remains in the builder, not copied into the runtime as mutable index metadata.
    (work / 'fetch-receipt.json').write_text(json.dumps({
        'signed_index_sha256': digest(index), 'fixed_key_sha256': KEY_SHA,
        **tool_identity, 'packages': receipts,
    }, sort_keys=True) + '\n', encoding='utf-8')


def descriptor(layout, desc):
    algo, content = desc['digest'].split(':', 1)
    require(algo == 'sha256' and SHA256.fullmatch(content), 'Invalid OCI descriptor')
    path = layout / 'blobs' / 'sha256' / content
    require(path.is_file() and path.stat().st_size == desc['size'], 'OCI descriptor file missing or wrong size')
    with path.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == content, 'OCI descriptor digest mismatch')
    return path


def normalized(name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and '..' not in path.parts, 'Invalid OCI member path')
    return path


# These exact APKO v1.5.26 initialization templates were confirmed by a
# separate real standard-build diagnostic. The OCI runtime supplies /dev.
APKO_RUNTIME_DEVICE_TEMPLATES = {
    PurePosixPath('dev/console'): (0o620, 5, 1),
    PurePosixPath('dev/null'): (0o666, 1, 3),
    PurePosixPath('dev/random'): (0o666, 1, 8),
    PurePosixPath('dev/urandom'): (0o666, 1, 9),
    PurePosixPath('dev/zero'): (0o666, 1, 5),
}


def exact_apko_runtime_template(member, path):
    expected = APKO_RUNTIME_DEVICE_TEMPLATES.get(path)
    return (expected is not None and member.type == tarfile.CHRTYPE
            and member.name in (path.as_posix(), './' + path.as_posix())
            and member.uid == member.gid == member.size == 0 and member.linkname == ''
            and (member.mode, member.devmajor, member.devminor) == expected)


def safe_rootfs(archive, out, *, apko_runtime_device_templates=False):
    members = archive.getmembers()
    paths = {}
    omitted = set()
    for member in members:
        path = normalized(member.name)
        require(path not in paths and not any(part.startswith('.wh.') for part in path.parts),
                'Duplicate/whiteout in fresh rootfs')
        require(set(member.pax_headers) <= {'path', 'linkpath', 'size', 'mtime', 'uid',
                                           'gid', 'uname', 'gname', 'atime', 'ctime'},
                'OCI layer has metadata not faithfully materialized by this helper')
        if not (member.isdir() or member.isfile() or member.issym() or member.islnk()):
            require(apko_runtime_device_templates is True and exact_apko_runtime_template(member, path),
                    'Unexpected non-file OCI member')
            omitted.add(path)
        if member.islnk():
            normalized(member.linkname)
        if member.issym():
            # Absolute symlinks are normal runtime-root links. Never extract a child through any link.
            target = PurePosixPath(member.linkname)
            parts = [] if target.is_absolute() else list(path.parent.parts)
            for part in target.parts:
                if part in ('/', '.', ''):
                    continue
                if part == '..':
                    require(bool(parts), 'OCI symbolic link escapes root')
                    parts.pop()
                else:
                    parts.append(part)
        paths[path] = member
    if apko_runtime_device_templates:
        require(omitted == set(APKO_RUNTIME_DEVICE_TEMPLATES)
                and PurePosixPath('dev') in paths and paths[PurePosixPath('dev')].isdir(),
                'Actual APKO runtime device template set or /dev directory differs')
    for path, member in paths.items():
        require(all(parent not in paths or paths[parent].isdir() for parent in path.parents),
                'OCI member has non-directory parent')
        if member.islnk():
            linked = paths.get(normalized(member.linkname))
            require(linked is not None and linked.isfile(), 'OCI hardlink target is not a regular member')
    out.mkdir(parents=True, exist_ok=False)
    # The source is the validated signed-input apko-generated fresh layer. Preserve numeric owner,
    # metadata, mode and absolute runtime-root links, without permitting writes through links.
    allowed = [member for member in members if normalized(member.name) not in omitted]
    archive.extractall(path=out, members=allowed, numeric_owner=True, filter='fully_trusted')
    # Verify that the five templates were not materialized. This is not a
    # request to create devices inside the builder or to mount host /dev.
    for path in omitted:
        candidate = out.joinpath(*path.parts)
        require(not candidate.exists() and not candidate.is_symlink(),
                'An APKO runtime device template was materialized unexpectedly')
    return sorted(path.as_posix() for path in omitted)


def verify_required_busybox(actual):
    applets = set(actual('/usr/bin/busybox', '--list').decode().splitlines())
    required = {'sh', 'cat', 'sha256sum', 'mktemp', 'rm', 'chmod', 'mv', 'ln', 'find', 'id'}
    require(required <= applets, 'Required BusyBox applet missing: ' + ','.join(sorted(required - applets)))
    require('wget' not in applets, 'Actual pinned BusyBox unexpectedly supplies wget')
    # Verify the exact read-only find grammar used by the final Web source/dist checker.
    executable = '/usr/bin/busybox'
    require(actual(executable, 'find', executable, '-type', 'f', '-print0') ==
            (executable + '\0').encode(), 'Required BusyBox find ordinary-file contract failed')
    require(actual(executable, 'find', executable, '!', '-type', 'f', '!', '-type', 'd', '-print0') == b'',
            'Required BusyBox find special-file contract failed')


def materialize(work=Path('/work'), root=Path('/out/rootfs')):
    import gzip

    lock = exact_lock(work / LOCK.name)
    layout = work / 'oci'
    index = json.loads((layout / 'index.json').read_bytes())
    manifests = index['manifests']
    require(len(manifests) == 1, 'Web base must contain exactly one image manifest')
    manifest = json.loads(descriptor(layout, manifests[0]).read_bytes())
    config = json.loads(descriptor(layout, manifest['config']).read_bytes())
    require(config.get('os') == 'linux' and config.get('architecture') == 'amd64',
            'Incorrect OCI platform')
    layers = manifest['layers']
    diff_ids = config['rootfs']['diff_ids']
    require(len(layers) == len(diff_ids) == 1 and layers[0]['mediaType'] in {
        'application/vnd.oci.image.layer.v1.tar+gzip',
        'application/vnd.docker.image.rootfs.diff.tar.gzip',
    }, 'Unexpected fresh rootfs layering')
    layer = descriptor(layout, layers[0])
    with gzip.open(layer, 'rb') as stream:
        require('sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest() == diff_ids[0],
                'Uncompressed OCI layer differs from config')
    with tarfile.open(layer, 'r:gz') as archive:
        omitted = safe_rootfs(archive, root, apko_runtime_device_templates=True)
    print(json.dumps({'apko_runtime_device_templates_not_materialized': omitted,
                      'actual_runtime_device_supply_checked_at_container_acceptance': False}))

    def actual(*args):
        return subprocess.check_output(['chroot', str(root), *args], stderr=subprocess.STDOUT, timeout=30)

    # Read only the new isolated rootfs, not any host package DB.
    db = actual('/usr/bin/busybox', 'cat', '/lib/apk/db/installed')
    verify_installed(db, lock)
    verify_required_busybox(actual)
    verify_runtime_keyring_paths(actual('/usr/bin/busybox', 'find', '/etc/apk/keys', '-print0'),
                                 actual('/usr/bin/busybox', 'find', '/etc/apk/keys', '-type', 'f', '-print0'))
    verify_runtime_repository(actual('/usr/bin/busybox', 'cat', '/etc/apk/repositories'),
                              actual('/usr/bin/busybox', 'cat', '/etc/apk/keys/' + KEY_NAME))
    # Only fill actually compiled BusyBox links. The separate project probe checks real HTTP.
    # The OCI host supplies /dev at runtime; never redirect to an absent image-local /dev/null.
    actual('/usr/bin/busybox', 'sh', '-ec',
           'for applet in sh cat sha256sum; do '
           'if ! command -v "$applet"; then '
           '/usr/bin/busybox ln -s /usr/bin/busybox "/usr/bin/$applet"; fi; done; '
           'test -x /bin/sh; command -v cat; command -v sha256sum')
    os_release = dict(line.split('=', 1) for line in actual('/usr/bin/busybox', 'cat',
                      '/etc/os-release').decode().splitlines() if '=' in line and not line.startswith('#'))
    require(os_release.get('ID', '').strip('\"') == 'wolfi',
            'Actual packaged OS identity is not Wolfi')
    require(actual('/usr/bin/busybox', 'id', '-u', 'nginx').strip() == b'65532' and
            actual('/usr/bin/busybox', 'id', '-g', 'nginx').strip() == b'65532',
            'Actual nginx account differs from reviewed package recipe')
    actual('/usr/bin/nginx', '-v')
    actual('/usr/bin/envsubst', '--version')
    require(all(not (root / path).exists() and not (root / path).is_symlink()
                for path in APKO_RUNTIME_DEVICE_TEMPLATES), 'An image-local runtime device path was created')
    # Subsequent candidate acceptance compares final actual image DB, SBOM, ABI, fresh raw scan and
    # real runtime behavior. This stage is not a substitute for any of those gates.


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=('fetch', 'verify-apko', 'materialize'))
    args = parser.parse_args()
    {'fetch': fetch, 'verify-apko': verify_apko_executable, 'materialize': materialize}[args.step]()
