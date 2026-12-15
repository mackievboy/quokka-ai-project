# #80 v6z6 Backend 소비 어댑터

`llm_ad_stages.py`는 #80 `9c4302a5916dd8d19d041f211d2bf02c3fa963e1`의
`/brief`·`/post` 요청/응답을 소비하는 독립 어댑터다. 기존 #69 `20784bd`의
`LLMStages`, `ExecutionProducer`, `StageResult`, worker·DB·Image 라우팅은 변경하지 않았다.
그 경로는 레거시 `{content, issues, meta}`와 모든 issues 보류 정책을 유지한다.

근거는 [#69 Backend 답변](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7617995440),
[LLM 코드 분리](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7640600263),
[#80의 버전 변경](https://github.com/mackievboy/quokka-ai-project/pull/80)이다.
공통 API/Schema·Image 계약을 새로 확정하는 구현이 아니며 서비스 활성화·배포도 하지 않는다.

## 요청과 보존

- `call('brief', revision_binding, prepared, remaining)`은 `store/today`만 전송한다.
  `store.intro`는 선택적으로 받지만 사진은 보내지 않는다. 기존 InputSnapshot/DB에 intro 칸을
  추가하지 않았고, 서버가 준비·동결한 값이 있을 때만 전달한다.
- `call('post', ..., brief=brief_result, image=sns_image)`는 같은 동결 입력과 revision의
  전체 `brief` 본문, 실제 `engine.sns_copy/sns_concept`, base64 SNS 완성 이미지를 보낸다.
  Post의 `store`에서는 Brief 전용 intro만 제외한다. 텍스트·이미지·엔진 값을 자르거나 합성하지 않는다.
- legacy `appeal/experience`, `content` 래핑으로 변환하지 않는다. Brief 버전은 정확히 `v6z6`을 요구한다.
- Post 성공의 현재 `meta[]`는 `generate → edit → judge` 세 항목을 요구한다. 일부 단계 생략 등
  새 계약이 생기면 별도 버전 소비 규칙을 검토해야 한다.
- `LLMAdResult.body`에는 검증한 전체 JSON을 소유한 bytes로 보관한다. `response`는 매번 새 객체를
  반환한다. 원래 `issues`, `meta`·추가 provenance 값은 삭제하거나 정규화하지 않는다.
  JSON의 공백/인코딩 원문 보존을 주장하지 않고 JSON 값의 보존을 보장한다.
- 결과에는 revision binding·동결 입력 SHA-256·전송 payload SHA-256을 연결한다. Post에는
  실제 SNS 채널 binding/attempt와 artifact SHA-256도 연결한다. 요청 해시는 정렬한 compact UTF-8 JSON 기준이다.
  이는 내부 provenance이며 새로운 외부 wire 식별자나 원격 종료 증빙이 아니다.

반환 결과는 비공개 데이터다. 일반 점주/공개 응답에 그대로 넣지 않는다. repr에 본문·키·토큰을
노출하지 않으며 어댑터가 개인정보·본문·upstream 오류를 로그에 출력하지 않는다.

## 필수 producer 검증과 인증

전체 Schema나 grapheme/emoji 규칙을 Backend에 복제하거나 `llm/app` 소스를 runtime에서 import하지 않는다.
`LLMAdContracts`의 네 callback은 승인된 producer 패키지를 이용해 서버 조립 코드가 공급해야 한다.
가짜 callback을 실제 실행에 연결해서는 안 된다.

| callback | 필수 책임 |
|---|---|
| `validate_request(stage, owned_payload)` | 고정 버전 LLM Schema 검사, 글자/개수/가격/날짜/엔진 문구 상한. strict `True` 반환 |
| `validate_response(stage, owned_request, owned_response)` | 고정 버전 응답 Schema와 Brief의 매장·메뉴·가격·시간·프로모션 등 frozen request 사실 일치. strict `True` 반환 |
| `post_limits(owned_request, owned_response)` | issues와 독립적인 필수 게시 제약. 불리언 반환, `False`이면 결과 보존·보류 |
| `verify_image(binding, artifact, body)` | Image의 실제 디코딩·픽셀/해상도·출처·확정 SNS 이미지 검증. strict `True` 반환 |

callback은 동기·부작용 없음이 조건이다. awaitable·정수 1·None을 성공으로 받아들이지 않는다.
copy를 전달해 callback의 입력 변형이 실제 HTTP payload나 보존 원문을 바꾸지 못하게 한다.
긴 동기 callback이 전체 예산을 넘기면 정상 성공으로 반환하지 않는다.

`post_limits`는 빈 글·합의된 긴 글 필수 상한·short 80자/이모지 1개·landing 120자·태그 형식/길이/
이모지/중복/최대 5개 등을 producer의 실제 문자 계산으로 확인해야 한다. 문체상 최소 길이나
생성 목표와 필수 상한을 구분한다. 최종 게시 조립 뒤 플랫폼 제한과 현재 승인 검사는 별도다.
구체 버전별 hard limit·검증 패키지의 승인/공급은 실제 연결 전에 대조한다.

Backend도 이미지 MIME/magic·5 MiB·길이·SHA-256, SNS 채널·revision 관계를 독립 대조한다.
이 검사만으로 실제 raster 디코딩을 대체하지 않는다. `SNSPostImage.engine` 값도 검증된 엔진 결과에서
가져와야 하며 클라이언트가 보낸 이름만으로 provenance를 인정하지 않는다.

`credentials(stage, remaining)` 비동기 공급자는 기존 `ServiceCredential`을 반환해야 한다.
None/임의 문자열 반환은 HTTP 전에 차단한다. 만료·HTTPS·CA·응답 크기·redirect/proxy/cookie/자동 retry 차단은
기존 `ServiceHTTP`를 이용한다. [#85 개발 연동 권장값](https://github.com/mackievboy/quokka-ai-project/issues/85#issuecomment-7720559321)에
따라 Backend 호출 상한은 `/brief` 90초, `/post` 200초로 둔다. 경로별 상한, 호출자의 남은 시간,
`http.settings.timeout_seconds` 중 가장 짧은 제한을 적용하며 자격증명 공급 대기와 응답 검증을 포함한다.
개발 연동에서 `/post`에 200초 전체를 허용하려면 HTTP 설정과 호출 시점의 남은 시간도 각각 200초 이상이어야 한다.
서버 REST 경로는 `/brief`, `/post`로 고정하고 owner JWT를 전달하지 않는다.

## 경고와 보류

`llm_issue_policy.py`는 #69/#80에서 협의한 다음 **필드/코드 쌍만** 경고로 분류한다.

| 필드 | 경고 후보 code |
|---|---|
| post | LENGTH, PARAGRAPHS, NO_FRIEND_LINE, EMOJI_COUNT, SPELLING, HANIP_REPEAT, COPY_REPEAT |
| landing_intro | SENTENCE_COUNT |
| hashtags | STORE_TAG_MISSING, PLACE_TAG_MISSING, HASHTAG_TOO_FEW |

Brief의 모든 issues는 보류한다. Post의 사실 실패·미검수(`FACT_CHECK_FAILED`, `FACT_UNCHECKED`), 이미지 사실 문제,
short의 `EMOJI_MAX`, 태그 초과/중복, 알 수 없는 field/code·기존 모호한 `HASHTAG_COUNT`는 보류한다.
경고/보류 혼합이면 보류하며 경고도 원문에서 지우지 않는다.

`required_checks_passed=False`이면 issues가 비었거나 경고만 있어도 보류한다. Backend의 필수 검사 실패를
새 producer issue로 꾸며 넣지 않고 내부 decision에 기록한다. 빈 글·빈 태그·초과/중복 태그는
Backend에서도 독립 검사한다. 잘못된 응답 모양은 `INVALID_LLM_RESULT`로 거절한다.
`held=False`는 점주 승인·게시 적격·서비스 완료를 부여하지 않는다.

## 서버 조립 예시

아래 함수 이름은 서버 조립용 예시다. 현재 배포된 producer 패키지의 API가 존재한다고 주장하지 않는다.

```python
contracts = LLMAdContracts(
    validate_request=validate_pinned_request,
    validate_response=validate_pinned_response_and_frozen_facts,
    post_limits=check_pinned_required_post_limits,
    verify_image=verify_confirmed_sns_image,
)
adapter = LLMAdStages(service_http, contracts, credentials=service_credentials)
brief = await adapter.call('brief', binding, frozen_prepared, remaining)
# Coordinator must durably save the full result and decision before continuing.
if not brief.held:
    post = await adapter.call('post', binding, frozen_prepared, remaining,
                             brief=brief, image=verified_sns_image)
```

호출자는 현재 인가·불변 스냅샷·실제 Image 출처를 확인하고, 원격 호출 전 작업 상태·허용된 접수권을
영속 제어하며 결과도 저장해야 한다. `LLMAdResult` 자체는 DB commit/작업 수명주기 구현이 아니다.
기존 `ExecutionProducer`는 타입 검사로 이 어댑터를 받지 않으므로 실수로 legacy worker에 연결되지 않는다.

## 오류·timeout·남은 연결

400 오류는 새 `brief.*`, `engine.*`, `image.*` 중 알려진 경로와 제한된 index만 남기며 원본 메시지/
임의 키·URL은 노출하지 않는다. 500/503은 기존 LLM 오류 매핑을 사용한다.
timeout/cancellation 때 자동 재호출하지 않고 `not_sent/unknown/response_received` 문맥을 유지한다.
응답 수신·로컬 timeout을 원격 실행 종료 증빙으로 해석하지 않는다. 취소는 그대로 전파한다.

다음은 아직 연결하지 않았다.

- #80의 deadline/call-ID/종료 시각·응답 유실 계약, 승인된 HTTPS/서비스 인증 조립.
- 실제 producer 검증 패키지/실제 Image decoder의 서버 조립과 Image의 v6z6 지원.
- worker/DB workflow에 새 envelope·meta[]·decision·binding을 영속 보존하는 버전별 경로.
- 새 공개 API·Frontend DTO·shared/공통 문서·DB Migration·실제 호출/배포.

이 경계에서 공통 계약이나 다른 pipeline 변경이 필요하면 영향과 소비자를 보고한 뒤 협의한다.
기존 X-051을 키 변경만으로 v6z6에 연결하거나 새 결과를 legacy `StageResult`에 넣지 않는다.

## 워커 Mock 검증

`backend/tests/test_llm_ad_stages.py`에서 기존 `ExecutionWorker.run_once()`와 v6z6 `LLMAdStages`를
합성 HTTP 응답, Image 결과, 메모리 저장소로 연결한다. 동일 revision의 `/brief` 결과와 SNS 이미지가
`/post`까지 전달되고, `short_post`·`meta[]`·검수 판단이 원문과 함께 보존되는지 확인한다.
`/post` 응답 유실은 워커가 `unknown`으로 기록하도록 요청하며 한 번만 호출한다.

현재 실제 `ExecutionRepository.finish_stage()`는 `LLMAdResult`와 legacy 형식으로 감싼 v6z6 원문을
SQL 실행 전에 거절한다. 배포용 워커 연결에는 v6z6 결과를 영속 보존하는 경로와 승인된 검증기가 필요하다.

## 검증 기록

- Python 3.12.10: LLM 관련 신/구 어댑터·분류 회귀 **61개** 통과.
- `backend/scripts/check.py`: Backend 전체 **540개**, ComfyUI Mock **7개**, pip check 통과.
- #80 `9c4302a` 실제 `BriefRequest/PostRequest/BriefResponse/PostResponse`와 native 문자/검수 함수를
  로컬 별도 오프라인 probe에 연결했다. Schema 검사 **17회**, Mock HTTP **6건** 통과.
  전체 Brief/meta 보존, 보고되지 않은 hard cap 위반 보류, 결합문자 50개 무절단 전송을 확인했다.
- 이 probe는 테스트 전용 namespace 분리와 합성 Image 검증 callback을 사용한다. 실제 producer 패키지
  배포 조립이나 Image 실제 decoder 통합 검증이 아니다. probe/실행 로그는 ignored `.venv/`에 보존했다.
- 실제 OpenAI/Image/R2/SNS 호출·DB 쓰기·패키지 설치·공유 환경 변경은 수행하지 않았다.

전체 회귀 명령: `python -B backend/scripts/check.py`.
선택 회귀: `cd backend` 후 `python -B -m unittest discover -s tests -p "test_llm_*.py" -v`.
