"""Backend-private v6z6 persistence record; never an owner or Image wire DTO."""
from dataclasses import asdict, dataclass, replace
import hashlib
from uuid import UUID

from app.services.ad_execution import Binding, EnginePin, ExecutionError, RevisionBinding, StageLease, digest
from app.services.llm_ad_stages import CONTRACTS_VERSION, LLMAdResult
from app.services.llm_client import _json
from app.services.llm_issue_policy import IssueDecision, classify_issues
from app.services.service_http import json_bytes


def binding_data(binding):
    return {key: str(value) if isinstance(value, UUID) else value
            for key, value in asdict(binding).items()}


def read_binding(data, *, channel=False):
    values = dict(data)
    for key in ('store_id','job_id','source_asset_id','image_job_id'):
        values[key] = UUID(values[key])
    if channel:
        values['dispatch_id'] = UUID(values['dispatch_id'])
    values['engine'] = EnginePin(**values['engine'])
    return (Binding if channel else RevisionBinding)(**values)


@dataclass(frozen=True, repr=False)
class V6StageResult:
    operation_id: UUID
    result: LLMAdResult


def checked_result(value, result):
    """Validate local provenance after the producer's schema/decoder checks."""
    try:
        if (type(value) is not StageLease or type(result) is not LLMAdResult
                or result.stage not in ('brief','post') or result.stage != value.stage
                or type(result.binding) is not RevisionBinding or result.binding != value.binding
                or type(result.decision) is not IssueDecision or type(result.body) is not bytes
                or not 0 < len(result.body) <= 65536):
            raise ValueError()
        result.binding.__post_init__()
        digest(result.request_sha256)
        digest(result.prepared_sha256)
        expected = hashlib.sha256(json_bytes(value.prepared_input, 32768, sort_keys=True)).hexdigest()
        if result.prepared_sha256 != expected:
            raise ValueError()
        response = result.response
        if result.stage == 'brief':
            if (response['brief']['brief_version'] != 'v6z6' or type(response['meta']) is not dict
                    or result.sns_binding is not None or result.artifact_sha256 is not None):
                raise ValueError()
        else:
            if (type(response['meta']) is not list or [m['step'] for m in response['meta']] != ['generate','edit','judge']
                    or value.post_image is None or type(result.sns_binding) is not Binding
                    or result.sns_binding != value.post_image[0] or result.sns_binding.channel != 'sns'
                    or result.sns_binding.revision_binding() != value.binding
                    or result.artifact_sha256 != value.post_image[1].sha256):
                raise ValueError()
        decision = classify_issues(result.stage, response,
                                  required_checks_passed=result.decision.required_checks_passed)
        if decision != result.decision:
            raise ValueError()
        return response
    except Exception:
        raise ExecutionError('MISBOUND_V6_RESULT') from None


def encode_result(value, commit):
    if type(commit) is not V6StageResult or commit.operation_id != value.operation_id:
        raise ExecutionError('MISBOUND_V6_RESULT')
    result = commit.result
    response = checked_result(value, result)
    record = dict(format='v6z6',contracts_version=CONTRACTS_VERSION,
        binding=binding_data(result.binding),prepared_sha256=result.prepared_sha256,
        request_sha256=result.request_sha256,response_sha256=hashlib.sha256(result.body).hexdigest(),
        decision=asdict(result.decision),
        sns_binding=binding_data(result.sns_binding) if result.sns_binding else None,
        artifact_sha256=result.artifact_sha256)
    return response, _json(json_bytes(record, 16384))


def decode_result(value, stage, response, record, *, body=None):
    try:
        if (record['format'],record['contracts_version']) != ('v6z6',CONTRACTS_VERSION):
            raise ValueError()
        body=json_bytes(response,65536) if body is None else body
        if (type(body) is not bytes or not 0<len(body)<=65536
                or record['response_sha256'] != hashlib.sha256(body).hexdigest()
                or _json(body) != response):
            raise ValueError()
        decision = record['decision']
        result = LLMAdResult(stage,read_binding(record['binding']),record['prepared_sha256'],
            record['request_sha256'],body,
            IssueDecision(tuple(map(tuple,decision['warnings'])),tuple(map(tuple,decision['holds'])),
                          decision['required_checks_passed']),
            read_binding(record['sns_binding'],channel=True) if record['sns_binding'] else None,
            record['artifact_sha256'])
        # A subsequent Image/Post lease can rehydrate this revision's saved Brief.
        checked_result(replace(value,stage=stage,post_image=value.post_image if stage=='post' else None),result)
        return result
    except Exception:
        raise ExecutionError('INVALID_SAVED_V6_RESULT') from None
