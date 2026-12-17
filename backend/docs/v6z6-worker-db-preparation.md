# v6z6 워커·DB 연결 준비

2026-12-16. 기반은 #104 `1bdeaf6097073a3d7f265980afdacf2c1a139ddb`이다.
루트 `backend` 브랜치와 기존 로컬 변경을 유지하고, 별도
`feat/backend-v6z6-worker-db` 작업 트리에서 Backend·Supabase 후보만 준비했다.
RC2 이미지·실제 작업·공유 DB·인증 창·접수 상태는 변경하지 않았다.

## 구현한 경로

- `LLMAdStages.from_official_wheel()`로 공식 `quokka-llm-contracts==0.1.0`의
  `validate_request`, `validate_response`, `post_limits`를 연결한다.
  wheel SHA-256은 `6f0f6c3caf5ab0c8bf84cbf450d23dfc719a2c215c66c01440af98d28e821449`이다.
  이전 로컬 #84 후속 코드를 복사해 보존했으며 원본 작업 사본은 수정하지 않았다.
- `V6ExecutionRepository`는 기존 접수·입력 스냅샷·revision·lease·단계·채널 저장소를 재사용한다.
  새 큐나 외부 상태 계약을 만들지 않는다.
- 신규 v6z6 작업의 불변 `prepared_input`에 Backend 전용 `_backend_llm_format: v6z6`와
  `request`를 저장한다. 이 표시는 LLM·Image wire나 점주 API에 전달하지 않는다.
  기존 작업에는 표시를 추가하지 않고 레거시 형식을 유지한다.
- 동일 서버 코드의 레거시/v6z6 저장소는 claim·만료 정리·재대조·lease 갱신을 버전별로 제한한다.
  전역 실행 용량은 기존 control을 함께 사용하며 결과 불명 작업도 용량을 점유한다.
- 단건 시험은 등록된 전체 `RevisionBinding`을 `target_binding`에 지정한다.
  현재 이 제한은 최초 Backend revision 1을 지원하며, 다른 v6z6 작업으로 대체 실행하지 않는다.
- `V6StageResult`는 현재 `operation_id`와 `LLMAdResult`를 연결한다. 저장 전 같은 revision·입력
  지문·SNS attempt/dispatch·artifact SHA와 검수 판단을 확인한다.
- Brief/Post 전체 JSON 값은 기존 `workflows.brief_response`·`post_response`에 저장한다.
  객체 `meta`·배열 `meta[]`·원래 issues·추가 provenance를 제거하거나 레거시 content로 감싸지 않는다.
  별도 `response_body`에는 어댑터가 소유한 JSON bytes를 보존해 JSONB 키 순서·숫자 표기의
  정규화와 무관하게 같은 결과를 복원한다. HTTP 원문을 어댑터에서 JSON으로 정리하기 전의
  공백·인코딩까지 보존한다고 주장하지 않는다.
- 새 `llm_stage_results`에는 패키지 버전, 입력·요청·응답 지문, revision/채널 바인딩,
  검수 warnings/holds/필수 검사 결과를 append-only로 저장한다.
  응답·판단 저장과 workflow 전환은 같은 트랜잭션이다.
- 저장된 Brief를 DB에서 재구성해 Image 연결과 Post에 전달한다. 메모리에 남은 결과가 없어도
  같은 입력을 재사용하며, 손상된 지문·판단·바인딩은 거절한다.
- 정상 경고는 원문과 함께 보존한다. Brief 보류, Post 필수 검사 실패는 확정을 막는다.
  `issues=[]`여도 필수 검사 실패는 저장·보류한다.
- 응답 유실은 기존 worker의 `unknown` 경로를 사용한다. 자동 LLM 재호출이나 임의 lease 초기화를
  추가하지 않았다. COMMIT 후 연결 반환 실패의 구조적 문제도 별도 검증 대상이다.
- 기존 결과 reader는 최상위 `post`를 `instagram_caption`으로, `short_post`를 별도로 투영한다.
  외부 DTO·Frontend·공통 계약 파일을 바꾸지 않았다. 문구·이미지 저장 조건을 통과해야
  `confirmed_revision`이 연결되며, 보류·불명 결과는 미확정으로 남는다.

## 워커 조립 경계

`assemble_worker(repository, llm, resolve, image, storage)`는 기존 `ExecutionWorker`에
v6z6 producer를 연결한다. import·조립 시 DB 연결·설정 읽기·서비스 활성화는 하지 않는다.
기본 FastAPI 앱과 기존 RC2 factory에는 연결하지 않았다.

`resolve(binding, purpose='generate', remaining=...)`는 승인된 원본과 현재 권한을 확인한
`PreparedExecution`을 반환해야 한다. producer는 원본·스냅샷 지문·소속·길이와
스냅샷의 `prepare_input()` 결과가 lease의 동결 요청과 같은지 확인한다.
실제 현재 영업정보가 바뀌었다면 resolver/승인 경계에서 진행을 막아야 하며,
이 producer가 운영 DB의 새 메뉴·영업 회차를 자동 승인하거나 선택하지 않는다.

동결 요청의 기본 투영은 다음과 같다.

| 스냅샷 원천 | LLM 요청 |
|---|---|
| 매장명·카테고리명·선택 메뉴명/가격 | `store.name`, `store.category`, `store.menus` |
| 광고 메뉴 ID에 해당하는 메뉴명/가격 | `today.featured` |
| 영업 회차 장소·시작·종료 | `today.place`, `today.start_at`, `today.end_at` |
| 동결 mood·promotion | `today.mood`, `today.promotion` |

Image의 `job.business`도 이 동결 요청의 장소·시간·메뉴/가격·프로모션과 같아야 한다.
Image가 소유하는 구체 wire 필드·검증을 Backend에서 새로 정의하지 않는다.
선택적인 `store.intro`를 위해 기존 공통 스냅샷에 필드를 임의 추가하지 않았다.

`V6ImageBridge`는 승인된 Image 어댑터를 주입하는 Backend 내부 경계다.

- `submit/lookup(lease, full_saved_brief, remaining)`은 실제 v6z6 작업자·pin·원본·단건 승인과
  `job.business`/동결 today의 일치를 검증해야 한다. 레거시 RC2 `design_brief`로 변환하지 않는다.
- `lookup_channel`, `retry_channel`, `fetch`는 같은 Image ID·dispatch·attempt와 승인 영수증을 사용한다.
- `sns_image(...)`는 실제 엔진 문구와 해당 바이트의 `SNSPostImage`를 반환해야 한다.
- LLM 어댑터의 `verify_image`에는 Image가 인계한 실제 검증기의 strict 동기 callback을 연결해야 한다.
- `generation_ready=False`가 기본이며, 준비되지 않은 bridge로 워커를 조립하면 거절한다.
  단순히 이 값을 True로 바꾸는 것은 작업자·서비스 인증·실행 승인의 대체가 아니다.

현재 Image #84 인계는 `x051-v6z6-worker-rc1` 오프라인 검증 후보이며 실제 신규 생성 승인이 아니다.
이번 변경에는 실제 HTTP bridge/factory와 새 배포 이미지를 포함하지 않는다.
이후 연결에 공통 계약 또는 다른 pipeline 수정이 필요하면 사용자에게 보고하고 멈춘다.

## Migration·전환·권한

후보: `202612160001_v6z6_llm_stage_results_candidate.sql`.
공유 적용 전 다른 PR의 번호 예약·실제 적용 이력과 순서를 대조해야 한다.

- 실행·revision·hold reason Migration 이후 적용하는 추가 테이블이다. 기존 Migration은 수정하지 않는다.
- RLS와 FORCE RLS, executor의 여섯 컬럼 SELECT·INSERT만 허용한다. UPDATE·DELETE 권한은 없다.
  관리자 실수도 append-only trigger로 막는다. 점주·결과 reader·anon·authenticated에는 원문 접근을 주지 않는다.
- v6z6 enqueue는 저장 테이블이 없으면 실행 작업을 삽입하기 전에 거절한다.
- 레거시-only 구 binary는 새 executor 컬럼 권한을 예상하지 않아 감사에서 차단될 수 있다.
  **실제 RC2 시험 중에는 적용하지 않는다.** 구 worker 종료·새 버전 감사/필터 코드 확인·Migration 적용·
  v6z6 별도 factory 활성화 순서를 Backend·Infra 검토로 정한다.
- 이번 준비에서는 새 localhost TLS 테스트 DB에만 적용했다. 공유 DB 적용은 하지 않았다.
- 적용 트랜잭션 실패 시 새 테이블과 권한이 함께 롤백되는 것을 검증했다.
  결과가 이미 생겼다면 테이블을 삭제하거나 구 binary로 강제 복귀하지 않는다.
  v6z6 실행을 중단하고 읽기·지문·저장 증빙을 보존한 채 복구 경로를 검토한다.

실제 배포 설정에는 `/brief` 90초·`/post` 200초 상한을 고려한 lease·전체 예산·HTTP·인증 창이 필요하다.
어댑터는 남은 예산·HTTP 제한·단계 상한의 최솟값을 사용하며 이 문서가 새 SLA를 확정하지 않는다.
DB 시간 제한과 로그의 운영 조립도 배포 후보에서 명시적으로 대조해야 한다.

## 검증

- Python 3.12.10 전체 Backend 608개, ComfyUI Mock 7개, `pip check` 통과.
- 공식 wheel SHA-256과 검증용 설치 11개 파일의 바이트를 대조했다.
  공식 wheel 벡터 85건을 포함한 LLM 회귀가 전체 실행에서 skip 없이 통과했다.
- `regex==2024.11.6`은 이번 작업의 ignored 검증 폴더에만 준비했다. RC2·공용 Python 환경을 바꾸지 않았다.
- 실제 새 localhost TLS PostgreSQL에서 기존 실행 회귀, 기존 RC2 pin 카탈로그와의 추가 Migration,
  두 버전 작업 분리, 지정 단건 claim, 저장 실패 전체 롤백·중복 완료 차단,
  coordinator 재구성 후 Brief 재조회, 두 채널 저장·결과 확정·제한 결과 reader DTO/RLS를 통과했다.
- Brief issues 보류, 경고 보존, Post 필수 검사 실패와 저장 SNS 보존,
  Post 응답 유실의 DB unknown·재호출 차단, 원문 테이블의 append-only·점주 비노출을 통과했다.
  JSONB가 큰 지수형 숫자 표기를 정리해도 저장된 응답 bytes와 지문으로 같은 결과를 복원했다.
- DB 통합에서 LLM 응답·Image 어댑터/검증·R2는 Mock이다. 공식 wheel은 별도 회귀에서 검증했다.
  실제 v6z6 생성·Image decoder 조립·R2 쓰기·Frontend 표시 완료로 확대하지 않는다.

일반 회귀: `python -B backend/scripts/check.py`.
공식 wheel을 설치하지 않은 환경에서는 선택 패키지 회귀가 skip되므로 해당 수치를 구분한다.
고정 wheel과 그 명시 의존성을 준비한 환경에서 검증한다.

격리 DB: `python -B backend/scripts/test_llm_ad_execution_postgres.py --bin-dir <PostgreSQL-bin>`.
이 스크립트는 `.env`를 읽지 않고 공유 Supabase에 접속하지 않는다.
테스트 종료 시 임시 PostgreSQL을 중지한다.

## 실제 실험 전에 남은 것

1. 승인된 Image v6z6 bridge·실제 decoder와 원본/현재 영업정보 resolver 조립.
2. 별도 서비스 origin·pin·매장 scope·접수 담당·시험 작업 ID·전체 입력 지문 확정.
3. 배포 factory의 공식 wheel·Image 검증기 설치, 제한 DB·R2·서비스 인증·예산 검증.
4. RC2 종료와 분리한 Migration/worker 전환 및 공동 preflight 승인.
5. 신규 Brief → 실제 Image → Post → DB/R2 → 점주 조회의 단건 시험.
