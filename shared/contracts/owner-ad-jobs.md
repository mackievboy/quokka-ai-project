# 점주 권한·광고 작업 접수 계약 후보 v1

작성일: 2026-12-08. 사용자 승인 범위에서 구현한 **개발 후보**이며 팀 전체 합의·운영 활성화를 뜻하지 않는다.
원본은 이 문서이며 Backend 전용 검증 모델은 `backend/app/schemas/ad_jobs.py`에 둔다.
LLM·Image 서비스의 요청 Schema를 정의하거나 복제하지 않는다.

## 목적·담당·전환

- 생산자: Backend(jins091125). 소비자: 점주 화면 Frontend(mackievboy).
- 권한·DB·개발 실행 검토: Backend·Infra(seolwoom). 후속 생성 연동 검토: LLM(HyeongyeongKim)·Image(hwangsiiii).
- 목적: 검증된 사용자–매장 관리 관계로 접근을 제한하고, 중복 접수 없이 입력과 상태 이력을 영속 저장한다.
- 영향: 신규 `/owner/` 경로와 별도 제한 DB 역할·테이블. 기존 공개 JSON·대표 이미지 HTTP 계약은 유지한다.
- 전환: 기본 앱은 활성화하지 않는다. 별도 개발 factory와 제한 계정으로 확인하고 Frontend·Infra 리뷰 후 연결한다.
- 검증: 서명된 가상 JWT의 API 검사와 localhost PostgreSQL의 실제 역할·RLS·동시 접수·철회·취소·재시작 검사.

## 인증·권한

모든 등록된 경로는 `Authorization: Bearer <Supabase access token>` 한 개를 요구한다.
Backend의 기존 JWT 검증 후 `sub`의 UUID만 사용자 식별자로 사용한다. 요청의 사용자 ID·역할·사업자 검증 결과는 권한 근거가 아니다.
NTS 검증 성공이나 로그인 성공으로 관리 권한을 자동 부여하지 않는다.

`store_memberships`의 해당 사용자–매장 행에 `revoked_at IS NULL`이고 매장이 삭제되지 않아야 한다.
관리자는 비공개 매장도 조회·접수할 수 있다. 같은 매장의 유효한 공동 관리자는 그 매장의 작업과 이력을 읽을 수 있다.
접수·조회·동일 키 재접수마다 현재 권한을 확인한다. 원래 접수자의 권한은 worker의 `processing` 진입 때도 확인한다.
권한이 없는 매장과 없는 매장은 `STORE_NOT_FOUND` 404로 동일하게 처리한다.
관리 가능한 매장에서 없는 작업·다른 매장 소속 작업은 `JOB_NOT_FOUND` 404다.

권한 부여·회수 HTTP API, 자기 권한 부여, 점주용 상태 변경 API는 제공하지 않는다.
이미 별도 절차로 부여된 membership만 사용한다. 검증·승인 주체와 운영 절차는 후속 협의 대상이다.

## 경로·페이지

| Method·경로 | 입력 | 정상 응답 |
|---|---|---|
| GET `/owner/stores` | `limit` 기본 20, 1~100; 선택 `after` | 200 `{items:[{id,name,category_code}],next_after}` |
| POST `/owner/stores/{store_id}/ad-jobs` | 아래 JSON과 `Idempotency-Key` | 신규 202 / 동일 접수 200 `{item:Job,replayed:boolean}` |
| GET `/owner/stores/{store_id}/ad-jobs/{job_id}` | query 없음 | 200 `{item:Job}` |
| GET `/owner/stores/{store_id}/ad-jobs/{job_id}/events` | `limit` 기본 20, 1~100; 선택 `after_version` 0~2147483647 | 200 `{items:[Event],next_after_version}` |

ID는 소문자·하이픈을 포함한 정규 UUID 문자열이다. 목록은 UUID 오름차순으로 `after`보다 큰 행을 읽는다.
이력은 version 오름차순으로 `after_version`보다 큰 행을 읽으며 생략하면 version 0부터다.
다음 페이지가 없으면 다음 위치는 null이다. 페이지는 현재 권한을 새로 확인하며 고정 snapshot을 유지하지 않는다.
중복·미지원 query와 범위·형식 오류는 400이다. query 정수는 선행 0·부호 없이 표기한다.

## 접수 입력·중복 처리

`Content-Type: application/json`, 압축 없는 UTF-8 객체만 받는다. 실제 수신 본문은 최대 16,384바이트다.
중복 JSON key, NaN/Infinity, 정의되지 않은 필드는 거부한다.

```json
{
  "menu_ids": ["00000000-0000-4000-8000-000000000011"],
  "featured_menu_id": "00000000-0000-4000-8000-000000000011",
  "session_id": "00000000-0000-4000-8000-000000000021",
  "mood": null,
  "promotion": "가상 광고 요청"
}
```

| 필드 | 필수·타입·의미 |
|---|---|
| menu_ids | 필수 UUID 문자열 배열, 1~10개, 중복 금지. 순서 보존 |
| featured_menu_id | 필수 UUID 문자열. menu_ids 중 하나 |
| session_id | 필수 UUID 문자열. 같은 매장의 영업 회차 |
| mood | 선택 문자열 또는 null, 입력 최대 100자 |
| promotion | 선택 문자열 또는 null, 입력 최대 1,000자 |

문자열은 NFC·앞뒤 공백 제거 후 빈 값은 null로 정규화한다. 남은 C0/C1 제어문자와 단독 UTF-16 surrogate는 거부한다.
이 제한은 접수 자원 보호용이며 LLM의 문구·프롬프트 의미나 품질 계약이 아니다.
점주·사업자번호·원본 이미지·R2 key·임의 URL·생성 결과·작업 상태를 입력받지 않는다.

`Idempotency-Key` 헤더는 한 개, `[A-Za-z0-9._:-]{16,128}`이다.
유일 범위는 `(store_id, JWT 사용자, key)`이며 다른 관리자의 키는 별도다.
정규화한 요청 JSON(필드명 정렬·구분 공백 없음·UTF-8)의 SHA-256으로 입력을 비교한다.
메뉴 순서는 입력의 일부다. 생략한 선택 필드와 null, 정규화 후 같은 문자열은 동일 입력이다.

동일 키·동일 입력은 처음 저장한 작업·스냅샷을 반환한다. 이후 원천 메뉴 가격·이름이 바뀌어도 재작성하지 않는다.
동일 키·다른 입력은 `IDEMPOTENCY_CONFLICT` 409다. 동시 요청은 DB unique 제약으로 한 건만 저장하고 나머지는 같은 규칙을 따른다.
권한이 철회되면 기존 키의 재접수도 거부한다. 응답을 잃었거나 503이면 같은 키·입력으로 현재 상태를 확인할 수 있다.
새 키를 자동 발급해 재시도하지 않는다. 재접수 200은 현재 상태를 반환하며 `accepted`로 되돌리지 않는다.

## 저장 스냅샷·응답

신규 접수 시 서버가 같은 매장의 현재 DB 정보를 한 SQL snapshot에서 읽는다.
활성 카테고리, 삭제되지 않고 판매 중인 선택 메뉴, 삭제되지 않은 `confirmed`·전체 휴무 아님 회차가 필요하다.
품절 여부는 보존하며 품절 메뉴를 자동 제외하지 않는다. 과거 회차와 위치 null을 접수 단계에서 일괄 거부하지 않는다.
실제 생성 가능 조건은 생성 연동 계약에서 정한다.

`Job`은 `id`, `store_id`, `state`, 정수 `version`, 시간대 있는 `created_at`·`updated_at`, `input_snapshot`만 반환한다.
작성자 ID·멱등 키·요청 hash는 응답에 포함하지 않는다. `input_snapshot`의 고정 v1 필드는 다음과 같다.

| 필드 | 형식 |
|---|---|
| schema_version | 정수 1 |
| store | `{id,name,category_code,category_name}` |
| menus | 선택 순서의 `{id,name,price,currency,is_sold_out}` 배열. price는 KRW 정수 또는 null, currency는 KRW |
| session | `{id,start_at,end_at,region_code,place_name,latitude,longitude}`. 시각은 시간대 포함, 종료 > 시작. 지역·장소·좌표 nullable |
| featured_menu_id | 선택 메뉴의 UUID |
| mood, promotion | 정규화한 문자열 또는 null |

가격 0/null, 품절 false/true, 위치 null은 구별한다. 입력 스냅샷은 불변이다.
상태·version·시각 외의 작업 속성을 worker가 바꾸지 못한다.
`Event`는 `{version,previous_state,state,happened_at}`이다. 최초 version 0의 previous_state는 null이다.
접수와 최초 이벤트, 상태 변경과 후속 이벤트는 각각 같은 DB transaction에서 함께 저장된다.

## 상태·복구 경계

| 현재 | 허용 다음 상태 | 의미 |
|---|---|---|
| accepted | processing, failed | 접수 저장됨. 실행 성공을 뜻하지 않음 |
| processing | failed, needs_reconciliation | 신뢰된 worker가 실행 시작으로 기록 |
| needs_reconciliation | failed | 외부 결과가 불명확해 담당자의 대조가 필요 |
| failed | 없음 | 이번 후보에서 종료. 같은 작업의 자동 재시도 없음 |

별도 worker 역할의 내부 저장소만 `expected_version` 비교 후 version을 정확히 1 증가시켜 전이할 수 있다.
중복·지연·역순 전이는 version 충돌 또는 전이 거부로 끝내고 이벤트를 추가하지 않는다.
프로세스 재시작 뒤 DB의 `processing`을 유지한다. 시작 때 재접수·재실행하지 않는다.
실제 queue·lease·attempt·대조 실행기나 자동 복구 스케줄러는 아직 없다.

**성공·완료 상태는 이번 후보에 없다.** 결과 검증·R2 저장·외부 작업 식별자·재시도 계약을 합의한 뒤 새 Migration과 계약 버전으로 확장한다.
HTTP 202와 accepted만으로 광고 생성 완료를 표시하지 않는다.

## 오류·시간·보안

처리 오류는 `{error:{code,message,fields}}`이며 fields에는 정해진 필드명만 담는다.

| HTTP | code |
|---|---|
| 400 | INVALID_QUERY |
| 401 | AUTHENTICATION_REQUIRED (WWW-Authenticate: Bearer) |
| 404 | STORE_NOT_FOUND, JOB_NOT_FOUND |
| 409 | IDEMPOTENCY_CONFLICT |
| 413 | REQUEST_TOO_LARGE |
| 422 | VALIDATION_ERROR, INVALID_SELECTION |
| 500 | INTERNAL_ERROR |
| 503 | SERVICE_UNAVAILABLE |

`/owner/` 성공·오류·미등록 404·메서드 405에 `Cache-Control: no-store`를 적용한다.
미등록 404·405 body는 FastAPI 기본 형식이다. 오류에 원문 입력·JWT·SQL·연결 문자열·내부 예외를 넣지 않는다.
Backend 접근 로그는 기존 고정 경로 라벨(`/unmatched`)을 사용해 매장·작업 ID와 입력을 기록하지 않는다.
Gateway·APM·프록시 로그와 캐시 우회는 Infra 활성화 검토 대상이다.

개발 HTTP 전체 제한은 JWT·본문 수신·DB를 포함해 12초다. 한 DB 작업은 acquire·권한 감사·조회/쓰기·commit·반납까지 기본 5초다.
내부 주입 시 DB 예산은 10초 이하, HTTP 예산은 12초 이하로만 조정할 수 있다. 취소 시 transaction을 rollback하고 사용자 문맥을 지운다.
공유 VM의 실제 지연을 측정해 활성화 전에 예산과 인덱스·쿼리를 검토해야 한다. #52 이미지 중계의 별도 예산을 변경하지 않는다.

운영 전 협의: 관리 권한 부여·회수 및 실제 사업주 확인, 요청 빈도·동시성·사용자별 작업 수·비용 한도,
실행기·결과 저장·성공 상태·외부 결과 대조, 보관·개인정보 삭제·Auth 계정 삭제와 FK RESTRICT 해소 절차.
이 후보를 운영 광고 생성 파이프라인의 완성으로 취급하지 않는다.
