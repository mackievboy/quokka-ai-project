"""Internal, explicitly invoked import of the approved X-024 review bundle."""

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import asyncpg

from app.services.ad_execution import Artifact, Binding, EnginePin, ExecutionError, snapshot_hash


FIXTURE = 'x024-bindae-pair'
IMAGE_JOB = UUID('306ba061-f952-4ce6-9404-f363e4add30c')
ENGINE = EnginePin('X-024-art1-rc1', '29b68738499696a107f186358a6974b1f0332f181678423f0fa1fdeea72e8a9d')
SOURCE_SHA = '53fa888447ee481adb4361a15f3bd164e19eb72225f5fe35e7c31c6c75984aee'
POST_SHA = '4bca60be5f2ba702c853618cefd541a9063921b240447c908c4d8482f7a68cd8'
SNS_SHA = 'd87d2f4f1a76e17c36b3ec50ecd0111972d28d7c567a511d8b4d62a72813f04e'
FILES = {
    'final.png': ('sns', Artifact('sns_final', 'image/png', 3121538, SNS_SHA, 1122, 1687)),
    'app-512.jpg': ('sns', Artifact('app_thumbnail', 'image/jpeg', 76154,
                                  '4e67ee542c6be591c46187f1d623b97050b20bb1b5924e068e88080f04435f77', 512, 512, SNS_SHA)),
    'landing.png': ('landing', Artifact('landing_image', 'image/png', 2877659,
                                       'f63a844cd76ea5c3951dba7b9312eefd713622ec63b71448ebf4b2abdb0f5ca5', 1122, 1402)),
}
CONFLICTS = {
    'x024_fixture_not_authorized': 'ARCHIVE_NOT_AUTHORIZED',
    'x024_fixture_scope_conflict': 'ARCHIVE_SCOPE_CONFLICT',
    'x024_fixture_evidence_mismatch': 'ARCHIVE_EVIDENCE_MISMATCH',
}


def _read_bundle(directory):
    directory = Path(directory)
    try:
        assets = {}
        for filename, (_, artifact) in FILES.items():
            with (directory / filename).open('rb') as image:
                body = image.read(artifact.byte_length + 1)
            artifact.verify(body, artifact.content_type)
            assets[filename] = body
        with (directory / 'post-reviewed.json').open('rb') as post:
            response = post.read(65537)
        if hashlib.sha256(response).hexdigest() != POST_SHA:
            raise ExecutionError('ARCHIVE_EVIDENCE_MISMATCH')
        return assets, response.decode('utf-8')
    except OSError:
        raise ExecutionError('ARCHIVE_BUNDLE_UNAVAILABLE') from None


class X024ArchiveReview:
    """The caller supplies an authorized importer pool and an explicit R2 writer."""

    def __init__(self, pool, storage):
        self.pool, self.storage = pool, storage

    async def _record(self, store, job, actor, snapshot=None, post=None, receipts=None):
        try:
            async with self.pool.acquire(timeout=5) as connection:
                async with connection.transaction():
                    result = await connection.fetchval('SELECT ad_execution.register_x024_review($1,$2,$3,$4,$5,$6)',
                                                       store, job, actor, snapshot, post, receipts, timeout=5)
            return json.loads(result)
        except asyncpg.CheckViolationError as error:
            raise ExecutionError(CONFLICTS.get(error.constraint_name, 'ARCHIVE_UNAVAILABLE')) from None
        except (asyncpg.PostgresError, TimeoutError):
            raise ExecutionError('ARCHIVE_UNAVAILABLE') from None

    async def register(self, actor, store_id, job_id, directory):
        if any(not isinstance(value, UUID) for value in (actor, store_id, job_id)):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        images, post = await asyncio.to_thread(_read_bundle, directory)
        state = await self._record(store_id, job_id, actor)
        result = {'revision': 1, 'mode': 'archive', 'publish_eligible': False, 'brief_applied': False}
        if state['confirmed']:
            return {**result, 'replayed': True}

        snapshot = state['snapshot']
        original = uuid5(NAMESPACE_URL, f'quokka:archive-source:{SOURCE_SHA}')
        deadline = datetime.now(timezone.utc) + timedelta(seconds=30)
        receipts = {}
        async with asyncio.timeout(30):
            for filename, (channel, artifact) in FILES.items():
                dispatch = uuid5(job_id, f'{FIXTURE}:{channel}')
                binding = Binding(store_id, job_id, 1, channel, 1, dispatch, snapshot_hash(snapshot),
                                  original, SOURCE_SHA, IMAGE_JOB, 1, ENGINE)
                receipt = await self.storage.ensure(binding, artifact, images[filename], 8, write_deadline=deadline)
                if receipt.get('object_key') != artifact.object_key(binding):
                    raise ExecutionError('ARCHIVE_EVIDENCE_MISMATCH')
                receipts[artifact.name] = receipt
        canonical = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        confirmed = await self._record(store_id, job_id, actor, canonical, post, json.dumps(receipts))
        if not confirmed['confirmed']:
            raise ExecutionError('ARCHIVE_UNAVAILABLE')
        return {**result, 'replayed': confirmed['replayed']}
