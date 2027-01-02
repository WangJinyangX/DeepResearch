from copy import deepcopy
import hashlib
import json

import pytest

from scripts import check_native_jvm as native
from scripts.check_keycloak_zlib_20261113 import CVE, VERSION, full_counts, read_scan


def report():
    return {'descriptor': {'name': 'grype', 'version': '0.124.0', 'db': {'status': {'valid': True}}},
            'source': {'target': {'imageID': 'sha256:actual'}}, 'matches': [
                {'vulnerability': {'id': CVE, 'severity': 'High', 'namespace': 'redhat:distro:redhat:9'},
                 'artifact': {'name': 'zlib', 'version': VERSION, 'type': 'rpm'}}]}


def inventory(image='sha256:actual'):
    return {'descriptor': {'name': 'syft', 'version': '1.58.0'}, 'schema': {'version': '16.1.13'},
            'source': {'metadata': {'imageID': image}}}


@pytest.mark.parametrize(('section', 'old'), [('descriptor', '1.55.0'), ('schema', '16.1.11')])
def test_previous_inventory_is_not_valid_for_a_current_report(section, old):
    sbom = inventory()
    sbom[section]['version'] = old
    with pytest.raises(ValueError, match='Syft'):
        full_counts(report(), sbom)


def test_previous_scanner_is_not_valid_for_a_current_report():
    raw = report()
    raw['descriptor']['version'] = '0.121.0'
    with pytest.raises(ValueError, match='Invalid full report'):
        full_counts(raw, inventory())


def test_only_exact_source_fixed_tuple_and_unmodified_lower_counts():
    raw = report()
    raw['matches'].append({'vulnerability': {'id': 'retained-low', 'severity': 'Low'}, 'artifact': {}})
    before = deepcopy(raw)
    assert full_counts(raw, inventory()) == ({'High': 1, 'Low': 1}, 1)
    assert raw == before


@pytest.mark.parametrize(('part', 'key', 'value'), [
    ('vulnerability', 'id', 'CVE-unreviewed'), ('vulnerability', 'severity', 'Critical'),
    ('vulnerability', 'namespace', 'other'), ('artifact', 'name', 'other'),
    ('artifact', 'version', '1.2.11-40.el9'), ('artifact', 'type', 'binary')])
def test_other_blocking_tuple_is_rejected(part, key, value):
    raw = report()
    raw['matches'][0][part][key] = value
    with pytest.raises(ValueError, match='Unreviewed'):
        full_counts(raw, inventory())


def test_wrong_image_and_duplicate_or_ignored_findings_are_rejected():
    sbom = inventory()
    raw = report()
    with pytest.raises(ValueError, match='image'):
        full_counts(raw, inventory('sha256:other'))
    raw['matches'] *= 2
    with pytest.raises(ValueError, match='Expanded'):
        full_counts(raw, sbom)
    raw = report()
    raw['ignoredMatches'] = [raw['matches'][0]]
    with pytest.raises(ValueError, match='Invalid'):
        full_counts(raw, sbom)


@pytest.fixture
def scan_pair():
    image = 'sha256:' + 'a' * 64
    status = {'schemaVersion': 'v6.1.11', 'built': '2027-01-01T06:21:09Z', 'from': 'manual import', 'path': '/db'}
    sbom = dict(inventory(image), artifacts=[{'name': 'zlib'}])
    raw = report()
    raw['source']['target']['imageID'] = image
    raw['descriptor']['db']['status'] = dict(status, valid=True)
    return {'database': {'validated_status': status}}, sbom, raw


@pytest.mark.parametrize('changed', ['sbom', 'report'])
def test_blocked_full_scan_retains_the_original_pair(tmp_path, changed, scan_pair):
    summary, sbom, raw = scan_pair
    a, b = tmp_path / 'full-syft.json', tmp_path / 'full-grype.json'
    a.write_bytes(json.dumps(sbom).encode())
    b.write_bytes(json.dumps(raw).encode())
    with pytest.raises(native.NativeGateError, match='blocking'):
        native.record_scan(summary, 'full', sbom, hashlib.sha256(a.read_bytes()).hexdigest(), b.read_bytes())
    assert read_scan(a, b, summary['full']) == (sbom, raw)
    path = a if changed == 'sbom' else b
    path.write_bytes(path.read_bytes() + b' ')
    with pytest.raises(ValueError, match='receipt'):
        read_scan(a, b, summary['full'])


@pytest.mark.parametrize('field', ['schemaVersion', 'built', 'from', 'path'])
def test_same_image_cannot_use_another_database(field, scan_pair):
    summary, sbom, raw = scan_pair
    raw['matches'] = []
    digest = hashlib.sha256(json.dumps(sbom).encode()).hexdigest()
    assert native.record_scan(summary, 'native', sbom, digest, json.dumps(raw).encode()) == raw
    raw['descriptor']['db']['status'][field] = 'different'
    with pytest.raises(native.NativeGateError, match='database'):
        native.record_scan(summary, 'full', sbom, digest, json.dumps(raw).encode())
