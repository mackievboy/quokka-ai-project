# ERD

## 공개 매장 조회 DB 계약 초안

> 상태: **지정 개발 DB 적용·검증 완료, 공통 계약 검토 중**. 사용자 승인으로 적용한 물리 Schema와 최종 운영 API 계약을 구분한다.
> 아래 표는 PR #35의 설계 제안을 검토하기 위한 기록이다. 개발 DB에 실제 적용된 정의는 8절의 Migration과 적용 이력을 기준으로 하며, 추가 제안은 관련 담당자와 협의한다.

### 변경 목적과 영향

- 목적: 공개 조회의 논리 모델·보안 경계와 사용자 승인으로 적용한 개발 DB의 물리 Schema·검증 상태를 함께 기록한다.
- 생산자: PostgreSQL 공개 조회 source 및 Backend의 명시적 주입형 공개 조회 API.
- 소비자: Backend 공개 DTO, Frontend 공개 조회 Adapter·화면, 운영 모니터링과 보안 테스트.
- 변경의 영향: PR #35의 문서 초안을 기반으로 SQL source·Migration·RLS·Seed·점검기를 추가하고, 별도 사용자 승인 후 지정 개발 Supabase에 적용했다. 기본 공개 Router와 외부 서버는 미활성이다.
- 주 검토자: Backend·DB 담당자 유찬혁, Frontend 담당자 채윤휘빈센트, Infra 담당자 김민협. 공동 최종 승인 정책은 아직 정해지지 않았다.

## 1. 현재 코드에서 확인되는 데이터 요구사항

아래 항목은 현재 Backend 구현에서 확인된다. 지정 개발 Supabase에 물리 Schema가 있으며, 실제 적용 SQL·가상 데이터·검증 결과는 8절과 연결된 적용 이력에서 확인한다.

- 매장은 UUID, 이름, 카테고리 코드, 생성 시각, 설명, 기본 지역, 공개 여부, 공개 자격, 삭제 상태를 가진다.
- 메뉴는 UUID, 소속 매장, 이름, `price: null | 0 이상 정수`, 공개·판매·삭제·품절 상태, 표시 순서를 가진다.
- 영업 회차는 UUID, 소속 매장, 시작·종료 시각, 선택적 조기 종료 시각, 상태(`draft | confirmed | cancelled` 후보), 공개·삭제·전체 휴무 상태와 선택적 위치를 가진다.
- 지역은 `sido | sigungu` 2단계 후보이며 활성 상태와 상위 지역 관계를 가진다.
- 공개 DTO의 카테고리와 지역에는 코드뿐 아니라 표시 이름이 필요하다.
- 영업 상태 계산은 기간 일부가 아닌 **해당 매장의 완전한 관련 회차 집합**을 전제로 한다. 겹치는 확정 회차는 `is_open=null`로 귀결될 수 있다.
- 공개 매장은 `public=true`, `public_eligible=true`, 삭제되지 않음의 세 조건을 모두 충족해야 한다. 하위 메뉴·회차도 각 공개 조건과 공개 부모 조건을 모두 충족해야 한다.
- 사용자 승인으로 지정 개발 Supabase의 6개 테이블·RLS·제한 역할 2개와 가상 Seed를 적용했다. 임시 로컬 DB와 실제 제한 로그인에서 검증했으며 외부 API는 미활성이다.

## 2. 물리 테이블 초안

아래 표는 원래 제안의 검토 기록이다. 지정 개발 DB에는 8절에 연결된 Migration의 테이블명과 정의를 적용했다. 표에 남은 타입 대안·인덱스 후보·협의 사항은 실제 적용 SQL과 구분한다.

### 2.1 `store_categories` 제안

| 컬럼 | 타입 제안 | Null | 제약·의미 | 공개 여부 |
|---|---|---:|---|---|
| `code` | `varchar(64)` | 불가 | PK, `^[a-z0-9][a-z0-9_-]*$` | 공개 |
| `name` | `varchar(100)` | 불가 | 공백 제거 후 비어 있지 않음 | 공개 |
| `is_active` | `boolean` | 불가 | 기본값 제안 `true` | 내부 판정용 |
| `created_at` | `timestamptz` | 불가 | 생성 시각 | 내부 |
| `updated_at` | `timestamptz` | 불가 | 변경 시각 | 내부 |

인덱스 후보:

- PK(`code`).
- 활성 카탈로그 조회가 잦다면 `WHERE is_active` partial index는 실제 행 수와 실행 계획을 확인한 뒤 결정한다.

### 2.2 `regions` 제안

| 컬럼 | 타입 제안 | Null | 제약·의미 | 공개 여부 |
|---|---|---:|---|---|
| `code` | `varchar(64)` | 불가 | PK, 공개 지역 코드 | 공개 |
| `name` | `varchar(100)` | 불가 | 공개 표시 이름 | 공개 |
| `level` | `text` | 불가 | 후보 값 `sido`, `sigungu` | 공개 간접 사용 |
| `parent_code` | `varchar(64)` | 가능 | `regions(code)` self FK. `sido`는 null, `sigungu`는 활성 `sido` 필요 | 공개 간접 사용 |
| `is_active` | `boolean` | 불가 | 자신과 상위 지역 모두 활성일 때 필터에 사용 가능 | 내부 판정용 |
| `created_at` | `timestamptz` | 불가 | 생성 시각 | 내부 |
| `updated_at` | `timestamptz` | 불가 | 변경 시각 | 내부 |

인덱스 후보:

- PK(`code`).
- `regions(parent_code, code)`.
- `level`의 DB enum 사용 여부는 **협의 필요**다. 초기 변경 유연성을 위해 `CHECK` 제약이 더 적합한지 검토한다.

### 2.3 `stores` 제안

| 컬럼 | 타입 제안 | Null | 제약·의미 | 공개 여부 |
|---|---|---:|---|---|
| `id` | `uuid` | 불가 | PK. UUID 생성 주체는 협의 필요 | 공개 |
| `name` | `varchar(100)` | 불가 | NFC·공백 정규화 후 1~100자 후보 | 공개 |
| `description` | `varchar(2000)` 또는 `text` | 가능 | null은 설명 없음. 빈 문자열 저장 금지 제안 | 공개 |
| `category_code` | `varchar(64)` | 불가 | FK → `store_categories(code)` | 공개 |
| `base_region_code` | `varchar(64)` | 가능 | FK → `regions(code)`. 정확한 위치가 아닌 기본 지역 | 공개 간접 사용 |
| `is_public` | `boolean` | 불가 | 점주 공개 설정 후보 | 내부 판정용 |
| `is_public_eligible` | `boolean` | 불가 | 승인·정책상 공개 자격 후보 | 내부 판정용 |
| `deleted_at` | `timestamptz` | 가능 | null이면 미삭제. 현재 코드의 `deleted: bool` 매핑 방식은 협의 필요 | 내부 |
| `created_at` | `timestamptz` | 불가 | `newest` 정렬 키 | 내부 정렬용 |
| `updated_at` | `timestamptz` | 불가 | 변경 시각 | 내부 |

인덱스 후보:

- PK(`id`).
- `(created_at DESC, id DESC) WHERE is_public AND is_public_eligible AND deleted_at IS NULL`.
- `(category_code, created_at DESC, id DESC)` 및 `(base_region_code, created_at DESC, id DESC)`는 실제 필터 선택도와 실행 계획을 근거로 결정한다.
- 이름·메뉴 이름의 literal substring 검색은 일반 B-tree로 해결되지 않는다. `pg_trgm`, 검색 전용 정규화 컬럼 또는 별도 검색 기능 중 무엇을 사용할지 **협의 필요**다.

사업자번호, 대표자명, 점주 사용자 ID, 관리자 메모 등은 공개 DTO가 아니며 이 표의 공개 projection에 포함하지 않는다. 실제 소유·관리 관계 테이블은 인증·인가 ERD에서 별도로 합의한다.

### 2.4 `menus` 제안

| 컬럼 | 타입 제안 | Null | 제약·의미 | 공개 여부 |
|---|---|---:|---|---|
| `id` | `uuid` | 불가 | PK | 공개 |
| `store_id` | `uuid` | 불가 | FK → `stores(id)` | 공개 |
| `name` | `varchar(100)` | 불가 | 1~100자 후보 | 공개 |
| `price` | `bigint` | 가능 | `0 <= price <= 100000000`; null은 가격 정보 없음, 0은 0원 | 공개 |
| `currency` | `char(3)` | 불가 | 현재 공개 DTO는 `KRW`만 허용 | 공개 |
| `is_sold_out` | `boolean` | 불가 | 품절 여부 | 공개 |
| `is_public` | `boolean` | 불가 | 메뉴 공개 상태 | 내부 판정용 |
| `is_selling` | `boolean` | 불가 | 판매 상태 | 내부 판정용 |
| `display_order` | `bigint` | 불가 | 0 이상, 현재 후보 구현 상한 `10^16` | 내부 정렬용 |
| `deleted_at` | `timestamptz` | 가능 | 현재 코드의 `deleted: bool` 매핑 방식 협의 필요 | 내부 |
| `created_at` | `timestamptz` | 불가 | 생성 시각 | 내부 |
| `updated_at` | `timestamptz` | 불가 | 변경 시각 | 내부 |

인덱스 후보:

- PK(`id`).
- `(store_id, display_order, id) WHERE is_public AND is_selling AND deleted_at IS NULL`.
- FK 삭제 동작은 **협의 필요**다. 운영 이력 보존이 필요하므로 즉시 cascade 삭제를 기본값으로 확정하지 않는다.

### 2.5 `business_sessions` 제안

| 컬럼 | 타입 제안 | Null | 제약·의미 | 공개 여부 |
|---|---|---:|---|---|
| `id` | `uuid` | 불가 | PK | 공개 |
| `store_id` | `uuid` | 불가 | FK → `stores(id)` | 공개 |
| `start_at` | `timestamptz` | 불가 | `end_at > start_at` | 공개 |
| `end_at` | `timestamptz` | 불가 | 예정 종료 | 공개 |
| `early_end_at` | `timestamptz` | 가능 | `start_at < early_end_at <= end_at` | 공개 시 유효 종료로 투영 |
| `status` | `text` | 불가 | 후보 값 `draft`, `confirmed`, `cancelled` | 내부 판정용 |
| `is_public` | `boolean` | 불가 | 회차 공개 상태 | 내부 판정용 |
| `is_closed_all` | `boolean` | 불가 | 전체 휴무 처리 후보 | 내부 판정용 |
| `region_code` | `varchar(64)` | 가능 | FK → `regions(code)` | 공개 가능 |
| `place_name` | `varchar(200)` | 가능 | 공개 장소명 | 공개 가능 |
| `latitude` | `double precision` 또는 `numeric` | 가능 | -90..90 | 공개 여부 협의 필요 |
| `longitude` | `double precision` 또는 `numeric` | 가능 | -180..180, 위도와 함께 null 또는 함께 값 | 공개 여부 협의 필요 |
| `deleted_at` | `timestamptz` | 가능 | 삭제 상태 | 내부 |
| `created_at` | `timestamptz` | 불가 | 생성 시각 | 내부 |
| `updated_at` | `timestamptz` | 불가 | 변경 시각 | 내부 |

인덱스 후보:

- PK(`id`).
- `(store_id, start_at, id) WHERE is_public AND deleted_at IS NULL`.
- 현재 영업 회차 탐색을 위한 `(store_id, start_at, end_at)` 또는 range/GiST 인덱스는 데이터량과 쿼리 계획을 확인한 뒤 선택한다.
- 지역 필터가 회차 위치를 사용한다면 `(region_code, start_at)` 후보를 검토한다.

## 3. 관계와 공개 불변식 제안

```text
store_categories 1 ─── N stores
regions          1 ─── N regions (parent_code)
regions          1 ─── N stores (base_region_code, nullable)
stores           1 ─── N menus
stores           1 ─── N business_sessions
regions          1 ─── N business_sessions (region_code, nullable)
```

- **현재 코드:** 공개 매장 조건은 `is_public=true AND is_public_eligible=true AND not deleted`에 해당한다.
- **제안:** 메뉴 공개 조건은 메뉴 자체의 공개·판매·미삭제와 공개 가능한 부모 매장을 모두 만족해야 한다.
- **제안:** 회차의 API 투영 조건은 확정·공개·미삭제·전체 휴무 아님과 공개 가능한 부모 매장을 모두 만족해야 한다. 단, 영업 상태 계산에는 취소·조기 종료 등의 상태 정보가 필요하므로 SQL source가 계산용 행을 어느 범위까지 읽을지 별도 합의한다.
- **제안:** 비공개 또는 삭제된 매장의 상세 조회는 존재 여부를 구분하지 않고 404로 처리한다.
- **현재 코드:** `price=null`과 `price=0`, `is_open=null`과 `false`, `distance_m=null`과 `0`은 서로 다른 의미다.
- **협의 필요:** 위도·경도의 공개 정밀도, 점주 동의, 영업 종료 후 좌표 노출 기간.

## 4. 카탈로그 버전과 cursor

- **현재 코드:** 서명 cursor scope에는 endpoint, 검색 조건 digest, 환경, key version, 카탈로그 버전, 메뉴의 경우 store ID가 포함된다. 수명은 현재 600초다.
- **제안:** 지역·카테고리 변경을 대표하는 안정적인 `catalog_version`을 한 요청의 모든 페이지에서 동일하게 제공해야 한다.
- **협의 필요:** 버전을 별도 메타데이터 테이블, 배포 버전, 또는 결정적 digest 중 어느 방식으로 생성할지 정한다. 행별 `updated_at`의 최댓값만으로는 동일 시각 변경이나 롤백을 안전하게 표현하지 못할 수 있다.
- **제안:** cursor에는 DB 자격증명, 원문 검색어, 개인정보를 넣지 않는다. 위치와 검색 조건은 현재처럼 digest scope에만 반영한다.

## 5. snapshot 계산과 SQL pagination의 충돌

현재 `PublicReadSource.snapshot()`은 영업 상태 계산에 필요한 완전한 회차 집합을 공급하고, Backend Python 코드가 필터·정렬·keyset pagination을 수행한다. 이 인터페이스는 운영 DB 전체를 메모리에 적재하는 권한을 의미하지 않는다.

아래는 source 설계 때 검토한 선택지다. 현재 개발 구현은 SQL에서 전역 page를 선택하고 해당 매장의 완전 회차를 기존 Python 계산과 대조하는 방식이며, 8절과 `public_read_sql.py`에서 확인한다. 다른 방식으로 전환하려면 관련 담당자와 협의한다.

1. **제안 A — SQL page source:** SQL이 공개 조건, 현재·다음 회차 계산, 검색, 정렬, keyset pagination까지 수행하고 Backend가 결과 DTO를 검증·투영한다. 현재 source Protocol과 서비스 경계 변경이 필요하다.
2. **제안 B — 공개 read model:** DB view/materialized read model이 현재 상태와 공개 projection을 미리 제공하고, Backend가 bounded keyset 조회한다. 갱신 지연·권한·정합성 정책이 추가로 필요하다.
3. **검토용 대안 — 제한된 snapshot:** 먼저 제한된 후보 ID를 SQL로 고른 뒤 필요한 완전 회차를 한 트랜잭션에서 불러온다. 검색·거리 정렬·`open_now` 필터에서 페이지 누락이나 잘못된 cursor가 생기지 않는다는 증명이 필요하다.

운영 전체 snapshot 적재는 제안하지 않는다. 선택한 방식은 `PublicReadSource`, cursor position, 인덱스와 timeout budget을 함께 변경·검증해야 한다.

## 6. 데이터 수명주기와 동시성 제안

- 공개 조회는 한 요청 안에서 일관된 snapshot을 사용해야 한다. 격리 수준과 SQL 문 수는 source 설계에서 확정한다.
- 공개 자격이 조회 중 철회되면 새 요청에서는 즉시 제외되어야 한다. 요청 간 positive permission cache는 두지 않는다.
- soft delete 보관 기간과 hard delete 절차는 감사·복구 정책과 함께 협의한다.
- 카탈로그 비활성화가 기존 매장·회차에 미치는 영향과 정정 절차를 정한다.
- overlap 회차를 DB 제약으로 금지할지, 저장은 허용하되 공개 상태를 미정으로 표시할지 결정한다.

## 7. Migration 전 필수 합의

1. 물리 테이블명과 기존/예정 점주 관리 Schema와의 통합 방식.
2. `deleted boolean`과 `deleted_at` 중 canonical 저장 표현 및 Backend 매핑.
3. 소유·관리 권한 관계와 공개 자격(`is_public_eligible`)을 갱신하는 권한 주체.
4. 공개 SQL projection 방식(view, function, 직접 query)과 source pagination 경계.
5. 검색 방식, 지역 계층 버전, 카테고리 catalog 제공 방식.
6. 좌표의 공개 정밀도와 개인정보·영업 위치 정책.
7. RLS, column GRANT, Backend DB role, 테스트 역할의 조합.
8. 인덱스와 timeout 목표를 실제 데이터 규모로 검증하는 계획.
9. soft delete·이력·FK 삭제 동작·보관 기간.
10. Migration 적용·rollback·seed fixture·보안 테스트 절차.

지정 개발 DB는 사용자 승인으로 적용했으며 해당 내역은 8절에 기록한다. 이후 Schema 변경·다른 환경 적용은 새 Migration과 별도 검토·승인으로 진행한다.

## 8. 지정 개발 DB 적용·검증 상태 (2026-12-02)

- 사용자 지정 개발 프로젝트: `truck-sekwon`, ref `dqigijwlalqspzffvrfh`.
- 문서 기준: PR #35 `4bb232e`. 두 리뷰 지적을 반영한 초안을 통합하며 공동 계약 최종 승인을 주장하지 않는다.
- 후보 원본: [`202612020001_public_read_candidate.sql`](../supabase/migrations/202612020001_public_read_candidate.sql).
- 적용·복구·검증 경계: [`public-read.md`](../supabase/policies/public-read.md).
- 물리 후보는 위 5개 테이블을 `public`에 두고, 단일 version을 위한 `public.public_read_catalog(singleton boolean PK, version uuid NOT NULL)`를 추가한다.
- `singleton=true` CHECK는 행을 최대 하나로 제한한다. source는 정확히 한 행을 요구해야 하며, 누락 상태에서 catalog 변경 trigger도 실패한다.
- catalog 변경 trigger는 같은 transaction에서 UUID version을 바꾼다. source는 그 version과 catalog를 한 snapshot에서 읽어 cursor scope에 사용해야 한다.
- 매장·메뉴·회차 공개 플래그는 기본 false다. 행·부모 공개 조건은 RLS, 열은 column GRANT로 제한한다.
- 카탈로그 공급자는 비활성 항목의 metadata도 읽어 계층을 검사한다. HTTP에는 활성 항목만 사용한다는 기존 의미를 유지한다.
- 지역 self FK/CHECK는 부모의 level·활성까지 보장하지 않는다. 실제 source의 전체 계층 검증과 향후 쓰기 경로의 교차 행·동시성 검토가 남아 있다.
- 이름·설명·장소의 NFC·trim은 API DTO에서 검증한다. DB의 길이·공백 CHECK가 Unicode 정규화까지 보장하는 것은 아니다.
- SQL page source 후보는 전역 필터·영업 상태·거리·정렬·keyset 후 limit+1을 선택하고 해당 매장의 완전 회차를 기존 Python 계산과 대조한다. 이 Backend/DB 내부 제안은 HTTP 계약을 바꾸지 않는다.
- 실제 카탈로그 원천과 좌표 공개 정책, 전역 쿼리 실행 계획·대규모 부하는 활성화 전 검토 대상이다.
- Seed는 순수 가상 데이터의 일회 INSERT다. 운영 데이터, Auth 사용자 생성, 사업자번호 컬럼은 포함하지 않는다.
- 임시 localhost PostgreSQL 17.12에서 DDL rollback·충돌·제약·RLS·열 권한·실제 제한 로그인과 목록 73페이지의 기존 계산 정합성을 검증했다.
- 지정 Supabase 적용 결과는 [적용 이력](../supabase/policies/public-read.md)에 기록했다. 가상 행은 category 1, region 2, catalog version 1, store 4, menu 6, session 6개다.

## 대표 이미지 참조의 추가 Migration 후보 (2026-12-07)

목적은 공개 대표 이미지의 매장 소속과 철회를 DB에서 보장하는 것이다. Backend(jins091125) 소유이며 공개 참조 소비자 Frontend(mackievboy), 저장소·발급기·Gateway 검토 Infra(seolwoom)의 리뷰 대상이다. 사용자 승인을 받아 작성했으며 공유/운영 DB에는 적용하지 않았다.

[추가 Migration](../supabase/migrations/202612070001_thumbnail_relay.sql)은 기존 공개 조회 Schema 이후 적용하는 개발 후보다. `stores.thumbnail_asset_id`는 nullable UUID이며 기존 행은 null로 유지된다. `(stores.id,thumbnail_asset_id)` 복합 FK가 `image_assets(store_id,id)`를 참조해 타 매장 연결을 막는다.

`image_assets`는 UUID id/매장 FK, 고정 store_thumbnail kind, UUID로 생성하는 R2 JPEG object_key, content_type/byte_length/SHA-256/width/height, stored_at, is_public_eligible, revoked_at/deleted_at/created_at을 갖는다. 새 행은 비공개이며 저장 완료 없이 공개 적격으로 바꿀 수 없다. kind·소속·식별자·콘텐츠 메타데이터는 불변이다. 저장 완료 시각은 한 번만 설정하며 철회/삭제 시각은 되돌릴 수 없다. 이미지 교체는 새 asset UUID와 R2 key를 발급한다.

과거 URL의 재사용을 막기 위해 자산 행의 물리 삭제를 차단하고 tombstone을 남기는 후보 제약을 포함한다. 영구 보관 정책 확정을 의미하지 않으며 개인정보 없는 식별자 기록의 보관·정리 방식은 별도 검토 대상이다. R2 원본 덮어쓰기 금지는 생산자/Infra 운영 경계이며 DB만으로 원격 객체를 불변으로 만들 수 없다. 잘못 바뀐 원격 바이트는 SHA-256 불일치로 중계를 거부한다.

정책 원본은 Migration, 역할·적용/복구 검토는 [RLS 안내](../supabase/policies/public-read.md), 외부 의미는 [공개 조회 계약](../shared/contracts/public-read.md)이다. 업로드·점주 쓰기 권한은 추가하지 않는다.

## 점주 관리 관계·광고 작업 저장 추가 후보 (2026-12-08)

목적은 명시적으로 부여된 매장 권한과 접수 입력·상태 이력을 저장하는 것이다. 사용자 승인 범위의 개발 후보이며 공유 DB에는 미적용이다.
Backend(jins091125)가 소유하고 Frontend(mackievboy)·Infra(seolwoom)가 소비·권한·적용 영향을 검토한다.
기존 테이블·데이터를 바꾸지 않고 [새 Migration](../supabase/migrations/202612080001_owner_ad_jobs.sql)으로 확장한다.

| 테이블 | 키·관계·제약 |
|---|---|
| store_memberships | PK(store_id,user_id), stores·auth.users FK RESTRICT, granted_at 필수·revoked_at nullable. 사용자별 활성 관계 인덱스 |
| ad_jobs | UUID PK, store_id·created_by FK RESTRICT, unique(store_id,created_by,idempotency_key), unique(store_id,id). 불변 JSONB input_snapshot v1·32KiB 이하, request_hash, state/version, 생성·수정 timestamptz |
| ad_job_events | PK(job_id,version), 복합 FK(store_id,job_id) RESTRICT, previous_state nullable, state·happened_at. 접수/전이와 원자적 추가 |

작업 입력과 이력은 불변이며 version 비교 전이만 허용한다. 상태·스냅샷 의미의 단일 원본은 [계약 후보](../shared/contracts/owner-ad-jobs.md)다.
회원·매장 삭제의 RESTRICT 및 삭제 차단은 현재 감사 보존 후보이며 보관 기간·탈퇴/개인정보 삭제 절차 확정을 뜻하지 않는다.
RLS·정확한 컬럼 권한·좁은 이력 trigger·적용/복구 순서는 [정책 검토](../supabase/policies/owner-ad-jobs.md)에 있다.

## 광고 실행 저장 후속 후보 (2026-12-10)

목적은 #66 접수 데이터의 수정 없이 실행권·원격 대조·검증된 저장·버전을 별도로 영속 관리하는 것이다. 생산자는 Backend executor, 소비자는 후속 Backend 상태/결과 어댑터와 Frontend이며 Image·LLM·Infra·보안 리뷰 대상이다. 운영 ERD 확정과 구분한다.

| `ad_execution` 테이블 | 키와 역할 |
|---|---|
| control | boolean singleton PK, 관리자 지정 max_active/max_pending. 초기값 없음 |
| heads | job_id PK, 복합 FK(store_id,job_id), current_revision·nullable confirmed_revision |
| runs | PK(job_id,revision), unique(store_id,job_id,revision), unique(job_id,request_key), source/snapshot SHA-256·시간/시도 예산·deadline·취소 요청 |
| attempts | PK(job_id,revision,channel,attempt), unique dispatch_id 및 채널별 retry_key, run 복합 FK, lease/phase/state·manifest·GET 검증 receipt |
| events | identity PK, dispatch FK, 이전/현재 상태·phase·timestamptz, attempt 변경과 원자적 append |
| engines | PK(version,package_sha256), 관리자만 변경하는 approved. 실제 기본 엔진 자동 등록 없음 |
| workflows | PK(job_id,revision), run 복합 FK, unique Image job ID·parent/revision·엔진 FK, 공통 Brief/Image/Post stage/lease, 불변 준비 입력·content/issues, Post 원본 SNS dispatch FK/SHA |
| workflow_events | identity PK, workflow FK, stage/state/operation ID·UTC 시각, 공통 단계 변경과 원자적 append |

신규 Migration은 `202612100001_ad_execution_candidate.sql`이며 #66 다음 순서다. 현재 ad_jobs를 backfill하거나 상태를 바꾸지 않는다. source_asset_id는 인가된 원본 registry 연결을 요구하는 내부 참조이고 실제 사진 registry의 FK가 구현됐다는 의미가 아니다. 상태·버전·입력 의미는 [계약 후보](../shared/contracts/ad-execution-candidate.md), 적용/복구·권한은 [정책 안내](../supabase/policies/ad-execution-candidate.md)를 따른다. 실제 공유 DB 적용은 별도 승인 단계다.

리뷰 후 `202612100002_ad_revision_workflow.sql`을 다음 순서로 추가했다. 기존 Migration은 유지하며 engines/workflows/workflow_events 및 executor의 접수 version 읽기만 추가한다. 예전 run의 workflow 자동 생성·모델 재접수는 하지 않는다. 저장된 Brief/Post와 엔진/원본 연결은 trigger로 불변이다. 확정 참조는 현재 두 채널 저장, 검수 통과 Post 및 저장된 SNS 출처 SHA/dispatch 대조를 모두 요구한다.

`202612100003_ad_execution_hold_reasons.sql`은 attempts/workflows에 nullable `hold_reason`을 추가한다. NULL 또는 held 상태의 지정된 사유만 CHECK로 허용하며 executor에 해당 컬럼 SELECT/UPDATE만 부여한다. 기존 행은 NULL로 유지하고 기존 Migration·이력·manifest·저장 영수증을 변경하지 않는다. 사유와 상태 의미의 원본은 [단일 계약 후보](../shared/contracts/ad-execution-candidate.md)다. Backend/Infra 보안 및 Frontend 상태 소비자 리뷰 대상이며 공유 DB 적용은 별도 승인한다.
