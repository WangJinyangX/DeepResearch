"""Run authenticated k6 reads against an isolated local Compose project and remove its fixture."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

import httpx
from dotenv import dotenv_values


def duration_seconds(value: str) -> int:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m)", value)
    if not match:
        raise argparse.ArgumentTypeError("duration must use positive seconds or minutes, for example 30s or 5m")
    seconds = int(match.group(1)) * (60 if match.group(2) == "m" else 1)
    if seconds > 30 * 60:
        raise argparse.ArgumentTypeError("duration must not exceed 30 minutes")
    return seconds


def virtual_users(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("vus must be an integer from 1 to 100") from None
    if not 1 <= parsed <= 100:
        raise argparse.ArgumentTypeError("vus must be an integer from 1 to 100")
    return parsed


def docker_environment():
    allowed = {'PATH', 'HOME', 'USERPROFILE', 'SYSTEMROOT', 'WINDIR', 'APPDATA', 'LOCALAPPDATA',
               'TEMP', 'TMP', 'TMPDIR', 'DOCKER_CONFIG'}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def docker_output(*command):
    return subprocess.run(command, check=True, text=True, capture_output=True, env=docker_environment()).stdout.strip()


def local_docker():
    # Pin the local socket so a context switch cannot redirect later cleanup.
    context = os.environ.get('DOCKER_CONTEXT')
    endpoint = None if context else os.environ.get('DOCKER_HOST')
    if not endpoint:
        endpoint = docker_output('docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}',
                                 *([context] if context else []))
    if not endpoint.startswith(('unix:///', 'npipe:////./pipe/')):
        raise ValueError('Authenticated load requires a local Docker socket')
    return ['docker', '--host', endpoint]


def checked_service(docker, project, service):
    ids = docker_output(*docker, 'ps', '--no-trunc', '-q',
                        '--filter', f'label=com.docker.compose.project={project}',
                        '--filter', f'label=com.docker.compose.service={service}').splitlines()
    if len(ids) != 1 or not re.fullmatch('[a-f0-9]{64}', ids[0]):
        raise ValueError(f'Expected one running {project}/{service} container')
    # Inspect only the fields needed here. Config.Env contains service credentials.
    template = ('[{{json .Id}},{{json .State.Running}},'
                '{{json (index .Config.Labels "com.docker.compose.project")}},'
                '{{json (index .Config.Labels "com.docker.compose.service")}},{{json .NetworkSettings.Ports}}]')
    identity, running, owner, role, ports = json.loads(
        docker_output(*docker, 'container', 'inspect', '--format', template, ids[0]))
    if not running or (identity, owner, role) != (ids[0], project, service):
        raise ValueError(f'Unexpected container for {project}/{service}')
    if service in ('postgres', 'keycloak-postgres'):
        mounts = json.loads(docker_output(*docker, 'container', 'inspect', '--format', '{{json .Mounts}}', identity))
        data = [m for m in mounts if m['Destination'] == '/var/lib/postgresql/data']
        if len(data) != 1 or data[0]['Type'] != 'volume' or data[0]['Name'] != f'{project}_{service}-data':
            raise ValueError(f'Expected isolated database volume for {project}/{service}')
        return identity, None
    if service == 'backend':
        return identity, None
    port = {'web': '80/tcp', 'keycloak': '8080/tcp'}[service]
    bindings = (ports or {}).get(port) or []
    if len(bindings) != 1 or bindings[0]['HostIp'] != '127.0.0.1' or not 1 <= int(bindings[0]['HostPort']) <= 65535:
        raise ValueError(f'Expected one loopback port for {project}/{service}')
    return identity, f"http://127.0.0.1:{int(bindings[0]['HostPort'])}"


def run_k6(docker, web_id, k6_name, token, args):
    scenario = Path(__file__).resolve().parent / 'k6' / 'load-authenticated-read.js'
    return subprocess.run(
        [*docker, 'run', '--rm', '--name', k6_name, '-i',
         '--network', 'container:' + web_id, '-e', 'BASE_URL=http://127.0.0.1:80',
         '-e', 'AUTHORIZATION', '-e', f'VUS={args.vus}', '-e', f'DURATION={args.duration}s',
         'grafana/k6:0.54.0', 'run', '-'],
        input=scenario.read_bytes(),
        env={**docker_environment(), 'AUTHORIZATION': 'Bearer ' + token},
        capture_output=True,
    )


def remove_workspace(docker, postgres_id, user_id):
    # The synthetic user owns the automatically provisioned personal workspace.
    sql = ';'.join(f"DELETE FROM {table} WHERE {field}='{user_id}'" for table, field in [
        ('audit_logs', 'workspace_id'), ('workspace_limits', 'workspace_id'),
        ('memberships', 'workspace_id'), ('workspaces', 'id'), ('platform_users', 'subject')])
    subprocess.run(
        [*docker, 'exec', postgres_id, 'psql', '-v',
         'ON_ERROR_STOP=1', '-U', 'deepresearch', '-d', 'deepresearch', '-c', sql],
        check=True, capture_output=True, env=docker_environment())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-name", required=True, help="Isolated dr-load-* project")
    parser.add_argument("--env-file", type=Path, required=True, help="Dedicated test project's private env file")
    parser.add_argument("--vus", type=virtual_users, default=10)
    parser.add_argument("--duration", type=duration_seconds, default="5m")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not re.fullmatch(r'dr-load-[a-z0-9][a-z0-9_-]*', args.project_name):
        parser.error("Use an isolated dr-load-* project")
    if args.env_file.resolve() == (root / '.env').resolve() or not args.env_file.is_file():
        parser.error("Supply a separate test environment file, not the repository .env")
    config = dotenv_values(args.env_file, interpolate=False, encoding='utf-8-sig')
    if not config.get('KEYCLOAK_ADMIN_PASSWORD'):
        parser.error("Missing KEYCLOAK_ADMIN_PASSWORD in the test environment file")
    docker = local_docker()
    web_id, web = checked_service(docker, args.project_name, 'web')
    keycloak_id, realm = checked_service(docker, args.project_name, 'keycloak')
    checked_service(docker, args.project_name, 'backend')
    checked_service(docker, args.project_name, 'keycloak-postgres')
    postgres_id, _ = checked_service(docker, args.project_name, 'postgres')
    name = 'load-' + uuid.uuid4().hex
    password = uuid.uuid4().hex
    k6_name = name + '-k6'
    with httpx.Client(base_url=realm, timeout=30, trust_env=False) as client:
        admin = '/admin/realms/deepresearch'

        def admin_headers():
            response = client.post('/realms/master/protocol/openid-connect/token', data={
                'client_id': 'admin-cli', 'grant_type': 'password', 'username': 'admin',
                'password': config['KEYCLOAK_ADMIN_PASSWORD']})
            response.raise_for_status()
            return {'Authorization': 'Bearer ' + response.json()['access_token']}

        def remove_identities(client_id):
            # The initial admin session can expire while the scenario runs.
            if checked_service(docker, args.project_name, 'keycloak') != (keycloak_id, realm):
                raise RuntimeError('Keycloak changed during the load test; check fixture cleanup')
            fresh = admin_headers()
            try:
                if user_id:
                    client.delete(admin + '/users/' + user_id, headers=fresh).raise_for_status()
            finally:
                client.delete(admin + '/clients/' + client_id, headers=fresh).raise_for_status()

        headers = admin_headers()
        user_id = None
        with ExitStack() as cleanup:
            response = client.post(admin + '/clients', headers=headers, json={
                'clientId': name, 'publicClient': True, 'directAccessGrantsEnabled': True,
                'standardFlowEnabled': False, 'attributes': {'access.token.lifespan': str(args.duration + 60)},
                'protocolMappers': [{'name': 'audience', 'protocol': 'openid-connect',
                    'protocolMapper': 'oidc-audience-mapper', 'config': {
                        'included.custom.audience': 'deepresearch-api', 'access.token.claim': 'true'}}]})
            response.raise_for_status()
            client_id = response.headers['location'].rsplit('/', 1)[1]
            cleanup.callback(remove_identities, client_id)
            response = client.post(admin + '/users', headers=headers, json={
                'username': name, 'enabled': True, 'emailVerified': True,
                'email': name + '@example.invalid', 'firstName': 'Load', 'lastName': 'Fixture',
                'credentials': [{'type': 'password', 'value': password, 'temporary': False}]})
            response.raise_for_status()
            user_id = str(uuid.UUID(response.headers['location'].rsplit('/', 1)[1]))
            cleanup.callback(remove_workspace, docker, postgres_id, user_id)
            response = client.post('/realms/deepresearch/protocol/openid-connect/token', data={
                'client_id': name, 'grant_type': 'password', 'username': name, 'password': password})
            response.raise_for_status()
            token = response.json()['access_token']
            probe = client.get(web + '/api/metrics', headers={'Authorization': 'Bearer ' + token})
            probe.raise_for_status()
            cleanup.callback(subprocess.run, [*docker, 'rm', '-f', k6_name], env=docker_environment(), check=False,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            result = run_k6(docker, web_id, k6_name, token, args)
            output = result.stdout.decode(errors='replace') + result.stderr.decode(errors='replace')
            output = output.replace(token, '[redacted]')
            target = root / '.cache/verification/authenticated-load.txt'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(output, encoding='utf-8')
            encoding = sys.stdout.encoding or "utf-8"
            print(output[-5000:].encode(encoding, errors="replace").decode(encoding))
            if result.returncode:
                raise RuntimeError('Authenticated load thresholds failed')


if __name__ == '__main__':
    main()
