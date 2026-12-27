"""Verify built input manifests against actual container bytes and the checkout."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import re
import tarfile
from threading import Event, Timer

ROOT = Path(__file__).resolve().parents[1]


def capture(args, *, timeout=None):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, check=False, timeout=timeout)
    if result.returncode:
        raise RuntimeError('Runtime source inspection failed; private output withheld')
    return result.stdout


def verify_web_runtime_devices(container, *, run=subprocess.run):
    """Verify the real standard runtime supplies ordinary /dev and both process streams."""
    script = (
        'set -eu; for path in /dev/null /dev/zero /dev/random /dev/urandom; '
        'do test -c "$path"; done; test -L /dev/stdout; test -L /dev/stderr; '
        "printf 'deepresearch-runtime-stdout\\n' > /dev/stdout; "
        "printf 'deepresearch-runtime-stderr\\n' > /dev/stderr"
    )
    result = run(['docker', 'exec', container, '/usr/bin/busybox', 'sh', '-ec', script],
                 cwd=ROOT, capture_output=True, timeout=30, check=False)
    if (result.returncode or result.stdout != b'deepresearch-runtime-stdout\n'
            or result.stderr != b'deepresearch-runtime-stderr\n'):
        raise ValueError('Actual Web runtime /dev defaults or process streams failed')
    # /dev/console is optional when the container has no TTY.
    return {'default_character_devices': 4, 'stdout_stderr_verified': True}


def parse_manifest(value):
    output = {}
    for line in value.decode().splitlines():
        digest, filename = line.split(maxsplit=1)
        filename = filename.lstrip('* ')
        if (not re.fullmatch(r'[0-9a-f]{64}', digest) or not filename or filename in output
                or PurePosixPath(filename).is_absolute() or '..' in PurePosixPath(filename).parts):
            raise ValueError('Invalid or duplicate build manifest path or digest')
        output[filename] = digest
    if not output:
        raise ValueError('Empty source manifest')
    return output


def copy_one_file(stream, basename, *, limit, need_bytes=False):
    content = bytearray()
    with tarfile.open(fileobj=stream, mode='r|*') as archive:
        member = archive.next()
        if (member is None or not member.isfile() or member.name.removeprefix('./') != basename
                or member.size < 0 or member.size > limit):
            raise ValueError('Unexpected runtime file archive member')
        source = archive.extractfile(member)
        hashed = hashlib.sha256()
        total = 0
        while chunk := source.read(1024 * 1024):
            total += len(chunk)
            if total > member.size:
                raise ValueError('Runtime archive member exceeds declared length')
            hashed.update(chunk)
            if need_bytes:
                content.extend(chunk)
        if total != member.size or archive.next() is not None:
            raise ValueError('Invalid single-file runtime archive')
    return bytes(content) if need_bytes else hashed.hexdigest()


BACKEND_RUNTIME_INPUTS = {
    'business-backend/Dockerfile',
    'business-backend/runtime/wolfi-backend-packages.lock.json',
    'business-backend/runtime/wolfi-backend.apko.yaml',
    'business-backend/runtime/wolfi-backend-jre-manifest.json',
    'business-backend/runtime/wolfi_backend_build.py',
    'frontend/docker/wolfi_build.py',
    'frontend/docker/apko-source-tool-signature.json',
}


def backend_file(container, path, *, limit, need_bytes=False):
    allowed = {'/app/backend-runtime-source-fingerprint.txt', '/app/app.jar', '/app/source-fingerprint.txt', '/app/runtime-probe-fingerprint.txt',
               '/app/runtime-probe/HealthProbe.class', '/app/runtime-probe/HealthProbe$Check.class'}
    if path not in allowed:
        raise ValueError('Unexpected backend runtime verification path')
    timeout = 120 if path == '/app/app.jar' else 30
    with subprocess.Popen(['docker', 'cp', container + ':' + path, '-'], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        timed_out = Event()

        def stop_copy():
            if process.poll() is None:
                timed_out.set()
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

        watchdog = Timer(timeout, stop_copy)
        watchdog.daemon = True
        watchdog.start()
        try:
            result = copy_one_file(process.stdout, PurePosixPath(path).name, limit=limit, need_bytes=need_bytes)
            # Bound trailing tar block padding; the watchdog covers blocked reads too.
            trailing = 0
            while chunk := process.stdout.read(65536):
                trailing += len(chunk)
                if trailing > 1024**2:
                    raise ValueError('Runtime file archive trailing data exceeds its bound')
            if process.wait(timeout=5):
                raise RuntimeError('Backend runtime file copy failed')
            return result
        finally:
            watchdog.cancel()
            process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            if timed_out.is_set():
                raise RuntimeError('Backend runtime file copy exceeded its whole-operation timeout')


def compare(manifest, base):
    different = []
    for name, digest in manifest.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Invalid source manifest path')
        path = base.joinpath(*relative.parts)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            different.append(name)
    return different


WEB_FIXED_BUILD_INPUTS = {'Dockerfile', '.dockerignore', 'package.json', 'package-lock.json',
                          'index.html', 'vite.config.ts', 'nginx.conf'}
WEB_BUILD_TREES = ('src', 'public', 'docker')
WEB_STATIC_ROOT = '/usr/share/nginx/html'
EXPECTED_SOURCE_ROLES = {'agent', 'worker', 'document-worker', 'backend', 'web'}


def expected_web_inputs(base):
    expected = set(WEB_FIXED_BUILD_INPUTS)
    tsconfigs = list(base.glob('tsconfig*.json'))
    if not tsconfigs:
        raise ValueError('Missing Web tsconfig build input')
    expected.update(path.name for path in tsconfigs)
    for tree in WEB_BUILD_TREES:
        directory = base / tree
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError('Missing or linked Web source input tree')
        for path in directory.rglob('*'):
            if path.is_symlink():
                raise ValueError('Unexpected linked Web source input')
            relative = path.relative_to(base)
            # Match only the explicitly excluded generated Python cache artifacts.
            # A normal source/config file inside a cache directory is unexpected,
            # rather than silently exempted from source/manifest completeness.
            bytecode = path.suffix in ('.pyc', '.pyo')
            if '__pycache__' in relative.parts[:-1]:
                if not bytecode or not path.is_file():
                    raise ValueError('Unexpected non-bytecode entry in Web Python cache')
                continue
            if path.name == '__pycache__':
                if not path.is_dir():
                    raise ValueError('Unexpected non-directory Web Python cache')
                continue
            if bytecode:
                if not path.is_file():
                    raise ValueError('Unexpected non-file Web Python bytecode')
                continue
            if path.is_file():
                expected.add(relative.as_posix())
            elif not path.is_dir():
                raise ValueError('Unexpected special Web source input')
    if any(not (base / name).is_file() or (base / name).is_symlink() for name in expected):
        raise ValueError('Missing or linked fixed Web source input')
    return expected


def verify_web_input_manifest(manifest, base):
    if set(manifest) != expected_web_inputs(base):
        raise ValueError('Web build input coverage is incomplete or unexpected')
    return compare(manifest, base)


def verify_web_static_dist(container, manifest, *, run=capture):
    targets = {}
    for name, expected_digest in manifest.items():
        path = PurePosixPath(name)
        if (path.is_absolute() or len(path.parts) < 2 or path.parts[0] != 'dist'
                or '..' in path.parts or chr(92) in name
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or not re.fullmatch(r'[0-9a-f]{64}', expected_digest)):
            raise ValueError('Invalid Web application dist manifest path or digest')
        target = WEB_STATIC_ROOT + '/' + '/'.join(path.parts[1:])
        if target in targets:
            raise ValueError('Duplicate Web application dist target')
        targets[target] = (name, expected_digest)
    if not targets:
        raise ValueError('Missing Web application dist manifest')
    # The actual official Nginx package uses /var/lib/nginx/html for its two
    # vendor pages. The app's separate /usr/share/nginx/html tree must
    # contain exactly the Vite dist files, not unmanifested additional content.
    actual = run(['docker', 'exec', container, '/usr/bin/busybox', 'find',
                  WEB_STATIC_ROOT, '-type', 'f', '-print0'], timeout=30)
    if not actual or len(actual) > 4*1024**2 or not actual.endswith(b'\0'):
        raise ValueError('Web actual dist file inventory is missing or malformed')
    actual_paths = actual[:-1].decode('utf-8', errors='strict').split('\0')
    if len(actual_paths) != len(set(actual_paths)) or set(actual_paths) != set(targets):
        raise ValueError('Actual Web dist coverage is incomplete or unexpected')
    specials = run(['docker', 'exec', container, '/usr/bin/busybox', 'find', WEB_STATIC_ROOT,
                    '!', '-type', 'f', '!', '-type', 'd', '-print0'], timeout=30)
    if specials:
        raise ValueError('Web application dist has unexpected non-regular members')
    actual_digests = {}
    names = sorted(targets)
    for start in range(0, len(names), 64):
        batch = names[start:start+64]
        response = run(['docker', 'exec', container, 'sha256sum', *batch], timeout=30)
        lines = response.decode('utf-8', errors='strict').splitlines()
        if len(lines) != len(batch):
            raise ValueError('Web dist digest output is incomplete')
        for path, line in zip(batch, lines, strict=True):
            match = re.fullmatch(r'([0-9a-f]{64}) [ *](.+)', line)
            if match is None or match[2] != path:
                raise ValueError('Web dist digest does not match its exact target')
            actual_digests[path] = match[1]
    return [name for path, (name, expected) in targets.items() if actual_digests[path] != expected]


def exact_source_roles_pass(rows):
    roles = [row.get('service') for row in rows]
    return (len(roles) == len(EXPECTED_SOURCE_ROLES) and set(roles) == EXPECTED_SOURCE_ROLES
            and all(row.get('passed') is True for row in rows))


def verify(project):
    if project not in {'deepresearch', 'dr-opt-acceptance'}:
        raise ValueError('Explicit owned deployment required')
    ids = capture(['docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + project]).decode().split()
    rows = []
    for container in ids:
        data = json.loads(capture(['docker', 'inspect', container]))[0]
        service = data['Config']['Labels'].get('com.docker.compose.service')
        if service not in {'agent', 'worker', 'document-worker', 'backend', 'web'}:
            continue
        if not data['Config']['Labels'].get('com.docker.compose.config-hash'):
            continue
        result = {'service': service, 'container_id': data['Id'], 'image_id': data['Image']}
        if service in {'agent', 'worker', 'document-worker'}:
            code = "import pathlib,json,hashlib; r=pathlib.Path('/app'); m=json.loads((r/'source-fingerprint.json').read_text()); a={k:hashlib.sha256((r/k).read_bytes()).hexdigest() for k in m}; print(json.dumps({'built':m,'actual':a,'recipe':(r/'backend/Dockerfile').exists()}))"
            manifest = json.loads(capture(['docker', 'exec', container, 'python', '-c', code]))
            if manifest['recipe'] or 'backend/Dockerfile' in manifest['built']:
                raise ValueError('Agent build recipe leaked into the runtime source fingerprint')
            result['container_files_modified'] = [name for name, digest in manifest['built'].items() if manifest['actual'][name] != digest]
            result['checkout_differences'] = compare(manifest['built'], ROOT)
            result['input_files'] = len(manifest['built'])
        elif service == 'backend':
            base = ROOT / 'business-backend'
            manifest = parse_manifest(backend_file(container, '/app/source-fingerprint.txt', limit=4*1024**2, need_bytes=True))
            expected = {'pom.xml', 'Dockerfile', 'maven-container-settings.xml', 'runtime/HealthProbe.java',
                        'runtime/HealthProbeTest.java'} | {p.relative_to(base).as_posix()
                        for p in (base / 'src/main').rglob('*') if p.is_file()}
            if set(manifest) != expected:
                raise ValueError('Backend build input coverage is incomplete or unexpected')
            result['checkout_differences'] = compare(manifest, base)
            result['input_files'] = len(manifest)
            runtime = parse_manifest(backend_file(container, '/app/backend-runtime-source-fingerprint.txt',
                                                  limit=1024**2, need_bytes=True))
            if set(runtime) != BACKEND_RUNTIME_INPUTS:
                raise ValueError('Unexpected Backend runtime build inputs')
            result['checkout_differences'].extend(compare(runtime, ROOT))
            result['runtime_input_files'] = len(runtime)
            result['jar_sha256'] = backend_file(container, '/app/app.jar', limit=512*1024**2)
            probe = parse_manifest(backend_file(container, '/app/runtime-probe-fingerprint.txt', limit=4096, need_bytes=True))
            if set(probe) != {'HealthProbe.class', 'HealthProbe$Check.class'}:
                raise ValueError('Backend health probe class coverage is incomplete or unexpected')
            result['probe_files'] = len(probe)
            result['container_files_modified'] = [name for name, digest in probe.items()
                if backend_file(container, '/app/runtime-probe/' + name, limit=1024**2) != digest]
        else:
            raw = capture(['docker', 'exec', container, 'cat', '/etc/deepresearch/source-fingerprint.txt'], timeout=30)
            if not 0 < len(raw) <= 4*1024**2:
                raise ValueError('Missing or oversized actual Web source fingerprint')
            manifest = parse_manifest(raw)
            result['checkout_differences'] = verify_web_input_manifest(manifest, ROOT / 'frontend')
            result['input_files'] = len(manifest)
            raw = capture(['docker', 'exec', container, 'cat', '/etc/deepresearch/dist-fingerprint.txt'], timeout=30)
            if not 0 < len(raw) <= 4*1024**2:
                raise ValueError('Missing or oversized actual Web dist fingerprint')
            dist = parse_manifest(raw)
            result['dist_files'] = len(dist)
            result['container_files_modified'] = verify_web_static_dist(container, dist)
            result['actual_runtime_devices'] = verify_web_runtime_devices(container)
        result['passed'] = not result['checkout_differences'] and not result.get('container_files_modified')
        rows.append(result)
    return {'project': project, 'passed': exact_source_roles_pass(rows), 'services': rows,
            'fixture_mounts': 'isolated component providers are explicit test-only mounts outside production input manifests' if project == 'dr-opt-acceptance' else None}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = verify(args.project)
    with Path(args.output).open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(report, indent=2))
    print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)
