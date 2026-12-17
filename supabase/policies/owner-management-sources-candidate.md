# 점주 관리·원본 자산 후보

`202612170002_owner_management_sources_candidate.sql`은 검토 후보이며 공유 DB에
적용하지 않았다. 기존 public-read → thumbnail → owner-admission 테이블을 전제로
하며, #113의 `early_end_at` grant와는 별도다. 번호는 동시 작업과 적용 전 대조한다.

## 계정과 적용 경계

- `quokka_owner_management_login`: 기존 `quokka_owner_api` 읽기/광고 접수와 신규
  `quokka_owner_management`의 제한 컬럼 쓰기를 상속. NOBYPASSRLS, 기본 읽기 전용,
  실제 쓰기 트랜잭션에서만 READ WRITE. 매 요청 JWT actor를 transaction-local로 설정.
- `quokka_owner_source_reader`: 워커 원본 조회 전용, 별도 비밀번호·풀, 쓰기 권한 없음.
  `JobSourceReader.resolve_job_source(store_id, job_id)`로 완료·미폐기 원본과 고정한
  점주 입력을 조회. 현재 작업 생성자의 매장 권한이 회수되면 조회가 차단된다.
- 기존 owner/worker/public/image 계정의 grant·역할 상속은 변경하지 않는다.
  기존 계정 exact privilege 감사가 새 테이블·컬럼 이후에도 통과하는지 검사한다.
- 서비스 계정 비밀번호, CA, 실제 JWT, R2 자격증명은 SQL/Git/로그에 넣지 않는다.
  신규 계정의 자격증명·전용 연결은 Infra 검토와 공급이 필요하다.

## 자산·입력 보존

- `owner_source_assets`: JPEG 메타데이터·서버 SHA-256·불변 객체 키·미완료 예약.
  `stored_at` 전에는 pending, R2 인증 GET 확인 이후에만 completed.
  DB는 R2 GET 자체를 증명할 수 없다. 완료 전이는 신뢰된 Backend 저장 서비스 책임이다.
- 키 후보: `stores/<store_uuid>/sources/<asset_uuid>.jpg`. Infra의 신규 업로드용
  발급기에서 이 단일 키의 PutObject/GetObject 범위를 지원해야 한다. 임의 버킷/키,
  상위 R2 secret은 점주 요청에서 받지 않는다. 워커에는 원본 GET만 공급한다.
- 동일 store/actor/idempotency key는 같은 자산을 가리킨다. 다른 JPEG면 409,
  동일 미완료 JPEG는 기존 키로 상태 대조 후 복구. 만료 예약을 연장하거나 폐기된
  원본을 부활시키지 않는다. 완료 원본은 예약 만료 이후에도 기존 보존 정책을 따른다.
- R2 HTTP 중 DB 트랜잭션을 유지하지 않는다. R2 성공 후 권한 회수/DB 실패가 있으면
  DB는 미완료로 남는다. 같은 키 재시도로 원격 객체를 확인하며 덮어쓰지 않는다.
- `owner_ad_job_sources`: 광고 접수와 같은 DB 트랜잭션에서 원본과 연결. store 복합 FK,
  완료/미폐기 RLS 조건, append-only 보호. stores.description과 선택 메뉴 description도
  별도 불변 필드에 보존하며 기존 schema_version=1 snapshot·SHA 계산을 변경하지 않는다.
- 이 저장값은 점주 입력 원문이다. 자동 Image intake/permit 또는 비용 승인으로 해석하지
  않는다. LLM 입력 구성·공식 검증은 자동 워커의 후속 연결 대상이다.

## 화면 필드

- `menus.description` 최대 200, `menus.is_featured`, `menus.image_asset_id` 추가.
  동일 매장 완료 원본만 사진으로 연결. 매장당 삭제되지 않은 기본 대표 메뉴는 최대 1개.
- `stores.photo_asset_id`는 점주 관리 사진 원본이다. 기존 공개 `thumbnail_asset_id`와
  구분하며 이 계정으로 공개 thumbnail 또는 is_public_eligible를 쓰지 않는다.
- 광고별 `featured_menu_id`는 그대로 유지. 기본 대표 메뉴 변경으로 과거 광고를 바꾸지 않는다.
- 카테고리/지역 활성 확인, UTC 날짜·자정 통과, 좌표 쌍, 원자 수정과 요청 receipt를
  Backend 서비스에서 검증. DB CHECK/FK/RLS/unique도 우회된 직접 SQL을 제한한다.
- is_public은 공개 의도이고 is_public_eligible는 시스템 판정이다. 저장 요청만으로
  비공개 매장을 공개 적격으로 승격하거나 사업주 권한을 부여하지 않는다.

## 미완료·고아 객체 정리 기준

1. 예약 만료 시간은 실행 설정으로 명시하며 임의 기본값으로 공유 환경에 적용하지 않는다.
2. 만료된 pending이며 메뉴·매장 사진·광고 바인딩에서 참조되지 않은 항목만 정리 후보다.
3. 정리 작업은 DB에서 후보 키를 확정하고 동일 키 인증 GET으로 원격 상태를 대조한다.
   버킷 전체 탐색이나 사용자가 제공한 키로 정리하지 않는다.
4. 완료 자산, 참조 중인 자산, 처리 여부가 불명확한 항목은 자동 삭제하지 않는다.
5. R2 삭제는 Put/Get와 다른 별도 DeleteObject 권한·운영 승인·감사 기록이 필요하다.
   현재 구현은 삭제를 수행하지 않는다. DB 메타데이터·지문·멱등 receipt·폐기 이력은 보존한다.
6. 폐기 또는 만료 후 새 업로드는 새 멱등 키·자산 ID·객체 키로 등록한다.

## 검증·전환

`202612170003_source_reader_job_scope.sql`을 002 이후 적용한다. source-reader는
`SourceReaderDatabase.transaction(store_id=...,job_id=...)`에서 검증한 UUID를
트랜잭션 로컬 `quokka.source_store_id`·`quokka.source_job_id`에 설정한다.
보조 테이블의 전체 행 허용을 제거하고 해당 매장·작업·작업 생성자만 조회한다.
사용하지 않는 binding `created_by`·`created_at` 컬럼 권한도 회수한다.
문맥이 없으면 0행이며 풀 반환 후 문맥은 사라진다. 이 문맥은 내부 reader의 조회 범위이고
점주 인증을 대체하지 않는다. 자격증명 보유자는 다른 문맥을 설정할 수 있으므로
클라이언트에 공급하지 않는다. 원본은 완료·미폐기·유효한 현재 권한 조건을 계속 검증한다.

source-reader 소비 코드와 003 정책은 함께 전환해야 한다. 구 워커가 인자 없는
`transaction()`을 직접 사용한다면 매장·작업 인자를 전달하도록 수정한 뒤 전환한다.
구 reader는 새 정책에서 문맥이 없어 거절되므로 실행을 닫고 복구를 조율한다.
복구를 위해 정책을 전체 허용으로 되돌리거나 원본 데이터를 삭제하지 않는다.

새 localhost TLS PostgreSQL의 실제 제한 LOGIN에서 Migration 실패 전체 롤백,
RLS/과도한 grant 거절, 타 매장/미완료 사진 차단, 대표 메뉴 unique, 원본 변조/부활
차단, 같은 키 복구, 광고/원본 원자 연결, 고정한 점주 입력과 권한 회수 차단을 검증한다.
R2는 모의 저장소·MockTransport 검증이며 실제 공유 R2 실행 결과와 구분한다.

공유 적용 전에 Backend·Infra가 SQL/권한을 검토하고 Frontend가 필드 구조를 대조한다.
후속 runtime은 `app.owner_management_dev:create_app --factory`이며 신규 관리 계정이
필요하다. 저장소 provider 미공급 상태에서는 관리 경로만 가능하고 업로드는 503이다.
기존 owner runtime으로 되돌려도 기존 계정 권한은 유지된다. 추가 테이블·완료 자산을
삭제하거나 이미 생성된 데이터가 없어지는 역 Migration을 실행하지 않는다.
