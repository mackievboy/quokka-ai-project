# 점주 권한·광고 작업 저장 개발 후보

2026-12-08. 기준은 대표 이미지 중계 `7e8c193` 이후다. 기존 공개 조회·중계 구현을 유지하며 새 기능은 명시적으로 주입할 때만 등록한다.
외부 경로·입력·중복 처리·상태 의미는 [계약 후보 v1](../../shared/contracts/owner-ad-jobs.md)을 따른다.
DB 적용·복구 및 역할 검토는 [RLS 안내](../../supabase/policies/owner-ad-jobs.md)에 있다.

## 구현 범위

- JWT 사용자와 활성 store_memberships로 점주 접근을 제한한다. 로그인·NTS 성공만으로 권한을 부여하지 않는다.
- 매장 목록, 광고 작업 접수·개별 조회·이력 페이지를 제공한다. 메뉴·매장 쓰기와 권한 관리 UI/API는 포함하지 않는다.
- 서버의 DB 입력 스냅샷, 사용자·매장별 멱등 키, version 비교 상태 변경과 append-only 이력을 영속 저장한다.
- 별도 worker 저장소는 내부 상태 전이만 제공한다. queue·LLM/Image·R2 업로드·SNS·유료 호출은 연결하지 않았다.
- 재시작해도 저장된 상태를 유지한다. processing 자동 재실행·완료 처리·자동 복구는 하지 않는다.

## 개발 factory·설정

기본 `app.main:app`은 변경 없이 `/health`만 등록한다. 이미 제한 역할과 가상 membership을 준비한 개발 환경에서 Backend 디렉터리를 기준으로 실행한다.

```powershell
python -m uvicorn app.owner_dev:create_app --factory --host 127.0.0.1 --port 8000 --log-config uvicorn-log-config.json --no-access-log
```

실행 명령은 안내이며 이번 작업에서 VM이나 외부 공개 서버를 시작하지 않았다.
`app.owner_dev`는 파일 자동 로딩 없이 **프로세스 환경만** 읽고 기존 지정 개발 DB 검사와 TLS 호스트 검증을 적용한다.
관리 DB 연결로 fallback하지 않는다. 잘못된 역할·과도한 권한·FORCE RLS 해제는 시작과 각 DB transaction에서 거부한다.

| 설정 | 용도 |
|---|---|
| OWNER_DATABASE_URL | 별도 quokka_owner_api_login 제한 로그인 URL. Supabase pooler의 프로젝트 suffix는 기존 parser 규칙을 따름 |
| DATABASE_SSL_ROOT_CERT | 기존 DB 연결 설정의 선택 CA 파일. 기본 인증서·호스트 검증 유지 |
| DATABASE_CONNECT_TIMEOUT_SECONDS, DATABASE_COMMAND_TIMEOUT_SECONDS, DATABASE_POOL_MAX_SIZE | 기존 load_database_settings의 검증·상한 재사용 |
| SUPABASE_URL, SUPABASE_JWT_AUDIENCE, SUPABASE_JWT_ALGORITHMS | 기존 JWT 설정. 명시한 프로젝트·audience·algorithm의 토큰 검증 |
| LOG_LEVEL | 기존 정제된 로깅 설정 |

실제 URL·토큰·비밀번호는 Git·PR·로그에 넣지 않는다. 새 역할의 비밀번호 생성·Secret 공급·공유 환경 기동은 별도 적용 단계다.
worker 계정은 점주 factory에 공급하지 않는다. JobWorkerRepository는 별도 worker=True OwnerDatabase만 받으며 HTTP 경로가 없다.

## 검증 명령

기존 Python 3.12·설치 의존성을 사용한다. 아래 python은 본인의 기존 가상환경 실행기로 바꾼다. 새 패키지 설치는 없다.

Backend 디렉터리에서 새 단위·API 검사:

```powershell
python -B -m unittest discover -s tests -p test_owner_ad_jobs.py -v
```

저장소 루트에서 기존 공식 검사:

```powershell
python -B backend/scripts/check.py
```

기존 initdb·pg_ctl이 설치되어 있을 때 저장소 루트에서 실제 격리 DB 검사:

```powershell
python -B backend/scripts/test_owner_ad_jobs_postgres.py --bin-dir C:/path/to/existing/postgresql/bin
```

이 실행기는 외부 연결 문자열을 읽지 않고 `.venv/` 아래 새 임시 cluster를 만든다.
localhost 임의 포트·가상 사용자·난수 테스트 비밀번호·테스트 TLS를 사용하고 종료 시 서버와 임시 개인 키를 정리한다.
Supabase의 auth.users는 이 격리 DB 안에서만 최소 가상 테이블로 대체한다. 실제 Supabase Auth를 생성·수정하지 않는다.
가상 JWT는 실제 서명 검증을 거치되 JWKS HTTP는 Mock이다. 실제 카카오 로그인 검증을 뜻하지 않는다.

검증 대상은 권한 없는 사용자·다른 매장·부모 불일치 404, 입력 위조·본문 제한, 멱등 충돌·동시 중복,
가격 0/null·저장 후 원천 변경, 상태 CAS·금지 전이·이력 변조, 권한 철회 후 재접수/시작 차단,
취소 rollback·pool 문맥 격리·재시작 상태 유지·factory 실제 TLS 시작/정리와 기존 공개/이미지 읽기 회귀다.

2026-12-08 Python 3.12.10에서 신규 단위·API 검사 15개, 공식 Backend 검사 386개(신규 포함),
ComfyUI Mock 7개와 pip check가 통과했다. PostgreSQL 17.12의 임시 localhost TLS 검사도 통과했고 서버를 종료했다.
기존 TestClient의 Starlette deprecation 경고는 남아 있다. 실제 공유 Supabase·VM·Gateway·R2 검증은 실행하지 않았다.

## 활성화 전 남은 일

Frontend·Infra가 새 계약과 계정·TLS·캐시·로그를 검토해야 한다. 실제 공유 DB Migration 적용·관리 권한 부여·공유 HTTP 검증은 아직 하지 않았다.
관계 부여·회수 절차, 비용·요청 제한, 실행기·queue·외부 결과 대조, 성공 상태·R2 결과 저장, 보관·삭제는 후속 작업이다.
현재 스냅샷의 nullable 위치·품절·과거 일정은 원천 사실을 보존하며 생성 서비스에 바로 넘길 수 있다고 가정하지 않는다.
