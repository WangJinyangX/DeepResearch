"""Exercise the offline CLI boundary with real local runs and synthetic cases."""
import argparse
import json

import pytest

from backend.core.checkpoints import FencedDatabase
from backend.core.errors import ServiceError
from backend.research.graph import ResearchGraph
from backend.services import runtime
from scripts import evaluate


def arguments(tmp_path, case):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([case]), encoding="utf-8")
    return argparse.Namespace(cases=path, output=tmp_path / "result.json", verify=True)


async def test_offline_evaluation_uses_disposable_local_storage(tmp_path, monkeypatch):
    args = arguments(tmp_path, {"id": "greeting", "topic": "你好", "expected_route": "chat"})
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused.invalid/offline")
    monkeypatch.setenv("QUEUE_BACKEND", "redis")
    monkeypatch.setenv("OBJECT_STORE_BACKEND", "s3")
    monkeypatch.setenv("DOCUMENT_SCAN_MODE", "clamav")
    monkeypatch.setenv("RERANKER_ENABLED", "true")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "existing"))
    monkeypatch.setattr(runtime, "PostgresDatabase", lambda url: pytest.fail("offline PostgreSQL access"))
    start = runtime.Runtime.start
    paths = []

    async def check_local(self):
        assert not self.settings.database_url and self.settings.queue_backend == "local"
        assert self.settings.document_scan_mode == "disabled" and self.settings.object_store_backend == "filesystem"
        assert self.settings.demo_mode and not self.settings.reranker_enabled
        paths.append(self.settings.data_dir)
        assert not (paths[-1] / "research.sqlite3").exists()
        return await start(self)

    monkeypatch.setattr(runtime.Runtime, "start", check_local)
    await evaluate.main_async(args)
    row, = json.loads(args.output.read_text(encoding="utf-8"))["cases"]
    assert row["status"] == "completed" and row["route"] == "chat" and row["route_match"]
    assert len(paths) == 1 and not paths[0].exists()
    assert not (tmp_path / "existing").exists()


async def test_missing_route_event_cannot_pass_manual_quick(tmp_path, monkeypatch):
    args = arguments(tmp_path, {"id": "manual", "topic": "研究助手工作流程", "mode": "quick",
                                "expected_route": "quick", "expected_sources": 1})
    event = FencedDatabase.event

    async def omit_route(self, run_id, event_type, data):
        if event_type != "route":
            await event(self, run_id, event_type, data)

    monkeypatch.setattr(FencedDatabase, "event", omit_route)
    with pytest.raises(RuntimeError, match="冻结评测失败.*manual"):
        await evaluate.main_async(args)
    row, = json.loads(args.output.read_text(encoding="utf-8"))["cases"]
    assert row["status"] == "completed" and row["sources"] >= 1
    assert row["route"] is None and not row["route_match"]


async def test_failed_chat_cannot_pass_with_correct_route_and_zero_source_target(tmp_path, monkeypatch):
    args = arguments(tmp_path, {"id": "failed-chat", "topic": "你好", "expected_route": "chat"})

    async def fail_chat(self, state):
        raise ServiceError("synthetic chat failure", retryable=False)

    monkeypatch.setattr(ResearchGraph, "chat", fail_chat)
    with pytest.raises(RuntimeError, match="冻结评测失败.*failed-chat"):
        await evaluate.main_async(args)
    row, = json.loads(args.output.read_text(encoding="utf-8"))["cases"]
    assert row["route_match"] and row["sources"] == 0 and row["status"] == "failed"


async def test_supported_claims_require_checked_claims(tmp_path, monkeypatch):
    args = arguments(tmp_path, {"id": "bad-count", "topic": "你好", "expected_route": "chat"})
    owned_run = runtime.Database.owned_run

    async def incorrect_counts(self, run_id, user):
        row = await owned_run(self, run_id, user)
        row["validation"].update(checked_claims=0, supported_claims=1)
        return row

    monkeypatch.setattr(runtime.Database, "owned_run", incorrect_counts)
    with pytest.raises(RuntimeError, match="引用校验计数无效"):
        await evaluate.main_async(args)
