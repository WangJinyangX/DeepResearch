"""Create disposable OIDC credentials, run k6, and remove only fixture identities."""
import argparse
from contextlib import ExitStack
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


def run_k6(k6_name, token, args):
    scenario = Path(__file__).resolve().parent / 'k6' / 'load-authenticated-read.js'
    return subprocess.run(
        ['docker', 'run', '--rm', '--name', k6_name, '-i',
         '-e', 'AUTHORIZATION', '-e', f'VUS={args.vus}', '-e', f'DURATION={args.duration}s',
         'grafana/k6:0.54.0', 'run', '-'],
        input=scenario.read_bytes(),
        env={**os.environ, 'AUTHORIZATION': 'Bearer ' + token},
        capture_output=True,
    )


def remove_workspace(root, user_id):
    # The synthetic user owns the automatically provisioned personal workspace.
    sql = ';'.join(f"DELETE FROM {table} WHERE {field}='{user_id}'" for table, field in [
        ('audit_logs', 'workspace_id'), ('workspace_limits', 'workspace_id'),
        ('memberships', 'workspace_id'), ('workspaces', 'id'), ('platform_users', 'subject')])
    subprocess.run(
        ['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-v',
         'ON_ERROR_STOP=1', '-U', 'deepresearch', '-d', 'deepresearch', '-c', sql],
        cwd=root, check=True, capture_output=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vus", type=virtual_users, default=10)
    parser.add_argument("--duration", type=duration_seconds, default="5m")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    config = {**dotenv_values(root / '.env'), **os.environ}
    name = 'load-' + uuid.uuid4().hex
    password = uuid.uuid4().hex
    k6_name = name + '-k6'
    realm = 'http://localhost:8180'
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
            cleanup.callback(remove_workspace, root, user_id)
            response = client.post('/realms/deepresearch/protocol/openid-connect/token', data={
                'client_id': name, 'grant_type': 'password', 'username': name, 'password': password})
            response.raise_for_status()
            token = response.json()['access_token']
            probe = client.get('http://localhost:8080/api/metrics', headers={'Authorization': 'Bearer ' + token})
            probe.raise_for_status()
            cleanup.callback(subprocess.run, ['docker', 'rm', '-f', k6_name], cwd=root, check=False,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            result = run_k6(k6_name, token, args)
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
