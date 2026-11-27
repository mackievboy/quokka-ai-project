# Backend PostgreSQL 연결

Supabase PostgreSQL에 `asyncpg`로 접속하는 연결 기반이다. 앱 시작 시 읽기 전용
`SELECT 1`을 확인하고 종료 시 풀을 정리한다. 업무 테이블·JWT 검증·매장 인가·RLS는
아직 구현되지 않았다. 현재 풀의 기본 트랜잭션은 읽기 전용이며 사용자 API에 연결하지 않는다.

## 의존성과 실행

팀 기준은 Python 3.12다. 저장소 루트에서 가상환경을 만들고 설치한다.

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
cd backend
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Linux에서는 `python3.12 -m venv backend/.venv`와 `.venv/bin/python`을 사용한다.
기존 Dockerfile의 Python 3.13은 팀 기준과 불일치하며 이번 작업에서는 변경하지 않는다.

`asyncpg==0.31.0`은 비동기 SQL·트랜잭션·연결 풀을 한 라이브러리로 제공한다.
동기 드라이버의 스레드 실행이나 ORM 도입 없이 연결부터 검증하기 위해 선택했다.
`python-dotenv==1.2.1`은 로컬 설정 로딩, 개발용 `httpx`는 FastAPI TestClient에 사용한다.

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

## 검증

`backend/`를 작업 경로로 실행한다. 단위 테스트는 `.env`와 외부 DB를 사용하지 않는다.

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

2026-11-27 검증: Python 3.12.10 / asyncpg 0.31.0에서 새 단위 테스트 23개와
기존 ComfyUI 테스트 7개, `pip check`가 통과했다. Python 3.14.6에서도 30개 테스트가 통과했다.
테스트는 Python 표준 라이브러리 `unittest`를 사용한다. 설치된 Starlette에서 기존 HTTPX
TestClient 사용의 deprecation 경고가 발생하지만 테스트 실패는 아니다.
기본 신뢰 저장소만 사용한 실제 접속은 TLS 검증 코드 19로 실패했으나, 사용자가 제공한
`backend/certs/prod-ca-2021.crt`를 실행 프로세스의 `DATABASE_SSL_ROOT_CERT`로 지정한 뒤
Python 3.12.10에서 TLS 인증서·호스트 검증, DB 인증 및 읽기 전용 `SELECT 1`이 통과했다.
검증 실행기는 로컬 격리 환경 `.venv/python312-env/Scripts/python.exe`였다.
`.env`·DB 데이터는 변경하지 않았으며, RLS·사용자 권한 검증은 수행하지 않았다.

## 남은 권한 작업

Supabase API 키는 SQL 연결에 사용하지 않는다. 사용자 JWT는 PostgreSQL에 자동 전달되지 않는다.
일반 점주 요청에 이 풀을 연결하기 전에 JWT 검증·매장 인가·최소 권한 DB 역할·RLS 사용자 문맥을
합의하고 구현해야 한다. 연결 성공만으로 RLS가 적용되었다고 판단하지 않는다.
테이블·정책·Migration·공통 API 계약은 이번 구현 범위에 포함하지 않는다.
