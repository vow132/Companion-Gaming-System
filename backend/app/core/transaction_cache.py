"""Best-effort cache effects after the actual outer database commit.

Unlike notification background jobs, invalidations finish before an async
commit returns. No cache outage can turn a committed business operation into
an error. Savepoint/outer rollbacks discard their registered effects.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.util.concurrency import await_only, in_greenlet

logger = logging.getLogger(__name__)
_EFFECTS = "transaction_cache_effects"
DIRTY_WALLETS = "transaction_cache_dirty_wallets"
_tasks: set[asyncio.Task] = set()


def after_commit(session: AsyncSession, key: str, effect: Callable[[], Awaitable[None]]) -> None:
    transaction = session.sync_session.get_nested_transaction() or session.sync_session.get_transaction()
    if transaction is None:
        transaction = session.sync_session.begin()
    effects = session.info.setdefault(_EFFECTS, {}).setdefault(key, [])
    if effects and effects[-1][0] is transaction:
        effects[-1] = (transaction, effect)
    else:
        effects.append((transaction, effect))


async def _run(effects: list[Callable[[], Awaitable[None]]]) -> None:
    for effect in effects:
        try:
            await asyncio.wait_for(effect(), timeout=0.5)
        except (Exception, asyncio.CancelledError):
            logger.warning("Post-commit cache effect failed; database commit remains successful", exc_info=True)


@event.listens_for(Session, "after_commit")
def _committed(session: Session) -> None:
    if session.in_nested_transaction():
        return
    effects = [stack[-1][1] for stack in session.info.pop(_EFFECTS, {}).values()]
    session.info.pop(DIRTY_WALLETS, None)
    if not effects:
        return
    if in_greenlet():
        await_only(_run(effects))
    else:
        # Ordinary synchronous Session callers cannot await. Cache readers
        # validate durable versions, so a delayed invalidation remains safe.
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(_run(effects))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


@event.listens_for(Session, "after_soft_rollback")
def _rolled_back(session: Session, previous_transaction) -> None:
    if previous_transaction.parent is None:
        session.info.pop(_EFFECTS, None)
        session.info.pop(DIRTY_WALLETS, None)
        return
    effects = session.info.get(_EFFECTS, {})
    for key, stack in list(effects.items()):
        # A released child SAVEPOINT is still owned by its parent: rolling
        # back that parent also rolls back every committed child beneath it.
        stack[:] = [
            (transaction, effect)
            for transaction, effect in stack
            if not _belongs_to(transaction, previous_transaction)
        ]
        if not stack:
            effects.pop(key, None)


def _belongs_to(transaction, ancestor) -> bool:
    while transaction is not None:
        if transaction is ancestor:
            return True
        transaction = transaction.parent
    return False
