"""Build the fixed Milvus inputs used by the Noble runtime recipe."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LEGACY_RECIPE_SHA256 = '5f2f080c248e2fdb14c0e5da5ec8662376d87d2b25c407c9260643284d2e62bb'
SOURCE_LOCK = ROOT / 'deployment/vendors/milvus/source.lock.json'
NATIVE_LOCK = ROOT / 'deployment/vendors/milvus/runtime-20261205/source.lock.json'
NATIVE_RECIPE = ROOT / 'deployment/docker/Dockerfile.milvus-native-20261205'
NATIVE_IMAGE = 'deepresearch-milvus-native:20261205'
SOURCE_ARCHIVE = 'source.tar.gz'
VERSION = '2.1.27+dfsg2-3ubuntu1.2'
ENCODED_VERSION = VERSION.replace('+', '%2B')
SNAPSHOTS = (
    ('20261201T000000Z', VERSION), ('20261120T000000Z', VERSION),
    ('20261122T000000Z', ENCODED_VERSION), ('20261123T000000Z', ENCODED_VERSION),
)
# Ubuntu Archive Automatic Signing Key (2018) verifies both pocket indexes for this snapshot.
PACKAGES = {
    'libsasl2-2': '391cb48d7e601d5bb590da8d426750acf6c987241ba280a36227873b94f20cee',
    'libsasl2-dev': '7776a9f3cf10387a6f0d00a6f500fb2df2f5fb1a0701b8cfd4e8e16f0b25c616',
    'libsasl2-modules-db': '0e222c26d70c2cfd132c8de035bcf9673067b6cbfea0a7421dced7b6256ae774',
}
LEGACY_APT = 'make libsasl2-dev=2.1.27+dfsg2-3ubuntu1.2 libzstd-dev'
LEGACY_PERL = 'perl-base=5.34.0-3ubuntu1.10'
JAMMY_PERL = 'perl-base=5.34.0-3ubuntu1.13'
LEGACY_CURL = 'curl=7.81.0-1ubuntu1.30 libcurl4=7.81.0-1ubuntu1.30'
# USN-9929-1 superseded the prior Jammy pair. Exact Ubuntu-signed inputs:
# deployment/vendors/milvus/jammy-curl-20261228/source.lock.json
JAMMY_CURL_VERSION = '7.81.0-1ubuntu1.33'
JAMMY_CURL_PACKAGES = {
    'curl': 'bb238df83a7ce3a57e3754a39ec71da172e5676ec520ecfbd08d6d6fecfb8f86',
    'libcurl4': '74a259e6765be6ddf6b56b81b2850000ede99dcbae346a59ccc625d636c6edd0',
}
JAMMY_CURL_SNAPSHOT = 'https://snapshot.ubuntu.com/ubuntu/20261228T160000Z/pool/main/c/curl'
JAMMY_CURL_SECURITY = 'https://security.ubuntu.com/ubuntu/pool/main/c/curl'
LEGACY_GLIBC = 'libc-bin=2.35-0ubuntu3.18 libc6=2.35-0ubuntu3.18'
# Signed Jammy package and source indexes: deployment/vendors/milvus/jammy-glibc-20270102/source.lock.json
JAMMY_GLIBC_VERSION = '2.35-0ubuntu3.20'
JAMMY_GLIBC_ARCHIVE = 'https://archive.ubuntu.com/ubuntu/pool/main/g/glibc'
JAMMY_GLIBC_PACKAGES = {
    'libc-bin': '23019bd7851d7d9adb6811bac04cdd767325ce302364b7c71e20860bb93273de',
    'libc6': '14ab238f55befd2808dad0a9b6ac1b2de5217fcd0ec9ea437b46c78de7bcf0c5',
}
UBUNTU_PUBLISHER_ARCHIVE = 'https://launchpad.net/ubuntu/+archive/primary/+files'


def snapshot_recipe(source):
    original = (ROOT / 'deployment/docker/Dockerfile.milvus').read_bytes()
    if hashlib.sha256(original).hexdigest() != LEGACY_RECIPE_SHA256:
        raise ValueError('The frozen legacy Milvus build recipe changed')
    recipe = original.decode('utf-8')
    source_add = f"ADD --checksum=sha256:{source['sha256']} {source['url']} /source/{SOURCE_ARCHIVE}\n"
    if recipe.count(source_add) != 1:
        raise ValueError('The locked Milvus source must match the frozen recipe')
    recipe = recipe.replace(source_add, f'COPY --from=milvus-source /{SOURCE_ARCHIVE} /source/{SOURCE_ARCHIVE}\n', 1)
    sasl_stage, suffix = recipe.split('FROM build AS rdkafka-build\n', maxsplit=1)
    before, after = suffix.split('RUN apt-get ', maxsplit=1)
    if after.count(LEGACY_APT) != 1:
        raise ValueError('The exact legacy SASL package installation changed')
    if after.count(LEGACY_PERL) != 1:
        raise ValueError('The exact Jammy Perl package installation changed')
    if after.count(LEGACY_CURL) != 1:
        raise ValueError('The exact Jammy curl package installation changed')
    filenames = ' '.join(f'/{name}.deb' for name in PACKAGES)
    checksums = ' '.join(f"'{digest}  /tmp/{name}.deb'" for name, digest in PACKAGES.items())
    packages = ' '.join(f'/tmp/{name}.deb' for name in PACKAGES)
    # The signed Jammy archive superseded Perl 1.10. The Noble image copies only the Milvus payload.
    after = after.replace(LEGACY_APT, f'make libzstd-dev {packages}', 1).replace(LEGACY_PERL, JAMMY_PERL, 1)
    # Both pairs come from individually hash-checked archives, not mutable
    # APT indexes that can supersede the fixed security versions.
    curl_paths = ' '.join(f'/tmp/{name}.deb' for name in JAMMY_CURL_PACKAGES)
    after = after.replace(LEGACY_CURL, curl_paths, 1)
    # Jammy no longer indexes the exact glibc pair in this recipe.
    runtime_stage = 'FROM runtime-base AS runtime-security\nUSER root\n'
    apt_cleanup = ' && rm -rf /var/lib/apt/lists/*\nFROM runtime-security AS runtime-package\n'
    if after.count(runtime_stage) != 1 or after.count(LEGACY_GLIBC) != 1 or after.count(apt_cleanup) != 1:
        raise ValueError('The exact Jammy glibc installation changed')
    runtime_packages = JAMMY_GLIBC_PACKAGES | JAMMY_CURL_PACKAGES
    runtime_archives = ' '.join(f'/{name}.deb' for name in runtime_packages)
    runtime_checksums = ' '.join(f"'{digest}  /tmp/{name}.deb'" for name, digest in runtime_packages.items())
    glibc_paths = ' '.join(f'/tmp/{name}.deb' for name in JAMMY_GLIBC_PACKAGES)
    paths = ' '.join(f'/tmp/{name}.deb' for name in runtime_packages)
    after = after.replace(runtime_stage, runtime_stage
                          + f'COPY --from=milvus-legacy-packages {runtime_archives} /tmp/\n'
                          + f"RUN printf '%s\\n' {runtime_checksums} | sha256sum -c -\n", 1)
    version_format = '${Version}'
    continuation = ' ' + chr(92) + '\n'
    versions = ''.join(
        f' && test "$(dpkg-query -W -f=\'{version_format}\' {name})" = {version}' + continuation
        for packages, version in ((JAMMY_GLIBC_PACKAGES, JAMMY_GLIBC_VERSION), (JAMMY_CURL_PACKAGES, JAMMY_CURL_VERSION))
        for name in packages
    )
    after = after.replace(LEGACY_GLIBC, glibc_paths, 1).replace(
        apt_cleanup, versions + f' && rm -f {paths}' + continuation + apt_cleanup, 1,
    )
    return (sasl_stage + 'FROM build AS rdkafka-build\n' + before
            + f'COPY --from=milvus-legacy-packages {filenames} /tmp/\n'
            + f"RUN printf '%s\\n' {checksums} | sha256sum -c -\n"
            + 'RUN apt-get ' + after)


def archive_matches(archive, digest):
    with archive.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest() == digest


def prepare_source(directory, source):
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / SOURCE_ARCHIVE
    if archive.is_file() and archive_matches(archive, source['sha256']):
        return
    # Download on the host so a transport retry does not restart the BuildKit build.
    with TemporaryDirectory(dir=directory.parent) as scratch:
        pending = Path(scratch) / SOURCE_ARCHIVE
        curl = 'curl.exe' if os.name == 'nt' else 'curl'
        subprocess.run([curl, '--fail', '--proto', '=https', '--retry', '2', '--retry-all-errors',
                        '--connect-timeout', '20', '--max-time', '120', '--retry-max-time', '240',
                        '--silent', '--show-error', '--output', str(pending), source['url']], check=True)
        if not archive_matches(pending, source['sha256']):
            raise ValueError('Downloaded Milvus source SHA-256 differs from the lock')
        pending.replace(archive)


def prepare_packages(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, digest in (PACKAGES | JAMMY_GLIBC_PACKAGES | JAMMY_CURL_PACKAGES).items():
        package = directory / f'{name}.deb'
        if package.is_file() and hashlib.sha256(package.read_bytes()).hexdigest() == digest:
            continue
        pending = package.with_suffix('.download')
        curl = ['curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
                '--retry', '1', '--retry-all-errors', '--connect-timeout', '20', '--max-time', '60',
                '--silent', '--show-error', '--output', str(pending)]
        if name in JAMMY_GLIBC_PACKAGES:
            filename = f'{name}_{JAMMY_GLIBC_VERSION}_amd64.deb'
            urls = [f'{JAMMY_GLIBC_ARCHIVE}/{filename}', f'{UBUNTU_PUBLISHER_ARCHIVE}/{filename}']
        elif name in JAMMY_CURL_PACKAGES:
            filename = f'{name}_{JAMMY_CURL_VERSION}_amd64.deb'
            urls = [f'{JAMMY_CURL_SNAPSHOT}/{filename}', f'{JAMMY_CURL_SECURITY}/{filename}']
        else:
            urls = [f'{UBUNTU_PUBLISHER_ARCHIVE}/{name}_{VERSION}_amd64.deb']
            urls.extend(
                f'https://snapshot.ubuntu.com/ubuntu/{snapshot}/pool/main/c/cyrus-sasl2/{name}_{version}_amd64.deb'
                for snapshot, version in SNAPSHOTS
            )
        for url in urls:
            download = subprocess.run([*curl, url])
            if download.returncode == 0:
                break
        else:
            download.check_returncode()
        if hashlib.sha256(pending.read_bytes()).hexdigest() != digest:
            raise ValueError('Ubuntu publisher package checksum differs: ' + name)
        pending.replace(package)


def build_native(directory, source_directory):
    lock = json.loads(NATIVE_LOCK.read_bytes())
    for name, digest in lock['vendored_sha256'].items():
        if not archive_matches(NATIVE_LOCK.parent / name, digest):
            raise ValueError('Vendored Milvus compiler input differs from the lock: ' + name)
    directory.mkdir(parents=True, exist_ok=True)
    curl = 'curl.exe' if os.name == 'nt' else 'curl'
    for name, record in lock['downloads'].items():
        if Path(name).name != name or not record['url'].startswith('https://'):
            raise ValueError('Invalid Milvus native input: ' + name)
        archive = directory / name
        if archive.is_file() and archive_matches(archive, record['sha256']):
            continue
        with TemporaryDirectory(dir=directory.parent) as scratch:
            pending = Path(scratch) / name
            urls = [record['url']] * 3
            if name in {'gcc-14.4.0.tar.xz', 'gcc-14.4.0.tar.xz.sig'}:
                # Keep the original retry budget when the GCC host closes TLS early.
                urls[1] = 'https://mirrors.kernel.org/gnu/gcc/gcc-14.4.0/' + name
            for url in urls:
                result = subprocess.run([curl, '--fail', '--location', '--proto', '=https',
                                         '--proto-redir', '=https', '--continue-at', '-',
                                         '--connect-timeout', '20', '--max-time', '150',
                                         '--silent', '--show-error', '--output', str(pending), url])
                if pending.is_file() and archive_matches(pending, record['sha256']):
                    pending.replace(archive)
                    break
            else:
                result.check_returncode()
                raise ValueError('Downloaded Milvus native input SHA-256 differs: ' + name)
    subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '-f', str(NATIVE_RECIPE),
                    '--build-context', f'milvus-source={source_directory}',
                    '--build-context', f'milvus-native-inputs={directory}',
                    '-t', NATIVE_IMAGE, '.'], cwd=ROOT, check=True)


def main(*, native_only=False, native_archive_sha256=None):
    source = json.loads(SOURCE_LOCK.read_bytes())['source']['source.json']
    output = ROOT / '.cache/eval/milvus-legacy-snapshot/Dockerfile'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(snapshot_recipe(source).encode('utf-8'))
    source_directory = output.parent / 'source'
    prepare_source(source_directory, source)
    hosted_linux = (os.environ.get('GITHUB_ACTIONS') == 'true'
                    and os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
                    and os.environ.get('RUNNER_OS') == 'Linux')
    prune = [sys.executable, str(ROOT / 'scripts/ci_compose_build.py'), '--prune-only']
    if hosted_linux:
        subprocess.run(prune, cwd=ROOT, check=True)
    if native_only:
        build_native(output.parent / 'native-inputs', source_directory)
        return
    if native_archive_sha256 is not None:
        archive = ROOT / '.cache/eval/milvus-native.tar'
        if not hosted_linux or not archive_matches(archive, native_archive_sha256):
            raise ValueError('Expected the exact native archive from the current hosted CI job')
        subprocess.run(['docker', 'image', 'load', '--input', str(archive)], cwd=ROOT, check=True)
        subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', NATIVE_IMAGE], cwd=ROOT, check=True)
    packages = output.parent / 'packages'
    prepare_packages(packages)
    subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '-f', str(output),
                    '--build-context', f'milvus-source={source_directory}',
                    '--build-context', f'milvus-legacy-packages={packages}',
                    '-t', 'deepresearch-milvus-legacy:20261122', '.'], cwd=ROOT, check=True)
    if hosted_linux:
        # The tagged legacy image is the only output consumed by the Noble build.
        subprocess.run(prune, cwd=ROOT, check=True)
    if native_archive_sha256 is None:
        build_native(output.parent / 'native-inputs', source_directory)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--native-archive-sha256')
    main(**vars(parser.parse_args()))
