# Image · X-008·009 연동 검토안

2026-12-09. 이미지 담당의 검토 초안이다. `ai_image/`의 문서와 작은 JSON 예제 범위이며 공용 API는 담당자 합의 후 확정한다.

## 검증한 결과

- 실물 새우구이 1종을 개인 Codex 구독으로 실제 실행했다. SNS·독립 랜딩을 병렬 실행했고 총 413.26초, 이미지 채널별 1회, 별도 유료 API 및 팀 API 호출 0건이었다. 엔진의 창작 판단·제작문과 완성 파일을 유지했다.
- SNS 1080×1350 PNG, 편집 SVG·독립 정보 레이어, SNS에서 파생한 512×512 JPEG 및 독립 랜딩 1254×1254 PNG를 회수했다. 공개 JPEG 후보는 실제 디코딩과 MIME·85,681바이트·SHA-256을 확인했다. 동일 원화로 장문 장소를 재조판했다.
- 로컬 연구 계약 확인 35건. 동일 ID 동시 중복 방지, 인증 오류, 모의 부분 실패에서 성공 파일 유지와 저장 수정 재생을 포함한다. Linux AMD64 Docker의 보존 자산 12개·JPEG 디코딩·LLM 입력 직렬화도 확인했다. 서버 인증, 실제 R2, Linux Codex 생성, 다중 점주 운영 부하, 임의 영업정보 실시간 재조판은 별도 시험으로 남아 있다.

[입력·출력 및 협의 예제](examples.json)는 파일을 다시 해석하지 않고 팀 간 바이트·필드·역할을 대조할 수 있게 구성했다. `/post` 이미지 데이터는 GitHub용 자리표시자다. 실제 SNS로 만든 2,481,455바이트 PNG 포함 요청은 로컬에서 현재 #54의 스키마로 검증했다.

## LLM · 현재 Draft #54

완성 이미지로 게시글과 랜딩 소개를 작성하려면 `/brief`가 먼저 성공해야 한다. `/brief`가 반환한 `appeal`과 `experience`는 완성 이미지와 함께 `/post`에 전달하는 필수 입력이다.

`keep`·`visual`·`mood` 등 기획서 내용을 이미지 제작에서 어떻게 활용할지는 LLM·Image 담당이 함께 정한다. 기획서를 연결할 때는 `job_id`와 촬영 원본 SHA-256으로 의뢰를 확인하고, Backend가 보관한 `brief_ref`를 통해 기획서 원문을 유지한다. 이번 X-008·009 실험에서는 기획서를 연결하지 않은 상태에서 이미지 제작과 산출물 회수를 검증했다.

`/post`의 현재 입력은 `store`, `today`, `image:{media_type,data}`, `appeal`, `experience`다. 이미지는 JPEG/PNG/WebP의 표준 Base64이며 디코딩 뒤 최대 5 MiB다. `copy`, `concept`, `business`를 본문에 추가하면 현재 스키마가 거부한다. 최종 카피·콘셉트는 채널 및 버전이 붙은 별도 JSON에 유지한다. 이미지 200 응답의 `issues`를 승인과 분리하고, `IMAGE_UNSUPPORTED_CLAIM` 또는 근거 없는 프로모션이 있으면 해당 결과·원화를 보존한 뒤 승인 정책으로 넘기는 안을 검토한다. `/brief`가 정상이더라도 `PostRequest` 원문 길이 검증에서 실패하는 경계와 이미지 프로모션 조건 검사에는 기존 미해결 리뷰가 있다. [LLM #54](https://github.com/mackievboy/quokka-ai-project/pull/54)

## Backend · 역할 및 검토 항목

현재 main의 `LLMClient`는 `/generate`를 호출하고, 광고 Router·파이프라인·저장 모듈은 구현 전이다. 제안은 최초 접수 `202`·작업 ID, 점주 단위 상태 조회, 채널별 성공·보류·실패, 입력 지문 기반 멱등 접수다. 수정은 `base_revision`, `base_svg_sha256`, `allow_generation:false`, 변경 값만 주고 기존 원화와 결과 버전을 보존한다. 취소는 워커 확인까지 `cancel_requested`로 구분하고, 실패 단계만 새 `attempt_id`에서 재시도한다. 업로드에 실패했지만 완성 바이트가 있는 경우 저장 단계부터 복구한다. 실제 요청 접수·인가·취소·재시도 구현과 에러 매핑은 Backend 협의 대상이다. [Backend main](https://github.com/mackievboy/quokka-ai-project/tree/main/backend/app) · [Backend #20](https://github.com/mackievboy/quokka-ai-project/pull/20)

Image는 JPEG 파일과 검증 메타데이터를 반환한다. Backend는 업로드 승인·완료 증빙·버전 참조와 공개 적격을 관리한다. Infra는 비공개 R2 쓰기 역할·Gateway·정리 절차를 담당한다. #51·52의 R2 읽기 발급과 JPEG 공개 중계는 기존 계약을 유지한다. 업로드 권한과 완료 영수증은 후속 협의 사항이다. #53의 실환경·URL 정규화 검증 전에는 기존 `thumbnail_url=null` 경계를 유지한다. [Backend #51](https://github.com/mackievboy/quokka-ai-project/pull/51) · [Backend #52](https://github.com/mackievboy/quokka-ai-project/pull/52) · [Frontend #53](https://github.com/mackievboy/quokka-ai-project/pull/53)

리뷰 요청 범위는 Backend의 작업·수정·R2 완료 경계, LLM의 참고입력과 `/post` 호환성, Frontend의 버전별 결과·승인·완성 레터링 표시, Infra의 Linux 런처·서비스 인증·쓰기 및 Gateway 검증이다.
