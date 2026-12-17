# 빈센트님 인계: v6z6 Backend 준비 현황

기준: 2026-12-16, 구현 커밋 08d5ff67c1dd207e9664ffdda2bbd51472f297fc.
이 문서는 찬혁님 부재 중 이어서 확인할 작업과 담당자 협의 항목이다.

## 현재 판단

Backend의 공식 검증 패키지 연결, Brief/Post 저장·확정 후보, Image HTTP 전송 후보와
로컬·격리 회귀 검증은 완료했다. **실제 Image 영수증 연결과 배포용 워커 조립은 미완료**다.
아직 최종 실행 이미지 digest, 새 Backend/Image 작업 ID, R2 객체 키, DB 마감을
발급·등록하지 않았다. v6z6 공동 시험이나 Frontend까지의 실제 결과 표시는 미검증이다.

내일 12/17 09–10시 자료 공유, 10–12시 시험, 점심 이후 APK 제작은 제안된 일정이다.
팀 참여와 실행 승인이 확인되기 전에는 확정 일정으로 취급하지 않는다.

## 코드·PR 위치

- #105: v6z6 워커·DB 저장 후보. 커밋 6006353d9ddb35e3a82ffd4798e7097308a147dc.
  브랜치 feat/backend-v6z6-worker-db, base feat/backend-rc2-private-runtime.
  https://github.com/mackievboy/quokka-ai-project/pull/105
- #106: 공식 wheel·조회 권한·영수증 기반 Post·HTTP 후보 후속 구현.
  브랜치 feat/backend-v6z6-live-connection, base feat/backend-v6z6-worker-db.
  https://github.com/mackievboy/quokka-ai-project/pull/106
- 두 PR 모두 인계 시점 Draft·미병합이다. 08d5ff6만 별도 가져오면 #105와 앞선 #106
  구현이 빠질 수 있다. 전체 branch와 base 의존성을 함께 확인한다.
- 로컬 작업 경로:
  C:\Users\jins0\Projects\quokka-ai-project\backend\.venv\v6z6-live-connection
- 루트 backend 브랜치의 기존 사용자 변경은 보존했다. 실제 자격증명·인증서·시험 입력은
  Git에 추가하지 않았으며 비공개 전달 경로를 사용한다.

## 지금까지 완료한 작업

### 공식 검증·입력·복구

- 공식 quokka-llm-contracts 0.1.0의 validate_request, validate_response, post_limits 연결.
- Image byte/post validation 0.1.0rc1 및 Pillow 11.1.0 사용. wheel 3개는 원본 SHA로 고정.
- 패키지·버전·intake manifest의 실제 LLM 모듈 pin 불일치 시 실행 전 차단.
- 원본의 매장·작업·revision·SHA·MIME·실제 디코딩·치수·픽셀 대조.
- 새 생성에서는 현재 메뉴·가격·장소·시간·프로모션과 동결 입력의 일치 여부 확인.
  실제 current_input 공급자는 아직 미연결이며 아래 협의가 필요하다.
- 동일 Image ID 조회는 read 권한과 저장 입력 대조를 유지한다. 응답 유실 뒤 가격이
  바뀌거나 새 생성 권한이 없어져도 읽기 권한이 있으면 기존 ID를 대조할 수 있다.
- 전송 전 확정된 입력 거절은 해당 lease를 확인해 held로 처리하고 workflow 슬롯 반환.
  전송 여부 불명·응답 유실·소스 I/O 실패·결과 수신 후 DB 오류는 unknown 유지.

### 워커·DB 저장 후보

- legacy/RC2와 v6z6 큐·claim·대조 경로를 구분하고 지정한 한 작업 binding만 실행하도록 준비.
- 같은 revision의 전체 Brief/Post JSON, issues, meta[]와 어댑터 소유 응답 바이트·검수 판단·
  지문을 원자적으로 저장한다. HTTP 파싱 이전의 원시 응답 바이트를 저장한다는 의미는 아니다.
- 저장된 Brief로 coordinator를 재구성하고, 검증된 같은 revision의 결과만 확정한다.
- 기존 점주 DTO의 instagram_caption, nullable short_post 및 confirmed_result를 사용한다.
- 생성·회수 후 받은 SNS 영수증으로 해당 Post 호출만의 검증기를 만든다.
  검증된 조립에서는 ReceiptBoundSNS 없이 Post를 전송하지 않는다.
- 추가 Migration 후보:
  supabase/migrations/202612160001_v6z6_llm_stage_results_candidate.sql
  이 작업에서 공유 DB에 적용하지 않았다. 원문 저장 테이블은 append-only이며 제한
  executor의 필요한 SELECT·INSERT만 허용하고 일반 점주·결과 reader에는 공개하지 않는다.

### 최신 08d5ff6의 Image HTTP 후보

- V6ImageHTTP를 추가했으며 기존 RC2 factory에는 활성화하지 않았다.
- readiness: GET /stores/{scope}/readyz
- 단건 POST·동일 ID GET:
  /stores/{scope}/internal/research/image-operations/v1/jobs/{image_id}
- 자산 GET: 위 작업 경로 뒤 /assets/{physical-name}
- 매장·엔진 버전·엔진 SHA·실행 모드·HTTP revision·HTTP SHA의 pin 6개를 요청·응답에서 확인.
- 제출 외피는 request와 brief_body_base64. 저장된 전체 Brief 바이트를 재직렬화하지 않는다.
- 자산 MIME·Content-Length·ETag·실제 길이·SHA·주입된 바이트 검증기 및 no-store 확인.
- 접수 202는 영속 접수 성공이다. 생성·OCR·전체 자산 저장·결과 확정 성공과 구분한다.
- 응답 유실·409·프로세스 재시작에 자동 POST 재시도 없이 같은 ID 조회로 대조한다.
- 새 HTTP 후보의 content는 상태 응답에 포함된다. 별도 content-handoff URL을 만들지 않는다.

## 검증 범위와 한계

- Python 3.12: Backend 651개, ComfyUI Mock 7개, pip check 통과. 새 HTTP 회귀 15개 포함.
- 공식 wheel·합성 PNG를 이용한 영수증 기반 Post 연결 회귀 통과.
- 새 localhost TLS PostgreSQL과 실제 제한 executor에서 원자적 저장·롤백, 조회/RLS,
  append-only, 지정 작업 claim, held 슬롯 반환, unknown 슬롯 유지 및 동일 revision 확정 확인.
  이 DB 회귀에서 LLM·Image·R2는 대역이다. 공유 개발 DB 시험이 아니다.
- Linux 네트워크 차단 컨테이너에서 제공된 serve_http.py와 해당 HTTP wheel 5개로
  scoped readiness, pin, Brief 원문, 202 응답 유실 후 동일 ID 조회, 중복·입력 충돌 거절,
  다른 ID 차단, PNG 회수·실제 디코딩, 서버 재시작 후 조회를 확인했다.
  이 검증의 엔진·승인·영수증은 합성 대역이다.
- Image 측은 실행 환경 복구·독립 생성·저장본 HTTP 자산 8/8 반환 성공을 보고했다.
  Backend가 새 HTTP 서버와 실제 모델·DB·R2·Frontend를 연결해 8/8을 확인한 것은 아니다.
- Dockerfile.v6z6의 기본 명령은 패키지 검사만 수행한다. live_generation_ready=false는
  의도된 값이며 현재 준비 이미지를 최종 실행 워커로 배포하면 안 된다.

## 이미 맞춘 방향

- 첫 공동 시험은 native_return_v1: SNS 원화를 그대로 반환하고 receipt와 최종 PNG의 SHA를 대조.
  정확한 4:5 패딩 파생본은 후속으로 분리한다. LLM 담당도 이 방향에 동의했다.
- 후속 파생 검토 코드에서는 PNG tRNS 변경에 따른 alpha 변화를 놓치는 P1을 독립 재현했다.
  Image 측 보완과 새 검증기·증빙 계약 전까지 파생 프로필을 활성화하지 않는다.
- 과거 RC2의 소비된 승인권·작업 ID로 다시 생성하지 않는다. 신규 시험은 새 작업과 승인을 사용한다.
- 일반 API·공통 계약 파일·다른 pipeline 소스는 이번 Backend 작업에서 변경하지 않았다.

## 남은 협의 사항

| 항목 | 확인할 담당 | 받아야 할 결정·자료 |
| --- | --- | --- |
| Image 최종 실행 승인 | 세희님, Backend, 민협님 | x051-v6z6-http-rc1의 이번 시험 승인 여부, Mac 기동 가능 시각, 시험 매장/scope, HTTP·하위 worker pin |
| 새 intake·worker 원문 | 세희님 | 새 release.json 원문과 승인 SHA, 실제 패키지. HTTP ZIP에는 해시 참조만 있어 공식 LLM 모듈 7개를 아직 재대조하지 못함 |
| 현재 영업정보 조회 | Backend, 민협님 | 현재 메뉴·선택 상품·영업 회차를 실제 권한 아래 읽는 공급 경로. 기존 executor에 메뉴/회차 SELECT가 없어 snapshot echo나 임의 grants로 대체 금지 |
| 시험 입력과 인쇄값 | Backend, 현경님, 세희님 | 원본 사진·메뉴/가격/장소/날짜/시간/프로모션 및 job.business 5개 인쇄값과 /brief today의 정합성, 사진 사용 승인 |
| Bearer 권한 | 세희님, 민협님, Backend | 후보 서버는 Bearer 하나만 지원. 현재 소비 코드는 그 계약 유지. 실제 조회 전용 Bearer를 원하면 Image/Infra 지원과 GET 범위·만료를 별도 합의 |
| /post 실행 예산·불명 대조 | 현경님, 민협님, Backend | 전체 deadline_at, 호출 ID·종료 증거, unknown 대조·슬롯 반환 기준은 #80 후속. 첫 시험에서 전체 HTTP 경과와 meta[] 각 시간을 따로 기록 |
| DB 전환 | Backend, 민협님 | 구 RC2 worker 중지·불명 작업 보존, 후보 Migration 번호/원본/순서, 새 binary 제한 로그인·권한 감사 및 활성화 순서 |
| 시험 창·실행 담당 | 전원 | 정확한 실행/회수 종료 시각, 단일 접수·advance 담당, DB 마감, HTTPS/SSH/Bearer/R2 만료 |
| held 화면 안내 | 빈센트님, Backend | 전송 전 입력 변경 거절은 hold_reason=NULL을 사용. 구체 사유를 추정해 표시하지 말고 미확정·보류 안내를 맞출 것. 새 공개 reason code는 별도 계약 협의 |

기존 LF/CRLF 문제는 공식 wheel 변환으로 우회하지 않는다. 새 원문 manifest와 실제
모듈 바이트가 맞는지 확인해야 한다. 현재 HTTP release의 후보 표기는 실제 실행 승인과 구분한다.

## 이어서 해야 할 작업 순서

1. 세희님에게 새 intake·worker 원문 manifest/패키지, 승인 여부와 기동 가능 시각을 요청한다.
   민협님과 현재 영업정보 조회 경로·DB 전환 방식을 먼저 맞춘다.
2. Backend에서 실제 validate_status를 연결한다. 저장 Brief·prepared·owner 지문,
   작업/revision/attempt, 하위 worker pin, native SNS SHA와 receipt·copy 출처를 대조한다.
   전송 계층의 테스트 callback이나 항상 True인 검증기를 실제 factory에 사용하지 않는다.
3. V6ImageBridge의 submit/lookup/lookup_channel/fetch/sns_image를 새 HTTP 클라이언트에 연결한다.
   같은 ID 읽기와 신규 생성 권한을 계속 분리하고 자동 재제출을 금지한다.
   후보 HTTP에 별도 재생성 endpoint가 없으므로 retry_channel에서 새 POST를 만들지 않는다.
4. 신뢰된 원본·현재 영업정보 resolver, 실제 제한 DB repository, LLM 인증, R2 저장을 조립한
   배포 factory와 단건 실행 진입점을 만든다. 현재 Dockerfile 기본 명령으로 대체하지 않는다.
5. 실제 wheel 및 격리 DB에서 정상·보류·응답 유실·재시작·타 매장 차단 회귀를 검증한다.
   Brief/Post 전체 원문·검수 저장, 동일 revision 확정, 문구·이미지 DTO까지 확인한다.
6. 최종 Linux amd64 실행 이미지를 빌드하고 커밋 SHA, image ID/pull digest 또는 TAR SHA-256,
   factory/실행 명령, 마운트·설정 참조를 민협님께 전달한다. 준비 이미지와 구분한다.
7. 승인된 시험 입력으로 새 Backend/Image ID와 revision, 입력 지문·승인 파일·R2 객체 키,
   DB 마감을 확정한다. 서비스 인증·TLS·SSH·R2 만료는 회수 종료까지 유효하게 맞춘다.
8. Infra와 DB 전환·제한 계정 실제 권한·R2 지정 객체 권한을 대조하고 접수 닫힘 preflight를 수행한다.
9. 실행 시점을 합의하고 Image 단건 개방 회신 후 지정 담당자 한 명이 실행한다.
   신규 Brief → Image 생성/OCR → 자산 회수 → Post 검수 → DB/R2 저장·확정 → Frontend 표시를 확인한다.
   응답 유실·오류는 추가 제출 없이 같은 ID 증빙과 unknown 상태를 보존한다.

공통 계약·공용 파일 또는 다른 pipeline 수정이 필요하면 해당 담당과 협의한 뒤 진행한다.
과거 RC2 job·17시 만료 인증·scope를 새 시험 승인으로 취급하지 않는다.

## 인계 파일·pin

개인 PC 수령 위치: C:\Users\jins0\Desktop\new-test
다른 팀원의 PC·VM에 이 경로가 있다고 가정하지 말고 비공개로 파일을 전달한다.

| 대상 | SHA-256 |
| --- | --- |
| x051-v6z6-http-rc1-native-handoff.zip | c5c06a4ceb3c68d90bd38d023944c8f88dcab49b37e29472a3a1a352e5f95531 |
| HTTP release.json | daceae41e15af672f9360cc83c957b4797e974fd95d5443928886f041f0b4c5f |
| 참조된 intake manifest | dfd508e6f6eaac1780ec7ff214e6e0e71452c898fa0ac4ba883a76dbcbb9003b |
| 참조된 하위 worker manifest | 475c6e715d8ebb241df6b2004fe07ea65296aaa4c9117879c3b675518f786bf9 |

HTTP 응답 헤더는 HTTP release SHA, 결과 본문은 하위 worker SHA를 사용한다.
시험 매장 후보 UUID는 2a03851b-57ba-484b-89ca-ea4b7726da26이지만 새 v6z6 시험 사용은
권한·입력·scope 승인과 함께 다시 확정한다. 기존 RC2 Image ID는 승인권이 소비되어 재사용하지 않는다.

## 확인할 파일·명령

- backend/app/services/llm_ad_producer.py: producer·V6ImageBridge·검증 조립
- backend/app/services/llm_ad_execution_sql.py, llm_ad_results.py: 저장·재구성
- backend/app/services/v6z6_validation.py: 원본/현재 입력·영수증 기반 SNS 검증
- backend/app/services/v6z6_image_http.py: 이번 HTTP 후보 전송 계층
- backend/app/services/v6z6_package_check.py: 공식 패키지·intake 모듈 pin·LLM health 확인
- backend/docs/v6z6-worker-db-preparation.md, v6z6-live-connection-review.md: 설계·검증·제약

Python 3.12와 requirements-v6z6.txt 및 vendor의 hash 고정 wheel 3개가 설치된 격리 환경에서:

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_llm_ad_execution_postgres.py --bin-dir <local PostgreSQL bin>
```

두 번째 스크립트는 임시 로컬 DB 회귀용이며 개발 VM DB에 실행하는 Migration 명령이 아니다.
선택 패키지가 없으면 테스트가 skip될 수 있으므로 개수만 보고 같은 검증으로 판단하지 않는다.
전달 HTTP 후보의 독립 격리 대조 스크립트는 backend/scripts/test_v6z6_http_candidate.py이다.
Linux·네트워크 차단 환경에서 승인 SHA의 ZIP을 읽기 전용으로 공급하며 실제 Image worker는 실행하지 않는다.

관련 원문:

https://github.com/mackievboy/quokka-ai-project/pull/84
https://github.com/mackievboy/quokka-ai-project/pull/96
https://github.com/mackievboy/quokka-ai-project/pull/80
https://github.com/mackievboy/quokka-ai-project/pull/105
https://github.com/mackievboy/quokka-ai-project/pull/106
https://github.com/mackievboy/quokka-ai-project/pull/106#pullrequestreview-6368034298
