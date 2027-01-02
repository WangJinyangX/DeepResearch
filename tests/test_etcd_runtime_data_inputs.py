"""Exercise real vendored bytes and Git's filters before the expensive image build."""
import hashlib
import json
import lzma
from pathlib import Path
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'deployment/vendors/etcd/runtime-data'


def test_verification_and_daily_etcd_use_the_same_image_and_recipe():
    daily = yaml.safe_load((ROOT / 'compose.yaml').read_bytes())['services']['etcd']
    verification = yaml.safe_load(
        (ROOT / 'deployment/compose/compose.verify.yaml').read_bytes()
    )['services']['etcd']
    for field in ('image', 'platform', 'build'):
        assert verification[field] == daily[field]


@pytest.mark.parametrize('package', ['tzdata', 'tzdata-legacy'])
def test_exact_vendored_package_matches_authenticated_index(package):
    record = json.loads((DATA / 'provenance.json').read_bytes())
    publisher = record['publisher_index']
    release = (DATA / publisher['historical_signed_release']).read_bytes()
    assert hashlib.sha256(release).hexdigest() == '9b767e97c741644356e578131b5ab0fdd3a014f039aeb3e60830b8de2b7703f7'
    index = (DATA / publisher['historical_packages_index']).read_bytes()
    digest = hashlib.sha256(index).hexdigest()
    assert [digest, str(len(index)), 'main/binary-amd64/Packages.xz'] in [
        line.split() for line in release.decode().splitlines()
    ]
    stanza, = (entry for entry in lzma.decompress(index).decode().split('\n\n')
               if entry.startswith(f'Package: {package}\n'))
    fixed = dict(line.split(': ', 1) for line in stanza.splitlines() if ': ' in line and not line.startswith(' '))
    provenance = record['packages'][package]
    assert Path(fixed['Filename']).name == provenance['file']
    raw = (DATA / provenance['file']).read_bytes()
    assert raw.startswith(b'!<arch>\n')
    assert len(raw) == int(fixed['Size']) == provenance['bytes']
    assert hashlib.sha256(raw).hexdigest() == fixed['SHA256'] == provenance['sha256']
    assert fixed['Version'] == provenance['version'] == '2026f-0+deb13u1'


@pytest.mark.parametrize('package', ['tzdata', 'tzdata-legacy'])
def test_git_stores_debian_archive_without_parent_text_normalization(package):
    path = DATA / (package + '_2026f-0+deb13u1_all.deb')
    relative = path.relative_to(ROOT).as_posix()
    attributes = subprocess.check_output(['git', 'check-attr', 'text', '--', relative], cwd=ROOT, text=True)
    assert attributes.strip().endswith(': text: unset')
    filtered = subprocess.check_output(['git', 'hash-object', '--path', relative, relative], cwd=ROOT)
    original = subprocess.check_output(['git', 'hash-object', '--no-filters', relative], cwd=ROOT)
    assert filtered == original
