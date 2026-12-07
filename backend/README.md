# Backend baseline

## Backend 내부 LLM 호출 어댑터 (2026-12-07)

`app/services/llm_client.py`는 현재 LLM `POST /generate` 형식을 소비하는 독립 어댑터다.
`LLMClient`를 async context manager로 열고 `generate(prepared_request)`로 준비된 JSON
입력을 전달한다. 환경·DB·모델을 읽지 않고 import 시 HTTP client를 만들지 않는다.
광고 API·pipeline·앱 lifespan에는 연결하지 않았다. 작업 상태·저장·인가·공개 승인과
공통 계약의 버전 규칙은 후속 합의 범위다.

서버 측 호출자는 다음 설정을 공급한다. endpoint를 사용자 입력에서 가져오지 않는다.

| 설정 | 의미 |
|---|---|
| `endpoint` | 승인된 HTTPS 주소. `/generate`와 `/llm/generate` 같은 prefix 경로 허용. 자격증명·query·fragment 금지 |
| `timeout_seconds` | 해당 호출의 전체 deadline. 응답 헤더와 전체 본문 수신 포함 |
| `connect_timeout_seconds` | 연결 대기. 양수이며 전체 deadline 이하 |
| `max_request_bytes` | 실제 UTF-8 JSON 직렬화 요청 상한 |
| `max_response_bytes` | 정상/알려진 오류 JSON의 실제 수신 상한 |
| `max_connections` | 이 client의 연결 pool 상한. 서비스 전체 비용/요청 quota와 별개 |
| `tls_context` | 선택적 서버 제공 `ssl.SSLContext`. 기본은 httpx의 인증서 검증. 제공 시 CERT_REQUIRED·hostname 검증 필수 |

사설 CA는 호출자가 승인된 CA를 로드한 SSL context를 명시적으로 공급한다. 설정과
client 시작 시 검증 조건을 확인하며, `verify=False`나 `SSL_CERT_FILE`에 의존하지 않는다.
환경 proxy·redirect·자동 재시도·공급자 cookie 전달을 사용하지 않는다. 서비스 인증
헤더 정책과 사용자 JWT 전달 기능은 추가하지 않았다.

현재 LLM 컨테이너의 평문 HTTP `:8001`은 이 설정으로 직접 연결하지 않는다. 실제
HTTPS 내부 endpoint·TLS 종료 위치·신뢰 CA·서비스 인증은 LLM/Infra와 합의한 뒤
연결한다. 경로 prefix/SSL context의 지원은 이 배포 구성이 검증됐다는 뜻이 아니다.
공통 HTTPS 규칙을 변경하거나 평문 HTTP를 허용하는 결정은 이 PR에 포함하지 않는다.
국세청·공개 조회·썸네일의 timeout을 LLM 운영 SLO로 채택하지 않는다.

요청은 현재 `store/today`의 필드 이름·JSON 형태를 검사한다. 추가 키·중첩 객체의
임의 비공개 컬럼·비JSON 값·초과 본문은 전송 전에 거부한다. 길이·메뉴 수·가격·날짜·
문구 규칙은 LLM/업무 입력 경계의 책임이며 값을 자르거나 채우지 않는다. 요청 필드
확장과 공통 버전 규칙은 생산자·소비자 합의 후 반영한다. 허용된 자유 텍스트 안에도
불필요한 개인정보가 섞이지 않도록 호출자가 입력을 준비해야 한다.

200 응답은 `content/issues/meta` 및 하위 객체의 **필수 키·타입·유한한 수치**를 확인한다.
추가 키는 허용하되 반환 객체에서 제외한다. `meta.prompt_version`처럼 항목이 늘어도
정상 결과를 버리지 않으며, 모르는 정보를 공개하거나 저장하지 않는다. 필수 키 누락·
잘못된 타입·중복 JSON key·비JSON 값·초과 본문은 계속 거부한다. 이 동작은 기존 응답을
소비하는 로컬 호환 정책이며 공식 공통 Schema나 버전을 확정하지 않는다.

`issues`가 있어도 결과를 보존하며 재생성·공개 승인으로 바꾸지 않는다.
`LLMGenerationResult`는 호출별로 소유한 **가변·비해시 객체**다. 불변 객체로 약속하지
않고 호출 간 중첩 데이터를 공유하지 않는다. `analysis/concept`를 포함한 비공개
데이터이므로 공개 API에 그대로 직렬화하지 않는다. 설정·결과 repr은 값을 숨긴다.
`LLMClientConfigurationError`는 고정 메시지를 유지하며 copy/pickle 복원을 지원한다.

`LLMClientError`의 `http_status`는 관측한 공급자 상태이며 Frontend 응답 상태가 아니다.

| kind | 의미 |
|---|---|
| `invalid_input` | 직렬화·요청 상한·허용 필드/형태 오류. HTTP 호출 없음 |
| `input_rejected` | 400 INVALID_REQUEST. 알려진 필드/유효 메뉴 인덱스만 fields에 남김 |
| `refused` | 500 GENERATION_REFUSED |
| `remote_error` | 500 INTERNAL_ERROR |
| `unavailable` | 공급자 SERVICE_UNAVAILABLE 또는 알려진 JSON으로 해석되지 않는 5xx. 비JSON 503·Gateway 502/504 포함 |
| `client_error` | 로컬 client 수명주기·초기화·종료 실패. 원격 503과 구분 |
| `http_error` | 위 분류에 없는 HTTP 상태. redirect/retry하지 않음 |
| `invalid_response` | 200/400의 필수 응답·형태·JSON/UTF-8·크기 오류 |
| `timeout` | HTTP 또는 전체 호출 deadline 초과 |
| `connection_error` | 전송·연결 실패 |
| `internal_error` | 예상 밖 로컬 처리 오류 |

오류의 `request_state`는 해당 실패 호출의 전송 관측 정보다.

| 값 | 의미 |
|---|---|
| `not_sent` | 사전 입력·client 초기화/사용 오류 또는 ConnectError/ConnectTimeout/PoolTimeout. 요청 미전송 |
| `unknown` | 전체 deadline·읽기/쓰기/기타 전송 실패 및 client 종료 실패. 요청 전달·모델 실행 결과를 확정할 수 없음 |
| `response_received` | 공급자 응답을 받아 HTTP/형식/알려진 업무 오류로 분류. 모델 실행·저장 성공을 뜻하지 않음 |

어떤 값도 자동 재시도 허가로 사용하지 않는다. 취소가 원격 실행·과금 취소를 보장하지
않는다. 공급자 message·본문·URL·토큰·원문 예외는 오류에 포함하지 않는다. 5xx만으로
timeout·인증·할당량을 추정하지 않으며, 공개 오류/재시도 정책은 후속이다.

LLM과 NTS client는 일반적인 종료 실패가 블록 안의 원래 오류·timeout·취소를 덮지 않게 한다.
다만 종료 대기 중 새 CancelledError가 발생하면 원래 오류 유무와 관계없이 즉시 전파하고,
원래 오류는 __context__에 남긴다. 원래 오류 없는 일반 종료 실패는 안전한 로컬 오류
(LLM client_error/NTS NTS_UNAVAILABLE)로 변환한다. LLM 종료 오류의 request_state는
항상 unknown으로 두어 이미 성공한 생성을 미전송으로 오해하지 않게 한다.

Python 3.12 및 고정 httpx 0.28.1의 `backend/scripts/check.py`에서 Backend 318개
(LLM client 36개, NTS 24개 포함), ComfyUI Mock 7개, pip check를 통과했다.
PR 리뷰 재현과 UTF-8 경계·추가 응답 필드 제외·필수값 검증·5xx·전송 관측·원래 예외/취소
보존·SSL context 전달/검증·copy/pickle·환경변수 직접 접근 금지를 합성 데이터로 확인했다.
기존 TestClient deprecation 경고는 남아 있다. 실제 LLM/OpenAI·서비스 인증·TLS 경로·
GPU·DB·R2·배포 검사는 실행하지 않았다. LLM/Infra의 실제 연결 기준은 별도로 확인한다.

## 국세청 진위확인 HTTP API 개발 구현 (2026-12-07)

[PR #44의 개발 합의](https://github.com/mackievboy/quokka-ai-project/pull/44)에 따라
`POST /verification/business/validate`를 명시적 runtime 주입형 Router로 구현했다.
기존 JWT 검증기·Bearer 검증 의존성과 `NtsClient.validate()`를 재사용하며,
기본 `app.main:app`에는 이 Router를 자동 등록하지 않는다. 별도 개발 factory는
`app.verification_dev:create_app`이고, 시작·종료에 JWT/국세청 HTTP client를 한 번씩
생성·해제한다. import/factory 호출 때 설정·외부 연결을 읽지 않으며 DB를 사용하지 않는다.

- Supabase Access Token의 서명·발급자·audience·시간·사용자 ID를 검증한 가입자가 호출한다.
  기존 점주 권한을 선행 요구하지 않는다. 국세청 일치 결과로 신청 상태·매장 권한을 바꾸지 않는다.
- `application/json` 본문의 세 필수 문자열 `business_number`, `opening_date`,
  `representative_name`만 받으며 추가 필드와 query는 422로 거부한다. 번호의 선행 0·하이픈,
  실제 달력 날짜의 YYYYMMDD/YYYY-MM-DD, 이름의 NFC·공백 정규화는 기존 호출부를 재사용한다.
- 본문을 실제 수신 바이트로 누적해 4096바이트까지 크기 검사를 통과시키고 4097바이트부터
  JSON 파싱·JWT/국세청 호출 전에 413으로 차단한다. Content-Length만 신뢰하지 않는다.
  잘못된 UTF-8·JSON·중복 key·비정상 상수·타입·날짜도 안전한 422로 거부한다.
- 결과는 `{item:{matched,business_state}}`만 반환한다. 일치 시 active/suspended/closed,
  불일치 시 명시적 null이며, 공급자 원문·번호·과세 정보·권한 플래그는 반환하지 않는다.
- 사용자 3회/60초·전체 30회/60초, 동시 사용자 1건·전체 3건을 대기열 없이 판정한다.
  인증·입력 실패와 제한 거부는 quota에 넣지 않고 외부 호출 시작 시도는 실패해도 계산한다.
  종료·취소 시 HTTP 응답 정리가 끝나야 동시 슬롯을 반환한다. 빈도 해제 시각을 계산할 수
  있을 때만 올림한 정수 초 Retry-After를 붙이며 동시 제한에는 예측값을 붙이지 않는다.
- 본문 수신 후 JWT 검증 시작부터 입력 검증·제한·국세청 호출·결과 생성까지 동일한 12초
  deadline을 적용한다. JWKS·국세청 호출은 각각 기존 기본 5초를 사용한다. 본문 업로드와
  네트워크 전송 전체 시간은 이 업무 deadline 보장에 포함하지 않는다. 자동 재시도는 0회다.
- 검증 경로의 성공·오류·메서드 오류에 no-store를 설정한다. 입력 오류는 허용 필드명만
  반환하고 검증 input/context·토큰·키·외부 원문·원문 예외를 로그/응답에 넣지 않는다.

| HTTP | code |
|---|---|
| 401 | AUTHENTICATION_REQUIRED |
| 403 | VERIFICATION_FORBIDDEN (별도 자격 정책용 변환만 준비, 새 정책은 추가하지 않음) |
| 413 | REQUEST_TOO_LARGE |
| 422 | VALIDATION_ERROR |
| 429 | VERIFICATION_RATE_LIMITED |
| 502 | VERIFICATION_INVALID_RESPONSE |
| 503 | VERIFICATION_UNAVAILABLE |
| 504 | VERIFICATION_TIMEOUT |
| 500 | INTERNAL_ERROR |

오류는 `{error:{code,message,fields}}`이고 fields는 허용 입력 키 배열 또는 []다.
공급자 401/403/429·장애는 사용자 로그인 오류가 아닌 503, 비정상 응답은 502로 구분한다.
공개 조회의 400 계약·기본 앱·다른 pipeline의 오류 처리에는 영향을 주지 않는다.

### 명시적 로컬 실행과 실제 연결 전 조건

factory는 프로세스 환경의 기존 `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`,
`SUPABASE_JWT_ALGORITHMS`, `NTS_API_KEY`와 선택적 issuer/JWKS·로그 설정만 읽는다.
루트 .env를 자동 로드하지 않는다. 설정 이름·기존 의존성을 재사용하고 사용자 환경 파일을 수정하지 않는다.
아래는 승인된 설정을 공급한 뒤 선택할 실행 명령이며 이번 작업에서 서버를 실행하지 않았다.

```powershell
# backend/에서, 기존 Python 3.12 가상환경 사용
.venv/python312-env/Scripts/python.exe -m uvicorn --factory app.verification_dev:create_app --host 127.0.0.1 --port 8000 --workers 1 --log-config uvicorn-log-config.json --no-access-log
```

limiter는 단일 프로세스·event loop의 메모리 개발 제한이며 재시작 시 초기화된다.
최대 30건의 사용자 ID·시각과 동시 카운터만 유지하고, 만료 시각은 다음 admission에서 정리한다.
입력·결과·작업 이력을 저장하지 않는다. 실제 키 할당량·동일 키의 다른 호출 경로·단일 인스턴스/
worker 확인 전 외부 공개하지 않으며, 다중 worker/인스턴스·재시작 후 예산 정책은 별도 합의한다.
Gateway의 4KiB/표준 413·15초, 앱 20초, 실제 Auth·TLS·로그/APM 보호와 표준 504 선도착은
Frontend·Infra와 실제 HTTPS에서 후속 검증해야 한다. DB 저장·암호화·사업주 확인·권한 정책,
공통 API/보안/Schema 문서 반영·다른 pipeline·Gateway 설정·배포는 이번 구현에 포함하지 않았다.

Python 3.12에서 `backend/scripts/check.py`로 Backend 277개(신규 검증 회귀 30개),
ComfyUI Mock 7개, pip check를 통과했다. 실제 서명한 가상 JWT·Mock JWKS/국세청으로
바이트·UTF-8/chunked 경계·엄격 입력·최소 결과·오류/로그 비노출·빈도/동시 제한·deadline·
취소 중 정리 슬롯 유지·client 수명주기·기존 공개 조회 회귀를 확인했다. 기존 TestClient 경고는
남아 있다. 실제 Supabase Auth·국세청·DB·HTTPS·배포 검사는 실행하지 않았다.
관련 리뷰 대상은 Backend/보안·Frontend(mackievboy)·Infra(seolwoom)다.

## 공개 조회 카탈로그 DB 왕복 축소 (2026-12-07)

`SQLPublicReadReader.prepare()`의 카테고리·지역·버전 조회를 3회에서 1회로 묶었다.
각 하위 SELECT에 기존 상한(카테고리·지역 각 5001행, 버전 2행)을 먼저 적용하고
JSONB 배열로 모은 뒤 asyncpg 기본 문자열 codec으로 읽는다. 카탈로그는 각 5000행까지
허용하고 버전은 정확히 1행이어야 한다. 비활성 지역도 보존해 기존 계층·활성 검사를 유지한다.

권한 점검을 먼저 통과한 동일 read-only repeatable-read 트랜잭션에서 실행한다.
요청 간 캐시·권한 검사 생략·timeout 상향은 없으며, 목록·상세·메뉴의 기존 공개 계약과
DB Schema·RLS·GRANT는 그대로다. main 기준 권한·카탈로그 조회는 합계 9회에서 7회가 된다.
별도 권한 점검 최적화 커밋 998613d를 함께 적용하면 6회에서 4회가 된다. 이 PR에는
해당 권한 점검 변경을 포함하지 않는다. pool·트랜잭션 제어·업무 데이터 조회는 위 횟수에서 제외한다.

Python 3.12에서 `backend/scripts/check.py`로 Backend 247개(카탈로그 회귀 9개 포함),
ComfyUI Mock 7개 및 `pip check`를 통과했다. 기존 TestClient deprecation 경고는 남아 있다.
격리 localhost PostgreSQL/TLS 검사에서는 실제 제한 계정으로 기존 세 SQL과 통합 결과의
동등성·각 하위 조회 상한·빈 배열·repeatable-read 안/밖의 카탈로그 버전 변경을 확인했다.
기존 73개 목록 페이지 대조·상세/메뉴·cursor 무효화·공개 철회·권한 차단·SQL timeout·
취소 후 단일 pool 재사용/종료도 통과했다. 제한 실행 환경의 첫 검사는 초기 출력 없이 대기해
중단했고, 권한을 확장한 로컬 검사로 통과한 뒤 임시 DB 종료·TLS 개인 키 정리를 확인했다.

Infra가 보고한 상세 약 6.07초의 503, 메뉴 약 4.89~4.95초의 200 및 앱 연결 종료를
후속 최적화의 근거로 삼았다. 약 0.7초 절감은 이전 카탈로그 측정에서 추정한 여지이며
이번 변경의 실측값이나 모바일 앱 5초 이내 성공 보장이 아니다. 실제 VM/ngrok/Android에서
같은 적용 SHA의 첫·반복 목록/상세/메뉴에 대해 Backend 처리 시간·상태와 앱 전체 시간을
구분해 재측정해야 한다. 이번 작업에서 공유 VM·원격 DB·앱 설정·배포는 변경하지 않았다.
Backend/보안 리뷰 및 Infra 실기기 성능 재검증 대상이다.

## 국세청 외부 API 연동 (2026-12-03)

`app/services/nts.py`는 국세청 상태조회·진위확인 **외부 호출부**다. Backend 내부에서 명시적으로
사용하며 Frontend HTTP endpoint·DB 저장·사업주 확인·매장 권한 부여를 구현하거나 활성화하지 않는다.
`api/verification.py`와 기본 앱 Router는 그대로다. 해당 연결에는 Frontend 입력/응답·인증·호출 제한과
사업자번호 암호화/키 관리·보관·DB/RLS 계약을 먼저 합의해야 한다.

기준 명세는 사용자 제공 [국세청 Swagger 1.1.0](https://infuser.odcloud.kr/api/stages/28493/api-docs?1728017570963)다.
호출 주소는 검증된 HTTPS `https://api.odcloud.kr/api/nts-businessman/v1`로 고정하며,
상태조회는 `POST /status`, 진위확인은 `POST /validate`, 본문은 JSON, 응답은 `returnType=JSON`이다.
URL·프록시·redirect를 통해 다른 대상에 인증정보가 전달되지 않도록 임의 base URL·redirect·환경 프록시를 사용하지 않는다.

`load_nts_settings()`를 명시적으로 호출할 때만 기존 규칙대로 루트 `.env`와 프로세스의
`NTS_API_KEY`를 읽는다. 프로세스가 우선하고 `${...}` 치환을 하지 않는다.
프로세스 환경만 사용하려면 `load_nts_settings(env_file=None)`을 호출한다.
키 누락·공백·제어문자·비 ASCII·과도한 길이는 비밀값 없는 설정 오류로 거부한다.
설정 repr에는 키가 없으며 기존 앱 시작에 국세청 키를 필수로 추가하지 않았다.
사용자가 준비한 `.env`는 읽기만 했고 값·계정·파일을 수정하지 않았다.

명세의 헤더 인증 대안과 공공데이터포털 [인증 안내](https://www.data.go.kr/images/biz/swagger-guide/multi_swagger_guide.pdf)에 따라
`Authorization: Infuser <NTS_API_KEY>`를 사용한다. 가상 번호 호출로 이 서비스의 헤더 인증을 직접 확인했다.
키를 query에 넣지 않으므로 일반 HTTPX 요청 로그의 URL에도 키가 들어가지 않는다.
헤더/본문을 임의로 덤프하는 외부 진단 도구까지 마스킹하는 구현은 아니므로 그런 로그를 추가하지 않는다.

내부 사용 예(비밀값·실제 사업자 정보 없이 표기):

```python
from app.core.config import load_nts_settings
from app.services.nts import NtsClient

async with NtsClient(load_nts_settings()) as client:
    status = await client.status("0000000000")
    result = await client.validate("0000000000", "20000101", "SYNTHETIC TEST")
```

- 한 호출에서 사업자 1건만 처리한다. 번호는 10자리 ASCII 문자열 또는 `000-00-00000` 형태를 받아
  하이픈을 제거하고 선행 0을 보존한다. 개업일자는 실제 달력 날짜의 `YYYYMMDD`/`YYYY-MM-DD`를 받아 정규화한다.
- 대표자명은 NFC·앞뒤 공백 정규화 후 비어 있지 않은 최대 100 Unicode code point로 제한하고
  제어문자·surrogate를 거부한다. 이는 호출부의 내부 입력 한도이며 공통 API/UI 계약을 확정하지 않는다.
- 결과는 `BusinessStatus`의 계속사업/휴업/폐업/미등록 또는 `BusinessValidation`의 일치 여부와
  최소 상태 정보다. `matched=True`는 입력 일치이며, 실제 사업주·영업 허용·매장 권한을 뜻하지 않는다.
- 결과의 사업자번호는 repr에서 숨기고, 대표자명·공급자 메시지·응답의 `request_param`은 반환/보관하지 않는다.
  원문 응답·요청·토큰·키를 앱 로그에 기록하지 않는다. 이 클라이언트에는 DB·캐시·파일 저장이 없다.
- HTTP client는 `async with`로 소유·종료한다. 기존 HTTPX 0.28.1을 사용하고 신규 패키지는 추가하지 않았다.
  전체 호출/본문 수신 제한 시간은 기본 5초이며 Python에서 `NtsSettings(..., request_timeout=...)`로
  0초 초과 30초 이하를 설정할 수 있다. 응답은 identity encoding·JSON·64KiB 상한으로 제한한다.
- 빈/잘못된 JSON·중복 JSON key·잘못된 타입/개수·다른 사업자번호·누락 상태·모순된 집계는 실패다.
  선택적인 `match_cnt`/`valid_cnt`는 없는 경우 개별 항목을 검증하고, 있으면 결과와의 일치를 검사한다.
  실제 API는 가상 미등록/불일치 결과에서 해당 집계를 생략했으므로 이 경우를 회귀에 포함했다.
- 입력 오류는 `NtsInputError`, 인증 실패·제한 초과·timeout·외부 장애·거절·비정상 응답은
  고정 코드의 `NtsServiceError`로 구분한다. 외부 오류를 미등록/진위 불일치로 바꾸지 않는다.
  자동 재시도는 하지 않으며 취소를 호출자에게 전파하고 응답 스트림을 닫는다.

### 검증과 실행

공식 단위 검사에 실제 국세청 호출을 포함하지 않는다. `tests/test_nts_config.py`와
`tests/test_nts.py`는 가상 키·입력 및 HTTPX MockTransport로 정상/불일치/휴폐업·미등록,
입력 검증·설정 우선순위·키/개인정보 비노출·HTTP 오류·redirect 차단·timeout/취소·자원 해제를 확인한다.

실제 연결은 저장소 루트에서 아래 명령을 **명시적으로** 실행할 때만 수행한다.
기본으로 상태조회 1건, `--check-validation`을 붙이면 진위확인 1건을 추가하며 모두 고정된 가상 입력이다.
실제 사업자번호·대표자명을 인자로 받거나 원문 결과를 출력하지 않는다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_nts.py --check-validation
```

`--env-file <Git 제외 설정 파일>` 또는 `--process-env-only`도 지원한다. 성공/실패와 고정 오류 코드만 출력한다.
2026-12-03 실제 키로 가상 미등록 번호의 상태조회와 가상 입력의 진위 불일치 응답을 확인했다.
정상 등록 사업자의 실제 일치 결과는 개인정보를 사용하지 않았으므로 Mock 검증과 구분한다.
공식 `backend/scripts/check.py`에서 Backend 236개(기존 213 + 신규 23), ComfyUI Mock 7개와
`pip check`가 통과했다. 기존 TestClient deprecation 경고는 남아 있다.

목적·영향은 Backend의 국세청 외부 호출·설정·검증 도구다. Frontend/LLM/이미지/Infra·공통 계약·
DB/RLS·Migration·사용자 환경 파일은 수정하지 않았다. 사업자 검증 HTTP endpoint·저장·권한 연결은
공통 계약 변경 전 중단 지침에 따라 이 단계에서 진행하지 않는다.

## 개발 설정 공급과 실제 DB 검증 (2026-12-03)

이 PC에서 기존 Git 제외 `backend/.env.public-read`의 지정 개발 프로젝트·제한 LOGIN·CA 경로와
보호된 ACL을 확인했다. 별도 Git 제외 `backend/.env.public-read-runtime`에 OS 난수 기반 32바이트
cursor 키와 `local-development`/`local-v1`을 준비했다. 새 파일은 값을 쓰기 전에 현재 사용자만
접근하도록 ACL을 제한했다. JWT 설정에서 키를 가져오지 않았으며 기존 환경 파일·계정은 변경하지 않았다.
이 로컬 label·키는 GCP/운영 환경 공급·회전 정책의 합의를 의미하지 않는다.

`scripts/check_public_read_runtime.py`는 두 파일을 **명시적으로** 읽고, 검증한 DB·cursor 설정만
프로세스 환경에 공급한다. 파일의 `${...}` 치환을 하지 않고, 상속된 관리자 DB 설정이나 cursor
설정이 섞이지 않도록 해당 이름들은 제거 후 명시적 파일 값으로 대체한다. CA 상대 경로는 DB 설정
파일 기준의 절대 경로로 바꾼다. factory 자체의 프로세스 환경 전용 동작은 그대로 유지한다.
설정 파일·비밀값·DB 응답·cursor·원문 예외를 출력하지 않으며 실패는 고정 코드로 반환한다.

저장소 루트에서 읽기 전용 통합 검증:

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_runtime.py --database-env-file backend/.env.public-read --cursor-env-file backend/.env.public-read-runtime
```

이 명령은 실제 factory의 lifespan·제한 계정·TLS·SQL source와 프로세스 내부 HTTP client를 사용한다.
외부 HTTP socket을 열지 않으며 Migration·Seed·관리 계정·DML·SET ROLE을 실행하지 않는다.
최대 한 연결의 pool로 제한하여 연결 누수를 여분 연결로 숨기지 않게 하고, 목록은 최대 100페이지로 제한한다.
기존 가상 Seed가 있어야 성공한다. `pg_sleep(10)`을 실행한 자신의 읽기 전용 요청만 timeout/취소하고
transaction 정리·다음 SQL/API 성공·종료 후 닫힌 pool을 확인한다. 타인의 세션을 취소하지 않는다.

준비한 설정으로 loopback 개발 서버를 **명시적으로 실행할 경우에만** `--serve`를 붙인다.
이 경우에도 기존 Uvicorn 정제 로그 설정과 `--no-access-log`를 사용한다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_runtime.py --database-env-file backend/.env.public-read --cursor-env-file backend/.env.public-read-runtime --serve
```

이번 작업에서는 위 서버 실행 옵션을 사용하지 않았다. 설정 파일은 자동 생성·교체·회전하지 않으며
다른 개발 PC에서는 해당 사용자의 안전한 관리 경로로 별도 공급해야 한다.

### 실제 확인 결과와 구분

- 지정 개발 Supabase: factory 시작의 실제 제한 LOGIN 사전 검증, 인증서·호스트명 검증 TLS,
  공개 목록/상세·메뉴, 메뉴 cursor 2페이지, 비공개/자격 없음/삭제 부모의 404, 입력/cursor 오류,
  실제 SQL timeout→503·호출자 취소 후 단일 pool 재사용, 종료 후 pool 폐쇄를 확인했다.
- 현재 원격 가상 데이터의 공개 매장은 1개라 목록은 1페이지다. 원격 목록 cursor의 다음 페이지와
  공개 철회는 수행하지 않았으며, 아래 격리 DB의 검증 결과와 구분한다. 원격 데이터·정책은 변경하지 않았다.
- `pg_stat_ssl`은 PostgreSQL이 보는 연결 구간의 상태다. 최초 점검에서는 이 값이 false라 중단했으나,
  실제 asyncpg 클라이언트 transport에서 TLS 연결·CERT_REQUIRED·check_hostname을 확인했다.
  점검기는 클라이언트 구간을 직접 검사하고 PostgreSQL 값(false)은 별도 metadata로 기록한다.
  asyncpg 0.31의 내부 transport를 사용하는 진단이므로 드라이버 변경 시 재검증해야 하며,
  PostgreSQL 쪽 연결 구간의 보안 구성은 배포/Infra 후속 확인 대상이다. 검증 TLS를 비활성화하지 않았다.
- 임시 localhost PostgreSQL 17.12: 기존 SQL/RLS·목록 73페이지 대조와 함께 실제 개발용 factory의
  목록 cursor 연결·메뉴 cursor·공개 부모 철회/복구·실제 SQL timeout/취소·단일 pool 재사용/폐쇄를 통과했다.
  이 추가 경로는 짧은 수명의 localhost 인증서로 실제 TLS를 사용한다. 지정 프로젝트 guard만 해당 새
  loopback host/port/reader/database로 한정해 테스트 안에서 대체하며, 실제 앱의 프로젝트 guard는 바꾸지 않는다.
  기존 검사 경로의 관리자/기초 SQL 연결은 기존처럼 localhost TCP다. 검사 후 서버를 종료하고 TLS 개인 키를 삭제한다.
- Python 3.12.10에서 공식 `scripts/check.py`: Backend 213개(기존 205 + 신규 8), ComfyUI Mock 7개,
  `pip check` 통과. 신규 설정 공급 테스트는 가상 값만 사용하고 실제 DB 검사는 공식 단위 검사에 자동 포함하지 않는다.
  기존 TestClient deprecation 경고는 남아 있다.

로컬 실제 DB 검증 재현 명령은 기존과 같다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/test_public_read_postgres.py --bin-dir backend/.venv/public-read-postgres/pgsql/bin
```

변경 목적·영향은 Backend 개발 설정 공급·검증 도구·로컬 테스트다. 공통 계약·공용 파일·SQL·RLS·
다른 pipeline·의존성은 변경하지 않았다. Backend/Supabase 담당자는 제한 계정과 검증 범위를 검토하고,
Infra와는 배포 환경의 키/자격증명 공급·TLS 연결 경로·timeout·외부 HTTPS/로그를 후속 협의한다.
GCP 배포·외부 API 공개·Frontend/Android 실기기 통합은 이번 검증에 포함하지 않는다.

## 명시적 개발용 공개 조회 앱 (2026-12-03)

`app.public_read_dev:create_app` factory는 기존 제한 DB pool·`SQLPublicReadSource`·
cursor codec을 조립하는 별도 개발 실행 경로다. 기본 `app.main:app`은 기존처럼
공개 Router를 등록하지 않는다. 모듈 import와 factory 호출은 설정을 읽거나 DB에 연결하지 않는다.
공개 HTTP 필드·cursor·오류 계약 및 SQL·RLS·Migration은 변경하지 않는다.

앱 수명주기 시작 시 프로세스 환경변수만 읽는다. 루트 `.env`나
`backend/.env.public-read`를 자동으로 읽지 않으며, 누락 시 기존 관리 계정이나
가상 데이터로 대체하지 않는다. 아래 기존 변수들을 안전한 로컬 프로세스 설정으로 공급해야 한다.

| 설정 | 개발 경로에서의 의미 |
|---|---|
| `DATABASE_URL` | 지정 개발 프로젝트 `truck-sekwon`의 제한 LOGIN. 기존 로더의 TLS 강제·비밀값 비노출 규칙 적용 |
| `DATABASE_SSL_ROOT_CERT` | 필요한 공개 CA 경로. 생략/`system`이면 시스템 신뢰 저장소 사용 |
| `DATABASE_POOL_MAX_SIZE` | 기존 범위 1~20, 기본 5 |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | 기존 기본 10초. 이 경로에서는 pool 생성·SELECT 1·역할 사전 검증을 합친 시작 제한 시간과 pool 종료 제한 시간으로도 사용 |
| `DATABASE_COMMAND_TIMEOUT_SECONDS` | 기존 DB 명령 제한 시간, 기본 5초 |
| `PUBLIC_READ_CURSOR_KEY_BASE64` | JWT와 독립적으로 안전하게 공급한 기존 규격의 키. 자동 생성·fallback 없음 |
| `PUBLIC_READ_CURSOR_ENVIRONMENT`, `PUBLIC_READ_CURSOR_KEY_VERSION` | 같은 환경에서 일치시킬 명시적 환경·키 버전 |
| `LOG_LEVEL` | 기존 로그 수준 설정, 기본 INFO |

실제 URL·비밀번호·키를 명령 인자, 채팅, Git 또는 로그에 넣지 않는다.
아래 명령은 Backend 디렉터리에서 실행하는 **준비된 진입점의 사용 예**이며 이번 작업에서
실제 서버를 실행하지 않았다. Windows/Linux 모두 본인의 Python 3.12 환경 경로를 사용한다.

```powershell
cd backend
.venv/python312-env/Scripts/python.exe -m uvicorn app.public_read_dev:create_app --factory --host 127.0.0.1 --port 8000 --log-config uvicorn-log-config.json --no-access-log
```

프로젝트 불일치는 DB 연결 전에 거부한다. 연결은 기존 `open_database`의 검증 TLS와
읽기 전용 SELECT 1을 사용한다. 이후 repeatable-read/read-only transaction에서 기존
`audit_public_reader`로 실제 LOGIN·상속·RLS/FORCE·컬럼 권한 등을 검증한 뒤에만
`PublicReadRuntime`을 준비한다. 일반 관리자 pool을 별도로 만들지 않는다.
역할 사전 검증은 실제 RLS 정책의 모든 분기·함수 경로 검증을 대신하지 않는다.

Router는 앱 생성 시 한 번 등록하고 각 요청에서 그 앱 수명주기의 runtime을 얻는다.
runtime 준비 전·종료 후에는 기존 `SERVICE_UNAVAILABLE` 503/no-store로 처리한다.
요청마다 SQL 공급자의 기존 권한 검증을 다시 수행한다. 요청 시간에는 설정 파일이나 키를 다시 읽지 않는다.
시작 실패·취소 및 종료 때 runtime 참조를 먼저 비우고 pool을 닫으며, pool 종료 지연·실패·취소는
기존 `close_database`의 강제 정리 규칙을 따른다. 연결 생성 중의 실패·취소 정리는 `open_database`가 맡는다.
같은 앱을 다시 시작해도 Router가 중복 등록되지 않고 runtime·pool은 수명주기별로 새로 준비된다.

source 제한 시간은 기존 기본 5초를 유지한다. Python에서 factory를 직접 호출할 때만
`create_app(source_timeout=...)`로 유한 양수 값을 명시할 수 있다. SQL pool 획득 대기는
source 제한 시간과 DB 연결 제한 시간 중 작은 값으로 제한한다.
이 값들은 Frontend·Gateway·DB의 최종 timeout budget 합의가 아니다.
시작 실패는 비밀값 없는 설정 오류 또는 일반 DB 검증 오류로 처리하며 취소는 전파한다.

신규 검증은 `tests/test_public_read_dev.py`와 `tests/test_public_read_sql_lifecycle.py`다.
가상 설정·pool·SQL reader로 앱 조립, 시작/종료·재시작·인스턴스 격리, 역할 거부,
timeout·취소·트랜잭션/lease 반환·pool 재사용, 기존 DTO·0/null/false·cursor·404 우선·503/500을 확인한다.
실제 SQL 실행이나 실제 DB rollback/RLS 동작 검증을 의미하지 않는다.
2026-12-03 Python 3.12.10의 `backend/scripts/check.py`에서 Backend 205개
(기존 183 + 신규 22), ComfyUI Mock 7개와 `pip check`가 통과했다.
기존 TestClient deprecation 경고는 남아 있다.

목적·영향 범위는 Backend 앱 조립·Router 내부 runtime 조회·로컬 실행·서비스 단위 테스트다.
공개 API 소비자인 Frontend의 JSON 계약과 다른 pipeline 구현에는 변경이 없다.
Backend/Supabase 담당자는 자원 수명주기·권한 검증을, 후속 Infra 리뷰에서는
배포 환경 자격증명·cursor 키 공급과 timeout·외부 HTTPS·로그를 확인한다.
공용 문서·환경 예시·배포 설정·다른 서비스는 수정하지 않는다.
실제 개발 DB 접속·외부 API 공개·GCP 배포·Frontend/Hermes 통합 검증은 별도로 진행해야 한다.

## 공개 DB 준비 후보 (2026-12-02)

사용자가 `truck-sekwon` (`dqigijwlalqspzffvrfh`)을 개발 전용으로 확정했다.
공개 Schema·RLS·컬럼 GRANT·제한 역할·가상 Seed SQL과 SQL 공급자를 구현하고 임시 로컬 PostgreSQL에서 검증했다.
2026-12-02 사용자 승인 후 지정 Supabase 개발 DB에도 적용하고 실제 제한 로그인과 API를 검증했다.
PR #35 `4bb232e`의 문서 수정본을 공동 계약 초안 기준으로 통합했다. 이 작업이 팀의 계약 최종 합의를 대체하지 않는다.
적용 조건·역할별 범위·순서·복구는 [Supabase 검토 기준](../supabase/policies/public-read.md)에 기록한다.

`scripts/check_public_read_db.py`는 명시적으로 실행할 때만 기존 설정으로 읽기 전용 검사를 수행한다.
`quokka_public_reader` 실제 로그인과 제한 그룹, 상속·우회·소유권, Schema CREATE,
전체 사용자 테이블의 유효 컬럼 권한과 후보 테이블 RLS/FORCE를 검사한다.
`--verify-fixtures`는 Seed 행의 접근 범위·0/null·품절·비공개 컬럼 거부를 추가 확인한다.
프로젝트 지정, 실제 host/user의 프로젝트 일치, TLS, read-only transaction을 요구한다.
관리 계정은 거부하며 Migration·Seed·비밀번호 변경·SET ROLE을 실행하지 않는다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_db.py --project-ref dqigijwlalqspzffvrfh
```

기존 `.env`가 `postgres` 접속이면 `RESTRICTED_LOGIN_REQUIRED`로 실패하는 것이 정상이다.
이번 개발 DB의 제한 로그인 설정은 Git에서 제외된 `backend/.env.public-read`에만 별도로 저장했다.
기존 `.env`·`.env.example`·관리 계정은 보존했다. 새 설정 파일은 현재 로컬 사용자만 접근하도록 ACL을 제한했다.
제한 설정으로 검사하려면 다음을 사용한다. 프로세스 환경변수에 다른 DATABASE_URL이 있으면 기존 로더의 우선순위를 확인한다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_db.py --project-ref dqigijwlalqspzffvrfh --env-file backend/.env.public-read --verify-fixtures
```

실제 비밀번호·연결 URL을 채팅이나 Git에 넣지 않는다.
metadata 점검과 Seed 표본은 완전한 RLS·함수 권한·동시성 검증을 의미하지 않는다.
`app/services/public_read_sql.py`에 명시적 주입 방식의 SQL 공급자가 있다. 기본 공개 Router는 계속 비활성이다.

### SQL 공급자와 독립 DB 검증

`SQLPublicReadSource(restricted_pool)`을 `PublicReadRuntime`의 source에 명시적으로 주입한다.
공급자는 요청마다 역할 사전 점검과 카탈로그·부모·page 조회를 하나의 repeatable-read/read-only transaction에서 수행한다.
HTTP 계층이 서명·scope·정렬 위치를 검증한 후 **위치 tuple만** 공급자에 전달한다. raw cursor·키는 전달하지 않는다.
목록은 모든 필터·상태·거리·정렬·keyset 조건을 SQL에서 적용한 뒤 limit+1을 선택하고,
그 매장의 완전한 상태 회차를 읽어 기존 Python 계산과 대조한다. 메뉴 검색에는 일치하는 공개 메뉴 이름만 읽는다.
상세는 대상 매장과 회차만, 메뉴는 공개 부모 EXISTS와 대상 메뉴 page만 읽는다.
카탈로그는 각각 최대 5,000행, 선택 매장의 상태 회차는 총 10,000행이다. 초과는 503이며 부분 데이터로 상태를 추론하지 않는다.
metadata 감사의 상한은 별도로 10,000행이다. SQL이 DB 내부에서 검사하는 전체 행 수를 LIMIT으로 제한한다는 의미는 아니다.
목록 전역 정렬의 실행 계획·부하, 실제 지역 원천·좌표 공개 정책, 환경별 timeout budget은 배포 전 검토한다.

공식 PostgreSQL Windows 다운로드가 안내하는 EDB portable ZIP 17.12를 ignored `backend/.venv/`에만 풀어 검증했다.
설치·시스템 PATH·서비스 등록 없이 localhost 임시 클러스터를 만들고 종료한다. 신규 Python 패키지는 없다.
실행 명령은 다음과 같으며 `.env`·Supabase에 연결하지 않는다. 바이너리 준비는 별도이며 검사기가 다운로드하지 않는다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/test_public_read_postgres.py --bin-dir backend/.venv/public-read-postgres/pgsql/bin
```

실제 제한 SCRAM 로그인으로 RLS·비공개 컬럼·쓰기·DDL·TRUNCATE·역할 상승 거부,
Migration rollback·재적용 충돌·Seed guard·제약·카탈로그 변경·부모 공개 철회를 검증했다.
가상 매장 40개 등을 추가한 목록 73페이지를 기존 전체 snapshot 계산과 비교하고 상세·메뉴·0/null·400/404,
SQL 취소·pool 재사용·상한 초과503·RLS 해제 시 차단도 검사한다. 운영 데이터·대규모 부하/Supabase 환경 검증은 별도다.
일반 회귀 명령은 `backend/scripts/check.py`이며 실제 PostgreSQL 검사는 자동 실행하지 않는다.
최종 일반 회귀는 Python 3.12.10에서 Backend 183개, ComfyUI Mock 7개 및 `pip check`가 통과했다.
실제 Supabase에서도 제한 계정의 권한·Seed 검증과 쓰기/DDL/역할 상승 7종 거부, SQL HTTP 검사 23개가 통과했다.
`anon`·`authenticated`·`service_role`의 새 업무 테이블 접근은 모두 차단되고 6개 테이블에 RLS/FORCE를 확인했다.
점검기는 객체 ACL과 Schema USAGE를 함께 계산한다. Schema 접근이 없는 기본 통계뷰의 SELECT 표기를 실제 읽기 권한으로 오인하지 않는다.
외부 Uvicorn/ngrok/NGINX API와 기본 공개 Router는 활성화하지 않았다. 환경별 cursor secret·timeout·로그/프록시 검증은 공개 전 조건이다.
아래 기존 baseline/PR 기록에서 SQL 미구현·DB 검증 미실행으로 표현한 부분은 해당 단계의 기록이며 현행 상태는 이 절을 기준으로 한다.
기존 TestClient deprecation 경고는 남아 있다.

Python 3.12·FastAPI 앱 생성·환경 설정·로그·DB 자원 관리·검증 실행의 기초 baseline이다.
`create_app()`은 설정 읽기나 외부 연결 없이 독립된 앱을 만들고, 기존 `app.main:app`
실행 경로를 유지한다. 설정 검증과 DB 연결은 lifespan 진입 시 수행한다.

Supabase PostgreSQL에는 `asyncpg`로 접속한다. 앱 시작 시 읽기 전용
`SELECT 1`을 확인하고 종료 시 풀을 정리한다. JWT 검증기와 인증 의존성은 독립 모듈로 제공한다.
업무 테이블·보호 API·매장 인가·RLS는 아직 구현되지 않았다.
현재 풀의 기본 트랜잭션은 읽기 전용이며 사용자 API에 연결하지 않는다.

## 의존성과 실행

팀 기준은 Python 3.12다. 저장소 루트에서 가상환경을 만들고 설치한다.

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
cd backend
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-config uvicorn-log-config.json --no-access-log
```

Linux에서는 `python3.12 -m venv backend/.venv`와 `.venv/bin/python`을 사용한다.
Backend Dockerfile도 `python:3.12-slim`을 사용한다. 다른 서비스의 환경은 변경하지 않는다.

직접 의존성은 현재 Python 3.12에서 검증한 FastAPI 0.165.0, Uvicorn 0.54.0,
asyncpg 0.31.0, python-dotenv 1.2.1, PyJWT[crypto] 2.15.1, HTTPX 0.28.1로 고정한다.
이 버전은 Backend 범위의 기준이며 팀 전체 lock 도구·정책을 확정하지 않는다.
전이 의존성 전체 lock은 아직 없으므로 설치 시점에 따라 달라질 수 있고 `pip check`로 확인한다.

`asyncpg==0.31.0`은 비동기 SQL·트랜잭션·연결 풀을 한 라이브러리로 제공한다.
동기 드라이버의 스레드 실행이나 ORM 도입 없이 연결부터 검증하기 위해 선택했다.
`python-dotenv==1.2.1`은 로컬 설정 로딩에 사용한다. PyJWT의 암호화 확장은 비대칭 서명 검증에,
HTTPX는 비동기 JWKS 조회와 FastAPI 테스트에 사용한다. 직접 암호화 구현이나 동기 키 조회를
추가하지 않고 검증된 라이브러리를 사용한다. 이 의존성은 Backend 안에만 적용한다.

## 설정

기본적으로 저장소 루트 `.env`를 읽는다. 프로세스 환경변수가 파일보다 우선하며
파일 값의 `${...}` 치환은 하지 않는다. 비밀번호에 포함된 달러 기호도 그대로 보존한다.
컨테이너·공유 환경에서는 비밀정보를 환경변수로 주입한다.

| 변수 | 필수 | 기본값·의미 |
|---|---|---|
| `DATABASE_URL` | 예 | PostgreSQL URI. 실제 비밀값은 Git·로그에 넣지 않는다. |
| `DATABASE_SSL_ROOT_CERT` | 아니오 | 서버 CA 파일 경로. 생략하면 OS의 기본 신뢰 저장소를 사용한다. |
| `DATABASE_POOL_MAX_SIZE` | 아니오 | 프로세스당 최대 5개, 허용 1~20. 워커·레플리카 수를 곱해 예산을 조율한다. |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | 아니오 | 접속·풀 획득·종료 대기 각 10초. |
| `DATABASE_COMMAND_TIMEOUT_SECONDS` | 아니오 | 쿼리 대기 5초. |
| `LOG_LEVEL` | 아니오 | INFO. DEBUG/INFO/WARNING/ERROR/CRITICAL, 대소문자 무관. |

`LOG_LEVEL`도 파일보다 프로세스 환경변수가 우선한다. 잘못된 값은 비밀값을 출력하지 않고
시작을 실패시킨다. 설정 누락·연결 실패는 기존 내부 예외로 처리한다. 공개 API 오류
envelope·오류 코드·버전 prefix는 이번 baseline에서 새로 정의하지 않는다.

`app` 로거에는 시간·수준·모듈명·메시지를 출력하는 콘솔 handler를 한 번만 등록한다.
앱 시작·종료·실패 분류 등 안전한 이벤트만 기록하며 DB 연결 인자·원문 예외·입력·토큰을
기록하지 않는다. 이는 임의의 민감한 로그를 자동 마스킹하는 필터가 아니다.
Uvicorn·외부 라이브러리·루트 로거 설정은 변경하지 않는다.

URI의 사용자명·비밀번호에 예약 문자가 있으면 percent-encoding한다.
`sslmode`는 생략하거나 `verify-full`만 허용한다. `sslrootcert`를 URI에 넣을 수도 있으며
별도 CA 환경변수가 우선한다. 상대 CA 경로는 읽은 `.env`의 디렉터리를 기준으로 한다.
`sslrootcert=system`은 OS 기본 신뢰 저장소 사용을 뜻한다.
`pgbouncer=true/false`는 클라이언트 힌트로만 받아 PostgreSQL에 전달하지 않는다.
다른 URI 쿼리 옵션과 중복 옵션은 거부한다. 드라이버의 자동 prepared statement 캐시는
끄므로 개발자가 제공한 Supabase transaction pooler URI도 캐시 충돌을 피할 수 있다.
엔드포인트를 자동 변경하지 않으며 직접·session pooler·transaction pooler 연결은 구별한다.

TLS 인증서·호스트 검증에 실패하면 접속을 중단한다. Supabase에서 내려받은 올바른
서버 CA를 지정한다. 인증서 검증을 끄는 우회는 제공하지 않는다.

Supabase에서 내려받아 실제 접속에 사용한 공개 CA 인증서를
`backend/certs/prod-ca-2021.crt`에 포함한다. 개인키·DB 비밀번호는 포함하지 않는다.
프로젝트 루트 `.env`에서 다음 경로를 지정하면 저장소의 인증서를 사용할 수 있다.

```dotenv
DATABASE_SSL_ROOT_CERT=backend/certs/prod-ca-2021.crt
```

컨테이너에서는 이미지에 복사된 경로 또는 마운트 경로를 지정한다. 다른 환경의 CA가
필요하면 해당 환경의 파일 경로를 지정한다. Supabase CA 교체 시 공식 제공 인증서와
대조해 파일을 갱신하고 TLS 검증·실제 읽기 전용 연결을 다시 확인한다.

파일을 변경하지 않고 실행 프로세스에만 지정하려면 저장소 루트에서 다음을 실행한다.

```powershell
$env:DATABASE_SSL_ROOT_CERT = (Resolve-Path backend/certs/prod-ca-2021.crt).Path
cd backend
.venv/Scripts/python.exe -m app.core.database
```

## JWT 인증 기반

[합의 기록과 후속 협의](docs/auth-decisions.md)에 PR #10의 승인·종료 상태와 구현 경계를 기록했다.
Frontend가 전달한 Supabase Access Token의 서명을 검증하며 로그인·토큰 발급은 Supabase Auth의 책임이다.
현재 앱은 검증기를 자동 생성하거나 보호 라우터를 활성화하지 않는다. 기존 앱 시작에 JWT 설정이
추가로 필수가 되는 것은 아니며, 아래 설정은 `load_jwt_settings()`를 호출할 때 필요하다.

| 변수 | 검증기에서 필수 | 의미 |
|---|---|---|
| `SUPABASE_URL` | 예 | 프로젝트의 HTTPS origin. 경로·인증정보·query를 넣지 않는다. |
| `SUPABASE_JWT_AUDIENCE` | 예 | 실제 Access Token에 기대하는 audience 한 개. 자동 추정하지 않는다. |
| `SUPABASE_JWT_ALGORITHMS` | 예 | 실제 서명 방식. ES256 또는 RS256, 전환 시 명시적 쉼표 목록. |
| `SUPABASE_JWT_ISSUER` | 아니오 | 기본은 프로젝트 URL + `/auth/v1`. 실제 발급자와 정확히 일치해야 한다. |
| `SUPABASE_JWKS_URL` | 아니오 | 기본은 프로젝트 URL + `/auth/v1/.well-known/jwks.json`. 같은 HTTPS origin과 해당 경로만 허용한다. |

실제 audience·알고리즘은 프로젝트 인증 설정을 확인해 제공해야 한다. 토큰이나 JWKS에 적힌 값을
허용 정책으로 자동 채택하지 않는다. Publishable Key·Secret Key·DB 비밀번호는 JWT 검증에 사용하지 않는다.
공용 `.env.example`과 실제 `.env`는 이번 작업에서 변경하지 않았다.

Backend 작업 경로에서의 내부 사용 예시는 다음과 같다. `access_token`은 호출자가 받은 입력이며
예제에 실제 값을 넣거나 결과·토큰을 로그로 출력하지 않는다.

```python
from app.core.config import load_jwt_settings
from app.security.jwt import jwt_verifier

async def verify_input(access_token: str):
    async with jwt_verifier(load_jwt_settings()) as verifier:
        return await verifier.verify(access_token)
```

위 예시는 한 번의 검증과 자원 해제만 보여준다. 실제 앱에서는 컨텍스트를 lifespan당 한 번 열어
HTTP 클라이언트와 키 캐시를 요청 간 재사용하고 종료 시 닫는다. import 시에는 외부 연결이 없다.

`authentication_dependency(verifier)`는 단일 Authorization Bearer 헤더만 읽는다.
query·쿠키·body의 사용자 ID로 인증하지 않는다. `AuthenticatedUser`에는 검증된 UUID와 만료만 담고
사용자 메타데이터·토큰·매장·관리자 권한은 담지 않는다.

`MissingAccessToken`, `InvalidAccessToken`, `AuthenticationUnavailable`은 내부 예외다.
키 조회 장애를 잘못된 토큰과 구분하며 실제 API의 HTTP 상태·오류 응답 변환은 별도 계약으로 연결한다.
의존성을 그대로 라우터에 추가하는 것만으로 HTTP 오류 처리가 완성되지는 않는다.

키 캐시는 기본 300초, 재조회 간격 30초, 전체 조회 제한 5초다. 응답은 최대 64 KiB·64개 키이며
압축·리다이렉트·외부 키 헤더는 거부한다. TLS 검증은 켜져 있고 프록시 환경변수를 자동 사용하지 않는다.
JWT는 최대 16 KiB, ES256·RS256만 지원한다. 만료·위조·다른 issuer/audience·필수 claim 누락을 거부한다.
30초는 백엔드의 직전 조회 시도 이후 다음 JWKS 조회가 가능해질 때까지의 대기 간격이다.
실제 재조회는 필요한 검증 요청이 들어왔을 때 수행한다. 새 키 반영·키 폐기 완료 시간을 보장하지 않는다.
[Supabase Edge도 JWKS를 10분간 캐시](https://supabase.com/docs/guides/auth/signing-keys#public-key-discovery-and-caching)하므로
재조회한 응답에도 새 키가 없거나 폐기된 키가 남아 있을 수 있고, 이를 백엔드가 다시 캐시할 수 있다.
키 교체 전 예비 키가 실제 프로젝트 JWKS 응답과 각 백엔드 인스턴스의 캐시에 반영됐는지 확인하는
운영 절차·관측 방법은 [후속 협의 항목](docs/auth-decisions.md#후속-협의와-반영-경계)이다.
만료된 로컬 캐시로 조회 장애를 우회하지 않는 정책만으로 상위 캐시의 최신성까지 보장하지 않는다.
로그아웃의 즉시 토큰 폐기·매장 인가·RLS는 별도 작업이다.

JWKS 조회 도중 요청이 취소되면 취소는 호출자에게 그대로 전달한다. 조회 결과를 받지 못한 상태에서는
재조회 대기 간격 동안 알 수 없는 키를 `InvalidAccessToken`으로 단정하지 않고
`AuthenticationUnavailable`로 구분한다. 이때도 유효한 기존 캐시 키는 사용할 수 있지만 만료 키는
사용하지 않는다. 조회를 기다리는 다른 요청 하나의 취소는 진행 중인 조회를 중단하지 않는다.
이는 내부 실패 분류의 보완이며 HTTP 상태·오류 envelope나 앱 시작 설정을 변경하지 않는다.

## 검증

`backend/`를 작업 경로로 실행한다. 단위 테스트는 `.env`와 외부 DB를 사용하지 않는다.
다음 한 명령으로 Python 3.12 확인, 두 테스트 묶음, 의존성 호환성 검사를 수행한다.
다른 작업 디렉터리에서도 스크립트의 절대 경로로 실행할 수 있으며 실패 시 즉시 종료한다.

```powershell
.venv/Scripts/python.exe scripts/check.py
```

Python 기준 불일치는 종료 코드 2, 테스트·의존성 실패는 해당 단계의 실패 코드를 반환한다.
실제 DB 연결 검사는 기본 검증에 포함하지 않는다. 각 묶음만 실행하려면 다음을 사용한다.

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests -p "test_*.py" -v
```

기존 ComfyUI Mock 회귀 테스트는 별도로 실행한다. GPU·ComfyUI 서버를 사용하지 않는다.

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests/foodtruck-api-check -p "test_main.py" -v
```

개발·격리 테스트 DB를 확인한 뒤 실제 연결만 점검하려면 다음을 실행한다.
테이블을 읽거나 만들지 않으며 읽기 전용 `SELECT 1`만 수행한다.

```powershell
.venv/Scripts/python.exe -m app.core.database
```

성공 시 비밀값 없는 통과 메시지와 종료 코드 0, 실패 시 정제된 오류와 종료 코드 1을 반환한다.
현재 `/health`는 앱 생존 확인이며 응답은 `{"status":"ok"}`다. 매 요청 DB를 검사하지 않는다.
앱 시작 시 설정·DB 점검이 실패하면 시작 자체가 실패한다.

2026-11-27 JWT 기반 포함 검증: Python 3.12.10에서 백엔드 단위 테스트 62개와
기존 ComfyUI 테스트 7개, `pip check`가 통과했다.
테스트는 Python 표준 라이브러리 `unittest`를 사용한다. 설치된 Starlette에서 기존 HTTPX
TestClient 사용의 deprecation 경고가 발생하지만 테스트 실패는 아니다.

2026-11-30 안정성 점검에서는 수정 전 백엔드 62개·ComfyUI Mock 7개·`pip check`가 통과했다.
추가한 회귀 검사에서 유효 캐시를 가진 상태의 JWKS 갱신 취소 후 새 키 조회가 토큰 무효로
잘못 분류되는 결함을 먼저 재현하고 수정했다. 취소 후 실패 분류·재조회 복구, 만료 키 거부,
대기 요청 취소 시 공유 조회 유지의 테스트 3개를 추가했다.
저장소 루트에서 다음 명령으로 Python 3.12.10의 백엔드 65개·ComfyUI Mock 7개와
의존성 호환성 검사가 모두 통과했다. 실제 DB·Supabase·OpenAI·GPU는 호출하지 않았다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check.py
```

위 실행기는 해당 PC의 기존 격리 환경 경로다. 다른 개발자는 앞의 표준 가상환경 명령을 사용한다.
Windows에서 검증했으며 Linux 실행·Docker 빌드·실제 통합 환경 검증은 이번 점검에 포함하지 않았다.

이전 DB 연결 작업에서는 기본 신뢰 저장소만 사용한 실제 접속이 TLS 검증 코드 19로 실패했으나,
`backend/certs/prod-ca-2021.crt`를 실행 프로세스의 `DATABASE_SSL_ROOT_CERT`로 지정한 뒤
Python 3.12.10에서 TLS 인증서·호스트 검증, DB 인증 및 읽기 전용 `SELECT 1`이 통과했다.
검증 실행기는 로컬 격리 환경 `.venv/python312-env/Scripts/python.exe`였다.
`.env`·DB 데이터는 변경하지 않았으며, RLS·사용자 권한 검증은 수행하지 않았다.
이번 검증에서는 실제 DB·외부 API를 호출하지 않았다. JWT 테스트는 테스트 중 생성한 가짜 EC·RSA 키와
Mock HTTP를 사용한다. 실제 Supabase 토큰·카카오 로그인·배포 환경 CORS는 아직 검증하지 않았다.

## Docker 실행

저장소 루트에서 `docker build -t quokka-backend:baseline backend`로 빌드한다.
빌드 컨텍스트는 `backend/`이며 `.dockerignore`로 로컬 환경·캐시·테스트 등을 제외한다.
이미지에는 고정한 실행 의존성, `app/`, 공개 `certs/`만 복사한다. `.env`나 로컬 가상환경을
이미지에 넣지 않는다. 기본 CA 경로는 `/app/certs/prod-ca-2021.crt`이며 환경변수로 덮어쓸 수 있다.

호스트 프로세스에 `DATABASE_URL`을 안전하게 제공한 뒤 다음처럼 실행할 수 있다.
실제 값은 명령 인자나 로그에 적지 않는다. 운영 비밀정보 공급 방식은 인프라와 협의한다.

```powershell
docker run --rm -e DATABASE_URL -p 127.0.0.1:8000:8000 quokka-backend:baseline
```

현재 작업 PC에는 Docker CLI가 없어 이미지 빌드·컨테이너 실행은 미검증이다.
Dockerfile·복사 범위·CA 경로만 정적으로 확인했으며 통합 실행이나 배포 성공을 의미하지 않는다.

## 남은 권한 작업

Supabase API 키는 SQL 연결에 사용하지 않는다. 사용자 JWT는 PostgreSQL에 자동 전달되지 않는다.
일반 점주 요청에 이 풀을 연결하기 전에 JWT 검증기를 보호 API에 연결하고 매장 인가·최소 권한 DB 역할·RLS 사용자 문맥을
합의하고 구현해야 한다. 연결 성공만으로 RLS가 적용되었다고 판단하지 않는다.
테이블·정책·Migration·공통 API 계약은 이번 구현 범위에 포함하지 않는다.

인증 전달은 [PR #10](https://github.com/mackievboy/quokka-ai-project/pull/10)의 Bearer 방향으로 진행한다.
승인·추가 확인과 남은 항목은 [합의 기록](docs/auth-decisions.md)을 따른다.
브라우저 토큰 저장·갱신·로그아웃·CORS·공통 응답 형식과 실제 업무 API 연결은 후속 협의 대상이다.
CI·공용 `.env.example`·루트 README·AGENTS의 현황 갱신은 공용 파일이므로 이번 변경에서 제외한다.

## 공개 조회 HTTP 어댑터 후보 (2026-12-02)

PR #24의 순수 조회·HMAC cursor 계산 위에 PR #20(`30bdeb2`)의 Backend DTO/입력/오류
검토안을 구현했다. 이는 공식 공통 API 계약 확정이나 실제 DB/RLS 연결 완료가 아니다.
Frontend의 조건부 DTO 수용 범위를 따르며 선택지 상한·이미지 규격·배포 설정은 확정하지 않는다.

| Backend 파일 | 목적 |
|---|---|
| `app/schemas/public_read.py` | 공개 매장 목록·상세·메뉴·현재/다음 회차 DTO와 명시적 허용 필드 투영 |
| `app/api/public_read.py` | 입력 검증·로컬 오류 처리·HTTP 라우터와 OpenAPI 입력 표기 |
| `app/services/public_read_source.py` | 비동기 snapshot 공급 경계·제한 시간·메뉴 페이지 계산 |
| `app/services/public_read.py` | 기존 조회 계산 재사용. 메뉴 ID/가격/정렬 순서와 매장 소개를 내부 자료형에 추가 |
| `tests/test_public_read_api.py` | 가상 데이터 HTTP·DTO·자원 해제 검증 |

라우터 후보는 `GET /stores`, `GET /stores/{store_id}`, `GET /stores/{store_id}/menus`다.
목록은 q/category/region/open_now/sort/latitude/longitude/limit/cursor,
상세는 latitude/longitude, 메뉴는 limit/cursor를 받는다.
시·도/시·군·구 필터만 지원하며 읍·면·동·반경·선택지/기간별 일정 API를 추가하지 않았다.
일정은 상세의 current_session/next_session에 공개 허용 필드만 투영한다.

`create_app(public_read_runtime=runtime)`에 `PublicReadRuntime`을 명시적으로 전달할 때만
라우터가 등록된다. runtime은 `async snapshot()` 공급자, 별도 키/환경/키 버전/시계가 주입된
`CursorCodec`, 공급자 제한 시간(내부 기본 5초)을 받는다. 상태 계산과 cursor는 요청마다
한 번 읽은 같은 시각을 사용한다. 기본 `app.main:app`은 계속 `/health`만 등록하며
업무 데이터·가상 카탈로그·개발 키를 기본 제공하지 않는다. 앱 lifespan의 기존 DB 연결
검사는 유지하므로 runtime 주입 자체가 실제 DB 시작 검사를 생략하지 않는다.
독립 API 테스트는 DB lifespan이 없는 테스트 앱에 이 라우터를 등록한다.

snapshot은 해당 계산에 필요한 전체 회차(취소/휴무 포함), 매장·메뉴, 활성 카테고리 이름과
지역 이름·계층·버전을 일관되게 제공해야 한다. 기간별 일정 페이지로 현재/다음 상태를
계산하지 않는다. 공급자는 매 요청 새로 호출하며 공개 자격의 긍정 결과를 캐시하지 않는다.
비정상 boolean flag·카탈로그 누락·DTO 제약 위반은 정상 빈 결과로 바꾸지 않는다.
기존 내부 `Menu(name)`만으로 검색 계산은 가능하지만 HTTP 메뉴 응답에는 실제 UUID가
필요하다. ID가 없으면 임의 ID를 만들지 않고 503으로 처리한다.

공개 응답은 nullable 키를 생략하지 않고 is_open의 null/false/true, distance_m의 null/0,
price의 null/0을 구분한다. 사업자번호·점주 ID·권한·객체 키·내부 진단은 투영하지 않는다.
이미지 공개 자격과 중계가 준비되지 않았으므로 thumbnail_url은 항상 null이다.
가격은 KRW 정수 0~100000000 또는 null이며 bool/실수/문자열은 거부한다.
일반 이름은 최대 100자, 소개는 최대 2000자이고 NFC/앞뒤 공백 정규화 후 검증한다.
이 제약을 LLM 광고 입력 제약으로 적용하거나 값을 임의로 절단하지 않는다.

중복/미지원 query·잘못된 UUID/필터/좌표는 INVALID_QUERY 400,
cursor 변조·만료·조건/키/카탈로그 불일치는 INVALID_CURSOR 400이다.
메뉴는 부모 공개 여부를 cursor 검사 전에 확인하며 없는/비공개/삭제 부모는 같은
STORE_NOT_FOUND 404다. 공급자 장애·데이터 검증 실패는 SERVICE_UNAVAILABLE 503,
예상 밖 오류는 INTERNAL_ERROR 500으로 구분한다. 알려진 공급자 장애는 공급자가
`ReadSourceUnavailable`로 변환해야 하며, 취소는 호출자에 전달하고 공급 자원을 정리한다.
오류 body는 `{error:{code,message,fields}}`이며 원문 값·예외·SQL·검증 input/context를 넣지 않는다.
이 로컬 오류 정책은 해당 라우트 처리에 한정된다. 미등록 경로 404와 지원하지 않는 메서드
405는 기존 FastAPI detail 형식을 유지한다. 처리된 성공/오류에는 no-store를 설정한다.
원문 query/cursor/좌표를 애플리케이션 로그에 기록하지 않으며 정제된 실패 분류만 기록한다.
Uvicorn/ngrok/프록시의 전체 접근·오류 로그 비노출은 환경별 후속 검증 대상이다.

검증 명령은 기존 `backend/scripts/check.py`다. 새 묶음만 실행하려면 `backend/`에서:

```powershell
.venv/python312-env/Scripts/python.exe -m unittest discover -s tests -p test_public_read_api.py -v
```

위 실행기는 해당 PC의 기존 Python 3.12 환경이다. 다른 개발자는 본인의 가상환경 경로를 사용한다.
Pydantic v2는 기존 FastAPI 설치 환경의 의존성을 사용하며 새 패키지 설치·의존성 파일 변경은 없다.

2026-12-02 Python 3.12.10에서 공식 검사로 Backend 135개(기존 100 + 신규 35),
ComfyUI Mock 7개와 `pip check`가 통과했다. 신규 검사는 필드 비노출·null/false·가격0/null,
검색/지역/좌표/중복 query·live page·cursor 만료/변조/조건/키/카탈로그 변경·부모404 우선,
정제된 503/500·제한 시간/취소 해제·OpenAPI를 포함한다. 기존 TestClient deprecation 경고는 남아 있다.
실제 DB/RLS·Supabase·OpenAI·R2·GPU·Docker·Android·배포 검증은 실행하지 않았다.

### 실제 DB 연결 전 중단 경계

다음 단계는 공통 ERD·API·보안 계약과 `supabase/`의 SQL 변경이 필요하다.
이번 소유 범위인 `backend/`를 넘어가므로 SQL·역할·정책을 생성/적용하거나 기존 풀에
이 라우터를 연결하지 않았다. 운영용으로 snapshot 전체를 적재하는 DB 어댑터도 만들지 않았다.

| 선행 작업 | 준비/검증 범위와 관련 리뷰 |
|---|---|
| 테이블·공개 컬럼 | 카테고리/지역 버전, 매장, 메뉴, 영업 회차/override의 PK/FK·상태·정렬·null·인덱스를 ERD와 Migration으로 일치. Backend·Frontend·Infra 리뷰 |
| 공개 DB 역할 | 공개 JSON 역할은 허용 컬럼만 읽고 사업자·membership·object_key·DML 접근 차단. 실제 접속 역할의 소유자/BYPASSRLS/상속/SET ROLE·함수/View 경유를 Infra와 검증 |
| RLS·공개 철회 | 부모·자식 행의 공개 조건, 취소/휴무의 내부 계산용 최소 컬럼, 공개 철회 후 새 요청 차단. JWT 연결 기반을 RLS 적용 증거로 사용하지 않음 |
| SQL 공급 어댑터 | 짧은 읽기 전용 요청 snapshot·취소/반납·유한 대기, 파라미터 바인딩·리터럴 검색, DB에서 조회 범위/페이지를 제한하는 계획. 전체 운영 데이터 메모리 적재 금지 |
| 실제 검증 | 합의한 개발 전용 DB에서 공개/비공개 A/B·컬럼 차단·역할 우회·동시성·회차 제약 검증. 필요 확장과 Migration/rollback 절차 검토 후 적용 |
| 공통 파일 | `docs/API_SPEC.md`, `docs/ERD.md`, `docs/SECURITY.md`, 필요한 `shared/` 계약·`supabase/` Migration/RLS 반영 범위를 별도 보고·협의 |

이 문서와 테스트는 실제 DB/RLS·R2·클라우드·기기·배포 검증을 대신하지 않는다.

## PR #29 인프라 의견 후속 구현 (2026-12-02)

목적은 실제 공개 조회 개발 API를 열기 전 cursor 설정·Backend 로그·조회 범위를 준비하는 것이다.
공개 응답 DTO·HTTP 규칙은 유지하고 기본 앱의 공개 조회 라우터를 활성화하지 않는다.
이번 변경은 Backend 내부 설정·공급자 인터페이스·로컬 실행에 한정한다.

### 환경별 cursor 설정

`app.core.config.load_cursor_settings()`는 명시적으로 호출할 때만 설정을 읽는다.
기존 설정과 같이 프로세스 환경변수가 파일보다 우선하며 `${...}` 치환을 하지 않는다.
공유 환경에서는 `load_cursor_settings(env_file=None)`으로 프로세스 환경만 읽을 수 있다.
아래 변수의 실제 값은 `.env.example`·Git·로그·채팅에 넣지 않는다.

| 변수 | 규칙 |
|---|---|
| `PUBLIC_READ_CURSOR_KEY_BASE64` | JWT와 독립적으로 생성한 난수 키의 표준 Base64. 공백/줄바꿈/비표준 padding 거부. 디코딩 후 32바이트 이상, 입력 최대 4096자 |
| `PUBLIC_READ_CURSOR_ENVIRONMENT` | 명시적 환경 식별자. 영문/숫자로 시작하는 1~64자 영문·숫자·`_ . -` |
| `PUBLIC_READ_CURSOR_KEY_VERSION` | 같은 형식의 명시적 키 버전. 같은 환경의 모든 인스턴스에서 같은 키와 함께 전환 |

키를 자동 생성하거나 JWT 설정에서 가져오는 fallback은 없다. `CursorSettings`의 repr에는
키가 없고, 오류에도 입력값을 넣지 않는다. `settings.codec(clock)`으로 기존 CursorCodec을
만들어 `PublicReadRuntime`에 주입한다. 실제 키·환경·버전 공급과 JWT 키와의 독립성은
Infra의 Secret 공급 절차에서 확인해야 하며, 길이 검사만으로 난수 품질이나 키 출처가 증명되지는 않는다.
자동 설정 읽기·새 환경변수만으로 라우터를 활성화하는 동작은 추가하지 않았다.

같은 환경 인스턴스 간 점검은 A에서 발급한 가상 검색 cursor를 B에서 이어 조회해 수행한다.
키·버전 불일치는 INVALID_CURSOR로 거부돼야 한다. 키 자체나 키 fingerprint를 공개하는
진단 Endpoint는 만들지 않는다. 환경 간 키는 분리하고, 회전 후 기존 cursor는 무효화한다.

### Backend 접근·서버 오류 로그

`app/core/http_logging.py`의 순수 ASGI 미들웨어가 요청 ID·고정 경로 라벨·전송한 HTTP 상태·
처리 시간(초)만 JSON으로 기록한다. 경로는 `/health`, `/stores`, `/stores/{store_id}`,
`/stores/{store_id}/menus`, `/unmatched` 중 하나다. 임의 경로에 담긴 값도 그대로 기록하지 않는다.
요청 ID는 서버에서 생성하며 query·Referer·Authorization·본문·사용자 ID를 수집하지 않는다.
앱이 응답 시작 전에 실패/취소되면 상태는 null이다. 실제 500 전송 여부는 서버 처리와 구분한다.

`uvicorn-log-config.json`은 정제된 접근 로그를 출력하고 Uvicorn 기본 접근 로그를 끈다.
Uvicorn 오류는 event/level/time만 기록하고 원문 메시지·인자·traceback·stack_info는 출력하지 않는다.
이는 서버 오류 로그를 제한하는 설정이며 임의 라이브러리 로그를 자동 마스킹하는 필터가 아니다.
Backend의 기존 lifecycle/실패 분류 로그는 유지한다. 원인 진단에 필요한 상세 정보는
비밀값·요청 원문 없이 별도로 설계해야 하며 이 설정을 끄고 원문 traceback을 수집하는 방식으로 대체하지 않는다.

Dockerfile은 설정 파일을 복사하고 `--log-config /app/uvicorn-log-config.json --no-access-log`로
실행한다. 로컬에서도 위 실행 명령의 두 옵션을 함께 사용한다. 기존 이미지/다른 실행 명령에는
설정이 소급 적용되지 않는다. 이미지 빌드·VM 배포·컨테이너 재생성은 이번 작업에서 실행하지 않았다.
ngrok/NGINX 설정·공유 로그와 실행 환경 override는 Infra와 별도 확인해야 한다.

### 요청별 데이터 공급 의도

Backend 내부 `PublicReadSource.snapshot()`은 `snapshot(request: PublicReadRequest)`로 변경했다.
현재 소비자인 HTTP 어댑터와 가상 공급자를 함께 갱신했으며 외부 JSON 계약은 변경하지 않았다.

| operation | 공급자에 전달하는 범위 | 데이터 준비 기준 |
|---|---|---|
| list | 정규화된 ReadQuery(검색·지역·좌표·정렬·limit), 요청 시각 | 현재/다음 판단에 필요한 완전한 회차와 검색용 공개 메뉴를 고려하되 향후 SQL에서 후보/페이지를 제한 |
| detail | 대상 store_id, 요청 시각 | 해당 매장과 현재/다음 상태 계산에 필요한 회차. 다른 매장은 반환하지 않음 |
| menus | 대상 store_id, limit, 요청 시각 | 해당 공개 부모와 공개/판매 메뉴. 다른 매장·업무 무관 데이터 조회 금지 |

상세/메뉴 공급 응답에 다른 매장이 섞이면 503으로 거부한다. 요청 객체 repr에는 검색 조건·
좌표가 들어가지 않으며 raw cursor·키도 공급자에 전달하지 않는다. 부모 공개 확인 후 cursor
검사와 기존 계산을 수행하는 순서는 유지한다.

**이 요청 의도만으로 실제 SQL 페이지 제한이 완성된 것은 아니다.** 공급자가 limit개만 잘라
반환하면 기존 계산의 검색/정렬/next_cursor 의미가 깨질 수 있다. 현재는 가상 snapshot 계산이며
SQL 연결 전에는 카탈로그·부모 확인·검증된 keyset 위치·필요 컬럼·limit+1 조회·완전한 상태 계산을
같은 요청 읽기 transaction 안에서 제공하는 구체적인 DB 경계를 검토해야 한다.
물리 Schema/역할/RLS 없이 전체 DB를 읽는 공급자를 임시로 붙이지 않는다.

### 사용자가 준비할 사항과 중단 경계

1. Backend·Supabase 담당자인 사용자와 개발 DB 및 제한 역할 적용을 진행한다. 별도 DB 담당자를 기다리지 않는다.
   프로젝트/환경 식별 정보와 준비 상태만 공유하고 자격증명은 안전한 서버 설정으로 공급한다.
2. 실제 개발 API를 열기 전에 Infra가 JWT와 별도로 생성한 cursor 키·환경·버전을 같은 환경의
   모든 Backend 인스턴스에 일치시켜 공급할 방법을 정한다. 비밀값을 채팅/PR에 첨부하지 않는다.
3. 공유 환경 적용 시점에 Backend·ngrok·NGINX 접근/오류 로그를 가상 검색어·좌표·cursor·Referer로
   대조한다. 정상뿐 아니라 400/404/405/500/503·upstream 연결 실패도 확인한다.
4. 사용자가 승인한 Backend·Supabase·지정 공통 문서 범위에서 SQL 공급자와 격리 DB 검증을 진행했다.
   사용자의 추가 승인으로 실제 개발 Supabase 적용·제한 계정 검증도 완료했다. Infra와는 비밀값 공급·gateway·로그·배포 영향을,
   Frontend와는 외부 계약·화면 전환 영향을 협의한다.

검증은 Python 3.12.10의 공식 `backend/scripts/check.py`로 Backend 153개(기존 135 + 신규 18),
ComfyUI Mock 7개와 `pip check`가 통과했다. 가짜 키의 길이/인코딩/누락/비노출·인스턴스 간
cursor 호환·요청별 공급 범위·다른 매장 차단과, 설치된 Uvicorn 0.54.0의 실제 h11 요청/예외/잘못된
HTTP 처리를 메모리 transport로 검증했다. 소켓 서버·Docker·실제 ngrok/NGINX·DB/RLS 검증은
실행하지 않았으며 기존 TestClient deprecation 경고는 남아 있다.

## 대표 이미지 중계 개발 후보

[구현·설정·검증 안내](docs/thumbnail-relay.md)를 참조한다. Frontend 준비 전에는 URL 반환을 비활성화하고 null을 유지한다.
