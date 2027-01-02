import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest

from scripts import check_go_runtime_20261115 as gate
from scripts import gateway_backport as gateway
from scripts import source_dependency_migration_20261115 as source


def test_gateway_inventory_covers_current_etcd_and_milvus_manifests():
    rows = gateway.reviewed_sources(gate.ROOT)
    assert len(rows) == 8
    assert sum('/etcd/' in row['target'] for row in rows) == 5
    assert sum('/milvus/' in row['target'] for row in rows) == 3
    expected = dict(scan_targets=[], target_inventory_sha256={}, findings=rows)
    for wrong in (rows[:-1], rows + rows[:1], rows[1:] + [dict(rows[0], severity='HIGH')]):
        with pytest.raises(ValueError, match='reclassified'):
            source.verify_observed(dict(expected, findings=wrong), expected)


@pytest.mark.parametrize('path', gateway.BUILD_INPUTS)
def test_gateway_build_changes_need_review(tmp_path, path):
    for name in gateway.BUILD_INPUTS:
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((gate.ROOT / name).read_bytes())
    (tmp_path / path).write_bytes(b'changed')
    with pytest.raises(ValueError, match='build input changed'):
        gateway.verify_build(tmp_path)


@pytest.mark.parametrize('target', sorted(gateway.RUNTIMES))
def test_gateway_findings_need_both_build_and_native_evidence(target):
    dep = dict(Path=gateway.MODULE, Version='v1.16.0', Sum=gateway.MODULE_SUM)
    runtime = dict(Dir='/tmp/build-modules/github.com/grpc-ecosystem/grpc-gateway@v1.16.0/runtime',
                   Module=dep.copy(), GoFiles=['mux.go'])
    graphs = {target: ({gateway.MODULE + '/runtime': runtime}, {'Deps': [dep]})}
    finding = dict(VulnerabilityID='CVE-2026-37236', PkgName=gateway.MODULE,
                   InstalledVersion='v1.16.0', Severity='CRITICAL')
    result = dict(Target=target, Vulnerabilities=[finding])
    scan = dict(SchemaVersion=2, ArtifactType='container_image', Trivy={'Version': '0.75.0'}, Results=[result])
    assert not gate.evaluate_findings(scan, graphs)['passed']
    verdict = gate.evaluate_findings(scan, graphs, gateway_targets={target})
    assert verdict['passed'] and verdict['technical_dispositions'][0]['risk_acceptance'] is False
    for bad in ([], [finding, finding], [dict(finding, FixedVersion='v1.17.0')]):
        result['Vulnerabilities'] = bad
        with pytest.raises(ValueError, match='Gateway'):
            gate.evaluate_findings(scan, graphs, gateway_targets={target})
    result['Vulnerabilities'] = [finding]
    dep['Sum'] = 'unreviewed'
    with pytest.raises(ValueError, match='Actual ELF'):
        gate.evaluate_findings(scan, graphs, gateway_targets={target})
    dep['Sum'] = gateway.MODULE_SUM
    runtime['Dir'] = '/go/pkg/mod/github.com/grpc-ecosystem/grpc-gateway@v1.16.0/runtime'
    with pytest.raises(ValueError, match='isolated'):
        gate.evaluate_findings(scan, graphs, gateway_targets={target})


def test_etcd_payload_receipt_binds_all_graphs_and_executables(tmp_path):
    archive = tmp_path / 'rootfs.tar'
    hashes = {'usr/local/bin/' + name: hashlib.sha256(name.encode()).hexdigest()
              for name in ('etcd', 'etcdctl', 'etcdutl')}
    with tarfile.open(archive, 'w') as out:
        def add(name, raw):
            member = tarfile.TarInfo('usr/share/deepresearch/etcd-go/' + name)
            member.size = len(raw)
            out.addfile(member, io.BytesIO(raw))

        receipt = []
        for path, sha in hashes.items():
            name = Path(path).name
            data = gzip.compress(json.dumps({'ImportPath': name}).encode())
            receipt.extend([sha + '  ' + name, hashlib.sha256(data).hexdigest() + '  go-context/' + name + '.json.gz'])
            add(name + '.json.gz', data)
        add('payload.sha256', ('\n'.join(receipt + [gateway.MUX + '  go-context/mux.go']) + '\n').encode())
    assert set(gateway.etcd_graphs(archive, hashes)) == {'etcd', 'etcdctl', 'etcdutl'}
    hashes['usr/local/bin/etcd'] = '0' * 64
    with pytest.raises(ValueError, match='build receipt'):
        gateway.etcd_graphs(archive, hashes)


def test_frozen_etcd_graph_comparison_preserves_metadata():
    old = gate.ROOT / 'deployment/security/go-runtime-contexts-20261210/contexts-20261217.json'
    assert hashlib.sha256(old.read_bytes()).hexdigest() == (
        'c5c20f31161c0682efaf30da8d86d045bc55bca3a58afe3ce94221e0d3eabc81'
    )
    contexts = json.loads(old.read_bytes())['contexts']
    for name in ('etcd', 'etcdctl', 'etcdutl'):
        prior = contexts[name]
        previous = (gate.ROOT / prior['receipt']).read_bytes()
        assert hashlib.sha256(previous).hexdigest() == prior['receipt_sha256']
        assert json.loads(previous)['source_inputs'][gateway.ETCD_RECIPE] == gateway.PREVIOUS_ETCD
        assert hashlib.sha256((gate.ROOT / prior['graph']).read_bytes()).hexdigest() == prior['graph_sha256']
        receipt, packages = gate.load_observability_context(name)
        assert receipt['source_inputs'][gateway.ETCD_RECIPE] == gateway.BUILD_INPUTS[gateway.ETCD_RECIPE]
        assert receipt['source_provenance']['gateway_mux_sha256'] == gateway.MUX
        assert gateway.project_packages(packages) == packages
    _, baseline = gate.load_observability_context('etcd')
    projected = gateway.project_packages(baseline)
    projected[gateway.MODULE + '/runtime']['Module']['GoModSum'] = 'changed'
    assert projected != baseline
