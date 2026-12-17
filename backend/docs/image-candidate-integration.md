# #69 Image 후보 연동: X-051

## 범위와 근거

[Image의 x051-ocr-service-rc1 요청](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7612615643)을 소비하는 **Backend 내부 opt-in 후보**다. 기존 X-024 Archive 회수·단일 접수권과 별개다. 신규 모델/원본/공통 스키마를 만들지 않고 producer가 제공하는 동결 스키마·Image 검증 callback을 사용한다.

변경은 Backend 서비스/테스트/설명과 Supabase Migration/권한 검토에 한정한다. shared, 루트 공통 파일, 다른 pipeline 소스는 변경하지 않는다. 실제 origin/CA·인증·현재 매장 권한·엔진 승인·source resolver·후보 설정은 신뢰하는 서버 조립이 공급해야 한다. 구현을 실제 공동 시험·신규 생성·서비스 배포 승인으로 해석하지 않는다.

## 조립과 불변 pin

1. 기존 내부 접수/실행 등록으로 동결된 `RevisionBinding`을 얻는다. 후보는 Backend revision 1, Image revision 1, SNS/landing attempt 1만 지원한다.
2. `ImageCandidate(binding, origin, scope, runtime_revision, runtime_sha256)`를 명시적으로 만든다. origin은 기존 `ServiceHTTPSettings.base_url`과 정확히 같아야 하고, scope/엔진은 해당 매장의 ImageRoute와 일치해야 한다. 후보는 live route에만 연결하며 HTTP execution-mode는 기존과 같은 personal-live다.
3. `ImageCandidatePins(ExecutionRepository(executor_pool))`를 준비한다. pin 저장은 기존 executor의 제한·감사 pool을 사용한다. 후보 요청 전 실제 workflow/source binding을 대조하고 `ad_execution.image_runtime_pins`에 origin·scope·전체 binding·엔진·런타임·attempt를 고정한다. 저장 커밋 실패 시 HTTP를 보내지 않는다.
4. `ImageClient(http, routes, credentials, ready_validator, candidates={binding.image_job_id: candidate}, candidate_pins=registry)`로 조립한다. 후보 설정을 전달한 client는 목록에 없는 작업이나 다른 전체 binding으로 fallback하지 않는다. 설정은 서버 사본으로 고정하며 owner 본문에서 만들지 않는다.
5. `LLMStages(llm_http, contracts, credentials=..., preserve_meta=True)`를 사용한다. 기존 `ImageValidation`과 신뢰하는 resolver로 `ExecutionProducer`를 조립한다. 동결 스키마 전체 검증 callback은 필수이며 테스트의 가짜 validator를 운영에 사용하면 안 된다.

런타임 승인 정보는 **응답에서 학습하지 않는다.** Image 코멘트의 엔진/런타임 SHA는 검토 제안 값이며 이 소스의 기본 승인 값으로 하드코딩하지 않았다. 승인된 설정과 다른 런타임·origin·scope가 같은 작업/revision을 재사용하면 DB에서 거부한다. pin 행을 삭제/갱신하거나 다른 Image ID로 몰래 대체하지 않는다.

후보 설정을 생략하면 기존 X-024 client/projection 동작을 유지한다. 후보로 시작한 작업은 재시작·복귀 때도 같은 등록 정보·endpoint·pin의 후보 client로 조립해야 한다. 기존 client/endpoint로 작업을 넘기지 않는다. 새 작업의 배포 라우팅 결정은 Infra와 별도 진행한다.

## 승인된 광고 한 건의 Image 시험 실행

전용 시험 프로세스에서 `ImageTrialApproval(candidate, owner_sha256, brief_sha256, expires_at)`을
서버의 승인 기록으로 생성한다. `candidate.binding`은 등록된 작업/revision·매장·고정 Image
ID·원본과 스냅샷 SHA를 포함한다. 일반 워커가 같은 시험 작업을 소비하지 않는 실행 창에서,
기존 검증기·원본 resolver·제한 executor·비공개 storage를 공급한 뒤
`await worker.run_image_trial_once(approval, frozen_brief)`로 한 단계씩 실행한다.

이 경로는 승인된 작업/revision만 lease하며, 초기 Brief 단계에서는 승인한 전체
`{content, issues, meta}`를 검증해 저장한다. Image POST 직전에도 원본·owner·Brief와 승인
유효 시각을 대조한다. `owner_sha256`과 `brief_sha256`은 Image 승인 파일과 같은 정렬·비압축
JSON 직렬화의 SHA-256이다. 기존 Backend submission SHA와 구분한다.

시험 경로는 LLM Brief/Post를 직접 호출하지 않는다. Image 채널 manifest 조회·성공 자산 검증과
저장까지만 수행한다. 일반 결과 확정에는 기존 Post 검수와 결과 조회 경로가 계속 필요하다.
응답이 불명확하면 `reconcile_trial_image(approval)` 또는
`reconcile_trial_channel(approval, dispatch_id)`로 정해진 작업만 대조한다.
승인 만료 뒤에도 같은 pin·ID의 회수는 허용하며 새 POST는 하지 않는다. `False`는 이번
호출에서 처리 가능한 단계가 없었다는 의미다. 기본 앱의 실행 경로에는 등록하지 않는다.

전용 프로세스에서 `backend/`를 작업 디렉터리로 사용해 다음 명령 중 하나를 실행한다.

```text
python -B -m app.services.image_trial_runtime --factory <deployment_module>:<factory> advance
python -B -m app.services.image_trial_runtime --factory <deployment_module>:<factory> reconcile-image
python -B -m app.services.image_trial_runtime --factory <deployment_module>:<factory> reconcile-channel <dispatch_id>
```

서버에 설치된 신뢰하는 factory가 인자 없이 `ImageTrialRuntime`을 반환한다. 승인 기록과 동결
Brief, 제한 executor DB 설정, Image HTTPS 클라이언트·매장 route·인증 공급자, 승인된 원본 resolver와
Image/Brief 검증기, 작업에 한정된 R2 쓰기 자격증명을 공급한다. CLI에는 자격증명이나 원본을 넘기지 않는다.
진입점은 기존 DB 접근 감사와 pin 저장 경로를 사용하고 실행이 끝나면 DB·Image HTTP·R2 연결을 닫는다.

- `advance`는 한 단계만 처리한다. `advanced`는 단계 진행을 뜻하고 `idle`은 처리할 단계가 없음을 뜻한다.
- `reconcile-image`는 승인 기록에 고정된 Image ID를 조회한다. `reconcile-channel`은 같은 작업의
  dispatch만 대조하고 기존 결과를 회수할 수 있다. `reconciled`는 대조 호출이 끝났다는 뜻이며 최종 상태는
  저장된 실행 이력에서 확인한다. 생성 응답이 불명확하면 해당 대조 명령을 사용한다.
- 승인된 개발 환경의 factory 설치, 정확한 시험 설정과 자격증명 공급은 시험 창에서 진행한다.

## Brief와 제출 지문

- producer-owned 전체 응답 검증을 통과한 Brief의 `content`, `issues`, `meta`를 같은 revision의 workflow에 보관한다. `meta`는 필수 기본 필드/유한 수치/크기 검사 뒤 깊은 복사하며, 검증 callback이 meta를 삭제·정규화한 경우 원문 보존으로 간주하지 않고 거부한다.
- 기존 내부 StageResult의 content 투영 및 issues 전체 보류 규칙을 유지하고, Brief에 meta가 있는 경우 함께 보관한다. 새 LLM 세대의 칸을 추정하거나 appeal로 자동 변환하지 않는다.
- Image POST 전 saved Brief가 정확히 content/issues/meta를 갖고 issues가 빈 배열이며 content가 기존 submission.job.design_brief와 같은지 검사한다. meta가 없는 예전 저장본을 합성/추정하여 보충하지 않는다.
- 검증된 원본/스냅샷·기존 3개 필드 submission의 SHA를 재검사한 뒤, 전송용 깊은 사본에만 brief_response를 추가한다. 원래 submission과 영속 submission_sha256은 바꾸지 않는다.
- **기존 submission_sha256은 기존 3개 필드 입력의 지문이며 확장한 HTTP 본문 전체 바이트의 SHA가 아니다.** 전체 전송 본문 지문으로 표시하거나 기존 해시의 의미를 바꾸지 않는다. Brief meta의 보관·복원은 기존 JSONB와 불변 workflow guard를 사용한다.
- 원문 meta·내부 pin·인증정보를 점주 DTO나 로그로 전달하지 않는다. 실제 LLM 응답에 허용되는 meta 내용은 producer-owned validator의 책임이다.

## HTTP·readyz·회수

기존 네 요청/응답 pin과 인증 Bearer·HTTPS·CA 검증을 유지한다. 후보는 성공 응답의 `X-Image-Runtime-Revision`, `X-Image-Runtime-Sha256`도 기대값과 정확히 대조한다. 각 헤더는 하나만 있어야 한다. 누락·중복·다른 값이면 본문을 전달하지 않는다. 이 두 헤더를 새 요청 헤더로 만들지 않는다.

같은 검사를 readyz, 202 접수, 같은 ID GET, 파일 GET, content-handoff GET 모두에 적용한다. 파일의 기존 Content-Length·누적 길이·MIME·SHA·실제 decoder callback 검사는 그대로다. content-handoff는 bounded JSON GET만 제공하며 그 본문을 자동 실행/게시하지 않는다.

- 새 Brief/접수: readyz의 personal-live와 new_generation_admission=true가 필요하다.
- 기존 작업 조회·파일 회수: 같은 런타임/mode와 boolean admission 필드는 검사하되 admission=false도 허용한다. 새 접수를 중단한 뒤에도 기존 작업의 대조·회수를 유지한다.
- 접수 응답에 런타임 불일치가 있거나 응답이 유실되면 기존 worker의 unknown 경계를 사용한다. POST를 자동 재전송하지 않으며 같은 endpoint의 같은 ID로 조회한다.
- partial에서는 producer-owned receipt가 검증한 성공 채널만 회수한다. SNS hold이면 SNS와 파생 썸네일을 회수하지 않고 성공한 독립 랜딩은 보존한다. 512 JPEG는 현재 SNS 최종 SHA와 lineage를 대조한다.
- HTTP 편집/채널 재시도는 미지원이다. revision 편집은 기존 guard로, retry는 후보 전용 guard로 네트워크 전에 차단한다. 후보 서버의 409를 새 생성이나 재접수로 우회하지 않는다.

## DB 적용과 복귀

Migration 후보는 [202612110004_image_runtime_candidate.sql](../../supabase/migrations/202612110004_image_runtime_candidate.sql)이다. #69 실행/revision/hold-reason Migration 이후에 적용한다. 기존 실행 스키마의 신규 테이블만 추가하며 public 업무 테이블의 trigger/정책이나 다른 역할 grants를 변경하지 않는다.

executor에는 새 테이블의 4개 컬럼 SELECT/INSERT만 부여한다. ENABLE/FORCE RLS와 시스템 역할 전용 정책, immutable UPDATE/DELETE guard를 둔다. 매 transaction 감사는 새 테이블이 있으면 정확한 새 grants를 요구하고, 없으면 기존 정확 권한 집합을 검사한다. 후보 pin 저장은 테이블이 없으면 실패한다. 이전 binary는 새 grants를 예상하지 못하므로 배포 시 Migration과 새 Backend 코드의 순서를 조율해야 한다.

2026-12-14에 이 파일만 팀 개발 Supabase에 적용했다. 적용 전 executor 세션이 없는 것을 확인했고,
커밋 뒤 FORCE RLS, executor 전용 SELECT/INSERT 컬럼 권한과 UPDATE/DELETE 차단 트리거를 확인했다.
개발 DB에 Supabase 버전 관리 테이블이 없어 적용 여부는 DB 객체로 대조했다. 다음 통합 적용 시
이 파일을 다시 실행하지 않는다. #73/#78과 다른 Migration의 환경 이력은
[Migration 번호 정리](migration-order-20261211.md)를 참조한다.

복귀는 신규 접수를 중단하고 후보 작업을 같은 endpoint/pin으로 대조하는 방식이다. pin이나 실행 이력을 DROP/수정하여 이전 서비스에 넘기는 역 Migration을 제공하지 않는다. 실제 배포·자격증명·모델 실행은 별도 승인 범위다.

## 검증

Python 3.12, #69 clone 루트에서 실행한다.

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_image_candidate_postgres.py --bin-dir <existing-postgresql-bin>
```

단위 검증은 합성 HTTP·가짜 Image/LLM validator와 합성 PNG/JPEG/SVG/JSON을 사용한다. 실제 producer 패키지의 새 동결 스키마/디코더와 후보 서비스 호환성을 확인한 것으로 보고하지 않는다. DB 검증은 새 localhost TLS 클러스터에서 기존 실행/공개/이미지/점주 회귀를 먼저 수행하고, 신규 Migration rollback·제한 executor/RLS·meta JSONB 보존·재시작 pin 고정·변경 충돌·불변 이력·타 역할 차단을 확인한 뒤 서버를 종료한다. 실제 Image/LLM/R2·공유 DB·VM·GPU는 사용하지 않는다.

리뷰 대상: Image(Brief 원문/전송 사본·부분 회수·runtime 헤더), Backend 보안(지문·DB 고정·인가/권한 감사), Infra(origin/CA·서버 승인 pin·재시작/복귀 설정), LLM(동결 스키마·원문 meta 검증). 공통 계약 파일과 다른 pipeline 구현은 이 후보에서 수정하지 않았다.

2026-12-11 검증 결과: Python 3.12.10 Backend **504개**(신규 후보 **11개** 포함), ComfyUI Mock **7개**, pip check 통과. 새 localhost TLS PostgreSQL에서 위 신규 pin/meta 검증과 기존 공개/이미지/점주/실행 회귀를 통과했고 임시 서버를 종료했다. 신규 pin 저장 실패 시 HTTP 0건, 202 응답 pin 변경 뒤 stage unknown 보존, 접수 응답 유실 후 동일 ID GET만 수행, 8개 파일·handoff pin 검사, SNS hold와 독립 랜딩 보존을 합성 테스트로 확인했다. 기존 TestClient deprecation 경고는 남아 있다. 실제 후보 서비스/새 검증 패키지와의 호환성 및 실제 신규 생성·배포·공유 DB 적용은 미실행이다.
