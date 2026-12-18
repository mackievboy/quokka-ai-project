# SNS 준비 호출 ID 영속 예약

2026-12-14 Backend 내부 후보. #74의 attempt별 별도 `prepare_call_id`, #73의 외부 호출 전
영속 기록 및 #76의 요청/응답 ID 대조 협의 중 아직 없던 예약 저장소를 구현했다.
외부 요청·응답 필드와 공통 상태는 변경하지 않는다. 실제 SNS 활성화·공유 DB 적용은 아니다.

## 예약과 소비

`PreparationRepository.reserve_call(lease)`는 기존 전용 publisher transaction에서 다음을 확인한다.

- 저장된 request/attempt/token·입력 해시·세 deadline과 전달된 lease가 일치한다.
- 최신 running attempt이며 새 요청 시작 마감(deadline - 설정된 margin) 이전이다.
- ID가 없으면 UUID를 예약한다. 기존 ID는 같은 running attempt에 그대로 반환한다.
- fencing token을 wire ID로 사용하지 않는다. COMMIT 종료를 확인한 뒤에만 ID를 반환한다.

`SNSHTTPAdapter(..., reserve_prepare_call=preparations.reserve_call)`로 연결한다.
어댑터는 예약 후 `prepare_source(lease, url_expires_at=...)`를 호출하고 소유한 JSON 사본에만
ID를 붙인다. source가 이미 ID를 넣었다면 예약값과 다를 때 HTTP 전에 거절한다.
예약/COMMIT 확인 실패 시 source·HTTP를 호출하지 않는다. 기존 외부 예약 공급자를 사용하는
경로도 유지하지만 새 준비 성공 evidence를 DB에 저장하려면 동일한 예약 행이 있어야 한다.

`finish()`는 evidence의 call ID가 DB의 같은 attempt/token/input_hash 예약과 같은지 먼저
확인한다. 불일치이면 observation INSERT와 상태 전이를 모두 막는다. evidence 없는 과거 내부
reply의 JSON/해시 형식은 유지한다. 늦은 올바른 관측 보존과 재시도 제한도 기존 규칙을 따른다.

**ID 예약은 전송권이 아니다.** 같은 ID를 다시 조회했다고 같은 prepare 요청을 다시 보내지 않는다.
기존 begin/recheck/승인·URL 검사와 동시 실행 제어를 유지한다. running/unknown·lease 만료는
새 attempt의 근거가 아니다. 이전 종료·재시도 원인·현재 인가를 확인한 후속 1회만 새 attempt와
새 token/ID를 쓴다. 응답 유실이나 COMMIT 응답 유실을 자동 재호출로 해결하지 않는다.

## DB 변경·보안·전환

- 신규 후보 `supabase/migrations/202612140001_sns_prepare_calls.sql`은 SNS 110005/110006 뒤에
  적용한다. 번호는 다른 미병합 작업과 공유 적용 전 다시 대조할 로컬 후보다. 기존 SQL은 수정하지 않았다.
- `sns_publish.preparation_calls`는 request/attempt당 한 행, token·call ID 각각 UNIQUE,
  준비 attempt FK 및 입력 해시 binding을 가진다. INSERT trigger는 현재 running attempt와
  DB deadline을 검증한다. Python은 더 이른 새 요청 마감을 확인한다.
- FORCE RLS와 전용 publisher만의 SELECT/지정 컬럼 INSERT를 사용한다. UPDATE/DELETE,
  일반 점주·공개·anon/authenticated/service_role 접근과 trigger 직접 실행 권한은 주지 않는다.
- 게시글·서명 URL·인증정보·사진은 저장하지 않는다. 보관/삭제 기간을 새로 정하지 않는다.
- 기존 preparations/observations/계획 해시와 데이터는 변경하거나 backfill하지 않는다.
  이전 evidence를 임의 ID로 채우지 않는다. 아직 예약이 없는 기존 종료 attempt는 자동 재개하지 않는다.
- publisher 권한 감사에 신규 테이블의 정확한 권한을 추가했다. **구 publisher는 새 grants를,
  새 publisher는 아직 테이블이 없는 DB를 거부한다.** 실제 적용은 신규 접수 중단·진행/불명 작업
  대조·SQL/호환 binary 전환을 조율해야 한다. 이번에는 적용·중단·배포를 수행하지 않았다.
- SQL은 transaction 단위다. 적용 실패는 rollback한다. 적용 후에는 기존 binary만 되돌리는
  방식으로 복구하지 않는다. ID 기록을 삭제해 되돌리거나 기존 호출을 다시 보내지 않는다.

관련 리뷰: Backend/보안(불변 기록·COMMIT 경계·인가), LLM(ID echo 의미 유지),
Infra(제한 LOGIN·SQL/binary 전환). 공통 계약/ERD/SECURITY나 다른 pipeline은 변경하지 않았다.
전체 서비스 전환에 필요한 공동 문서·공유 환경 작업은 별도 협의 범위다.

## 검증

Python 3.12에서 기존 `backend/scripts/check.py`와
`backend/scripts/test_sns_publication_postgres.py --bin-dir <기존 PostgreSQL bin>`를 사용한다.
DB 하네스는 새 localhost 전용 TLS DB와 합성 데이터만 사용하고 종료 시 서버를 정리한다.

- 단위: 별도 ID·기존 ID·lease 변조·terminal/unknown/구 attempt·정각 마감·COMMIT 실패,
  예약 후 전송 사본 바인딩과 source 충돌/실패 시 HTTP 0건, 토큰 공급 timeout/취소.
- 실제 제한 LOGIN: Migration 오류 rollback, 동시 예약 한 행, pool 재시작 후 같은 ID,
  COMMIT 전 오류 rollback/COMMIT 응답 유실 후 같은 행 복원, 잘못된 evidence ID 차단,
  후속 attempt의 새 ID, 불변 기록·타 역할 차단 및 기존 SNS/점주/공개 회귀.

실제 LLM/Meta/R2, 공유 DB, 서비스 활성화, commit/push/merge는 검증 범위에 포함하지 않는다.
