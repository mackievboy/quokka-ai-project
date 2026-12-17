"""Read the owner-safe PR #69 result projection without queue or storage writes."""

import json
from uuid import UUID

from app.security.store_access import OwnerError, OwnerUnavailable
from app.services.owner_result_images import ASSET_TYPES, OwnerResultAsset


def _channel_status(row, workflow):
    state = row['state']
    can_retry = (state == 'failed' and row['retry_safe'] and row['attempt'] < workflow['max_attempts']
                 and workflow['in_time'] and not workflow['cancel_requested']
                 and workflow['state'] not in ('held', 'unknown'))
    reason = row['hold_reason'] or {
        'unknown': 'RESULT_CONFIRMATION_PENDING', 'failed': 'CHANNEL_FAILED', 'held': 'REVIEW_REQUIRED',
    }.get(state)
    return dict(channel=row['channel'], state=state, attempt=row['attempt'], reason_code=reason,
                allowed_actions=['retry'] if can_retry else [])


async def read_owner_status(connection, actor, store_id, job_id, *, include_admission=False):
    permitted = await connection.fetchrow('''
        SELECT j.state, j.version
        FROM public.ad_jobs j
        JOIN public.store_memberships m ON m.store_id = j.store_id
        JOIN public.stores s ON s.id = j.store_id
        WHERE j.id = $1 AND j.store_id = $2 AND m.user_id = $3
          AND m.revoked_at IS NULL AND s.deleted_at IS NULL
    ''', job_id, store_id, actor)
    if permitted is None:
        raise OwnerError('JOB_NOT_FOUND')

    head = await connection.fetchrow('''
        SELECT current_revision, confirmed_revision
        FROM ad_execution.heads WHERE job_id = $1 AND store_id = $2
    ''', job_id, store_id)
    if head is None:
        if include_admission:
            return dict(admission_state=permitted['state'], admission_version=permitted['version'],
                        current_revision=None, confirmed_revision=None, state=None, stage=None,
                        channels=[], confirmed_result=None)
        return None

    current_revision = head['current_revision']
    confirmed_revision = head['confirmed_revision']
    current = await connection.fetchrow('''
        SELECT w.stage, w.state, w.hold_reason, r.cancel_requested, r.max_attempts,
               r.deadline > clock_timestamp() AS in_time
        FROM ad_execution.workflows w
        JOIN ad_execution.runs r USING (job_id, revision, store_id)
        WHERE w.job_id = $1 AND w.store_id = $2 AND w.revision = $3
    ''', job_id, store_id, current_revision)
    if current is None:
        raise OwnerUnavailable()

    rows = await connection.fetch('''
        SELECT DISTINCT ON (channel) channel, state, attempt, retry_safe, hold_reason
        FROM ad_execution.attempts WHERE job_id = $1 AND store_id = $2 AND revision = $3
        ORDER BY channel, attempt DESC
    ''', job_id, store_id, current_revision)
    channels = [_channel_status(row, current) for row in rows]

    confirmed = None
    if confirmed_revision is not None:
        saved = await connection.fetchrow('''
            SELECT CASE WHEN post_response ? 'content'
                        THEN post_response #>> '{content,instagram_caption}'
                        ELSE post_response ->> 'post' END AS instagram_caption,
                   CASE WHEN NOT (post_response ? 'content')
                             AND jsonb_typeof(post_response -> 'short_post') = 'string'
                        THEN post_response ->> 'short_post' END AS short_post,
                   COALESCE(post_response -> 'content', post_response) ->> 'landing_intro' AS landing_intro,
                   COALESCE(post_response -> 'content', post_response) -> 'hashtags' AS hashtags
            FROM ad_execution.workflows
            WHERE job_id = $1 AND store_id = $2 AND revision = $3 AND post_response IS NOT NULL
        ''', job_id, store_id, confirmed_revision)
        if saved:
            confirmed = dict(revision=confirmed_revision, instagram_caption=saved['instagram_caption'],
                             short_post=saved['short_post'], landing_intro=saved['landing_intro'],
                             hashtags=json.loads(saved['hashtags']))

    states = {item['state'] for item in channels}
    workflow_state = current['state']
    reason = current['hold_reason'] or {
        'unknown': 'RESULT_CONFIRMATION_PENDING', 'held': 'REVIEW_REQUIRED',
    }.get(workflow_state)
    if confirmed_revision == current_revision:
        state = 'stored'
    elif workflow_state == 'unknown' or 'unknown' in states:
        state, reason = 'unknown', 'RESULT_CONFIRMATION_PENDING'
    elif workflow_state == 'held' or 'held' in states:
        state, reason = 'held', reason or 'REVIEW_REQUIRED'
    elif 'stored' in states and states & {'failed', 'held', 'cancelled'}:
        state = 'partial'
    elif states == {'cancelled'}:
        state = 'cancelled'
    else:
        state = 'processing'

    can_cancel = workflow_state in ('queued', 'running', 'unknown') and not current['cancel_requested']
    return dict(current_revision=current_revision, confirmed_revision=confirmed_revision,
                admission_state=permitted['state'], admission_version=permitted['version'], stage=current['stage'],
                state=state, workflow_state=workflow_state, cancel_requested=current['cancel_requested'],
                publish_eligible=True,
                reason_code=reason, channels=channels, confirmed_result=confirmed,
                allowed_actions=['cancel'] if can_cancel else [])


class OwnerResultRepository:
    def __init__(self, database):
        self.database = database

    async def owner_status(self, actor, store_id, job_id, *, include_admission=False, include_assets=False):
        if any(not isinstance(value, UUID) for value in (actor, store_id, job_id)):
            raise OwnerError('JOB_NOT_FOUND')
        async with self.database.transaction(actor) as connection:
            view = await read_owner_status(connection, actor, store_id, job_id, include_admission=True)
            if view['current_revision'] is None:
                archive = await self._archive_result(connection, store_id, job_id)
                if archive is not None:
                    view.update(archive)
                elif not include_admission:
                    return None
            if include_assets and view['confirmed_result'] is not None:
                view['assets'] = await self._assets(connection, store_id, job_id, archive=view.get('mode') == 'archive')
            return view

    async def owner_asset(self, actor, store_id, job_id, name):
        if name not in ASSET_TYPES or any(not isinstance(value, UUID) for value in (actor, store_id, job_id)):
            raise OwnerError('JOB_NOT_FOUND')
        async with self.database.transaction(actor) as connection:
            assets = await self._assets(connection, store_id, job_id)
            if not assets and await self._archive_available(connection):
                assets = await self._assets(connection, store_id, job_id, archive=True)
            if name not in assets:
                raise OwnerError('JOB_NOT_FOUND')
            return assets[name]

    @staticmethod
    async def _archive_available(connection):
        return await connection.fetchval("SELECT to_regprocedure('ad_execution.owner_x024_review(uuid,uuid)') IS NOT NULL")

    @classmethod
    async def _archive_result(cls, connection, store_id, job_id):
        if not await cls._archive_available(connection):
            return None
        row = await connection.fetchrow('SELECT * FROM ad_execution.owner_x024_review($1,$2)', store_id, job_id)
        if row is None:
            return None
        if row['publish_eligible'] is not False or row['brief_applied'] is not False:
            raise OwnerUnavailable()
        return dict(mode='archive', fixture_id=row['fixture_id'], publish_eligible=False, brief_applied=False,
                    state='stored', stage='post', current_revision=1, confirmed_revision=1,
                    channels=[dict(channel=channel, state='stored', attempt=1) for channel in ('sns', 'landing')],
                    confirmed_result=dict(revision=1, instagram_caption=row['instagram_caption'],
                                          short_post=None, landing_intro=row['landing_intro'],
                                          hashtags=json.loads(row['hashtags'])))

    @staticmethod
    async def _assets(connection, store_id, job_id, *, archive=False):
        if archive:
            rows = await connection.fetch('SELECT * FROM ad_execution.owner_x024_review_assets($1,$2)', store_id, job_id)
        else:
            rows = await connection.fetch('SELECT * FROM ad_execution.owner_result_assets($1,$2)', store_id, job_id)
        assets = [OwnerResultAsset.from_row(row, store_id, job_id) for row in rows]
        return {asset.name: asset for asset in assets}
