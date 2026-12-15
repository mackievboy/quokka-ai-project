"""테스트 벡터(contracts/quokka_llm_contracts/vectors/*.json) 만들기.

llm/ 에서 실행한다: PYTHONPATH=. .venv/Scripts/python contracts/make_vectors.py
벡터는 wheel에 들어가 Backend도 같은 파일을 쓴다. 이 스크립트는 LLM 서버 코드가 필요해서 wheel에 넣지 않는다.

가짜 AI 클라이언트로 LLM 서버(/brief·/post)를 돌려 실제 응답을 얻고, 거기서 경계 사례를 바꿔 만든다.
기대 결과는 손으로 적고, 만든 뒤 패키지 함수로 다시 돌려 맞는지 확인한다.
"""

import copy
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import openai
from app.main import app, get_structured_client_factory
from quokka_llm_contracts import (
    VERSION,
    explain_post_limits,
    explain_request,
    explain_response,
)
from tests.fakes import SAMPLE_BRIEF_DRAFT, FakeStructuredClient, ScriptedStructuredClient
from tests.helpers import AUTH, SERVICE_TOKEN
from tests.post_samples import GOOD_CAPTION, IMAGE, LANDING, SHORT_POST, draft_text, edit_text, judge_text, score

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "quokka_llm_contracts" / "vectors"


class _Blocked:
    def __init__(self, *a, **k):
        raise AssertionError("real OpenAI client")


openai.OpenAI = _Blocked
# 생성 경로는 서비스 토큰이 필요하다 (#95). 시험용 토큰만 쓴다
os.environ["LLM_SERVICE_TOKEN"] = SERVICE_TOKEN
api = TestClient(app, headers=AUTH)

# 가상 값만 쓴다 (가게·메뉴·장소). 사업자번호·인증정보는 없다.
BRIEF_REQ = {
    "store": {
        "name": "가상떡트럭",
        "category": "분식",
        "intro": "매일 아침 쌀떡을 뽑아 오는 트럭",
        "menus": [
            {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000},
            {"name": "어묵", "price": 0},
        ],
    },
    "today": {
        "featured": {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000, "description": "국내산 쌀떡"},
        "place": "가상공원 주차장 입구",
        "start_at": "2026-12-16T17:00:00+09:00",
        "end_at": "2026-12-16T22:00:00+09:00",
        "mood": "아늑한",
        "promotion": "6시 전 방문 시 음료 1잔 무료",
    },
}
HASHTAGS = ["#가상떡트럭", "#가상공원", "#분식", "#떡볶이", "#푸드트럭"]


def run_brief(request: dict) -> dict:
    fake = FakeStructuredClient(json.dumps(SAMPLE_BRIEF_DRAFT, ensure_ascii=False))
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    r = api.post("/brief", json=request)
    assert r.status_code == 200, r.text
    body = r.json()
    body["meta"]["elapsed_seconds"] = 1.5  # 시간은 매번 달라서 고정값으로
    return body


def post_request(brief_resp: dict, base: dict = BRIEF_REQ) -> dict:
    store = {k: v for k, v in base["store"].items() if k != "intro"}  # /post에는 intro 칸이 없다
    return {
        "store": store,
        "today": base["today"],
        "brief": brief_resp["brief"],
        "engine": {"sns_copy": "매운맛을 감싸는 치즈", "sns_concept": "떡볶이 위로 치즈가 길게 늘어나는 순간을 따뜻한 빛으로 그렸다."},
        "image": IMAGE,
    }


def run_post(request: dict) -> dict:
    fake = ScriptedStructuredClient(
        [draft_text([GOOD_CAPTION], hashtags=HASHTAGS), edit_text({}), judge_text([score("A")])]
    )
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    r = api.post("/post", json=request)
    assert r.status_code == 200, r.text
    body = r.json()
    for m in body["meta"]:
        m["elapsed_seconds"] = 1.5
    return body


def changed(data: dict, fn) -> dict:
    data = copy.deepcopy(data)
    fn(data)
    return data


def setp(path: list, value):
    def fn(d):
        for key in path[:-1]:
            d = d[key]
        if value is _DEL:
            del d[path[-1]]
        else:
            d[path[-1]] = value
    return fn


_DEL = object()

BRIEF_RESP = run_brief(BRIEF_REQ)
POST_REQ = post_request(BRIEF_RESP)
POST_RESP = run_post(POST_REQ)

# ---------------------------------------------------------------- validate_request
req_cases = []


def rq(name, stage, payload, expected, codes):
    req_cases.append({"name": name, "stage": stage, "payload": payload, "expected": expected, "codes": codes})


rq("brief 정상", "brief", BRIEF_REQ, True, [])
rq("post 정상", "post", POST_REQ, True, [])
rq("모르는 stage", "image", BRIEF_REQ, False, ["stage.unknown"])
rq("dict가 아님", "brief", [BRIEF_REQ], False, ["request.schema"])
rq("모르는 칸 거절", "brief", changed(BRIEF_REQ, setp(["store", "owner_phone"], "x")), False, ["request.schema"])
rq("post에 intro 칸", "post", changed(POST_REQ, setp(["store", "intro"], "소개")), False, ["request.schema"])
rq("가격이 글", "brief", changed(BRIEF_REQ, setp(["today", "featured", "price"], "6000")), False, ["request.schema"])
rq("가격이 true", "brief", changed(BRIEF_REQ, setp(["today", "featured", "price"], True)), False, ["request.schema"])
rq("가격 null 허용", "brief", changed(BRIEF_REQ, setp(["today", "featured", "price"], None)), True, [])
rq("종료가 시작보다 앞", "brief", changed(BRIEF_REQ, setp(["today", "end_at"], "2026-12-16T16:00:00+09:00")), False, ["request.schema"])
rq("영업 24시간 넘음", "brief", changed(BRIEF_REQ, setp(["today", "end_at"], "2026-12-17T17:00:01+09:00")), False, ["request.schema"])
rq("시간대 없는 시각", "brief", changed(BRIEF_REQ, setp(["today", "start_at"], "2026-12-16T17:00:00")), False, ["request.schema"])
rq("가게 이름 앞뒤 공백은 지우고 받음", "brief", changed(BRIEF_REQ, setp(["store", "name"], "  가상떡트럭  ")), True, [])
rq("가게 이름 30자", "brief", changed(BRIEF_REQ, setp(["store", "name"], "가" * 30)), True, [])
rq("가게 이름 31자", "brief", changed(BRIEF_REQ, setp(["store", "name"], "가" * 31)), False, ["request.schema"])
rq("한 줄 소개 빈 글은 null로", "brief", changed(BRIEF_REQ, setp(["store", "intro"], "   ")), True, [])
rq("이미지 형식과 머리 바이트가 다름", "post", changed(POST_REQ, setp(["image", "media_type"], "image/jpeg")), False, ["request.schema"])
rq("이미지 base64 아님", "post", changed(POST_REQ, setp(["image", "data"], "@@@")), False, ["request.schema"])
rq("엔진 문구 51자", "post", changed(POST_REQ, setp(["engine", "sns_copy"], "가" * 51)), False, ["request.schema"])
rq("기획서 모르는 칸은 버리고 받음", "post", changed(POST_REQ, setp(["brief", "extra_note"], "x")), True, [])

# ---------------------------------------------------------------- validate_response
resp_cases = []


def rs(name, stage, request, response, expected, codes):
    resp_cases.append({"name": name, "stage": stage, "request": request, "response": response,
                       "expected": expected, "codes": codes})


rs("brief 정상 (서버 응답)", "brief", BRIEF_REQ, BRIEF_RESP, True, [])

# 묶음 광고: 광고 이름이 메뉴판 이름과 달라 featured true가 0개
bundle_req = changed(BRIEF_REQ, lambda d: (
    d["store"].update(menus=[{"name": "팥붕어빵", "price": 1000}, {"name": "슈붕어빵", "price": 1000}]),
    d["today"]["featured"].update(name="붕어빵", price=1000),
))
rs("featured true 0개 (묶음 광고)", "brief", bundle_req, run_brief(bundle_req), True, [])
twin_req = changed(BRIEF_REQ, lambda d: d["store"].update(menus=[
    {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000}, {"name": "치즈 듬뿍 불닭 떡볶이", "price": 7000}]))
rs("featured true 2개 (같은 이름 메뉴)", "brief", twin_req, run_brief(twin_req), True, [])
rs("모르는 issue code (모양은 맞음)", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["issues"], [{"field": "product", "code": "SOMETHING_NEW", "message": "새 경고"}])), True, [])
rs("요청 공백 정리 뒤 같음", "brief", changed(BRIEF_REQ, setp(["store", "name"], "  가상떡트럭  ")), BRIEF_RESP, True, [])
rs("같은 순간을 Z로 표기", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "today", "start_at"], "2026-12-16T08:00:00Z")), True, [])
rs("기획서 판이 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "brief_version"], "v6z5")), False,
   ["brief.version.mismatch"])
rs("가게 이름이 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "store", "name"], "다른트럭")), False,
   ["brief.store.name.mismatch"])
rs("한 줄 소개가 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "store", "intro"], None)), False,
   ["brief.store.intro.mismatch"])
rs("광고 메뉴 가격이 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "featured_menu", "price"], 5000)),
   False, ["brief.featured_menu.price.mismatch"])
rs("장소가 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "today", "place"], "다른 곳")), False,
   ["brief.today.place.mismatch"])
rs("종료 시각이 다름", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "today", "end_at"], "2026-12-16T23:00:00+09:00")), False,
   ["brief.today.end_at.mismatch"])
rs("영업 시간 글이 다름", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "today", "hours_text"], "12월 16일(수) 17:00~23:00")), False,
   ["brief.today.hours_text.mismatch"])
rs("프로모션이 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "today", "promotion"], "전 메뉴 50% 할인")),
   False, ["brief.today.promotion.mismatch"])
rs("메뉴판 순서가 다름", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, lambda d: d["brief"]["menu_board"].reverse()), False, ["brief.menu_board.mismatch"])
rs("메뉴판 featured가 틀림", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "menu_board", 1, "featured"], True)), False, ["brief.menu_board.mismatch"])
rs("메뉴판 가격이 다름", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "menu_board", 1, "price"], 500)), False, ["brief.menu_board.mismatch"])
no_mood_req = changed(BRIEF_REQ, setp(["today", "mood"], None))
no_mood_resp = run_brief(no_mood_req)
rs("분위기 입력 없음 (세 칸 null)", "brief", no_mood_req, no_mood_resp, True, [])
rs("분위기 입력이 없는데 ko가 있음", "brief", no_mood_req,
   changed(no_mood_resp, setp(["brief", "mood", "ko"], "포근함")), False, ["brief.mood.mismatch"])
rs("분위기 input이 다름", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "mood", "input"], "신나는")), False,
   ["brief.mood.mismatch"])
# 모르는 칸: 안쪽·바깥쪽 모두 거절한다 (칸을 늘리면 버전을 올린다)
rs("기획서 안쪽에 모르는 칸", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "unique_features", 0, "future_field"], "x")), False, ["response.schema"])
rs("기획서 바깥쪽에 모르는 칸", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "future_field"], "x")), False,
   ["response.schema"])
rs("응답 맨 바깥에 모르는 칸", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["future_field"], "x")), False,
   ["response.schema"])
rs("issue 칸에 모르는 칸", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["issues"], [{"field": "product", "code": "EMPTY", "message": "x", "level": 1}])), False,
   ["response.schema"])
rs("기획서 안쪽 칸 타입이 틀림", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["brief", "unique_features", 0, "text"], 3)), False, ["response.schema"])
rs("응답 가격이 글 (엄격)", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["brief", "featured_menu", "price"], "6000")),
   False, ["response.schema"])
rs("응답에 meta 없음", "brief", BRIEF_REQ, changed(BRIEF_RESP, setp(["meta"], _DEL)), False, ["response.schema"])
rs("issue code가 숫자", "brief", BRIEF_REQ,
   changed(BRIEF_RESP, setp(["issues"], [{"field": "product", "code": 3, "message": "x"}])), False, ["response.schema"])
rs("요청이 틀림", "brief", changed(BRIEF_REQ, setp(["store", "name"], "")), BRIEF_RESP, False, ["request.schema"])
rs("모르는 stage", "image", BRIEF_REQ, BRIEF_RESP, False, ["stage.unknown"])
rs("post 정상 (서버 응답)", "post", POST_REQ, POST_RESP, True, [])
rs("post 모르는 issue code", "post", POST_REQ,
   changed(POST_RESP, setp(["issues"], [{"field": "post", "code": "SOMETHING_NEW", "message": "새 경고"}])), True, [])
rs("post meta 2개", "post", POST_REQ, changed(POST_RESP, lambda d: d["meta"].pop()), False, ["post.meta.steps"])
rs("post meta 순서가 다름", "post", POST_REQ, changed(POST_RESP, lambda d: d["meta"].reverse()), False,
   ["post.meta.steps"])
rs("post 응답에 landing_intro 없음", "post", POST_REQ, changed(POST_RESP, setp(["landing_intro"], _DEL)), False,
   ["response.schema"])
rs("post 응답에 모르는 칸", "post", POST_REQ, changed(POST_RESP, setp(["future_field"], "x")), False,
   ["response.schema"])
rs("post meta에 모르는 칸", "post", POST_REQ, changed(POST_RESP, setp(["meta", 0, "future_field"], "x")), False,
   ["response.schema"])
rs("post 요청에 intro", "post", changed(POST_REQ, setp(["store", "intro"], "소개")), POST_RESP, False,
   ["request.schema"])

# ---------------------------------------------------------------- post_limits
lim_cases = []


def lm(name, response, expected, codes, request=POST_REQ):
    lim_cases.append({"name": name, "request": request, "response": response, "expected": expected, "codes": codes})


def resp(**kw):
    return changed(POST_RESP, lambda d: d.update(kw))


lm("정상 (서버 응답)", POST_RESP, True, [])
lm("긴 게시글 빈 글", resp(post="  \n "), False, ["post.empty"])
lm("긴 게시글 3000자 (상한 없음)", resp(post="가" * 3000), True, [])
lm("짧은 게시글 80자", resp(short_post="가" * 80), True, [])
lm("짧은 게시글 81자", resp(short_post="가" * 81), False, ["short_post.too_long"])
lm("짧은 게시글 앞뒤 공백은 세지 않음", resp(short_post="  " + "가" * 80 + "  "), True, [])
lm("결합 문자 80묶음 = 80자", resp(short_post="é" * 80), True, [])
lm("이모지 79자 + 이모지 1개 = 80자", resp(short_post="가" * 79 + "👍🏽"), True, [])
lm("짧은 게시글 이모지 2개", resp(short_post="맛있어요 🧀🔥"), False, ["short_post.too_many_emoji"])
lm("짧은 게시글 #", resp(short_post="오늘은 #떡볶이"), False, ["short_post.tag_mark"])
lm("짧은 게시글 @", resp(short_post="@친구 같이 가요"), False, ["short_post.tag_mark"])
lm("짧은 게시글 빈 글", resp(short_post=""), False, ["short_post.empty"])
lm("랜딩 120자", resp(landing_intro="가" * 120), True, [])
lm("랜딩 121자", resp(landing_intro="가" * 121), False, ["landing_intro.too_long"])
lm("랜딩 빈 글", resp(landing_intro=" "), False, ["landing_intro.empty"])
lm("해시태그 없음", resp(hashtags=[]), True, [])
lm("해시태그 6개", resp(hashtags=HASHTAGS + ["#저녁"]), False, ["hashtags.too_many"])
lm("해시태그 중복", resp(hashtags=["#분식", "#분식"]), False, ["hashtags.duplicate"])
lm("해시태그 # 없음", resp(hashtags=["분식"]), False, ["hashtags.no_hash"])
lm("해시태그 띄어쓰기", resp(hashtags=["#가상 공원"]), False, ["hashtags.space"])
lm("해시태그 줄바꿈", resp(hashtags=["#가상\n공원"]), False, ["hashtags.space"])
lm("해시태그 # 포함 20자", resp(hashtags=["#" + "가" * 19]), True, [])
lm("해시태그 # 포함 21자", resp(hashtags=["#" + "가" * 20]), False, ["hashtags.too_long"])
lm("해시태그 이모지", resp(hashtags=["#떡볶이🔥"]), False, ["hashtags.emoji"])
lm("여러 칸이 함께 틀림", resp(short_post="가" * 81, hashtags=["분식", "분식"]), False,
   ["short_post.too_long", "hashtags.duplicate", "hashtags.no_hash"])
lm("해시태그가 목록이 아님", resp(hashtags="#분식"), False, ["response.schema"])
lm("요청이 틀림", POST_RESP, False, ["request.schema"], request=changed(POST_REQ, setp(["store", "intro"], "소개")))

# ---------------------------------------------------------------- 확인 후 쓰기
bad = []
for c in req_cases:
    got = explain_request(c["stage"], c["payload"])
    if got != c["codes"] or (not got) != c["expected"]:
        bad.append(("request", c["name"], got))
for c in resp_cases:
    got = explain_response(c["stage"], c["request"], c["response"])
    if got != c["codes"] or (not got) != c["expected"]:
        bad.append(("response", c["name"], got))
for c in lim_cases:
    got = explain_post_limits(c["request"], c["response"])
    if got != c["codes"] or (not got) != c["expected"]:
        bad.append(("limits", c["name"], got))
if bad:
    for b in bad:
        print("MISMATCH", b)
    sys.exit(1)

OUT.mkdir(parents=True, exist_ok=True)
for fname, func, cases in (
    ("validate_request.json", "validate_request", req_cases),
    ("validate_response.json", "validate_response", resp_cases),
    ("post_limits.json", "post_limits", lim_cases),
):
    # 사례 하나를 한 줄로 쓴다 (파일이 너무 길어지지 않게). 읽을 때는 보통 JSON과 같다.
    head = json.dumps({"contracts_version": VERSION, "function": func}, ensure_ascii=False)[:-1]
    lines = ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in cases)
    (OUT / fname).write_text(head + ', "cases": [\n' + lines + "\n]}\n", encoding="utf-8")
print("ok", len(req_cases), len(resp_cases), len(lim_cases))
