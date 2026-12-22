"""Exercise the two k6 launch paths without contacting an identity service or starting a load test."""
from argparse import Namespace
from pathlib import Path, PurePosixPath
import runpy
import shlex
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]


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
        driver["run_k6"]("fixture-k6", "fixture-token", Namespace(vus=1, duration=2))
    run.assert_called_once()
    command = run.call_args.args[0]
    assert command[-2:] == ["run", "-"]
    assert "DURATION=2s" in command
    assert run.call_args.kwargs["input"] == (ROOT / "scripts/k6/load-authenticated-read.js").read_bytes()
    assert run.call_args.kwargs["env"]["AUTHORIZATION"] == "Bearer fixture-token"
    assert not any("fixture-token" in arg for arg in command)


def test_temporary_client_matches_seed_and_cleans_up_after_database_error(monkeypatch, tmp_path):
    import json

    import httpx
    import pytest

    driver = runpy.run_path(str(ROOT / "scripts/verify-authenticated-load.py"))
    seed = json.loads((ROOT / "keycloak/deepresearch-realm.json").read_bytes())
    web = next(client for client in seed["clients"] if client["clientId"] == "deepresearch-web")
    audience = next(m for m in web["protocolMappers"] if m["name"] == "deepresearch-api-audience")
    monkeypatch.chdir(tmp_path)
    sessions = iter(["initial", "cleanup"])
    posted = []
    removed = []
    user_id = "f0aed66d-8ebd-47f7-9739-a84850d257bd"
    admin = "/admin/realms/deepresearch"
    client_path = admin + "/clients/fixture"
    user_path = admin + "/users/" + user_id

    def respond(request):
        if request.url.path == "/realms/master/protocol/openid-connect/token":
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
        return httpx.Response(400)

    def fail_db(command, **kwargs):
        if command[:3] == ["docker", "compose", "exec"]:
            assert kwargs.get("cwd") == ROOT
            raise OSError("fixture database unavailable")

    client = httpx.Client(transport=httpx.MockTransport(respond), base_url="http://fixture.invalid")
    monkeypatch.setitem(driver["main"].__globals__, "dotenv_values", lambda path: {})
    monkeypatch.setenv("KEYCLOAK_ADMIN_PASSWORD", "synthetic")
    with patch("httpx.Client", return_value=client), patch("subprocess.run", side_effect=fail_db), patch("sys.argv", ["verify", "--duration", "30m"]):
        with pytest.raises(OSError, match="fixture database unavailable"):
            driver["main"]()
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
            assert kwargs["cwd"] == ROOT and kwargs["check"]
            db.executescript(command[command.index("-c") + 1])

        with patch("subprocess.run", side_effect=execute):
            driver["remove_workspace"](ROOT, "fixture")
        for table in tables:
            assert db.execute(f"SELECT * FROM {table}").fetchall() == [("other",)]
