# SNS HTTP 후보 어댑터

`app/services/sns_http.py`는 PR #76의 HTTP API를 소비하는 Backend 전용 후보다.
기존 #73의 `PublicationService`에 publisher로 주입한다. import나 앱 시작 시
연결되지 않으며 실제 Meta 게시·공유 환경 변경을 수행하지 않는다.

- `/instagram/publish`: 저장된 SendClaim만 전송하고 account_id, container_id,
  send_id, plan_hash를 모두 대조한다. published만 실제 media_id를 저장한다.
- `/instagram/reconcile`: POST를 사용하는 읽기 전용 조회다. PUBLISHED가 반환돼도
  실제 media_id를 합성하지 않는다. 기존 결과 저장본 복구가 먼저다.
- `/instagram/limit`: GET, 엄격한 정수와 remaining 계산을 확인한다.
- `/instagram/prepare`: 기존 PreparationService의 producer로 주입한다.
  아래 세 콜백을 모두 구성하기 전에는 사용할 수 없다.

서버는 승인한 HTTPS origin과 서비스 전용 토큰 공급자를 전달한다. 점주 JWT를
토큰 공급자로 연결하지 않는다. 리다이렉트·환경 프록시·쿠키·자동 재시도는 사용하지
않으며 응답 크기·전체 호출 시간을 제한한다. HTTP 비정상 응답은 본문의
media_publish_sent 값만으로 미전송으로 확정하지 않는다. 게시 중 응답 유실은
기존 영속 접수권을 unknown으로 유지하고 재전송하지 않는다.

준비 요청의 필수 주입 경계:

1. `prepare_source(lease, url_expires_at=...)`: 서버의 동결 입력과 현재 승인된
   이미지 URL을 로드한다. DB fencing token과 다른 prepare_call_id를 **미리 영속
   예약**하여 반환한다. 어댑터는 UUID를 임의 발급하거나 재사용하지 않는다.
2. `validate_prepare_request(lease, payload)`: 생산자 소유 스키마 검증과 현재 인가,
   승인 입력 content_hash 대조, URL 출처·만료·최소 수명 확인 후 True를 반환한다.
3. `decode_prepare_response(lease, payload, response)`: 생산자 소유 응답 검증기로
   PreparationReply를 만든다. execution_finished_at의 마감·시계 오차 검증,
   account·원본 인덱스·제외 근거·최종 caption·컨테이너 만료를 검증해야 한다.
   오류의 retryable 분류도 합의된 근거가 있을 때만 수행한다.

어댑터는 request_id/prepare_call_id를 먼저 대조하고, 반환된 내부 reply의
attempt/token/계정/items를 재검증하며 만료를 Backend 승인 만료로 제한한다.
기존 PreparationService의 recheck/retry_validator/validate_reply도 계속 필수다.

영속 prepare_call_id 예약 저장소·실제 생산자 검증기·URL 발급·서비스 자격증명
공급자의 런타임 조립은 이 파일만으로 제공되지 않는다. #76 신규 오류 코드와 시계
오차 정책이 승인되기 전에는 이를 자동 분류하거나 공개 Router에 활성화하지 않는다.
Migration 번호는 후속 정리에서 SNS 기본 202612110005, 후속 202612110006으로
확정했다. SQL 본문은 보존하며 #78의 기존 적용 번호를 유지한다. 공유 DB 적용은 별도다.

검증: Python 3.12의 `python -B backend/scripts/check.py`.
HTTP 시험은 MockTransport만 사용하며 Meta·LLM·R2에 접속하지 않는다.
