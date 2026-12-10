"""Explicit bounded worker candidate. No import-time connections or background loop."""
import asyncio
from datetime import datetime, timezone
from typing import Protocol

from app.services.ad_execution import Artifact, Binding, ExecutionError, Observation


class Producer(Protocol):
    """Service adapter validates remote terminal evidence and original bytes.

    render may spend model budget; lookup/fetch MUST NOT initiate generation.
    A future LLM/Image adapter owns the /brief -> Image -> /post mapping.
    """
    async def render(self, binding: Binding, remaining: float) -> Observation: ...
    async def lookup(self, binding: Binding, remaining: float) -> Observation: ...
    async def fetch(self, binding: Binding, artifact: Artifact, remaining: float) -> tuple[bytes,str]: ...


class ExecutionWorker:
    def __init__(self, repository, producer: Producer, storage, *, clock=None):
        self.repository,self.producer,self.storage = repository,producer,storage
        self.clock = clock or (lambda:datetime.now(timezone.utc))

    def remaining(self, value):
        return max(0,(value.deadline-self.clock()).total_seconds())

    async def run_once(self):
        value = await self.repository.claim()
        if value is None:
            return False
        await self._execute(value,reconcile=False)
        return True

    async def reconcile(self, dispatch_id):
        """Operator-triggered result lookup. Never calls render or allocates an attempt."""
        value = await self.repository.reconcile_claim(dispatch_id)
        await self._execute(value,reconcile=True)

    async def _execute(self, value, *, reconcile):
        try:
            async with asyncio.timeout(self.remaining(value)):
                result = value.observation
                if result is not None and result.outcome!='rendered':
                    result = None
                if result is None:
                    budget = min(value.generation_seconds,self.remaining(value))
                    async with asyncio.timeout(budget):
                        operation = self.producer.lookup if reconcile else self.producer.render
                        result = await operation(value.binding,budget)
                    if type(result) is not Observation or result.binding!=value.binding:
                        raise ExecutionError('MISBOUND_OBSERVATION')
                    await self.repository.observe(value,result)
                if result.outcome!='rendered':
                    return
                if not await self.repository.may_store(value):
                    await self.repository.hold(value)
                    return
                receipts = []
                # One storage deadline for ALL artifacts; no per-artifact budget reset.
                async with asyncio.timeout(min(value.storage_seconds,self.remaining(value))):
                    for artifact in result.artifacts:
                        if not await self.repository.may_store(value):
                            await self.repository.hold(value)
                            return
                        body,content_type = await self.producer.fetch(value.binding,artifact,self.remaining(value))
                        artifact.verify(body,content_type)
                        receipts.append(await self.storage.ensure(value.binding,artifact,body,self.remaining(value),
                            write_deadline=value.execution_deadline))
                await self.repository.complete(value,receipts)
        except asyncio.CancelledError:
            try:
                await self.repository.uncertain(value)
            except ExecutionError:
                pass  # expired lease is swept to unknown, never reclaimed for render
            raise
        except Exception:
            try:
                await self.repository.uncertain(value)
            except ExecutionError:
                pass
            # Safe failure status is durable; raw provider exceptions are not logged.
            raise ExecutionError('EXECUTION_NEEDS_RECONCILIATION') from None
