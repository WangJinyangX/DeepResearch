"""Embedding index identity and admission shared by runtime, adapters and maintenance."""
import hashlib
import json

from .errors import ServiceError
from .usage_governance import usage_scope


async def check_embedding_barrier(db):
    if db is None:
        raise ServiceError("费用账本不可用，已阻止外发", code="usage_unavailable", retryable=False)
    scope = usage_scope.get()
    if scope and scope.purpose == "embedding_migration":
        return
    row = await db.one("SELECT value FROM metadata WHERE key='embedding_migration_barrier'")
    if row and row["value"]:
        raise ServiceError("知识库正在执行受控索引迁移，暂不接受修改或新的模型调用",
                           code="embedding_migration_active", retryable=True)


def embedding_fingerprint(settings):
    # Persisted identity includes JSON spacing, ASCII escapes and positional field order.
    return hashlib.sha256(json.dumps([settings.embedding_model, settings.embedding_base_url,
                                      settings.embedding_dimension, settings.demo_mode]).encode()).hexdigest()
