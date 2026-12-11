# SNS 게시 직전 영속 기록 후보

PR #72 이후 Backend 소유 범위에서 준비한 내부 구현이다. `shared/`의 확정 계약이나 실행 가능한 SNS 통합을 의미하지 않는다. 기존 `main`의 광고 접수 Migration을 사용하며, 아직 머지되지 않은 #69의 실행 스키마에 의존하지 않는다.

## #74 반영 보완

검토 기준은 #74 `1b513c5`의 문서와 Backend/Infra 동의다. Backend/Supabase만 변경하고, 실제 LLM HTTP·Meta code 목록·공통 wire 계약은 단독 확정하지 않는다. 생산자는 Backend 시스템 작업, 소비자는 향후 LLM 준비/게시 어댑터다. Backend 보안은 Migration·불변 증빙·권한, LLM은 요청/응답 연결·실제 종료 증명·사진 오류 분류, Infra는 TLS·timeout·재전송 차단·시계, Frontend는 최종 글/사진 제외 시 승인 범위를 리뷰한다.

### 성공 기록의 원자성과 기존 증빙 복구

`record_result`는 결과 증빙 INSERT와 해당 요청 상태/media_id 갱신을 같은 transaction으로 커밋한다. 서비스가 별도의 complete transaction을 호출하지 않는다. 갱신 전 실패는 증빙도 rollback하며, COMMIT 응답 유실 후에도 이미 published인 요청을 unknown으로 되돌리지 않는다.

이전 구현에서 성공 증빙만 커밋되고 sending/unknown/published_id_unknown으로 남은 요청은 `recover`가 request/send_id/계획 해시·계정/컨테이너·payload fingerprint를 검증해 같은 media_id로 복구한다. 상충하는 media_id는 오류로 남기며 임의 선택하지 않는다. `reconcile`은 외부 조회 전에 이 복구를 수행하므로 재시작 뒤에도 재전송이나 Meta 조회 없이 published를 회복한다. 실제 성공 증빙이 없는 PUBLISHED 관찰은 기존대로 published_id_unknown이며 외부 ID를 추측하지 않는다. Migration·권한·공통 상태명 변경은 없다.

### 열린 PR 재확인과 미확정 계약

#73·#74·#70 및 관련 열린 Image/LLM PR을 대조했다. 기존 재승인 원칙, 단계별 상태 구분과 원시 ledger/token/signed URL 비노출 원칙은 유지한다. Frontend는 #74에서 short_post 80자·공통 grapheme 검증·승인 후 변경 재검사·프로필 안내 보류에 동의했고 수정 태그 0~5개를 제안했다. 기존 저장본을 자동 생성/절단/승인하는 변경은 하지 않는다. 상세 필드/검증 벡터·수정 글의 내용 검증 책임은 아직 공통 계약에 확정되지 않았다.

Backend도 수정 태그 최소 0개 제안에 동의했으며, 응답/attempt 상관관계·원격 종료 증빙·인가된 재승인 조회 모델은 [#74 후속 협의 댓글](https://github.com/mackievboy/quokka-ai-project/pull/74#issuecomment-7609971581)에 구체안으로 남겼다. LLM 응답 스키마·공통 DTO/검증 규칙은 합의 없이 변경하지 않는다.

준비 attempt의 원격 종료 증빙 형식, 게시/대조 응답의 account_id·attempt별 상관관계 필드, 정상적인 재승인 필요와 응답 유실을 구분하는 인가 조회 DTO/version/allowed_actions는 미확정이다. 이 내부 자료형/원장 전체를 점주 API로 노출하거나 새로운 상태명을 단독 확정하지 않는다. 관련 PR에 구체안을 요청하고 LLM/Frontend 합의 후 별도로 구현한다.

DB preparations.ended_at은 Backend 상태 전이를 기록한 시각이며 원격 실행 종료 시각이 아니다. 960~1,020초 사이 응답 수신만으로 960초 마감 준수 또는 위반을 판정하지 않는다. 예를 들어 980초에 받은 응답이 실제로 950초에 하위 작업 정리까지 끝났을 수 있다. 실제 연동은 동일 attempt의 신뢰된 종료 증빙·Backend 수신 시각·DB 기록 시각을 구분하고 필수 validate_reply 검증기가 deadline 준수를 확인해야 한다. wire 증빙이 합의되지 않은 상태에서 로컬 시각으로 대체하지 않으며 실제 어댑터는 여전히 비활성이다.

- `SendClaim.authorization()`은 저장된 계정·컨테이너·계획 해시·전송 token을 제공한다. 내부 `send_id`는 기존 DB `send_token`과 같다. publisher는 이제 plan만이 아니라 claim 전체를 받는다. 실제 wire 필드명·정규화는 공통 계약에서 정한다.
- `PublishReceipt`는 모든 결과의 계정·컨테이너·send_id·plan_hash를 대조한다. 구조/바인딩 불일치·알 수 없는 응답·응답 유실은 기존 unknown 경로다. `RemotePublication`도 같은 계정/컨테이너를 확인한다.
- 내부 per-call 결과는 published / already_published / uncertain / not_sent / rejected로 구분해 새 `sns_publish.results`에 추가 전용 저장한다. `media_publish_sent=false`는 이번 호출 한정이다. `get().last_call_result`로 증빙을 확인할 수 있다. 요청의 기존 상태 이름은 바꾸지 않았다. not_sent/rejected 이후에도 요청은 보수적으로 unknown에 남고 자동 재게시하지 않는다. 이를 공통 DTO의 새 상태로 해석하지 않는다.
- rejected는 서버가 제공한 검토된 `rejection_validator`가 True로 확인해야 한다. 실제 Meta code/subcode 목록은 아직 없다. validator 미설정·부정·비동기 반환이면 unknown으로 처리한다. 가짜 code 목록을 만들거나 4xx 전체를 거절로 간주하지 않는다.
- `PublicationService`는 서버의 `allowed_accounts` tuple을 필수로 받는다. 저장 전 계정을 검사하고, claim 시 제거된 계정은 기존 blocked/NOT_AUTHORIZED로 막으며 게시 직전에도 방어적으로 확인한다. 게시/대조 timeout의 설정 상한은 #74의 초기 검증값 180초다.
- 제외 원인은 image_rejected만 허용한다. 확인된 사진 자체 문제의 분류는 LLM 소유 어댑터와 최종 승인 검증기가 담당한다. container_error/container_wait_timeout은 사진 제외로 성공 계획을 만들 수 없으며 준비 전체를 중단해야 한다.

### 준비 수명주기

`sns_preparation.py`는 게시 전의 준비 호출을 별도 내부 ledger로 다룬다. 기본 앱/HTTP/큐/기존 worker에 자동 연결하지 않는다.

1. `PreparationSpec`에 요청 UUID·계정·순서 있는 승인/자산 항목·승인된 문구/선택 입력의 content_hash·허용 만료를 넣는다. 입력 원문이나 signed URL 대신 fingerprint와 승인 참조를 저장한다. hash 자체가 승인이나 인증은 아니다. 서버의 검증된 승인 원본에서만 생성한다.
2. `PreparationRepository(publications, budgets=PreparationBudgets(...))`를 만든다. 기본 개발 검증값은 LLM 종료 960초, Backend timeout 1,020초, lease 1,200초, URL 최소 잔여 1,200초, 새 Meta 요청 중단 여유 60초다. 모두 함께 설정할 수 있으며 repository/service의 설정이 달라지면 거부한다.
3. `PreparationService(repository, producer, recheck=..., retry_validator=..., validate_reply=..., budgets=...)`를 만든다. 세 정책 callback은 async이고 5초 예산 안에 엄격한 True를 반환해야 한다. 테스트용 항상 True를 운영 대체로 쓰지 않는다.
   - recheck: 취소·계정·현재 권한/승인·최종 입력·같은 JPEG 자산·URL/할당량을 확인한다. 최초와 재준비 모두 begin 전/외부 호출 직전에 수행한다. DB도 별도로 승인과 현재 매장 입력을 검사한다.
   - validate_reply: 실제 생산자 응답 검증, 확인된 사진 제외 사유, 최종 포함/캡션의 승인 범위를 확인한다. 범위를 벗어나면 재승인 전 저장·게시하지 않는다.
   - retry_validator: 원격 오류 code만이 아니라 URL/원본 검증·계정·원인 증빙으로 준비의 일시 실패를 판단한다. 사진 내용/권한 오류를 자동 재시도 대상으로 만들지 않는다.
4. execute는 begin의 새 attempt/token·절대 deadline/timeout/lease를 먼저 커밋하고 producer.prepare(lease, url_expires_at=...)를 한 번 호출한다. 실제 URL 발급·이미지 전달·HTTP 인증은 미연결이다. producer는 실제 LLM 호출의 960초 전체 종료와 하위 작업 정리를 지켜야 한다. Backend timeout은 원격 종료 증명이 아니다.
5. 완전하게 검증된 `PreparationReply`만 finished로 기록한다. 이전 준비가 finished/retryable이고 같은 입력·현재 승인 검사를 통과한 경우에만 `retry=True`로 새 attempt 2·새 fencing token·새 lease를 만들 수 있다. 이전 lease 연장/재사용, 세 번째 시도, running/unknown의 lease 만료만을 근거로 한 회수는 금지한다. execute가 자동 재호출 루프를 돌지는 않는다.
6. 응답 유실·timeout·취소·검증 실패는 unknown 또는 이미 커밋된 running으로 남는다. 준비가 공개 게시하지 않았다는 사실과 원격 실행이 종료됐는지는 구분한다. 실제 원격 종료는 callback 계약과 별도 증빙 없이 추정하지 않는다.
7. 늦은 올바른 응답은 preparation_observations에 보존하지만 기존 terminal 결과·새 attempt를 덮지 않고 게시에도 쓰지 않는다. 성공한 현재 준비의 계획만 materialize가 기존 save로 넘겨 승인·권한·입력을 다시 검사한다. 준비 기록과 최종 계획 저장은 분리돼 있어 중간 프로세스 손실 시 새 준비를 자동 실행하지 않는다.

### Migration/적용 한계

기존 Migration을 수정하지 않고 `202612110006_sns_publication_followup.sql`을 뒤에 추가한다. 기존 candidate의 오래된 container_error/container_wait_timeout 제외 행이 있으면 새 CHECK 적용을 실패시키므로, 임의 재분류하지 말고 적용 전에 별도 이력 검토가 필요하다. 신규 결과/준비/관측 테이블과 trigger는 sns_publish 안에만 두며 기존 public 업무 테이블에 새 trigger·권한을 추가하지 않는다. 공통 요청 상태명·전이의 변경은 후속 협의다.

실제 승인 등록·최종 캡션 승인 범위·Meta code 검토 목록·공통 API 계약·서비스 인증·프록시 재전송 차단·NTP·실제 LLM HTTP 조립은 여전히 별도 준비 항목이다. #74 문서 승인이나 이번 내부 코드 보완을 실제 게시/DB 적용 승인으로 해석하지 않는다.

## 구현 범위

- [서비스와 내부 자료형](../app/services/sns_publication.py): 준비 결과 검증, 저장, 한 번의 전송 의도, 읽기 전용 결과 대조.
- [SQL 저장소](../app/services/sns_publication_sql.py): 별도 시스템 역할 검사, 승인·현재 매장 데이터 재검사, 트랜잭션과 조건부 상태 변경.
- [Migration 후보](../../supabase/migrations/202612110005_sns_publication_candidate.sql): 승인 스냅샷, 요청, 원본별 포함·제외 항목, 상태 이력. [권한 검토](../../supabase/policies/sns-publication-candidate.md)와 함께 리뷰한다.

HTTP Router, 작업 큐, 실제 LLM 어댑터, 승인 등록 API 및 운영 환경 설정은 연결하지 않았다. 기존 앱을 실행해도 이 게시 흐름은 활성화되지 않는다. 공통 계약·다른 담당자 소스는 변경하지 않았다.

## 저장과 전송 순서

1. 별도로 인가된 서버 절차가 승인 스냅샷을 등록해야 한다. 생성 완료나 사용자 입력만으로 승인하지 않는다. 현재 등록 절차는 미구현이며 테스트에서만 관리 연결로 가상 승인을 넣는다.
2. 향후 LLM 준비 단계가 이미지 준비 완료 후 최종 대상을 정하고, 해당 대상과 캡션을 대조한 뒤 최종 컨테이너를 만든다. 이 단계는 아직 `media_publish`를 호출하면 안 된다.
3. Backend `prepare`는 전체 원본 순서, 최종 포함 인덱스/순서, 제외 사유, 항목별 `approval_id`, `store_id`, `job_id`, 승인 `revision`/`sns_attempt`, 이미지 식별자와 SHA-256, 입력 스냅샷 SHA-256, 최종 캡션 전문, 계정/컨테이너 ID, 만료 시각과 전체 계획 해시를 원자적으로 저장한다.
4. `send`는 저장된 요청을 잠그고 포함 대상의 승인·매장 권한·현재 입력을 재검사한다. 통과하면 전송 토큰과 `sending`을 **먼저 커밋**한다. 이후에만 같은 저장 계획을 `PreparedPublisher.publish`에 전달한다. 네트워크 호출 중 DB 트랜잭션을 유지하지 않는다.
5. 확실한 게시물 ID를 받으면 토큰·계획 해시를 대조하여 `published`로 기록한다. 응답 유실·취소·결과 저장 실패는 `unknown`으로 처리한다. 이 기록조차 실패하면 이미 커밋된 `sending`이 재전송을 막는다.

원본은 1~10개이고 포함·제외 인덱스는 정확한 분할이어야 한다. 최종 포함 순서는 최초 입력 순서를 유지한다. 여러 원본 중 하나만 남는 경우를 파생 정보로 구분한다. 문구 길이와 저장 크기는 Backend에서도 제한하지만 캡션 내용과 최종 이미지의 의미적 일치 검수는 LLM의 책임이다. 해시 자체는 승인이나 내용 검수의 증거를 만들지 않는다.

## 상태·멱등성·동시성

### 병합된 #74 후속 반영

`main`의 #74 병합본 `53b1353`을 기준으로 준비 응답의 Meta 컨테이너 만료와 `PreparationSpec.valid_until` 중 이른 시각을 최종 계획에 적용한다. 이 정규화는 승인 정책 검사·응답 증빙 저장·계획 해시 계산 전에 수행한다. 더 이른 Meta 만료는 연장하지 않으며, 계정·요청·원본·attempt 바인딩 검증도 유지한다. 최종 저장 단계에서는 기존 DB 승인별 기한과 현재 인가를 다시 검사한다.

제외 항목에는 `http_status`, `meta_code`, `meta_subcode`를 함께 직렬화해 불변 계획 JSON과 준비 응답 증빙에 저장한다. HTTP 상태는 100~599, Meta 코드는 비음수 32비트 정수만 허용하며 bool·문자열·원시 오류 본문은 받지 않는다. 기존 저장본은 없는 필드를 추가하지 않아 계획 지문을 유지한다. 코드 보관 자체는 사진 제외 허가가 아니며, 허용 코드 목록과 승인 범위는 주입된 검증 정책이 확인한다. 실제 어댑터 연결 전에는 합의된 wire의 필수/null 규칙을 적용해야 한다.

응답 바인딩, `prepare_call_id`, `execution_finished_at`의 의미는 병합된 `llm/docs/instagram-publish-proposal.md`를 따른다. 실제 HTTP 어댑터·공통 wire 스키마는 이 후보에 추가하지 않았다. 시계 허용 오차, 검증 규칙 제공 방식, 재승인 조회 DTO/version/allowed_actions는 별도 협의가 남아 있다.

이번 변경은 Backend 424개·ComfyUI Mock 7개·pip check를 통과했다. 새 localhost TLS PostgreSQL에서 24시간 Meta 만료를 30분 승인 기한으로 제한한 계획의 저장·해시와 제외 코드 3개의 조회 일치를 확인했다. 이 신규 사례의 게시 호출은 0건이며 기존 SNS·공개/이미지/점주 회귀도 통과했고 임시 서버를 종료했다.

| 상태 | 의미와 다음 동작 |
|---|---|
| `prepared` | 계획 저장 완료. 재검사 후 `sending` 또는 `blocked` |
| `blocked` | 승인 회수·권한 상실·입력 변경·새 승인·만료. 전송하지 않음 |
| `sending` | 전송 의도 커밋 완료. 프로세스 재시작으로 회수하거나 재전송하지 않음 |
| `unknown` | 외부 결과 불명. 같은 계정/컨테이너의 읽기 전용 대조만 허용 |
| `published_id_unknown` | 같은 컨테이너의 `PUBLISHED` 관찰. 게시물 ID를 추측하지 않음 |
| `published` | 실제 게시 응답의 게시물 ID까지 기록 완료 |

같은 요청 ID·같은 계획은 재조회하고, 같은 ID·다른 계획은 충돌한다. 계정/컨테이너와 포함된 계정/작업/승인 revision/attempt에 DB 고유 제약을 적용한다. 다른 요청 ID로 바꾸어 같은 승인을 재게시할 수 없다. 제외된 원본은 이 고유 제약을 소비하지 않는다. `blocked` 또는 불명 요청의 포함 승인도 자동 해제하지 않으며, 해제·재승인·수동 복구 정책은 후속 협의 대상이다.

최대 10개 원본에 대해 신규 스키마의 제한된 `lock_sources` 함수가 승인·관련 업무 행을 잠그고, 전송 의도 커밋까지 검사 결과를 유지한다. 신규 승인 등록은 계정/작업별 advisory lock으로 직렬화한다. 등록 절차가 여러 승인을 한 트랜잭션에서 다룰 때 같은 계정/작업 순서로 잠가야 한다. 교착·시간 초과는 롤백하고 게시하지 않는다. 기존 업무 테이블에 트리거를 추가하지 않는다.

커밋 이후 권한 회수나 내용 변경은 이미 진행 중인 외부 요청을 취소한다고 보장할 수 없다. 네트워크 전송 전에 죽어도 `sending`이 남을 수 있으므로 성공 횟수를 보장하는 구현이 아니다. 자동 재전송을 막아 중복 게시 위험을 줄이는 경계다. `FINISHED`/`ERROR`/`EXPIRED` 조회만으로 재게시를 허용하지 않는다.

## LLM 담당자에게 요청할 후속 변경

1. 게시 연동을 준비와 실제 전송으로 분리한다. 준비 결과는 최초 입력에 결합된 최종 포함/제외, 최종 검수 캡션, **그 캡션으로 생성한 최종 컨테이너**, 서비스 계정 ID와 만료 조건을 반환한다.
2. Backend 저장·재검사·전송 의도 커밋 후 허가된 같은 컨테이너만 게시한다. 게시 단계에서 컨테이너·캡션·순서·입력을 재구성하거나 부분 실패를 다시 결정하지 않는다.
3. 실제 게시물 ID와 동일 계정/컨테이너 읽기 전용 대조를 지원한다. 결과 불명 상태에서 새로운 컨테이너로 자동 재시도하지 않는다.

실제 wire 필드·버전·인증·요청/응답 제한·전체 Timeout·계정 허용 목록·전송 허가 방식·이미지 URL 수명은 생산자/소비자가 함께 협의한 뒤 `shared/contracts/`에 반영해야 한다. 이 문서의 Python 자료형을 그대로 공통 스키마로 복제하지 않는다. 승인 등록은 서버가 작업/이미지/원본/입력 해시 및 revision/attempt의 진위를 검증하고, 최종 캡션 변경에 재승인이 필요한 범위도 확정해야 한다. 이 절차 전까지 실제 게시 어댑터를 연결하지 않는다.

## 검증

Python 3.12의 기존 Backend 환경에서 다음 명령을 사용한다. 실서비스 `.env`, Meta, LLM, R2 및 공유 DB를 사용하지 않는다.

```powershell
python -B backend/scripts/check.py
python -B backend/scripts/test_sns_publication_postgres.py --bin-dir <기존-PostgreSQL-bin>
```

단위 검증은 순서·분할·해시·저장 실패·취소·불명 결과·조회 전용 대조를 다룬다. DB 검증은 새 localhost TLS 클러스터에서 기존 공개/이미지/점주 회귀를 먼저 실행한 후, 별도 제한 로그인으로 원자 저장·동시 요청·전송 전 커밋·재시작·승인/권한 회수·입력 변경·만료·행 잠금·권한 확대 차단을 검사한다. 이 PC에서는 기존 런처의 `initdb` 30초 제한을 초과하여 실행 시에만 subprocess 초기화 한도를 120초로 늘렸다. 공통 런처 파일은 수정하지 않았다.

운영/Supabase 적용, 실제 승인 등록, 실제 LLM 준비/게시 통합과 운영 SNS 시험은 수행하지 않았다. ERD·보안 문서·공통 계약 최종 반영은 관련 리뷰 후 별도 승인 범위에서 진행한다.

## 이번 보완 검증 결과 (2026-12-11)

Python 3.12.10: Backend 418개(SNS 단위 32개 포함), ComfyUI Mock 7개, pip check 통과. 새 localhost TLS PostgreSQL에서 후속 Migration rollback, 전송 전 커밋, 계정 차단, 미전송/거절 증빙, 준비 attempt·새 fencing·시한·늦은 응답 보존·unknown/세 번째 시도 차단 및 기존 공개/이미지/점주 회귀를 검증했고 임시 서버를 종료했다. 실제 LLM/Meta/R2·공유 DB·배포는 수행하지 않았다. 기존 TestClient deprecation 경고는 남아 있다.

복구 리뷰 보완 후 Backend 421개(SNS 단위 35개)·Mock 7개·pip check를 재검증했다. 격리 DB에서 상태 갱신 전 실패 시 증빙 rollback, 원자 COMMIT 응답 유실 후 known media_id 유지, 재시작 후 기존 split 증빙의 published/media_id 복구를 확인했다. 변조 fingerprint·다른 계정/token·상충 media_id는 복구를 거부하는 단위 검증도 추가했다. 기존 증빙 복구의 외부 게시/조회는 모두 0건이다. 기존 공개/이미지/점주·SNS 회귀도 통과했고 임시 PostgreSQL을 종료했다.
