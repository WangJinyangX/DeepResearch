import ast
from copy import deepcopy
from pathlib import Path
import shlex
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SELECTOR_FIXTURES = ROOT / 'tests/fixtures/grafana-fixed-20261107'
PROFILE_CONTRACTS = {
    'maintenance': ('check_grafana_active_source_retirement.py', {'--profile': 'maintenance'}, 'check_grafana_maintenance'),
    'fixed20261107': ('check_grafana_source_fixed_20261107.py', {}, 'check_grafana_release_20261107'),
    'grafana-source-20261110': ('check_grafana_source_scan_20261110.py', {}, 'check_grafana_source_build_20261110'),
    'grafana-source-20261112': ('check_grafana_source_scan_20261112.py', {}, 'check_grafana_source_build_20261112'),
    'grafana-source-20261114': ('check_grafana_source_scan_20261121.py', {}, 'check_grafana_source_build_20261114'),
    'grafana-source-20270102': ('check_grafana_source_scan_20261121.py', {}, 'check_grafana_source_build_20261114'),
}
BASE = '.cache/eval/'
SOURCE_READY = "always() && steps.source_scan.outcome == 'success'"


def source_job_steps(document):
    job = document['jobs']['dependency-and-image-scan']
    assert job.get('if') is None and not job.get('continue-on-error')
    return job['steps']


def source_steps(root=ROOT):
    source = root / '.github/workflows/security.yml'
    return source_job_steps(yaml.safe_load(source.read_text(encoding='utf-8')))


def assert_maven_preparation_contract(steps):
    setup_index, setup = next((i, step) for i, step in enumerate(steps)
                              if step.get('uses') == 'actions/setup-java@v5')
    resolves = [(i, step) for i, step in enumerate(steps)
                if step.get('working-directory') == 'business-backend']
    assert len(resolves) == 1
    resolve_index, resolve = resolves[0]
    producer_index = next(i for i, step in enumerate(steps) if step.get('id') == 'source_scan')
    assert setup_index < resolve_index < producer_index
    assert setup['with']['cache'] == 'maven'
    assert set(setup['with']['cache-dependency-path'].splitlines()) == {
        'business-backend/pom.xml', 'business-backend/maven-container-settings.xml'}
    assert resolve.get('if') is None and not resolve.get('continue-on-error')
    assert shlex.split(resolve['run']) == [
        'mvn', '-B', '--strict-checksums', '--settings', 'maven-container-settings.xml',
        '-Dmaven.artifact.threads=2', 'org.apache.maven.plugins:maven-dependency-plugin:3.11.0:resolve']


def test_source_scan_preparation_reuses_exact_maven_mirror_and_preserves_failure():
    import xml.etree.ElementTree as ET

    steps = source_steps()
    assert_maven_preparation_contract(steps)
    settings = ET.parse(ROOT / 'business-backend/maven-container-settings.xml')
    mirror = settings.find('{*}mirrors/{*}mirror')
    assert mirror is not None
    assert mirror.findtext('{*}mirrorOf') == 'central'
    assert mirror.findtext('{*}url') == 'https://maven-central.storage.googleapis.com/maven2/'


@pytest.mark.parametrize('mutation', ['ignored', 'skipped', 'unverified', 'prefix', 'old-version', 'fallback', 'cache'])
def test_maven_preparation_fail_closed_contract_rejects_weakened_steps(mutation):
    steps = deepcopy(source_steps())
    resolve = next(step for step in steps if step.get('working-directory') == 'business-backend')
    setup = next(step for step in steps if step.get('uses') == 'actions/setup-java@v5')
    if mutation == 'ignored':
        resolve['continue-on-error'] = True
    elif mutation == 'skipped':
        resolve['if'] = False
    elif mutation == 'unverified':
        resolve['run'] = resolve['run'].replace('--strict-checksums', '')
    elif mutation == 'prefix':
        resolve['run'] = resolve['run'].replace(
            'org.apache.maven.plugins:maven-dependency-plugin:3.11.0:resolve', 'dependency:resolve')
    elif mutation == 'old-version':
        resolve['run'] = resolve['run'].replace(':3.11.0:resolve', ':3.9.0:resolve')
    elif mutation == 'fallback':
        resolve['run'] += ' || true'
    else:
        setup['with']['cache-dependency-path'] = 'business-backend/pom.xml'
    with pytest.raises(AssertionError):
        assert_maven_preparation_contract(steps)


def assert_codeql_maven_resolution_contract(job):
    assert job.get('if') is None and not job.get('continue-on-error')
    assert job['env']['MAVEN_ARGS'].split() == [
        '--global-settings', '${{', 'github.workspace', '}}/business-backend/maven-container-settings.xml',
        '--strict-checksums', '-Dmaven.artifact.threads=2']
    steps = job['steps']
    checkout = next(s for s in steps if s.get('uses') == 'actions/checkout@v7')
    assert checkout.get('with', {}).get('fetch-depth') == 0
    setup = next(i for i, s in enumerate(steps) if s.get('uses') == 'actions/setup-java@v5')
    resolve = next(i for i, s in enumerate(steps) if s.get('working-directory') == 'business-backend')
    init = next(i for i, s in enumerate(steps) if s.get('uses') == 'github/codeql-action/init@v4')
    analyze = next(i for i, s in enumerate(steps) if s.get('uses') == 'github/codeql-action/analyze@v4')
    assert setup < resolve < init < analyze
    prep = steps[setup:resolve + 1] + [{'id': 'source_scan'}]
    assert_maven_preparation_contract(prep)
    assert steps[init]['with'] == {'languages': 'python,javascript-typescript,java-kotlin', 'build-mode': 'none'}
    assert not steps[init].get('continue-on-error') and not steps[analyze].get('continue-on-error')
    assert steps[init].get('if') is None and steps[analyze].get('if') is None
    assert any(step.get('run') == ('python scripts/check_codeql_results.py .cache/codeql --reviewed-findings '
                                    'deployment/security/codeql-reviewed-findings-20270101-build-inputs-current.json --verified-historical-evidence')
               and step.get('if') is None and not step.get('continue-on-error')
               for step in steps[analyze + 1:])


def test_codeql_uses_reviewed_maven_global_settings_without_overriding_generated_user_settings():
    doc = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_text(encoding='utf-8'))
    assert_codeql_maven_resolution_contract(doc['jobs']['source-analysis'])


@pytest.mark.parametrize('mutation', ['ignored', 'fallback', 'wrong-settings', 'no-checksums',
                                      'old-version', 'build-mode', 'shallow-history'])
def test_codeql_maven_resolution_contract_rejects_weakened_steps(mutation):
    doc = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_text(encoding='utf-8'))
    job = doc['jobs']['source-analysis']
    resolve = next(s for s in job['steps'] if s.get('working-directory') == 'business-backend')
    if mutation == 'ignored':
        resolve['continue-on-error'] = True
    elif mutation == 'old-version':
        resolve['run'] = resolve['run'].replace(':3.11.0:resolve', ':3.9.0:resolve')
    elif mutation == 'fallback':
        resolve['run'] += ' || true'
    elif mutation == 'wrong-settings':
        job['env']['MAVEN_ARGS'] = job['env']['MAVEN_ARGS'].replace('--global-settings', '--settings')
    elif mutation == 'no-checksums':
        job['env']['MAVEN_ARGS'] = job['env']['MAVEN_ARGS'].replace('--strict-checksums', '')
    elif mutation == 'shallow-history':
        next(s for s in job['steps'] if s.get('uses') == 'actions/checkout@v7')['with']['fetch-depth'] = 1
    else:
        next(s for s in job['steps'] if s.get('uses') == 'github/codeql-action/init@v4')['with']['build-mode'] = 'autobuild'
    with pytest.raises(AssertionError):
        assert_codeql_maven_resolution_contract(job)


def test_both_codeql_jobs_use_the_current_exact_review_without_bypass():
    doc = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_text(encoding='utf-8'))
    review = 'deployment/security/codeql-reviewed-findings-20270101-build-inputs-current.json'
    for job_name, directory in [('source-analysis', '.cache/codeql'),
                                ('source-analysis-bootstrap', '.cache/codeql-bootstrap')]:
        steps = doc['jobs'][job_name]['steps']
        checkout = next(s for s in steps if s.get('uses') == 'actions/checkout@v7')
        assert checkout.get('with', {}).get('fetch-depth') == 0
        analyze = next(i for i, step in enumerate(steps) if step.get('uses') == 'github/codeql-action/analyze@v4')
        gates = [(i, step) for i, step in enumerate(steps)
                 if step.get('run', '').startswith('python scripts/check_codeql_results.py ')]
        assert len(gates) == 1
        index, gate = gates[0]
        assert index > analyze and gate['run'] == (
            f'python scripts/check_codeql_results.py {directory} --reviewed-findings {review} --verified-historical-evidence')
        assert gate.get('if') is None and not gate.get('continue-on-error')


def selected_profile(root):
    # Read the owning inventory declaration without executing its authorization
    # or Docker boundaries before a proposed selector has been approved.
    tree = ast.parse((root / 'scripts/runtime_ci_inventory.py').read_text(encoding='utf8'))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'grafana_selection')
    profiles = [ast.literal_eval(value) for node in ast.walk(function) if isinstance(node, ast.Dict)
                for key, value in zip(node.keys, node.values) if isinstance(key, ast.Constant) and key.value == 'profile']
    assert len(profiles) == 1 and profiles[0] in PROFILE_CONTRACTS
    profile = profiles[0]
    consumer_alias = 'source_candidate' if profile.startswith('grafana-source-') else 'candidate'
    consumers = [alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == 'scripts'
                 for alias in node.names if alias.asname == consumer_alias]
    if profile == 'grafana-source-20270102':
        assert not consumers, 'Current inventory must not bypass the fixed historical proof adapter'
        loader = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name == 'load_grafana_source_profile')
        imports = [(node.module, alias.name, alias.asname) for node in ast.walk(loader)
                   if isinstance(node, ast.ImportFrom) for alias in node.names]
        assert imports == [('scripts.current_historical_profiles', 'load_exact_grafana_profile', None)]
        calls = [ast.unparse(node) for node in ast.walk(loader) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'load_exact_grafana_profile']
        assert calls == ['load_exact_grafana_profile(root)']
        adapter = ast.parse((root / 'scripts/current_historical_profiles.py').read_text(encoding='utf8'))
        fixed = next(node for node in adapter.body if isinstance(node, ast.FunctionDef)
                     and node.name == 'load_exact_grafana_profile')
        imports = [(node.module, alias.name, alias.asname) for node in ast.walk(fixed)
                   if isinstance(node, ast.ImportFrom) for alias in node.names]
        assert imports == [('scripts', PROFILE_CONTRACTS[profile][2], 'original')]
        calls = {ast.unparse(node) for node in ast.walk(fixed) if isinstance(node, ast.Call)}
        assert {'original.load_profile(root)', 'original.load_profile(proof.root)',
                'project_history(root)', 'historical_proof_view(history, originals)'} <= calls
    else:
        assert consumers == [PROFILE_CONTRACTS[profile][2]], 'Inventory profile and its exact consumer must agree'
    return profile


@pytest.mark.parametrize('change', ['wrong_adapter', 'wrong_original', 'raw_current'])
def test_current_inventory_rejects_wrong_historical_profile_consumer(tmp_path, change):
    for name in ('scripts/runtime_ci_inventory.py', 'scripts/current_historical_profiles.py'):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    assert selected_profile(tmp_path) == 'grafana-source-20270102'
    if change == 'wrong_adapter':
        path = tmp_path / 'scripts/runtime_ci_inventory.py'
        old = 'from scripts.current_historical_profiles import load_exact_grafana_profile'
        new = 'from scripts.current_historical_profiles import load_exact_legacy_source_scope'
    else:
        path = tmp_path / 'scripts/current_historical_profiles.py'
        if change == 'wrong_original':
            old = 'from scripts import check_grafana_source_build_20261114 as original'
            new = 'from scripts import check_grafana_source_build_20261110 as original'
        else:
            old = 'return original.load_profile(proof.root)'
            new = 'return original.load_profile(root)'
    text = path.read_text(encoding='utf8')
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding='utf8')
    with pytest.raises(AssertionError):
        selected_profile(tmp_path)


@pytest.fixture(scope='module', params=['maintenance', 'fixed20261107'])
def selected_workflow_root(request, tmp_path_factory):
    root = tmp_path_factory.mktemp('workflow-' + request.param)
    for name in ['compose.yaml', 'scripts/runtime_ci_inventory.py', '.github/workflows/ci.yml', '.github/workflows/security.yml']:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((SELECTOR_FIXTURES / 'selectors-before' / name).read_bytes())
    subprocess.run(['git', 'init'], cwd=root, check=True, capture_output=True)
    if request.param == 'fixed20261107':
        subprocess.run(['git', '-c', 'core.autocrlf=false', 'apply', str(SELECTOR_FIXTURES / 'activation.patch')],
                       cwd=root, check=True, capture_output=True)
    assert selected_profile(root) == request.param
    return root


def command(steps, script, *, artifact=None):
    cached_artifact = {'build_go_otel_security_20261114.py': 'grafana',
                       'build_minio_otel_20261115.py': 'minio'}.get(script)
    if cached_artifact is not None:
        cached = [(i, step) for i, step in enumerate(steps)
                  if step.get('uses') == './.github/actions/reviewed-source-image'
                  and step['with']['artifact'] == cached_artifact]
        if cached:
            assert len(cached) == 1
            index, step = cached[0]
            assert set(step['with']) == {'artifact', 'output-dir'} and 'run' not in step
            args = {'--output-dir': step['with']['output-dir']}
            if cached_artifact == 'grafana':
                args = {'--artifact': 'grafana', **args}
            elif step.get('env', {}).get('MINIO_NATIVE_INPUT_DIR'):
                args['--input-dir'] = step['env']['MINIO_NATIVE_INPUT_DIR']
            return index, step, args
    found = [(index, step) for index, step in enumerate(steps) if 'scripts/' + script in step.get('run', '')
             and (artifact is None or '--artifact ' + artifact + ' ' in step.get('run', ''))]
    assert len(found) == 1, 'The source producer or required technical gate is missing or duplicated'
    index, step = found[0]
    run = step['run']
    assert not any(token in run for token in ('||', '&&', ';', '|', '`'))
    tokens = shlex.split(run)
    if script in {'build_go_otel_security_20261114.py', 'build_minio_otel_20261115.py',
                  'build_grafana_20261211.py', 'build_minio_alpine_20261121.py'}:
        assert tokens[:4] == ['uv', 'run', '--frozen', '--no-dev']
        tokens = tokens[4:]
    flags = {}
    while tokens[-1] in {'--record-verdict', '--verified-historical-evidence'}:
        flag = tokens.pop()
        assert flag not in flags
        flags[flag] = True
    assert tokens[:2] == ['python', 'scripts/' + script] and len(tokens[2:]) % 2 == 0
    arguments = dict(zip(tokens[2::2], tokens[3::2]))
    assert len(arguments) == len(tokens[2:]) // 2
    return index, step, arguments | flags


def assert_source_gate_contract(steps, profile):
    assert profile in PROFILE_CONTRACTS, 'Only the exact declared inventory profiles are supported'
    final_script, profile_args, _ = PROFILE_CONTRACTS[profile]
    producers = [i for i, step in enumerate(steps) if 'scripts/run_fs_source_scan.py' in step.get('run', '')]
    assert len(producers) == 1
    producer_index = producers[0]
    producer = steps[producer_index]
    assert producer['id'] == 'source_scan'
    assert producer.get('if') is None and not producer.get('continue-on-error')
    old_index, old, old_args = command(steps, 'check_fs_source_applicability.py')
    new_index, new, new_args = command(steps, 'check_grafana_candidate_source_exact2.py')
    inventory_index, current, current_args = command(steps, 'runtime_ci_inventory.py')
    final_index, final, final_args = command(steps, final_script)
    other_scripts = {contract[0] for contract in PROFILE_CONTRACTS.values()} - {final_script}
    assert not any('scripts/' + other in step.get('run', '') for step in steps for other in other_scripts)
    assert producer_index < old_index < new_index < final_index
    assert inventory_index < final_index and not current_args
    assert current.get('if') in (None, SOURCE_READY) and not current.get('continue-on-error')
    recorded = ({'--record-verdict': True, '--verified-historical-evidence': True}
                if profile == 'grafana-source-20270102' else {})
    assert all(step.get('continue-on-error') is (None if recorded else True) for step in (old, new))
    assert old.get('if') in (None, SOURCE_READY) and new.get('if') == SOURCE_READY
    # The current gate independently recomputes the intermediate verdicts.
    assert final.get('if') == SOURCE_READY and not final.get('continue-on-error')
    assert all(not step.get('continue-on-error') for index, step in enumerate(steps) if index not in {old_index, new_index})
    raw = {'--scan': BASE + 'source-fs/raw.json', '--scan-receipt': BASE + 'source-fs/completion.json'}
    assert old_args == raw | recorded | {'--output': BASE + 'source-fs-original-verdict.json'}
    assert new_args == raw | recorded | {'--original-verdict': BASE + 'source-fs-original-verdict.json',
        '--output': BASE + 'source-fs-candidate-verdict.json'}
    assert final_args == raw | profile_args | {
        '--original-verdict': BASE + 'source-fs-original-verdict.json',
        '--candidate-verdict': BASE + 'source-fs-candidate-verdict.json',
        '--runtime-inventory': BASE + 'runtime-image-inventory.json', '--output': BASE + 'source-fs-verdict.json'}
    setup = next(step for step in steps if step.get('uses', '').startswith('aquasecurity/setup-trivy@'))
    assert setup['uses'] == 'aquasecurity/setup-trivy@3fb12ec12f41e471780db15c232d5dd185dcb514'
    assert setup['with']['version'] == 'v0.75.0'


def test_raw_source_scan_completion_cannot_replace_the_independent_technical_gate():
    assert_source_gate_contract(source_steps(), selected_profile(ROOT))


@pytest.mark.parametrize('script', ['check_fs_source_applicability.py', 'check_grafana_candidate_source_exact2.py'])
def test_current_source_gate_requires_explicit_fixed_historical_evidence(script):
    steps = deepcopy(source_steps())
    _, step, _ = command(steps, script)
    assert step['run'].count('--verified-historical-evidence') == 1
    step['run'] = step['run'].replace('--verified-historical-evidence ', '')
    with pytest.raises(AssertionError):
        assert_source_gate_contract(steps, selected_profile(ROOT))


def test_both_exact_profiles_keep_the_required_gate_in_a_real_temporary_selector_patch(selected_workflow_root):
    assert_source_gate_contract(source_steps(selected_workflow_root), selected_profile(selected_workflow_root))


@pytest.mark.parametrize('mutation', ['missing_final', 'disabled_final', 'ignored_final', 'conditional_skip',
    'shell_bypass', 'duplicate_final', 'wrong_order', 'ignored_producer', 'disabled_producer',
    'duplicate_producer', 'overwritten_old', 'missing_candidate_input', 'old_profile'])
def test_missing_disabled_or_bypassed_final_gate_breaks_the_workflow_contract(mutation, selected_workflow_root):
    profile = selected_profile(selected_workflow_root)
    steps = deepcopy(source_steps(selected_workflow_root))
    final_script = PROFILE_CONTRACTS[profile][0]
    final = next(step for step in steps if 'scripts/' + final_script in step.get('run', ''))
    producer = next(step for step in steps if 'scripts/run_fs_source_scan.py' in step.get('run', ''))
    new = next(step for step in steps if 'scripts/check_grafana_candidate_source_exact2.py' in step.get('run', ''))
    if mutation == 'missing_final':
        steps.remove(final)
    elif mutation == 'disabled_final':
        final['if'] = False
    elif mutation == 'ignored_final':
        final['continue-on-error'] = True
    elif mutation == 'conditional_skip':
        final['if'] = "steps.source_original.outcome == 'success'"
    elif mutation == 'shell_bypass':
        final['run'] += ' || true'
    elif mutation == 'duplicate_final':
        steps.append(deepcopy(final))
    elif mutation == 'wrong_order':
        steps.remove(final)
        steps.insert(0, final)
    elif mutation == 'ignored_producer':
        producer['continue-on-error'] = True
    elif mutation == 'disabled_producer':
        producer['if'] = False
    elif mutation == 'duplicate_producer':
        steps.append(deepcopy(producer))
    elif mutation == 'overwritten_old':
        new['run'] = new['run'].replace('--output ' + BASE + 'source-fs-candidate-verdict.json',
                                       '--output ' + BASE + 'source-fs-original-verdict.json')
    elif mutation == 'old_profile':
        final['run'] = (final['run'].replace('--profile maintenance', '--profile exact28')
                        if profile == 'maintenance' else final['run'] + ' --profile exact28')
    else:
        final['run'] = final['run'].replace('--candidate-verdict ' + BASE + 'source-fs-candidate-verdict.json', '')
    with pytest.raises(AssertionError):
        assert_source_gate_contract(steps, profile)


def test_raw_source_evidence_and_both_intermediate_failures_survive_final_rejection(selected_workflow_root):
    steps = source_steps(selected_workflow_root)
    converter = next(step for step in steps if 'trivy convert' in step.get('run', ''))
    assert 'always()' in converter['if']
    assert '.cache/eval/source-fs/raw.json' in converter['run']
    artifact = next(step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@'))
    assert artifact['if'] == 'always()' and artifact['with']['if-no-files-found'] == 'error'
    paths = set(artifact['with']['path'].splitlines())
    assert {BASE + name for name in ('source-fs/raw.json', 'source-fs/completion.json',
        'source-fs-original-verdict.json', 'source-fs-candidate-verdict.json', 'runtime-image-inventory.json',
        'source-fs-verdict.json')}.issubset(paths)
    assert 'trivy-fs.sarif' in paths


def test_tempo_review_upload_keeps_identity_without_redistributing_executable(tmp_path):
    workflow = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_bytes())
    steps = workflow['jobs']['application-image-scan']['steps']
    checks = ('collect_tempo_evidence.py', 'trivy image', 'check_tempo_app_exact1.py',
              'check_go_runtime_20261115.py')
    commands = [(i, step) for i, step in enumerate(steps)
                if step.get('if') == "matrix.name == 'tempo'" and step.get('run')]
    assert len(commands) == len(checks)
    for (_, step), expected in zip(commands, checks, strict=True):
        assert expected in step['run'] and not step.get('continue-on-error')
    scan = shlex.split(commands[1][1]['run'])
    assert scan[scan.index('--severity') + 1] == 'UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL'
    assert scan[scan.index('--scanners') + 1] == 'vuln,secret'
    assert '--list-all-pkgs' in scan and '--ignore-unfixed=false' in scan
    assert '--component tempo' in commands[-1][1]['run']
    verify = commands[-1][0]

    evidence = {'tempo-native/' + name for name in ('materials.json', 'image-inspect.json',
                'native-buildinfo.json', 'native-buildinfo.txt', 'runtime-version.txt')}
    evidence.update({'tempo-app1-disposition.json', 'go-runtime/raw.json', 'go-runtime/verdict.json',
                     'go-runtime/scan-completion.json', 'go-runtime/native/00.elf.native.json',
                     'go-runtime/native/receipt.json', 'go-runtime/actual-payload/runtime-manifest.json.gz',
                     'go-runtime/actual-payload/image-config.json'})
    evidence.add("keycloak-zlib/verdict.json")
    excluded = {"tempo-native/tempo.elf", "go-runtime/native/00.elf", "go-runtime/actual-payload/rootfs.tar",
                "keycloak-zlib/actual-fixed-payload/opentelemetry-api.jar",
                "keycloak-zlib/actual-fixed-payload/libz.so.1.4",
                "keycloak-zlib/actual-fixed-payload/zlib-1.4.tar.gz"}
    check_uploaded_files(tmp_path, steps, evidence, excluded, verify)


@pytest.mark.parametrize(("workflow", "job"), [
    ("security.yml", "runtime-image-scan"),
    ("ci.yml", "enterprise-compose-smoke"),
])
def test_grafana_donor_upload_retains_build_identity_without_staged_sources(tmp_path, workflow, job):
    steps = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_bytes())["jobs"][job]["steps"]
    donor = "grafana-source-build/"
    retained = donor + "retained-20261112-build/"
    evidence = {"grafana-source-build-cache.json", donor + "module-transport.json",
                donor + "previous-20261110-identity.json", donor + "previous-runtime-actual-identity.json"}
    evidence.add(donor + "source-transport/blob-prefetch-progress.json")
    for prefix in (donor, retained):
        evidence.update(prefix + name for name in ("input-manifest.json", "build-metadata.json",
                                                  "build.command.json", "build.log"))
    excluded = {donor + "actual-payload/rootfs.tar", retained + "context/vendor/lock.json",
                retained + "context/build.log", retained + "context/Dockerfile", retained + "image.tar",
                donor + "source-transport/unfiltered.log"}
    check_uploaded_files(tmp_path, steps, evidence, excluded)


def check_uploaded_files(tmp_path, steps, evidence, excluded, verify=-1):
    folder = tmp_path / '.cache/eval'
    for name in evidence | excluded:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    uploads = [(i, step) for i, step in enumerate(steps)
               if step.get('uses', '').startswith('actions/upload-artifact@')]
    retained = set()
    for i, step in uploads:
        for pattern in step['with']['path'].splitlines():
            for path in tmp_path.glob(pattern):
                files = path.rglob('*') if path.is_dir() else [path]
                for item in files:
                    if item.is_file() and folder in item.parents:
                        assert i > verify and step.get('if') == 'always()'
                        retained.add(item.relative_to(folder).as_posix())
    assert retained == evidence


def test_existing_high_critical_threshold_and_exact_technical_route_are_explicit():
    source = Path(__file__).parents[1] / '.github/workflows/security.yml'
    text = source.read_text(encoding='utf-8')
    assert 'original HIGH,CRITICAL source threshold' in text
    assert 'source16' not in text and 'runtime5' not in text
    assert text.count('severity: HIGH,CRITICAL') == 1
    steps = yaml.safe_load(text)['jobs']['application-image-scan']['steps']
    go = next(step for step in steps if 'scripts/check_go_runtime_20261115.py' in step.get('run', ''))
    assert not go.get('continue-on-error')
    for component in ('alertmanager', 'etcd', 'loki', 'prometheus', 'otel-collector', 'milvus', 'storage-init'):
        assert '"' + component + '"' in go['if']
    ordinary = next(step for step in steps if step.get('name') == 'Require complete zero-finding scans for other unscoped images')
    assert '--severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL --exit-code 1' in ordinary['run']
    assert not ordinary.get('continue-on-error')
    assert "matrix.name != 'web'" in ordinary['if']
    web_raw = next(step for step in steps if step.get('name') == 'Require complete unfiltered zero-finding Web scan')
    web_scope = next(step for step in steps if step.get('name') == 'Verify actual Web scan scope and exact installed Wolfi package database')
    assert web_raw['if'] == web_scope['if'] == "matrix.name == 'web'"
    assert not web_raw.get('continue-on-error') and not web_scope.get('continue-on-error')
    assert steps.index(web_raw) < steps.index(web_scope)
    for token in ('--image-src docker','--ignorefile /dev/null','--ignore-unfixed=false',
                  '--scanners vuln,secret','--list-all-pkgs','--severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL --exit-code 1',
                  '--output application-image.json deepresearch-scan-web:ci'):
        assert token in web_raw['run']
    assert 'scripts/check_web_wolfi_scope.py --image deepresearch-scan-web:ci' in web_scope['run']
    assert '--report application-image.json --output .cache/eval/web-wolfi-scope.json' in web_scope['run']


@pytest.mark.parametrize('change', [{'if': False}, {'continue-on-error': True}])
def test_source_job_itself_cannot_be_disabled_or_ignore_failure(change):
    document = {'jobs': {'dependency-and-image-scan': {'steps': [], **change}}}
    with pytest.raises(AssertionError):
        source_job_steps(document)


def test_a_valid_gate_for_another_profile_cannot_be_used_as_a_fallback(selected_workflow_root):
    profile = selected_profile(selected_workflow_root)
    other = next(name for name in PROFILE_CONTRACTS if name != profile)
    with pytest.raises(AssertionError):
        assert_source_gate_contract(source_steps(selected_workflow_root), other)
    with pytest.raises(AssertionError):
        assert_source_gate_contract(source_steps(selected_workflow_root), 'unreviewed')


def test_inventory_cannot_label_a_different_consumer_as_the_selected_profile(selected_workflow_root, tmp_path):
    profile = selected_profile(selected_workflow_root)
    other = next(name for name in PROFILE_CONTRACTS if name != profile)
    source = (selected_workflow_root / 'scripts/runtime_ci_inventory.py').read_text(encoding='utf8')
    path = tmp_path / 'scripts/runtime_ci_inventory.py'
    path.parent.mkdir(parents=True)
    path.write_text(source.replace("'profile': '" + profile + "'", "'profile': '" + other + "'"), encoding='utf8')
    with pytest.raises(AssertionError, match='Inventory profile and its exact consumer'):
        selected_profile(tmp_path)


def test_source_built_grafana_keeps_full_native_all_severity_gate_before_acceptance():
    document = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_text(encoding='utf-8'))
    job = document['jobs']['runtime-image-scan']
    assert job['strategy']['matrix'] == '${{ fromJSON(needs.inventory-runtime.outputs.matrix) }}'
    steps = job['steps']
    build_index, build, build_args = command(steps, 'build_go_otel_security_20261114.py')
    native_index, native, native_args = command(steps, 'scan_grafana_source_20261114.py')
    gate_index, gate, gate_args = command(steps, 'check_grafana_source_build_20261114.py')
    scan_index = next(i for i, step in enumerate(steps) if step.get('id') == 'approved_scan')
    secret_index, secret, _ = command(steps, 'check_image_secrets.py')
    scan = steps[scan_index]
    condition = "matrix.source_build_profile == 'grafana-source-20261114'"
    assert build_index < scan_index < secret_index < native_index < gate_index
    assert build['if'] == "matrix.artifact == 'grafana' && matrix.source_build_profile != ''"
    assert native['if'] == gate['if'] == condition + " && steps.approved_scan.outcome == 'success'"
    assert "matrix.source_build_profile != ''" in scan['if'] and "matrix.source_build_profile != ''" in secret['if']
    assert 'matrix.image' in scan['with']['image-ref']
    assert not any(step.get('continue-on-error') for step in (build, scan, secret, native, gate))
    assert set(scan['with']['severity'].split(',')) == {'UNKNOWN', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'}
    assert scan['with']['scanners'] == 'vuln,secret' and scan['with']['list-all-pkgs'] == 'true'
    assert scan['with']['exit-code'] == '0'
    receipt = BASE + 'grafana-source-build/build-receipt.json'
    assert build_args == {'--artifact': 'grafana', '--output-dir': BASE + 'grafana-source-build'}
    assert native_args == {'--image': 'deepresearch-grafana-source:20261114',
                           '--build-receipt': receipt, '--output-dir': BASE + 'grafana-native'}
    assert gate_args == {'--build-receipt': receipt, '--scan': 'runtime-image.json',
                         '--grype-scan': BASE + 'grafana-native/full-grype.json',
                         '--sbom': BASE + 'grafana-native/full-syft.json',
                         '--inspect': BASE + 'grafana-source-build/image-inspect.json',
                         '--scanner-exit-code': '0', '--grype-exit-code': '0',
                         '--output': BASE + 'grafana-ci-disposition.json'}
    ordinary = next(step for step in steps if step.get('uses', '').startswith('aquasecurity/trivy-action@')
                    and step.get('id') != 'approved_scan')
    assert "matrix.source_build_profile == ''" in ordinary['if']
    artifacts = next(step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@'))
    assert artifacts['if'] == 'always()'
    assert {receipt, BASE + 'grafana-source-build/image-inspect.json',
            BASE + 'grafana-ci-disposition.json', BASE + 'grafana-native/*.json'}.issubset(
                artifacts['with']['path'].splitlines())


def test_minio_native_repair_requires_new_producer_complete_scans_and_strict_consumer():
    document = yaml.safe_load((ROOT / '.github/workflows/security.yml').read_text(encoding='utf-8'))
    steps = document['jobs']['runtime-image-scan']['steps']
    build_index, build, build_args = command(steps, 'build_minio_otel_20261115.py')
    prefetch_index, prefetch = next((i, step) for i, step in enumerate(steps)
                                    if step.get('uses') == './.github/actions/minio-native-inputs')
    historic_steps = [step for step in steps if not any(profile in step.get('if', '') for profile in
                      ('minio-alpine-source-20261121', 'grafana-source-20270102'))]
    _, native, native_args = command(historic_steps, 'collect_minio_os_native_20261113.py')
    native_index = steps.index(native)
    gate_index, gate, gate_args = command(steps, 'check_minio_otel_20261115.py')
    scan_index = next(i for i, step in enumerate(steps) if step.get('id') == 'approved_scan')
    secret_index, _, _ = command(steps, 'check_image_secrets.py')
    condition = "matrix.source_build_profile == 'minio-otel-source-20261115'"
    parser_index = next(i for i, step in enumerate(steps)
                        if step.get('name') == 'Prepare the fixed Go parser for the MinIO native gate')
    parser = steps[parser_index]
    assert build['if'] == condition
    assert native['if'] == gate['if'] == condition + " && steps.approved_scan.outcome == 'success'"
    assert prefetch_index < build_index < scan_index < secret_index < native_index < parser_index < gate_index
    assert parser['if'] == condition + " && steps.approved_scan.outcome == 'success'"
    assert parser['run'] == ("python - <<'PY'\nimport subprocess\n"
        "from scripts.go_stdlib_rebuild_20261112 import TOOLCHAIN\n"
        "inspected = subprocess.run(['docker', 'image', 'inspect', TOOLCHAIN], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "if inspected.returncode:\n    subprocess.run(['docker', 'pull', TOOLCHAIN], check=True)\nPY\n")
    assert prefetch['if'] == build['if']
    assert prefetch['with'] == {'output-dir': build['with']['output-dir']}
    preflight = yaml.safe_load((ROOT / '.github/actions/minio-native-inputs/action.yml').read_bytes())['runs']['steps']
    key, lookup, download = preflight
    assert 'scripts/ci_reviewed_image_cache.py key --artifact minio' in key['run']
    assert lookup['uses'] == 'actions/cache/restore@v5'
    assert lookup['with'] == {'path': '${{ steps.identity.outputs.archive }}',
                              'key': '${{ steps.identity.outputs.key }}', 'lookup-only': True}
    assert download['if'] == "steps.archive.outputs.cache-hit != 'true'"
    _, _, prefetch_args = command(preflight, 'prefetch_minio_verified_20261115.py')
    assert prefetch_args == {'--directory': BASE + 'minio-native-inputs',
                             '--evidence-dir': BASE + 'minio-fullget-receipts'}
    assert build_args == {'--output-dir': BASE + 'minio-source-build',
                          '--input-dir': BASE + 'minio-native-inputs'}
    assert native_args == {'--image': 'deepresearch-minio-source:20261115',
        '--build-receipt': BASE + 'minio-source-build/build-receipt.json',
        '--output-dir': BASE + 'minio-native', '--db-cache': BASE + 'minio-grype-db'}
    assert gate_args == {'--build-receipt': BASE + 'minio-source-build/build-receipt.json',
        '--scan': 'runtime-image.json', '--inspect': BASE + 'minio-source-build/image-inspect.json',
        '--grype-scan': BASE + 'minio-native/full-grype.json', '--sbom': BASE + 'minio-native/full-syft.json',
        '--scanner-exit-code': '0', '--grype-exit-code': '0', '--output': BASE + 'minio-ci-disposition.json'}
    assert not any(step.get('continue-on-error') for step in (build, native, parser, gate))
    assert not any('scripts/check_minio_source_build_20261112.py' in step.get('run', '') for step in steps)
    upload = next(step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@'))
    assert upload['if'] == 'always()'
    assert {BASE + 'minio-native/*.json', BASE + 'minio-source-build/build-receipt.json',
            BASE + 'minio-source-build/image-inspect.json', BASE + 'minio-ci-disposition.json',
            BASE + 'minio-source-build/build-evidence/go-repair/*.json'}.issubset(upload['with']['path'].splitlines())


def test_default_minio_alpine_requires_both_raw_scans_and_the_exact_gate():
    for filename in ('compose.yaml', 'deployment/compose/compose.verify.yaml'):
        minio = yaml.safe_load((ROOT / filename).read_bytes())['services']['minio']
        assert minio['image'] == 'deepresearch-minio-alpine:20261121' and 'build' not in minio
    workflows = ROOT / '.github/workflows'
    ci = yaml.safe_load((workflows / 'ci.yml').read_bytes())['jobs']
    for job_name in ('real-components', 'enterprise-compose-smoke'):
        assert any('scripts/build_minio_alpine_20261121.py' in step.get('run', '') for step in ci[job_name]['steps'])
    assert any('scripts/verify_minio_alpine_20261121.py' in step.get('run', '')
               for step in ci['real-components']['steps'])
    steps = yaml.safe_load((workflows / 'security.yml').read_bytes())['jobs']['runtime-image-scan']['steps']
    condition = "matrix.source_build_profile == 'minio-alpine-source-20261121'"
    build = next(step for step in steps if 'scripts/build_minio_alpine_20261121.py' in step.get('run', ''))
    scan = next(step for step in steps if step.get('id') == 'approved_scan')
    entry_steps = [step for step in steps if step.get('if', '').startswith(condition)]
    _, native, native_args = command(entry_steps, 'collect_minio_os_native_20261113.py')
    _, gate, gate_args = command(entry_steps, 'check_minio_alpine_20261121.py')
    assert steps.index(build) < steps.index(scan) < steps.index(native) < steps.index(gate)
    assert build['if'] == condition
    assert native['if'] == gate['if'] == condition + " && steps.approved_scan.outcome == 'success'"
    assert native_args == {'--image': 'deepresearch-minio-alpine:20261121',
        '--build-receipt': BASE + 'minio-alpine-build/build-receipt.json',
        '--output-dir': BASE + 'minio-native', '--db-cache': BASE + 'minio-grype-db'}
    assert gate_args == {'--build-dir': BASE + 'minio-alpine-build', '--trivy': 'runtime-image.json',
        '--grype': BASE + 'minio-native/full-grype.json', '--sbom': BASE + 'minio-native/full-syft.json',
        '--output': BASE + 'minio-ci-disposition.json'}
    assert not any(step.get('continue-on-error') for step in (build, scan, native, gate))


def test_enterprise_and_compose_consume_source_image_without_a_second_uncontrolled_build():
    ci = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8'))
    steps = ci['jobs']['enterprise-compose-smoke']['steps']
    build_index, _, args = command(steps, 'build_grafana_20261211.py')
    compile_index = next(i for i, step in enumerate(steps)
                         if step.get('run') == 'python scripts/ci_compose_build.py')
    cache_index = next(i for i, step in enumerate(steps)
                       if step.get('run') == 'python scripts/ci_compose_build.py --prune-only')
    start_index = next(i for i, step in enumerate(steps) if step.get('run') ==
                       'docker compose up -d --no-build --force-recreate --wait --wait-timeout 300')
    smoke_index = next(i for i, step in enumerate(steps) if step.get('run') == 'python scripts/smoke-enterprise.py')
    assert cache_index < build_index < compile_index < start_index < smoke_index
    assert steps[cache_index]['if'] == "runner.environment == 'github-hosted'"
    # The helper enforces hosted-runner guards and prunes between completed recipes;
    # behavioral safety/order coverage lives in test_ci_compose_build.py.
    assert (ROOT / 'scripts/ci_compose_build.py').is_file()
    for index in (build_index, compile_index, cache_index, start_index, smoke_index):
        assert not steps[index].get('continue-on-error')
        if index != cache_index:
            assert steps[index].get('if') is None
    assert args == {'--output-dir': BASE + 'grafana-1329-build'}
    assert not any('scripts/fetch_grafana_fixed_20261107.py' in step.get('run', '') for step in steps)
    receipt_upload = next(step for step in steps if step.get('with', {}).get('name', '').startswith('enterprise-grafana-source-'))
    assert 'always()' in receipt_upload['if']
    assert set(receipt_upload['with']['path'].splitlines()) == {
        BASE + 'grafana-1329-build/build-receipt.json', BASE + 'grafana-1329-build/image-inspect.json',
        BASE + 'grafana-1329-build/actual-payload/runtime-manifest.json.gz'}
    grafana = yaml.safe_load((ROOT / 'compose.yaml').read_text(encoding='utf-8'))['services']['grafana']
    assert grafana['image'] == 'deepresearch-grafana-source:20270102' and 'build' not in grafana
    assert grafana['x-deepresearch-source-build'] == 'grafana-source-20270102' and grafana['pull_policy'] == 'never'
