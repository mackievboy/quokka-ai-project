# Image · X-008·009 연동 검토안

2026-12-09. 이미지 담당의 검토 초안이다. `ai_image/`의 문서와 작은 JSON 예제 범위이며 공용 API는 담당자 합의 후 확정한다.

## 검증한 결과

- 실물 새우구이 1종을 개인 Codex 구독으로 실제 실행했다. SNS·독립 랜딩을 병렬 실행했고 총 413.26초, 이미지 채널별 1회, 별도 유료 API 및 팀 API 호출 0건이었다. 엔진의 창작 판단·제작문과 완성 파일을 유지했다.
- SNS 1080×1350 PNG, 편집 SVG·독립 정보 레이어, SNS에서 파생한 512×512 JPEG 및 독립 랜딩 1254×1254 PNG를 회수했다. 공개 JPEG 후보는 실제 디코딩과 MIME·85,681바이트·SHA-256을 확인했다. 동일 원화로 장문 장소를 재조판했다.
- 로컬 연구 계약 확인 35건. 동일 ID 동시 중복 방지, 인증 오류, 모의 부분 실패에서 성공 파일 유지와 저장 수정 재생을 포함한다. Linux AMD64 Docker의 보존 자산 12개·JPEG 디코딩·LLM 입력 직렬화도 확인했다. 서버 인증, 실제 R2, Linux Codex 생성, 다중 점주 운영 부하, 임의 영업정보 실시간 재조판은 별도 시험으로 남아 있다.

[입력·출력 및 협의 예제](examples.json)는 파일을 다시 해석하지 않고 팀 간 바이트·필드·역할을 대조할 수 있게 구성했다. `/post` 이미지 데이터는 GitHub용 자리표시자다. 실제 SNS로 만든 2,481,455바이트 PNG 포함 요청은 로컬에서 현재 #54의 스키마로 검증했다.

## LLM · 현재 Draft #54

/brief를 성공적으로 받고 해당 응답의 `appeal`·`experience`가 현재 `PostRequest` 검증을 통과한 경우에만 `/post`를 호출한다. 최종 서비스에서는 LLM이 `/brief`로 기획서를 생성하고, 검증된 `/brief.content` 전체를 디자인 엔진에 전달하는 과정이 필수다. 원래 의뢰·사진과 같은 `job_id` 및 원본 SHA-256에 연결하고, Backend가 검수된 결과의 원문을 보관한다. `keep`, `visual`, `mood` 등 기획서 필드와 원문은 유지한다. 기획서를 구체적인 구도·조명·레이아웃·레터링으로 구현하는 방식은 디자인 엔진이 창작 판단한다. `mood`의 `없음`은 분위기 지정이 없다는 응답이다. `/brief` 오류 또는 `/post` 입력 검증 실패 후에도 완성 이미지·기존 버전을 유지하고 콘텐츠 생성 단계만 보류한다.

`/post`의 입력은 `store`, `today`, `image:{media_type,data}`, `appeal`, `experience`다. JPEG/PNG/WebP를 사용하며 디코딩한 바이트는 최대 5 MiB다. 실제 사용한 PNG는 한도 이내였다. 초과 시 원본과 별도 JPEG/WebP를 만들고 작은 글자까지 확인한 뒤 전달하는 방안과, 확인이 어려우면 콘텐츠 단계만 보류하는 방안을 협의한다. `copy`, `concept`, `business`는 현재 요청 필드 밖이므로 버전과 채널을 붙인 별도 JSON으로 유지한다. `examples.json`의 `post_request_shape_only_do_not_send`에는 실행할 수 없는 base64 자리표시자가 있다. Brief `appeal`은 모의 스키마 예제이며 실제 #54 생성 결과는 별도다.

응답의 `image_read.*`에 가격·과장·프로모션 등 이슈가 있으면 **검수 상태를 보류**하는 운영안을 검토한다. 현재 #54의 이미지 프로모션 조건 누락 및 Brief→Post 문자열 검사 차이는 별도 미해결 리뷰다. 이슈 검출 여부와 게시에서 보류할지의 정책을 분리한다. 영업시간은 동일한 시작·종료값을 사용하고 `~`와 `–` 표기는 새 텍스트 계약에서 협의한다. 이미 납품된 포스터 표기와 공백을 소급 변경하지 않는다. [LLM #54](https://github.com/mackievboy/quokka-ai-project/pull/54)

## Backend · 역할 및 검토 항목

현재 main의 `LLMClient`는 `/generate`를 호출하고, 광고 Router·파이프라인·저장 모듈은 구현 전이다. 제안은 최초 접수 `202`·작업 ID, 점주 단위 상태 조회, 채널별 성공·보류·실패, 입력 지문 기반 멱등 접수다. 수정은 `base_revision`, `base_svg_sha256`, `allow_generation:false`, 변경 값만 주고 기존 원화와 결과 버전을 보존한다. 취소는 워커 확인까지 `cancel_requested`로 구분하고, 실패 단계만 새 `attempt_id`에서 재시도한다. 업로드에 실패했지만 완성 바이트가 있는 경우 저장 단계부터 복구한다. 실제 요청 접수·인가·취소·재시도 구현과 에러 매핑은 Backend 협의 대상이다. [Backend main](https://github.com/mackievboy/quokka-ai-project/tree/main/backend/app) · [Backend #20](https://github.com/mackievboy/quokka-ai-project/pull/20)

Image는 JPEG 파일과 검증 메타데이터를 반환한다. Backend는 업로드 승인·완료 증빙·버전 참조와 공개 적격을 관리한다. Infra는 비공개 R2 쓰기 역할·Gateway·정리 절차를 담당한다. #51·52의 R2 읽기 발급과 JPEG 공개 중계는 기존 계약을 유지한다. 업로드 권한과 완료 영수증은 후속 협의 사항이다. #53의 실환경·URL 정규화 검증 전에는 기존 `thumbnail_url=null` 경계를 유지한다. [Backend #51](https://github.com/mackievboy/quokka-ai-project/pull/51) · [Backend #52](https://github.com/mackievboy/quokka-ai-project/pull/52) · [Frontend #53](https://github.com/mackievboy/quokka-ai-project/pull/53)

리뷰 요청 범위는 Backend의 작업·수정·R2 완료 경계, LLM 기획서 필수 전달과 `/post` 호환성, Frontend의 버전별 결과·승인·완성 레터링 표시, Infra의 Linux 런처·서비스 인증·쓰기 및 Gateway 검증이다.

### 공개 썸네일과 저장 상태

앞서 확인한 JPEG는 **글자를 포함한 SNS 전체 프레임을 맞춘 파생 후보**다. 잘라내지 않고 양쪽 여백을 사용했다. #54가 언급한 무문구 원본·공통 베이스 후보와 분리해 팀 의견을 받는다. 공개 이미지는 R2 등록 시 `store_id`, `asset_id`, `content_type`, 길이와 SHA-256이 필요하다. SNS·랜딩 결과의 `rendered`는 엔진의 렌더 완료다. 승인된 쓰기·회수 검증 후의 저장 완료는 별도 상태다. 점주·매장 인가와 입력 버전 지문을 확인한 경우에만 작업 조회·취소·재시도를 접수한다는 제안을 유지한다.

### Backend 리뷰 후속 검토

멱등 키의 유일 범위와 비교할 정규화 입력 지문을 별도로 저장하는 안을 검토한다. 점주–매장–작업 인가를 확인하고, 재시도는 현재 채널·revision·실패 attempt가 모두 맞을 때 원자적으로 접수한다. 지연된 이전 attempt 완료는 새 버전 참조를 덮어쓰지 않도록 한다. 산출물 ID와 인증 회수 범위는 매장·작업·채널·revision·attempt를 함께 묶고, Image `media_type`을 Backend 저장 메타데이터 `content_type`에 명시적으로 매핑한다.

취소 요청 시각과 실행기의 종료·취소 확인 영수증을 별도 상태로 기록한다. `interrupted`는 결과 대조 전 자동 실행을 보류한다. 업로드 실패 시 확인된 기존 바이트로 저장 단계만 재시도한다. `rendered`, R2 저장, 무결성 확인, 버전 참조 확정과 공개 승인은 구분한다. 각 상태 이름과 R2 쓰기 주체·완료 증빙은 협의안이다.
