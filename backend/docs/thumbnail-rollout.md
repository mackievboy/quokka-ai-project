# PR #52 개발 환경 적용·복구와 JPEG 검증 절차

이 문서는 Backend/Supabase의 로컬 준비·검증 및 Infra 인계 절차다. 공유 DB 적용·VM 배포·R2 업로드를 실행했다는 기록이 아니다. API·RLS·공개 계약을 새로 정하지 않으며 [기존 중계 안내](thumbnail-relay.md)와 #52 구현을 따른다. 검토 대상은 Backend/DB jins091125, Infra seolwoom, URL 활성화는 Frontend mackievboy다.

## 1. 실행 위치와 준비물

개발은 로컬에서 계속한다. 아래 격리 검증을 마친 커밋과 결과를 Infra에 전달하고, Infra가 공유 VM에서 합의한 버전을 실행한다. 다른 팀원이 공유 개발 API를 사용 중이라면 재기동 전에 알린다. 상시 운영 서비스의 점검창이나 트래픽 통제 절차를 전제하지 않는다.

| 위치 | 수행 작업 |
|---|---|
| 로컬 PC | 기존 PostgreSQL 바이너리로 임시 localhost TLS DB 생성, 적용 실패 rollback·앱 실패·복구·재전환·fixture 검증 |
| 지정 개발 Supabase | 승인된 관리 연결로 Migration·수동 권한 복구·가상 fixture 처리 |
| 공유 VM Backend | 두 제한 LOGIN의 TLS 연결, 새 factory 기동, 기존 발급기·실제 R2 GET 검증 |
| Gateway 외부 요청 | 상태·본문·no-store·조건부 요청·캐시 우회 검증 |

실행 전 기록할 항목은 PR의 실제 HEAD SHA, 원래 배포 이미지 digest/커밋·factory·설정 복원 방법, 대상 개발 프로젝트 식별, 기존 Schema/역할/GRANT 스냅샷, 백업·복구 가능 여부, 적용 SQL SHA-256이다. 실제 비밀번호·DSN·Bearer·서명 URL은 기록하거나 공유하지 않는다. 현재 루트 `backend` 작업 디렉터리와 #52 작업 트리를 혼동하지 않는다.

필요한 연결은 관리 연결, 공개 JSON `quokka_public_reader`, 별도 이미지 `quokka_public_image_reader` 세 가지다. 관리 연결을 앱에 공급하거나 조회 계정에 쓰기 권한을 추가하지 않는다. 이미지 LOGIN은 Migration에서 비밀번호가 NULL이므로 Infra가 안전한 비밀 공급 경로에서 별도 설정한다.

## 2. Migration 적용과 새 앱 확인

1. 실제 개발 대상과 권한 스냅샷을 확인한다. 기존 Migration `202612020001_public_read_candidate.sql` 적용 상태를 확인하되 재적용하지 않는다. 새 역할/테이블/컬럼이 이미 있다면 자동 채택하거나 재실행하지 않고 적용 이력을 먼저 확인한다.
2. 기존 개발 앱의 재기동 영향을 알리고, 앱 자동 재기동이 이전 버전을 다시 띄우지 않도록 Infra가 실행 대상을 확인한다. Migration 뒤에는 실행 중인 기존 앱도 요청별 권한 감사에서 503이 될 수 있다.
3. 승인된 관리 세션에서 `supabase/migrations/202612070001_thumbnail_relay.sql`을 한 번 적용한다. 한 transaction이며 오류가 나면 `ROLLBACK` 후 객체·역할·기존 권한이 그대로인지 확인한다. 결과가 유실되면 재실행 전에 실제 상태를 조회한다.
4. 새 코드와 두 조회 계정의 TLS·cursor 설정, 기존 R2 발급기 CA/Bearer, 고정 R2 endpoint/bucket을 공급한다. `THUMBNAIL_URLS_ENABLED=false`로 시작한다. **false는 URL 투영만 끈다. 이미지 DB/발급기 초기화나 이미지 GET 자체를 끄지 않는다.**
5. 새 factory의 startup 감사가 성공한 뒤 `/health`뿐 아니라 `/stores`, 기존 공개 매장 상세·메뉴의 200·no-store·기존 데이터 의미를 확인한다. 기존 비공개 상세/메뉴 404도 확인한다. 목록·상세 `thumbnail_url`은 null이어야 한다.
6. Infra가 Gateway 경로·모든 성공/오류/조건부 요청의 캐시 우회를 확인한다. 아래 fixture의 직접 이미지 GET은 URL 플래그 false에서도 검증할 수 있다. Frontend의 HTTPS URL/null/실패 대체 표시 확인 후에만 origin과 함께 URL 반환을 켜고 앱을 재기동한다.

VM에서는 Infra의 기존 안전한 로깅 설정을 유지한다. 아래 factory 인자만 실행 대상에 맞춘다. 이 작업은 Docker/Compose/Gateway 설정을 작성하거나 변경하지 않는다.

```text
python -m uvicorn app.thumbnail_dev:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000 --no-access-log
```

이전 `check_public_read_db.py`와 `public_read_dev`는 Migration 이후 추가 컬럼 권한을 거부한다. 이를 통과시키려고 기존 감사·RLS·권한 제한을 완화하지 않는다.

## 3. 새 앱 기동 실패 후 기존 공개 조회 복구

Migration 자체가 rollback됐으면 원래 권한을 확인하고 기존 앱을 재기동한다. Migration이 COMMIT된 후 새 앱이 실패했다면 다음 순서를 따른다.

1. Infra가 실패한 `thumbnail_dev`를 중지하고 자동 재시작을 멈춘다. URL 플래그만 끄고 기동 복구가 된 것으로 판단하지 않는다.
2. 원래 ACL과 #52 이외의 권한 변경 유무를 확인한다. 아래 수동 SQL은 #52가 `quokka_public_read`에 추가한 `stores.thumbnail_asset_id`, `image_assets.id/store_id` SELECT만 회수한다. 권한 구성이 다르면 이 파일을 무조건 적용하지 않는다.
3. 승인된 개발 관리 세션에서 `quokka.allow_thumbnail_maintenance='development-only'`를 설정하고 [복구 SQL](../../supabase/migrations/manual/thumbnail_public_read_fallback.sql)을 실행한다.
4. 기존 JSON LOGIN으로 실제 TLS 접속해 기존 `audit_public_reader()` 통과를 확인한다. 기존 read-only 점검 CLI를 쓸 경우 프로세스의 `DATABASE_URL`이 해당 제한 LOGIN인지 먼저 확인한다. `--verify-fixtures`는 원래 seed 전체가 그대로 있을 때만 사용한다.
5. 기록해 둔 이전 이미지·설정의 `app.public_read_dev:create_app`을 기동한다. 목록·상세·메뉴, 비공개 부모 404, null·가격 0과 cursor 이어보기를 확인하고 Gateway가 이전 앱을 가리키는지 확인한다. 이미지 경로는 이전 앱에 없으며, Gateway가 과거 JPEG를 캐시해서 반환하면 안 된다.

자산·현재 참조·철회 시각·RLS·FK·새 역할은 삭제하지 않는다. 이 절차는 **기존 JSON 앱의 호환 권한 복구**이며 Schema 전체를 되돌리거나 이미지 reader 자체를 폐기하는 절차가 아니다. 이미지 접근 차단은 Infra가 새 앱 중지와 Gateway 대상으로 확인한다.

재전환은 원인 해결 → 기존 앱 중지 → 같은 개발 세션 승인 후 [권한 재전환 SQL](../../supabase/migrations/manual/thumbnail_public_read_resume.sql) → 새 factory startup 감사 → JSON/이미지 재검증 순서다. **원래 CREATE ROLE/TABLE Migration을 다시 실행하지 않는다.**

두 SQL은 자동 Migration 목록에 포함하지 않는 수동 작업이다. `migrations/`를 재귀 순회해 일괄 실행하지 않는다. 세션 설정은 대상 프로젝트 확인이나 실행 승인을 대신하지 않는다. 준비된 비밀 관리 서비스 설정이 있는 환경에서만 다음 명령을 사용한다. 아래 서비스 이름은 예시이며 자격증명이 아니다.

```text
psql "service=quokka-dev-maintenance" -X -v ON_ERROR_STOP=1 -c "SET quokka.allow_thumbnail_maintenance='development-only'" -f supabase/migrations/manual/thumbnail_public_read_fallback.sql
# 원인 해결 후 별도 선택 실행:
psql "service=quokka-dev-maintenance" -X -v ON_ERROR_STOP=1 -c "SET quokka.allow_thumbnail_maintenance='development-only'" -f supabase/migrations/manual/thumbnail_public_read_resume.sql
```

## 4. 가상 매장 한 곳·실제 JPEG 한 장

| 항목 | 검증 fixture |
|---|---|
| 파일 | [thumbnail-relay.jpg](../tests/fixtures/thumbnail-relay.jpg), 개인정보·EXIF 없는 단색 JPEG |
| 크기 | 512×512, 4,726 bytes |
| SHA-256 | `dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1` |
| 매장 UUID | `00000000-0000-4000-8000-000000005201` |
| 자산 UUID | `00000000-0000-4000-8000-000000005281` |
| object key | `stores/00000000-0000-4000-8000-000000005201/thumbnails/00000000-0000-4000-8000-000000005281.jpg` |
| 매장명 / 기존 분류 | `가상 썸네일 검증 매장 #52` / `fixture-food` |

이 고정 UUID가 비어 있는지 먼저 확인한다. 충돌하면 기존 데이터를 수정하지 말고 별도 fixture 버전을 준비한다. 분류가 없으면 전체 seed를 재적용하거나 운영 분류를 추측하지 않는다. 이번 fixture는 점주/Auth·국세청 정보나 메뉴·회차를 만들지 않는다. 메뉴는 빈 목록, 영업 정보는 없음이 정상이다.

### 등록

1. Infra/승인된 업로드 수행자가 위 **새 key**에 JPEG를 `Content-Type: image/jpeg`로 저장한다. 기존 읽기 발급기는 업로드 권한을 제공하지 않으므로 업로드 수단을 임의 확장하지 않는다. 승인된 업로드 수단이 없으면 R2 쓰기만 보류하고 보고한다.
2. 같은 객체를 읽어 실제 길이·SHA-256을 파일과 비교한다. ETag를 SHA-256으로 대신 쓰지 않는다. 덮어쓰기·리사이즈·재인코딩을 하면 이 fixture와 다른 파일이다. 읽기 역할/계정은 서버 내부에서만 사용한다.
3. 관리 세션에서 개발 대상·고정 UUID 부재·기존 `fixture-food`를 확인하고, 아래 승인 설정과 [등록 SQL](../../supabase/fixtures/thumbnail_relay_register.sql)을 실행한다. 검증 hash 설정은 **외부 업로드 검증을 마쳤다는 수동 확인**이다. SQL 자체가 R2를 읽거나 저장 완료를 증명하지 않는다.

```text
psql "service=quokka-dev-maintenance" -X -v ON_ERROR_STOP=1 -c "SET quokka.allow_thumbnail_fixture='development-only'; SET quokka.thumbnail_fixture_verified_sha256='dc841fdd93f8a01190a5e889c1156f6c97296e914ad5cfe5c6061a0f50c7cba1'" -f supabase/fixtures/thumbnail_relay_register.sql
```

매장·자산·대표 참조는 한 transaction으로 등록된다. UUID 충돌/중간 실패 시 모두 rollback하며 upsert·기존 데이터 덮어쓰기는 하지 않는다. `stored_at`과 공개 적격은 2번 확인 뒤에만 기록한다.

### 조회·철회·비공개 검증

1. `GET /stores/<store_uuid>/thumbnails/<asset_uuid>`: 200, `image/jpeg`, 4,726 bytes, 위 SHA-256, `Cache-Control: no-store`. 내부 자격증명·원격 URL·object key는 응답/로그에 없어야 한다.
2. URL 플래그 false에서는 목록·상세 null을 확인한다. Frontend 준비 후 true로 기동한 경우에만 목록·상세가 해당 HTTPS URL을 반환하는지 확인한다.
3. 승인된 개발 세션에서 아래 [철회 SQL](../../supabase/fixtures/thumbnail_relay_revoke.sql)을 실행한다. 해당 자산의 최초 철회 시각을 보존하고, 대표 참조가 여전히 이 자산일 때만 같은 transaction에서 null로 바꾼다. 나중에 지정한 다른 자산 참조를 지우지 않는다.

```text
psql "service=quokka-dev-maintenance" -X -v ON_ERROR_STOP=1 -c "SET quokka.allow_thumbnail_fixture='development-only'" -f supabase/fixtures/thumbnail_relay_revoke.sql
```

4. 같은 URL을 일반 GET과 `If-None-Match: *`로 재조회해 모두 404·no-store를 확인한다. 공개 매장 상세는 200/null, 목록의 해당 매장도 null이다. URL 플래그 true일 때의 URL→null 전환도 함께 확인한다. 과거의 200 응답이 브라우저/Gateway에서 재사용되지 않아야 한다.
5. 관리 세션에서 아래처럼 **전용 가상 매장만** 비공개로 바꾼다. 다음 요청의 목록에서 제외, 상세·메뉴·이미지는 404·no-store여야 한다.

```sql
BEGIN;
UPDATE public.stores SET is_public=false
WHERE id='00000000-0000-4000-8000-000000005201'
  AND name='가상 썸네일 검증 매장 #52';
-- UPDATE 1 확인 후 COMMIT. 다른 결과면 ROLLBACK하고 대상 재확인.
COMMIT;
```

철회된 자산의 `revoked_at`을 NULL로 되돌리거나 행/R2 객체를 삭제하지 않는다. 같은 JPEG를 다시 검증하려면 별도 승인된 새 자산 UUID·key를 준비한다. 교체된 이전 자산·다른 매장 자산은 404, DB/발급기/R2·무결성 장애는 503으로 구분한다. 원격 객체 보관·정리는 이번 범위에 포함하지 않는다.

## 5. 로컬 검증과 VM 인계

저장소 루트에서 기존 Python 3.12 환경과 기존 PostgreSQL 바이너리로 실행한다. 예시 경로를 각 PC의 실제 경로로 바꾼다. 새 패키지 설치는 필요 없다.

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_thumbnail_postgres.py --bin-dir <기존 PostgreSQL bin 절대경로>
```

두 번째 명령은 새 임시 localhost TLS DB만 생성하며 `.env`·Supabase·공유 VM·실제 R2에 접근하지 않는다. 신규 테스트에서는 실제 factory와 DB pool·TLS·권한 감사·HTTP를 사용한다. 지정 프로젝트 좌표 검사는 생성한 localhost 좌표에 한정해 대체하고, 발급기/R2는 Mock이다. 발급기 CA 실패 검증은 존재하지 않는 로컬 CA로 실제 초기화를 실패시켜 외부 HTTP 없이 실행한다. 종료 시 임시 서버와 테스트 TLS 비밀키를 정리한다.

2026-12-08 로컬 검증 결과(Python 3.12.10, PostgreSQL 17.12):

- `backend/scripts/check.py`: Backend 363개, ComfyUI Mock 7개, `pip check` 통과. 기존 Starlette TestClient deprecation 경고는 남아 있다.
- `test_thumbnail_postgres.py`: 기존 공개 조회 73페이지 정합성·제한 역할/RLS·cursor·취소 회귀와 새 Migration 중간 실패 rollback 후 기존 factory 정상 기동을 확인했다.
- 실제 이미지 LOGIN 실패와 실제 발급기 CA 초기화 실패 → 모든 생성 pool 종료 → 수동 권한 복구 → 기존 factory의 목록/상세/메뉴·cursor·가격 0/null → 권한 재전환 → 새 factory 기동을 통과했다.
- 위 JPEG의 실제 디코딩·512×512·길이/SHA 일치, 등록 중간 실패와 매장/자산 UUID 충돌 시 원자적 rollback, 200→철회 후 같은 URL 404·목록/상세 null→비공개 매장 제외/404를 확인했다. 철회 반복 시 최초 철회 시각과 나중에 지정한 대표 참조를 보존했다.
- 복구·재전환 전후 모든 자산 행/대표 참조가 동일하며 FORCE RLS와 철회 기록이 유지됨을 확인했다. 임시 PostgreSQL 서버 종료와 테스트 비밀키 제거를 확인했다.
- 최초 제한 실행은 DB 생성 전 출력 없이 지연되어 해당 실행을 종료했다. 권한 확장 실행의 최종 검사는 통과했다. 공유 DB·VM·실제 R2·Gateway·Frontend 연동은 실행하지 않았다.

인계할 내용은 변경 커밋/SQL 해시, 복구·재전환 파일, 위 JPEG와 메타데이터, 위 로컬 결과, 아직 수행하지 않은 실제 TLS/발급→R2 GET/Gateway/Frontend 확인 항목이다. VM 적용·비밀 공급·업로드는 Infra가 가능한 때 수행하고 결과를 공유한다. 실시간 협업은 문제 재현에 필요할 때만 조율한다.
