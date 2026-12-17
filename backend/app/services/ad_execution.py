"""Internal execution candidate. These types are not an Image/LLM wire schema."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from copy import deepcopy
import re
from typing import Literal
from uuid import UUID, uuid5

Channel = Literal['sns', 'landing']
MIME_EXTENSIONS = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp',
                   'image/svg+xml': 'svg', 'application/json': 'json'}
IMAGE_NAMES = {'final.png':'sns_final','base-art.png':'sns_base_art','artwork.svg':'sns_artwork',
    'information.svg':'sns_information','information-fields.json':'sns_information_fields',
    'app-512.jpg':'app_thumbnail','landing.png':'landing_image','landing-result.json':'landing_result'}
CHANNEL_HOLD_REASONS = frozenset({'ARTIFACT_INTEGRITY_MISMATCH'})
STAGE_HOLD_REASONS = frozenset({'POST_IMAGE_NOT_ELIGIBLE','ARTIFACT_INTEGRITY_MISMATCH',
    'INVALID_LLM_RESULT','LLM_RESULT_TOO_LARGE','BRIEF_NOT_POST_COMPATIBLE'})


class ExecutionError(Exception):
    def __init__(self, code, fields=()):
        self.code = code
        self.fields = tuple(fields)
        super().__init__('Advertisement execution could not be completed.')


def positive(value, maximum):
    if type(value) is not int or not 0 < value <= maximum:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    return value


def digest(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ExecutionError('INVALID_EXECUTION_INPUT')
    return value


def snapshot_hash(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def validated_brief_meta(meta):
    """Preserve producer-validated provenance; never expose it as an owner DTO."""
    if (type(meta) is not dict or type(meta.get('model')) is not str
            or type(meta.get('elapsed_seconds')) not in (int,float)
            or not math.isfinite(meta['elapsed_seconds']) or meta['elapsed_seconds']<0
            or any(type(meta.get(k)) is not int or meta[k]<0 for k in ('input_tokens','output_tokens'))):
        raise ExecutionError('INVALID_LLM_RESULT')
    try:
        if len(json.dumps(meta,ensure_ascii=False,allow_nan=False).encode('utf-8'))>65536:
            raise ValueError()
    except (TypeError,ValueError,UnicodeError,RecursionError):
        raise ExecutionError('INVALID_LLM_RESULT') from None
    return deepcopy(meta)


@dataclass(frozen=True, repr=False)
class Budgets:
    """Explicit development values; no production SLO or implicit defaults."""
    total_seconds: int
    generation_seconds: int
    storage_seconds: int
    max_attempts: int

    def __post_init__(self):
        positive(self.total_seconds, 86400)
        positive(self.generation_seconds, self.total_seconds)
        positive(self.storage_seconds, self.total_seconds)
        positive(self.max_attempts, 5)


@dataclass(frozen=True, repr=False)
class EnginePin:
    version: str
    package_sha256: str

    def __post_init__(self):
        if type(self.version) is not str or re.fullmatch('[A-Za-z0-9._-]{1,80}',self.version) is None:
            raise ExecutionError('INVALID_ENGINE_PIN')
        digest(self.package_sha256)


@dataclass(frozen=True, repr=False)
class WorkflowPlan:
    engine: EnginePin
    brief_seconds: int
    image_submit_seconds: int
    post_seconds: int

    def __post_init__(self):
        if type(self.engine) is not EnginePin:
            raise ExecutionError('INVALID_ENGINE_PIN')
        for seconds in (self.brief_seconds,self.image_submit_seconds,self.post_seconds):
            positive(seconds,86400)


def validate_featured_description(value):
    if value is not None and (type(value) is not str or not value.strip() or len(value)>100):
        raise ExecutionError('AD_INPUT_REJECTED', ('today.featured.description',))


def prepare_input(snapshot, *, featured_description=None, store_intro=None):
    """Lossless #66 selected-menu projection; local fail-fast candidate preflight.

    The selected menu set is explicitly the advertising catalog in this candidate.
    No strings are truncated and no missing place/price/description is invented.
    An explicitly supplied description is immutable approved source text, not a
    field inferred from the menu name or added to the public snapshot contract.
    Codepoint bounds are conservative; the service adapter must also apply #54's
    grapheme/emoji schema before HTTP. No LLM validator is copied/imported here.
    """
    from app.schemas.ad_jobs import InputSnapshot
    s = InputSnapshot.model_validate_json(json.dumps(snapshot,allow_nan=False))
    fields=[]
    def text(value,maximum,field):
        if type(value) is not str or not value.strip() or len(value)>maximum:
            fields.append(field)
    text(s.store.name,30,'store.name')
    text(s.store.category_name,10,'store.category')
    text(s.session.place_name,40,'today.place')
    if s.session.end_at-s.session.start_at>timedelta(hours=24):
        fields.append('today.end_at')
    for name,maximum in (('mood',20),('promotion',100)):
        value=getattr(s,name)
        if value is not None:
            text(value,maximum,'today.'+name)
    featured=None
    menus=[]
    for i,m in enumerate(s.menus):
        text(m.name,20,f'store.menus.{i}.name')
        if m.price is not None and (type(m.price) is not int or not 0<=m.price<=1000000):
            fields.append(f'store.menus.{i}.price')
        if m.is_sold_out:
            fields.append(f'store.menus.{i}')
        item={'name':m.name,'price':m.price}
        menus.append(item)
        if m.id==s.featured_menu_id:
            featured=dict(item)
    if featured is None:
        fields.append('today.featured')
    if featured_description is not None:
        validate_featured_description(featured_description)
        if featured is not None:
            featured['description']=featured_description
    if store_intro is not None:
        text(store_intro,50,'store.intro')
    if fields:
        raise ExecutionError('AD_INPUT_REJECTED',fields)
    prepared=dict(store=dict(name=s.store.name,category=s.store.category_name,menus=menus),
        today=dict(featured=featured,place=s.session.place_name,start_at=s.session.start_at.isoformat(),
                   end_at=s.session.end_at.isoformat(),mood=s.mood,promotion=s.promotion))
    if store_intro is not None: prepared['store']['intro']=store_intro
    return prepared


@dataclass(frozen=True, repr=False)
class RevisionBinding:
    store_id: UUID
    job_id: UUID
    revision: int
    snapshot_sha256: str
    source_asset_id: UUID
    source_sha256: str
    image_job_id: UUID
    image_revision: int
    engine: EnginePin

    def __post_init__(self):
        for value in (self.store_id,self.job_id,self.source_asset_id,self.image_job_id):
            if not isinstance(value,UUID): raise ExecutionError('INVALID_EXECUTION_INPUT')
        positive(self.revision,2147483647)
        positive(self.image_revision,2147483647)
        digest(self.snapshot_sha256)
        digest(self.source_sha256)
        if type(self.engine) is not EnginePin: raise ExecutionError('INVALID_ENGINE_PIN')


@dataclass(frozen=True, repr=False)
class Binding:
    store_id: UUID
    job_id: UUID
    revision: int
    channel: Channel
    attempt: int
    dispatch_id: UUID
    snapshot_sha256: str
    source_asset_id: UUID
    source_sha256: str
    image_job_id: UUID
    image_revision: int
    engine: EnginePin

    def __post_init__(self):
        if any(not isinstance(v, UUID) for v in (self.store_id, self.job_id, self.dispatch_id, self.source_asset_id)):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        positive(self.revision, 2147483647)
        positive(self.attempt, 5)
        if self.channel not in ('sns', 'landing'):
            raise ExecutionError('INVALID_EXECUTION_INPUT')
        digest(self.snapshot_sha256)
        digest(self.source_sha256)
        self.revision_binding()

    def revision_binding(self):
        return RevisionBinding(self.store_id,self.job_id,self.revision,self.snapshot_sha256,self.source_asset_id,
            self.source_sha256,self.image_job_id,self.image_revision,self.engine)


@dataclass(frozen=True, repr=False)
class Artifact:
    name: str
    content_type: str
    byte_length: int
    sha256: str
    width: int | None = None
    height: int | None = None
    derived_from_sha256: str | None = None

    def __post_init__(self):
        if type(self.name) is not str or re.fullmatch('[a-z][a-z0-9_-]{0,47}', self.name) is None:
            raise ExecutionError('INVALID_ARTIFACT')
        if self.content_type not in MIME_EXTENSIONS:
            raise ExecutionError('INVALID_ARTIFACT')
        positive(self.byte_length, 32 * 1024 * 1024)
        digest(self.sha256)
        if self.derived_from_sha256 is not None: digest(self.derived_from_sha256)

    def object_key(self, binding):
        return artifact_object_key(binding.store_id, binding.job_id, binding.revision,
            binding.channel, binding.attempt, binding.dispatch_id, self.name,
            MIME_EXTENSIONS[self.content_type])

    def verify(self, body, content_type):
        if (type(body) is not bytes or content_type != self.content_type or len(body) != self.byte_length
                or hashlib.sha256(body).hexdigest() != self.sha256):
            raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')


def artifact_object_key(store_id, job_id, revision, channel, attempt, dispatch_id, name, extension):
    asset_id = uuid5(dispatch_id, name)
    return (f'stores/{store_id}/ad-jobs/{job_id}/revisions/{revision}/'
            f'{channel}/{attempt}/{asset_id}.{extension}')


def image_artifacts(channel, files):
    """Map validated #68 file metadata to logical names; preserve inverse mapping.

    Actual decoding is the Image adapter's responsibility. Thumbnail lineage and
    dimensions are checked here too, before a manifest can be committed.
    """
    if channel not in ('sns','landing') or type(files) is not dict or not files:
        raise ExecutionError('INVALID_IMAGE_MANIFEST')
    result=[]
    for name,meta in files.items():
        if name not in IMAGE_NAMES or (channel=='landing') != name.startswith('landing'):
            raise ExecutionError('INVALID_IMAGE_MANIFEST')
        result.append(Artifact(IMAGE_NAMES[name],meta['content_type'],meta['byte_length'],meta['sha256'],
            meta.get('width'),meta.get('height'),meta.get('derived_from_sha256')))
    if channel=='sns':
        primary=[a for a in result if a.name=='sns_final']
        if len(primary)!=1: raise ExecutionError('INVALID_IMAGE_MANIFEST')
        for a in result:
            if a.name=='app_thumbnail' and (a.content_type!='image/jpeg' or (a.width,a.height)!=(512,512)
                    or a.derived_from_sha256!=primary[0].sha256):
                raise ExecutionError('INVALID_THUMBNAIL_LINEAGE')
    return tuple(result)


@dataclass(frozen=True, repr=False)
class Observation:
    """Adapter-validated, terminal evidence. Unknown/absent is never retry-safe."""
    binding: Binding
    outcome: Literal['rendered', 'failed', 'unknown', 'held', 'cancelled']
    evidence_id: UUID
    artifacts: tuple[Artifact, ...] = ()
    retry_safe: bool = False
    observed_at: datetime | None = None

    def __post_init__(self):
        if type(self.binding) is not Binding or not isinstance(self.evidence_id, UUID):
            raise ExecutionError('INVALID_OBSERVATION')
        if self.outcome not in ('rendered', 'failed', 'unknown', 'held', 'cancelled'):
            raise ExecutionError('INVALID_OBSERVATION')
        if type(self.retry_safe) is not bool or (self.retry_safe and self.outcome != 'failed'):
            raise ExecutionError('INVALID_OBSERVATION')
        if self.outcome in ('failed','cancelled'):
            if (not isinstance(self.observed_at,datetime) or self.observed_at.tzinfo is None
                    or self.observed_at>datetime.now(timezone.utc)):
                raise ExecutionError('TERMINAL_EVIDENCE_REQUIRED')
        if (type(self.artifacts) is not tuple or any(type(a) is not Artifact for a in self.artifacts)
                or len(self.artifacts) > 8 or len({a.name for a in self.artifacts}) != len(self.artifacts)
                or bool(self.artifacts) != (self.outcome == 'rendered')):
            raise ExecutionError('INVALID_OBSERVATION')
        if self.outcome=='rendered':
            names={a.name for a in self.artifacts}
            expected={value for key,value in IMAGE_NAMES.items() if (self.binding.channel=='landing')==key.startswith('landing')}
            required='sns_final' if self.binding.channel=='sns' else 'landing_image'
            if not names<=expected or required not in names:
                raise ExecutionError('INVALID_IMAGE_MANIFEST')
            if self.binding.channel=='sns':
                primary=next(a for a in self.artifacts if a.name=='sns_final')
                for asset in self.artifacts:
                    if asset.name=='app_thumbnail' and ((asset.width,asset.height)!=(512,512)
                        or asset.content_type!='image/jpeg' or asset.derived_from_sha256!=primary.sha256):
                        raise ExecutionError('INVALID_THUMBNAIL_LINEAGE')


@dataclass(frozen=True, repr=False)
class Lease:
    binding: Binding
    token: UUID
    deadline: datetime
    storage_seconds: int
    generation_seconds: int
    execution_deadline: datetime
    observation: Observation | None = None
    cancel_requested: bool = False


@dataclass(frozen=True, repr=False)
class StageLease:
    binding: RevisionBinding
    stage: str
    operation_id: UUID
    token: UUID
    deadline: datetime
    prepared_input: dict
    brief_response: dict | None
    post_image: tuple[Binding, Artifact] | None = None
    image_parent_job_id: UUID | None = None


class StageInputRejected(ExecutionError):
    """Trusted producer evidence of rejection before THIS stage's outbound call.

    Never construct this from a provider code, timeout, cancellation or lost
    response. Binding the live operation/token prevents releasing another lease.
    """
    def __init__(self, value):
        if type(value) is not StageLease:
            raise ExecutionError('INVALID_STAGE')
        super().__init__('STAGE_INPUT_REJECTED')
        self._identity = (value.binding, value.stage, value.operation_id, value.token)

    def matches(self, value):
        return type(value) is StageLease and self._identity == (
            value.binding, value.stage, value.operation_id, value.token)


@dataclass(frozen=True, repr=False)
class StageResult:
    binding: RevisionBinding
    stage: str
    operation_id: UUID
    response: dict

    def validated_response(self):
        """Bounded internal consumer projection; producer owns full #54 validation."""
        if self.stage=='image':
            if self.response!={'accepted':True} or type(self.response['accepted']) is not bool:
                raise ExecutionError('INVALID_IMAGE_ACCEPTANCE')
            return self.response,False
        if self.stage not in ('brief','post') or type(self.response) is not dict:
            raise ExecutionError('INVALID_LLM_RESULT')
        content=self.response.get('content'); issues=self.response.get('issues')
        if type(content) is not dict or type(issues) is not list:
            raise ExecutionError('INVALID_LLM_RESULT')
        expected=('keep','visual','appeal','experience','mood') if self.stage=='brief' else (
            'image_read','instagram_caption','landing_intro','hashtags')
        if any(key not in content for key in expected):
            raise ExecutionError('INVALID_LLM_RESULT')
        projected={key:content[key] for key in expected}
        if self.stage=='brief':
            if (any(type(projected[key]) is not list or not projected[key] or any(type(s) is not str or not s.strip() for s in projected[key]) for key in ('keep','visual'))
                or any(type(projected[key]) is not str or not projected[key].strip() for key in ('appeal','mood'))
                or type(projected['experience']) is not dict):
                raise ExecutionError('INVALID_LLM_RESULT')
            if len(projected['appeal'])>400: raise ExecutionError('BRIEF_NOT_POST_COMPATIBLE')
            for key in ('when','who','feeling'):
                items=projected['experience'].get(key)
                if type(items) is not list or not 1<=len(items)<=6 or any(type(s) is not str or not s.strip() or len(s)>40 for s in items):
                    raise ExecutionError('BRIEF_NOT_POST_COMPATIBLE')
        else:
            if (any(type(projected[key]) is not str or not projected[key].strip() for key in ('instagram_caption','landing_intro'))
                or type(projected['hashtags']) is not list or not projected['hashtags']
                or any(type(s) is not str or not s for s in projected['hashtags'])
                or type(projected['image_read']) is not dict or type(projected['image_read'].get('fact_check')) is not list):
                raise ExecutionError('INVALID_LLM_RESULT')
        safe_issues=[]
        for issue in issues:
            if type(issue) is not dict or any(type(issue.get(k)) is not str for k in ('field','code')):
                raise ExecutionError('INVALID_LLM_RESULT')
            safe_issues.append({k:issue[k] for k in ('field','code')})
        value={'content':projected,'issues':safe_issues}
        if self.stage=='brief' and 'meta' in self.response:
            value['meta']=validated_brief_meta(self.response['meta'])
        if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8'))>65536:
            raise ExecutionError('LLM_RESULT_TOO_LARGE')
        return value,bool(safe_issues) or (self.stage=='post' and bool(projected['image_read']['fact_check']))


def observation_json(value):
    from dataclasses import asdict
    return json.dumps(asdict(value), default=str, sort_keys=True, separators=(',', ':'))


def parse_observation(value):
    try:
        data = json.loads(value) if isinstance(value, str) else value
        raw = dict(data['binding'])
        for key in ('store_id', 'job_id', 'dispatch_id', 'source_asset_id'):
            raw[key] = UUID(raw[key])
        raw['image_job_id']=UUID(raw['image_job_id'])
        raw['engine']=EnginePin(**raw['engine'])
        return Observation(Binding(**raw), data['outcome'], UUID(data['evidence_id']),
            tuple(Artifact(**a) for a in data['artifacts']), data['retry_safe'],
            datetime.fromisoformat(data['observed_at']) if data.get('observed_at') else None)
    except (KeyError, TypeError, ValueError):
        raise ExecutionError('INVALID_OBSERVATION') from None
