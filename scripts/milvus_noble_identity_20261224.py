"""Fixed official Noble package/source identities; never an advisory exception list."""
from __future__ import annotations

import hashlib
import json
from pathlib import PurePosixPath
import re

from scripts.go_stdlib_rebuild_20261112 import require

IDENTITY = 'deployment/security/milvus-noble-20261224-identity.json'
IDENTITY_SHA256 = '10457d3815800e9782482053f48fe23800cb828c3a33459d2aa6fc15e5315575'
CURL_IDENTITY = 'deployment/security/milvus-noble-20261225-shared-curl-identity.json'
CURL_IDENTITY_SHA256 = '07fed04fc1fde75b607511d1ba7e1e0c590e6b588489f9dc5ae68a568cf39f55'
CURL_REFRESH = 'deployment/security/milvus-noble-20261230-shared-curl-identity.json'
CURL_REFRESH_SHA256 = '942917e9c9ed7a3be8e425c9a1b48b020bf5d4a8aec90f99c3281f016356c31c'
CURL_INPUTS = 'deployment/security/milvus-noble-20270102-shared-curl-inputs.json'
CURL_INPUTS_SHA256 = '9790d29fe21cef0867dc0b75f32c6d409d9535d642a9a965ef9d967779ee7b50'
CURL_SHELL_PATCH = 'deployment/vendors/minio/busybox-wget.patch'
CURL_NOBLE_RECIPE = 'deployment/docker/Dockerfile.milvus-noble-20261122'
CURL_MINIO_RECIPE = 'deployment/docker/Dockerfile.minio-alpine-20261121'
CURL_MINIO_BUILDER = 'scripts/build_minio_alpine_20261121.py'
OLD_LIBC = '2.39-0ubuntu8.12'
CURRENT_LIBC = '2.39-0ubuntu8.14'
SOURCE_INPUTS = (
    ('deployment/vendors/milvus/runtime-20261224/glibc/glibc_2.39-0ubuntu8.14.dsc', 'glibc_2.39-0ubuntu8.14.dsc'),
    ('deployment/vendors/milvus/runtime-20261224/glibc/glibc_2.39-0ubuntu8.14.debian.tar.xz',
     'glibc_2.39-0ubuntu8.14.debian.tar.xz'),
    ('deployment/vendors/milvus/runtime-20261202/glibc/glibc_2.39.orig.tar.xz', 'glibc_2.39.orig.tar.xz'),
    ('deployment/vendors/milvus/runtime-20261202/glibc/glibc_2.39.orig.tar.xz.asc', 'glibc_2.39.orig.tar.xz.asc'),
    ('deployment/vendors/milvus/runtime-20261224/noble-security-index/InRelease', 'ubuntu-security-index/InRelease'),
    ('deployment/vendors/milvus/runtime-20261224/noble-security-index/Sources.xz', 'ubuntu-security-index/Sources.xz'),
)
PACKAGE_INDEX = 'deployment/vendors/milvus/runtime-20261224/noble-security-index/Packages.xz'
GLIBC_PATCH_INPUTS = (
    'deployment/vendors/milvus/runtime-20261224/glibc-121757-retained.patch',
    'deployment/vendors/agent-native-20261122/glibc-regex-regs.patch',
)
SHA256 = re.compile(r'[0-9a-f]{64}')


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(value):
    return _hash(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode())


def tuple_identity(key):
    return _canonical(list(key))


def tuple_set_identity(scope):
    return _canonical(sorted(tuple_identity(key) for key in scope))


def policy_map_identity(scope):
    return _canonical(sorted((tuple_identity(key), disposition) for key, disposition in scope.items()))


def load_current_identity(root):
    raw = (root / IDENTITY).read_bytes()
    require(_hash(raw) == IDENTITY_SHA256, 'The exact official Noble continuation identity changed')
    identity = json.loads(raw)
    require(identity.get('schema') == 'deepresearch-milvus-noble-official-version-identity/1'
            and identity.get('new_dispositions_approved') is False
            and identity.get('risk_acceptance') is False,
            'The Noble continuation must be an identity-only record, not approval of other findings')
    return identity


def load_current_curl_identity(root, identity, *, prior_curl_sha256):
    raw = (root / CURL_IDENTITY).read_bytes()
    require(_hash(raw) == CURL_IDENTITY_SHA256, 'The exact shared curl continuation identity changed')
    record = json.loads(raw)
    require(record.get('schema') == 'deepresearch-milvus-noble-shared-curl-identity/1'
            and record.get('risk_acceptance') is False
            and record.get('new_dispositions_approved') is False
            and record['prior_noble_identity_sha256'] == IDENTITY_SHA256
            and record['previous_noble_recipe_sha256'] == identity['current']['recipe_sha256']
            and record['previous_curl_sha256'] == prior_curl_sha256
            and record['current_curl_version'] == '8.24.0'
            and record['current_curl_bytes'] == 8227744
            and SHA256.fullmatch(record['current_curl_sha256'])
            and record['current_curl_sha256'] != prior_curl_sha256,
            'The shared curl continuation must preserve the exact historical source and original policy')
    updated = (root / CURL_REFRESH).read_bytes()
    require(_hash(updated) == CURL_REFRESH_SHA256, 'The exact Alpine curl rebuild identity changed')
    refresh = json.loads(updated)
    require(refresh['previous_shared_curl_identity_sha256'] == CURL_IDENTITY_SHA256
            and refresh['previous_noble_recipe_sha256'] == record['current_noble_recipe_sha256']
            and refresh['previous_curl_sha256'] == record['current_curl_sha256']
            and refresh['official_source'] == record['official_source']
            and refresh['current_curl_version'] == record['current_curl_version']
            and refresh['current_curl_bytes'] == record['current_curl_bytes']
            and refresh['current_curl_sha256'] == refresh['source_stage']['outputs_sha256']['build/curl/src/curl']
            and refresh['current_curl_sha256'] != record['current_curl_sha256']
            and refresh['risk_acceptance'] is refresh['new_dispositions_approved'] is False,
            'The Alpine rebuild must preserve the prior exact shared curl identity and policy')
    return refresh


def verify_current_curl_inputs(root, record):
    """Only the exact source-built health client digest may change the current recipe."""
    current = (root / CURL_NOBLE_RECIPE).read_bytes()
    previous_digest = record['previous_curl_sha256'].encode('ascii')
    current_digest = record['current_curl_sha256'].encode('ascii')
    require(_hash(current) == record['current_noble_recipe_sha256']
            and current.count(current_digest) == 1
            and current.count(previous_digest) == 0
            and _hash(current.replace(current_digest, previous_digest, 1)) == record['previous_noble_recipe_sha256'],
            'The precise historical-to-current shared curl recipe transition changed')
    raw = (root / CURL_INPUTS).read_bytes()
    require(_hash(raw) == CURL_INPUTS_SHA256, 'The shared curl input record changed')
    inputs = json.loads(raw)
    require(inputs['previous_shared_curl_identity_sha256'] == CURL_REFRESH_SHA256
            and inputs['current_curl_sha256'] == inputs['measurement']['outputs_sha256']['build/curl/src/curl']
            == record['current_curl_sha256']
            and inputs['risk_acceptance'] is inputs['new_dispositions_approved'] is False
            and _hash((root / CURL_SHELL_PATCH).read_bytes()) == inputs['shell_patch_sha256']
            and _hash((root / CURL_MINIO_RECIPE).read_bytes()) == inputs['shared_minio_source_recipe_sha256']
            and _hash((root / CURL_MINIO_BUILDER).read_bytes()) == inputs['shared_minio_builder_sha256'],
            'The exact shared curl source recipe or build receipt verification changed')


def derive_current_scope(prior_scope, identity, *, prior_recipe_sha256, prior_inventory_sha256):
    """Construct the single exact current set *before* reading any current scan.

    No observed finding participates in selecting this expected set. Historical
    identities and their original disposition values remain immutable. Removed
    observations must remain absent; a reappearance is an exact-set failure.
    """
    prior = identity['prior']
    current = identity['current']
    require(identity['new_dispositions_approved'] is False and identity['risk_acceptance'] is False
            and prior['recipe_sha256'] == prior_recipe_sha256
            and prior['inventory_sha256'] == prior_inventory_sha256
            and prior['libc_version'] == OLD_LIBC and current['libc_version'] == CURRENT_LIBC
            and prior['tuple_count'] == len(prior_scope) == 70
            and prior['tuple_set_sha256'] == tuple_set_identity(prior_scope)
            and prior['policy_map_sha256'] == policy_map_identity(prior_scope),
            'The complete exact historical Noble findings and original dispositions changed')
    prior_by_identity = {tuple_identity(key): key for key in prior_scope}
    require(len(prior_by_identity) == len(prior_scope), 'Ambiguous historical finding identity')
    absent = identity['not_observed_prior_tuple_sha256']
    moves = identity['version_only_bindings']
    require(isinstance(absent, list) and len(absent) == len(set(absent)) == 16
            and all(isinstance(x, str) and SHA256.fullmatch(x) and x in prior_by_identity for x in absent)
            and isinstance(moves, list) and len(moves) == 4
            and all(isinstance(row, dict) and set(row) == {'previous', 'current'} for row in moves),
            'The reviewed Noble continuation identities are incomplete or ambiguous')
    predecessors = set()
    replacements = set()
    result = dict(prior_scope)
    for digest in absent:
        result.pop(prior_by_identity[digest])
    for move in moves:
        before, after = move['previous'], move['current']
        require(isinstance(before, str) and SHA256.fullmatch(before)
                and isinstance(after, str) and SHA256.fullmatch(after)
                and before in prior_by_identity and before not in predecessors and before not in absent
                and after not in replacements and after not in prior_by_identity,
                'An unknown, duplicate or overlapping continuation identity was supplied')
        key = prior_by_identity[before]
        require(len(key) == 6 and key[1] in {'libc6', 'libc-bin'} and key[2] == OLD_LIBC
                and prior_scope[key] == 'FIXED_IN_VERIFIED_MILVUS_GLIBC_BUILD',
                'The existing source-backed disposition or reviewed package identity changed')
        new_key = key[:2] + (CURRENT_LIBC,) + key[3:]
        require(tuple_identity(new_key) == after and new_key not in result,
                'The official package version is the only permitted metadata transition')
        result[new_key] = result.pop(key)
        predecessors.add(before)
        replacements.add(after)
    require(current['tuple_count'] == len(result) == 54
            and current['tuple_set_sha256'] == tuple_set_identity(result)
            and current['policy_map_sha256'] == policy_map_identity(result),
            'The precise full current Noble findings or their unchanged dispositions differ')
    return result


def _verify_exact_receipt(archive, path, expected, digest):
    require(_hash(expected) == digest, 'The expected official source receipt identity changed')
    try:
        member = archive.getmember(path)
    except KeyError as exc:
        raise ValueError('The current official source receipt is missing') from exc
    require(member.isfile() and member.size == len(expected), 'The current official source receipt is incomplete')
    with archive.extractfile(member) as actual:
        require(actual.read() == expected, 'The current official source receipt differs from its exact inputs')


def verify_current_glibc_receipts(archive, root, identity):
    """Verify actual installed build receipts against the complete signed source inputs."""
    sources = identity['source_material_sha256']
    patches = identity['active_glibc_patch_sha256']
    require(set(sources) == {path for path, _ in SOURCE_INPUTS} | {PACKAGE_INDEX}
            and set(patches) == set(GLIBC_PATCH_INPUTS),
            'The official Noble source or retained reviewed patch set differs')
    require(all(isinstance(digest, str) and SHA256.fullmatch(digest)
                and _hash((root / path).read_bytes()) == digest for path, digest in sources.items())
            and all(isinstance(digest, str) and SHA256.fullmatch(digest)
                    and _hash((root / path).read_bytes()) == digest for path, digest in patches.items()),
            'The signed Noble source inputs or exact retained reviewed patches changed')
    source = ''.join(f'{sources[path]}  {label}\n' for path, label in SOURCE_INPUTS).encode('ascii')
    patch = ''.join(f'{patches[path]}  {PurePosixPath(path).name}\n'
                    for path in sorted(GLIBC_PATCH_INPUTS, key=lambda p: PurePosixPath(p).name)).encode('ascii')
    _verify_exact_receipt(archive, 'usr/share/deepresearch/milvus-glibc-source.sha256', source,
                          identity['source_receipt_sha256'])
    _verify_exact_receipt(archive, 'usr/share/deepresearch/milvus-glibc-patches.sha256', patch,
                          identity['glibc_patch_receipt_sha256'])
