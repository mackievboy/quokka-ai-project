# Backend baseline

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
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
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

공개 조회의 필드·필수/null·검색·페이지·영업 경계·오류 예시와 리뷰 질문은
[Frontend 연동 협의안 8절](docs/frontend-integration-proposal.md#8-첫-공개-조회-계약-상세-후보--검토-대기)에 정리했다.
Frontend 확인 전의 Backend 제안이며 공식 API·ERD·shared 계약이나 업무 API 구현을 뜻하지 않는다.
