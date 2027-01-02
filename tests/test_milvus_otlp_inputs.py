"""Keep Milvus OTLP build inputs distinct from the two older source reviews."""
import hashlib
import json
from pathlib import Path

import pytest

from scripts import milvus_go_source_20261211 as gate
from scripts.historical_evidence import _git_object

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = '6b1592de8842275e91b3f9d6f3cde84c0e3b5567'
PREVIOUS_REVIEW = 'deployment/security/milvus-go-source-20261211.json'
PREVIOUS_SHA = '74cd19c336982d859f984e0655d8f22747a244924c6a0b075e10d50b08e3a194'
# Separately resolved OTLP lock pairs. These identities do not approve a scan or an image.
UPDATED = {
    'go.mod': 'f9f1df7e490ce5fe4f79a39f4819f140704d9fdcf2cd45ffdcd814e0bbd63714',
    'go.sum': 'cac784467e82abf4fd6c445ae3bbdc40a7807759d93c3011b14a64626534532a',
    'pkg/go.mod': 'cd2e61a24a9c0c86e67aabe2ff03efd2b44300430b1bbde467b4c08a6bee572b',
    'pkg/go.sum': '8adb1309ddb2af2e5b6222ab9b68cdbb14fa38e3c5353cb4f9d0e1a0a5eeabfd',
    'examples/telemetry_demo/go.mod': '8b2af6099b1effcb13a34f53057f09c411b064b1c348ff33671951dbfccb9b9e',
    'examples/telemetry_demo/go.sum': '82b9cd5d02a954cc05e009fa05728b45dceb7caec3c6ec10f926066163ff05cc',
}


def test_milvus_current_locks_cannot_inherit_the_previous_inventory(tmp_path):
    _, raw = _git_object(ROOT, PREVIOUS, PREVIOUS_REVIEW)
    assert hashlib.sha256(raw).hexdigest() == PREVIOUS_SHA
    review = json.loads(raw)
    previous = review['lock_sha256']
    updated = {f'{gate.MODULES}/{name}': digest for name, digest in UPDATED.items()}
    assert len(previous) == 12 and len(review['target_inventory_sha256']) == 6
    actual = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (ROOT / gate.MODULES).rglob('go.*') if path.name in {'go.mod', 'go.sum'}}
    assert actual == previous | updated
    assert {name for name, digest in previous.items() if actual[name] != digest} == updated.keys()

    current = gate.load_review(ROOT)
    assert current['lock_sha256'] == actual
    assert 'local_native_review' not in current
    for name in [gate.REVIEW, gate.AVRO_PATCH, *previous]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    assert gate.load_review(tmp_path) == current
    for name in updated:
        path = tmp_path / name
        original = path.read_bytes()
        path.write_bytes(_git_object(ROOT, PREVIOUS, name)[1])
        with pytest.raises(ValueError, match='Milvus Go source lock identity differs'):
            gate.load_review(tmp_path)
        path.write_bytes(original)
    proof = tmp_path / gate.REVIEW
    for replacement in (json.dumps({**current, 'findings': current['findings'][:-1]}).encode(),
                        json.dumps({**current, 'source_revision': PREVIOUS}).encode(),
                        json.dumps({**current, 'manifest_scan_sha256': '0' * 64}).encode(), raw):
        proof.write_bytes(replacement)
        with pytest.raises(ValueError, match='Milvus source review changed'):
            gate.load_review(tmp_path)


@pytest.mark.parametrize('module', ['', 'pkg', 'examples/telemetry_demo'])
def test_milvus_otlp_trace_exporter_locks(module):
    directory = ROOT / gate.MODULES / module
    trace = 'go.opentelemetry.io/otel/exporters/otlp/otlptrace'
    expected = {trace, trace + '/otlptracegrpc'}
    if module != 'examples/telemetry_demo':
        expected.add(trace + '/otlptracehttp')
    declarations = (directory / 'go.mod').read_text(encoding='utf-8').splitlines()
    exporters = [line.split()[:2] for line in declarations if line.lstrip().startswith(trace)]
    assert sorted(exporters) == sorted([name, 'v1.48.0'] for name in expected)
    checksums = (directory / 'go.sum').read_text(encoding='utf-8').splitlines()
    for name in expected:
        for version in ('v1.48.0', 'v1.48.0/go.mod'):
            assert sum(line.startswith(f'{name} {version} h1:') for line in checksums) == 1
