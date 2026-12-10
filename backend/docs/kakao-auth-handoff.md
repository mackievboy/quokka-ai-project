# 카카오 로그인 이후 Backend 연결 점검과 담당자 요청

이 변경은 Backend 담당 범위의 **로그인 이후 검증 도구**다. 카카오 OAuth 자체를 구현하거나 로그인 성공을 주장하지 않는다. Backend는 #66의 Supabase JWT 검증·점주 Router·membership/RLS를 재사용하며 새 로그인/콜백 API나 DB 권한을 추가하지 않는다. Frontend #70의 실제 Supabase Provider와 Kakao/Supabase 관리자 설정은 해당 담당자에게 요청한다. #69 생성 실행·LLM/Image 연결과 별도 범위다.

## 현재 구현과 실행

`backend/scripts/check_owner_auth_runtime.py`는 다음 순서로 동작한다.

1. 기존 JWT 설정으로 Supabase Access Token의 서명·issuer·audience·시간·UUID sub를 검증한다. 유효한 Supabase 사용자라는 뜻이며, 카카오 로그인에서 발급됐다는 별도 증빙이나 매장 관리 권한을 뜻하지 않는다.
2. 운영자가 지정한 승인된 Backend HTTPS origin에 `GET /owner/stores?limit=1`을 무인증으로 보내 401/no-store를 먼저 확인하고, 같은 경로에 Bearer로 한 번 더 조회한다. Bearer는 로컬 검증과 보호 경로 확인을 통과한 뒤에만 전달한다. cookie·redirect·자동 재시도·환경 proxy·DB 연결·접수/권한 쓰기는 없다.
3. no-store·JSON·실제 응답 32KiB 상한과 기존 StorePage를 검증하고 사용자/매장 ID·이름·원문 응답 없이 성공 여부와 매장 유무만 출력한다.

실행은 원격 읽기 작업이다. 대상 주소와 시점을 Infra와 확인한 뒤 사용한다. 도구는 OAuth 화면·콜백·CORS·Gateway 전체·로그아웃/토큰 철회·실제 DB RLS의 모든 분기를 검증하지 않는다.

기존 `app.owner_dev:create_app`을 별도 점주 upstream으로 연결한 환경을 대상으로 한다. 기존 공개/대표 이미지 upstream을 owner_dev로 교체하지 않는다. 실행·DB 제한 LOGIN·Migration 준비는 [점주 적용 안내](owner-ad-jobs.md)를 따른다.

필요한 기존 프로세스 환경변수는 `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ALGORITHMS`이며 선택적으로 `SUPABASE_JWT_ISSUER`, `SUPABASE_JWKS_URL`을 사용한다. **실제 Backend와 같은 Supabase 프로젝트·서명 설정**을 공급한다. 루트 .env를 자동으로 읽지 않으며 DB/서비스 역할 키나 Kakao Client Secret은 필요 없다.

저장소 루트에서 Python 3.12 환경으로 실행한다. 주소는 예시이므로 실제 승인된 개발 HTTPS origin으로 바꾼다.

```text
python -B backend/scripts/check_owner_auth_runtime.py --api-origin https://backend.example.test
```

Access Token은 숨김 프롬프트에 입력한다. 터미널 echo를 끌 수 없으면 실패한다. 자동화는 안전하게 준비한 표준입력 한 줄을 사용할 수 있지만 토큰을 명령 인자·셸 명령 이력·환경 예시·Git·로그에 넣지 않는다. Kakao provider token·Refresh Token·Supabase 공개 키를 Access Token 대신 넣지 않는다. CLI는 원문 예외/인자를 출력하지 않고 실행 중 라이브러리 로그를 억제한다. 별도 외부 APM이나 운영자의 터미널 녹화까지 제어하지는 않는다.

Backend가 사설 CA를 사용하면 `--api-ca-cert`로 승인된 인증서 경로를 지정한다. 이 옵션은 Backend HTTPS용이며 JWKS의 Supabase HTTPS 인증서 검증은 기존 검증기 정책을 따른다. 인증서·호스트 검증을 끄는 옵션은 없다. `--timeout-seconds`는 로컬 JWT 검증과 HTTP를 합친 **도구 예산**(기본 20초, 최대 30초)이며 서비스 SLO나 기존 서버의 HTTP 12초/DB 5초 예산 변경이 아니다.

성공 출력 예시:

```json
{"has_store_membership":false,"jwt_verified":true,"owner_api_authenticated":true,"status":"passed"}
```

매장이 없으면 로그인 인증은 성공했지만 현재 관리 가능한 매장이 없는 것이다. 로그인/NTS 성공을 membership 부여로 연결하지 않는다. 1개라도 있으면 true지만 특정 매장의 접수 권한을 검증한 것은 아니다. JWT 사용자 프로필의 owner/admin·Kakao ID를 DB 사용자 UUID나 권한 근거로 쓰지 않는다.

실패 코드는 원인을 구분한다: JWT_REJECTED(로컬 토큰 거부), JWKS_UNAVAILABLE(키 조회 불가), OWNER_AUTH_GUARD_FAILED(무인증 경로의 401 거부 확인 실패), OWNER_AUTHENTICATION_REJECTED(토큰 전송 후 Backend 401), OWNER_ACCESS_OR_ROUTE_REJECTED(토큰 전송 후 403/404), OWNER_SERVICE_UNAVAILABLE(토큰 전송 후 503), OWNER_CACHE_POLICY_FAILED(no-store 누락), OWNER_RESPONSE_INVALID/OWNER_RESPONSE_TOO_LARGE(응답 검증), JWT_TIMEOUT/OWNER_TIMEOUT(단계별 제한). 실패를 자동 재로그인·접수 재시도나 DB 권한 확대로 해결하지 않는다. token이나 사용자 ID 없이 category와 적용 SHA로 담당자와 대조한다.

## Frontend 연계 상태와 남은 인수

생산자는 Frontend의 실제 Supabase 인증 Provider, 소비자는 기존 Backend 점주 API다. Frontend는 #70 `db3854f`에 실제 Kakao OAuth PKCE/S256·Native/웹 복귀·세션 관리 후보를 반영하고 로컬 검사 및 Android/Web export를 통과했다고 보고했다. Backend가 해당 Frontend 코드를 독립 검증한 것은 아니며 실제 OAuth·Development Build·원격 JWT 인수는 남아 있다. 아래 항목은 공동 인수 기준이다.

- 기존 AuthProvider/AuthState 경계를 유지하고 실제 Supabase 세션을 연결한다. Mock 계정과 실제 세션을 섞거나 실패 시 Mock으로 자동 전환하지 않는다.
- Android package `com.quokka.foodtruck`, scheme `quokkafoodtruck`, 앱 복귀 URI `quokkafoodtruck://auth/callback`을 사용한다. 개발 Supabase Redirect URLs에 해당 URI가 등록된 것은 관리자가 제공한 저장 목록 화면으로 확인했다. PKCE 코드 교환·초기/실행 중 딥링크·로그인 취소·중복 콜백과 실제 앱 복귀는 별도 검증한다. 웹 복귀 주소는 미등록이며 승인된 동일 origin HTTPS 주소 확정 후 별도로 등록한다.
- 세션 저장·복원·갱신·로그아웃·계정 전환과 이전 요청의 토큰/사용자 데이터 정리를 구현한다. 안전한 저장 방식과 Expo Development Build 시험 환경은 Frontend/보안과 협의한다.
- 보호 API에 Supabase Access Token만 Bearer로 전달한다. API origin allowlist·비밀 로그 차단·401 처리와 쓰기 재시도 멱등성을 유지한다. 카카오/Supabase 로그인 호출은 이 Backend 점검 도구가 수행하지 않는다.
- 로그인만 한 사용자에게 점주 승인/매장 권한/광고 생성 완료를 표시하지 않는다. 실제 `/owner/stores`의 빈 결과와 권한 회수 404를 처리한다.
- Supabase SDK·브라우저 인증 등 Frontend 의존성/lock·환경 예시·테스트 변경은 Frontend PR에서 수행한다. Kakao Client Secret·service_role·DB 비밀번호는 모바일 번들에 포함하지 않는다.

## Infra·관리자 설정과 남은 확인

- 지정 개발 Kakao 앱과 Supabase Auth 프로젝트를 확정하고 Kakao Provider·필요 최소 동의 항목을 설정한다. 로그인에 이메일이 필요한지와 제공 불가 사용자 처리는 제품/Frontend와 합의한다.
- Android 앱 복귀 URI는 위와 같이 등록 확인했다. Kakao에 등록하는 Supabase 콜백 `https://<project-ref>.supabase.co/auth/v1/callback`은 별개이며 등록 상태를 확인한다. Client Secret은 Supabase의 안전한 설정 경로에 공급한다.
- Development Build/웹의 정확한 허용 복귀 주소, Backend 점주 upstream·HTTPS/CA·JWT 설정·로그 보호를 확인한다. 현재 VM에 설정이 준비됐다는 사실을 실제 OAuth/세션 성공으로 해석하지 않는다.
- 승인된 합성 Auth 사용자·매장 membership과 제한 DB LOGIN은 별도 적용 절차로 준비한다. 도구 실행을 위해 계정/권한을 새로 만들거나 기존 읽기 계정 비밀번호를 변경하지 않는다.

공통 인증 계약·API·공동 환경 파일을 바꿔야 하면 사용자에게 보고하고 해당 담당자와 협의한다. 이 문서 갱신은 관리자가 별도로 등록한 Android URI 상태를 기록한다. Frontend/Infra 코드 수정·추가 관리 콘솔 변경·공유 DB 적용·배포 승인으로 확대하지 않는다.

## 2026-12-10 공유 개발 준비 확인

- #66은 main에 `5d8083b38ec7ab93958bbe73a5b2b65a017ce984`로 병합되었다. 이것은 소스 기준이며 공유 VM에서 실제 실행 중인 SHA는 아직 확인하지 못했다. Infra가 점주/기존 공개 upstream의 적용 SHA와 승인된 HTTPS Gateway·CA를 확인한다.
- 지정 개발 DB를 TLS·읽기 전용으로 조회해 `public.store_memberships`, `public.ad_jobs`, `public.ad_job_events`와 각 RLS/FORCE RLS 활성화를 확인했다. `supabase_migrations.schema_migrations` 이력 테이블은 없으므로 정확한 Migration 적용 이력을 확인했다고 주장하지 않는다. 전체 컬럼 grants·함수·정책의 정합성 감사도 별도다.
- `quokka_owner_api`/`quokka_owner_api_login`, `quokka_ad_job_worker`/`quokka_ad_job_worker_login` 역할이 존재하고 SUPERUSER·BYPASSRLS·CREATEDB·CREATEROLE·REPLICATION 플래그가 없음을 확인했다. LOGIN 역할의 존재가 유효한 Secret 공급·실접속 성공을 뜻하지 않는다. 로컬에는 `OWNER_DATABASE_URL`이 없어 제한 LOGIN의 실접속/런타임 감사는 미검증이다.
- 기존 활성 membership은 존재하지만 승인된 합성 계정의 구성·실제 세션은 확인하지 않았다. 별도 archive 시험 매장 …5202의 활성 membership은 0건이다. 이 사실을 모든 매장의 권한이 없다는 뜻으로 확대하지 않는다. 권한 있는/없는 두 합성 Auth 계정과 대상 매장 연결을 따로 확정해야 하며 기존 계정을 임의 변경하지 않는다.
- Backend의 앞선 OAuth 시작 점검은 HTTP 400 `validation_failed`와 `provider is not enabled`를 반환했다. 해당 점검 이후 Provider 활성화/Client Secret·Kakao 측 콜백·동의 설정의 완료는 확인되지 않았다. Android URI 등록과 실제 카카오 로그인 성공을 구분한다.
- 이 확인에서는 DB 쓰기·계정 생성/권한 부여·비밀번호 변경·VM/Gateway 변경·실제 로그인/토큰 교환을 수행하지 않았다. Secret·실제 사용자/매장 식별자·JWT는 PR/문서에 게시하지 않는다.

## 인수와 검증

합성 서명 JWT·Mock JWKS 및 기존 owner Router의 ASGI 검증으로 토큰 sub 사용, membership 없는 사용자, 잘못된 토큰/잘못된 경로의 Bearer 전송 차단, 두 번의 읽기 GET, TLS 설정·cookie/redirect 차단·응답 상한·timeout/취소 정리·오류/로그 비노출을 검사한다. 실제 Supabase 로그인·Kakao·공유 Backend·실제 DB 권한 확인은 이 Mock 검증과 구분한다.

2026-12-10 Python 3.12.10 검증 결과: 신규 16개를 포함한 공식 Backend 402개·ComfyUI Mock 7개·pip check 통과. CLI help·Python 구문·문서 상대 링크·git diff --check를 확인했다. 기존 TestClient deprecation 경고는 남아 있다. 이번 변경은 DB 코드를 수정하지 않아 PostgreSQL 검사를 다시 실행하지 않았으며, 실제 OAuth·토큰·원격 서비스·배포 검증은 수행하지 않았다.

Backend 디렉터리에서 신규 검사:

```text
python -B -m unittest discover -s tests -p test_owner_auth_runtime_check.py -v
```

저장소 루트에서 전체 공식 검사:

```text
python -B backend/scripts/check.py
```

실제 로그인 후 공동 인수는 로그인 성공/취소·앱 복귀/재실행·세션 갱신/로그아웃 → 본 도구의 읽기 검증 → 별도 승인된 합성 매장 접수 202/동일 키 200/다른 입력 409·타 매장 404 순서로 진행한다. 접수·권한 변경은 이 읽기 전용 도구의 범위가 아니다.
