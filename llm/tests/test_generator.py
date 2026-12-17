"""3단계 점검: 광고 생성기(generate_ad). 실제 OpenAI 호출 없음.

- 가짜 클라이언트(FakeAdClient)로 결과 스키마 검사
- 진짜 클라이언트(OpenAIAdClient) + 가짜 네트워크(httpx2.MockTransport)로
  OpenAI로 나갈 요청 내용과 응답 처리. 요청은 밖으로 나가지 않는다.
"""

import copy
import json
import traceback

import httpx2
import pytest

from app.generators.ad_copy import AdGenerationError, OpenAIAdClient, OpenAIStructuredClient, generate_ad, render_prompts
from app.generators.post import generate_post
from tests.post_samples import GOOD_CAPTION, POST_REQUEST, draft_text, edit_text, judge_text, score
from app.schemas import AdContent
from tests.fakes import SAMPLE_AD_CONTENT, FakeAdClient
from tests.helpers import REQUEST

SECRET = "SENSITIVE_OWNER_INPUT_FAKE"  # 오류 메시지·traceback에 새면 안 되는 글


def sample(**changes: object) -> str:
    """예시 결과 JSON. 값이 None인 칸은 뺀다."""
    data = copy.deepcopy(SAMPLE_AD_CONTENT)
    for key, value in changes.items():
        if value is None:
            data.pop(key)
        else:
            data[key] = value
    return json.dumps(data, ensure_ascii=False)


def response_json(status="completed", content=None, incomplete=None) -> dict:
    """OpenAI Responses API 응답 모양."""
    content = content or [{"type": "output_text", "text": sample(), "annotations": []}]
    return {
        "id": "resp_fake", "object": "response", "created_at": 0, "status": status, "model": "test-model-2026",
        "output": [{"type": "message", "id": "msg_fake", "status": "completed", "role": "assistant",
                    "content": content}],
        "usage": {"input_tokens": 2100, "output_tokens": 650, "total_tokens": 2750,
                  "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
        "incomplete_details": incomplete, "error": None,
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
    }


@pytest.fixture
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """진짜 클라이언트를 만들 수 있게 가짜 키·모델을 넣는다 (실제 키 아님)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")


def client_with(handler) -> OpenAIAdClient:
    return OpenAIAdClient(http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))


@pytest.mark.parametrize("stage,status,output,kind,reason", [
    ("generate", 429, None, "api_error", "http_429"),
    ("generate", 200, draft_text(candidates=[]), "invalid_output", "no_candidates"),
    ("edit", 200, None, "incomplete", "max_output_tokens"),
    ("judge", 200, SECRET, "invalid_output", "schema"),
    ("judge", 200, judge_text([score("A"), score("A")]), "invalid_output", "no_unique_scores"),
])
def test_post_failure_trace(fake_env, caplog, stage, status, output, kind, reason):
    step = ["generate", "edit", "judge"].index(stage)
    before = [draft_text([GOOD_CAPTION]), edit_text({})][:step]
    calls = []

    def handler(request):
        calls.append(request)
        if before:
            text = before.pop(0)
            return httpx2.Response(200, json=response_json(content=[
                {"type": "output_text", "text": text, "annotations": []}]))
        if status == 429:
            body = {"error": {"message": SECRET}}
        elif output is None:
            body = response_json("incomplete", incomplete={"reason": "max_output_tokens"})
        else:
            body = response_json(content=[{"type": "output_text", "text": output, "annotations": []}])
        return httpx2.Response(status, json=body, headers={"x-request-id": "req_fake123"})

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as http:
        with pytest.raises(AdGenerationError) as caught:
            generate_post(POST_REQUEST, OpenAIStructuredClient(http_client=http))
    assert caught.value.kind == kind
    assert len(calls) == step + 1
    assert caplog.messages == [
        f"post_failed stage={stage} kind={kind} reason={reason} request_id=req_fake123"]
    assert SECRET not in caplog.text and GOOD_CAPTION not in caplog.text


def test_post_trace_rejects_untrusted_metadata(fake_env, caplog):
    def handler(request):
        body = response_json("incomplete", incomplete={"reason": "private_value"})
        return httpx2.Response(200, json=body, headers={"x-request-id": "Bearer " + SECRET})

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as http:
        with pytest.raises(AdGenerationError):
            generate_post(POST_REQUEST, OpenAIStructuredClient(http_client=http))
    assert caplog.messages == ["post_failed stage=generate kind=incomplete reason=unknown request_id=-"]


def reply(status: int = 200, body: dict | None = None):
    return lambda request: httpx2.Response(status, json=response_json() if body is None else body)


def expect_error(kind: str, fn) -> AdGenerationError:
    with pytest.raises(AdGenerationError) as info:
        fn()
    assert info.value.kind == kind, str(info.value)
    return info.value


def expect_hidden_error(kind: str, fn) -> AdGenerationError:
    """오류 종류가 맞고, 메시지·traceback에 SECRET과 openai 내부 예외가 보이지 않는지."""
    error = expect_error(kind, fn)
    full = "".join(traceback.format_exception(error))
    assert SECRET not in str(error)
    assert SECRET not in full
    assert "openai." not in full.split("AdGenerationError")[0]
    return error


# 1. 가짜 클라이언트

def test_올바른_JSON이면_AdContent():
    fake = FakeAdClient()
    result = generate_ad(REQUEST, fake)
    assert isinstance(result.content, AdContent)
    assert fake.calls == [render_prompts(REQUEST)]  # 완성된 프롬프트가 그대로 전달됨


@pytest.mark.parametrize("text", [
    pytest.param(sample(promo_copy=None), id="칸 빠짐 (promo_copy)"),
    pytest.param(sample(price="6000"), id="모르는 칸 (price)"),
    pytest.param(sample(hashtags="#꿀떡트럭"), id="타입 틀림 (hashtags가 글)"),
    pytest.param('{"analysis": "끊긴', id="JSON 깨짐"),
])
def test_스키마에_안_맞는_결과는_invalid_output(text):
    expect_error("invalid_output", lambda: generate_ad(REQUEST, FakeAdClient(text)))


def test_클라이언트_오류는_그대로_전달():
    fake = FakeAdClient(error=AdGenerationError("api_error", "OpenAI 응답 시간 초과"))
    expect_error("api_error", lambda: generate_ad(REQUEST, fake))


# 2. 환경변수

def test_키_모델이_없으면_config_error():
    expect_error("config_error", OpenAIAdClient)


# 3. 진짜 클라이언트 + 가짜 네트워크

def test_OpenAI로_나가는_요청_내용(fake_env):
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization", "")
        captured["body"] = json.loads(request.content)
        return httpx2.Response(200, json=response_json())

    result = generate_ad(REQUEST, client_with(handler))
    body = captured["body"]
    prompts = render_prompts(REQUEST)
    fmt = body.get("text", {}).get("format", {})
    schema = fmt.get("schema", {})

    assert captured["url"].endswith("/responses")
    assert captured["auth"].startswith("Bearer ")
    assert body.get("model") == "test-model"
    assert body.get("instructions") == prompts.system
    assert body.get("input") == prompts.user
    assert body.get("store") is False  # OpenAI에 저장하지 않음
    assert (fmt.get("type"), fmt.get("strict"), fmt.get("name")) == ("json_schema", True, "AdContent")
    assert set(schema.get("required", [])) == set(AdContent.model_fields)
    assert schema.get("additionalProperties") is False
    assert "$ref" not in json.dumps(schema["properties"]["image_prompt"])
    assert result.content.model_dump() == SAMPLE_AD_CONTENT
    assert (result.model, result.input_tokens, result.output_tokens) == ("test-model-2026", 2100, 650)


@pytest.mark.parametrize(("kind", "handler"), [
    pytest.param("incomplete", reply(body=response_json("incomplete", incomplete={"reason": "max_output_tokens"})),
                 id="응답 끊김"),
    pytest.param("refusal", reply(body=response_json(content=[{"type": "refusal", "refusal": "도울 수 없습니다"}])),
                 id="거절"),
    pytest.param("invalid_output", reply(body=response_json(
        content=[{"type": "output_text", "text": sample(analysis=None), "annotations": []}])), id="스키마 어긋남"),
    pytest.param("api_error", lambda r: httpx2.Response(
        401, json={"error": {"message": "bad key", "type": "invalid_request_error"}}), id="HTTP 401 키 틀림"),
    pytest.param("api_error", lambda r: httpx2.Response(
        429, json={"error": {"message": "rate limit", "type": "rate_limit_error"}}), id="HTTP 429 한도 초과"),
])
def test_OpenAI_응답별_오류_종류(fake_env, kind, handler):
    expect_error(kind, lambda: generate_ad(REQUEST, client_with(handler)))


def test_시간_초과는_api_error_재시도_없음(fake_env):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx2.ReadTimeout("timeout", request=request)

    expect_error("api_error", lambda: generate_ad(REQUEST, client_with(handler)))
    assert len(calls) == 1  # 자동 재시도 없음


def test_연결_실패는_api_error(fake_env):
    def handler(request):
        raise httpx2.ConnectError("refused", request=request)

    expect_error("api_error", lambda: generate_ad(REQUEST, client_with(handler)))


# 4. 오류에 원문이 새지 않는지 (PR #13 리뷰)

def _raise(error_type):
    def handler(request):
        raise error_type(SECRET, request=request)
    return handler


@pytest.mark.parametrize("handler", [
    pytest.param(lambda r: httpx2.Response(400, json={"error": {"message": SECRET, "type": "invalid_request_error"}}),
                 id="HTTP 400 원문"),
    pytest.param(lambda r: httpx2.Response(500, json={"error": {"message": SECRET, "type": "server_error"}}),
                 id="HTTP 500 원문"),
    pytest.param(_raise(httpx2.ReadTimeout), id="시간 초과 원문"),
    pytest.param(_raise(httpx2.ConnectError), id="연결 실패 원문"),
])
def test_외부_오류_원문은_숨김(fake_env, handler):
    expect_hidden_error("api_error", lambda: generate_ad(REQUEST, client_with(handler)))


def test_최상위_모르는_칸_이름은_숨김():
    data = copy.deepcopy(SAMPLE_AD_CONTENT)
    data[SECRET + "\n" + "가" * 200] = "fake"
    fake = FakeAdClient(json.dumps(data, ensure_ascii=False))
    error = expect_hidden_error("invalid_output", lambda: generate_ad(REQUEST, fake))
    assert "(추가 필드)" in str(error)


def test_image_prompt_안_모르는_칸_이름은_숨김():
    data = copy.deepcopy(SAMPLE_AD_CONTENT)
    data["image_prompt"][SECRET] = "fake"
    fake = FakeAdClient(json.dumps(data, ensure_ascii=False))
    error = expect_hidden_error("invalid_output", lambda: generate_ad(REQUEST, fake))
    assert "image_prompt.(추가 필드)" in str(error)


def test_아는_칸_위치는_그대로_보여줌():
    data = copy.deepcopy(SAMPLE_AD_CONTENT)
    data["hashtags"][1] = 3
    error = expect_error("invalid_output", lambda: generate_ad(REQUEST, FakeAdClient(json.dumps(data, ensure_ascii=False))))
    assert "hashtags[1]" in str(error)


# 5. OpenAI가 HTTP 200으로 '실패' 상태를 줄 때

def _failed(with_output: bool) -> dict:
    data = response_json("failed")
    data["error"] = {"code": "server_error", "message": SECRET}
    if not with_output:
        data["output"] = []
    return data


def _completed_with_error() -> dict:
    data = response_json()
    data["error"] = {"code": "server_error", "message": SECRET}
    return data


@pytest.mark.parametrize(("kind", "body"), [
    pytest.param("api_error", _failed(False), id="failed + 빈 출력"),
    pytest.param("api_error", _failed(True), id="failed + 그럴듯한 출력"),
    pytest.param("api_error", _completed_with_error(), id="completed인데 error 있음"),
    pytest.param("incomplete", response_json("incomplete", incomplete={"reason": SECRET}), id="끊김 이유가 이상한 글"),
])
def test_실패_상태_응답(fake_env, kind, body):
    expect_hidden_error(kind, lambda: generate_ad(REQUEST, client_with(reply(body=body))))
