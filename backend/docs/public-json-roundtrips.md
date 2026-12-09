# 공개 JSON DB 왕복 최적화 검증

2026-12-09. PR #52 병합본 `2752628`에서 분기한 Backend 수정이다.
Infra가 `7e8c193`에서 보고한 목록·상세의 간헐적 5초 초과를 대상으로 한다.
아래 검증은 로컬 결과이며 개발 VM의 개선 시간이나 Android 성공 기록이 아니다.

## 변경과 보안 조건

- `audit_public_reader`의 일반/썸네일 모드에 이미지 중계에서 사용하던 두 쿼리 방식을 적용한다.
  첫 쿼리가 실제 LOGIN/current/session 일치와 read-only·row_security 문맥을 검사한다.
  두 번째 쿼리는 재귀 역할 검사 후 정확한 비특권 LOGIN·NOLOGIN 그룹 쌍인 경우에만
  스키마 CREATE·객체 소유·유효 컬럼/테이블 권한·RLS/FORCE 메타데이터를 수집한다.
- 각 메타데이터 스캔의 기존 10,001행 한계와 10,000행 초과 거부, 오류 분류를 유지한다.
  시작 시와 요청마다 다시 검사하며 성공 결과를 캐시하지 않는다. 이미지 중계 검사도 같은 SQL을 쓴다.
- 목록의 `limit + 1` 페이지 및 상세 부모 조회에 자산 RLS를 통과한 단일 대표 이미지 ID를 포함한다.
  별도 자산 조회는 제거한다. 부모의 `thumbnail_asset_id`만 읽어 공개 적격으로 간주하지 않는다.
  자산이 보이지 않으면 null, 둘 이상 보이면 cardinality 오류를 기존 503/no-store로 처리한다.
- 최신순/거리순의 기존 정렬·커서와 페이지 추가 행, 전체 회차 상한·Python 상태 대조를 유지한다.
  썸네일 모드를 끄면 이미지 테이블을 조회하지 않는다. 메뉴에는 이미지 참조 조회를 추가하지 않는다.
- 5초 source budget, DB/pool 설정, read-only·repeatable-read, RLS·GRANT·Migration,
  공개 DTO·오류·no-store·URL 활성화 조건은 변경하지 않는다. 새 의존성이나 환경변수는 없다.

## 애플리케이션 SQL 호출 수

공개 부모/목록이 존재하는 정상 요청 기준이다. pool 연결, BEGIN/COMMIT 및 반환 시 정리 명령은 제외한다.
횟수 감소는 응답 시간 보장이 아니며 DB 실행·연결 지연은 계속 기존 예산에 포함된다.

| 구간 | 기존 | 수정 후 |
| --- | --- | --- |
| 공개 JSON 권한 검사 | 6 | 2 |
| 목록·상세의 별도 대표 이미지 참조 조회 | 1 | 0 |
| 썸네일 모드 목록·상세 전체 | 10 | 5 |
| 썸네일 모드 메뉴 전체 | 9 | 5 |

## 검증 결과

- Python 3.12.10, 공식 `backend/scripts/check.py`: Backend **392개**, ComfyUI Mock **7개**, `pip check` 통과.
  기존 Starlette TestClient deprecation 경고는 남아 있다.
- 기존 설치 PostgreSQL 17.12로 새 localhost 전용 임시 클러스터를 생성해 검증하고 종료했다.
  공유 개발 DB·VM·R2를 변경하거나 실제 외부 HTTP를 호출하지 않았다.
- 실제 제한 JSON/이미지 LOGIN: 특권 역할·추가 상속 시 SQL의 metadata 생성 차단,
  과도한 컬럼 권한·FORCE RLS 해제 거부, 원상복구 후 재검사 성공.
- 실제 SQL HTTP: 기존 73페이지 대조, 썸네일 페이지의 최신순/거리순 커서 연결,
  `/stores?limit=2`·상세·메뉴 각 3회 200/no-store, 기대 URL 및 요청당 5회 SQL 확인.
  단일 연결 pool에서 상세·메뉴 동시 요청도 200이었다. source timeout은 기본 5초다.
- 자산 부적격·철회 시 목록/상세 null, 매장 비공개 시 목록 제외·상세/메뉴/이미지 404,
  중복 자산 노출 시 503과 다음 요청 복구, 이미지 바이트·해시 및 조건부 GET 회귀 통과.
- 실제 TLS factory의 URL 반환 활성화 후 첫 목록·상세·메뉴 200 및 기대 URL,
  기존 fallback/resume·시작 실패 시 pool 종료·SQL timeout/취소 후 재사용 검증 통과.

재현 명령은 저장소 루트에서 기존 Python 3.12와 설치된 PostgreSQL 실행기를 사용한다.

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_thumbnail_postgres.py --bin-dir <기존 PostgreSQL bin 경로>
```

## Infra 개발 VM 인수

이번 수정만 적용하고 기존 설정·5초 예산을 유지한다. DB Migration이나 RLS 변경은 필요 없다.
실행 SHA를 기록한 뒤 기동 직후·반복 호출·상세/메뉴 동시 호출을 구분해 확인한다.

- 목록 `/stores?limit=2`, 상세 `/stores/00000000-0000-4000-8000-000000005202`,
  메뉴 `/stores/00000000-0000-4000-8000-000000005202/menus`가 200/no-store인지 확인한다.
- 목록과 상세의 새 가상 매장 URL이
  `/stores/00000000-0000-4000-8000-000000005202/thumbnails/00000000-0000-4000-8000-000000005282`
  를 가리키는지 확인한다. `limit=2`에서 해당 매장 포함 여부는 데이터의 실제 정렬에 따른다.
- 상태 코드·총 소요 시간·연결 획득/권한 검사/본 조회 구간을 기록한다.
  실패 표본은 재시도 성공과 별도로 남긴다. 로컬 성공을 VM의 5초 내 성공으로 대체하지 않는다.
- 통과 후 `/pr53-test` 연결과 Android 검증은 Frontend·Infra의 후속 단계다.

리뷰 대상은 Backend/Supabase 보안과 Infra다. Frontend 소비 계약·공통 파일·다른 pipeline은 변경하지 않는다.
