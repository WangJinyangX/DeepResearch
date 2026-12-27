"""Bind unchanged approved artifacts to an ancestor of the consuming app commit.

Grafana left the reusable approved-artifact namespace in v0.1.5 (otel 1.47.0,
CVE-2026-128085) and is now rebuilt from source under its own profile-bound
gate chain (check_grafana_source_scan_20261114.py -> check_grafana_source_build_20261114.py).
Only MinIO remains an unchanged, reusable approved artifact, so only its frozen
source/evidence inventory is bound here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import image_disposition as minio  # noqa: E402
from scripts.historical_evidence import project_history  # noqa: E402
from scripts.historical_evidence_view import historical_proof_view  # noqa: E402

ARTIFACT_PUBLICATION_SOURCE = minio.ARTIFACT_SOURCE
RELEASE_TAGS = ('artifact-minio-fixed-20261026',)
HISTORICAL_REUSE_EVIDENCE = frozenset({
    'deployment/security/minio-fixed-evidence/authorization.json',
    'deployment/security/minio-fixed-evidence/independent-review.json',
})


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True).stdout


def verify_snapshot(root, expected, *, built_from=ARTIFACT_PUBLICATION_SOURCE, tags=RELEASE_TAGS, history=None):
    consumed_by = git(root, 'rev-parse', 'HEAD').decode().strip()
    git(root, 'merge-base', '--is-ancestor', built_from, consumed_by)
    for tag in tags:
        if git(root, 'rev-parse', 'refs/tags/' + tag + '^{commit}').decode().strip() != built_from:
            raise minio.DispositionError('Published artifact tag no longer identifies the fixed ancestor')
    # Only the two fixed, independently reviewed historical evidence objects
    # may be privacy-projected. Every current source/recipe and every other
    # evidence path retains the original four exact byte comparisons.
    projected = {}
    if history is not None:
        if (history.root != root.resolve() or history.head != consumed_by
                or set(expected) & history.entries.keys() != HISTORICAL_REUSE_EVIDENCE):
            raise minio.DispositionError('Artifact history projection scope or current source differs')
        for name in sorted(HISTORICAL_REUSE_EVIDENCE):
            history.original_bytes(name, expected[name])
            projected[name] = history.verify_projection(name).projection_sha256
    # cat-file --batch preserves original bytes. Git text conversion is not proof
    # of equality for frozen recipes, archives, ELF inventories or approval files.
    retired = set(expected) & minio.RETIRED_RECIPES
    for name in retired:
        if (name != 'Dockerfile.minio' or built_from != ARTIFACT_PUBLICATION_SOURCE
                or minio.reviewed_digest(root, name) != expected[name]):
            raise minio.DispositionError('Historical MinIO recipe binding changed')
    current = sorted(expected.keys() - retired)
    specs = [(revision + ':' + name) for name in current for revision in (built_from, consumed_by, '')]
    process = subprocess.run(['git', 'cat-file', '--batch'], cwd=root,
                             input=('\n'.join(specs) + '\n').encode(), capture_output=True, check=True)
    raw, cursor = process.stdout, 0
    for name in current:
        for comparison_index in range(3):
            end = raw.find(b'\n', cursor)
            header = raw[cursor:end].split()
            if end < 0 or len(header) != 3 or header[1] != b'blob':
                raise minio.DispositionError('Frozen Git object is missing or is not a blob')
            size = int(header[2])
            cursor = end + 1
            blob = raw[cursor:cursor + size]
            cursor += size + 1
            exact = expected[name] if comparison_index == 0 else projected.get(name, expected[name])
            if len(blob) != size or raw[cursor - 1:cursor] != b'\n' or hashlib.sha256(blob).hexdigest() != exact:
                raise minio.DispositionError('Frozen ancestor/current commit/index bytes differ')
        if minio.file_hash(minio.checked_file(root, name)) != projected.get(name, expected[name]):
            raise minio.DispositionError('Frozen working bytes differ')
    if cursor != len(raw):
        raise minio.DispositionError('Unexpected trailing Git object evidence')
    if history is not None:
        for name in sorted(projected):
            history.original_bytes(name, expected[name])
    return {'passed': True, 'artifact_publication_source': built_from, 'consumed_by_application_commit': consumed_by,
            'publication_source_is_ancestor': True, 'unchanged_frozen_files': len(current) - len(projected),
            'retired_recipes_verified_at_publication_source': sorted(retired),
            'verified_exact_historical_originals_and_current_public_projections': len(projected),
            'raw_exact_comparisons': ['ancestor_commit', 'application_commit', 'index', 'working_tree'],
            'release_tags_unchanged': list(tags), 'artifacts_rebuilt_at_application_commit': False,
            'boundary': 'Source reuse only; live publication, archive/ELF/image identity and fresh scan gates remain required.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        history = project_history(ROOT)
        # The unchanged original human authorization and review policy are
        # validated in an isolated proof-only view. No Docker build or scan
        # happens there; the artifact's actual consumed source is still ROOT.
        originals = {name: history.entries[name].original_sha256 for name in HISTORICAL_REUSE_EVIDENCE}
        with historical_proof_view(history, originals, tags=RELEASE_TAGS) as proof:
            bindings = [minio.load_binding(proof.root)]
        expected = {}
        for binding in bindings:
            if (HISTORICAL_REUSE_EVIDENCE & binding['recipe_files'].keys()
                    or set(binding['evidence_files']) & history.entries.keys() != HISTORICAL_REUSE_EVIDENCE):
                raise minio.DispositionError('Historical reuse evidence cannot replace current recipes')
            for name, digest in {**binding['recipe_files'], **binding['evidence_files']}.items():
                if name in expected and expected[name] != digest:
                    raise minio.DispositionError('Artifact source bindings disagree')
                expected[name] = digest
        if len(expected) != 21:
            raise minio.DispositionError('Frozen MinIO artifact inventory differs')
        report = verify_snapshot(ROOT, expected, history=history)
    except (OSError, ValueError, subprocess.SubprocessError):
        report = {'passed': False, 'mode': 'failed_closed', 'error': 'Artifact ancestor/source reuse proof failed'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
