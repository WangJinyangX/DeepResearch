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
        driver["run_k6"]("fixture-k6", "fixture-token", Namespace(vus=1, duration="2s"))
    run.assert_called_once()
    command = run.call_args.args[0]
    assert command[-2:] == ["run", "-"]
    assert run.call_args.kwargs["input"] == (ROOT / "scripts/k6/load-authenticated-read.js").read_bytes()
    assert run.call_args.kwargs["env"]["AUTHORIZATION"] == "Bearer fixture-token"
    assert not any("fixture-token" in arg for arg in command)
