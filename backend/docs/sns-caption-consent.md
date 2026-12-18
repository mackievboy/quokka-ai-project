# SNS 최종 캡션·JPEG 동의 연결 후보

기준: #124 `ab0bd39fb6d4f81a873dfbc62affbfd9217171a1`의 후속 로컬 구현.
목적은 점주가 미리 본 최종 캡션과 JPEG를 승인 이력에 연결하고, 다른 prepare 응답의 게시를 막는 것이다.
Backend·Frontend·LLM·Infra 협의 대상인 후보이며 공유 명세나 배포 정책의 확정을 의미하지 않는다.

## 화면과 API 연결

모든 경로의 앞부분은 `/owner/stores/{store_id}/ad-jobs/{job_id}/instagram`이다.
점주 JWT와 해당 매장 권한이 필요하고 응답은 no-store다.

1. 기존 `/publish-asset`으로 확정 SNS PNG에서 게시 JPEG를 등록한다.
2. `GET /consent-preview`: 서버가 현재 확정 결과·JPEG를 읽고 LLM `/instagram/preview`로
   최종 caption을 만든다. caption·caption_sha256·preview_hash·revision·sns_attempt·asset_id·
   image_sha256·source_png_sha256·valid_until·preview_uri를 반환한다. ETag도 preview_hash다.
   이 단계는 승인이나 Meta 호출을 하지 않는다.
3. 화면에 최종 caption과 preview_uri의 JPEG를 보여 준 뒤 점주에게 동의를 받는다.
4. `POST /consent`: 빈 본문, `If-Match: "<preview_hash>"`, `X-Instagram-Posting-Scope: single-and-regional-carousel`로 요청한다. 이 동의는 단건과 같은 지역의 다른 매장과 함께 하는 묶음 게시를 모두 포함한다. 서버가 미리보기를 다시
   구성하고 같은 해시인지 확인한 뒤 승인과 캡션 snapshot을 한 트랜잭션에 저장한다.
   201과 approval_id·caption_sha256·preview_hash·valid_until을 반환한다. 같은 요청은 같은 승인 ID를 재사용한다.
   계정·문구·이미지 URL·asset ID·승인자·리비전은 클라이언트에서 받지 않는다.
5. 기존 `POST /prepare`가 승인된 입력으로 Meta 컨테이너를 준비한다. 응답 caption은 저장된 원문과
   정확히 같아야 한다. 공백·LF/CRLF·문장 변경도 거절하며 새 게시 plan을 만들지 않는다.
6. 기존 조회와 `POST /approve`의 If-Match plan hash 절차를 유지한다. approve는 실제 게시 단계다.
   claim 직전에도 승인·캡션·현재 확정 결과·입력·멤버십·만료를 다시 검사한다.

기존 prepare/approve 경로의 의미는 바꾸지 않았다. Frontend에는 2~4의 사전 동의 단계가 추가되어야 한다.
캡션 없는 이전 승인이나 이전 plan을 새 동의로 자동 변환하지 않는다. 해당 상태는 게시를 차단한다.
준비 이후 동일 SNS 시도의 재승인·자동 재시도 정책은 기존 차단 규칙을 유지한다.

## 저장과 실패 처리

`202612180002_sns_caption_consent_candidate.sql`은 기존 approvals와 별도 불변 caption_consents를 연결한다.
원문, UTF-8 SHA-256, 조립 입력 지문, 미리보기 지문, 승인 당시 소스를 저장한다.
미리보기 지문에는 actor·서비스 계정·매장·작업·리비전·SNS 시도·PNG/JPEG·입력·캡션·만료가 포함된다.
Unicode 정규화나 승인 후 공백 정리는 하지 않는다. 만료는 기존 영업 일정의 종료 시각을 사용한다.

동의 발급은 별도 approver login의 제한된 함수만 사용한다. 일반 점주·publisher에는 승인 INSERT를 주지 않는다.
publisher에는 snapshot 조회와 현재 소스 확인 함수만 추가한다. FORCE RLS와 불변 trigger를 적용하고,
양쪽의 정확한 역할·컬럼·함수 권한 감사도 해당 모드에서 수행한다.
발급 시 계정/소스 잠금 뒤 멤버십·확정 리비전·원본과 완료 JPEG·영업·메뉴를 재검증한다.
HTTP 대기 동안 DB 트랜잭션을 유지하지 않는다.

preview 도중 또는 동의 직전에 입력이 바뀌면 거절한다. 다른 점주/매장의 리소스는 404,
이전 미리보기 해시·동의 내용 변경은 409, DB/LLM 설정·연결 장애는 503으로 처리한다.
이미 받은 준비 응답이 승인 내용과 다르면 해당 plan·컨테이너/추적 정보를 거절 이력으로 남기고
시도는 unknown으로 보존한다. 이를 게시·재시도 허가로 사용하지 않는다.

## 적용 순서와 복구

- 사전 조건: #114 → #120 → #122 및 #123/#124, 확정 결과 Schema와
  `ad_execution.owner_result_assets`까지의 선행 Migration을 대조한다.
- 번호 202612180002와 실제 카탈로그·기존 이력의 충돌 확인은 Infra 리뷰 후 수행한다.
- 새 API는 `SNS_CAPTION_CONSENT_ENABLED` 기본 false다. 켤 때는 기존
  `SNS_PUBLISH_ASSETS_ENABLED=true`, 별도 approver DSN/CA, 서비스 계정 ID와 LLM TLS/서비스 토큰 설정이 필요하다.
  Meta 게시 플래그와 별도이므로 동의만으로 게시가 활성화되지 않는다.
- **Migration의 추가 grants는 이전 exact audit와 호환되지 않는다.** SNS 요청을 중지한 상태에서
  Migration과 호환 runtime을 함께 전환하고, 승인 경로와 Frontend를 검증한 뒤 활성화한다.
  approver DB/ApprovalLifecycle은 caption_consents=True, publisher는 새 snapshot 감사 모드여야 한다.
- 실패 시 기능을 끄고 승인·준비 이력을 보존한다. 캡션 대조를 끄거나 기존 이미지로 되돌려
  게시를 계속하지 않는다. 이력 삭제·DDL 되돌리기·추가 grants 제거를 자동 복구로 제공하지 않는다.

기존 #117/#124 R2 저장 계약 불일치, VM 배포, 실 계정 권한과 실제 게시 검증은 별도다.
이 작업에서 공유 DB/R2/Meta 설정·운영 데이터를 변경하거나 배포하지 않았다.

## 검증

- 변경 전 Backend 전체: 817 tests, OK.
- 변경 후 Backend 전체: 827 tests, OK. network none 컨테이너에서 2026-12-18 재실행했다.
- 새 unit/API 시험: 모의 LLM preview, 빈 본문/If-Match, actor·소스·문구 변경, Meta 미호출,
  캡션 없는 승인 차단, 거절된 컨테이너 보존과 기본 비활성화.
- LLM #121 `f123847`의 실제 ASGI 응답을 합성 Meta로 캡처한 fixture 3종을 사용했다.
  한글·여러 줄, 공백 정리·해시태그 없음, UTC→KST·해시태그 5개 정상 응답이 일치하고,
  공백/LF→CRLF/문장 추가 9종은 OwnerInstagram에서 차단한다. 모두 publish 호출 0회다.
- `python -B -m unittest discover -s tests -q`를 backend/에서 실행한다. 별도 DB 스크립트와 구분한다.
- `python -B backend/scripts/test_sns_caption_consent_postgres.py --bin-dir <PostgreSQL bin>`:
  새 localhost TLS PostgreSQL에서 선행 SNS/자산 회귀와 새 Migration rollback·제한 역할·동시 승인·
  UTF-8 원문 저장·caption 변경 SQL save 차단·변경된 리비전의 claim 차단·거절 응답 이력·RLS·권한 확대 감사를 통과했다.
  엔진 완료 상태는 관리자 합성 fixture이고 생성 엔진 실행 검증이 아니다.
- Docker에서 network none, 읽기 전용 소스, 제한 사용자로 실행했다. 임시 DB는 종료했다.
  실제 OpenAI·LLM 네트워크·Meta·R2·VM 및 Frontend E2E는 수행하지 않았다.
- 별도 읽기 전용 보안 리뷰에서 중요한 차단 이슈는 보고되지 않았다. 리뷰어는 테스트를 독립 재실행하지 않았다.

리뷰 대상: 유찬혁(Backend/보안·DB), 채윤휘빈센트(Frontend 단계·경로/DTO),
김현경(LLM preview/prepare 문구 계약), 김민협(Migration·역할·배포/복구).
