# Image · X-008·009 연동 검토안

2026-12-09. 이미지 담당의 검토 초안이다. `ai_image/`의 문서와 작은 JSON 예제 범위이며 공용 API는 담당자 합의 후 확정한다.

## 검증한 결과

- 실물 새우구이 1종을 개인 Codex 구독으로 실제 실행했다. SNS·독립 랜딩을 병렬 실행했고 총 413.26초, 이미지 채널별 1회, 별도 유료 API 및 팀 API 호출 0건이었다. 엔진의 창작 판단·제작문과 완성 파일을 유지했다.
- SNS 1080×1350 PNG, 편집 SVG·독립 정보 레이어, SNS에서 파생한 512×512 JPEG 및 독립 랜딩 1254×1254 PNG를 회수했다. 공개 JPEG 후보는 실제 디코딩과 MIME·85,681바이트·SHA-256을 확인했다. 동일 원화로 장문 장소를 재조판했다.
- 로컬 연구 계약 확인 35건. 동일 ID 동시 중복 방지, 인증 오류, 모의 부분 실패에서 성공 파일 유지와 저장 수정 재생을 포함한다. Linux AMD64 Docker의 보존 자산 12개·JPEG 디코딩·LLM 입력 직렬화도 확인했다. 서버 인증, 실제 R2, Linux Codex 생성, 다중 점주 운영 부하, 임의 영업정보 실시간 재조판은 별도 시험으로 남아 있다.

[입력·출력 및 협의 예제](examples.json)는 파일을 다시 해석하지 않고 팀 간 바이트·필드·역할을 대조할 수 있게 구성했다. `/post` 이미지 데이터는 GitHub용 자리표시자다. 실제 SNS로 만든 2,481,455바이트 PNG 포함 요청은 로컬에서 현재 #54의 스키마로 검증했다.

## LLM · X-008·009 당시의 호환 검증

최종 서비스의 `/brief` 성공과 검증된 `/brief.content` 전체 전달은 필수다. `/brief` 호출이 실패하거나 HTTP 200 응답의 `issues`가 하나라도 있거나 후속 입력 검증에 실패하면 디자인 엔진 실행을 보류하고 원응답·검수 사유를 보관한다. 검증을 통과한 다섯 필드는 원래 `job_id`·실물 SHA-256과 연결한다. 기획서 원문은 유지하며 구도·조명·레이아웃·레터링 등 시각적 구현은 디자인 엔진이 결정한다. `appeal`은 상품 자체의 근거 있는 매력이고 `experience`는 구매·섭취 상황이다. `mood`의 `없음`은 지정 없음이다.

`/post`의 입력은 `store`, `today`, `image:{media_type,data}`, `appeal`, `experience`다. JPEG/PNG/WebP를 사용하며 디코딩한 바이트는 최대 5 MiB다. 실제 사용한 PNG는 한도 이내였다. 초과 시 원본과 별도 JPEG/WebP를 만들고 작은 글자까지 확인한 뒤 전달하는 방안과, 확인이 어려우면 콘텐츠 단계만 보류하는 방안을 협의한다. `copy`, `concept`, `business`는 현재 요청 필드 밖이므로 버전과 채널을 붙인 별도 JSON으로 유지한다. `examples.json`의 `post_request_shape_only_do_not_send`에는 실행할 수 없는 base64 자리표시자가 있다. 형식 확인용 모의 Brief에는 `fixture-` 작업 ID를 사용한다. 기존 실제 광고와 실물 SHA-256이 같아도 보존 광고에 이 모의 Brief를 사용한 이력은 없다. 이 예제는 테스트용 입력 형태를 보여 준다. #54는 병합 없이 종료됐으며, 아래 필드와 5 MiB 제한은 당시 초안(9d02c46) 기준이다. 최신 LLM 스키마가 공개되면 별도로 대조한다.

`/post` 입력 검증 또는 호출이 실패하면 기존 완성 이미지와 버전을 보존하고 게시글 단계만 보류한다. HTTP 200이라도 응답 `issues`의 항목이 하나라도 있거나 `content.image_read.fact_check`가 비어 있지 않으면 게시글 검수를 보류한다. 이미지 가격·과장·행사 관련 서버 이슈는 `issues[].field`의 `image_read.*`에 표시될 수 있다. 성공 응답도 점주 승인 전에는 게시하지 않는다. #54의 이미지 프로모션 조건 누락과 Brief→Post 문자열 검사의 미해결 리뷰를 유지한다. 보존 포스터의 `mark`는 상호 `트럭세권` 뒤에 연구 표시 `예시 정보`를 함께 인쇄했고 `/post.store.name`은 상호값 `트럭세권`이다. 보존 바이트를 변경하지 않는다. 신규 실서비스 작업의 상호는 같은 점주 확인값을 사용한다. 영업시간은 같은 시작·종료 값에서 가져오며, 보존 포스터의 줄표와 당시 LLM 문구의 물결표는 각 실험 기록대로 보존한다. 신규 출력의 표기 통일은 후속 팀 계약에서 정한다. [LLM #54](https://github.com/mackievboy/quokka-ai-project/pull/54)

## Backend · 역할 및 검토 항목

현재 main의 `LLMClient`는 `/generate`를 호출하고, 광고 Router·파이프라인·저장 모듈은 구현 전이다. 제안은 최초 접수 `202`·작업 ID, 점주 단위 상태 조회, 채널별 성공·보류·실패, 입력 지문 기반 멱등 접수다. 수정은 `base_revision`, `base_svg_sha256`, `allow_generation:false`, 변경 값만 주고 기존 원화와 결과 버전을 보존한다. 취소는 워커 확인까지 `cancel_requested`로 구분하고, 실패 단계만 새 `attempt_id`에서 재시도한다. 업로드에 실패했지만 완성 바이트가 있는 경우 저장 단계부터 복구한다. 실제 요청 접수·인가·취소·재시도 구현과 에러 매핑은 Backend 협의 대상이다. [Backend main](https://github.com/mackievboy/quokka-ai-project/tree/main/backend/app) · [Backend #20](https://github.com/mackievboy/quokka-ai-project/pull/20)

Image는 JPEG 파일과 검증 메타데이터를 반환한다. Backend는 업로드 승인·완료 증빙·버전 참조와 공개 적격을 관리한다. 비공개 R2 쓰기 주체·키·최소 권한과 Gateway 검증·정리 절차는 Backend·Infra 협의 대상이다. #51·52의 R2 읽기 발급과 JPEG 공개 중계는 기존 계약을 유지한다. 업로드 권한과 완료 영수증은 후속 협의 사항이다. #53의 실환경·URL 정규화 검증 전에는 기존 `thumbnail_url=null` 경계를 유지한다. [Backend #51](https://github.com/mackievboy/quokka-ai-project/pull/51) · [Backend #52](https://github.com/mackievboy/quokka-ai-project/pull/52) · [Frontend #53](https://github.com/mackievboy/quokka-ai-project/pull/53)

리뷰 요청 범위는 Backend의 작업·수정·R2 완료 경계, LLM 기획서 필수 전달과 `/post` 호환성, Frontend의 버전별 결과·승인·완성 레터링 표시, Infra의 Linux 런처·서비스 인증·쓰기 및 Gateway 검증이다.

### 공개 썸네일과 저장 상태

검증한 512×512 JPEG는 날짜·가격이 찍힌 SNS 전체 프레임의 파생 결과다. 만료된 행사 정보가 매장 대표로 남을 수 있으므로 연구 후보로 보존한다. 기본 공개 썸네일로 활성화하지 않는다. 무문구 원본·공통 베이스 정책은 협의 중이다. #52 `image_assets` 예제는 DB 컬럼 `id`·`store_id`·`kind`·`content_type`·`byte_length`·`sha256`·`width`·`height`·`stored_at`·`is_public_eligible`을 보여 준다. `object_key`는 DB가 `stores/{store_id}/thumbnails/{id}.jpg`로 생성한다. 작업 산출물 연결은 매장·작업·채널·버전·시도의 별도 식별 규격으로 협의한다. `rendered`와 업로드·회수검증·승인·공개는 독립 상태다.

### Backend 리뷰 후속 검토

멱등 키의 유일 범위와 비교할 정규화 입력 지문을 별도로 저장하는 안을 검토한다. 점주–매장–작업 인가를 확인하고, 재시도는 현재 채널·revision·실패 attempt가 모두 맞을 때 원자적으로 접수한다. 지연된 이전 attempt 완료는 새 버전 참조를 덮어쓰지 않도록 한다. 산출물 ID와 인증 회수 범위는 매장·작업·채널·revision·attempt를 함께 묶고, Image `media_type`을 Backend 저장 메타데이터 `content_type`에 명시적으로 매핑한다.

취소 요청 시각과 실행기의 종료·취소 확인 영수증을 별도 상태로 기록한다. `interrupted`는 결과 대조 전 자동 실행을 보류한다. 업로드 실패 시 확인된 기존 바이트로 저장 단계만 재시도한다. `rendered`, R2 저장, 무결성 확인, 버전 참조 확정과 공개 승인은 구분한다. 각 상태 이름과 R2 쓰기 주체·완료 증빙은 협의안이다.
