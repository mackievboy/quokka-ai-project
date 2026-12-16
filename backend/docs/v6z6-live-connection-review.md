# v6z6 실제 연결 검토

2026-12-16. #105 `6006353` 기반의 Backend 후속 후보다. 이 문서는 공통 계약을
확정하거나 개발 VM 배포, 공유 DB 변경, 유료 생성, SNS 게시를 승인하지 않는다.

## 기존 합의를 적용하는 범위

- #91·#96·#101: 양쪽 서비스는 공식 `quokka-llm-contracts==0.1.0` wheel을 사용한다.
  SHA-256은 `6f0f6c3caf5ab0c8bf84cbf450d23dfc719a2c215c66c01440af98d28e821449`다.
  생산자 검증 규칙은 복제하지 않는다. 버전 불일치나 누락에서는 신규 경로를 보류한다.
- #84: Image가 인계한 v6z6 intake/worker, 바이트 검증기와 SNS 검증기를 소비한다.
  전체 Brief, 동결 요청, 원본·매장·revision·dispatch/attempt 지문을 보존한다.
  오프라인 검증 성공은 실제 이미지 생성 준비 완료나 새 pin 승인과 다르다.
- #69·#84: Brief/Post는 revision당 각 한 번 호출하고 응답 유실은 unknown으로
  보존한다. 같은 Image ID로 대조하며 자동 재접수·재생성을 하지 않는다.
- #78·#70: 기존 점주 결과 DTO를 사용한다. post는 instagram_caption으로,
  short_post는 별도 nullable 필드로 반환한다. 미확정이면 confirmed_result는 null이다.
  이미지 GET 전후 revision을 재조회한다. 이를 원자적 revision 고정이라고 부르지 않는다.
- 시험은 비공개·비게시다. 실제 SNS 게시, 공개 참조 승격은 포함하지 않는다.

## 담당자 확인이 필요한 사항

| 담당 | 확인할 내용 | 확인 전 처리 |
| --- | --- | --- |
| Image | 누락 없는 동일 CLI 패키지, 실제 호스트 기동·독립 생성 성공 증빙, v6z6 실행 가능 여부와 최종 runtime pin | 기존 인계 후보로 로컬 검증만 진행. 실제 생성 비활성 |
| LLM·Infra | /post 전체 deadline_at·호출 ID·execution_finished_at 및 원격 종료 확인 경계 | 새로운 wire 필드나 종료 증명을 임의 추가하지 않음. 로컬 호출 제한과 unknown 보존 사용 |
| Infra·Backend | #105 Migration 번호·순서, 새 권한 감사와 구 RC2 binary 호환성, 배포 이미지·제한 executor·R2·서비스 인증 | 공유 DB에 적용하지 않음. 격리 DB에서만 검증 |
| 전체 | 새 시험 입력, Backend/Image 작업 ID, 접수 담당, 시험 일정·DB 마감·승인 및 인증 만료 | 후보 준비와 실제 등록·실행을 구분. 소비된 기존 승인 재사용 금지 |

#80의 서버 전체 마감/종료 메타데이터 후속 협의는 완료됐다고 해석하지 않는다.
Backend의 /brief 90초·/post 200초 제한은 원격 실행 종료나 미과금을 증명하지 않는다.
추가 공통 계약 또는 다른 pipeline 변경이 필요하면 구현을 멈추고 사용자에게 보고한다.

## 원본 인계 패키지를 읽고 확인한 연결 차단 조건

두 v6z6 ZIP을 비공개 릴리스에서 인증 다운로드했고, 각각 `35bbbbf7fe4542ff01e18f59a59a2ab9c745d411392dc7c33b1101a8575f3438`,
`4545d1e0fc0833c3dd532f452daef5557b7582174049c908287a0f51d38ea6d2`와 일치했다.
실제 README는 로컬 stage/run-live/status와 delivery_handoff를 제공하며 승인된
외부 HTTP 경로에는 아직 연결되지 않았다고 명시한다. 기존 RC2 POST에 키만 추가하거나
Backend가 Mac 파일 경로를 원격 실행하는 방법을 임의 계약으로 만들지 않는다.
Image 담당의 별도 HTTP 인계 유무 및 연결 주체·계약 확인 전 이 부분은 중단한다.

기존 제한 executor의 public 읽기 권한은 ad_jobs·store_memberships 및 stores의
최소 컬럼이다. 현재 메뉴·영업 회차를 조회할 권한을 임의 추가하지 않는다.
아래 current_input callback의 실제 공급 경로는 승인된 현재 권한·영업정보 조회자와
연결해야 하며, 동결 스냅샷을 그대로 반환하는 대체 구현은 허용하지 않는다.

공식 LLM wheel 자체는 인계 SHA-256과 일치하지만, 위 intake manifest의 계약 모듈
7개 pin은 공식 wheel의 실제 바이트와 모두 다르다. wheel 파일은 CRLF이며, 진단용으로
LF로 변환해 해시하면 7개 모두 기존 pin과 일치했다. 실행에서는 변환하지 않는다.
Image·LLM이 공식 wheel 원본에 맞는 intake manifest와 승인 runtime chain을 갱신하고
검증해야 한다. Backend는 이 경계를 우회하거나 기존 Image pin을 수정하지 않는다.

## Backend 구현 및 검증 계획

1. 원본 배포물의 SHA-256을 대조하고 Image 생산자가 제공한 wire·검증 코드를 읽는다.
2. 실제 v6z6 전체 Brief 전달, 고정 ID 조회, 영수증·자산 회수와 SNS Post 검증을 연결한다.
3. 현재 매장 권한과 원본, 영업정보를 동결 입력과 대조한다. 변경되면 기존 Brief로 진행하지 않는다.
4. 공식 wheel과 Image 검증기를 포함하는 별도 factory·이미지 후보를 준비한다.
5. Mock HTTP와 실제 격리 PostgreSQL에서 저장·보류·응답 유실·결과 DTO를 검증한다.

완료·미완료와 실행한 검증을 PR에 갱신한다. 실제 Image 생성·개발 R2 쓰기·Frontend
표시 성공은 공동 시험에서 확인하기 전까지 주장하지 않는다.

## 독립적으로 구현한 범위

- `v6z6_validation.py`: 실제 Image 소유 wheel의 원본 디코더와 receipt-bound SNS
  검증기를 사용한다. 요청한 작업만 허용하고 원본의 MIME·길이·SHA·치수·픽셀을 대조한다.
  `V6SourceResolver`는 신뢰된 resolve/current_input callback을 같은 시간 예산 안에서
  호출하고 현재 메뉴·가격·장소·시각·프로모션이 동결 입력과 다르면 거절한다.
  실제 DB/HTTP 현재 입력 조회자 구현이 완료된 것은 아니다.
  generate와 read는 구분한다. 이미 인가된 동일 입력의 읽기 전용 회수는 신규 생성
  허용 여부만으로 막지 않으며, 실제 read 권한은 신뢰된 resolver가 확인한다.
- `receipt_bound_sns`는 이미 검증된 Image 영수증과 현재 승인 binding을 공급받아
  실제 SNS 디코더를 구성하고 ReceiptBoundSNS를 반환한다. callback은 호출별로 독립적이며
  타 작업 전역 캐시는 없다. 기존 image, verifier 분해 사용도 유지한다.
  이 함수가 영수증 진위·현재 권한·엔진 카피 출처를 새로 증명하는 것은 아니다.
- `assemble_verified_worker`는 지정 단건 binding과 승인된 Image bridge를 요구하고,
  공식 패키지·LLM health 버전을 확인한 뒤 source guard와 기존 v6z6 worker를 조립한다.
  승인된 intake manifest의 원본 SHA와 설치된 LLM 모듈 7개의 정확한 바이트도 대조한다.
  조립 자체는 DB claim·Image 제출·LLM 생성·R2 쓰기를 하지 않는다.
- `v6z6_package_check`는 기본적으로 오프라인 패키지만 확인한다. 명시한 승인 LLM
  origin이 있으면 bounded HTTPS GET /health 한 번을 추가한다. 인증 성공 증명이 아니다.
  실제 Image HTTP 인계가 확인되지 않았으므로 live_generation_ready는 항상 false다.
- `Dockerfile.v6z6`와 vendor wheel 세 개는 별도 준비 이미지를 만든다. 의존성 설치 후
  공식 wheel만 --no-index --require-hashes --no-deps로 설치한다. 기본 API/RC2 이미지나
  기본 의존성, 공용 DB 권한·Migration은 변경하지 않는다.

## 현재 검증

- Python 3.12.10, 공식 wheel을 설치한 별도 검증 폴더에서 Backend 636개,
  ComfyUI Mock 7개, pip check 통과. 공식 LLM 릴리스 벡터 85건도 생략 없이 실행했다.
- 실제 검증기 연결 회귀 25개는 합성 PNG와 Image wheel 디코더를 사용한다. 정상 SNS, 랜딩만
  부분 성공, 손상·치수·다른 revision/attempt/dispatch, 현재 영업정보 변경, 취소,
  버전 불일치와 claim 전 차단을 검증했다. LLM HTTP와 권한 조회자는 Mock이다.
- Linux amd64 준비 이미지 빌드·pip check, 네트워크 차단 패키지 점검과 위 25개 통과.
  기본 출력은 packages_verified=true, live_generation_ready=false다.
- 실제 인계 manifest를 읽기 전용 마운트한 Linux 컨테이너는 네트워크 없이
  IMAGE_LLM_MODULE_PIN_MISMATCH로 거절됐다. 이를 준비 성공으로 승격하지 않는다.
- 새 localhost TLS PostgreSQL 회귀에서 제한 executor, 원문·검수 저장,
  두 채널 저장·같은 revision 확정·점주 DTO/RLS와 unknown 재호출 차단이 통과했다.
  이 DB 회귀의 AI·Image·R2는 Mock이며 새 HTTP 통합 성공 증거가 아니다.
  이번에는 전송 전 Brief 입력 거절과 현재 가격 변경의 held·슬롯 반환, 다음 정상 작업 실행,
  응답 유실 unknown의 슬롯 유지와 다음 작업 차단도 max_active=1에서 확인했다.
- 실제 모델·Image 생성·개발 VM·공유 DB·R2·Frontend E2E는 실행하지 않았다.

로컬 검증에는 backend/.venv/validation-deps에 설치한 세 wheel과 승인 Pillow/regex를
PYTHONPATH로 공급했다. 일반 API 의존성만 설치한 환경에서는 선택 패키지 회귀가
skip될 수 있으므로 그 결과를 위 실행 결과와 구분한다.

## 동일 Image ID 조회의 읽기·생성 권한 분리

ef9bbad 리뷰에서 lookup_image도 _brief→_source의 generate 검사를 공유하는 문제가
확인됐다. lookup_image는 purpose=read로 원본·매장·작업/revision·저장 입력 및 저장
Brief를 대조한다. 실제 읽기 권한은 매번 신뢰된 resolver에서 확인한다. 생성 허용 여부나
현재 메뉴 가격 변경만으로 응답 유실 작업의 동일 ID 상태 조회를 차단하지 않는다.

Brief 생성·Image 신규 제출·Post는 기존 purpose=generate를 유지해 현재 영업정보와
신규 생성 권한을 확인한다. 읽기 대조 성공은 새 제출·재생성 승인으로 사용하지 않는다.

추가 회귀 4개는 생성 불허 상태의 읽기, 최초 Image 제출 응답 유실 후 현재 가격 변경,
같은 ID 조회·저장 Brief 보존 및 새 제출 차단, 읽기 권한 거절과 다른 revision/ID·저장
입력 변조 차단을 확인했다. 워커 reconcile_image 경로까지 사용했으며 Image·DB·권한
조회자는 이 추가 회귀에서 Mock이다. SQL·공유 권한·HTTP 계약은 변경하지 않았다.

## Infra 추가 검토: 첫 통합 시험 관측과 전환 조건

#106 Infra 댓글의 /post 전체 소요 시간을 첫 통합 시험 항목에 포함한다. Backend가
호출을 시작해 정상 응답 또는 오류를 관측할 때까지의 경과와, meta[]의 생성·편집·심사
각 소요 시간을 구분해 기록한다. 연결·인증 대기·전송 등이 포함된 전체 경과를 세 meta
값의 합으로 대체하지 않는다. 입력·응답 원문·토큰·서명 URL을 시간 측정 로그에 넣지 않는다.

전체 deadline_at, 호출 ID·execution_finished_at, 응답 유실의 unknown 대조와 워커
슬롯 반환 조건은 #80의 LLM·Infra·Backend 협의 항목이다. 로컬 timeout이나 연결 취소를
원격 종료·미과금·슬롯 반환 근거로 해석하지 않는다. 합의 후 Infra가 프록시 timeout,
자동 재전송 금지, 본문 한도 및 인증 창을 대조한다. 실제 최초 통합 측정은 아직 미실행이다.

실행 전 조건에는 Image HTTPS 접수·동일 ID 조회·회수 인계, 공식 wheel과 intake의
모듈 pin 일치, 승인된 현재 메뉴·영업 회차 조회 경로를 모두 포함한다. 독립 생성 성공,
최종 pin과 새 작업·단일 접수 담당 및 실행 승인도 확인해야 한다. 12/17 일정은 제안이며,
HTTPS·SSH·서비스 인증과 비공개 R2 권한은 생성 이후 자산 회수 종료까지 유효해야 한다.

#105 DB 전환은 구 RC2 worker의 중지 시점과 진행·불명 작업 보존을 먼저 확인하고,
검토된 원본 Migration 적용 → 새 binary의 제한 executor 실제 로그인·권한 감사 →
접수 닫힘 preflight → 승인된 새 작업의 활성화 순서를 Infra와 격리 DB에서 검증한다.
이미 적용한 Migration은 재실행하지 않으며, 이 문서 추가로 공유 DB 적용·구 worker
중지·새 factory 활성화를 수행하거나 승인한 것은 아니다.

## 워커 조립 이후 SNS 영수증 연결과 전송 전 거절

첫 시험은 기존 원화 반환 계약을 유지한다. 정확한 4:5 파생본과 새 출처 증빙은 별도
후속이며 이 구현에서 기존 Image 검증 wheel·반환 형식·pin을 바꾸지 않았다.

assemble_verified_worker는 미리 만든 SNS verifier를 받지 않는다. 조립 시에는 Post를
거절하는 기본 callback으로 Brief용 어댑터를 만들고, 생성·회수 후 sns_image callback이
현재 승인 SNS 영수증으로 receipt_bound_sns를 호출해 ReceiptBoundSNS를 반환한다.
Post 직전 동일 binding·artifact·PNG를 확인하고 그 호출만의 LLMAdStages를 구성한다.
공식 요청/응답 검증 함수·HTTP pool·credentials는 재사용하되 공유 callback은 수정하지 않는다.
검증된 배포 조립은 ReceiptBoundSNS가 없는 Post를 전송 전에 거절한다. 낮은 수준의
assemble_worker는 기존 Mock/독립 어댑터 회귀용 주입을 유지한다.

하나의 실제 wheel/합성 PNG/Mock 통합 테스트가 조립 시 SNS 영수증 없음 → Brief 저장 →
Image 생성 대역 → 같은 SNS 영수증 회수 → 동일 PNG·전체 Brief를 사용한 Post 1회와
공유 verifier 불변을 확인했다. Image HTTP·DB·현재 입력 조회는 이 테스트에서 Mock이다.

StageInputRejected는 내부 producer가 해당 stage의 외부 호출 전에 확인한 거절만
표현한다. 공식 LLM 입력 검증 실패, 완료된 현재 입력 조회의 불일치 또는 검증된 배포
조립에서 영수증 기반 Post 입력이 누락된 경우에 발급하고
작업·revision·stage·operation/token을 대조한다. 워커는 신규 실행이며 아직 결과를
받지 않은 경우에만 기존 hold_stage(None)로 해당 workflow를 held로 바꾼다. 별도 공개
reason code나 상태 enum, SQL·권한 정책은 추가하지 않는다.

동일 문자열의 일반 오류, 다른 lease의 표식, 결과 수신 후 DB 오류, 읽기 대조 실패,
소스 I/O 실패·취소·응답 유실은 이 근거로 슬롯을 반환하지 않는다. 특히 다른 채널의
unknown은 그대로 유지한다. 실제 제한 DB 회귀는 잘못된 Brief를 인증·HTTP·Image 호출
없이 held로 보존하고 max_active=1에서 다음 정상 Brief를 실행했으며, 응답 유실은
unknown으로 실행 용량을 점유해 다음 queued 작업을 막는 것을 확인했다.

## 전달받은 native HTTP 후보 대조

12/16 인계된 x051-v6z6-http-rc1-native-handoff.zip의 SHA-256은
c5c06a4ceb3c68d90bd38d023944c8f88dcab49b37e29472a3a1a352e5f95531이다.
내부 release.json 및 파일 체크섬을 대조했다. release의 approval_status는
isolated-candidate, wire는 local-draft다. 수령·해시 일치와 시험 실행 승인은 별개다.

Backend 전용 V6ImageHTTP를 추가했으며 기존 RC2 factory에는 연결하지 않았다.
다음 후보 경계를 소비한다.

- 닫힌 상태 preflight: GET /stores/{scope}/readyz
- 단건 POST 및 같은 ID GET: /stores/{scope}/internal/research/image-operations/v1/jobs/{image_id}
- 자산 GET: 같은 작업 경로 뒤 /assets/{physical-name}
- 요청·응답 모두 매장·엔진 버전·엔진 SHA·personal-live·HTTP revision·HTTP SHA 6개 pin 대조
- 요청 외피는 request와 brief_body_base64 두 필드. 저장된 전체 Brief 바이트를 재직렬화하지 않는다.
- 성공 응답 no-store, 자산 MIME·길이·ETag·SHA 및 주입된 실제 바이트 검증기 대조
- 응답 유실·409에 자동 POST 재시도 없음. 상태 GET은 reconcile 자격증명 경계 사용

HTTP 헤더 runtime SHA는
daceae41e15af672f9360cc83c957b4797e974fd95d5443928886f041f0b4c5f이며,
결과 본문의 하위 worker SHA는
475c6e715d8ebb241df6b2004fe07ea65296aaa4c9117879c3b675518f786bf9다.
둘을 혼용하지 않는다. native_return_v1만 허용하며 파생 프로필은 활성화하지 않았다.
readiness는 launcher_ready=true와 비재생 모드를 요구한다. generation_ready=false는
후보 서버의 시작 시 진단값이므로 이것만으로 readiness를 거절하지 않는다. 이 진단값을
실제 생성 성공이나 비용 승인으로 해석하지 않는다.

후보 서버는 한 서비스 Bearer만 검증한다. 첫 시험은 그 계약을 유지하는 소비 코드를
준비했다. 별도 GET 자격증명 callback이 서버의 조회 전용 권한을 만들어 주지는 않는다.
실제 조회 전용 Bearer 분리는 Image/Infra의 별도 지원과 합의가 필요하다.

검증: Backend 651개, ComfyUI Mock 7개 및 pip check 통과. 새 HTTP 회귀 15개 포함.
Linux 격리 컨테이너(--network none)에서 제공된 serve_http.py와 해당 ZIP의 HTTP wheel
5개를 임시 경로로 로딩해 scoped readiness, pin 6개, 전체 Brief 전달, 접수 응답 유실 후
동일 ID 조회, 중복·입력 충돌 거절, 다른 ID 차단, PNG 회수와 실제 디코딩 및 서버 재시작
후 조회를 대조했다. 엔진·입력 승인·영수증은 합성 대역이며 실제 모델은 호출하지 않았다.
이 검증으로 실제 Image 생성·intake 검증·공유 DB·R2·Frontend를 검증한 것은 아니다.

최종 워커 조립 전 남은 조건:

- Image 실행본 승인 및 새 intake manifest 원문 확보. release에는 intake SHA
  dfd508e6f6eaac1780ec7ff214e6e0e71452c898fa0ac4ba883a76dbcbb9003b만 있고,
  해당 원문과 하위 worker 원문 manifest는 HTTP ZIP에 없다. 공식 wheel 모듈 pin 대조 필요.
- 저장 Brief·prepared·owner 지문과 native SNS receipt·copy 출처를 검증하는 실제
  validate_status 및 V6ImageBridge 연결. 현재 모듈은 필수 검증 callback을 요구하는 전송 계층이다.
- 현재 메뉴·영업정보의 승인된 조회 경로와 business 인쇄값 확정. 기존 executor 권한을
  임의 확대하거나 동결 입력을 현재값으로 재사용하지 않는다.
- 새 Backend/Image ID·revision·입력 승인·시험 창 확정 후 DB 전환·제한 로그인 감사,
  최종 실행 이미지 빌드/digest·객체 키·DB 마감 인계. 현재 준비 이미지 digest로 대체하지 않는다.

이번 변경으로 공유 DB 등록·마감 갱신·VM 배포·접수 개방을 수행하지 않았다.
일반 API, 기존 RC2 요청 헤더 기본값, 공통 계약 파일 및 다른 pipeline 소스는 유지했다.

## 근거

- https://github.com/mackievboy/quokka-ai-project/pull/84#issuecomment-7726775238
- https://github.com/mackievboy/quokka-ai-project/pull/96#issuecomment-7754595656
- https://github.com/mackievboy/quokka-ai-project/pull/78#issuecomment-7723727659
- https://github.com/mackievboy/quokka-ai-project/pull/80#issuecomment-7683977893
- https://github.com/mackievboy/quokka-ai-project/pull/105
