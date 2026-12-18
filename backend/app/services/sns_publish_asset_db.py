"""#123 SQL session on the separate approver LOGIN. No publisher inheritance."""
import asyncio
from contextlib import asynccontextmanager
import math
from uuid import UUID

from app.services.sns_approvals import audit_approver
from app.services.sns_publication import PublicationError, require


class ApproverPublishAssetDatabase:
    """Caller supplies JWT actor; every short transaction audits exact privileges.

    No business tables are granted. The migration's RLS helper checks current
    membership, undeleted store, job ownership and the transaction-local store.
    R2/LLM operations happen after this context exits.
    """
    def __init__(self, pool, *, timeout=5,caption_consents=False):
        require(type(timeout) in (int,float) and math.isfinite(timeout) and 0<timeout<=10,
                'INVALID_PUBLICATION_CONFIGURATION')
        self.pool,self.timeout=pool,timeout
        require(type(caption_consents) is bool,'INVALID_PUBLICATION_CONFIGURATION')
        self.caption_consents=caption_consents

    @asynccontextmanager
    async def transaction(self, actor, store_id, *, readonly=False):
        require(isinstance(actor,UUID) and isinstance(store_id,UUID) and type(readonly) is bool,
                'NOT_AUTHORIZED')
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    async with connection.transaction(isolation='read_committed',readonly=readonly):
                        if not readonly:
                            await connection.execute('SET TRANSACTION READ WRITE')
                        await audit_approver(connection,write=not readonly,publish_assets=True,
                                             caption_consents=self.caption_consents)
                        await connection.fetchval("SELECT set_config('quokka.user_id',$1,true)",str(actor))
                        await connection.fetchval("SELECT set_config('quokka.publish_asset_store_id',$1,true)",str(store_id))
                        yield connection
        except asyncio.CancelledError:
            raise
        except PublicationError:
            raise
        except Exception:
            raise PublicationError('APPROVAL_DATABASE_UNAVAILABLE') from None
