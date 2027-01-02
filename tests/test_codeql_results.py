from copy import deepcopy
import json
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import shutil

import pytest

from scripts.check_codeql_results import blocking_findings, finding_identity, reviewed_findings

RULE = {'id': 'java/ssrf', 'properties': {'security-severity': '9.1', 'tags': ['security']}}
RELEASED_REVIEW = Path('deployment/security/codeql-reviewed-findings-20261114-otel-migration.json')
ARCHITECTURE_REVIEW = Path('deployment/security/codeql-reviewed-findings-20261212-architecture.json')
CURRENT_REVIEW = Path('deployment/security/codeql-reviewed-findings-20261224-integration-current.json')
ACTIVE_REVIEW = Path('deployment/security/codeql-reviewed-findings-20261224-agent-current.json')


def test_prior_integration_review_keeps_the_four_exact_findings_and_matches_historical_source(tmp_path):
    root = Path(__file__).resolve().parents[1]
    current = json.loads((root / CURRENT_REVIEW).read_bytes())
    previous = json.loads((root / ARCHITECTURE_REVIEW).read_bytes())
    released = json.loads((root / RELEASED_REVIEW).read_bytes())
    expected = [row['identity'] for row in released['findings']]
    for identity in expected:
        if identity['path'].endswith('/AgentClient.java'):
            # Removing the unused Map import shifts both reviewed request sites up one line.
            identity['start_line'] -= 1
            identity['end_line'] -= 1
    assert [row['identity'] for row in current['findings']] == expected
    continuation = current['integration_current_20261224']
    assert continuation['prior_review']['path'] == ARCHITECTURE_REVIEW.as_posix()
    assert continuation['prior_review']['sha256'] == hashlib.sha256(
        (root / ARCHITECTURE_REVIEW).read_bytes()).hexdigest()
    assert continuation['same_four_exact_identities'] is True
    assert continuation['same_original_reasons_and_justifications'] is True
    assert continuation['severity_threshold'] == 7.0
    assert continuation['new_findings_exempted'] is False
    assert continuation['risk_acceptance'] is False
    assert continuation['final_codeql_gate_claimed'] is False
    assert [row['identity'] for row in previous['findings']] == expected
    recorded_changes = {}
    for index, (before, after) in enumerate(zip(previous['findings'], current['findings'], strict=True)):
        assert {key: value for key, value in before.items() if key != 'evidence_sha256'} == {
            key: value for key, value in after.items() if key != 'evidence_sha256'}
        previous_bindings, current_bindings = before['evidence_sha256'], after['evidence_sha256']
        assert previous_bindings.keys() == current_bindings.keys()
        changed = {name: {'before_sha256': digest, 'after_sha256': current_bindings[name]}
                   for name, digest in previous_bindings.items() if digest != current_bindings[name]}
        if changed:
            recorded_changes[index] = changed
    assert recorded_changes == {
        item['finding_index']: item['binding_changes'] for item in continuation['binding_continuation']}
    # Preserve the prior exact review on the genuine 4ecc Git object, not the updated checkout.
    revision = "4ecc7799b9002c47bea816d484386a99089838e3"
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"],
                   cwd=root, check=True, capture_output=True)
    evidence = {CURRENT_REVIEW.as_posix(): hashlib.sha256((root / CURRENT_REVIEW).read_bytes()).hexdigest()}
    for row in current["findings"]:
        for path, identity in row["evidence_sha256"].items():
            assert evidence.setdefault(path, identity) == identity
    assert len(evidence) == 401
    names = sorted(evidence)
    specifications = [f"{revision}:{path}" for path in names]
    raw = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root,
                                  input=("\n".join(specifications) + "\n").encode())
    with io.BytesIO(raw) as stream:
        for name in names:
            path = Path(name)
            assert not path.is_absolute() and ".." not in path.parts
            _, kind, size = stream.readline().split()
            assert kind == b"blob"
            contents = stream.read(int(size))
            assert stream.read(1) == b"\n"
            assert hashlib.sha256(contents).hexdigest() == evidence[name]
            destination = tmp_path / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(contents)
        assert not stream.read()
    assert reviewed_findings([], tmp_path / CURRENT_REVIEW, tmp_path) == ([], [])


def test_architecture_review_retains_exact_historical_evidence(tmp_path):
    """Read recorded evidence bytes from genuine Git commits, not the changed checkout."""
    root = Path(__file__).resolve().parents[1]
    historical_review = root / ARCHITECTURE_REVIEW
    previous = json.loads(historical_review.read_bytes())
    current = json.loads((root / CURRENT_REVIEW).read_bytes())
    continuation = current['integration_current_20261224']
    fixture = continuation['historical_evidence_fixture']
    expected = {ARCHITECTURE_REVIEW.as_posix(): continuation['prior_review']['sha256']}
    for record in previous['findings']:
        for name, digest in record['evidence_sha256'].items():
            assert expected.setdefault(name, digest) == digest
    assert len(expected) == fixture['exact_path_count'] == 401
    names = sorted(expected)
    overrides = fixture['path_commit_overrides']
    assert set(overrides) <= set(names)
    for revision in {fixture['base_commit'], *overrides.values()}:
        subprocess.run(['git', 'merge-base', '--is-ancestor', revision, 'HEAD'],
                       cwd=root, check=True, capture_output=True)
    specifications = [f"{overrides.get(name, fixture['base_commit'])}:{name}" for name in names]
    raw = subprocess.check_output(['git', 'cat-file', '--batch'], cwd=root,
                                  input=('\n'.join(specifications) + '\n').encode())
    with io.BytesIO(raw) as evidence:
        for name in names:
            source = Path(name)
            assert not source.is_absolute() and '..' not in source.parts
            _object_id, kind, size = evidence.readline().split()
            assert kind == b'blob'
            contents = evidence.read(int(size))
            assert evidence.read(1) == b'\n'
            assert hashlib.sha256(contents).hexdigest() == expected[name]
            destination = tmp_path / source
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(contents)
        assert not evidence.read()
    assert reviewed_findings([], tmp_path / ARCHITECTURE_REVIEW, tmp_path) == ([], [])



@pytest.fixture(scope="session")
def active_review_original_history(tmp_path_factory):
    """Verify the old active review against its exact immutable historical S, not today's D."""
    root = Path(__file__).resolve().parents[1]
    fixed = "467dc7672c0381ddc2333c89c6825260a4a49125"
    tree = "e1b42174c50ca3ab563cf58a50650e0eeb691628"
    subprocess.run(["git", "merge-base", "--is-ancestor", fixed, "HEAD"], cwd=root, check=True)
    assert subprocess.check_output(["git", "rev-parse", fixed + "^{tree}"], cwd=root).decode().strip() == tree
    original = subprocess.check_output(["git", "cat-file", "blob", fixed + ":" + ACTIVE_REVIEW.as_posix()], cwd=root)
    assert hashlib.sha256(original).hexdigest() == "c410f672278a6b17d0ab881e5c3e2b8099d6bacf61d3f41a66b9bb3be9867703"
    review = json.loads(original)
    expected = {ACTIVE_REVIEW.as_posix(): "c410f672278a6b17d0ab881e5c3e2b8099d6bacf61d3f41a66b9bb3be9867703",
                 CURRENT_REVIEW.as_posix(): review["agent_current_20261224"]["prior_exact_review"]["sha256"]}
    for record in review["findings"]:
        for name, digest in record["evidence_sha256"].items():
            assert name not in expected or expected[name] == digest
            expected[name] = digest
    snapshot = tmp_path_factory.mktemp("immutable-agent-active-review")
    names = sorted(expected)
    request = ("\n".join(f"{fixed}:{name}" for name in names) + "\n").encode()
    objects = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=request, capture_output=True, check=True).stdout
    cursor = 0
    for name in names:
        end = objects.index(b"\n", cursor)
        header = objects[cursor:end].split()
        assert len(header) == 3 and header[1] == b"blob"
        size = int(header[2])
        cursor = end + 1
        data = objects[cursor:cursor + size]
        cursor += size
        assert objects[cursor:cursor + 1] == b"\n"
        cursor += 1
        assert hashlib.sha256(data).hexdigest() == expected[name]
        path = snapshot / name
        assert path.resolve().is_relative_to(snapshot.resolve())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    assert cursor == len(objects)
    return snapshot


@pytest.mark.parametrize('changed_path', ['business-backend/pom.xml', '.github/workflows/security.yml',
                                           'scripts/check_agent_full_scope.py', 'tests/test_fs_workflow_gate.py'])
def test_current_review_rejects_changed_bound_proof(monkeypatch, changed_path, active_review_original_history):
    root = active_review_original_history
    assert reviewed_findings([], root / ACTIVE_REVIEW, root) == ([], [])
    original = Path.read_bytes

    def changed_bytes(path):
        contents = original(path)
        return contents + b'\n' if path.resolve() == (root / changed_path).resolve() else contents

    monkeypatch.setattr(Path, 'read_bytes', changed_bytes)
    with pytest.raises(ValueError, match='reviewed source or proof changed'):
        reviewed_findings([], root / ACTIVE_REVIEW, root)


def test_current_review_does_not_exempt_new_identity(tmp_path, active_review_original_history):
    root = active_review_original_history
    findings, _, _ = reviewed_example(tmp_path)
    assert reviewed_findings(findings, root / ACTIVE_REVIEW, root) == ([], findings)

def sarif(extension=True, severity='9.1'):
    rule = deepcopy(RULE)
    rule['properties']['security-severity'] = severity
    result = {'ruleId': rule['id']}
    tool = {'driver': {'name': 'CodeQL', 'rules': [rule]}}
    if extension:
        tool = {'driver': {'name': 'CodeQL'}, 'extensions': [{'name': 'codeql/java-queries', 'rules': [rule]}]}
        result['rule'] = {'id': rule['id'], 'index': 0, 'toolComponent': {'index': 0}}
    return {'version': '2.1.0', 'runs': [{'tool': tool, 'results': [result]}]}


def save(tmp_path, document):
    (tmp_path / 'results.sarif').write_text(json.dumps(document), encoding='utf-8')
    return tmp_path


@pytest.mark.parametrize('extension', [False, True])
@pytest.mark.parametrize('severity,expected', [('6.9', 0), ('7.0', 1), ('9.1', 1), ('10', 1)])
def test_gate_reads_actual_rule_component_and_keeps_original_threshold(tmp_path, extension, severity, expected):
    findings = blocking_findings(save(tmp_path, sarif(extension, severity)))
    assert len(findings) == expected
    if findings:
        assert findings[0]['rule_id'] == 'java/ssrf'


def test_extension_index_does_not_resolve_against_driver_or_other_query_pack(tmp_path):
    document = sarif()
    run = document['runs'][0]
    run['tool']['driver']['rules'] = [{'id': 'java/ssrf', 'properties': {'security-severity': '1', 'tags': ['security']}}]
    run['tool']['extensions'].insert(0, {'name': 'other-pack', 'rules': deepcopy(run['tool']['driver']['rules'])})
    run['results'][0]['rule']['toolComponent']['index'] = 1
    assert len(blocking_findings(save(tmp_path, document))) == 1


@pytest.mark.parametrize('change', ['component', 'index', 'id', 'missing-rule', 'missing-score', 'nan-score',
                                  'missing-properties', 'missing-tags', 'bad-tags',
                                  'failed-invocation', 'missing-runs', 'missing-results'])
def test_incomplete_or_inconsistent_scan_fails_instead_of_counting_zero(tmp_path, change):
    document = sarif()
    run = document['runs'][0]
    if change == 'component':
        run['results'][0]['rule']['toolComponent']['index'] = 9
    elif change == 'index':
        run['results'][0]['rule']['index'] = -1
    elif change == 'id':
        run['results'][0]['rule']['id'] = 'other-rule'
    elif change == 'missing-rule':
        run['tool']['extensions'][0]['rules'] = []
    elif change == 'missing-score':
        del run['tool']['extensions'][0]['rules'][0]['properties']['security-severity']
    elif change == 'nan-score':
        run['tool']['extensions'][0]['rules'][0]['properties']['security-severity'] = 'NaN'
    elif change == 'missing-properties':
        del run['tool']['extensions'][0]['rules'][0]['properties']
    elif change == 'missing-tags':
        del run['tool']['extensions'][0]['rules'][0]['properties']['tags']
    elif change == 'bad-tags':
        run['tool']['extensions'][0]['rules'][0]['properties']['tags'] = 'security'
    elif change == 'failed-invocation':
        run['invocations'] = [{'executionSuccessful': False}]
    elif change == 'missing-runs':
        document['runs'] = []
    else:
        del run['results']
    with pytest.raises((ValueError, KeyError)):
        blocking_findings(save(tmp_path, document))


def test_empty_directory_is_not_a_pass(tmp_path):
    with pytest.raises(ValueError, match='SARIF missing'):
        blocking_findings(tmp_path)


def test_cli_fails_on_extension_security_finding_and_accepts_clean_scan(tmp_path):
    review = tmp_path / 'empty-review.json'
    review.write_text(json.dumps({'schema': 'codeql-exact-reviewed-findings-v1', 'findings': []}), encoding='utf-8')
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/check_codeql_results.py'), str(tmp_path),
               '--reviewed-findings', str(review)]
    document = sarif()
    document['runs'][0]['results'][0].update(message={'text': 'Potential SSRF'}, locations=[{'physicalLocation': {
        'artifactLocation': {'uri': 'source.java'},
        'region': {'startLine': 3, 'startColumn': 4, 'endColumn': 9}}}])
    save(tmp_path, document)
    blocked = subprocess.run(command, capture_output=True, text=True)
    assert blocked.returncode == 1 and 'security findings: 1' in blocked.stdout
    clean = sarif()
    clean['runs'][0]['results'] = []
    save(tmp_path, clean)
    passed = subprocess.run(command, capture_output=True, text=True)
    assert passed.returncode == 0 and 'security findings: 0' in passed.stdout


def reviewed_example(tmp_path):
    document = sarif()
    result = document['runs'][0]['results'][0]
    result.update(message={'text': 'Potential SSRF'}, locations=[{'physicalLocation': {
        'artifactLocation': {'uri': 'source.java'},
        'region': {'startLine': 3, 'startColumn': 4, 'endColumn': 9}}}])
    findings = blocking_findings(save(tmp_path, document))
    (tmp_path / 'source.java').write_text('exact reviewed source', encoding='utf-8')
    (tmp_path / 'proof.java').write_text('exact regression test', encoding='utf-8')
    record = {'schema': 'codeql-exact-reviewed-findings-v1', 'findings': [{
        'reason': 'false positive', 'justification': 'Fixed origin verified against a second real HTTP server',
        'identity': finding_identity(findings[0]),
        'evidence_sha256': {name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
                            for name in ['source.java', 'proof.java']}}]}
    path = tmp_path / 'review.json'
    path.write_text(json.dumps(record), encoding='utf-8')
    return findings, path, record


def test_review_accounts_only_for_exact_result_and_preserves_raw_scan(tmp_path):
    findings, path, _ = reviewed_example(tmp_path)
    raw_before = (tmp_path / 'results.sarif').read_bytes()
    additional = deepcopy(findings[0])
    additional['result']['locations'][0]['physicalLocation']['region']['startLine'] = 4
    reviewed, unresolved = reviewed_findings([*findings, additional], path, tmp_path)
    assert reviewed == findings and unresolved == [additional]
    assert (tmp_path / 'results.sarif').read_bytes() == raw_before


@pytest.mark.parametrize('change', ['source', 'proof', 'risk-acceptance', 'no-proof', 'duplicate'])
def test_review_rejects_changed_source_proof_or_unjustified_exception(tmp_path, change):
    findings, path, record = reviewed_example(tmp_path)
    if change in {'source', 'proof'}:
        (tmp_path / (change + '.java')).write_text('changed bytes', encoding='utf-8')
    elif change == 'risk-acceptance':
        record['findings'][0]['reason'] = "won't fix"
    elif change == 'no-proof':
        del record['findings'][0]['evidence_sha256']['proof.java']
    else:
        record['findings'].append(deepcopy(record['findings'][0]))
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(ValueError):
        reviewed_findings(findings, path, tmp_path)


def test_released_continuation_preserves_original_exact_identities_and_bound_bytes(released_v015_root):
    root = released_v015_root
    prior_path = root / 'deployment/security/codeql-reviewed-findings-20261110.json'
    prior = json.loads(prior_path.read_bytes())
    current = json.loads((root / RELEASED_REVIEW).read_bytes())
    assert [row['identity'] for row in current['findings']] == [row['identity'] for row in prior['findings']]
    assert current['findings'][:2] == prior['findings'][:2]
    for name, expected in prior['findings'][2]['evidence_sha256'].items():
        if name != 'business-backend/pom.xml':
            assert current['findings'][2]['evidence_sha256'][name] == expected
    proof = root / current['continuation_review_20261112']['evidence']
    reviewed = json.loads(proof.read_bytes())
    assert reviewed['prior_review']['sha256'] == hashlib.sha256(prior_path.read_bytes()).hexdigest()
    assert reviewed['compose_delta']['all_other_parsed_configuration_equal'] is True
    assert reviewed['html_boundary']['mtimelink_nodes'] == 0
    addendum = current['minio_module_info_addendum']
    previous = root / addendum['prior_profile']
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == addendum['prior_profile_sha256']
    audit_path = root / addendum['path']
    assert hashlib.sha256(audit_path.read_bytes()).hexdigest() == addendum['sha256']
    audit = json.loads(audit_path.read_bytes())
    assert audit['recipe_delta']['all_copy_add_instructions_identical'] is True
    assert len(audit['recipe_delta']['only_added_lines']) == 5
    assert audit['new_codeql_scan_claimed'] is False
    tomcat = current['tomcat_patch_addendum']
    tomcat_path = root / tomcat['path']
    assert hashlib.sha256(tomcat_path.read_bytes()).hexdigest() == tomcat['sha256']
    assert hashlib.sha256((root / tomcat['prior_profile']).read_bytes()).hexdigest() == tomcat['prior_profile_sha256']
    renewed = json.loads(tomcat_path.read_bytes())
    assert renewed['pom_delta']['only_managed_tomcat_patch_version_changed'] is True
    assert renewed['actual_java_regression']['total'] == {'tests': 69, 'failures': 0, 'errors': 0, 'skipped': 0}
    assert renewed['new_codeql_scan_claimed'] is False
    stable = current['grafana_stable_graphs_addendum']
    stable_path = root / stable['path']
    assert hashlib.sha256(stable_path.read_bytes()).hexdigest() == stable['sha256']
    previous_profile = root / stable['prior_profile']
    assert hashlib.sha256(previous_profile.read_bytes()).hexdigest() == stable['prior_profile_sha256']
    assert current['findings'][:3] == json.loads(previous_profile.read_bytes())['findings'][:3]
    producer = json.loads(stable_path.read_bytes())
    assert producer['recipe_delta']['source_runtime_stage_bytes_identical'] is True
    assert producer['recipe_delta']['all_previous_copy_add_instructions_preserved_in_order'] is True
    assert producer['recipe_delta']['new_copy_instructions'] == [
        'COPY deployment/vendors/grafana-20261110/prepare_stable_graphs_20261112.py /tools/',
        'COPY deployment/vendors/grafana-20261110/prepare_stable_graphs_20261112.py /tools/',
        'COPY --from=plugins /external-evidence/ /plugins/',
        'COPY --from=build /external-evidence/ /main/']
    assert producer['severity_threshold_unchanged'] == 7.0
    assert producer['new_codeql_scan_claimed'] is False
    directory = current['grafana_license_directory_addendum']
    directory_path = root / directory['path']
    assert hashlib.sha256(directory_path.read_bytes()).hexdigest() == directory['sha256']
    previous_directory_profile = root / directory['prior_profile']
    assert hashlib.sha256(previous_directory_profile.read_bytes()).hexdigest() == directory['prior_profile_sha256']
    assert current['findings'][:3] == json.loads(previous_directory_profile.read_bytes())['findings'][:3]
    permission = json.loads(directory_path.read_bytes())
    assert permission['recipe_delta']['only_added_line'] == 'RUN chmod 0755 /usr/share/deepresearch/grafana-candidate/go-stdlib'
    assert permission['recipe_delta']['recursive'] is False
    assert permission['recipe_delta']['all_copy_add_instructions_identical'] is True
    assert permission['recipe_delta']['license_file_copy_mode_unchanged'] == '0644'
    assert permission['new_codeql_scan_claimed'] is False
    assert permission['actual_prior_sarif_reused']['source_sha'] == '0b532b1c277e572896ba2c51a3ec6814120e4899'
    assert permission['severity_threshold_unchanged'] == 7.0
    backend = current['backend_busybox_addendum']
    backend_path = root / backend['path']
    assert hashlib.sha256(backend_path.read_bytes()).hexdigest() == backend['sha256']
    assert hashlib.sha256((root / backend['prior_profile']).read_bytes()).hexdigest() == backend['prior_profile_sha256']
    backend_review = json.loads(backend_path.read_bytes())
    assert backend_review['compose_delta']['only_backend_build_context_and_dockerfile_changed'] is True
    assert backend_review['compose_delta']['all_other_parsed_configuration_equal'] is True
    assert backend_review['backend_boundary']['no_blanket_root_COPY_or_ADD'] is True
    assert backend_review['backend_boundary']['source_html_outside_all_host_copy_roots'] is True
    assert backend_review['severity_threshold_unchanged'] == 7.0
    assert backend_review['same_four_exact_identities'] is True
    assert backend_review['new_codeql_scan_claimed'] is False
    native = current['native_defaults_addendum']
    native_path = root / native['path']
    assert hashlib.sha256(native_path.read_bytes()).hexdigest() == native['sha256']
    assert hashlib.sha256((root / native['prior_profile']).read_bytes()).hexdigest() == native['prior_profile_sha256']
    native_review = json.loads(native_path.read_bytes())
    assert native_review['compose_delta']['only_minio_image_and_profile_selection_changed'] is True
    assert native_review['compose_delta']['all_other_parsed_configuration_equal'] is True
    assert native_review['minio_compilation_source']['source_input_count'] == 24
    assert native_review['minio_compilation_source']['all_inputs_match_actual_preparation_build'] is True
    assert native_review['minio_compilation_source']['no_blanket_host_root_COPY_or_ADD'] is True
    assert native_review['minio_compilation_source']['final_clean_source_commit_or_binary_approval_claimed'] is False
    assert native_review['cloud_backend_boundary']['actual_merged_configuration_checked'] is True
    assert native_review['cloud_backend_boundary']['deployment_claimed'] is False
    assert native_review['default_routing']['prepare_flag_or_old_minio_go_consumer_used_by_default'] is False
    assert native_review['severity_threshold_unchanged'] == 7.0
    assert native_review['same_four_exact_identities'] is True and native_review['new_findings_exempted'] is False
    assert native_review['new_codeql_scan_claimed'] is False
    timeout = current['search_timeout_defaults_addendum']
    assert hashlib.sha256((root / timeout['prior_profile']).read_bytes()).hexdigest() == timeout['prior_profile_sha256']
    timeout_path = root / timeout['path']
    assert hashlib.sha256(timeout_path.read_bytes()).hexdigest() == timeout['sha256']
    timeout_review = json.loads(timeout_path.read_bytes())
    assert timeout_review['all_other_parsed_compose_fields_equal'] is True
    assert set(timeout_review['default_deltas']) == {'compose.yaml', '.env.example'}
    assert all(row['only_two_timeout_default_numbers_changed'] for row in timeout_review['default_deltas'].values())
    assert timeout_review['severity_threshold_unchanged'] == 7.0
    assert timeout_review['same_four_exact_identities'] is True
    assert timeout_review['new_codeql_scan_claimed'] is False
    native_gates = current['current_native_gates_addendum']
    previous_native_gates = root / native_gates['prior_profile']
    assert hashlib.sha256(previous_native_gates.read_bytes()).hexdigest() == native_gates['prior_profile_sha256']
    native_gates_path = root / native_gates['path']
    assert hashlib.sha256(native_gates_path.read_bytes()).hexdigest() == native_gates['sha256']
    gate_review = json.loads(native_gates_path.read_bytes())
    assert set(gate_review['exact_bound_code_deltas']) == {
        'scripts/build_go_stdlib_security_20261112.py',
        'scripts/check_agent_native_packages.py', '.github/workflows/security.yml'}
    assert current['findings'][:3] == json.loads(previous_native_gates.read_bytes())['findings'][:3]
    assert gate_review['severity_threshold_unchanged'] == 7.0
    assert gate_review['same_four_exact_identities'] is True
    assert gate_review['new_findings_exempted'] is False
    assert gate_review['new_codeql_scan_claimed'] is False
    assert gate_review['raw_sarif_modified'] is False
    cache = current['exact_image_cache_addendum']
    cache_prior = root / cache['prior_profile']
    assert hashlib.sha256(cache_prior.read_bytes()).hexdigest() == cache['prior_profile_sha256']
    cache_path = root / cache['path']
    assert hashlib.sha256(cache_path.read_bytes()).hexdigest() == cache['sha256']
    cache_review = json.loads(cache_path.read_bytes())
    assert current['findings'][:3] == json.loads(cache_prior.read_bytes())['findings'][:3]
    assert cache_review['same_four_exact_identities'] is True
    assert cache_review['severity_threshold_unchanged'] == 7.0
    assert cache_review['new_findings_exempted'] is False
    assert cache_review['new_codeql_scan_claimed'] is False
    assert cache_review['raw_sarif_modified'] is False
    assert {'scripts/ci_reviewed_image_cache.py', '.github/actions/reviewed-source-image/action.yml',
            'deployment/security/agent-record-metadata-profile-20261113.json'}.issubset(cache_review['new_support_sha256'])
    assert reviewed_findings([], root / RELEASED_REVIEW, root) == ([], [])


@pytest.mark.parametrize('path', [
    'scripts/check_agent_native_packages.py',
    'scripts/check_keycloak_zlib_20261113.py',
    'deployment/security/grafana-source-20261112-evidence/source-python-scope-20261113.json',
    'deployment/security/codeql-current-native-gates-addendum-20261113.json',
])
def test_released_continuation_rejects_changed_native_gates_or_scope_proof(tmp_path, path, released_v015_root):
    root = released_v015_root
    review_bytes = (root / RELEASED_REVIEW).read_bytes()
    record = json.loads(review_bytes)
    for row in record['findings']:
        for name in row['evidence_sha256']:
            target = tmp_path / name
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / name, target)
    review_path = tmp_path / 'review.json'
    review_path.write_bytes(review_bytes)
    assert reviewed_findings([], review_path, tmp_path) == ([], [])
    changed = tmp_path / path
    changed.write_bytes(changed.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='reviewed source or proof changed'):
        reviewed_findings([], review_path, tmp_path)


def test_ci_disk_continuation_preserves_prior_profile_and_only_reviewed_delta(released_v015_git):
    from scripts import build_codeql_ci_disk_review_20261114 as renewal
    from scripts import build_codeql_otel_migration_review_20261114 as otel
    import yaml
    root = released_v015_git
    prior_bytes = (root / renewal.PRIOR).read_bytes()
    prior = json.loads(prior_bytes)
    current = json.loads((root / RELEASED_REVIEW).read_bytes())
    proof = json.loads((root / renewal.PROOF).read_bytes())
    assert current['findings'][:3] == prior['findings'][:3]
    assert [r['identity'] for r in current['findings']] == [r['identity'] for r in prior['findings']]
    assert current['ci_disk_addendum']['prior_profile_sha256'] == hashlib.sha256(prior_bytes).hexdigest()
    assert proof['severity_threshold_unchanged'] == 7.0
    assert proof['new_codeql_scan_claimed'] is proof['raw_sarif_modified'] is proof['new_findings_exempted'] is False
    assert set(proof['exact_bound_code_deltas']) == {renewal.WORKFLOW}
    # The later otel-1.47.0 migration continuation re-binds six CI routing and lock
    # files on top of this chain; those are the only additional bytes allowed to differ.
    later_deltas = set(otel.DELTA_FILES) - {renewal.WORKFLOW}
    for name, expected in prior['findings'][3]['evidence_sha256'].items():
        if name != renewal.WORKFLOW and name not in later_deltas:
            assert current['findings'][3]['evidence_sha256'][name] == expected
    # The ci-disk prior now fail-closes on any of the later-changed bytes (ci.yml
    # plus the otel-migration files), so assert only the stable message prefix.
    with pytest.raises(ValueError, match='renewed review required:'):
        reviewed_findings([], root / renewal.PRIOR, root)
    # Reconstruct the exact baseline from git for the semantic delta check.
    old = subprocess.run(['git', 'show', renewal.BASE + ':' + renewal.WORKFLOW],
                         cwd=root, check=True, capture_output=True).stdout
    # Replay the committed workflow before the later MinIO transport repair;
    # the disk continuation intentionally approves only its historical delta.
    workflow_before_transport = subprocess.run([
        'git', 'show', '23ae437caed3578ff74732cfa4c5e68227961f7e:' + renewal.WORKFLOW],
        cwd=root, check=True, capture_output=True).stdout
    new = yaml.safe_load(workflow_before_transport)
    # The later otel migration upgraded the diagnostic helper 20261112 -> 20261114;
    # unwind that single byte-level change so workflow_delta verifies only the
    # ci-disk scheduling delta it was written to review.
    for step in new['jobs']['enterprise-compose-smoke']['steps']:
        if 'capture_go_graph_diagnostic_20261114.py' in step.get('run', ''):
            step['run'] = step['run'].replace('capture_go_graph_diagnostic_20261114.py',
                                              'capture_go_graph_diagnostic_20261112.py')
    renewal.workflow_delta(yaml.safe_load(old), new)
    new['jobs']['enterprise-compose-smoke']['steps'].append({'run': 'echo unreviewed'})
    with pytest.raises(ValueError, match='exceed the exact reviewed'):
        renewal.workflow_delta(yaml.safe_load(old), new)


@pytest.mark.parametrize('path', [
    '.github/workflows/ci.yml', 'scripts/ci_compose_build.py',
    'tests/test_ci_compose_build.py', 'scripts/build_codeql_ci_disk_review_20261114.py',
    'deployment/security/codeql-ci-disk-addendum-20261114.json',
    'deployment/security/codeql-reviewed-findings-20261113-exact-image-cache.json',
])
def test_ci_disk_continuation_rejects_modified_helper_or_proof(tmp_path, path, released_v015_root):
    test_released_continuation_rejects_changed_native_gates_or_scope_proof(tmp_path, path, released_v015_root)


def test_nested_attributes_restore_history_without_changing_effective_rules(tmp_path, released_v015_git):
    from scripts import build_codeql_ci_attributes_review_20261114 as renewal
    from scripts import build_codeql_otel_migration_review_20261114 as otel
    root = released_v015_git
    historical = tmp_path / 'original-attribute-continuation'
    historical.mkdir()
    (historical / '.gitattributes').write_bytes(renewal.blob(root, renewal.original.BASE, '.gitattributes'))
    for name, rules in renewal.RULES.items():
        prefix = b'' if name == 'tests/.gitattributes' else renewal.blob(root, renewal.BASE, name)
        path = historical / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(prefix + b'\n' + ('\n'.join(rules) + '\n').encode())
    renewal.verify_attributes(historical)
    assert otel.verify_attribute_continuation(root)['all_effective_attributes_identical']
    result = renewal.compare_tracked_attributes(root)
    assert result['tracked_path_count'] == 2701
    assert result['all_effective_attributes_identical'] is True
    prior = json.loads((root / renewal.PRIOR).read_bytes())
    current = json.loads((root / RELEASED_REVIEW).read_bytes())
    assert current['findings'][:3] == prior['findings'][:3]
    assert [r['identity'] for r in current['findings']] == [r['identity'] for r in prior['findings']]
    assert current['ci_attributes_addendum']['prior_profile_sha256'] == hashlib.sha256(
        (root / renewal.PRIOR).read_bytes()).hexdigest()
    proof = json.loads((root / renewal.PROOF).read_bytes())
    assert proof['attribute_equivalence'] == result
    assert set(proof['exact_bound_code_deltas']) == {'.gitattributes', 'tests/test_ci_compose_build.py'}
    # The later otel-1.47.0 migration continuation re-binds six CI routing and lock
    # files on top of this chain; those are the only additional bytes allowed to differ.
    later_deltas = set(otel.DELTA_FILES)
    for name, value in prior['findings'][3]['evidence_sha256'].items():
        if name not in proof['exact_bound_code_deltas'] and name not in later_deltas:
            assert current['findings'][3]['evidence_sha256'][name] == value
    with pytest.raises(ValueError, match='reviewed source or proof changed'):
        reviewed_findings([], root / renewal.PRIOR, root)


@pytest.mark.parametrize('path', [
    'scripts/.gitattributes', 'tests/.gitattributes', 'deployment/security/.gitattributes',
    'deployment/security/codeql-ci-attributes-addendum-20261114.json',
    'scripts/build_codeql_ci_attributes_review_20261114.py',
])
def test_nested_attribute_proofs_reject_modified_bytes(tmp_path, path, released_v015_root):
    test_released_continuation_rejects_changed_native_gates_or_scope_proof(tmp_path, path, released_v015_root)


@pytest.mark.parametrize('change', ['web-context', 'new-go-copy', 'proof', 'addendum', 'pom', 'tomcat-addendum',
                                    'grafana-recipe', 'stable-helper', 'original-capture', 'plugin-inventory', 'stable-addendum',
                                    'license-mode', 'license-file', 'license-addendum',
                                    'backend-recipe', 'backend-benign', 'backend-ignore', 'backend-addendum',
                                    'backend-transport-checker', 'backend-transport-profile',
                                    'backend-transport-producer', 'backend-transport-tests',
                                    'minio-native-recipe', 'minio-source-lock', 'minio-collector', 'minio-default-local',
                                    'minio-default-inventory', 'minio-workflow', 'cloud-build-overlay',
                                    'cloud-preflight', 'native-defaults-addendum', 'timeout-template', 'timeout-addendum'])
def test_current_continuation_still_rejects_changed_compose_go_recipe_or_proof(tmp_path, change, released_v015_root):
    root = released_v015_root
    review_bytes = (root / RELEASED_REVIEW).read_bytes()
    record = json.loads(review_bytes)
    for row in record['findings']:
        for name in row['evidence_sha256']:
            target = tmp_path / name
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / name, target)
    review_path = tmp_path / 'current-review.json'
    review_path.write_bytes(review_bytes)
    assert reviewed_findings([], review_path, tmp_path) == ([], [])
    if change == 'web-context':
        changed = tmp_path / 'compose.yaml'
        before = changed.read_bytes()
        after = before.replace(b'context: ./frontend', b'context: .', 1)
        assert before != after
    elif change == 'new-go-copy':
        changed = tmp_path / 'deployment/docker/Dockerfile.minio-20261112'
        after = changed.read_bytes() + b'COPY deployment/security /tmp/exposed-evidence\n'
    elif change == 'proof':
        changed = tmp_path / 'deployment/security/codeql-continuation-review-20261112.json'
        after = changed.read_bytes() + b'\n'
    elif change == 'addendum':
        changed = tmp_path / record['minio_module_info_addendum']['path']
        after = changed.read_bytes() + b'\n'
    elif change == 'pom':
        changed = tmp_path / 'business-backend/pom.xml'
        before = changed.read_bytes()
        after = before.replace(b'<tomcat.version>11.0.27</tomcat.version>', b'<tomcat.version>11.0.25</tomcat.version>')
        assert before != after
    elif change == 'tomcat-addendum':
        changed = tmp_path / record['tomcat_patch_addendum']['path']
        after = changed.read_bytes() + b'\n'
    elif change == 'license-mode':
        changed = tmp_path / 'deployment/docker/Dockerfile.grafana-20261112'
        before = changed.read_bytes()
        after = before.replace(b'RUN chmod 0755 ', b'RUN chmod 0777 ', 1)
        assert before != after
    elif change == 'license-file':
        changed = tmp_path / 'deployment/security/go-stdlib-20261112-evidence/Go-LICENSE'
        after = changed.read_bytes() + b'\n'
    elif change == 'license-addendum':
        changed = tmp_path / record['grafana_license_directory_addendum']['path']
        after = changed.read_bytes() + b'\n'
    else:
        names = {'grafana-recipe': 'deployment/docker/Dockerfile.grafana-20261112',
                 'stable-helper': 'deployment/vendors/grafana-20261110/prepare_stable_graphs_20261112.py',
                 'original-capture': 'deployment/vendors/grafana-20261107/capture_graphs.py',
                 'plugin-inventory': 'deployment/vendors/grafana-20261107/plugin-modules.json',
                 'stable-addendum': record['grafana_stable_graphs_addendum']['path'],
                 'backend-recipe': 'business-backend/Dockerfile',
                 'backend-benign': 'business-backend/runtime/backend_busybox_benign.py',
                 'backend-ignore': '.dockerignore',
                 'backend-addendum': record['backend_busybox_addendum']['path'],
                 'backend-transport-checker': 'scripts/check_backend_busybox_20261113.py',
                 'backend-transport-profile': 'deployment/security/backend-busybox-20261115-transport-profile.json',
                 'backend-transport-producer': 'scripts/prepare_backend_busybox_transport_20261115.py',
                 'backend-transport-tests': 'tests/test_backend_busybox_transport_20261115.py',
                 'minio-native-recipe': 'deployment/docker/Dockerfile.minio-20261113',
                 'minio-source-lock': 'deployment/security/minio-os-20261113/source.lock.json',
                 'minio-collector': 'scripts/collect_minio_os_native_20261113.py',
                 'minio-default-local': 'scripts/local.py',
                 'minio-default-inventory': 'scripts/runtime_ci_inventory.py',
                 'minio-workflow': '.github/workflows/security.yml',
                 'cloud-build-overlay': 'deployment/compose/compose.cloud.backend-build.yaml',
                 'cloud-preflight': 'scripts/check_production_config.py',
                 'native-defaults-addendum': record['native_defaults_addendum']['path'],
                 'timeout-template': '.env.example',
                 'timeout-addendum': record['search_timeout_defaults_addendum']['path']}
        changed = tmp_path / names[change]
        after = changed.read_bytes() + b'\n'
    changed.write_bytes(after)
    with pytest.raises(ValueError, match='reviewed source or proof changed'):
        reviewed_findings([], review_path, tmp_path)


def test_agent_current_codeql_record_preserves_original_identities_and_exact_bound_sources(active_review_original_history):
    root = active_review_original_history
    old = json.loads((root / CURRENT_REVIEW).read_bytes())
    new = json.loads((root / ACTIVE_REVIEW).read_bytes())
    continuation = new["agent_current_20261224"]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(
        (root / CURRENT_REVIEW).read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    expected = {}
    for index, (before, after) in enumerate(zip(old["findings"], new["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        old_bound, new_bound = before["evidence_sha256"], after["evidence_sha256"]
        assert old_bound.keys() == new_bound.keys()
        if old_bound != new_bound:
            expected[index] = {p: {"before_sha256": h, "after_sha256": new_bound[p]}
                               for p, h in old_bound.items() if h != new_bound[p]}
    assert expected == {3: continuation["binding_changes"]}
    assert set(expected[3]) == {".github/workflows/security.yml",
                               "scripts/check_agent_full_scope.py", "tests/test_fs_workflow_gate.py"}
    assert reviewed_findings([], root / ACTIVE_REVIEW, root) == ([], [])


def test_privacy_current_review_preserves_original_identities_and_current_source_bindings(active_review_original_history):
    # Actual current projection validation is performed by the quality entry
    # before it opens this proof-only historical test view. Both CodeQL jobs
    # separately consume their real current SARIF and verify that same source.
    root = Path(__file__).resolve().parents[1]
    old = json.loads((active_review_original_history / ACTIVE_REVIEW).read_bytes())
    new = json.loads((root / 'deployment/security/codeql-reviewed-findings-20261224-privacy-current.json').read_bytes())
    manifest_path = root / 'deployment/security/historical-evidence-projections.json'
    manifest = json.loads(manifest_path.read_bytes())
    historical = {row['path'] for row in manifest['entries'] if row['historical_verifier_may_need_original']}
    assert new['historical_projection_manifest_sha256'] == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    continuation = new['privacy_historical_continuation_20261224']
    assert continuation['prior_exact_review']['sha256'] == hashlib.sha256(
        (active_review_original_history / ACTIVE_REVIEW).read_bytes()).hexdigest()
    assert continuation['severity_threshold'] == 7.0
    assert continuation['risk_acceptance'] is continuation['new_findings_exempted'] is False
    assert continuation['final_codeql_gate_claimed'] is False
    # b42 is the actual earlier privacy candidate, not the moving current tree.
    prior = 'b42c1a7e84518caddea07ff9932087d322dd7090'
    assert subprocess.check_output(['git', 'rev-parse', prior + '^{tree}'], cwd=root).decode().strip() == (
        '815670123fcb8a877b33745d0c7b9c407a05ffa5')
    subprocess.run(['git', 'merge-base', '--is-ancestor', prior, 'HEAD'], cwd=root, check=True)
    names = sorted({name for row in new['findings'] for name in row['evidence_sha256']
                    if name not in row['historical_evidence_paths']})
    request = ("".join(prior + ":" + name + "\n" for name in names)).encode("utf-8")
    raw = subprocess.check_output(["git", "cat-file", "--batch"], input=request, cwd=root)
    stream = io.BytesIO(raw)
    previous_sources = {}
    for name in names:
        header = stream.readline().decode("ascii").split()
        assert len(header) == 3 and len(header[0]) == 40 and header[1] == "blob"
        size = int(header[2])
        data = stream.read(size)
        assert len(data) == size and stream.read(1) == b"\n"
        previous_sources[name] = hashlib.sha256(data).hexdigest()
    assert not stream.read(1) and set(previous_sources) == set(names)
    changed = {}
    for i, (before, after) in enumerate(zip(old['findings'], new['findings'], strict=True)):
        assert {k: v for k, v in before.items() if k != 'evidence_sha256'} == {
            k: v for k, v in after.items() if k not in {'evidence_sha256', 'historical_evidence_paths'}}
        old_map, new_map = before['evidence_sha256'], after['evidence_sha256']
        assert old_map.keys() == new_map.keys()
        assert set(after['historical_evidence_paths']) == historical & old_map.keys()
        assert after['identity']['path'] not in after['historical_evidence_paths']
        if old_map != new_map:
            changed[str(i)] = {p: {'before_sha256': h, 'after_sha256': new_map[p]}
                               for p, h in old_map.items() if h != new_map[p]}
        for name, digest in new_map.items():
            actual = (hashlib.sha256((root / name).read_bytes()).hexdigest()
                      if name in after['historical_evidence_paths'] else previous_sources[name])
            assert actual == digest
    assert changed == continuation['current_source_binding_changes']
    assert set(changed['3']) == {'.github/workflows/ci.yml', '.github/workflows/security.yml',
                                 'tests/test_fs_workflow_gate.py',
                                 'scripts/runtime_ci_inventory.py',
                                 'scripts/check_grafana_source_scan_20261121.py'}


def test_followup_current_codeql_record_binds_actual_current_sources_and_keeps_all_identities():
    root = Path(__file__).resolve().parents[1]
    previous_path = root / "deployment/security/codeql-reviewed-findings-20261224-privacy-current.json"
    current_path = root / "deployment/security/codeql-reviewed-findings-20261224-privacy-followup-current.json"
    previous = json.loads(previous_path.read_bytes())
    current = json.loads(current_path.read_bytes())
    continuation = current["privacy_ci_repair_continuation_20261224"]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    assert current["historical_projection_manifest_sha256"] == previous["historical_projection_manifest_sha256"]
    assert current["privacy_historical_continuation_20261224"] == previous["privacy_historical_continuation_20261224"]
    # The previous exact current record remains evidence of its actual older candidate.
    prior_revision = "bbdf0fa55013cc24fcf365e0ba1ec003655eb6e6"
    assert subprocess.check_output(["git", "rev-parse", prior_revision + "^{tree}"], cwd=root).decode().strip() == (
        "0f484389c641c1ac75827e76384f7fb596627001")
    subprocess.run(["git", "merge-base", "--is-ancestor", prior_revision, "HEAD"], cwd=root, check=True)
    historical_changed = {name for row in current["findings"] for name in row["evidence_sha256"]
                          if name not in row["historical_evidence_paths"]}
    historic_names = sorted(historical_changed)
    request = ("".join(prior_revision + ":" + name + "\n" for name in historic_names)).encode("utf-8")
    raw = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root, input=request)
    stream = io.BytesIO(raw)
    historic_sha256 = {}
    for name in historic_names:
        header = stream.readline().decode("ascii").split()
        assert len(header) == 3 and len(header[0]) == 40 and header[1] == "blob"
        size = int(header[2])
        data = stream.read(size)
        assert len(data) == size and stream.read(1) == b"\n"
        historic_sha256[name] = hashlib.sha256(data).hexdigest()
    assert not stream.read(1) and set(historic_sha256) == historical_changed
    changed = {}
    for i, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        assert before["evidence_sha256"].keys() == after["evidence_sha256"].keys()
        for name, digest in after["evidence_sha256"].items():
            actual = (historic_sha256[name] if name in historical_changed else
                      hashlib.sha256((root / name).read_bytes()).hexdigest())
            assert actual == digest
            old_digest = before["evidence_sha256"][name]
            if old_digest != digest:
                assert name not in after["historical_evidence_paths"]
                changed.setdefault(str(i), {})[name] = {"before_sha256": old_digest, "after_sha256": digest}
    assert changed == continuation["current_source_binding_changes"]
    assert set(changed) == {"3"}
    assert set(changed["3"]) == {'.github/workflows/security.yml', 'scripts/check_agent_full_scope.py', 'scripts/check_grafana_source_scan_20261121.py', 'scripts/ci_reviewed_image_cache.py', 'tests/test_fs_workflow_gate.py'}


def test_sqlite_source_current_codeql_review_preserves_exact_identities_and_current_bindings():
    root = Path(__file__).resolve().parents[1]
    previous_path = root / "deployment/security/codeql-reviewed-findings-20261224-privacy-followup-current.json"
    current_path = root / "deployment/security/codeql-reviewed-findings-20261225-sqlite-source-current.json"
    previous = json.loads(previous_path.read_bytes())
    current = json.loads(current_path.read_bytes())
    continuation = current["sqlite_verified_source_continuation_20261225"]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    for key in previous.keys() - {"findings"}:
        assert current[key] == previous[key]
    prior_revision = "348deae83b182d7ef589752b086f94c85b9771df"
    assert subprocess.check_output(["git", "rev-parse", prior_revision + "^{tree}"], cwd=root).decode().strip() == (
        "bccd26368cf726347a5276d46fed175279b9d9ce")
    subprocess.run(["git", "merge-base", "--is-ancestor", prior_revision, "HEAD"], cwd=root, check=True)
    historical_changed = {name for row in current["findings"] for name in row["evidence_sha256"]
                          if name not in row["historical_evidence_paths"]}
    historic_names = sorted(historical_changed)
    request = ("".join(prior_revision + ":" + name + "\n" for name in historic_names)).encode("utf-8")
    raw = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root, input=request)
    stream = io.BytesIO(raw)
    historic_sha256 = {}
    for name in historic_names:
        header = stream.readline().decode("ascii").split()
        assert len(header) == 3 and len(header[0]) == 40 and header[1] == "blob"
        size = int(header[2])
        data = stream.read(size)
        assert len(data) == size and stream.read(1) == b"\n"
        historic_sha256[name] = hashlib.sha256(data).hexdigest()
    assert not stream.read(1) and set(historic_sha256) == historical_changed
    changed = {}
    for i, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        assert before["evidence_sha256"].keys() == after["evidence_sha256"].keys()
        for name, digest in after["evidence_sha256"].items():
            actual = (historic_sha256[name] if name in historical_changed else
                      hashlib.sha256((root / name).read_bytes()).hexdigest())
            assert actual == digest
            old_digest = before["evidence_sha256"][name]
            if old_digest != digest:
                assert name not in after["historical_evidence_paths"]
                changed.setdefault(str(i), {})[name] = {"before_sha256": old_digest, "after_sha256": digest}
    assert changed == continuation["current_source_binding_changes"]
    assert set(changed) == {"3"}
    assert set(changed["3"]) == {".github/workflows/security.yml", "scripts/check_agent_full_scope.py",
                                  "tests/test_fs_workflow_gate.py"}


def test_official_source_maintenance_current_codeql_review_preserves_exact_identities_and_current_bindings():
    root = Path(__file__).resolve().parents[1]
    previous_path = root / "deployment/security/codeql-reviewed-findings-20261225-sqlite-source-current.json"
    current_path = root / "deployment/security/codeql-reviewed-findings-20261225-source-maintenance-current.json"
    previous = json.loads(previous_path.read_bytes())
    current = json.loads(current_path.read_bytes())
    continuation = current["official_source_maintenance_continuation_20261225"]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    for key in previous.keys() - {"findings"}:
        assert current[key] == previous[key]
    # The last actual published-main source-maintenance review remains a
    # historical exact S proof, not approval of the new runtime source.
    prior_revision = "5c7614977ec7d97b5d536e204c317fc5214ae60c"
    assert subprocess.check_output(["git", "rev-parse", prior_revision + "^{tree}"], cwd=root).decode().strip() == (
        "3a023693b0c2bf6e3e7a2326f08acb9d206151d6")
    subprocess.run(["git", "merge-base", "--is-ancestor", prior_revision, "HEAD"], cwd=root, check=True)
    historical_changed = {name for row in current["findings"] for name in row["evidence_sha256"]
                          if name not in row["historical_evidence_paths"]}
    historic_names = sorted(historical_changed)
    request = ("".join(prior_revision + ":" + name + "\n" for name in historic_names)).encode("utf-8")
    raw = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root, input=request)
    stream = io.BytesIO(raw)
    historic_sha256 = {}
    for name in historic_names:
        header = stream.readline().decode("ascii").split()
        assert len(header) == 3 and len(header[0]) == 40 and header[1] == "blob"
        size = int(header[2])
        data = stream.read(size)
        assert len(data) == size and stream.read(1) == b"\n"
        historic_sha256[name] = hashlib.sha256(data).hexdigest()
    assert not stream.read(1) and set(historic_sha256) == historical_changed
    changed = {}
    for i, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        assert before["evidence_sha256"].keys() == after["evidence_sha256"].keys()
        for name, digest in after["evidence_sha256"].items():
            actual = (historic_sha256[name] if name in historical_changed else
                      hashlib.sha256((root / name).read_bytes()).hexdigest())
            assert actual == digest
            old_digest = before["evidence_sha256"][name]
            if old_digest != digest:
                assert name not in after["historical_evidence_paths"]
                changed.setdefault(str(i), {})[name] = {"before_sha256": old_digest, "after_sha256": digest}
    assert changed == continuation["current_source_binding_changes"]
    assert set(changed) == {"3"}
    assert set(changed["3"]) == {".github/workflows/security.yml", "scripts/check_agent_full_scope.py",
                                  "tests/test_fs_workflow_gate.py"}

GRYPE_REVIEW_CHANGES = {
    ".github/workflows/security.yml", "scripts/run_history_aware_quality.py", "tests/test_fs_workflow_gate.py",
    "tests/test_codeql_results.py", "scripts/go_native_database_transport_20261112.py",
}


def test_official_runtime_review_keeps_exact_prior_findings_and_reviewed_sources():
    root = Path(__file__).resolve().parents[1]
    previous_path = root / "deployment/security/codeql-reviewed-findings-20261225-source-maintenance-current.json"
    current_path = root / "deployment/security/codeql-reviewed-findings-20261226-official-runtime-current.json"
    previous = json.loads(previous_path.read_bytes())
    current = json.loads(current_path.read_bytes())
    continuation = current["official_runtime_continuation_20261226"]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    for key in previous.keys() - {"findings"}:
        assert current[key] == previous[key]
    revision = "085b7f13b6a8cde537023e47d28b7ed582fbe1f3"
    assert subprocess.check_output(["git", "rev-parse", revision + "^{tree}"], cwd=root).decode().strip() == (
        "998306aa95a10110936d5d181491f07f20bec000")
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], cwd=root, check=True)
    changed, added = {}, {}
    expected_new = {
        'business-backend/runtime/wolfi-backend-jre-manifest.json',
        'business-backend/runtime/wolfi-backend-packages.lock.json',
        'business-backend/runtime/wolfi-backend.apko.yaml',
        'business-backend/runtime/wolfi_backend_build.py',
        'deployment/security/backend-wolfi-runtime.json',
        'scripts/check_backend_wolfi_runtime.py',
        'tests/test_backend_wolfi_integration.py',
        'tests/test_backend_wolfi_runtime.py',
        'business-backend/runtime/HealthProbe.java',
        'business-backend/runtime/HealthProbeTest.java',
        'deployment/compose/compose.performance.yaml',
        'deployment/vendors/gosu/fake-git.sh',
        'deployment/vendors/gosu/fake-git.LICENSE',
        'deployment/vendors/gosu/source.lock.json',
        'frontend/.dockerignore',
        'frontend/docker/nginx-main.conf',
        'frontend/docker/web-entrypoint.sh',
        'frontend/docker/wolfi-packages.lock.json',
        'frontend/docker/wolfi.apko.yaml',
        'frontend/docker/wolfi_build.py',
        'frontend/docker/web_health_probe.go',
        'frontend/docker/web_health_probe_test.go',
        'frontend/docker/web_health_probe_go_licenses.sha256',
        'frontend/docker/apko-source-tool-signature.json',
        'scripts/check_web_wolfi_scope.py',
        'scripts/publish_application_packages.py',
        'scripts/verify_runtime_source.py',
        'scripts/run_history_aware_quality.py',
        'tests/test_backend_busybox_20261113.py',
        'tests/test_web_wolfi_build.py',
        'tests/test_web_wolfi_scope.py',
        'tests/test_web_runtime_source_contract.py',
        'tests/test_application_package_publication.py',
        'tests/test_codeql_results.py',
    }
    for i, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        before_map, after_map = before["evidence_sha256"], after["evidence_sha256"]
        assert before_map.keys() <= after_map.keys()
        for name, digest in after_map.items():
            if name in GRYPE_REVIEW_CHANGES | SCOPE_REVIEW_CHANGES | WORKSPACE_REVIEW_CHANGES | BUILD_REVIEW_CHANGES | KEYCLOAK_REVIEW_CHANGES | MILVUS_CURL_REVIEW_CHANGES | INPUT_REVIEW_CHANGES | BUILD_RELOCATIONS.keys():
                content = subprocess.check_output(["git", "show", revision + ":" + name], cwd=root)
            else:
                content = (root / name).read_bytes()
            assert hashlib.sha256(content).hexdigest() == digest
            if name not in before_map:
                assert name not in after["historical_evidence_paths"]
                added.setdefault(str(i), {})[name] = digest
            elif before_map[name] != digest:
                assert name not in after["historical_evidence_paths"]
                changed.setdefault(str(i), {})[name] = {"before_sha256": before_map[name], "after_sha256": digest}
    assert changed == continuation["current_source_binding_changes"]
    assert added == continuation["additional_strict_current_source_bindings"]
    assert set(changed) == set(added) == {"3"}
    assert set(changed["3"]) == {".github/workflows/security.yml", "business-backend/Dockerfile",
        "compose.yaml", "deployment/compose/compose.cloud.yaml", "frontend/Dockerfile",
        "scripts/runtime_ci_inventory.py", "tests/test_fs_workflow_gate.py",
        "scripts/check_agent_full_scope.py", "deployment/docker/Dockerfile.postgres"}
    assert set(added["3"]) == expected_new


SCOPE_REVIEW_CHANGES = {
    ".github/workflows/security.yml", "scripts/run_history_aware_quality.py", "tests/test_fs_workflow_gate.py",
    "tests/test_codeql_results.py", "scripts/check_agent_full_scope.py", "backend/research/graph.py",
}
SCOPE_REVIEW_ADDITIONS = {
    "tests/research/test_research_performance.py", "tests/test_agent_full_scope.py",
    "tests/test_agent_native_packages.py", "tests/test_agent_native_file_inventory.py",
    "deployment/security/agent-20261226-research-scope-evidence.json",
    "deployment/security/agent-20261226-research-scope-profile.json",
}


def test_grype_archive_review_binds_both_versions_without_changing_prior_findings():
    check_exact_continuation(
        "official-runtime", "grype-archive", "grype_archive_continuation_20261226",
        GRYPE_REVIEW_CHANGES, {"tests/test_native_database_preparation.py"},
        revision="65010fcb09926bda0a0260660227902854262875",
    )


def test_research_scope_review_preserves_prior_findings_and_binds_active_sources():
    check_exact_continuation(
        "grype-archive", "research-scope", "research_scope_continuation_20261226",
        SCOPE_REVIEW_CHANGES, SCOPE_REVIEW_ADDITIONS,
        revision="5e7549fad41bfb00e3224c08fa1043196caf6832",
    )


SEARCH_REVIEW_CHANGES = {
    ".github/workflows/security.yml", "scripts/check_agent_full_scope.py", "scripts/run_history_aware_quality.py",
    "tests/test_fs_workflow_gate.py", "tests/test_codeql_results.py", "tests/test_agent_full_scope.py",
    "tests/test_agent_native_packages.py", "tests/test_agent_native_file_inventory.py",
}


def test_search_profile_binds_active_sources_and_preserves_all_previous_findings():
    check_exact_continuation(
        "research-scope", "search-stop", "search_stop_continuation_20261227", SEARCH_REVIEW_CHANGES,
        {"backend/infrastructure/providers.py", "deployment/security/agent-20261227-search-stop-evidence.json",
         "deployment/security/agent-20261227-search-stop-profile.json"},
        revision="1f673683e3a85bb2d00ae3b926c2b3d0afc3cccf",
    )


WORKSPACE_REVIEW_CHANGES = {
    ".github/workflows/security.yml", "scripts/run_history_aware_quality.py", "tests/test_fs_workflow_gate.py",
    "tests/test_codeql_results.py", "frontend/src/App.vue",
}


def test_workspace_review_binds_active_sources_and_preserves_all_previous_findings():
    check_exact_continuation(
        "search-stop", "workspace", "workspace_continuation_20261227", WORKSPACE_REVIEW_CHANGES,
        {"frontend/e2e/research-context.e2e.ts"},
        revision="35194714f91d6b8f7bff1a01055b05a51050af6b",
    )


def check_exact_continuation(previous_name, current_name, review_key, expected_changes, expected_additions, *, revision=None):
    root = Path(__file__).resolve().parents[1]
    if revision:
        trees = {
            "35194714f91d6b8f7bff1a01055b05a51050af6b": "a75681d8e9507a3e21ff95e36f866a9b9dba00fb",
            "1f673683e3a85bb2d00ae3b926c2b3d0afc3cccf": "305b2e008a4714864eb24f0eed58bc5b337a044d",
            "65010fcb09926bda0a0260660227902854262875": "12e5de3f744b0dccf02845bc83b7bbe3c3c45aee",
            "5e7549fad41bfb00e3224c08fa1043196caf6832": "8bb3e639697268307e15b8cd5636256b7a026766",
        }
        assert subprocess.check_output(["git", "rev-parse", revision + "^{tree}"], cwd=root).decode().strip() == trees[revision]
        subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], cwd=root, check=True)
    def review_path(name):
        date = "20261227" if name in {"search-stop", "workspace"} else "20261226"
        return root / f"deployment/security/codeql-reviewed-findings-{date}-{name}-current.json"

    previous_path = review_path(previous_name)
    current_path = review_path(current_name)
    previous = json.loads(previous_path.read_bytes())
    current = json.loads(current_path.read_bytes())
    continuation = current[review_key]
    assert continuation["prior_exact_review"]["sha256"] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    for key in previous.keys() - {"findings"}:
        assert current[key] == previous[key]
    changed, added = {}, {}
    for i, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"}
        prior, active = before["evidence_sha256"], after["evidence_sha256"]
        assert prior.keys() <= active.keys()
        for name, digest in active.items():
            if revision and name in SCOPE_REVIEW_CHANGES | SEARCH_REVIEW_CHANGES | WORKSPACE_REVIEW_CHANGES | BUILD_REVIEW_CHANGES | KEYCLOAK_REVIEW_CHANGES | MILVUS_CURL_REVIEW_CHANGES | INPUT_REVIEW_CHANGES | BUILD_RELOCATIONS.keys():
                content = subprocess.check_output(["git", "show", revision + ":" + name], cwd=root)
            else:
                content = (root / name).read_bytes()
            assert hashlib.sha256(content).hexdigest() == digest
            if prior.get(name) != digest:
                assert name not in after["historical_evidence_paths"]
                if name in prior:
                    changed.setdefault(str(i), {})[name] = {"before_sha256": prior[name], "after_sha256": digest}
                else:
                    added.setdefault(str(i), {})[name] = digest
    assert changed == continuation["current_source_binding_changes"]
    assert added == continuation["additional_strict_current_source_bindings"]
    assert set(changed) == set(added) == {"3"}
    assert set(changed["3"]) == expected_changes
    assert set(added["3"]) == expected_additions


BUILD_RELOCATIONS = {
    "Dockerfile": "backend/Dockerfile",
}
BUILD_REVIEW_CHANGES = {
    "backend/Dockerfile", "tests/test_agent_full_scope.py",
    "frontend/src/App.vue", "frontend/e2e/research-context.e2e.ts",
    "deployment/compose/compose.cloud.yaml", "deployment/compose/compose.performance.yaml",
    ".dockerignore", ".gitattributes", ".github/actions/milvus-native/action.yml",
    ".github/workflows/ci.yml", ".github/workflows/rag-quality.yml", ".github/workflows/security.yml",
    "frontend/docker/wolfi_build.py", "tests/test_web_wolfi_build.py",
    "compose.yaml", "scripts/check_agent_full_scope.py", "scripts/check_ci_evaluation_budget.py",
    "scripts/check_grafana_source_scan_20261121.py",
    "scripts/local.py", "scripts/run_history_aware_quality.py",
    "scripts/runtime_ci_inventory.py", "scripts/verify_runtime_source.py", "tests/conftest.py",
    "tests/test_agent_native_packages.py",
    "tests/test_ci_compose_build.py", "tests/test_codeql_results.py", "tests/test_fs_workflow_gate.py",
}
BUILD_SUPPORT = {
    ".github/workflows/answer-quality.yml", "deployment/docker/Dockerfile.milvus",
    "scripts/build_milvus_legacy.py", "scripts/gateway_backport.py", "scripts/verify_components.py",
    "tests/test_local_delivery.py", "tests/test_package_version_defaults.py",
    "scripts/build_ci_image.py", "tests/test_fetch_approved_image.py", "tests/test_milvus_packaging.py",
    "scripts/check_tempo_app_exact1.py", "tests/test_tempo_app_exact1.py", "tests/test_source_gate_cli_20261115.py",
    "tests/test_grafana_source_candidate4.py", "scripts/build_grafana_20261211.py",
    "scripts/check_artifact_source_reuse.py", "scripts/image_disposition.py", "scripts/grafana_image_disposition.py",
    "tests/integration/test_verification_image.py", "tests/test_quality_evidence_reuse.py",
}


KEYCLOAK_REVIEW_CHANGES = {
    "compose.yaml", "deployment/docker/Dockerfile.keycloak",
    ".github/workflows/security.yml", "scripts/run_history_aware_quality.py",
    "tests/test_codeql_results.py", "tests/test_fs_workflow_gate.py",
}
KEYCLOAK_PREVIOUS_REVIEW = Path("deployment/security/codeql-reviewed-findings-20261227-build-entries-current.json")
KEYCLOAK_CURRENT_REVIEW = Path("deployment/security/codeql-reviewed-findings-20261228-keycloak-current.json")
KEYCLOAK_PREVIOUS_SOURCE = "ff5744ddaa7c6a49a07ad37a011f00314cbead8e"
KEYCLOAK_PREVIOUS_TREE = "e55a3e9634082f17321bfdac392fa92c50f5d12e"

MILVUS_CURL_REVIEW_CHANGES = {
    "scripts/build_milvus_legacy.py", "tests/test_milvus_packaging.py",
    ".github/actions/milvus-native/action.yml", ".github/workflows/security.yml",
    "scripts/run_history_aware_quality.py", "tests/test_codeql_results.py", "tests/test_fs_workflow_gate.py",
}
MILVUS_CURL_PREVIOUS_SOURCE = "82a6f2a08b36bf5c6ccb0d6b49cea2a0d7d80a37"
MILVUS_CURL_PREVIOUS_TREE = "22f888b0d7950b3b1a464d65fc959a0a1f6a276e"
MILVUS_CURL_CURRENT_REVIEW = Path("deployment/security/codeql-reviewed-findings-20261229-milvus-jammy-curl-current.json")
MILVUS_CURL_PROVENANCE = "deployment/vendors/milvus/jammy-curl-20261228/source.lock.json"


def assert_keycloak_previous_source(root):
    assert subprocess.check_output(
        ["git", "rev-parse", KEYCLOAK_PREVIOUS_SOURCE + "^{tree}"], cwd=root,
    ).decode().strip() == KEYCLOAK_PREVIOUS_TREE
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", KEYCLOAK_PREVIOUS_SOURCE, "HEAD"],
        cwd=root, check=True,
    )


def test_current_build_review_preserves_exact_identities_and_all_previous_inputs():
    root = Path(__file__).resolve().parents[1]
    prior = "deployment/security/codeql-reviewed-findings-20261227-workspace-current.json"
    active = "deployment/security/codeql-reviewed-findings-20261227-build-entries-current.json"
    raw = (root / prior).read_bytes()
    previous = json.loads(raw)
    current = json.loads((root / active).read_bytes())
    assert current.pop("build_entry_review") == {
        "previous": prior, "revision": "35194714f91d6b8f7bff1a01055b05a51050af6b",
        "previous_sha256": hashlib.sha256(raw).hexdigest(), "relocations": BUILD_RELOCATIONS,
        "severity_threshold": 7.0, "risk_acceptance": False, "new_findings_exempted": False,
        "new_real_codeql_scan_required": True, "final_codeql_gate_claimed": False,
    }
    old = previous["findings"][3]["evidence_sha256"]
    actual = current["findings"][3].pop("evidence_sha256")
    current["findings"][3]["evidence_sha256"] = old
    assert current == previous
    expected = {BUILD_RELOCATIONS.get(name, name): value for name, value in old.items()}
    assert len(expected) == len(old)
    assert actual.keys() == expected.keys() | BUILD_SUPPORT
    assert {key for key in expected if actual[key] != expected[key]} == BUILD_REVIEW_CHANGES
    assert not set(previous["findings"][3]["historical_evidence_paths"]) & (BUILD_REVIEW_CHANGES | BUILD_SUPPORT)
    assert_keycloak_previous_source(root)
    assert (root / active).read_bytes() == subprocess.check_output(
        ["git", "show", KEYCLOAK_PREVIOUS_SOURCE + ":" + active], cwd=root,
    )
    for name, digest in actual.items():
        if name in KEYCLOAK_REVIEW_CHANGES | MILVUS_CURL_REVIEW_CHANGES | INPUT_REVIEW_CHANGES:
            content = subprocess.check_output(
                ["git", "show", KEYCLOAK_PREVIOUS_SOURCE + ":" + name], cwd=root,
            )
        else:
            content = (root / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == digest



def keycloak_actual_review_context(proof_root):
    from scripts.current_historical_profiles import _QUALITY_PROOF
    from scripts.historical_evidence import project_history

    context = _QUALITY_PROOF.get()
    if context is None:
        actual = proof_root.resolve()
        history = project_history(actual)
    else:
        assert context.proof_root == proof_root.resolve()
        actual, history = context.source_root, context.history
    assert history.root == actual
    return actual, history


def test_keycloak_current_review_preserves_exact_history_and_all_current_bindings(tmp_path):
    root = Path(__file__).resolve().parents[1]
    assert_keycloak_previous_source(root)
    prior_bytes = (root / KEYCLOAK_PREVIOUS_REVIEW).read_bytes()
    assert prior_bytes == subprocess.check_output(
        ["git", "show", KEYCLOAK_PREVIOUS_SOURCE + ":" + KEYCLOAK_PREVIOUS_REVIEW.as_posix()],
        cwd=root,
    )
    previous = json.loads(prior_bytes)
    active_bytes = (root / KEYCLOAK_CURRENT_REVIEW).read_bytes()
    assert active_bytes == subprocess.check_output(
        ["git", "show", MILVUS_CURL_PREVIOUS_SOURCE + ":" + KEYCLOAK_CURRENT_REVIEW.as_posix()],
        cwd=root,
    )
    current = json.loads(active_bytes)
    continuation = current.pop("keycloak_dependency_maintenance_continuation_20261228")
    assert continuation["prior_exact_review"] == {
        "path": KEYCLOAK_PREVIOUS_REVIEW.as_posix(),
        "sha256": hashlib.sha256(prior_bytes).hexdigest(),
        "revision": KEYCLOAK_PREVIOUS_SOURCE,
        "tree": KEYCLOAK_PREVIOUS_TREE,
    }
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    assert {k: v for k, v in current.items() if k != "findings"} == {
        k: v for k, v in previous.items() if k != "findings"
    }
    assert len(previous["findings"]) == len(current["findings"]) == 4
    changed = {}
    for index, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"
        }
        prior, active = before["evidence_sha256"], after["evidence_sha256"]
        assert prior.keys() == active.keys()
        for name, digest in active.items():
            if prior[name] != digest:
                assert name not in after["historical_evidence_paths"]
                changed.setdefault(str(index), {})[name] = {
                    "before_sha256": prior[name], "after_sha256": digest,
                }
                historic = subprocess.check_output(
                    ["git", "show", KEYCLOAK_PREVIOUS_SOURCE + ":" + name], cwd=root,
                )
                assert hashlib.sha256(historic).hexdigest() == prior[name]
                content = subprocess.check_output(
                    ["git", "show", MILVUS_CURL_PREVIOUS_SOURCE + ":" + name], cwd=root,
                )
                assert hashlib.sha256(content).hexdigest() == digest
    assert changed == continuation["current_source_binding_changes"]
    assert set(changed) == {"3"} and set(changed["3"]) == KEYCLOAK_REVIEW_CHANGES
    actual, history = keycloak_actual_review_context(root)
    # The previously active proof must not approve a changed current source.
    findings, _, _ = reviewed_example(tmp_path)
    with pytest.raises(ValueError, match="reviewed source or proof changed"):
        reviewed_findings(findings, actual / KEYCLOAK_CURRENT_REVIEW, actual, history=history)


INPUT_PREVIOUS_SOURCE = "6b1592de8842275e91b3f9d6f3cde84c0e3b5567"
INPUT_PREVIOUS_TREE = "098eacbf162c81f74f6a98648757003fada5c715"
INPUT_CURRENT_REVIEW = Path("deployment/security/codeql-reviewed-findings-20270101-build-inputs-current.json")
INPUT_JAVA_CHANGES = {"business-backend/pom.xml"}
INPUT_BUILD_CHANGES = {
    "tests/test_backend_wolfi_integration.py",
    "deployment/security/backend-wolfi-runtime.json",
    "scripts/check_backend_wolfi_runtime.py",
    "tests/test_backend_wolfi_runtime.py",
    ".gitattributes",
    ".github/actions/milvus-native/action.yml",
    ".github/workflows/ci.yml",
    ".github/workflows/rag-quality.yml",
    ".github/workflows/security.yml",
    "backend/Dockerfile",
    "business-backend/Dockerfile",
    "compose.yaml",
    "deployment/docker/Dockerfile.keycloak",
    "deployment/docker/Dockerfile.postgres",
    "deployment/vendors/keycloak/zlib/source.lock.json",
    "frontend/Dockerfile",
    "scripts/build_grafana_20261211.py",
    "scripts/build_milvus_legacy.py",
    "scripts/check_agent_full_scope.py",
    "scripts/check_grafana_source_scan_20261121.py",
    "scripts/check_keycloak_zlib_20261113.py",
    "scripts/check_minio_os_20261113.py",
    "scripts/check_tempo_app_exact1.py",
    "scripts/ci_reviewed_image_cache.py",
    "scripts/gateway_backport.py",
    "scripts/run_history_aware_quality.py",
    "scripts/runtime_ci_inventory.py",
    "tests/test_agent_full_scope.py",
    "tests/test_agent_native_file_inventory.py",
    "tests/test_agent_native_packages.py",
    "tests/test_codeql_results.py",
    "tests/test_fetch_approved_image.py",
    "tests/test_fs_workflow_gate.py",
    "tests/test_local_delivery.py",
    "tests/test_milvus_packaging.py",
    "tests/test_native_database_preparation.py",
    "tests/test_tempo_app_exact1.py",
    "uv.lock",
}
INPUT_REVIEW_CHANGES = INPUT_JAVA_CHANGES | INPUT_BUILD_CHANGES


@pytest.mark.parametrize(
    "revision, tree, prior_path, active_path, key, changes, additions, historical",
    [
        (MILVUS_CURL_PREVIOUS_SOURCE, MILVUS_CURL_PREVIOUS_TREE, KEYCLOAK_CURRENT_REVIEW,
         MILVUS_CURL_CURRENT_REVIEW, "milvus_jammy_curl_maintenance_continuation_20261229",
         {"3": MILVUS_CURL_REVIEW_CHANGES}, {"3": {MILVUS_CURL_PROVENANCE}}, INPUT_PREVIOUS_SOURCE),
        (INPUT_PREVIOUS_SOURCE, INPUT_PREVIOUS_TREE, MILVUS_CURL_CURRENT_REVIEW,
         INPUT_CURRENT_REVIEW, "build_inputs_continuation_20270101",
         {"2": INPUT_JAVA_CHANGES, "3": INPUT_BUILD_CHANGES},
         {"3": {"deployment/vendors/milvus/jammy-glibc-20270102/source.lock.json"}}, None),
    ],
)
def test_exact_review_preserves_previous_findings_and_bindings(
    tmp_path, revision, tree, prior_path, active_path, key, changes, additions, historical,
):
    root = Path(__file__).resolve().parents[1]
    assert subprocess.check_output(
        ["git", "rev-parse", revision + "^{tree}"], cwd=root,
    ).decode().strip() == tree
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"],
                   cwd=root, check=True)
    previous_bytes = (root / prior_path).read_bytes()
    assert previous_bytes == subprocess.check_output(
        ["git", "show", revision + ":" + prior_path.as_posix()], cwd=root,
    )
    previous = json.loads(previous_bytes)
    active_bytes = (root / active_path).read_bytes()
    if historical:
        assert active_bytes == subprocess.check_output(
            ["git", "show", historical + ":" + active_path.as_posix()], cwd=root,
        )
    current = json.loads(active_bytes)
    continuation = current.pop(key)
    assert continuation["prior_exact_review"] == {
        "path": prior_path.as_posix(),
        "sha256": hashlib.sha256(previous_bytes).hexdigest(),
        "revision": revision, "tree": tree,
    }
    assert continuation["severity_threshold"] == 7.0
    assert continuation["risk_acceptance"] is continuation["new_findings_exempted"] is False
    assert continuation["final_codeql_gate_claimed"] is False
    assert continuation["new_real_codeql_scan_required"] is True
    assert {k: v for k, v in current.items() if k != "findings"} == {
        k: v for k, v in previous.items() if k != "findings"
    }
    assert len(current["findings"]) == len(previous["findings"]) == 4
    changed, added = {}, {}
    for index, (before, after) in enumerate(zip(previous["findings"], current["findings"], strict=True)):
        assert {k: v for k, v in before.items() if k != "evidence_sha256"} == {
            k: v for k, v in after.items() if k != "evidence_sha256"
        }
        prior, active = before["evidence_sha256"], after["evidence_sha256"]
        assert prior.keys() <= active.keys()
        for name, digest in active.items():
            if prior.get(name) == digest:
                continue
            assert name not in after["historical_evidence_paths"]
            content = (subprocess.check_output(["git", "show", historical + ":" + name], cwd=root)
                       if historical else (root / name).read_bytes())
            assert hashlib.sha256(content).hexdigest() == digest
            if name in prior:
                historic = subprocess.check_output(
                    ["git", "show", revision + ":" + name], cwd=root,
                )
                assert hashlib.sha256(historic).hexdigest() == prior[name]
                changed.setdefault(str(index), {})[name] = {
                    "before_sha256": prior[name], "after_sha256": digest,
                }
            else:
                added.setdefault(str(index), {})[name] = digest
    assert changed == continuation["current_source_binding_changes"]
    assert added == continuation["additional_strict_current_source_bindings"]
    assert {i: set(paths) for i, paths in changed.items()} == changes
    assert {i: set(paths) for i, paths in added.items()} == additions
    actual, history = keycloak_actual_review_context(root)
    findings, _, _ = reviewed_example(tmp_path)
    if historical:
        with pytest.raises(ValueError, match="reviewed source or proof changed"):
            reviewed_findings(findings, actual / active_path, actual, history=history)
        return
    assert reviewed_findings(
        findings, actual / active_path, actual, history=history,
    ) == ([], findings)


def test_build_input_review_rejects_actual_current_and_historical_digest_drift(tmp_path):
    root = Path(__file__).resolve().parents[1]
    actual, history = keycloak_actual_review_context(root)
    current = json.loads((actual / INPUT_CURRENT_REVIEW).read_bytes())
    previous = json.loads((actual / MILVUS_CURL_CURRENT_REVIEW).read_bytes())
    earlier = json.loads((actual / KEYCLOAK_CURRENT_REVIEW).read_bytes())
    assert reviewed_findings([], actual / INPUT_CURRENT_REVIEW, actual, history=history) == ([], [])
    for index, name in enumerate(("scripts/build_milvus_legacy.py", ".github/workflows/security.yml", "frontend/Dockerfile")):
        changed = deepcopy(current)
        prior = earlier if name == "scripts/build_milvus_legacy.py" else previous
        changed["findings"][3]["evidence_sha256"][name] = prior["findings"][3]["evidence_sha256"][name]
        path = tmp_path / f"changed-current-{index}.json"
        path.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(ValueError, match="reviewed source or proof changed"):
            reviewed_findings([], path, actual, history=history)
    changed = deepcopy(current)
    index, historical = next(
        (i, row["historical_evidence_paths"][0])
        for i, row in enumerate(changed["findings"]) if row.get("historical_evidence_paths")
    )
    changed["findings"][index]["evidence_sha256"][historical] = "0" * 64
    path = tmp_path / "changed-historical.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError):
        reviewed_findings([], path, actual, history=history)


def test_postgres_metadata_tool_uses_exact_licensed_immutable_source_bytes():
    root = Path(__file__).resolve().parents[1]
    vendored = root / "deployment/vendors/gosu"
    lock = json.loads((vendored / "source.lock.json").read_bytes())
    record = lock["metadata_tool_immutable_vendoring_20261226"]
    actual = (vendored / "fake-git.sh").read_bytes()
    license_bytes = (vendored / "fake-git.LICENSE").read_bytes()
    sha = "6ffaef5b0b820070c02253fb27bd07f62d1e501e757f71d8b501f1c8e17d828e"
    assert lock["metadata_tool_commit"] == record["commit"] == "aaa875961611764a86a21cf80c250929a7786179"
    assert record["root_tree"] == "9a5b363f9398300a9bb7cb2afc8070d6185807b5"
    assert lock["metadata_tool_sha256"] == record["source"]["sha256"] == sha == hashlib.sha256(actual).hexdigest()
    assert len(actual) == record["source"]["bytes"] == 5686
    assert hashlib.sha1(b"blob 5686\0" + actual, usedforsecurity=False).hexdigest() == (
        record["source"]["git_blob"]) == "e903608a7933e8b1936c960ca09f7daf35a13047"
    assert hashlib.sha256(license_bytes).hexdigest() == record["license"]["sha256"] == (
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")
    assert len(license_bytes) == record["license"]["bytes"] == 11358
    assert record["license"]["spdx"] == "Apache-2.0"
    assert b"\r" not in actual and b"\r" not in license_bytes
    assert hashlib.sha256(actual + b" ").hexdigest() != sha
    recipe = (root / "deployment/docker/Dockerfile.postgres").read_text(encoding="utf-8")
    copy = "COPY deployment/vendors/gosu/fake-git.sh /usr/local/bin/git"
    check = f"RUN printf '%s  %s\\n' '{sha}' /usr/local/bin/git | sha256sum -c -"
    assert recipe.count(copy) == recipe.count(check) == 1
    assert recipe.index(copy) < recipe.index(check) < recipe.index("chmod 0755 /usr/local/bin/git")
    assert "https://raw.githubusercontent.com/tianon/fake-git/" not in recipe
    assert "FAKEGIT_GO_REVISION=1.19 FAKEGIT_GO_SEMVER=v1.19.0" in recipe
    assert "go build -mod=readonly -trimpath -buildvcs=true" in recipe
    assert "COPY --from=build /out/gosu /usr/local/bin/gosu" in recipe
