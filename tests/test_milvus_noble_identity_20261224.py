"""Synthetic identity contracts and exact official source receipt checks, not runtime reproduction."""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path, PurePosixPath
import tarfile

import pytest

from scripts import check_milvus_noble_20261122 as noble
from scripts import milvus_noble_identity_20261224 as identity

ROOT = Path(__file__).resolve().parents[1]
KEY_FIELDS = ('VulnerabilityID', 'PkgName', 'InstalledVersion', 'Severity', 'Status', 'FixedVersion')


@pytest.fixture
def record():
    return identity.load_current_identity(ROOT)


def derive(record):
    return identity.derive_current_scope(noble.OS_FINDINGS, record,
                                         prior_recipe_sha256=noble.NOBLE_RECIPE_SHA256,
                                         prior_inventory_sha256=noble.OS_INVENTORY_SHA256)


def test_exact_current_identity_only_preserves_old_dispositions(record):
    scope = derive(record)
    assert len(noble.OS_FINDINGS) == 70 and len(scope) == 54
    assert identity.policy_map_identity(noble.OS_FINDINGS) == record['prior']['policy_map_sha256']
    original = {identity.tuple_identity(k): (k, v) for k, v in noble.OS_FINDINGS.items()}
    current = {identity.tuple_identity(k): (k, v) for k, v in scope.items()}
    assert len(set(original) & set(current)) == 50
    for digest in record['not_observed_prior_tuple_sha256']:
        assert digest in original and digest not in current
    for move in record['version_only_bindings']:
        before, disposition = original[move['previous']]
        after, same_disposition = current[move['current']]
        assert before[:2] == after[:2] and before[3:] == after[3:]
        assert (before[2], after[2]) == (identity.OLD_LIBC, identity.CURRENT_LIBC)
        assert disposition == same_disposition
    assert identity.policy_map_identity(scope) == record['current']['policy_map_sha256']
    noble.verify_exact_os_findings({'Vulnerabilities': [dict(zip(KEY_FIELDS, key, strict=True)) for key in scope]}, scope)


@pytest.mark.parametrize('mutation', ['unknown', 'old-missing-reappears', 'old-version-reappears', 'missing',
                                     'duplicate', 'severity', 'status', 'fixed-version'])
def test_current_exact_scan_metadata_has_no_fallback(record, mutation):
    scope = derive(record)
    rows = [dict(zip(KEY_FIELDS, key, strict=True)) for key in scope]
    original = {identity.tuple_identity(key): key for key in noble.OS_FINDINGS}
    if mutation == 'unknown':
        rows.append({**rows[0], 'VulnerabilityID': 'SYNTHETIC-UNREVIEWED-IDENTITY'})
    elif mutation == 'old-missing-reappears':
        rows.append(dict(zip(KEY_FIELDS, original[record['not_observed_prior_tuple_sha256'][0]], strict=True)))
    elif mutation == 'old-version-reappears':
        rows.append(dict(zip(KEY_FIELDS, original[record['version_only_bindings'][0]['previous']], strict=True)))
    elif mutation == 'missing':
        rows.pop()
    elif mutation == 'duplicate':
        rows.append(rows[0].copy())
    else:
        field = {'severity': 'Severity', 'status': 'Status', 'fixed-version': 'FixedVersion'}[mutation]
        rows[0][field] = 'SYNTHETIC-CHANGED-METADATA'
    with pytest.raises(ValueError, match='The exact Milvus Noble advisory tuples changed'):
        noble.verify_exact_os_findings({'Vulnerabilities': rows}, scope)


@pytest.mark.parametrize('mutation', ['unknown-prior', 'overlap', 'unexpected-new-identity', 'policy-value', 'new-approval'])
def test_continuation_rejects_modified_binding_or_disposition(record, mutation):
    changed = copy.deepcopy(record)
    if mutation == 'unknown-prior':
        changed['not_observed_prior_tuple_sha256'][0] = '0' * 64
    elif mutation == 'overlap':
        changed['version_only_bindings'][0]['previous'] = changed['not_observed_prior_tuple_sha256'][0]
    elif mutation == 'unexpected-new-identity':
        changed['version_only_bindings'][0]['current'] = '0' * 64
    elif mutation == 'policy-value':
        changed['current']['policy_map_sha256'] = '0' * 64
    else:
        changed['new_dispositions_approved'] = True
    with pytest.raises(ValueError):
        derive(changed)


@pytest.mark.parametrize('changed', [None, 'builder', 'recipe'])
def test_current_native_inputs_checked_before_reading_runtime(tmp_path, monkeypatch, changed):
    lock = f'{noble.NATIVE_SOURCE_DIR}/source.lock.json'
    for source in (identity.IDENTITY, identity.CURL_IDENTITY, identity.CURL_REFRESH,
                   identity.CURL_INPUTS, identity.CURL_SHELL_PATCH,
                   identity.CURL_MINIO_RECIPE, identity.CURL_MINIO_BUILDER,
                   noble.NOBLE_RECIPE, noble.NATIVE_RECIPE, lock,
                   f'{noble.NATIVE_SOURCE_DIR}/build-progress.sh', f'{noble.NATIVE_SOURCE_DIR}/stage-native.sh',
                   'deployment/docker/Dockerfile.milvus'):
        dest = tmp_path / source
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / source).read_bytes())
    monkeypatch.setattr(noble.legacy, 'ROOT', tmp_path)

    def collect(*args):
        raise FileNotFoundError('Runtime archive requested')

    monkeypatch.setattr(noble.legacy, 'collect_payload', collect)
    if changed is None:
        with pytest.raises(FileNotFoundError, match='Runtime archive requested'):
            noble.verify_current({'runtime_manifest': []}, {}, None)
        return
    if changed == 'builder':
        target = tmp_path / lock
        data = json.loads(target.read_bytes())
        data['linux_amd64_native_builder'] = 'milvusdb/milvus-env@sha256:' + '0' * 64
        target.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8', newline='\n')
    else:
        target = tmp_path / noble.NATIVE_RECIPE
        target.write_bytes(target.read_bytes() + b'\nRUN true\n')
    with pytest.raises(ValueError, match='The reviewed Noble runtime recipe or retained Milvus application build changed'):
        noble.verify_current({'runtime_manifest': []}, {}, None)


def test_identity_file_and_current_recipe_are_fixed(record, tmp_path, monkeypatch):
    assert (ROOT / noble.NOBLE_RECIPE).is_file()
    changed = tmp_path / identity.IDENTITY
    changed.parent.mkdir(parents=True)
    changed.write_bytes((ROOT / identity.IDENTITY).read_bytes() + b'\n')
    with pytest.raises(ValueError, match='continuation identity changed'):
        identity.load_current_identity(tmp_path)
    changed.write_bytes((ROOT / identity.IDENTITY).read_bytes())
    (tmp_path / identity.CURL_IDENTITY).write_bytes((ROOT / identity.CURL_IDENTITY).read_bytes())
    (tmp_path / identity.CURL_REFRESH).write_bytes((ROOT / identity.CURL_REFRESH).read_bytes())
    recipe = tmp_path / noble.NOBLE_RECIPE
    recipe.parent.mkdir(parents=True)
    recipe.write_bytes(b'changed recipe')
    monkeypatch.setattr(noble.legacy, 'ROOT', tmp_path)
    with pytest.raises(ValueError, match='The reviewed Noble runtime recipe or retained Milvus application build changed'):
        noble.verify_current({}, {}, None)


def receipt_bytes(record):
    sources = record['source_material_sha256']
    patches = record['active_glibc_patch_sha256']
    source = ''.join(f'{sources[p]}  {name}\n' for p, name in identity.SOURCE_INPUTS).encode('ascii')
    patch = ''.join(f'{patches[p]}  {PurePosixPath(p).name}\n'
                    for p in sorted(identity.GLIBC_PATCH_INPUTS, key=lambda p: PurePosixPath(p).name)).encode('ascii')
    return {'usr/share/deepresearch/milvus-glibc-source.sha256': source,
            'usr/share/deepresearch/milvus-glibc-patches.sha256': patch}


@pytest.mark.parametrize('mutation', ['none', 'missing', 'extra', 'changed', 'input-digest'])
def test_actual_committed_source_inputs_require_exact_current_receipts(record, mutation):
    entries = receipt_bytes(record)
    changed = copy.deepcopy(record)
    if mutation == 'missing':
        entries.pop('usr/share/deepresearch/milvus-glibc-source.sha256')
    elif mutation == 'extra':
        entries['usr/share/deepresearch/milvus-glibc-patches.sha256'] += b'extra\n'
    elif mutation == 'changed':
        name = 'usr/share/deepresearch/milvus-glibc-source.sha256'
        entries[name] = bytes([entries[name][0] ^ 1]) + entries[name][1:]
    elif mutation == 'input-digest':
        changed['source_material_sha256'][identity.PACKAGE_INDEX] = '0' * 64
    image = io.BytesIO()
    with tarfile.open(fileobj=image, mode='w') as archive:
        for name, body in entries.items():
            item = tarfile.TarInfo(name)
            item.size = len(body)
            archive.addfile(item, io.BytesIO(body))
    image.seek(0)
    with tarfile.open(fileobj=image, mode='r') as archive:
        if mutation == 'none':
            identity.verify_current_glibc_receipts(archive, ROOT, changed)
        else:
            with pytest.raises(ValueError):
                identity.verify_current_glibc_receipts(archive, ROOT, changed)


def test_production_noble_entry_is_fixed_current_without_fallback():
    source = (ROOT / 'scripts/check_go_runtime_20261115.py').read_text(encoding='utf-8')
    assert "if scan['Metadata']['OS'] == {'Family': 'ubuntu', 'Name': '24.04'}:" in source
    assert ('from scripts import check_milvus_noble_20261122 as milvus_os\n'
            "            milvus_os_scope = milvus_os.verify_current(facts, scan, out / 'actual-payload/rootfs.tar')\n"
            '        else:') in source


def test_current_shared_curl_identity_preserves_original_dispositions_and_exact_source(record):
    current = identity.load_current_curl_identity(ROOT, record, prior_curl_sha256=noble.CURL_SHA256)
    identity.verify_current_curl_inputs(ROOT, current)
    prior = json.loads((ROOT / identity.CURL_IDENTITY).read_bytes())
    assert prior['previous_curl_sha256'] == noble.CURL_SHA256
    assert prior['current_curl_sha256'] != noble.CURL_SHA256
    assert prior['current_curl_sha256'] == 'e80d67f1291fb0dd4d504f48921649f758e66d90ee281e608a15f0033a3e3c75'
    assert prior['previous_noble_recipe_sha256'] == record['current']['recipe_sha256']
    assert len(derive(record)) == 54
    assert prior['risk_acceptance'] is prior['new_dispositions_approved'] is False
    assert prior['actual_evidence']['milvus_new_current_runtime_gate_passed'] is False
    assert prior['actual_evidence']['milvus_prerequisite_actual_export_manifest'] == (
        prior['actual_evidence']['milvus_health_client_actual_resolved_manifest'])
    assert current['previous_curl_sha256'] == prior['current_curl_sha256']
    assert current['previous_noble_recipe_sha256'] == prior['current_noble_recipe_sha256']
    assert current['current_curl_sha256'] == 'dd31c30674fe61d4f38e4d8fe3e5b64d5baf7c251e3ce5cd224508a642e46218'
    assert current['risk_acceptance'] is current['new_dispositions_approved'] is False


@pytest.mark.parametrize('change', ['record', 'refresh', 'previous-curl', 'prior-recipe', 'old-recipe-curl',
                                    'prior-recipe-curl',
                                    'other-noble-byte', 'minio-recipe', 'minio-builder', 'inputs', 'shell-patch'])
def test_current_shared_curl_rejects_changed_identity_or_source(record, tmp_path, change):
    for name in (identity.CURL_IDENTITY, identity.CURL_REFRESH, identity.CURL_NOBLE_RECIPE, identity.CURL_MINIO_RECIPE,
                 identity.CURL_INPUTS, identity.CURL_SHELL_PATCH, identity.CURL_MINIO_BUILDER):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    if change in {'record', 'refresh'}:
        path = tmp_path / (identity.CURL_IDENTITY if change == 'record' else identity.CURL_REFRESH)
        path.write_bytes(path.read_bytes() + b'\n')
    elif change == 'previous-curl':
        with pytest.raises(ValueError, match='exact historical source'):
            identity.load_current_curl_identity(tmp_path, record, prior_curl_sha256='0' * 64)
        return
    elif change == 'prior-recipe':
        record = copy.deepcopy(record)
        record['current']['recipe_sha256'] = '0' * 64
    if change in {'record', 'refresh', 'prior-recipe'}:
        with pytest.raises(ValueError):
            identity.load_current_curl_identity(tmp_path, record, prior_curl_sha256=noble.CURL_SHA256)
        return
    current = identity.load_current_curl_identity(tmp_path, record, prior_curl_sha256=noble.CURL_SHA256)
    selected = {'old-recipe-curl': identity.CURL_NOBLE_RECIPE,
                'prior-recipe-curl': identity.CURL_NOBLE_RECIPE,
                'other-noble-byte': identity.CURL_NOBLE_RECIPE,
                'minio-recipe': identity.CURL_MINIO_RECIPE,
                'minio-builder': identity.CURL_MINIO_BUILDER, 'inputs': identity.CURL_INPUTS,
                'shell-patch': identity.CURL_SHELL_PATCH}[change]
    path = tmp_path / selected
    data = path.read_bytes()
    if change == 'prior-recipe-curl':
        data = data.replace(current['current_curl_sha256'].encode(), current['previous_curl_sha256'].encode())
    elif change == 'old-recipe-curl':
        data = data.replace(current['current_curl_sha256'].encode(), noble.CURL_SHA256.encode())
    else:
        data += b'\n'
    path.write_bytes(data)
    with pytest.raises(ValueError):
        identity.verify_current_curl_inputs(tmp_path, current)
