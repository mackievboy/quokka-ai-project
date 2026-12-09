# Pipeline C v1.0.1 최소 호출부

2026-12-09. #66 `9e67ae8`에서 분기한 **Backend 내부 공동 시험용 호출부**다.
기존 점주 HTTP API·DB·공통 상태·계약·다른 pipeline은 변경하지 않는다.

## 실행 범위

`ImageClient`는 명시적으로 전달한 서비스 주소·scope·Bearer와 준비된 요청만 사용한다.
`check_image_trial.py`는 한 fixture를 접수한 뒤 같은 작업의 채널 상태를 조회하고
SNS `final.png`, 랜딩 `landing.png`, 썸네일 `app-512.jpg`를 검증해 로컬에 저장한다.
이 호출부는 #66의 HTTP 접수 후 자동으로 실행되는 worker가 아니다.
점주 JWT·membership 검사와 DB 작업 ID ↔ Image scope/job ID의 영속 연결은 아직 연결하지 않았다.
스크립트는 승인된 fixture에만 사용하며 실제 점주 요청을 직접 넣지 않는다.

- 패키지 기준: `pipeline-c-delivery-v1.0.1-backend.zip`
- ZIP SHA-256: `ed552889fc5ecb83c825b3283a3d7d7a9d196a623b6e6c870e3783134c464d50`
- Image의 `store_scope`는 사전 설정된 별칭이며 `[a-z0-9][a-z0-9-]{0,31}`이다.
  DB 매장 UUID를 그대로 넣거나, scope만으로 점주 권한을 인정하지 않는다.
- Image `rendered`는 회수 가능한 바이트를 뜻한다. Backend 성공 상태·R2 저장·공개 적격·게시 승인을 갱신하지 않는다.
- v1.0.1의 `serve.py`는 보존된 완성본을 검증·회수하며 `generation_calls=0`이다.
  이번 시험은 실제 신규 모델 생성이나 `/brief`·`/post` 통합 성공을 뜻하지 않는다.

## 호출·실패 처리

- 인증된 origin의 고정 `/stores/{scope}/internal/research/image-operations/v1/jobs/{job_id}`만 호출한다.
  기본 HTTPS와 인증서/호스트 검증을 유지한다. HTTP는 명시적으로 허용한 loopback만 지원한다.
- 환경 proxy·redirect·cookie·자동 재시도를 사용하지 않는다. 토큰은 인자/파일에 출력하지 않는다.
  이 호출의 httpx/httpcore 로그는 작업 문맥에 한정해 차단하고 다른 요청의 로그는 유지한다.
- POST 응답 유실·5xx·비정상 성공 응답은 결과 불명으로 취급한다. 같은 job ID를 GET으로 대조하며 POST를 반복하지 않는다.
  프로세스 재시작 후에는 `--query-only`로 조회/회수만 할 수 있다. 새 ID를 자동 발급하지 않는다.
- job ID·원본 사진 SHA-256·revision·채널·attempt·파일 소속을 확인한다.
  파일 HTTP MIME·ETag·길이와 실제 받은 바이트의 길이·SHA-256을 대조한다.
  썸네일 메타데이터는 JPEG·512×512여야 한다. 실제 이미지 디코딩/품질 평가는 이 호출부의 검증 범위가 아니다.
- 회수 후에도 최신 revision·attempt·메타데이터를 재검사하고, 임시 파일에서 hard link로 공개해 기존 파일을 덮어쓰지 않는다.
  실패·취소 시 임시 파일을 정리하며 이미 검증해 회수한 다른 파일은 보존한다.
- CLI 기본: 요청 8 MiB, JSON 응답 512 KiB, 파일 32 MiB 상한.
  개별 요청 timeout 15초/connect 2초, 전체 시험 120초, poll 간격 0.5초다.
  전체 시험은 `--deadline-seconds`로 최대 600초까지 지정할 수 있다. 운영 SLO 합의가 아닌 시험용 값이다.
  공개 JSON의 기존 5초 설정은 변경하지 않는다.

## 개발 VM에서 실행

Python 3.12와 기존 Backend 의존성(`httpx`)을 사용한다. Backend 패키지 추가 설치는 필요 없다.
Image 서버의 환경·기동은 Image/Infra 담당자가 별도로 준비한다.
`PIPELINE_C_SERVICE_TOKEN`은 서버와 동일한 값을 비공개 공급 경로로 프로세스 환경에 주입한다.
이 스크립트는 `.env`를 자동으로 읽지 않는다.

아래는 저장소 루트에서 실행하는 Linux 명령 예다. request 경로와 scope는 승인된 실제 값으로 바꾼다.
output 디렉터리는 기존에 없어야 한다. 창작 문구·이미지 파일을 담을 승인된 비공개 작업 경로를 사용한다.

```sh
python -B backend/scripts/check_image_trial.py \
  --origin http://127.0.0.1:8869 --allow-loopback-http \
  --store-scope demo --job-id backend-trial-20261209-01 \
  --request /approved/pipeline-c/backend-handoff-v1.0.1/examples/request.json \
  --output backend/.venv/pipeline-c-proof-20261209-01
```

HTTPS 주소를 사용하는 경우 승인된 origin을 주고 `--allow-loopback-http`는 생략한다.
사설 CA가 필요한 환경은 `--ca-cert <승인된 CA 파일>`을 지정한다. TLS 검증 해제 옵션은 없다.

결과가 불명확한 같은 작업을 재확인할 때는 같은 인자에 `--query-only`와 **새 output 경로**를 사용한다.
새 job ID·새 생성 요청을 만들지 않는다. source SHA-256이 같은 원래 request 파일이 필요하다.

성공 시 세 파일과 `receipt.json`을 남기고 exit 0이다. receipt에는 조회 시각·작업/채널 상태와
job/scope·revision·attempt·MIME·길이·SHA-256,
접수 결과 불명 여부와 `owner_api_connected:false`, `r2_uploaded:false`를 기록한다.
실패는 exit 1이며, 생성된 output에는 실패 단계·안전한 분류와 이미 회수한 파일의 영수증을 남긴다.
`receipt.json`을 R2 저장 완료 영수증으로 사용하지 않는다.

## 로컬 검증과 남은 인수

- 신규 Mock 검사 12개: 정상 접수·조회·회수, 202 유실 후 GET만 수행, query-only 복구,
  origin/입력/크기 상한, source/revision/attempt 불일치·중복 JSON·redirect·인증 오류,
  손상/초과 바이트·다운로드 중 attempt 교체·기존 파일 보존·임시 파일 정리,
  timeout/취소·로그 비노출, 보류/잘못된 입력의 미완료 영수증을 확인했다.
- 공식 `backend/scripts/check.py`: Python 3.12.10, Backend 398개·ComfyUI Mock 7개·`pip check` 통과.
  기존 Starlette TestClient deprecation 경고는 남아 있다.
- v1.0.1 기록 응답과 실제 SNS PNG 2,112,529바이트·랜딩 PNG 2,397,922바이트,
  기존 Backend JPEG fixture 4,726바이트를 제공하는 **대조용 localhost HTTP 서버**에서
  POST 1회 → GET 10회 → 세 파일의 길이/해시·영수증 저장을 통과했다.
  패키지의 JPEG는 런타임 생성물이므로 이 대조에는 기존 fixture를 명시적으로 사용했다.
- Image의 실제 패키지 서버는 실행하지 않았다. 현재 Backend 검증 환경에는 패키지가 요구하는 Pillow 등이 없다.
  별도 환경 설치나 Image 코드 변경 없이 기록 응답/원본 바이트 대조까지만 수행했다.
- 개발 VM의 실제 v1.0.1 서버와 원래 84,276바이트 JPEG 회수, 서비스 인증 공급/갱신,
  실제 Linux 신규 생성·#66 점주 인가/영속 매핑·R2 PUT/GET은 후속 인수다.

```text
python -B -m unittest discover -s backend/tests -p test_image_client.py -v
python -B backend/scripts/check.py
```

Backend 내부 진단 코드만 추가했다. 공식 API/상태·DB 확장이나 R2 업로드 주체·키 확정이 필요한 단계에서는
생산자/소비자와 협의하고 사용자에게 변경 범위를 보고한다.
