from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_enterprise_compose_persists_safe_logs_and_traces_without_docker_socket():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "\n  tempo:\n" in compose
    assert "\n  loki:\n" in compose
    assert "/var/run/docker.sock" not in compose

    collector = (ROOT / "deployment/observability" / "otel-collector.yaml").read_text(encoding="utf-8")
    assert "otlp/tempo:" in collector
    assert "otlphttp/loki:" in collector
    assert "logs:" in collector

    loki = (ROOT / "deployment/observability" / "loki.yaml").read_text(encoding="utf-8")
    assert "allow_structured_metadata: true" in loki
    assert "backend: local" in (ROOT / "deployment/observability" / "tempo.yaml").read_text(encoding="utf-8")


def test_tempo_shutdown_keeps_the_query_queue_cleaner_alive_until_it_can_run():
    service = yaml.safe_load((ROOT / "compose.yaml").read_bytes())["services"]["tempo"]
    config = yaml.safe_load((ROOT / "deployment/observability/tempo.yaml").read_bytes())
    # Tempo 2.10.10 removes empty tenant queues on a 30 s timer, before module teardown.
    assert config["shutdown_delay"] == "35s"
    assert service["stop_grace_period"] == "60s"
