# 광고 실행·대조·저장 계약 후보 v1 (PR #69 리뷰 반영)

상태: **Draft PR 검토용 구현 후보**. #66의 점주 접수 계약 위에 쌓이며, 다른 서비스의 현재 wire schema 또는 운영 정책을 확정하지 않는다. 사용자 요청으로 구현 후 PR 협의를 진행한다. 공유 DB 적용·배포·AI 호출·SNS 게시 승인은 포함하지 않는다.

## 목적·담당자·전환

- 생산자: Backend 실행 저장소·worker·비공개 R2 저장 어댑터. 소비자: 후속 Backend 서비스 어댑터·상태 조회와 Frontend 표시. 검토: Backend/보안, Image(hwangsiiii), LLM(HyeongyeongKim), Infra(seolwoom), Frontend(mackievboy).
- 이유: 접수만 가능한 #66에 중복 실행 방지, 결과 불명 대조, 채널·수정 버전, 저장 검증을 추가해 구체적인 코드로 협의한다.
- 영향: `backend/app/services/{ad_execution,ad_execution_sql,pipeline,storage}.py`, 신규 `ad_execution` DB schema. 기존 접수 API·JSON·상태, 공개 조회·썸네일·읽기 발급기는 바꾸지 않는다.
- 전환: #66 후 신규 Migration을 별도 검토한다. 기존 작업 자동 backfill·실행·재생성은 없다. 기본 앱 및 lifespan에도 등록하지 않는다. 큐 기술은 이 후보에서 별도 브로커 없이 PostgreSQL 영속 테이블로 제안한다. 운영 채택은 Infra 협의 대상이다.

## 접수 상태와 실행 식별자

#66 `ad_jobs.version`은 접수 상태 이벤트의 CAS 값이다. 이미지 revision이나 모델 attempt로 재사용하지 않는다. 이 후보의 상태는 내부 조회에만 있으며 아직 HTTP 응답에 추가하지 않는다.

| 값 | 타입·의미 |
|---|---|
| store_id / job_id | UUID. #66 작업 소속과 현재 활성 submitter membership을 Backend에서 대조 |
| revision | 양의 정수. 작업 내 실행 입력 개정. 요청 시 expected_revision을 비교하고 원자적으로 증가 |
| channel | `sns` 또는 `landing`. 두 채널을 별도로 처리 |
| attempt | 채널·revision 내 1부터 증가. 실패가 명시적으로 안전하다고 확인된 경우에만 새 시도 |
| dispatch_id | attempt마다 한 번 발급한 UUID. 초기에는 공유 Image 작업 조회용, 재시도에는 안정적인 채널 retry ID |
| snapshot_sha256 | #66 서버 스냅샷의 정렬된 UTF-8 JSON SHA-256. 접수 request_hash와 별개 |
| source_asset_id / source_sha256 | UUID / 소문자 hex 64자. 서버가 인가·동결한 원본 참조를 넣는 내부 입력 |
| lease_token | 실행권 획득마다 새 UUID. 결과 저장 시 작업·revision·채널·attempt·dispatch와 함께 비교 |

**원본 등록·업로드 API 및 실제 자산 registry는 이 후보에 없다.** `enqueue`는 신뢰하는 Backend 내부 명령이다. 실제 연결 시 사용자–매장–사진 소속과 서버가 확인한 원본 해시를 검증한 뒤 호출해야 한다. 사용자 본문을 그대로 전달하거나 이 명령을 owner API로 노출하지 않는다. 현재는 #66의 불변 스냅샷을 그대로 사용한다. 영업정보 변경은 새 스냅샷/작업 계약을 협의해야 하며 이 후보가 기존 입력을 수정하지 않는다.

## revision 공통 단계와 입력 준비

[Image 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/69#pullrequestreview-6273361562), [LLM 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/69#pullrequestreview-6273450565), [Frontend 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/69#pullrequestreview-6273664325)를 반영한 후보이며 최종 팀 합의는 별도다.

- revision마다 하나의 workflows 행과 Image job ID를 채널 생성 전에 저장한다. Image parent ID·Image revision은 Backend revision 및 #66 상태 version과 별개로 보존한다. 최초 두 채널은 같은 Image 작업을 읽으며 채널별 신규 Image POST를 하지 않는다.
- 순서: Brief 공통 실행권 → content/issues를 DB에 저장 → 단일 Image 접수 실행권 → 채널별 산출물 회수/저장 → 저장된 SNS `sns_final`과 Brief로 Post 공통 실행권 → Post content/issues DB 저장. 각 단계는 전용 operation ID·lease와 원자적 상태 변경으로 한 번만 실행한다.
- Brief의 keep·visual·appeal·experience·mood를 보존한다. Post는 instagram_caption·landing_intro·hashtags와 내부 image_read를 보존한다. provenance·스냅샷/사진 해시는 Backend Binding에 보관하고 #54 요청 본문에 추가하지 않는다. LLM 결과 원문 예외/비밀값은 저장하지 않는다.
- `/post`는 SNS 최종 이미지의 실제 바이트·MIME·길이·SHA를 확인하고 5 MiB 이하일 때만 호출한다. post_source_dispatch_id·post_image_sha256을 같은 transaction에 기록한다. 랜딩 재시도는 저장된 글을 다시 생성하지 않는다.
- 검수 code별 경고 허용 목록이 아직 없으므로 모든 issues 및 image_read.fact_check는 우선 held다. 결과를 삭제하지 않고 이전 확정본을 유지한다. LLM 담당자 목록 합의 후 경고 정책만 별도 변경한다.
- 원본 사진 registry 인가는 후속이다. `prepare_input`은 실행 enqueue 전에 장소·24시간·mood/promotion·가격·품절·메뉴 선택을 검증하고 허용 store/today만 투영한다. 선택 메뉴를 광고 catalog로 사용하는 후보이며 가게 전체 메뉴 스냅샷과 동일하다고 해석하지 않는다. description은 없는 경우 생략하고 값이나 장소를 만들거나 문자열을 자르지 않는다.
- 길이 검사는 추가 의존성 없이 보수적인 코드포인트 상한이다. #54의 정확한 grapheme·emoji 규칙을 대체하지 않으며 실제 서비스 어댑터가 로컬 wire validation을 추가해야 한다. 전체 메뉴/묘사·화면 글자 기준은 LLM/Frontend 후속 합의 항목이다.
- OwnerRepository에 opt-in `ad_input_preflight=prepare_input`를 공급하면 INSERT/202 전에 같은 검사를 한다. 기본 #66 factory는 자동 변경하지 않는다. 실제 HTTP 연결 전 이 hook·필드 오류·정확한 표시 글자 기준을 함께 활성화해야 한다.

## 엔진 고정과 파일 매핑

관리자가 사전에 등록한 engines(version, package_sha256, approved)와 일치하는 WorkflowPlan만 enqueue한다. 기본 엔진을 바꿔도 기존 revision의 pin을 변경하지 않는다. 후속 수정·재시도는 기존 pin을 사용하고 잘못된 패키지는 Binding 대조로 거부한다. claim 후 실제 유료 호출/채널 재시도 직전에도 승인·membership·취소·현재 revision을 다시 검사한다. 기존 아카이브의 순수 조회는 새 생성과 구분한다. 레지스트리에 실제 엔진/Secret을 자동 등록하지 않는다.

`IMAGE_NAMES`는 #68의 실제 파일명과 논리 자산명의 고정 양방향 대응이다. final.png→sns_final, base-art.png→sns_base_art, artwork.svg→sns_artwork, information.svg→sns_information, information-fields.json→sns_information_fields, app-512.jpg→app_thumbnail, landing.png→landing_image, landing-result.json→landing_result다. 실제 GET 파일명을 바꾸지 않는다. 썸네일은 SNS의 같은 attempt에 포함하며 512 JPEG와 derived_from_sha256==sns_final.sha256을 검사한다. 실제 이미지 디코딩은 Image 어댑터 책임이다.

스냅샷 해시는 UTF-8·키 정렬·ensure_ascii=False·compact separators·allow_nan=False·BOM/끝 개행 없음이다. 배열·문자열 순서를 바꾸지 않는다. Python JSON 숫자 표현을 전제하는 후보이며 임의 언어의 일반 JSON canonicalization으로 확대하지 않는다. owner_sha256·사진 source_sha256은 각각의 계산과 의미를 유지한다. 리뷰의 최소 해시 벡터를 Backend 테스트에 추가했다.

## 큐·예산·전이

- 접수와 두 채널의 첫 attempt 등록은 한 DB transaction이다. 같은 request_key·동일 source/budgets/plan/base revision은 같은 revision을 반환하고 다른 입력은 충돌한다. 현재 membership은 재접수 때도 확인한다.
- 전용 executor LOGIN, FORCE RLS와 컬럼 grant를 사용한다. owner·기존 worker·public·service_role에는 새 테이블을 공개하지 않는다. 외부 HTTP 동안 DB transaction/잠금을 유지하지 않는다.
- 관리자에게서 받은 `control.max_active`(1~32), `max_pending`(1~10,000)이 없으면 실행하지 않는다. 숫자는 코드의 안전 상한이며 운영 동시성 합의가 아니다. active는 채널 및 revision 공통 단계의 running + unknown 합계다. 결과 불명인 원격 실행을 슬롯에서 제외하지 않는다.
- 각 run은 `WorkflowPlan`의 brief_seconds·image_submit_seconds·post_seconds와 `total_seconds`(1~86,400), `generation_seconds`, `storage_seconds`(각 total 이하), `max_attempts`(1~5)를 명시적으로 받는다. 기본 운영값은 없다. total은 최초 Brief claim에 DB clock으로 정해져 재시도·재시작으로 연장되지 않는다. 큐 대기 시간은 total에 포함하지 않는다. 모든 수치는 PR 검토 대상이다.
- control 행 잠금으로 전역 admission/실행권/최종 참조 결정을 직렬화한다. 큐 후보 선택은 `FOR UPDATE SKIP LOCKED`다. 멀티프로세스도 같은 DB 한도를 공유한다. 공통 단계 lease는 해당 단계 예산과 남은 total 중 작은 값이다. generation_seconds는 채널 대기/회수 예산이며 전체 Brief/Image/Post를 묶는 timeout이 아니다. Post가 저장되기 전 채널 lease는 total에서 post_seconds를 예약해 남긴다. heartbeat·무제한 갱신은 없다.

| 상태 | 의미·후속 동작 |
|---|---|
| queued | 아직 외부 생성 미시작. 현재 revision·활성 membership·남은 예산이 있을 때만 claim |
| running | lease 보유. generation/storage phase를 분리하고 렌더 manifest를 PUT 전에 저장 |
| unknown | timeout·연결/결과 불명·lease 만료·worker 중단. 자동 재접수/새 attempt 금지 |
| failed | 어댑터가 확인한 종결 실패. retry_safe=true일 때만 명시적 재시도 가능 |
| held | 검수 보류·확인된 산출물 무결성/입력 부적합·예산 종료·취소/권한 회수/새 revision 때문에 후속 저장 중단. 보존 자료는 유지 |
| stored | 필요한 모든 자산을 인증 GET으로 검증하고 receipt를 영속 저장. 공개/게시 승인 아님 |
| cancelled | 실행 전 취소 또는 원격의 종결 취소 증빙 확인. 취소 요청만으로 실행 중 작업을 이 상태로 바꾸지 않음 |

두 채널의 **현재 attempt**가 stored이고 같은 revision의 검수 통과 Post가 DB에 있으며 그 출처가 저장된 SNS 최종 SHA/dispatch와 일치하고 현재 revision·membership·취소 여부가 유효할 때만 confirmed_revision을 원자적으로 전환한다. 일부 채널 실패나 수정 보류 시 이전 확정 revision을 유지한다. 이전 결과·이력은 삭제하지 않는다. 오래된 lease와 revision 결과는 새 참조를 바꾸지 못한다.

## 결과 불명·재시도·취소

`ExecutionWorker.reconcile(dispatch_id)`는 명시적으로 호출한다. 저장된 rendered manifest가 없으면 producer.lookup_channel만 호출한다. 최초 채널 처리도 lookup_channel이다. 새 실패 채널 attempt만 retry_channel을 한 번 호출하고 대조는 이를 재호출하지 않는다. 어댑터는 원격 작업 ID와 이 내부 dispatch ID의 매핑을 보존해야 한다. 404·absent·timeout을 `retry_safe=true`로 해석하지 않는다. lookup/fetch가 생성·편집·재시도를 유발해서는 안 된다.

LLM Brief/Post는 원격 lookup/fetch가 없는 동기 호출이다. 응답 유실·lease 만료는 해당 stage의 unknown으로 남기고 자동 재호출·retry_safe 승격·가상 조회를 하지 않는다. 저장된 Brief/Post를 재사용한다. 알려지지 않은 LLM 결과를 유료 재호출하는 수동 정책은 미합의다. Image 접수의 unknown만 `reconcile_image(job_id, revision)`에서 같은 Image ID를 조회한다.

확인된 거부와 실행 결과 불명을 구분한다. DB에 `rendered` 종결 manifest를 먼저 저장했고 이후 원본/R2 GET의 실제 바이트·MIME·길이·SHA 또는 전송 표현이 다르면 해당 채널을 `held / ARTIFACT_INTEGRITY_MISMATCH`로 전환하고 lease를 해제한다. 기존 객체·manifest·다른 저장 결과·이전 확정 revision을 보존하며 PUT·새 키·재렌더·자동 재시도로 우회하지 않는다. HTTP 오류·timeout·조회 실패·미저장 종결 증빙은 unknown을 유지한다. held는 active 슬롯에서 제외되므로 다른 매장의 queued 작업이 진행할 수 있다. 만료/교체된 lease는 held 전환도 거부한다.

Post 원본이 5MiB를 넘거나 PNG/JPEG/WebP가 아니면 fetch/모델 호출 전에 `POST_IMAGE_NOT_ELIGIBLE`로 held다. 호출 전 이미지 무결성 실패도 held이며, 올바른 단계/작업 응답을 받은 뒤 로컬 결과 검증에서 `INVALID_LLM_RESULT`, `LLM_RESULT_TOO_LARGE`, `BRIEF_NOT_POST_COMPATIBLE`가 확인돼도 해당 stage를 held로 둔다. 잘못 바인딩된 응답·모델 응답 유실은 unknown이다. allowlist 사유는 내부 점주 투영에만 추가하며 기존 HTTP 응답은 유지한다. 유료 재호출과 held 해제 경로는 없다.

Image의 후속 제안인 revision 간 조건부 Brief 재사용과 Post 전용 파생본은 아직 구현하지 않았다. 변경 입력/부모 Brief 출처·무변경 필드 증명, 파생본 생성 주체·품질·크기·원본 SHA 연결은 Image/LLM과 별도 협의하며 Backend가 원본을 축소하거나 512 썸네일로 대체하지 않는다.

재시도는 current revision·channel·expected previous_attempt·종결 실패·retry_safe·총시간·최대 시도 수를 함께 검사한다. request_key 재전송은 새 attempt를 추가하지 않는다. 성공 채널을 재생성하지 않는다. unknown·held·cancelled·stored에는 생성 재시도 경로가 없다. 새로운 예산/복구 정책은 별도 협의한다.

cancel은 요청 의도만 기록하고 queued 채널을 취소한다. 이미 생성 중인 원격 작업에 대한 실제 cancel 전달 어댑터는 후속이다. 현재 worker의 Python 취소도 원격 미실행·미과금 증명이 아니다. lookup이 확인한 종결 증빙으로만 running/unknown을 해소한다. 종결 Observation은 증빙 UUID·Backend 관측 UTC 시각과 Image job/revision·Backend revision·channel·attempt·dispatch·engine pin 전체를 포함한다. 과거 attempt/다른 Image 작업의 취소 관측과 미래/naive 시각은 거부한다. 실제 #68 취소 영수증 wire는 여전히 협의 대상이다.

재조정에는 generation+storage 크기의 별도 **읽기 대조 예산**이 있다. 원래 total이 끝났으면 같은 R2 키의 GET만 허용한다. GET 뒤 PUT 직전에도 원래 deadline을 다시 확인하며 쓰기 시간을 남은 total로 제한한다. 이 allowance는 모델 재호출이나 쓰기 예산 연장이 아니다.

## R2 쓰기와 완료 증빙

제안 쓰기 주체는 **Backend `R2PrivateStore`**다. Infra는 비공개 버킷·키 범위 PUT+GET 임시 자격증명·TLS·보관을 담당한다. 기존 읽기 issuer의 `upload` 거부 규칙과 API는 변경하지 않는다. 새 쓰기 issuer endpoint·wire schema·자격증명 배포는 이 후보에 없다. 신뢰하는 callback이 `WriteCredentials`를 공급한다. 실제 IAM scope는 Infra 검증 대상이며 object_key 비교만으로 원격 권한 제한을 입증하지 않는다.

- 비공개 키: `stores/<store>/ad-jobs/<job>/revisions/<revision>/<channel>/<attempt>/<asset_uuid>.<ext>`. UUID는 dispatch_id+자산 name에서 결정한다. URL·로컬 경로·사용자 파일명을 받지 않는다. 썸네일 공개 키와 혼용하지 않는다.
- 자산은 1~8개, 각각 이름·MIME·길이·SHA-256을 가진다. 지원 MIME은 JPEG/PNG/WebP/SVG/JSON이며 자산당 안전 상한 32 MiB 안에서 호출자가 더 작은 max_bytes를 공급한다. 이 상한을 LLM /post의 5 MiB 한도나 공개 JPEG 규격으로 사용하지 않는다.
- 이미지는 Image 어댑터가 실제 디코딩·품질·출처를 검증한 manifest만 받아야 한다. 이 저장 계층은 실제 바이트 길이·SHA-256·MIME·매장/작업 연결을 확인한다. SVG/JSON은 비공개 저장만 하며 브라우저에 실행·공개하지 않는다.
- 먼저 인증 GET. 동일 객체가 있으면 검증 후 사용한다. 없을 때만 `If-None-Match: *` 조건부 PUT. PUT 성공 또는 412만으로 저장 완료를 인정하지 않고 다시 인증 GET으로 실제 바이트를 대조한다.
- PUT 응답이 유실되면 같은 키를 GET하며 이 호출 안에서 PUT을 반복하지 않는다. 기존 바이트가 다르면 보류하고 덮어쓰기·새 키·재렌더로 우회하지 않는다. ETag는 SHA-256 증빙으로 쓰지 않는다.
- receipt: `{object_key, content_type, byte_length, sha256, verified_at}`. 검증된 GET 직후 UTC 시각을 기록하고 manifest와 정확히 대조해 DB에 저장한다. 외부 클라이언트가 제출하는 영수증을 신뢰하는 API가 아니다.
- GET/PUT 전체 deadline·연결 제한·크기 제한, TLS 검증, redirect/proxy/cookie 차단과 비밀 HTTP 로그 억제를 적용한다. 실패 시 안전한 오류만 반환한다.

근거: [R2 조건부 쓰기](https://developers.cloudflare.com/r2/api/s3/conditional-operations/), [R2 일관성](https://developers.cloudflare.com/r2/reference/consistency/), [PostgreSQL SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html). 실제 원격 R2 동작은 이번 Mock 성공과 별도로 검증한다.

## 점주용 내부 조회 투영

`owner_status(verified_actor, store_id, job_id)`는 현재 membership을 검사하는 repeatable-read 내부 투영이다. 접수 state/version, 실행 revision/confirmed_revision, workflow 단계, 채널 상태/attempt, 취소 요청, 안전한 사유 코드와 허용 retry/cancel을 구분한다. 이전 확정 문구는 confirmed_result에 따로 반환한다. Brief/image_read·dispatch/lease·해시·R2 키·서비스 인증은 제외한다. owner HTTP·이미지 다운로드 참조·edit·409 재조회·polling/backoff/백그라운드 정책은 아직 활성화하지 않는다.

## 미결정·리뷰 요청과 인수

1. Infra: PostgreSQL 큐 채택·미확인 작업으로 인한 전역 슬롯 정지 허용, 운영 수치·비용/점주별 quota·scheduler 실행 주체·쓰기 issuer·로그/TLS·Migration 적용/복구.
2. Image: #68 작업 ID·revision·attempt/최종 파일의 내부 Binding 변환, terminal/retry_safe/취소 확인 의미, 원본 동결·사진 registry, 산출물 실제 디코딩·현재 채널 검증.
3. LLM: #54 `/brief → Image → /post` 실제 Producer 구현·검수 보류 정책·보존 데이터·timeout. 현재 Producer는 주입 경계이고 실제 LLM 호출을 연결하지 않았다.
4. Frontend: 접수 상태와 실행 결과의 분리 표시, 부분 성공·취소 요청·이전 확정본 표시와 향후 조회/수정 HTTP 계약. HTTP 활성화 전 별도 변경 필요.
5. Backend/보안: 신규 schema·제한 계정 감사·저장 증빙 신뢰 경계·원본 인가 및 보관/삭제·이력 증가·운영 대조 담당자. confirmed는 게시/공개 승인이 아니다.

인수: 가상 Producer/Mock R2 + 실제 localhost PostgreSQL/TLS로 동시 claim·재시작·lease 만료·역순 결과·부분 성공·멱등 재시도·PUT 응답 유실·무결성·취소·권한 회수·기존 계정 격리를 검사한다. 실행 결과는 [Backend 안내](../../backend/docs/ad-execution-candidate.md)에 기록한다.
