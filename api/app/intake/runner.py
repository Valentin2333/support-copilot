"""Background processing of tickets that arrive through the webhook.

The webhook answers as soon as the ticket is stored; the agent runs afterwards in a task
owned by `IntakeRunner`, so n8n never waits on the LLM. At most `max_concurrency` runs
happen at once. On startup the runner picks up webhook tickets left in 'received' by a
crash or restart; on shutdown it starts nothing new, waits briefly for running tasks,
then cancels what is left (an interrupted run puts its ticket back to 'received', see
`service.process_ticket`).

Failures are logged by exception class only, never with ticket text.
"""

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from app.agent.graph import TicketAgent
from app.tickets import service

logger = logging.getLogger(__name__)

SHUTDOWN_GRACE_SECONDS = 5.0
# On startup the database may still be coming up: wait this long for a connection.
RECOVERY_POOL_TIMEOUT_SECONDS = 30.0


class IntakeRunner:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        agent: TicketAgent,
        max_concurrency: int,
        *,
        demo_mode: bool,
    ) -> None:
        self._pool = pool
        self._agent = agent
        self._demo_mode = demo_mode  # DEMO_MODE: replies are recorded as not sent
        self._slots = asyncio.Semaphore(max_concurrency)
        self._tasks: set[asyncio.Task[None]] = set()
        self._scheduled: set[UUID] = set()  # queued or running, so never scheduled twice
        self._closed = False

    @property
    def is_closing(self) -> bool:
        """True once shutdown has begun: nothing new is scheduled any more."""
        return self._closed

    def schedule(self, ticket_id: UUID) -> bool:
        """Process the ticket in the background. False if it is already scheduled or
        the runner is shutting down (the ticket stays 'received' for the next start)."""
        if self._closed or ticket_id in self._scheduled:
            return False
        self._scheduled.add(ticket_id)
        self._start(self._process(ticket_id), name=f"process-ticket-{ticket_id}")
        return True

    def recover_in_background(self) -> None:
        """Schedule every ticket left in 'received', without delaying startup."""
        self._start(self._recover(), name="recover-received-tickets")

    async def wait_idle(self) -> None:
        """Wait until nothing is queued or running, including tasks scheduled while
        waiting. For tests; the API itself never waits for its background runs."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def close(self, grace_seconds: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """Stop taking work, give running tasks a moment, then cancel the rest."""
        self._closed = True
        if not self._tasks:
            return
        _, still_running = await asyncio.wait(set(self._tasks), timeout=grace_seconds)
        for task in still_running:
            task.cancel()
        await asyncio.gather(*still_running, return_exceptions=True)
        if still_running:
            logger.warning("Cancelled %d ticket runs at shutdown", len(still_running))

    def _start(self, coroutine: Coroutine[Any, Any, None], name: str) -> None:
        task = asyncio.create_task(coroutine, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _process(self, ticket_id: UUID) -> None:
        try:
            async with self._slots:
                if self._closed:
                    # Shutting down: do not start a new run. The ticket stays 'received'
                    # and is picked up again on the next start.
                    return
                await service.process_ticket(
                    self._pool, self._agent, ticket_id, demo_mode=self._demo_mode
                )
        except Exception as error:
            logger.error(
                "Background processing of ticket %s failed: %s", ticket_id, type(error).__name__
            )
        finally:
            self._scheduled.discard(ticket_id)

    async def _recover(self) -> None:
        try:
            ticket_ids = await service.unprocessed_webhook_tickets(
                self._pool, wait_seconds=RECOVERY_POOL_TIMEOUT_SECONDS
            )
        except Exception as error:
            logger.warning(
                "Could not look for unprocessed tickets at startup (%s); run "
                "`python -m app.tickets.process_pending` once the database is up",
                type(error).__name__,
            )
            return
        scheduled = sum(self.schedule(ticket_id) for ticket_id in ticket_ids)
        if scheduled:
            logger.info("Scheduled %d unprocessed tickets left from an earlier run", scheduled)
