# 점주 결과 조회와 X-024 비게시 등록

개발 프론트에서 접수한 점주가 보관된 광고 문구와 이미지 세 장을 확인한다. X-024 등록은 검수된 Post와 보관 이미지의 바이트를 그대로 사용하며 결과는 `mode=archive`, `brief_applied=false`, `publish_eligible=false`로 표시한다.

## 결과 API

별도 개발 서비스의 진입점은 `uvicorn app.owner_result_dev:create_app --factory`이다. HTTPS 게이트웨이는 아래 GET 경로만 이 서비스에 연결한다. 점주 접수와 공개 조회, 공개 대표 이미지는 기존 서비스에서 처리한다.

| 요청 | 응답 |
| --- | --- |
| `GET /owner/stores/{store_id}/ad-jobs/{job_id}/result` | 확정 결과의 문구, 해시태그, 이미지별 같은 출처 경로. 접수만 된 작업은 HTTP 200과 `confirmed_result: null`. |
| `GET /owner/stores/{store_id}/ad-jobs/{job_id}/result/assets/{asset}` | 확정 revision의 `sns_final` (PNG), `app_thumbnail` (JPEG), `landing_image` (PNG). 미확정 또는 다른 매장의 작업은 HTTP 404. |

확정 결과의 긴 게시글은 `confirmed_result.instagram_caption`으로 반환한다. 저장된 v6z6 응답에서는
`post`를 이 필드로, 짧은 글을 `confirmed_result.short_post`로 매핑한다. 기존 결과와 X-024의
`short_post`는 `null`이며 화면에서 미준비로 표시한다. `landing_intro`, `hashtags`, `assets`는 기존
필드명을 유지한다. 조회에는 `confirmed_revision`의 결과를 사용한다.

Supabase JWT의 `sub`를 읽기 전용 DB 트랜잭션에 설정하고 활성 매장 권한을 확인한다. 인증이 없으면 HTTP 401을 반환한다. 이미지 조회는 제한된 함수에서 확정 revision의 메타데이터만 읽고 비공개 R2에서 받은 MIME·길이·SHA-256을 확인한다. 일시적 DB/R2 오류는 HTTP 503으로 반환한다. 응답에는 `Cache-Control: no-store`를 설정한다.

- `/etc/quokka-owner-result/owner-result-db.env`의 `OWNER_RESULT_DATABASE_URL`은 `quokka_ad_result_reader_login` 전용이다. 개발 Supabase에 `verify-full`로 연결하며 같은 디렉터리의 `supabase-ca.pem`을 사용한다.
- `OWNER_RESULT_R2_CONFIG_FILE`은 `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`를 담은 서비스 전용 파일을 가리킨다. 개발에서 결과 전용 버킷 `quokka-dev-ad-results`에 제한된 읽기 자격증명을 사용한다.
- `quokka_ad_result_reader`는 컬럼 단위 SELECT와 이미지 메타데이터 함수 실행만 사용한다. 저장 영수증 원문은 조회할 수 없다. 접수 계정과 executor, 등록 계정은 별도로 유지한다.

## 비게시 등록

승인된 작업은 운영자가 내부 `X024ArchiveReview.register(actor, store_id, job_id, directory)`를 명시적으로 호출해 등록한다. HTTP 서비스에는 등록 경로와 등록 자격증명을 연결하지 않는다.

1. 등록 전용 LOGIN의 풀과 대상 작업에서 계산한 객체 키 세 개에만 GET·PUT을 허용하는 단기 자격증명을 준비한다. 입력 디렉터리에는 승인된 `final.png`, `app-512.jpg`, `landing.png`, `post-reviewed.json`을 둔다.
2. 서비스는 파일 해시와 승인된 접수 스냅샷, 현재 점주의 권한을 검사한다. 누락된 객체만 조건부로 올리고 다시 읽어 검증한 뒤, DB에서 결과를 한 번 확정한다. 일부 업로드만 완료된 경우 동일 키의 객체를 확인해 이어서 처리할 수 있다.
3. 결과·이미지를 점주 GET으로 확인한다. 결과 확정 전에 조회 가능한 결과는 없으며 확정 후 같은 요청은 재확정과 R2 요청 없이 반환된다. archive 검토 작업은 공용 게시 결과와 executor 또는 기존 worker의 실행 대상으로 들어가지 않는다.

## Migration 순서

PR #66까지의 선행 Migration을 적용한 새 환경에서 아래 순서로 검증한다.

| 순서 | 파일 | 목적 |
| --- | --- | --- |
| 1–3 | `202612100001_ad_execution_candidate.sql`, `202612100002_ad_revision_workflow.sql`, `202612100003_ad_execution_hold_reasons.sql` | #69 실행 기록과 revision |
| 4 | `202612100004_ad_owner_result_reader.sql` | 결과 전용 역할과 RLS |
| 5 | `202612110000_archive_sources.sql` | #69 Archive 입력 등록 |
| 6 | `202612110001_ad_owner_result_assets.sql` | 확정 이미지 메타데이터 함수 |
| 7 | `202612110002_ad_x024_archive_review.sql` | 비게시 등록과 실행 차단 |
| 8 | `202612110003_archive_dispatch.sql` | #69 Archive 입력 실행 승인 |

개발 DB에 적용된 결과 조회·이미지·비게시 Migration 세 파일의 번호와 본문을 보존한다. #69의 Archive 입력 파일은 결과 이미지 파일과 `202612110001`이 겹쳐 이 브랜치에서만 `202612110000`으로 번호를 옮겼다. Archive 입력과 dispatch는 X-024 비게시 등록과 별도 흐름이다.

찬혁님과 병합 전에 Archive 입력 SQL의 환경별 적용 이력과 빈 번호 사용 여부를 대조한다. `202612110001`로 Archive 입력 SQL을 실행한 환경이 있다면 해당 이력과 SQL 내용부터 확인하고 그 환경의 정리 순서를 합의한다. 공유 DB 이력 정리와 적용은 별도 작업이다.
