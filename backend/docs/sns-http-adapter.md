# SNS HTTP 후보 어댑터

후속 #121 추적 필드 소비는 [prepare 추적 안내](sns-prepare-trace.md)를 따른다.
새 필드가 없는 기존 응답·해시 형식은 유지하며, 검증된 실패 추적만 기존 비공개 원장에
추가한다. null은 false가 아니며 새 재시도·승인·게시 권한을 만들지 않는다.

`app/services/sns_http.py`는 PR #76의 HTTP API를 소비하는 Backend 전용 후보다.
기존 #73의 `PublicationService`에 publisher로 주입한다. import나 앱 시작 시
연결되지 않으며 실제 Meta 게시·공유 환경 변경을 수행하지 않는다.

- `/instagram/publish`: 저장된 SendClaim만 전송하고 account_id, container_id,
  send_id, plan_hash를 모두 대조한다. published만 실제 media_id를 저장한다.
- `/instagram/reconcile`: POST를 사용하는 읽기 전용 조회다. PUBLISHED가 반환돼도
  실제 media_id를 합성하지 않는다. 기존 결과 저장본 복구가 먼저다.
- `/instagram/limit`: GET, 엄격한 정수와 remaining 계산을 확인한다.
- `/instagram/prepare`: 기존 PreparationService의 producer로 주입한다.
  아래 세 콜백을 모두 구성하기 전에는 사용할 수 없다.

서버는 승인한 HTTPS origin과 서비스 전용 토큰 공급자를 전달한다. 점주 JWT를
토큰 공급자로 연결하지 않는다. 리다이렉트·환경 프록시·쿠키·자동 재시도는 사용하지
않으며 응답 크기·전체 호출 시간을 제한한다. HTTP 비정상 응답은 본문의
media_publish_sent 값만으로 미전송으로 확정하지 않는다. 게시 중 응답 유실은
기존 영속 접수권을 unknown으로 유지하고 재전송하지 않는다.

준비 요청의 필수 주입 경계:

1. `prepare_source(lease, url_expires_at=...)`: 서버의 동결 입력과 현재 승인된
   이미지 URL을 로드한다. DB fencing token과 다른 prepare_call_id를 **미리 영속
   예약**하여 반환한다. `reserve_prepare_call=preparations.reserve_call`을 주입하면
   어댑터가 예약 COMMIT 확인 후 동결 입력을 로드하고 ID를 전송 사본에 붙인다.
   공급자가 ID도 반환하면 예약값과 정확히 같아야 한다. 원본 입력은 변경하지 않는다.
2. `validate_prepare_request(lease, payload)`: 생산자 소유 스키마 검증과 현재 인가,
   승인 입력 content_hash 대조, URL 출처·만료·최소 수명 확인 후 True를 반환한다.
3. `decode_prepare_response(lease, payload, response)`: 아래의 Backend 소비 검증기를
   사용할 수 있다. 생산자 계약의 알려진 응답을 검증해 PreparationReply를 만든다.
   요청·승인·최종 caption의 실제 승인 범위는 기존 정책으로 별도 확인한다.

어댑터는 request_id/prepare_call_id를 먼저 대조하고, 반환된 내부 reply의
attempt/token/계정/items를 재검증하며 만료를 Backend 승인 만료로 제한한다.
기존 PreparationService의 recheck/retry_validator/validate_reply도 계속 필수다.

영속 ID 저장소는 [준비 호출 예약](sns-prepare-call-reservations.md)으로 추가했다.
생산자 요청/승인 검증·URL 발급·서비스 자격증명과 승인된 시계 정책의 런타임 조립은
별도 작업이다.
Migration 번호는 후속 정리에서 SNS 기본 202612110005, 후속 202612110006으로
확정했다. SQL 본문은 보존하며 #78의 기존 적용 번호를 유지한다. 공유 DB 적용은 별도다.

검증: Python 3.12의 `python -B backend/scripts/check.py`.
HTTP 시험은 MockTransport만 사용하며 Meta·LLM·R2에 접속하지 않는다.

## v1 게시 오류와 영속 상태

#88·#94에서 합의한 Instagram 게시 계약에 따라 `/publish` 오류의 HTTP 상태, 오류
필드, `media_publish_sent` 불리언과 식별자 4개를 검증한다. Meta 거절은 합의된
HTTP 400과 code/subcode가 모두 일치해야 한다. 영속 이력에는 확인된 상태와 코드만
남긴다. 오류 메시지와 원시 응답은 저장하지 않는다.

- 처음 전송한 `sending`에서 확인된 미전송과 거절은 증빙을 남기는 같은 트랜잭션에서
  `not_sent` 또는 `rejected`로 전환한다. 두 상태는 재접수 대상에서 제외한다.
- `PUBLISH_IN_PROGRESS`는 이번 호출의 미전송 증빙을 남기고 `sending`을 유지한다.
  이전 결과가 `unknown`이거나 다른 호출이 진행 중이었다는 증빙이 있으면 미전송이나
  거절이 도착해도 기존 게시 가능성을 지우지 않는다. 확인이 필요하면 같은 컨테이너를
  `/reconcile`로 조회한다.
- `not_sent`나 `rejected`가 먼저 저장된 뒤 같은 전송의 진행 중 알림·결과 불명·다른
  종결 증빙이 도착하면 기존 증빙을 보존하고 `unknown`으로 전환한다. 확정 성공 증빙은
  같은 트랜잭션에서 `published`에 반영한다. 성공 증빙이 따로 남은 경우 외부 조회 전에
  저장된 해시와 전송 식별자를 검증해 게시물 ID를 복구한다. `already_published` 증빙만
  있으면 같은 검증으로 외부 호출 없이 `published_id_unknown`을 복구한다. 경합하는 대조 응답은 확정된
  게시물 ID를 변경할 수 없다. 대조가 시작된 뒤 미전송·거절이 기록됐더라도 같은 컨테이너의
  `PUBLISHED` 확인은 `published_id_unknown`으로 저장한다. 전송 ID는 모든 전이에서 유지된다.
- 식별자가 없는 400·401·503은 `unknown`으로 유지하고 호출자에게 설정·인증 진단
  `SNS_PUBLISH_CONFIGURATION_ERROR`를 반환한다. 서비스 인증 복구 뒤 동일 컨테이너를
  대조한다. 전송 유실이나 잘못된 응답은 기존 결과 불명 처리를 따른다.

`202612150001_sns_publish_v1_outcomes.sql`은 기존 #73 Migration 뒤에 적용한다. 기존
요청과 증빙은 그대로 사용한다. 실패 시 Migration 트랜잭션이 상태 제약과 트리거를 함께
롤백한다. 개발 환경 전환 시 새 게시 소비자를 켜기 전에 이 Migration을 적용하고 제한
publisher 역할로 영속 상태 전이를 확인한다.

## 준비 성공 응답 소비 검증기

`SNSPrepareResponseDecoder(clock_policy=...)`를 기존 `decode_prepare_response`에 주입한다.
기준은 #76 18c09ac의 `shared/contracts/instagram-publish.md` 초안 및 77a0bbe API이며,
그 문서를 수정/확정하거나 LLM의 schema를 Backend 공통 계약으로 복제하는 작업이 아니다.

- 필수 필드·prepared 결과·논리 요청/영속 예약 call ID·계정·숫자 컨테이너 ID를 검사한다.
- images 개수와 동결 items를 대조하고 사진 인덱스의 strict int·정렬·중복·분할,
  image_rejected 이유·제외 근거의 null/정수 범위와 fallback boolean을 검사한다.
- 모르는 추가 JSON 필드는 최상위/제외 항목 모두 버린다. 모르는 result/reason이나
  필수 키 누락/잘못된 타입·값은 거절하며, 원문 응답/사진 URL을 관측 자료에 넣지 않는다.
- caption은 변형하지 않고 비어 있지 않음/2,200자 상한을 검사한다. LLM 문구·태그 조립과
  점주 승인 검증을 중복 구현하지 않으며 validate_reply 등의 기존 정책이 계속 필수다.
- UTC aware 시각, 같은 LLM 서버의 prepared_at ≤ execution_finished_at,
  expires_at == prepared_at + 24시간을 검사한다. 계획 만료는 승인 만료와 더 이른 값이다.
- `PreparationEvidence`에 call ID, 원격 준비/종료/만료, Backend에서 decoder 진입 시 관측한
  수신 시각, 요청 deadline을 분리해 보존한다. 실제 소켓 수신 순간이나 DB 기록 시각이라고
  주장하지 않는다. 기존 JSONB observations에 저장하고 evidence 없는 이전 reply의 해시
  형식은 유지한다. SQL/권한 변경은 없다.

`clock_policy(lease, evidence)`는 **필수 async 서버 정책**이며 strict True여야 한다.
원격 종료↔Backend deadline/수신 시각의 대조, 독립 승인된 시각 동기화·오차 한도는
이 정책에서 확인한다. 기본 허용 초 수를 만들지 않았고 응답 값에서 허용 오차를 배우지 않는다.
정책을 공급하지 못하면 디코더를 구성하지 않는다. false/잘못된 정책/실패는 결과 수용을 막는다.
테스트의 0초 오차 비교는 합성 정책 예시이며 공동 환경의 합의된 허용값이 아니다.
980초에 받은 응답이 960초 전에 끝났을 수 있으므로 수신 시각으로 종료를 대체하지 않는다.

게시 4xx의 미전송 수용은 오류 표/코드별 보장 검토 전까지 추가하지 않는다. 네 식별자 일치와
media_publish_sent=false만으로 포괄 수용하거나 같은 ID를 자동 재전송하지 않는다.
window_seconds=0도 기존처럼 거부한다. 통과 편의를 위해 임의 양수로 보정하지 않는다.

추가 검증: Python 3.12 Backend 446개(신규 소비 검증기 13개)·Mock 7개·pip check 통과.
새 localhost TLS PostgreSQL에서 실제 publisher 역할의 종료 증빙 JSONB 저장/별도 연결 재조회,
승인 만료 제한·제외 code 보존·기존 접수/재시도/원자 복구/RLS 회귀를 통과했다.
임시 서버는 종료했으며 실제 LLM/Meta/R2·공유 DB 변경·서비스 활성화는 수행하지 않았다.

2026-12-14 후속: 서비스 토큰 공급 대기도 기존 `_call` 전체 timeout 안에 포함했다.
토큰 공급 중 timeout·취소는 HTTP를 보내지 않고 안전한 오류/취소로 끝난다. 공개 API나
새 미전송 상태로 변환하지 않으며 게시의 기존 unknown/자동 재전송 차단 정책은 유지한다.

## #85 개발 VM 연결과 점검

Backend 컨테이너를 Infra가 준비한 `quokka-llm-dev-clients`에 연결한다.
컨테이너에 다음 값을 주입하고 CA는 읽기 전용으로 마운트한다.

| 환경변수 | 값 |
|---|---|
| `SNS_LLM_ORIGIN` | `https://quokka-llm-dev-proxy:8443/` |
| `SNS_LLM_CA_FILE` | 컨테이너 안의 CA 절대 경로. 예를 들어 `/run/secrets/quokka-llm-ca.crt` |
| `LLM_SERVICE_TOKEN` | Infra가 관리하는 비공개 환경 파일의 동일 이름 값 |

`load_sns_http_connection().adapter(...)`에 기존 준비 요청 공급자, 요청·응답
검증기 및 영속 호출 ID 예약 함수를 전달한다. 기본은 프로세스 환경을 읽는다.
로컬/운영 점검에서는 비공개 환경 파일을 `--env-file`로 명시할 수 있고 프로세스 값이
우선한다. 토큰을 교체할 때는 진행 중인 호출을 확인한 뒤 두 서비스에 같은 값을 새로
주입하고, 새 프로세스에서 점검을 실행한다.

Backend 전체 호출 제한은 `/prepare` 1,020초, `/publish`·`/reconcile`·
`/limit` 180초다. 프록시 제한은 각각 1,050초와 210초다. TLS는 마운트한
CA와 호스트명을 확인하고 HTTP 전송 자동 재시도는 0회로 고정한다.

Meta 설정을 비워 둔 상태에서 Backend 이미지의 `/app` 또는 소스의 `backend/`에서
다음을 실행한다.

```sh
python -m app.services.sns_http_runtime
```

성공 조건은 `GET /health` 200,
무토큰 `GET /instagram/limit` 401 `UNAUTHORIZED`, 인증된 `GET /instagram/limit`
503 `SERVICE_UNAVAILABLE`다. 점검은 세 상태만 출력하고, 준비·게시 요청을 발행하지
않는다. 실제 준비의 시계 정책과 승인 검증은 기존 런타임 조립 조건을 따른다.
