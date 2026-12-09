# 대표 이미지 중계 개발 구현

2026-12-07. PR #51의 발급 클라이언트를 사용해 Backend가 R2 JPEG를 중계한다. 사용자 승인 범위에서 Backend·Supabase·공동 문서를 수정했다. 기본 앱과 Frontend 코드는 변경하지 않으며 전용 factory를 선택해야 경로가 등록된다.

## 변경과 책임

- HTTP·예산·최종 인가: `app/api/thumbnails.py`, `app/services/thumbnails.py`.
- 제한 DB 역할 조회: `app/services/thumbnail_sql.py`, `app/security/public_read_db.py`.
- HTTPS R2 GET·SigV4: `app/services/r2_reader.py`; 발급은 기존 `r2_issuer.py`를 사용한다. 새 의존성은 없다.
- 참조/RLS: [추가 Migration](../../supabase/migrations/202612070001_thumbnail_relay.sql). 기존 Migration 이후에 적용하며 공유 DB에는 아직 적용하지 않았다.
- 공통 계약: [공개 조회 §15](../../shared/contracts/public-read.md#15-대표-이미지-중계-전환안-2026-12-07). 상태별 의미는 이 계약을 따른다.
- Backend는 업로드·전처리·이미지 생성/디코딩을 구현하지 않는다. 신뢰할 수 있는 생산자가 저장 완료와 승인된 JPEG 메타데이터를 보증해야 한다. 원격 key의 덮어쓰기 금지도 생산자·Infra 검토 대상이다.

목록/상세는 선택한 매장들에 대해 RLS가 허용한 id/store_id를 한 번에 읽는다. R2 호출이나 이미지 수에 비례한 SQL을 추가하지 않는다. 중계는 짧은 DB 조회 → 발급 → R2 GET → 새 DB transaction의 최종 검사 순서다. 외부 HTTP 중 DB connection/transaction을 점유하지 않는다.

## Infra 설정과 전환 검토

전용 `app.thumbnail_dev:create_app`은 프로세스 환경만 읽고 지정 개발 Supabase 프로젝트만 허용한다. 생성 시 I/O는 없으며 startup에서 두 제한 계정의 실제 권한을 검사한다. 실패 시 startup을 중단하고 pool/client를 정리한다.

| 설정 | 의미 |
|---|---|
| 기존 DATABASE_URL / DATABASE_SSL_ROOT_CERT / DATABASE_POOL_* | 공개 JSON 제한 계정과 검증된 TLS·pool 설정 |
| 기존 PUBLIC_READ_CURSOR_* | 기존 공개 조회 설정과 동일한 cursor 서명 설정 |
| THUMBNAIL_DATABASE_URL | 별도 quokka_public_image_reader LOGIN 연결 문자열. TLS root는 기존 DB 설정 공유 |
| R2_ENDPOINT | Infra가 공급하는 HTTPS account S3 endpoint. 표준 32자리 account 호스트만 허용 |
| R2_BUCKET_NAME | 개발 bucket 이름 |
| R2_ISSUER_URL / R2_ISSUER_CA_CERT / R2_ISSUER_SERVICE_BEARER | [기존 발급 클라이언트 설정](r2-issuer-client.md). CA 읽기 전용 마운트와 호스트명 검증 유지 |
| THUMBNAIL_URLS_ENABLED | 정확히 true/false. 기본 false |
| THUMBNAIL_PUBLIC_ORIGIN | URL 활성화 시 필수인 외부 HTTPS origin. path/query/인증정보 없음. 요청 Host로 만들지 않음 |
| THUMBNAIL_MAX_BYTES | 메모리 보호용 개발 byte 예산. 기본 1048576, 설정 가능 범위 1..16777216 |

max bytes는 이 실행 환경의 자원 예산이며 이미지 서비스 전체의 파일 형식/해상도 계약 확정이 아니다. 이번 경로는 JPEG만 읽는다. 초과 시 공개 실패는 503이며 적격성 판정을 임의 404로 바꾸지 않는다.

기존 factory는 추가 컬럼 권한을 거부하므로 Migration과 새 factory의 전환 시점을 함께 잡는다. 비밀번호는 Migration에 없으며 Infra의 비밀 공급을 사용한다. [DB 적용·복구 검토](../../supabase/policies/public-read.md)를 먼저 확인한다. Gateway에는 새 GET 경로와 모든 상태/조건부 요청의 캐시 우회가 필요하다. Frontend가 HTTPS URL/null/실패 기본 이미지를 처리하는지 확인하기 전에는 플래그를 켜지 않는다.

Infra의 기존 안전한 로그 설정을 유지한 실행 대상으로 Uvicorn factory를 지정한다.

```text
python -m uvicorn app.thumbnail_dev:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000 --no-access-log
```

이 명령은 필요한 비밀과 Migration을 대신 준비하지 않는다. Gateway/DB 적용은 조율된 환경에서 별도로 실행한다. 원문 예외를 수집하는 APM·HTTP debug·proxy 로깅도 검토한다.

## 검증

저장소 루트에서 준비된 Python 3.12 환경으로 실행한다.

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_thumbnail_postgres.py --bin-dir <격리 테스트용 PostgreSQL bin 절대경로>
```

첫 명령은 Backend 363개, ComfyUI Mock 7개, pip check가 통과했다. 기존 Starlette TestClient deprecation 경고가 있다. 두 번째는 임시 localhost TLS PostgreSQL에서 기존 Migration/회귀 이후 새 Migration을 적용하고 실제 제한 로그인/RLS·컬럼 권한·복합 FK·불변 자산/철회·pool 반환을 검사했다. 기존 공개 조회 73페이지 정합성 검사도 통과했으며 임시 서버를 종료했다. 발급기/R2는 이 통합 검사에서 Mock이다.

공유 VM 다음 검증은 Infra와 진행한다: 가상 매장/JPEG 한 장의 중계 200·no-store·원본 길이/SHA 일치 → 철회 후 같은 URL 404·상세 null → 매장 비공개 후 이미지/상세 404. 교체·다른 매장 자산은 404, 의존 서비스 장애는 503으로 확인하고 Gateway 캐시 우회도 검증한다. 새 R2 서명 소비자의 실제 원격 연결은 아직 미검증이다.

서명 구현 근거: [AWS SigV4](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html), [Cloudflare R2 S3 API](https://developers.cloudflare.com/r2/api/s3/api/). SDK를 새로 도입하지 않고 고정 GET/UUID 경로에 필요한 범위만 구현했다. 운영 SDK 채택이나 추가 기능은 별도 검토한다.

검토 대상은 Backend/DB jins091125, Frontend mackievboy, Infra seolwoom이다. 사용자 승인으로 파일 작성은 진행했으며 공통 계약 활성화·공유 배포의 팀 검토는 별도다.

## 이미지 DB 조회 왕복 축소 (2026-12-08)

Infra는 `1721ebf`의 VM/Gateway에서 이미지 GET이 503/no-store이며 최초·최종 DB 조회가 각각 약 3초라고 보고했다. 발급 0.009~0.023초, 실제 R2 GET 0.29~0.43초는 성공했고, 최종 공개 상태·현재 대표 참조 재확인이 누적 DB 5초를 초과했다는 보고다. 이 VM 결과와 아래 Backend의 로컬 측정을 구분한다.

이미지 계정의 권한 감사만 최적화한다. 최초 신원/트랜잭션 확인은 독립 SQL로 유지하고, 두 번째 SQL에서 제한된 역할 집합과 권한 메타데이터를 함께 조회한다. 정확한 LOGIN/NOLOGIN 두 역할·권한 속성 조건이 맞지 않으면 메타데이터는 NULL이며 기존 오류 분류로 거부한다. Python에서도 기존 역할·최소 컬럼·소유권·쓰기·RLS/FORCE·메타데이터별 10,000행 상한 검사를 유지한다.

`audit_thumbnail_reader`는 6회에서 2회, 자산 조회를 포함한 `SQLThumbnailRepository.load`는 7회에서 3회 SQL로 줄었다. 한 이미지 GET의 최초/최종 조회는 합계 14회에서 6회다. 이 수치는 감사/자산 SQL 호출 수이며 transaction 시작·종료, pool acquire/reset, 최초 TLS 연결 비용은 별도다. 공개 JSON 감사 경로는 기존 6회를 유지하며 해당 경로의 동작은 변경하지 않는다.

권한 결과를 캐시하지 않는다. R2 이후 새 transaction에서 공개 자격·현재 참조를 다시 확인하고, 외부 HTTP 동안 DB lease를 반환하는 순서도 그대로다. 누적 DB 5초·전체 15초·발급/R2 예산, 200/404/503·no-store 계약은 변경하지 않는다. 첫 DB가 1초를 소비하면 최종 DB에 4초만 전달하는 회귀를 명시적 시계로 확인한다.

로컬 → 지정 개발 Supabase의 동일 이미지 제한 계정·단일 warm pool로 읽기 전용 측정한 표본은 변경 전 조회 2회 0.172/0.156초, 변경 후 조회 2회 0.125/0.094초였다. 발급은 Mock, R2는 실제 fixture bytes와 0.35초 지연으로 대체한 중계 검사는 0.688초 → 0.562초였다. 실제 R2·VM·Gateway 성능 검증이나 통계적 지연 보증이 아니다. 공유 fixture는 등록·미철회 상태로 유지했다.

Python 3.12.10에서 `backend/scripts/check.py`로 Backend 371개·ComfyUI Mock 7개·pip check를 통과했다. PostgreSQL 17.12의 새 localhost TLS 격리 DB에서는 결합 SQL이 과도한 역할/추가 상속일 때 메타데이터를 NULL로 억제하고, 추가 컬럼 권한·FORCE RLS 해제를 거부하는지 확인했다. 기존 공개 조회·동일 매장 FK·철회/복구/재전환 회귀도 통과하고 임시 서버를 종료했다. 기존 TestClient 경고는 남아 있다. 새 예산 회귀의 초기 시계 눈금 의존 실패는 명시적 시계로 보정했으며 최종 전체 검사는 통과했다.

VM에 같은 변경 커밋을 반영한 뒤 DB pool 대기/transaction·감사 SQL·자산 조회·반납과 최초/최종 누적 시간을 분리해 재측정하고 Gateway 200·길이/SHA를 확인한다. 여전히 5초를 초과하면 DB 연결 경로/지연 근거와 함께 Backend·Infra가 공통 예산을 재검토하며, Backend 단독으로 예산을 늘리지 않는다. Gateway 200 확인 후 별도 요청에 따라 철회한다.
