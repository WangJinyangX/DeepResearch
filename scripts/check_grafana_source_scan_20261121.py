"""Verify current source findings against the retained compiled and source-only proofs."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import check_grafana_source_scan_20261110 as prior  # noqa: E402
from scripts import check_grafana_source_build_20261110 as prior_build  # noqa: E402
from scripts import check_grafana_source_build_20261114 as current  # noqa: E402
from scripts.review_snapshot import GRAFANA_SOURCE, review_snapshot  # noqa: E402
from scripts import go_lock_upgrade_20261122 as lock_upgrade  # noqa: E402
from scripts import check_grafana_20261211 as grafana_refresh  # noqa: E402
from scripts import gateway_backport as gateway  # noqa: E402
from scripts.python_source_inventory import CARGO, reviewed_pillow_source, verify_source_inventory  # noqa: E402
from scripts.milvus_go_source_20261211 import load_review as load_milvus_source_review  # noqa: E402


from scripts.source_dependency_migration_20261115 import (  # noqa: E402
    CONTEXTS_SHA256, MINIO_FINDINGS, MINIO_TARGET, REVIEW, REVIEW_SHA256, checked_review,
    verify_current_proofs, verify_observed,
)


BACKEND_INVENTORY_REVIEW = 'deployment/security/backend-jetty-source-inventory-20261127.json'
BACKEND_INVENTORY_REVIEW_SHA256 = '568958dc206ba8065080cb38fb7c6721232d19ab8c4653c55afe6822dd0839d9'
BACKEND_INVENTORY_CONTINUATION = 'deployment/security/backend-spring-boot-source-continuation-20261224.json'
BACKEND_INVENTORY_CONTINUATION_SHA256 = 'ef93f11040a77819f7a6aa3934b0654b2490f13b699e4d44c0ca02551f6be00e'
BACKEND_PLUGIN_INVENTORY = 'deployment/security/backend-maven-plugin-inventory-20261230.json'
BACKEND_PLUGIN_INVENTORY_SHA256 = 'fb480468b4e862664ef2167f898da6e174243201d6daaf61670f136d41899a87'
SOURCE_ONLY_FINDINGS = {
    ('GO-2026-5932', 'deployment/vendors/tempo/go.mod', 'golang.org/x/crypto', 'v0.58.0', 'UNKNOWN'):
        ('tempo',),
    ('GO-2026-5932', 'deployment/vendors/loki/go.mod', 'golang.org/x/crypto', 'v0.58.0', 'UNKNOWN'):
        ('loki',),
    ('CVE-2026-95839', 'deployment/vendors/loki/go.mod', 'github.com/containerd/containerd/v2', 'v2.2.9', 'HIGH'):
        ('loki',),
    ('GO-2026-5932', 'deployment/vendors/otel-collector/source/go.mod', 'golang.org/x/crypto', 'v0.58.0', 'UNKNOWN'):
        ('otel',),
    **dict.fromkeys(sorted(MINIO_FINDINGS), ('minio_silo', 'minio_mcli')),
    **{(identifier, MINIO_TARGET, 'github.com/nats-io/nats-server/v2', 'v2.11.15', severity):
       ('minio_silo', 'minio_mcli') for identifier, severity in (
           ('CVE-2026-58208', 'MEDIUM'), ('CVE-2026-58209', 'MEDIUM'), ('CVE-2026-58210', 'HIGH'),
           ('CVE-2026-58213', 'HIGH'), ('CVE-2026-58214', 'MEDIUM'), ('CVE-2026-58254', 'MEDIUM'))},
    ('CVE-2026-2303', 'deployment/vendors/etcd/modules/tools/mod/go.mod',
     'go.mongodb.org/mongo-driver', 'v1.5.4', 'MEDIUM'): (),
    **{('GO-2026-5932', path, 'golang.org/x/crypto', 'v0.58.0', 'UNKNOWN'): (component,)
       for path, component in (
           ('deployment/vendors/alertmanager/go.mod', 'alertmanager'),
           ('deployment/vendors/prometheus/go.mod', 'prometheus'),
           ('scripts/storage-bootstrap/go.mod', 'storage-bootstrap'),
           *((f'deployment/vendors/etcd/modules/{module}', component) for module, component in (
               ('go.mod', 'etcd'), ('tests/go.mod', 'etcd'), ('server/go.mod', 'etcd'),
               ('etcdctl/go.mod', 'etcdctl'), ('etcdutl/go.mod', 'etcdutl'))),
       )},
}


OPENFGA_RETAINED_LOCKS = {
    'deployment/security/grafana-fixed-20261107-evidence/native/build-evidence/actual-locks/main/main/go.mod': '199183753d1ab3e924e97570739bc5e54ccaf3c209b4f882688953d0dc9bb45d',
    'deployment/security/grafana-source-20261110-evidence/main/locks/go.mod': '120976b75ce3f338b41c0c25f83cc2e5e0b5bff889210c8eec9d6677c526687d',
    'deployment/vendors/grafana-20261107/main/go.mod': '1bdfe247bb9aaba7e6ead33adc3d7281d76a2ea80dd3ed98ae1e4352f58aee72',
    'deployment/vendors/grafana-20261110/main/go.mod': '748856e0bcf5be724486f5dd1e098d3499a4646eda61e3a20fc4a508ba14404b',
    'deployment/vendors/grafana-security/main/go.mod': 'bed407aea0ed3bc51f6e0c5b7e089d5dc1f60e460cd06729c77f0d8035d4f9e4',
    'deployment/vendors/grafana/main/go.mod': '3d7b62d54be5a271c339355f9203eec32b7fdaa715d946b00bdd62af7317523d',
}

OPENPGP_CONTEXTS = {
    'deployment/vendors/loki/go.mod': ('loki', 'v0.60.0'),
    'deployment/vendors/otel-collector/source/go.mod': ('otel', 'v0.60.0'),
    'deployment/vendors/tempo/go.mod': ('tempo', 'v0.60.0'),
}


def reviewed_backend_inventory(root, inventories, observed):
    prior_path = prior_build.checked(root, BACKEND_INVENTORY_REVIEW)
    current.require(current.digest(prior_path) == BACKEND_INVENTORY_REVIEW_SHA256,
                    'Reviewed Backend source inventory changed')
    backend = prior.old.json_loads(prior_path.read_bytes())
    target = backend['target']
    current.require(inventories.get(target) == backend['previous_inventory_sha256'],
                    'The preceding exact Backend inventory differs')
    continuation_path = prior_build.checked(root, BACKEND_INVENTORY_CONTINUATION)
    current.require(current.digest(continuation_path) == BACKEND_INVENTORY_CONTINUATION_SHA256,
                    'Reviewed current Backend source inventory changed')
    continuation = prior.old.json_loads(continuation_path.read_bytes())
    old_review = continuation['prior_review']
    current.require(continuation['schema'] == 'backend-source-inventory-continuation-v1'
                    and continuation['approval'] is False and continuation['target'] == target
                    and old_review['path'] == BACKEND_INVENTORY_REVIEW
                    and old_review['sha256'] == BACKEND_INVENTORY_REVIEW_SHA256
                    and old_review['pom_sha256'] == backend['pom_sha256']
                    and old_review['inventory_sha256'] == backend['inventory_sha256']
                    and old_review['package_count'] == backend['package_count'] == continuation['package_count'],
                    'Backend source continuation differs from its exact previous review')
    plugin_path = prior_build.checked(root, BACKEND_PLUGIN_INVENTORY)
    current.require(current.digest(plugin_path) == BACKEND_PLUGIN_INVENTORY_SHA256,
                    'Reviewed Maven plugin inventory changed')
    plugins = prior.old.json_loads(plugin_path.read_bytes())
    current.require(plugins['schema'] == 'backend-maven-plugin-inventory-v1'
                    and plugins['approval'] is False and plugins['target'] == target
                    and plugins['prior_review'] == {'path': BACKEND_INVENTORY_CONTINUATION,
                                                    'sha256': BACKEND_INVENTORY_CONTINUATION_SHA256,
                                                    'pom_sha256': continuation['pom_sha256']}
                    and plugins['package_count'] == continuation['package_count']
                    and plugins['inventory_sha256'] == continuation['inventory_sha256'],
                    'Maven plugin inventory differs from its previous review')
    current.require(current.digest(prior_build.checked(root, target)) == plugins['pom_sha256']
                    and observed['target_inventory_sha256'].get(target) == continuation['inventory_sha256'],
                    'The current Backend POM or complete source inventory differs')
    current.require(continuation['source_scan']['vulnerabilities'] == 0
                    and continuation['source_scan']['secrets'] == 0
                    and plugins['source_scan']['vulnerabilities'] == 0
                    and plugins['source_scan']['secrets'] == 0
                    and not any(row['target'] == target for row in observed['findings']),
                    'An unreviewed Backend source finding remains')
    return target, continuation['inventory_sha256']


def collect(scan, receipt, original, candidate, *, raw_sha256, original_sha256,
            source_commit, tracked_clean, historical, historical_root, root):
    lock_upgrade.verify_locks(root)
    previous_root = lock_upgrade.previous_source(root)
    review = checked_review(previous_root)
    current.require(review['contexts_sha256'] == CONTEXTS_SHA256, 'Source finding and context reviews differ')
    observed, counts, findings = prior.source_facts(scan)
    current.require(not any(prior_build.finding_key(row) in SOURCE_ONLY_FINDINGS for row in observed['findings']),
                    'An upgraded Go source dependency still reports its original alert')
    inventories = review['target_inventory_sha256'] | lock_upgrade.SCAN_INVENTORIES
    target, inventory_digest = reviewed_backend_inventory(root, inventories, observed)
    inventories[target] = inventory_digest
    # Both local distributions keep their upstream name and version. Include every
    # marker-specific version, development package and bundled Cargo component.
    python_inventories = verify_source_inventory(root, scan)
    current.require(current.digest(prior_build.checked(root, 'uv.lock')) == '368e40bf0265d6f7c6c7e4b0c938bea3576d9fadba13bf7a81b86dbc2d1d18f7'
                    and current.digest(prior_build.checked(root, CARGO)) == 'e8c03f5c333e8638cb801f41ee54c23e31e9e275147e029667dcfe345b1009d1'
                    and inventories['uv.lock'] == '283c667e69da74e1743fc3b8e6c87be79a3da48c5a6d3559d6f7ec48ab80a75b'
                    and CARGO not in inventories
                    and python_inventories == {
                        'uv.lock': '90c7fc8504ddec52bb3f5d509e2883b7365b292c532384f453de580e28e5e84b',
                        CARGO: '20933bf69d09669121d409320e16abf433f7116f99d63a72e299002c7fb5f3a0',
                    }, 'The reviewed Python or Rust lock and full inventory differ')
    inventories.update(python_inventories)
    frontend_lock = 'frontend/package-lock.json'
    current.require(current.digest(root / frontend_lock) == '3f44998276ef30b27668c8e494f2b5fb5a37248ed0e4f6aa00412bae2bc3ece7',
                    'The reviewed frontend dependency lock changed')
    inventories[frontend_lock] = 'f0086a2d220084c89590226a620599786ea4df85d6830d1c48802cf296bf1bf3'
    updated_go_locks = {
        'deployment/vendors/loki/push/go.mod': (
            '41feb688a493af8954223ba2642c072c93373d532df2f07b38f36c01c870579b',
            '3bbc97c3692a46d93f676c1fca2d06aece2977dffbb3865d74ca140239b90607',
            '3f806b066462f51fc0fff71c6a62a3821f4aaab8a3b88e9d711c7cfe7bb61ccf',
        ),
        'deployment/vendors/prometheus/go.mod': (
            'a69fd0eccdbb34df80543a87c5690dedff698f90c2c4c52daec377bf70c94a3e',
            'cb87227b288f4cc9d18e7abbcd47836aef93be03870f0475a3e45313ceb70032',
            'dcc80268c0d650d490d70f3362bccaac221a4d9c747a213cbcc4189d631c146c',
        ),
        'deployment/vendors/otel-collector/source/go.mod': (
            'e3006d8778483aa08d63a228dd536005ea31599b10b07b1449f99cd4331daffa',
            '0c42aa5f639d2b4f1bd27bfc3930f18a9ae871f5fe01808bd88b25a3ef92e038',
            '4bae9b984a8d8b5305a777eef265a0e06cd1c10659223bc2b14f0a545aff9b9a',
        ),
        'deployment/vendors/tempo/go.mod': (
            'ab0579e71675f5b6b6eea63b0f57610358baaf7cff0e84e75815ed016a457c24',
            '5176f3dd1d37908253a8c8cde0817c0c4b75d905ce5d15e760ebb5c441acb2c8',
            '4c2194e2b9a9418772416ed7ab84512597492500f9c97ca6ac6f9a7a8e1b97ba',
        ),
        'scripts/storage-bootstrap/go.mod': (
            '42283d9631647fd8409ab1fe217ccf5aeda425a5b66dd305e3223303f7d486ca',
            '749682490088fcaf156c1702ae65008419c1d2555c79821e990313f638f35011',
            '7e553b8dd9ad476f92d4a6eb8ca98445bc88a3317d06b90017b6b6118944dfda',
        ),
        'deployment/vendors/alertmanager/go.mod': (
            'f470135aa1bdfe258f797d4da6d54193fdc664819204cb2a8b917b29316242eb',
            'd704e76ff037cc3b28065b3dffe3a1e6e8c6b749bf7a8811abcc427fd4a560f1',
            'b7206499d26fa69601557b04cbb06c43b031c4d9747873dc5eb39fa5825b7c95',
        ),
        'deployment/vendors/etcd/modules/api/go.mod': (
            '443159e33e7be6d4f8d6f4cf29623aeebd49b6f0e94688959515d11a98fbbb8d',
            'd462dda0a404e895c5d3df0d8067c1bb364df6b445468eb0fc6c0968ff432923',
            '3dc8662c005db275deeb9c0cc30e708b50b51ef435921e0783367a15ccf7c7e4',
        ),
        'deployment/vendors/etcd/modules/client/v3/go.mod': (
            'ec92358e324f8b1983c500492f93e48b1ca8554a53dc41e1f81edae3a6409a37',
            'e758808f4778a95f664fa602469f3b77104b7f0305fd2eab1fec89fb31e4e4fd',
            '03db5563602982cd7ac263b51b58cad275e3f39a4d31d24be3eb9a5fe30c481e',
        ),
        'deployment/vendors/etcd/modules/etcdctl/go.mod': (
            'c98905704de9d5e86ab937aa024bd8931c2a9b785ff307bc2229b559ac6c1fa0',
            '7f7fa71663d11b087806037e82230c296abfce0b025cef58cd552ce128890096',
            'd25800aa08814561e31787b36c3d13fb68d7e45faf892b7991215de3df93bd97',
        ),
        'deployment/vendors/etcd/modules/etcdutl/go.mod': (
            '40af50a40ecdc501eadc73de3dccbd359f433d13ea6c512c39c59a55a45f0f3c',
            'da23e4895d60e5393189c17bb2450bc184b6eb817bca5b7a4bb3b11c2db9c62f',
            'ac842467ca82fc30fa8224a04240172ca083ad59572a2d3bf42ad8823cd25c23',
        ),
        'deployment/vendors/etcd/modules/go.mod': (
            'f9da86a766f657f2983f391f9d8d4b7cd1cec4d207cc89b6c2b90387f1edf1cc',
            '01c70c7cdd3c03d8b50ea0e825c1508e1f376b0cc4737c56ff04f14b51e267e0',
            'e862c6394f331d320a74f00fa23c8317f5c47070f1f0e60e78c377b88de224ff',
        ),
        'deployment/vendors/etcd/modules/pkg/go.mod': (
            '12efdc6346c66623adc3bb4a402156471f37b33c8928507c468dc67f3b17dda3',
            '264975bf3a2592353e6b0d6cbcadfabe64fe2072ef93bbeefbacbf75bc892ea7',
            '1989005afd748c83a4c49b46eece601096a61d623bb1055d4d4dd6538491862a',
        ),
        'deployment/vendors/etcd/modules/server/go.mod': (
            '9b6435d3f63598fdadd8040d2c6de31f1c1b6fd6a3c3ebb0d40fb801c20b9665',
            '670f7d8534a9a0a892b3cbcb8195cb69a5bcf00ad6c9f31cf68bb8335cf3afc2',
            '67535e9ca030ec7c31ea23cb1723d067f46c5e1a519ee7916749e23ea5b79f1d',
        ),
        'deployment/vendors/etcd/modules/tests/go.mod': (
            '0e682e062d146962125b29d851da8131dd1502436b54d574b37db8221bd795f3',
            'b6ff51e3787c6d08dffe915c550c1c9e9336469fb0ba7b614d03ef1e862aa607',
            'e8c466884a583b19d278f3a1cfb01a85a490e09140b20540ad7c2b3f7f4c44e7',
        ),
        'deployment/vendors/etcd/modules/tools/mod/go.mod': (
            'dfd805a81575db9b30b6520a8a63f11732bc51b7cdbe1fa8554a42253d21d441',
            '361b9e8e7ac612c38d76a9b11d5f100113fed8ccf932eaa670c77e6856007cf4',
            '4f5ef073b08be527b3c2538167c0a8432afd0317065d55b6fdd4c74d93c613c8',
        ),
    }
    for target, (manifest_sha, checksum_sha, inventory_sha) in updated_go_locks.items():
        current.require(current.digest(prior_build.checked(root, target)) == manifest_sha
                        and current.digest(prior_build.checked(root, target.removesuffix('.mod') + '.sum')) == checksum_sha,
                        'A reviewed Go dependency lock changed: ' + target)
        inventories[target] = inventory_sha

    # The donor and archived locks predate the shipped main. Its build uses the
    # fixed dependency lock and the image checks independently verify the ELF.
    from scripts.historical_evidence import _git_object

    _, prior_recipe = _git_object(root, 'b4bd48e0c98536f142c0c15243b377991700c2f5',
                                  'deployment/docker/Dockerfile.grafana-20261122')
    openfga_target = 'deployment/vendors/grafana-openfga-20261202/openfga-1.23.0.patch'
    current.require(current.digest(prior_build.checked(root, openfga_target)) == '5407cb5f154841b5a495fd9e80186c64a14971bbba02d4ed3726a5aba8fe8a99'
                    and hashlib.sha256(prior_recipe).hexdigest()
                    == '1dd5b2c64c547ebd5cbcfaee35c2ce91949628d0e1be114489e0f3a2a105ab99', 'The reviewed replacement Grafana main build changed')
    for archived_path, digest in OPENFGA_RETAINED_LOCKS.items():
        current.require(current.digest(prior_build.checked(root, archived_path)) == digest,
                        'The retained Grafana OpenFGA lock changed: ' + archived_path)
    openfga_rows = [{'id': 'CVE-2026-137181', 'target': path, 'package': 'github.com/openfga/openfga',
                     'version': 'v1.18.3', 'severity': 'HIGH'} for path in OPENFGA_RETAINED_LOCKS]
    grafana_proof = grafana_refresh.load_proof(root)
    refreshed_grafana = grafana_proof['source_scan']
    retained_grafana_inputs = grafana_refresh.retained_source_findings(grafana_proof, root)
    milvus = load_milvus_source_review(root)
    milvus_targets = milvus['target_inventory_sha256'].keys()
    current.require(milvus_targets <= inventories.keys(), 'Milvus source target coverage differs')
    inventories.update(milvus['target_inventory_sha256'])
    current.require(not (inventories.keys() & refreshed_grafana['target_inventory_sha256'].keys()),
                    'Refreshed Grafana must have its own immutable lock paths')
    gateway_rows = gateway.reviewed_sources(root)
    pillow_row = reviewed_pillow_source(root, scan)
    expected = {**review, 'scan_targets': sorted(review['scan_targets'] + refreshed_grafana['scan_targets']
                                                   + [[CARGO, 'lang-pkgs', 'cargo']]),
                'target_inventory_sha256': inventories | refreshed_grafana['target_inventory_sha256'],
                'findings': [row for row in review['findings']
                             if prior_build.finding_key(row) not in SOURCE_ONLY_FINDINGS
                             and row['target'] not in milvus_targets]
                + openfga_rows + refreshed_grafana['findings'] + retained_grafana_inputs + gateway_rows + [pillow_row]}
    verify_observed(observed, expected)
    from scripts.check_go_runtime_20261115 import load_observability_context

    for path, (component, version) in OPENPGP_CONTEXTS.items():
        context, graph = load_observability_context(component, root)
        current.require(path in context['source_inputs']
                        and any(row.get('Module', {}).get('Path') == 'golang.org/x/crypto'
                                and row['Module'].get('Version') == version for row in graph.values())
                        and not any(package == 'golang.org/x/crypto/openpgp'
                                    or package.startswith('golang.org/x/crypto/openpgp/') for package in graph),
                        'The OpenPGP review lacks a matching source build context: ' + path)
    now = datetime.now(timezone.utc)
    from scripts.current_historical_profiles import load_exact_legacy_source_scope

    _, scope, _ = load_exact_legacy_source_scope(root, prior.old.POLICY, now)
    scope = deepcopy(scope)
    target = next(r for r in scan['Results'] if r['Target'] == scope['source_path'])
    packages = prior.old.inventory(target['Packages'])
    scope['source_inventory_count'] = len(packages)
    scope['source_inventory_sha256'] = hashlib.sha256(prior.old.canonical(packages)).hexdigest()
    expected_targets = prior.old.committed_manifest_targets(root, source_commit)
    prior.old.validate_completion(scan, receipt, raw_sha256, scope, source_commit,
        tracked_clean, findings, now, expected_targets=expected_targets)
    recomputed = prior.old.evaluate(scan, receipt, raw_sha256=raw_sha256,
        source_commit=source_commit, tracked_clean=tracked_clean, root=root, now=now,
        expected_targets=expected_targets, verified_historical_evidence=True)
    current.require(recomputed == original, 'Original failed verdict differs from recomputation')
    recomputed_candidate = prior.candidate.evaluate(scan, receipt, original,
        raw_sha256=raw_sha256, source_commit=source_commit, tracked_clean=tracked_clean,
        root=root, now=now, expected_targets=expected_targets, verified_historical_evidence=True)
    current.require({k: v for k, v in candidate.items()
                     if k != 'preserved_original_verdict_file_sha256'} == recomputed_candidate
                    and candidate['preserved_original_verdict_file_sha256'] == original_sha256,
                    'Candidate failed verdict differs from recomputation')
    compiled = prior.verify_compiled(historical_root, historical)
    legacy = historical['expected']['source_scan']
    retained_keys = set(map(prior_build.finding_key, legacy['reviewed_findings']))
    refreshed_milvus_keys = {prior_build.finding_key(row) for row in legacy['reviewed_findings']
                             if row['target'] in milvus_targets}
    actual_keys = set(map(prior_build.finding_key, observed['findings']))
    current.require(retained_keys - SOURCE_ONLY_FINDINGS.keys() - refreshed_milvus_keys <= actual_keys,
                    'An original reviewed finding disappeared or changed without a verified source update')
    retained = {'scan_targets': legacy['scan_targets'],
                'target_inventory_sha256': legacy['target_inventory_sha256'],
                'findings': legacy['reviewed_findings']}
    # This separate projection validates the old immutable compilation; the raw
    # current scan and its full inventories above are never rewritten.
    prior.assess_findings(historical_root, historical, retained, compiled)
    prior.verify_busybox(historical_root, historical)
    new = [row for row in observed['findings'] if prior_build.finding_key(row) not in retained_keys]
    minio_rows = [row for row in new if row['target'] == MINIO_TARGET]
    new = [row for row in new if row['target'] != MINIO_TARGET and row not in openfga_rows and row not in gateway_rows
           and row not in refreshed_grafana['findings'] and row not in retained_grafana_inputs
           and row != pillow_row]
    current.require(new == review['additional_historical_otel_findings'] and not minio_rows,
                    'Additional source findings exceed the exact reviewed migration scope')
    from scripts.current_historical_profiles import load_exact_grafana_profile

    profile = load_exact_grafana_profile(root)
    current_proofs = verify_current_proofs(previous_root, historical, profile)
    for row in new:
        current.require(row['id'] == 'CVE-2026-128085' and row['severity'] == 'MEDIUM'
                        and row['target'].startswith('deployment/security/')
                        and row['package'].startswith('go.opentelemetry.io/otel/'),
                        'Only the retained historical otel findings have a migration proof')
        target_name = 'main'
        if '/plugins/' in row['target']:
            target_name = row['target'].split('/plugins/', 1)[1].split('/', 1)[0]
        paths = [name for name in profile['native_evidence']
                 if name == prior_build.MAIN and target_name == 'main'
                 or '/plugins-bundled/' + target_name + '/' in name]
        current.require(len(paths) == 1, 'Current executable migration fact is ambiguous')
        evidence = profile['native_evidence'][paths[0]]
        native = json.loads(prior_build.checked(root, evidence['native']).read_bytes())
        modules = {m['Path']: m for m in [native['Main'], *native.get('Deps', [])]}
        module = modules.get(row['package'])
        current.require(module is None or module['Version'] == 'v1.47.0',
                        'Affected otel module remains in the current executable')
    return {'passed': True, 'mode': 'exact_source_dependency_migration_verified',
            'unresolved_count': 0, 'raw_counts': counts,
            'verified_all_severity_findings': len(observed['findings']),
            'additional_historical_otel_findings': new, 'retained_openfga_findings': openfga_rows,
            'current_retained_proofs': current_proofs,
            'new_grafana_source_findings': refreshed_grafana['findings'],
            'retained_grafana_source_findings': retained_grafana_inputs,
            'refreshed_milvus_source_targets': sorted(milvus_targets),
            'additional_minio_findings': minio_rows,
            'gateway_backport_manifest_findings': gateway_rows,
            'pillow_backport_manifest_finding': pillow_row,
            'upgraded_source_dependency_alerts_absent': list(SOURCE_ONLY_FINDINGS),
            'raw_report_modified': False, 'historical_compilation_is_current': False,
            'source_dependency_review': REVIEW, 'source_dependency_review_sha256': REVIEW_SHA256,
            'preserved_original_failed_verdict': original,
            'preserved_candidate_failed_verdict': candidate,
            'binary_redistribution_approved': False}


def evaluate(scan, receipt, original, candidate, inventory, *, raw_sha256, original_sha256,
             source_commit, tracked_clean, root=ROOT):
    from scripts import runtime_ci_inventory
    historical_root = review_snapshot(root, GRAFANA_SOURCE)
    historical = prior_build.load_profile(historical_root)
    result = collect(scan, receipt, original, candidate,
        raw_sha256=raw_sha256, original_sha256=original_sha256,
        source_commit=source_commit, tracked_clean=tracked_clean,
        historical=historical, historical_root=historical_root, root=root)
    current.require(inventory == runtime_ci_inventory.build_record(root)
                    and inventory['grafana_selection']['profile'] == runtime_ci_inventory.GRAFANA_1329_PROFILE
                    and inventory['grafana_selection']['mode'] == 'source_build'
                    and inventory['grafana_selection']['retained_asset_source']['build_profile'] == current.PROFILE,
                    'Actual current Compose/CI selection differs from the new source subject')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('scan', 'scan-receipt', 'original-verdict', 'candidate-verdict', 'runtime-inventory', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or args.output.is_symlink() or not args.output.resolve().is_relative_to(ROOT / '.cache'):
        print(json.dumps({'passed': False, 'error': 'Use a new output under this checkout .cache'}))
        return 1
    try:
        current.require(args.scan.is_file() and not args.scan.is_symlink()
                        and 0 < args.scan.stat().st_size <= prior.old.MAX_REPORT_BYTES,
                        'Complete raw source scan is unavailable')
        scan, receipt, original, candidate, inventory = [prior.old.json_loads(path.read_bytes()) for path in
            (args.scan, args.scan_receipt, args.original_verdict, args.candidate_verdict, args.runtime_inventory)]
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode().strip()
        dirty = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT)
        result = evaluate(scan, receipt, original, candidate, inventory, raw_sha256=current.digest(args.scan),
            original_sha256=current.digest(args.original_verdict), source_commit=head, tracked_clean=not dirty)
    except (ValueError, KeyError, TypeError, OSError, EOFError, UnicodeError, subprocess.SubprocessError) as error:
        result = {'passed': False, 'mode': 'fixed_go_source_failed_closed', 'error_type': type(error).__name__,
                  'error': str(error)[:240] if isinstance(error, ValueError) else 'Required exact source evidence unavailable'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(result, indent=2) + '\n').encode())
    print(json.dumps({key: result[key] for key in ('passed', 'mode', 'unresolved_count', 'error') if key in result}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
