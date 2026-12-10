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
python -m uvicorn app.owner_dev:create_app --factory --host 127.0.0.1 --port 8002 --workers 1 --log-config uvicorn-log-config.json --no-access-log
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

## PR #66 Infra 리뷰: 공유 개발 환경 연결안

2026-12-10. 생산자는 Backend 점주 앱, 소비자는 Frontend 점주 화면이며 배포·Gateway·Secret·TLS는 Infra(seolwoom) 검토 대상이다. 이 문서는 실행안을 구체화하며 공유 VM 실행·Gateway 변경 승인을 대신하지 않는다. 공통 API나 다른 담당자의 설정은 변경하지 않는다.

현재 `owner_dev`는 `/health`와 점주 경로만 조립한다. 이번 연결안은 **기존 공개 조회·대표 이미지 프로세스를 유지하고 `/owner/`만 별도 upstream으로 연결**하는 방식이다. `owner_dev`를 기존 공개 프로세스의 실행 명령으로 대체하지 않는다. 단일 앱 통합은 별도 수명주기·계정 분리·회귀 검토 후 진행한다.

- 기존 공개 upstream: 현재 검증된 factory·SHA·환경·포트·읽기/이미지 Secret을 그대로 기록하고 유지한다. 대표 이미지 Migration 적용 후에는 해당 Schema와 호환되는 기존 이미지 factory를 사용하며 옛 공개 전용 factory로 임의 교체하지 않는다.
- 점주 upstream: 같은 VM의 `127.0.0.1:8002`를 **예시 포트**로 사용한다. Infra가 포트 사용 여부와 네트워크 경계를 확인한 뒤 최종 주소를 기록한다. 다른 컨테이너·호스트의 Gateway는 이 loopback에 직접 연결할 수 없으므로 내부 주소·TLS 경계를 별도로 합의한다.
- Gateway 라우팅 제안: `/owner/` 하위만 점주 upstream으로 보내고 prefix와 원래 HTTP 메서드·본문·Bearer·Idempotency-Key를 보존한다. `/owner/stores`를 `/stores`로 바꾸는 prefix 제거는 하지 않는다. `/stores`와 기존 대표 이미지 경로·공개 `/health`는 기존 upstream에 남긴다.
- 정확한 `/owner`와 잘못된 경로의 처리도 Infra와 확인해 공개 앱으로 잘못 우회하거나 redirect로 POST를 재전송하지 않게 한다. 점주 앱의 `/health`는 loopback에서 별도 점검한다. 200 health만으로 JWT·매장 권한·업무 SQL 정상 여부를 판단하지 않는다.

Backend 디렉터리에서 위 명령을 사용할 수 있다. 저장소 루트에서 실행할 때는 다음과 같다. 두 명령은 동일한 프로세스를 실행하는 대안이며 동시에 띄우지 않는다.

```text
python -m uvicorn app.owner_dev:create_app --factory --app-dir backend --host 127.0.0.1 --port 8002 --workers 1 --log-config backend/uvicorn-log-config.json --no-access-log
```

Python 3.12와 해당 승인 SHA의 고정 의존성을 사용한다. 별도 점주 프로세스에 `OWNER_DATABASE_URL`과 JWT·DB CA/예산·로그 설정만 안전하게 공급한다. 파일 자동 로딩·관리 계정 fallback은 없으며 worker LOGIN·기존 이미지 issuer Secret을 점주 앱에 공급하지 않는다. 실제 Secret을 명령 인자·채팅·Git·로그에 넣지 않는다.

실행 소스 기준은 `9e67ae87c42ed111305741cd5e63e2cbb50e6f80`이다. 이번 후속은 문서만 보강하며 실제 적용 시에는 Infra와 승인한 **후속 head 전체 SHA**와 세 Migration의 버전을 함께 기록한다. 기존 공개 upstream의 별도 SHA도 기록한다. #69 실행기·Migration과 별도 브랜치 공개 최적화 `d31b3c4`를 포함했다고 가정하지 않는다. 자세한 DB 적용 순서와 실패 분기는 [적용·복구 안내](../../supabase/policies/owner-ad-jobs.md)를 따른다.

### 공유 환경 연결 전·후 인수 항목

아래는 Backend·Infra·Frontend가 조율된 개발 환경에서 수행할 절차다. 실제 Supabase·VM·Gateway 통과 결과는 아직 없다.

1. 변경 전 기존 공개 목록·상세·메뉴·대표 이미지의 상태와 공개/비공개 기준을 기록한다. 가상 fixture와 검증된 SHA를 사용하고 실제 개인정보를 로그에 남기지 않는다.
2. 점주 프로세스의 startup TLS·제한 역할 감사 통과와 loopback health를 확인한 뒤, 승인된 가상 사용자의 Bearer로 `/owner/stores`를 확인한다. JWT 없는 요청은 401, 권한 없는 매장은 404여야 한다.
3. 승인된 가상 매장·메뉴·영업 회차로 신규 접수 202 → 동일 키/입력 200·동일 job ID → 다른 입력 409 → 개별 작업·이력 200을 확인한다. 권한 회수 후 조회/재접수 차단도 별도 승인된 fixture로 확인한다. 공개 API에서 받은 메뉴만으로 비공개 관리 매장의 선택 데이터를 대체하지 않는다.
4. Gateway 연결 후 같은 점주 검사를 반복하고 200/202/400/401/404/405/409/413/422 및 유도 가능한 안전한 오류에서 `Cache-Control: no-store`와 캐시 MISS/BYPASS를 확인한다. 500/503·전송 장애는 합의한 개발 fault injection에서만 확인한다. 사용자 간 응답 공유·stale 응답 제공·POST 자동 재시도를 허용하지 않는다.
5. 기존 공개 목록·상세·메뉴·대표 이미지가 기존 upstream으로 계속 연결되는지 회귀 확인한다. 이미지 200·철회/비공개 404·목록/상세 null 기준은 기존 대표 이미지 계약을 따른다. 점주 연결 때문에 공개 경로가 404로 바뀌면 연결을 중단한다.
6. 앱·Uvicorn·Gateway·APM에서 토큰·원문 본문·query·원시 경로의 매장/작업 ID를 저장하지 않는지 확인한다. 현재 앱 접근 로그에서 점주 경로는 `/unmatched`로 정제된다. Gateway가 원시 URL을 남기면 앱 정제만으로 보호되지 않는다.
7. Infra가 VM의 pool 대기·권한 감사·업무 SQL·전체 HTTP 시간을 각각 측정한다. 앱의 HTTP 12초/DB 5초는 현재 후보 예산이다. Gateway/JWKS/네트워크까지 포함한 성공 보장이 아니며, Gateway timeout·표준 오류와 함께 판단한다. 예산 증가는 Backend 단독으로 적용하지 않는다. 기존 공개·이미지 pool과 새 점주 pool의 합산 연결 수도 확인한다.

실패 시 Gateway의 새 점주 경로를 비활성화하고 점주 프로세스만 중단한다. 기존 공개/이미지 upstream을 유지하며 점주 URL을 공개 upstream으로 fallback시키지 않는다. 전달됐을 수 있는 POST의 결과는 확인된 job ID 조회 또는 **동일 사용자·키·입력** 재접수로 확인한다. 새 키를 자동 생성하거나 processing을 다시 실행하지 않는다. DB에 저장된 작업·이력과 기존 공개 자산은 보존한다.

### Frontend 리뷰의 후속 범위

관리 매장별 메뉴·영업 회차 선택 조회와 앱 재실행 후 작업 목록/복구 정책은 아직 API로 제공하지 않는다. 전체 목록 대신 개별 이벤트 조회를 안내하지 않는다. 1차 연결은 명시적으로 승인된 가상 선택 데이터로 제한하고 실제 제작 폼 연결은 해당 조회·권한·페이지·복구 계약을 합의한 뒤 진행한다. 현재 `job_id`가 있으면 개별 조회가 가능하고, 응답을 잃어 ID가 없으면 동일 키/입력을 보존했을 때만 같은 접수를 복구할 수 있다. 앱 재실행 후의 키 보관·만료 정책은 Frontend와 별도 합의한다.

mood/promotion·장소·영업시간 등 최종 생성 입력 규칙도 #54/#69와 협의한다. 현재 #66 접수 상한을 LLM 최종 허용값으로 안내하거나 Frontend에서 임의로 자르거나 채우지 않는다. 새 조회 API·공통 계약·기본 앱 조립 변경은 이번 문서 수정에 포함하지 않는다.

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

2026-12-10 문서 후속 검증: 점주 단위/API 15개·HTTP 로그 회귀 7개 통과. PostgreSQL 17.12의 새 localhost TLS DB에서 기존 공개/대표 이미지/점주 접수 전체 DB 회귀와 위 적용 안내의 메타데이터 SQL을 실행했다. 역할 4개·LOGIN별 대응 그룹·RLS/FORCE·postgres 소유 고정 definer·직접 EXECUTE 차단, 실제 두 제한 LOGIN의 TLS 연결을 확인했고 임시 서버를 종료했다. 문서 링크·factory별 경로 구분·git diff --check도 확인했다. 이 결과는 공유 Supabase·Gateway 적용 성공을 뜻하지 않는다.

## 활성화 전 남은 일

Frontend·Infra가 새 계약과 계정·TLS·캐시·로그를 검토해야 한다. 실제 공유 DB Migration 적용·관리 권한 부여·공유 HTTP 검증은 아직 하지 않았다.
관계 부여·회수 절차, 비용·요청 제한, 실행기·queue·외부 결과 대조, 성공 상태·R2 결과 저장, 보관·삭제는 후속 작업이다.
현재 스냅샷의 nullable 위치·품절·과거 일정은 원천 사실을 보존하며 생성 서비스에 바로 넘길 수 있다고 가정하지 않는다.
