# SNS 게시 영속 기록 권한 검토 후보

번호 정리: 기본 202612110005, 후속 202612110006을 사용한다. 기존 #78 공유 적용 번호를
보존하며 SQL 본문·해시는 바꾸지 않는다. 후속 SQL 첫 주석의 예전 선행 번호는 작성 당시
번호이며 현재 파일 적용 의존성은 110005 → 110006이다. 공유 DB 적용은 별도 절차다.

적용 원본은 [202612110005_sns_publication_candidate.sql](../migrations/202612110005_sns_publication_candidate.sql) 하나다. 이 문서는 별도 적용 SQL이 아니다. [Backend 동작과 LLM 후속 요청](../../backend/docs/sns-publication-candidate.md)을 함께 검토한다.

## 목적·적용 범위

외부 게시 전에 최종 계획과 한 번의 전송 의도를 커밋하고, 응답 유실 뒤 중복 전송을 차단한다. `main`의 기존 공개 조회·이미지 및 [광고 접수 Migration](../migrations/202612080001_owner_ad_jobs.sql) 이후 실행하는 후보이며, #69 스키마에는 의존하지 않는다. 기존 데이터 변환이나 테이블 삭제는 없다. 공유/운영 DB에는 적용하지 않았다.

| 객체 | 저장·보호 대상 |
|---|---|
| `sns_publish.approvals` | 인가된 서버의 승인 등록 후보. 계정/매장/작업/revision/attempt/이미지/입력 해시와 승인자·만료. 최초 회수 외 수정·삭제 금지 |
| `sns_publish.requests` | 원본/최종 순서·캡션·컨테이너를 포함한 불변 계획, 상태·전송 토큰·결과 ID |
| `sns_publish.items` | 원본 인덱스·최종 포함 순서 또는 제외 사유. 전체 승인 메타데이터 복합 FK |
| `sns_publish.events` | 트리거로만 추가하는 상태 이력. 변경·삭제 금지 |

캡션·내부 작업/승인 식별자는 비공개다. 토큰·API 키·서명 URL·이미지 바이너리·사업자번호는 이 스키마에 저장하지 않는다. 승인 완료를 생성 상태로 추론하지 않는다. 승인 등록 API와 검증된 원본 공급 절차는 아직 없으며 publisher 자신이 승인할 수 없다.

## 실행 역할과 RLS

- 신규 `quokka_sns_publisher_login`은 비밀번호 없는 초기 LOGIN이고, `quokka_sns_publisher`만 상속한다. 기본 트랜잭션은 읽기 전용이며 저장소의 제한된 트랜잭션에서만 쓰기를 연다. 별도 서버 풀과 검증된 TLS를 사용해야 한다. 풀/자격증명 설정은 이 PR에서 활성화하지 않는다.
- 두 역할 모두 superuser/BYPASSRLS/역할·DB 생성/복제/객체 소유 권한이 없다. 모든 새 테이블에 ENABLE/FORCE RLS를 적용하고 PUBLIC·anon·authenticated·service_role 접근을 회수한다.
- 시스템 worker는 새 테이블을 읽고 요청·항목만 삽입하며 요청의 상태/전송 토큰/결과 ID/차단 사유만 변경한다. 승인 삽입·회수, 계획 수정, 이력 삽입·수정, DELETE/TRUNCATE 권한이 없다.
- 기존 업무 테이블에는 새 역할만 대상으로 한 읽기 정책과 필요한 컬럼 SELECT를 추가한다. 매장·메뉴·영업·membership·광고 입력의 현재 값을 대조하기 위한 내부 권한이다. 기존 owner/public 역할의 grants와 정책은 바꾸지 않는다.
- 신규 시스템 정책의 `USING(true)`는 여러 매장의 게시·사후 대조를 수행하는 전용 시스템 주체에만 적용한다. owner/JWT 요청 풀로 사용하거나 DB 계정을 Frontend/LLM에 전달하지 않는다. 접수·전송 시 애플리케이션이 승인자 membership과 현재 데이터의 일치를 다시 검사한다. 회수 이후에도 결과 대조를 위해 과거 기록 조회는 유지한다.
- SQL 저장소는 매 트랜잭션에서 정확한 로그인/상속 역할, RLS, 객체 소유, 컬럼 권한, 제한 함수 권한을 점검한다. owner/service_role 풀이나 뜻하지 않은 추가 권한은 게시 전 실패한다. SQL·원격 응답·캡션을 예외 문자열에 넣지 않는다.

## SECURITY DEFINER 검토

`record_event`는 고정된 새 이력 테이블에만 INSERT하는 트리거다. 직접 EXECUTE 권한을 회수한다. `lock_sources(uuid[])`는 SELECT FOR SHARE를 위해 업무 데이터 UPDATE 권한을 worker에게 주는 대신 제공하는 제한된 잠금 기능이다.

- 소유자는 로컬 검증에서 `postgres`, `search_path=pg_catalog` 고정이며 객체를 스키마로 한정한다. 동적 SQL이나 외부 호출·반환 데이터는 없다.
- 실제 `session_user`가 정확히 publisher 로그인인지 검사한다. 입력은 중복/NULL 없는 승인 UUID 1~10개다. 승인에 결합된 매장·membership·작업·카테고리·영업·최대 10개 메뉴만 잠근다. 임의 테이블/SQL/행 식별자를 받지 않는다.
- 신규 승인 등록과 검사 사이에는 계정/작업 advisory lock, 회수·현재 입력 수정과 검사 사이에는 행 잠금을 사용한다. 커밋 후 네트워크를 시작하므로 외부 호출 시간 동안 업무 행을 잠그지 않는다. 기존 public 업무 테이블에 영구 트리거를 만들지 않는다.
- 함수는 시스템 전체 승인에서 최대 10개를 선택할 수 있는 권한이므로 내부 로그인 탈취 시 가용성 위험이 있다. 풀 크기·트랜잭션/statement/lock timeout 및 서비스 격리는 활성화 전 검토한다. 저장소는 DB 작업에 최대 10초의 전체 한도를 강제한다.
- 실제 Supabase 적용 역할의 소유자·BYPASSRLS 및 기존 FORCE RLS와의 조합은 환경별 추가 검토가 필요하다. 이 후보를 운영에서 바로 실행하는 안내로 사용하지 않는다.

## 무결성·복구·미결정

계정/컨테이너와 포함된 계정/작업/revision/attempt에 고유 제약을 둔다. 계획과 항목은 수정할 수 없고 `sending`을 `prepared`로 되돌리지 못한다. 불명 결과를 정리하기 위해 행을 지우거나 새로운 요청 ID로 재게시하지 않는다. `PUBLISHED` 조회만으로 외부 게시물 ID를 만들어내지 않는다.

Migration은 한 트랜잭션이며 충돌 시 기존 역할/객체를 덮어쓰지 않는다. 격리 DB에서 실패 주입으로 스키마와 역할의 롤백을 확인한다. 실제 게시 이후 역방향 DROP은 외부 게시를 되돌리지 못하므로 운영 복구·수동 대조·보관/삭제/백업 정책을 별도로 합의해야 한다. 자동 삭제/해제 작업은 추가하지 않는다.

관련 리뷰: Backend의 승인 등록·DB 권한/개인정보, LLM 담당자의 준비/실제 게시 분리와 캡션 대조, DevOps 담당자의 향후 제한 풀·TLS·DB 역할/배포 환경. 공통 ERD·SECURITY·shared 계약은 이번 변경에 포함하지 않으며 협의 후 별도 반영한다.

## #74 후속 Migration 검토

리뷰 후 보완: 결과 증빙과 requests.state/media_id는 같은 transaction으로 저장한다. 이전 버전에서 증빙만 남은 요청은 바인딩·payload fingerprint·단일 media_id를 확인해 복구하며 외부 재게시/조회나 증빙 수정 없이 기존 상태 전이만 사용한다. 새 DB 권한/DDL은 필요하지 않다. preparations.ended_at은 DB 기록 시각이고 LLM의 실제 종료 시각 증빙으로 해석하지 않는다.

`202612110006_sns_publication_followup.sql`은 기존 candidate 뒤에 적용하는 새 후보이며 아직 공유 DB에 적용하지 않았다. 기존 요청 상태는 유지하고 results의 이번 호출 결과 증빙으로 not_sent/rejected를 구분한다. 공통 상태명이나 Meta code/subcode 목록을 확정하지 않는다.

- 신규 results/preparations/preparation_observations만 publisher 전용 SELECT·필수 INSERT/UPDATE 컬럼을 허용한다. 기존 public 테이블 권한과 기존 원본 잠금 함수를 넓히지 않는다. 매 트랜잭션 exact grant 감사에 신규 테이블을 포함한다.
- 결과 INSERT는 실제 요청의 token·계정·컨테이너·계획 해시를 검사한다. 결과/관측은 수정·삭제할 수 없다. prepared/blocked 요청에 전송 결과를 연결할 수 없다.
- 준비 입력/시한/token은 불변이다. 처음에는 running만 등록하고, 끝난 retryable attempt 1에서만 같은 입력의 attempt 2를 허용한다. 입력 교체·기존 lease 갱신·unknown 회수·세 번째 시도는 거부한다. 관측은 request/attempt/token 복합 FK로 묶는다.
- 모든 새 테이블 ENABLE/FORCE RLS, 시스템 publisher만 접근한다. owner/anon/authenticated/service_role에는 schema/table 접근을 주지 않는다. 보안 목적의 긴급 URL 폐기나 서명 권한은 추가하지 않는다.
- 새 image_rejected 전용 CHECK는 기존의 원인 불명 사진 제외 이력이 있으면 적용을 중단한다. 기존 행을 자동 수정·삭제하거나 성공으로 재분류하지 않는다. 적용 전 별도 검토 대상이다.
- 실패 시 전체 Migration을 rollback한다. 데이터가 저장된 뒤 DROP을 자동 복구 절차로 사용하지 않는다. Backend/LLM/Infra 리뷰와 적용 환경·TLS·Secret 확인 후 별도 승인으로 적용한다.
