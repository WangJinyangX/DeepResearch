"""Exercise the two k6 launch paths without contacting an identity service or starting a load test."""
from argparse import Namespace
import json
from pathlib import Path, PurePosixPath
import runpy
import shlex
from subprocess import CompletedProcess
from urllib.parse import parse_qs
from unittest.mock import patch

import httpx
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']
PROJECT = 'dr-load-fixture'
IDS = {'web': 'a' * 64, 'keycloak': 'b' * 64, 'postgres': 'c' * 64,
       'keycloak-postgres': 'd' * 64, 'backend': 'e' * 64}


def test_performance_build_and_runtime_inputs():
    overlay = ROOT / "deployment/compose/compose.performance.yaml"
    services = yaml.safe_load(overlay.read_text(encoding="utf-8"))["services"]
    backend = services["backend"]
    context = (ROOT / backend["build"]["context"]).resolve()
    assert context / backend["build"]["dockerfile"] == ROOT / "business-backend/Dockerfile"
    assert (context / "business-backend/pom.xml").is_file()
    assert (context / "deployment/vendors").is_dir()
    assert backend["environment"]["REDIS_URL"] == "redis://redis:6379/0"

    edge = services["edge"]
    source, _, mode = next(volume.split(":") for volume in edge["volumes"]
                           if ":/etc/nginx/templates/default.conf.template:" in volume)
    assert mode == "ro"
    assert (ROOT / source).resolve() == ROOT / "frontend/nginx.conf"
    assert edge["environment"]["NGINX_DNS_RESOLVER"] == "127.0.0.11"
    assert edge["environment"]["OIDC_CONNECT_ORIGINS"] == "http://keycloak:8080"


def test_performance_k6_can_read_scenarios_and_shared_tokens():
    overlay = ROOT / "deployment/compose/compose.performance.yaml"
    services = yaml.safe_load(overlay.read_text(encoding="utf-8"))["services"]
    k6 = services["performance-k6"]
    command, target = shlex.split(k6["command"])
    assert command == "run"
    source, mount, mode = next(v.split(":") for v in k6["volumes"] if v.endswith(":/scripts:ro"))
    scenarios = (ROOT / source).resolve()
    assert mode == "ro" and scenarios == ROOT / "scripts/k6"
    entry = PurePosixPath(target).relative_to(mount)
    assert entry == PurePosixPath("load-system-k6.js")
    assert (scenarios / entry).is_file()
    assert (scenarios / "load-system-steady-k6.js").is_file()
    for service in (services["performance"], k6):
        assert "performance-data:/load" in service["volumes"]


def test_authenticated_load_streams_the_scenario_outside_the_repository(tmp_path, monkeypatch):
    driver = runpy.run_path(str(ROOT / "scripts/verify-authenticated-load.py"))
    monkeypatch.chdir(tmp_path)
    with patch("subprocess.run") as run:
        driver["run_k6"](DOCKER, IDS["web"], "fixture-k6", "fixture-token", Namespace(vus=1, duration=2))
    run.assert_called_once()
    command = run.call_args.args[0]
    assert command[-2:] == ["run", "-"]
    assert "DURATION=2s" in command
    assert command[command.index("--network") + 1] == "container:" + IDS["web"]
    assert "BASE_URL=http://127.0.0.1:80" in command
    assert run.call_args.kwargs["input"] == (ROOT / "scripts/k6/load-authenticated-read.js").read_bytes()
    assert run.call_args.kwargs["env"]["AUTHORIZATION"] == "Bearer fixture-token"
    assert not any("fixture-token" in arg for arg in command)


@pytest.fixture
def load_driver(monkeypatch, tmp_path):
    driver = runpy.run_path(str(ROOT / "scripts/verify-authenticated-load.py"))
    env_file = tmp_path / "load.env"
    env_file.write_text("KEYCLOAK_ADMIN_PASSWORD=fixture-only\n")
    monkeypatch.setenv("KEYCLOAK_ADMIN_PASSWORD", "ignored")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setattr("sys.argv", ["verify", "--duration", "30m", "--project-name", PROJECT,
                                     "--env-file", str(env_file)])
    return driver


@pytest.mark.parametrize("options", [[], ["--project-name", PROJECT], ["--env-file", "load.env"],
                                     ["--project-name", "deepresearch", "--env-file", "load.env"],
                                     ["--project-name", "dr-lifecycle-acceptance", "--env-file", "load.env"],
                                     ["--project-name", PROJECT, "--env-file", ".env"],
                                     ["--project-name", PROJECT, "--env-file", "empty.env"]])
def test_load_requires_separate_project_and_admin_settings(load_driver, tmp_path, monkeypatch, options):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(load_driver["main"].__globals__, "__file__", str(tmp_path / "scripts/verify.py"))
    (tmp_path / ".env").write_text("KEYCLOAK_ADMIN_PASSWORD=unused")
    (tmp_path / "empty.env").write_text("")
    with patch("sys.argv", ["verify", *options]), patch("subprocess.run") as command, patch("httpx.Client") as client:
        with pytest.raises(SystemExit) as error:
            load_driver["main"]()
        assert error.value.code == 2
        command.assert_not_called()
        client.assert_not_called()


@pytest.mark.parametrize("endpoint", ["ssh://remote", "tcp://127.0.0.1:2375"])
def test_load_rejects_remote_engine_before_container_listing(load_driver, endpoint):
    with patch("subprocess.run", return_value=CompletedProcess([], 0, stdout=endpoint)) as command:
        with pytest.raises(ValueError, match="local Docker socket"):
            load_driver["main"]()
        command.assert_called_once()


@pytest.mark.parametrize("ids, owner, role, running, ports", [
    ("", PROJECT, "web", True, ["127.0.0.1"]),
    (IDS["web"] + "\n" + IDS["postgres"], PROJECT, "web", True, ["127.0.0.1"]),
    (IDS["postgres"], PROJECT, "web", True, ["127.0.0.1"]),
    (IDS["web"], "deepresearch", "web", True, ["127.0.0.1"]),
    (IDS["web"], PROJECT, "keycloak", True, ["127.0.0.1"]),
    (IDS["web"], PROJECT, "web", False, ["127.0.0.1"]),
    (IDS["web"], PROJECT, "web", True, []),
    (IDS["web"], PROJECT, "web", True, ["0.0.0.0"]),
    (IDS["web"], PROJECT, "web", True, ["127.0.0.1", "127.0.0.1"]),
])
def test_load_rejects_ambiguous_or_wrong_container_before_identity_writes(load_driver, ids, owner, role, running, ports):
    replies = [DOCKER[-1], ids, json.dumps([IDS["web"], running, owner, role,
               {"80/tcp": [{"HostIp": ip, "HostPort": "28080"} for ip in ports]}])]
    with patch("subprocess.run", side_effect=[CompletedProcess([], 0, stdout=reply) for reply in replies]), \
            patch("httpx.Client") as client:
        with pytest.raises(ValueError, match="container|loopback"):
            load_driver["main"]()
        client.assert_not_called()


@pytest.mark.parametrize("service", ["postgres", "keycloak-postgres"])
def test_load_rejects_a_database_mounted_from_another_project(load_driver, service):
    replies = [IDS[service], json.dumps([IDS[service], True, PROJECT, service, {}]),
               json.dumps([{"Type": "volume", "Name": f"deepresearch_{service}-data",
                            "Destination": "/var/lib/postgresql/data"}])]
    with patch("subprocess.run", side_effect=[CompletedProcess([], 0, stdout=reply) for reply in replies]):
        with pytest.raises(ValueError, match="database volume"):
            load_driver["checked_service"](DOCKER, PROJECT, service)


@pytest.mark.parametrize("outcome", ["success", "token-error", "database-error", "changed-keycloak"])
def test_isolated_load_uses_inspected_targets_and_cleans_up(load_driver, monkeypatch, tmp_path, outcome):
    seed = json.loads((ROOT / "deployment/keycloak/deepresearch-realm.json").read_bytes())
    web = next(client for client in seed["clients"] if client["clientId"] == "deepresearch-web")
    audience = next(m for m in web["protocolMappers"] if m["name"] == "deepresearch-api-audience")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(load_driver["main"].__globals__, "__file__", str(tmp_path / "scripts/verify.py"))
    scenario = Path("scripts/k6/load-authenticated-read.js")
    scenario.parent.mkdir(parents=True)
    scenario.write_bytes((ROOT / scenario).read_bytes())
    sessions = iter(["initial", "cleanup"])
    posted = []
    removed = []
    cleaned = []
    launched = []
    user_id = "f0aed66d-8ebd-47f7-9739-a84850d257bd"
    admin = "/admin/realms/deepresearch"
    client_path = admin + "/clients/fixture"
    user_path = admin + "/users/" + user_id

    def respond(request):
        if request.url.path == "/api/metrics":
            assert request.url == "http://127.0.0.1:28081/api/metrics"
            return httpx.Response(200)
        assert request.url.host == "127.0.0.1" and request.url.port == 18481
        if request.url.path == "/realms/master/protocol/openid-connect/token":
            assert parse_qs(request.content.decode())["password"] == ["fixture-only"]
            return httpx.Response(200, json={"access_token": next(sessions)})
        if request.method == "DELETE":
            assert request.headers["Authorization"] == "Bearer cleanup"
            removed.append(request.url.path)
            return httpx.Response(204)
        if request.url.path == admin + "/clients":
            posted.append(json.loads(request.content))
            return httpx.Response(201, headers={"location": client_path})
        if request.url.path == admin + "/users":
            return httpx.Response(201, headers={"location": user_path})
        assert request.url.path == "/realms/deepresearch/protocol/openid-connect/token"
        if outcome == "token-error":
            return httpx.Response(400)
        return httpx.Response(200, json={"access_token": "synthetic-bearer"})

    def run(command, **kwargs):
        assert "KEYCLOAK_ADMIN_PASSWORD" not in kwargs["env"]
        if list(command[:3]) == ["docker", "context", "inspect"]:
            return CompletedProcess(command, 0, stdout=DOCKER[-1])
        assert list(command[:3]) == DOCKER
        action = command[3]
        if action == "ps":
            assert f"label=com.docker.compose.project={PROJECT}" in command
            role = next(arg.split("=")[-1] for arg in command if arg.startswith("label=com.docker.compose.service="))
            return CompletedProcess(command, 0, stdout=IDS[role])
        if action == "container":
            role = next(key for key, value in IDS.items() if value == command[-1])
            if command[-2] == "{{json .Mounts}}":
                mounts = [{"Type": "volume", "Name": f"{PROJECT}_{role}-data",
                           "Destination": "/var/lib/postgresql/data"}]
                return CompletedProcess(command, 0, stdout=json.dumps(mounts))
            port = "80/tcp" if role == "web" else "8080/tcp"
            host_port = "28081" if role == "web" else "18481"
            if role == "keycloak" and cleaned and outcome == "changed-keycloak":
                host_port = "19999"
            ports = {port: [{"HostIp": "127.0.0.1", "HostPort": host_port}]} if role != "postgres" else {}
            return CompletedProcess(command, 0, stdout=json.dumps([command[-1], True, PROJECT, role, ports]))
        if action == "run":
            assert command[command.index("--network") + 1] == "container:" + IDS["web"]
            launched.append(action)
            return CompletedProcess(command, 0, stdout=b"ok", stderr=b"")
        if action == "exec":
            assert command[4:6] == [IDS["postgres"], "psql"] and user_id in command[-1]
            cleaned.append(user_id)
            if outcome == "database-error":
                raise OSError("fixture database unavailable")
        else:
            assert action == "rm"

    client = httpx.Client
    with patch("httpx.Client", side_effect=lambda **kw: client(transport=httpx.MockTransport(respond), **kw)), \
            patch("subprocess.run", side_effect=run):
        if outcome == "success":
            load_driver["main"]()
        elif outcome == "token-error":
            with pytest.raises(httpx.HTTPStatusError):
                load_driver["main"]()
        elif outcome == "database-error":
            with pytest.raises(OSError, match="fixture database unavailable"):
                load_driver["main"]()
        else:
            with pytest.raises(RuntimeError, match="Keycloak changed"):
                load_driver["main"]()
    assert launched == ([] if outcome == "token-error" else ["run"])
    assert cleaned == [user_id]
    if outcome == "changed-keycloak":
        assert not removed
        return
    assert removed == [user_path, client_path]
    body, = posted
    assert int(body["attributes"]["access.token.lifespan"]) > 1800
    mapper, = body["protocolMappers"]
    assert mapper["protocolMapper"] == audience["protocolMapper"]
    assert mapper["config"]["included.custom.audience"] == audience["config"]["included.custom.audience"]
    assert mapper["config"]["access.token.claim"] == "true"
    assert "included.client.audience" not in mapper["config"]


def test_cleanup_only_removes_the_fixture_workspace_and_subject():
    import sqlite3
    from contextlib import closing

    driver = runpy.run_path(str(ROOT / "scripts/verify-authenticated-load.py"))
    tables = {"audit_logs": "workspace_id", "workspace_limits": "workspace_id",
              "memberships": "workspace_id", "workspaces": "id", "platform_users": "subject"}
    with closing(sqlite3.connect(":memory:")) as db:
        for table, field in tables.items():
            db.execute(f"CREATE TABLE {table} ({field} TEXT)")
            db.execute(f"INSERT INTO {table} VALUES ('fixture'), ('other')")

        def execute(command, **kwargs):
            assert command[3:6] == ["exec", IDS["postgres"], "psql"] and kwargs["check"]
            db.executescript(command[command.index("-c") + 1])

        with patch("subprocess.run", side_effect=execute):
            driver["remove_workspace"](DOCKER, IDS["postgres"], "fixture")
        for table in tables:
            assert db.execute(f"SELECT * FROM {table}").fetchall() == [("other",)]
