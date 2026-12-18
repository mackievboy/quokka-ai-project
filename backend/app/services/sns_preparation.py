"""#74 internal prepare attempt ledger. No HTTP/router, URL issuance or Meta code list.

The injected producer validates its wire response. The injected policy checks
current authority and approved inputs/URL lifetime before EVERY attempt.
"""
import asyncio
from dataclasses import dataclass,replace
from datetime import datetime,timedelta,timezone
import json
from uuid import UUID,uuid4

from app.services.sns_locking import lock_publication_account
from app.services.sns_prepare_trace import PrepareHTTPFailure, PrepareTrace
from app.services.sns_publication import (PreparedPublication,PublicationItem,PublicationError,
    canonical,fingerprint,identifier,digest,aware,require)


@dataclass(frozen=True)
class PreparationBudgets:
    """Initial development values, configurable together rather than a fixed SLO."""
    finish_seconds: int = 960
    timeout_seconds: int = 1020
    lease_seconds: int = 1200
    min_url_seconds: int = 1200
    new_request_margin: int = 60

    def __post_init__(self):
        require(all(type(v) is int and 0<v<=7200 for v in (
            self.finish_seconds,self.timeout_seconds,self.lease_seconds,
            self.min_url_seconds,self.new_request_margin)),'INVALID_PUBLICATION_CONFIGURATION')
        require(self.new_request_margin<self.finish_seconds<self.timeout_seconds<self.lease_seconds
                and self.min_url_seconds>self.finish_seconds,'INVALID_PUBLICATION_CONFIGURATION')


@dataclass(frozen=True,repr=False)
class PreparationSpec:
    request_id: UUID
    account_id: str
    items: tuple[PublicationItem,...]
    content_hash: str
    valid_until: datetime
    expected_caption: str | None = None

    def __post_init__(self):
        require(isinstance(self.request_id,UUID))
        identifier(self.account_id);digest(self.content_hash);aware(self.valid_until)
        require(type(self.items) is tuple and 1<=len(self.items)<=10
                and all(type(v) is PublicationItem for v in self.items))
        require(len({i.job_id for i in self.items})==len(self.items)
                and len({i.approval_id for i in self.items})==len(self.items))
        for item in self.items:item.__post_init__()
        if self.expected_caption is not None:
            require(type(self.expected_caption) is str and bool(self.expected_caption.strip())
                    and len(self.expected_caption)<=2200,'INVALID_PUBLICATION_CONFIGURATION')
        canonical(self.data())

    def data(self):
        result=dict(request_id=str(self.request_id),account_id=self.account_id,
            items=[i.data() for i in self.items],content_hash=self.content_hash,
            valid_until=aware(self.valid_until).isoformat())
        if self.expected_caption is not None:result['expected_caption']=self.expected_caption
        return result

    @property
    def sha256(self):return fingerprint(self.data())

    def source_check(self):
        # Only reuse Backend approval/current-source checks; never save or publish
        # this synthetic container/caption. No shared schema is being constructed.
        return PreparedPublication(self.request_id,self.account_id,'0','Internal source check',
            self.items,tuple(range(len(self.items))),(),self.valid_until)


@dataclass(frozen=True,repr=False)
class PreparationLease:
    spec: PreparationSpec
    attempt: int
    token: UUID
    deadline_at: datetime
    timeout_at: datetime
    lease_until: datetime

    def __post_init__(self):
        require(type(self.spec) is PreparationSpec and type(self.attempt) is int
                and self.attempt in (1,2) and isinstance(self.token,UUID))
        require(aware(self.deadline_at)<aware(self.timeout_at)<aware(self.lease_until))


@dataclass(frozen=True,repr=False)
class PreparationEvidence:
    """Safe wire timestamps; arrival and remote execution finish stay distinct."""
    prepare_call_id: UUID
    prepared_at: datetime
    execution_finished_at: datetime
    received_at: datetime
    deadline_at: datetime
    remote_expires_at: datetime

    def data(self):
        require(isinstance(self.prepare_call_id,UUID))
        return dict(prepare_call_id=str(self.prepare_call_id), **{
            name:aware(getattr(self,name)).isoformat() for name in (
                'prepared_at','execution_finished_at','received_at','deadline_at','remote_expires_at')})


@dataclass(frozen=True,repr=False)
class PreparationReply:
    request_id: UUID
    attempt: int
    token: UUID
    # Internal classified reply; transport arrival/DB ended_at do not prove the
    # producer finished child tasks by deadline. The optional consumed wire
    # evidence below still needs approved clock and validate_reply policies.
    outcome: str  # prepared / retryable / permanent
    plan: PreparedPublication | None = None
    error_code: str | None = None
    evidence: PreparationEvidence | None = None
    trace: PrepareTrace | None = None

    def bounded(self,lease):
        """Freeze the effective Backend deadline before hashing/approval checks."""
        self.data()
        if self.plan:
            return replace(self,plan=replace(self.plan,expires_at=min(
                aware(self.plan.expires_at),aware(lease.spec.valid_until))))
        return self

    def data(self):
        import re
        require(isinstance(self.request_id,UUID) and isinstance(self.token,UUID)
                and type(self.attempt) is int and self.attempt in (1,2)
                and self.outcome in ('prepared','retryable','permanent'))
        if self.outcome=='prepared':
            require(type(self.plan) is PreparedPublication and self.error_code is None)
            self.plan.__post_init__()
        else:
            require(self.plan is None and type(self.error_code) is str
                    and re.fullmatch('[A-Z][A-Z0-9_]{0,79}',self.error_code))
        result=dict(request_id=str(self.request_id),attempt=self.attempt,token=str(self.token),
                    outcome=self.outcome,plan=self.plan.data() if self.plan else None,error_code=self.error_code)
        if self.evidence is not None:
            require(type(self.evidence) is PreparationEvidence)
            result['evidence']=self.evidence.data()
        if self.trace is not None:
            require(type(self.trace) is PrepareTrace)
            result['trace']=self.trace.data()
        return result

    def check(self,lease):
        self.data()
        require((self.request_id,self.attempt,self.token)==
                (lease.spec.request_id,lease.attempt,lease.token),'PREPARATION_REPLY_MISMATCH')
        if self.trace is not None:
            require(self.trace.request_id==self.request_id
                    and self.trace.prepare_call_id!=lease.token
                    and self.trace.outcome=='PREPARED' and self.outcome=='prepared'
                    and self.plan is not None and self.trace.container_id==self.plan.container_id,
                    'PREPARATION_REPLY_MISMATCH')
        if self.evidence is not None:
            require(self.evidence.prepare_call_id!=lease.token
                    and aware(self.evidence.deadline_at)==aware(lease.deadline_at),
                    'PREPARATION_REPLY_MISMATCH')
        if self.plan:
            require((self.plan.request_id,self.plan.account_id,self.plan.items)==
                    (lease.spec.request_id,lease.spec.account_id,lease.spec.items)
                    and self.plan.expires_at<=lease.spec.valid_until,'PREPARATION_REPLY_MISMATCH')


class PreparationRepository:
    """Shares #73's dedicated audited publisher pool, independent of #69 worker."""
    def __init__(self,publication_repository,*,budgets=PreparationBudgets()):
        require(type(budgets) is PreparationBudgets,'INVALID_PUBLICATION_CONFIGURATION')
        self.publications,self.budgets=publication_repository,budgets

    async def reserve_call(self, lease):
        """Return a committed, stable wire ID, never a permission to re-send.

        Only the current running attempt may reserve/reload an ID. Callers must
        still use begin() and the existing source/approval policies before HTTP.
        A lost COMMIT acknowledgement returns no ID; a later explicit lookup of
        the same running attempt reuses its row rather than minting another ID.
        """
        require(type(lease) is PreparationLease, 'PREPARATION_REPLY_MISMATCH')
        lease.__post_init__()
        lease.spec.__post_init__()
        async with self.publications.transaction() as c:
            await c.execute("SELECT pg_advisory_xact_lock(hashtextextended('sns_prepare:'||$1,0))",
                            str(lease.spec.request_id))
            row = await c.fetchrow('SELECT * FROM sns_publish.preparations '
                'WHERE request_id=$1 AND attempt=$2 FOR UPDATE', lease.spec.request_id, lease.attempt)
            require(row is not None and row['token'] == lease.token
                    and row['input_hash'] == lease.spec.sha256
                    and all(row[key] == getattr(lease, key) for key in
                            ('deadline_at', 'timeout_at', 'lease_until')),
                    'PREPARATION_REPLY_MISMATCH')
            latest = await c.fetchval('SELECT max(attempt) FROM sns_publish.preparations WHERE request_id=$1',
                                      lease.spec.request_id)
            now = await c.fetchval('SELECT clock_timestamp()')
            require(row['state'] == 'running' and latest == lease.attempt
                    and now < lease.deadline_at - timedelta(seconds=self.budgets.new_request_margin),
                    'PREPARATION_RESTART_FORBIDDEN')
            reserved = await c.fetchrow('SELECT token,input_hash,prepare_call_id '
                'FROM sns_publish.preparation_calls WHERE request_id=$1 AND attempt=$2',
                lease.spec.request_id, lease.attempt)
            if reserved is None:
                call_id = uuid4()
                require(call_id != lease.token, 'PREPARATION_REPLY_MISMATCH')
                await c.execute('INSERT INTO sns_publish.preparation_calls('
                    'request_id,attempt,token,input_hash,prepare_call_id) VALUES($1,$2,$3,$4,$5)',
                    lease.spec.request_id, lease.attempt, lease.token, lease.spec.sha256, call_id)
            else:
                require(reserved['token'] == lease.token and reserved['input_hash'] == lease.spec.sha256
                        and isinstance(reserved['prepare_call_id'], UUID)
                        and reserved['prepare_call_id'] != lease.token, 'PREPARATION_REPLY_MISMATCH')
                call_id = reserved['prepare_call_id']
        return call_id  # transaction exit (including COMMIT) completed successfully

    async def begin(self,spec,*,retry=False):
        require(type(spec) is PreparationSpec and type(retry) is bool)
        spec.__post_init__()
        async with self.publications.transaction() as c:
            # A request row need not exist yet. Share the publication/approval
            # account lock before taking the preparation and source locks.
            await lock_publication_account(c, spec.account_id)
            await c.execute("SELECT pg_advisory_xact_lock(hashtextextended('sns_prepare:'||$1,0))",str(spec.request_id))
            previous=await c.fetchrow('SELECT * FROM sns_publish.preparations WHERE request_id=$1 ORDER BY attempt DESC LIMIT 1 FOR UPDATE',spec.request_id)
            if previous:
                require(previous['input_hash']==spec.sha256,'IDEMPOTENCY_CONFLICT')
                require(retry and previous['attempt']==1 and previous['state']=='finished'
                        and previous['outcome']=='retryable','PREPARATION_RESTART_FORBIDDEN')
                attempt=2
            else:
                require(not retry,'PREPARATION_RESTART_FORBIDDEN');attempt=1
            require(not await c.fetchval('SELECT EXISTS(SELECT 1 FROM sns_publish.requests WHERE id=$1)',spec.request_id),
                    'PREPARATION_RESTART_FORBIDDEN')
            if getattr(self.publications,'caption_consents',False):
                for item in spec.items:
                    reused=await c.fetchval("SELECT EXISTS(SELECT 1 FROM sns_publish.preparations "
                        "WHERE account_id=$1 AND request_id<>$2 AND input_data @> "
                        "jsonb_build_object('items',jsonb_build_array(jsonb_build_object('approval_id',$3::text))))",
                        spec.account_id,spec.request_id,str(item.approval_id))
                    require(not reused,'PREPARATION_RESTART_FORBIDDEN')
            await c.execute('SELECT sns_publish.lock_sources($1::uuid[])',[i.approval_id for i in spec.items])
            if getattr(self.publications,'caption_consents',False):
                reason=await self.publications._sources(c,spec.source_check(),check_caption=False)
            else:
                reason=await self.publications._sources(c,spec.source_check())
            require(reason is None,reason)
            now=await c.fetchval('SELECT clock_timestamp()')
            lease=PreparationLease(spec,attempt,uuid4(),now+timedelta(seconds=self.budgets.finish_seconds),
                now+timedelta(seconds=self.budgets.timeout_seconds),now+timedelta(seconds=self.budgets.lease_seconds))
            await c.execute('INSERT INTO sns_publish.preparations(request_id,attempt,token,account_id,input_hash,input_data,deadline_at,timeout_at,lease_until) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb,$7,$8,$9)',spec.request_id,attempt,lease.token,spec.account_id,spec.sha256,
                canonical(spec.data()).decode(),lease.deadline_at,lease.timeout_at,lease.lease_until)
            return lease  # committed before producer is called

    async def finish(self,lease,reply):
        reply=reply.bounded(lease)
        reply.check(lease)
        body=reply.data();result_hash=fingerprint(body)
        async with self.publications.transaction() as c:
            row=await c.fetchrow('SELECT * FROM sns_publish.preparations WHERE request_id=$1 AND attempt=$2 FOR UPDATE',lease.spec.request_id,lease.attempt)
            require(row is not None and row['token']==lease.token and row['input_hash']==lease.spec.sha256,
                    'PREPARATION_REPLY_MISMATCH')
            if reply.evidence is not None:
                call_id = await c.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls '
                    'WHERE request_id=$1 AND attempt=$2 AND token=$3 AND input_hash=$4',
                    lease.spec.request_id, lease.attempt, lease.token, lease.spec.sha256)
                require(call_id == reply.evidence.prepare_call_id, 'PREPARATION_REPLY_MISMATCH')
            if reply.trace is not None:
                call_id = await c.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls '
                    'WHERE request_id=$1 AND attempt=$2 AND token=$3 AND input_hash=$4',
                    lease.spec.request_id, lease.attempt, lease.token, lease.spec.sha256)
                require(call_id == reply.trace.prepare_call_id, 'PREPARATION_REPLY_MISMATCH')
            # Append even a late, correctly bound response. Never overwrite a newer
            # attempt or a previously unknown outcome and never publish from it.
            await c.execute('INSERT INTO sns_publish.preparation_observations(id,request_id,attempt,token,payload_hash,payload) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb) ON CONFLICT(token,payload_hash) DO NOTHING',uuid4(),
                lease.spec.request_id,lease.attempt,lease.token,result_hash,canonical(body).decode())
            latest=await c.fetchval('SELECT max(attempt) FROM sns_publish.preparations WHERE request_id=$1',lease.spec.request_id)
            now=await c.fetchval('SELECT clock_timestamp()')
            # Backend recording time/local acceptance window, not LLM end time.
            # Receipt at 980s alone proves neither violation nor compliance with
            # the producer's 960s deadline; validate_reply needs remote evidence.
            if row['state']!='running' or latest!=lease.attempt or now>=row['timeout_at']:
                if row['state']=='running':
                    await c.execute("UPDATE sns_publish.preparations SET state='unknown',outcome='unknown',result_hash=$3 WHERE request_id=$1 AND attempt=$2",
                        lease.spec.request_id,lease.attempt,result_hash)
                return False
            await c.execute("UPDATE sns_publish.preparations SET state='finished',outcome=$3,result_hash=$4 WHERE request_id=$1 AND attempt=$2",
                lease.spec.request_id,lease.attempt,reply.outcome,result_hash)
            return True

    async def record_rejected_reply(self,lease,reply):
        """Retain a bound container/trace without accepting a different approved caption."""
        reply=reply.bounded(lease)
        reply.check(lease)
        require(reply.outcome=='prepared' and reply.plan is not None,'INVALID_PREPARATION_RESULT')
        body=dict(outcome='unknown',error_code='APPROVED_CONTENT_MISMATCH',rejected_reply=reply.data())
        result_hash=fingerprint(body)
        async with self.publications.transaction() as c:
            row=await c.fetchrow('SELECT * FROM sns_publish.preparations '
                'WHERE request_id=$1 AND attempt=$2 FOR UPDATE',lease.spec.request_id,lease.attempt)
            require(row is not None and row['token']==lease.token and row['input_hash']==lease.spec.sha256,
                'PREPARATION_REPLY_MISMATCH')
            if reply.evidence is not None:
                call=await c.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls '
                    'WHERE request_id=$1 AND attempt=$2 AND token=$3 AND input_hash=$4',
                    lease.spec.request_id,lease.attempt,lease.token,lease.spec.sha256)
                require(call==reply.evidence.prepare_call_id,'PREPARATION_REPLY_MISMATCH')
            await c.execute('INSERT INTO sns_publish.preparation_observations(id,request_id,attempt,token,payload_hash,payload) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb) ON CONFLICT(token,payload_hash) DO NOTHING',uuid4(),
                lease.spec.request_id,lease.attempt,lease.token,result_hash,canonical(body).decode())
            await c.execute("UPDATE sns_publish.preparations SET state='unknown',outcome='unknown',result_hash=$4 "
                "WHERE request_id=$1 AND attempt=$2 AND token=$3 AND state='running'",
                lease.spec.request_id,lease.attempt,lease.token,result_hash)

    async def record_failure(self,lease,trace):
        """Persist validated failure evidence without authorizing retry/materialization.

        A definitive precheck failure is terminal permanent. All Meta-related or
        unbound unexpected failures remain unknown, with tri-state send evidence.
        Late evidence is append-only and cannot change an already finished row.
        """
        require(type(trace) is PrepareTrace and trace.http_status!=200,
                'INVALID_PREPARATION_TRACE')
        detail=trace.data()
        require(trace.request_id==lease.spec.request_id and trace.prepare_call_id!=lease.token,
                'PREPARATION_REPLY_MISMATCH')
        body=dict(kind='prepare_http_failure',request_id=str(lease.spec.request_id),
                  attempt=lease.attempt,token=str(lease.token),trace=detail)
        result_hash=fingerprint(body)
        async with self.publications.transaction() as c:
            row=await c.fetchrow('SELECT * FROM sns_publish.preparations '
                'WHERE request_id=$1 AND attempt=$2 FOR UPDATE',lease.spec.request_id,lease.attempt)
            require(row is not None and row['token']==lease.token and row['input_hash']==lease.spec.sha256
                    and row['account_id']==lease.spec.account_id, 'PREPARATION_REPLY_MISMATCH')
            call_id=await c.fetchval('SELECT prepare_call_id FROM sns_publish.preparation_calls '
                'WHERE request_id=$1 AND attempt=$2 AND token=$3 AND input_hash=$4',
                lease.spec.request_id,lease.attempt,lease.token,lease.spec.sha256)
            require(call_id==trace.prepare_call_id,'PREPARATION_REPLY_MISMATCH')
            await c.execute('INSERT INTO sns_publish.preparation_observations(id,request_id,attempt,token,payload_hash,payload) '
                'VALUES($1,$2,$3,$4,$5,$6::jsonb) ON CONFLICT(token,payload_hash) DO NOTHING',
                uuid4(),lease.spec.request_id,lease.attempt,lease.token,result_hash,canonical(body).decode())
            latest=await c.fetchval('SELECT max(attempt) FROM sns_publish.preparations WHERE request_id=$1',lease.spec.request_id)
            now=await c.fetchval('SELECT clock_timestamp()')
            if row['state']!='running' or latest!=lease.attempt:
                return False
            permanent=(trace.outcome=='PRECHECK_FAILED' and trace.meta_attempted is False
                       and now<row['timeout_at'])
            await c.execute('UPDATE sns_publish.preparations SET state=$3,outcome=$4,result_hash=$5 '
                'WHERE request_id=$1 AND attempt=$2',lease.spec.request_id,lease.attempt,
                'finished' if permanent else 'unknown','permanent' if permanent else 'unknown',result_hash)
            return True

    async def uncertain(self,lease):
        async with self.publications.transaction() as c:
            await c.execute("UPDATE sns_publish.preparations SET state='unknown',outcome='unknown',result_hash=$4 "
                "WHERE request_id=$1 AND attempt=$2 AND token=$3 AND state='running'",
                lease.spec.request_id,lease.attempt,lease.token,fingerprint({'outcome':'unknown'}))

    async def materialize(self,lease,plan):
        """Use only the matching accepted preparation; source checks run again."""
        async with self.publications.transaction() as c:
            await c.execute("SELECT pg_advisory_xact_lock(hashtextextended('sns_prepare:'||$1,0))",str(lease.spec.request_id))
            row=await c.fetchrow('SELECT * FROM sns_publish.preparations WHERE request_id=$1 ORDER BY attempt DESC LIMIT 1 FOR UPDATE',lease.spec.request_id)
            require(row is not None and row['attempt']==lease.attempt and row['token']==lease.token
                    and row['state']=='finished' and row['outcome']=='prepared','PREPARATION_RESTART_FORBIDDEN')
            accepted=await c.fetchval('SELECT payload FROM sns_publish.preparation_observations WHERE token=$1 AND payload_hash=$2',lease.token,row['result_hash'])
            require(accepted is not None and json.loads(accepted)['plan']==plan.data(),'PREPARATION_REPLY_MISMATCH')
        # The successful preparation is terminal: begin() cannot restart it.
        # Publication save rechecks current approvals/inputs in its own transaction.
        return await self.publications.save(plan)


class PreparationService:
    def __init__(self,repository,producer,*,recheck,retry_validator,validate_reply,
                 budgets=PreparationBudgets()):
        require(all(callable(c) for c in (recheck,retry_validator,validate_reply)),
                'INVALID_PUBLICATION_CONFIGURATION')
        self.repository,self.producer=repository,producer
        self.recheck,self.retry_validator=recheck,retry_validator
        self.validate_reply=validate_reply
        require(type(budgets) is PreparationBudgets,'INVALID_PUBLICATION_CONFIGURATION')
        if isinstance(repository,PreparationRepository):
            require(repository.budgets==budgets,'INVALID_PUBLICATION_CONFIGURATION')
        self.budgets=budgets

    async def _policy(self,callback,*args):
        async with asyncio.timeout(5):
            return await callback(*args)

    async def execute(self,spec,*,url_expires_at,retry=False):
        # recheck includes cancellation, approved caption/input scope, allowlisted
        # account, immutable JPEG identity and container quota. No boolean fallback.
        require(await self._policy(self.recheck,spec) is True,'PREPARATION_NOT_AUTHORIZED')
        require(aware(url_expires_at)-datetime.now(timezone.utc)>=timedelta(seconds=self.budgets.min_url_seconds),
                'IMAGE_URL_EXPIRING')
        lease=await self.repository.begin(spec,retry=retry)
        try:
            require(await self._policy(self.recheck,spec) is True,'PREPARATION_NOT_AUTHORIZED')
            now=datetime.now(timezone.utc)
            require(aware(url_expires_at)-now>=timedelta(seconds=self.budgets.min_url_seconds),'IMAGE_URL_EXPIRING')
            require(now<lease.deadline_at-timedelta(seconds=self.budgets.new_request_margin),'PREPARATION_DEADLINE_EXCEEDED')
            remaining=(lease.timeout_at-datetime.now(timezone.utc)).total_seconds()
            require(remaining>0,'PREPARATION_DEADLINE_EXCEEDED')
            async with asyncio.timeout(remaining):
                reply=await self.producer.prepare(lease,url_expires_at=url_expires_at)
            require(type(reply) is PreparationReply,'INVALID_PREPARATION_RESULT')
            reply=reply.bounded(lease)
            reply.check(lease)
            # Confirms classified image exclusions and final caption/subset remain
            # inside the registered owner's approval. Structural checks alone do not.
            require(await self._policy(self.validate_reply,lease,reply) is True,
                    'INVALID_PREPARATION_RESULT')
            if reply.outcome=='retryable':
                # Adapter error label alone never authorizes retry. Backend policy
                # must classify the cause using URL/asset/authority evidence.
                require(await self._policy(self.retry_validator,lease,reply) is True,'UNVERIFIED_PREPARATION_RETRY')
            accepted=await self.repository.finish(lease,reply)
            require(accepted,'LATE_PREPARATION_RESULT')
            if reply.plan:
                return await self.repository.materialize(lease,reply.plan)
            return reply
        except asyncio.CancelledError:
            await self._uncertain(lease)
            raise
        except PrepareHTTPFailure as failure:
            try:
                await self.repository.record_failure(lease,failure.trace)
            except asyncio.CancelledError:
                await self._uncertain(lease)
                raise
            except Exception:
                await self._uncertain(lease)
            raise PublicationError('PREPARATION_RESULT_UNCONFIRMED') from None
        except Exception:
            await self._uncertain(lease)
            raise PublicationError('PREPARATION_RESULT_UNCONFIRMED') from None

    async def _uncertain(self,lease):
        try:await self.repository.uncertain(lease)
        except Exception:pass # durable running itself is never automatically reclaimed
