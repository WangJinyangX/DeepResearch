import asyncio
import pytest

from backend.core.db import uid, now
from backend.domain.models import RunRequest
from backend.services.runtime import ConflictError
from backend.quality_gate import QualityDraft, evaluate_draft
from backend.infrastructure.providers import ServiceError
from pydantic import SecretStr


async def test_search_fallback_reserves_another_attempt(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        pass
    monkeypatch.setattr(runtime, 'schedule', hold)
    await runtime.db.ensure_personal_workspace('alice', 'Test', (2, 5))
    run = await runtime.create('alice', RunRequest(data_policy="public", topic='search quota', client_request_id=uid()))
    runtime.settings.max_search_calls = 2
    runtime.settings.demo_mode = False
    runtime.settings.web_search_provider = 'auto'
    runtime.settings.bocha_api_key = SecretStr('fixture-only')
    called = []
    async def failed(*args):
        called.append('primary')
        raise ServiceError('fixture failure')
    async def fallback(*args):
        called.append('fallback')
        return [{'url': 'https://example.org'}]
    monkeypatch.setattr(runtime.providers, 'deepseek_search', failed)
    monkeypatch.setattr(runtime.providers, 'bocha_search', fallback)
    assert await runtime.providers.search('first', run['id'])
    assert await runtime.providers.search('first', run['id'])  # cache is free
    assert not await runtime.providers.search('second', run['id'])
    assert called == ['primary', 'fallback']
    counter = await runtime.db.one('SELECT search_calls FROM counters WHERE run_id=?', (run['id'],))
    assert counter['search_calls'] == 2


@pytest.mark.parametrize("code", [
    "execution_lost", "permission_revoked", "budget_exhausted",
    "usage_budget_exhausted", "egress_denied", "usage_unavailable",
])
@pytest.mark.parametrize("backup", ["", "fixture-only"])
async def test_auto_search_preserves_stop_conditions(runtime, monkeypatch, code, backup):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(runtime, "schedule", AsyncMock())
    await runtime.db.ensure_personal_workspace("alice", "Test", (2, 5))
    run = await runtime.create("alice", RunRequest(data_policy="public", topic="search quota", client_request_id=uid()))
    runtime.settings.demo_mode = False
    runtime.settings.web_search_provider = "auto"
    runtime.settings.max_search_calls = 2
    runtime.settings.bocha_api_key = SecretStr(backup)
    failure = ServiceError("stop", code=code)
    monkeypatch.setattr(runtime.providers, "deepseek_search", AsyncMock(side_effect=failure))
    fallback = AsyncMock(return_value=[])
    monkeypatch.setattr(runtime.providers, "bocha_search", fallback)
    events = AsyncMock(wraps=runtime.db.event)
    monkeypatch.setattr(runtime.db, "event", events)

    with pytest.raises(ServiceError) as caught:
        await runtime.providers.search("first", run["id"])
    assert caught.value is failure
    fallback.assert_not_awaited()
    assert not any(call.args[1] == "retrieval_status" and call.args[2].get("outcome") == "provider_switch"
                   for call in events.await_args_list)
    counter = await runtime.db.one("SELECT search_calls FROM counters WHERE run_id=?", (run["id"],))
    assert counter["search_calls"] == 1


async def test_retry_at_capacity_and_thread_mismatch(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        pass
    monkeypatch.setattr(runtime, "schedule", hold)
    await runtime.db.ensure_personal_workspace("alice", "Test", (1, 1))
    request = RunRequest(topic="研究项目", client_request_id=uid())
    first = await runtime.create("alice", request)
    assert (await runtime.create("alice", request))["id"] == first["id"]
    other = await runtime.new_thread("alice", "Other")
    with pytest.raises(ConflictError):
        await runtime.create("alice", request.model_copy(update={"thread_id": other["id"]}))


async def test_workspace_queue_limit_keeps_other_workspaces_admissible(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        pass

    monkeypatch.setattr(runtime, "schedule", hold)
    runtime.settings.workspace_max_queued_runs = 1
    runtime.settings.max_queued_runs = 2
    runtime.settings.platform_active_run_limit = 2
    for workspace in ("alice", "bob"):
        await runtime.db.ensure_personal_workspace(workspace, workspace, (0, 1))

    request = RunRequest(topic="A 的研究", client_request_id=uid())
    first = await runtime.create("alice", request)
    with pytest.raises(ServiceError) as workspace_rejection:
        await runtime.create("alice", RunRequest(topic="A 的额外研究", client_request_id=uid()))
    assert workspace_rejection.value.code == "workspace_queue_full"
    assert (await runtime.create("alice", request))["id"] == first["id"]

    second = await runtime.create("bob", RunRequest(topic="B 的研究", client_request_id=uid()))
    assert second["status"] == "queued"
    with pytest.raises(ServiceError) as platform_rejection:
        await runtime.create("bob", RunRequest(topic="B 的额外研究", client_request_id=uid()))
    assert platform_rejection.value.code == "queue_full"

    assert (await runtime.claim_run(first["id"]))["status"] == "running"
    waiting_a = await runtime.create("alice", RunRequest(topic="A 在已有运行任务时继续排队", client_request_id=uid()))
    assert await runtime.claim_run(waiting_a["id"]) is None
    assert (await runtime.claim_run(second["id"]))["status"] == "running"


async def test_daily_usage_is_accounting_only_and_per_run_limit_is_atomic(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        pass
    monkeypatch.setattr(runtime, "schedule", hold)
    await runtime.db.ensure_personal_workspace("alice", "Test", (3, 5))
    runs = [await runtime.create("alice", RunRequest(topic="测试", client_request_id=uid())) for _ in range(2)]
    results = await asyncio.gather(*(runtime.db.reserve_search(runs[i % 2]["id"], 2) for i in range(10)))
    assert sum(results) == 4
    await runtime.purge_user("alice", "reports")
    usage = await runtime.db.one("SELECT search_calls FROM workspace_daily_usage WHERE workspace_id=? AND day=?", ("alice", now()[:10]))
    assert usage["search_calls"] == 4


async def test_delete_during_index_cannot_revive(runtime, monkeypatch):
    document = await runtime.documents.add("alice", "race.txt", b"Research evidence for a deletion race.")
    original = runtime.providers.embed
    embedded_after_deletion = False

    async def delete_before_embedding_returns(texts):
        nonlocal embedded_after_deletion
        # The race starts at embedding. Parsing in a separate process has its own deadline.
        deletion = asyncio.create_task(runtime.documents.delete(document["id"], "alice"))
        await asyncio.wait_for(deletion, timeout=10)
        vectors = await original(texts)
        embedded_after_deletion = True
        return vectors

    monkeypatch.setattr(runtime.providers, "embed", delete_before_embedding_returns)
    await runtime.documents.ingest(document["id"])
    assert embedded_after_deletion
    assert (await runtime.db.one("SELECT status FROM documents WHERE id=?", (document["id"],)))["status"] == "deleted"
    assert not await runtime.documents.search("alice", ["Research"])


def test_opposite_fact_and_incomplete_verdict_fail():
    case = {"id": "opposite", "evidence": [{"id": "s1", "text": "42人完成导出"}], "required_terms": ["42"]}
    draft = QualityDraft.model_validate({"claims": [{"text": "42人未完成导出", "source_ids": ["s1"]}]})
    for checks in (None, [], [{"index": 0, "supported": False}],
                   [{"index": 0, "supported": True}, {"index": 0, "supported": True}]):
        assert not evaluate_draft(case, draft, checks)["passed"]


async def test_old_attempt_cannot_complete_or_fail_new_attempt(runtime, monkeypatch):
    async def hold(*a, **k):
        pass
    monkeypatch.setattr(runtime, 'schedule', hold)
    run = await runtime.create('alice', RunRequest(topic='attempt fencing', client_request_id=uid()))
    entered, release = asyncio.Event(), asyncio.Event()
    async def paused(*a, **k):
        entered.set()
        await release.wait()
        return {'report': 'obsolete result', 'validation': {}, 'evidence': []}
    monkeypatch.setattr(runtime.graph, 'ainvoke', paused)
    task = asyncio.create_task(runtime.execute_run(run['id']))
    await entered.wait()
    await runtime.db.execute("UPDATE runs SET attempt_count=2 WHERE id=?", (run['id'],))
    release.set()
    await task
    await runtime.fail(run['id'], 'obsolete error', attempt=1)
    state = await runtime.db.owned_run(run['id'], 'alice')
    assert state['status'] == 'running' and state['report'] == '' and state['attempt_count'] == 2
    assert not await runtime.db.rows("SELECT id FROM events WHERE run_id=? AND type='done'", (run['id'],))


def failed_run_metrics():
    from prometheus_client import REGISTRY


    return (REGISTRY.get_sample_value("deepresearch_runs_total", {"status": "failed"}) or 0,
            REGISTRY.get_sample_value("deepresearch_run_duration_seconds_count"))


@pytest.mark.parametrize("failure", [OSError, TimeoutError], ids=["read-error", "timeout"])
async def test_failed_admission_cannot_terminate_an_active_attempt(runtime, monkeypatch, failure):
    async def hold(*args, **kwargs):
        return True

    with monkeypatch.context() as patch:
        patch.setattr(runtime, "schedule", hold)
        run = await runtime.create("alice", RunRequest(topic="duplicate delivery", client_request_id=uid()))
    run_id = run["id"]
    owner = await runtime.claim_run(run_id, expected_attempt=0)
    assert owner["status"] == "running" and owner["attempt_count"] == 1

    initial = failed_run_metrics()
    # The duplicate delivery fails on its first read, before it can verify ownership.
    read = runtime.db.one
    injected = False

    async def fail_once(*args, **kwargs):
        nonlocal injected
        if not injected:
            injected = True
            raise failure("temporary admission read failure")
        return await read(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(runtime.db, "one", fail_once)
        await runtime.execute_run(run_id, expected_attempt=0)

    assert injected
    assert failed_run_metrics() == initial
    assert await runtime.db.one("SELECT * FROM runs WHERE id=?", (run_id,)) == owner
    assert not await runtime.db.rows("SELECT id FROM events WHERE run_id=? AND type='error'", (run_id,))
    assert not await runtime.db.one("SELECT run_id FROM dead_letter_runs WHERE run_id=?", (run_id,))

    await runtime.fail(run_id, "owner failed", attempt=owner["attempt_count"])
    state = await runtime.db.one("SELECT status,error FROM runs WHERE id=?", (run_id,))
    assert state == {"status": "failed", "error": "owner failed"}
    assert await runtime.db.one("SELECT run_id FROM dead_letter_runs WHERE run_id=?", (run_id,))


async def test_owned_execution_failure_recorded_once(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        return True

    from unittest.mock import AsyncMock

    fail_graph = AsyncMock(side_effect=OSError("graph failed"))

    monkeypatch.setattr(runtime, "schedule", hold)
    monkeypatch.setattr(runtime.graph, "ainvoke", fail_graph)
    run = await runtime.create("alice", RunRequest(topic="execution failure", client_request_id=uid()))
    failures, durations = failed_run_metrics()
    await runtime.execute_run(run["id"], expected_attempt=0)
    assert failed_run_metrics() == (failures + 1, durations + 1)
    fail_graph.assert_awaited_once()
    assert (await runtime.db.owned_run(run["id"], "alice"))["status"] == "failed"
    await runtime.execute_run(run["id"], expected_attempt=0)
    assert failed_run_metrics() == (failures + 1, durations + 1)


async def test_heartbeat_failure_counted_once_when_owner_cancelled(runtime, monkeypatch):
    import backend.services.runtime as module
    from prometheus_client import REGISTRY

    entered = asyncio.Event()
    check = module.Execution.check

    async def hold(*args, **kwargs):
        return True

    async def block_graph(*args, **kwargs):
        entered.set()
        await asyncio.Event().wait()

    async def revoked(execution):
        if entered.is_set():
            raise ServiceError("account disabled", code="account_disabled")
        return await check(execution)

    monkeypatch.setattr(runtime, "schedule", hold)
    monkeypatch.setattr(runtime.graph, "ainvoke", block_graph)
    monkeypatch.setattr(module, "RUN_HEARTBEAT_SECONDS", 0)
    monkeypatch.setattr(module.Execution, "check", revoked)
    run = await runtime.create("alice", RunRequest(topic="heartbeat failure", client_request_id=uid()))
    failures, durations = failed_run_metrics()
    labels = {"category": "account_disabled"}
    previous = REGISTRY.get_sample_value("deepresearch_failures_total", labels) or 0
    await asyncio.wait_for(runtime.execute_run(run["id"]), 5)
    state = await runtime.db.owned_run(run["id"], "alice")
    assert entered.is_set() and state["status"] == "failed"
    assert state["error_info"]["code"] == "account_disabled"
    assert failed_run_metrics() == (failures + 1, durations + 1)
    assert REGISTRY.get_sample_value("deepresearch_failures_total", labels) == previous + 1

    dead_letter = await runtime.db.one("SELECT category FROM dead_letter_runs WHERE run_id=?", (run["id"],))
    assert dead_letter == {"category": "account_disabled"}


async def test_budget_exhaustion_before_claim_has_no_execution_duration(runtime, monkeypatch):
    async def hold(*args, **kwargs):
        return True

    monkeypatch.setattr(runtime, "schedule", hold)
    run = await runtime.create("alice", RunRequest(topic="queued task", client_request_id=uid()))
    failures, durations = failed_run_metrics()
    await runtime.exhaust(run["id"])
    await runtime.exhaust(run["id"])
    assert (await runtime.db.owned_run(run["id"], "alice"))["status"] == "failed"
    assert failed_run_metrics() == (failures + 1, durations)
