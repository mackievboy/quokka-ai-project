# 인증 합의 기록과 JWT 구현 범위

2026-11-27 기준 Backend 작업 기록이다. 공통 API 명세를 대신하지 않는다.

## 근거와 합의 방향

- 협의 원문: [PR #10](https://github.com/mackievboy/quokka-ai-project/pull/10),
  `3002d5b923b8061c969d0e3f685b6a71f14c52ed`의 `backend/docs/auth-proposal.md`.
- Frontend 담당자의 [승인 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/10#pullrequestreview-6084572611)가 있다.
  사용자는 리뷰 외에도 협의안에 동의한다는 확답을 받았다고 확인했다.
  이를 근거로 후보 A인 **Frontend → Backend Access Token Bearer 전달**을 구현 방향으로 삼는다.
- 확인 시점에 PR #10은 Draft 상태로 닫혔으며 merge되지 않았다. 원문이 main에 반영되었거나
  모든 세부 체크리스트가 완료됐다고 해석하지 않는다. 이 작업은 PR 상태를 변경하지 않는다.
- [인프라 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/10#issuecomment-7210745561)는
  앱·도메인, JWT 정책, 키 장애, DB 역할·RLS, CORS, 갱신 경쟁의 추가 구체화를 요청했다.

역할과 보안 경계는 다음과 같다.

| 항목 | 구현 기준 |
|---|---|
| 로그인 | Frontend가 Supabase Auth의 카카오 로그인과 세션을 연동한다. |
| API 인증 입력 | `Authorization: Bearer <supabase_access_token>`으로 Access Token을 전달한다. |
| Backend | 서명·발급자·대상·시간·사용자 식별자를 검증한다. 자체 로그인·토큰 발급을 추가하지 않는다. |
| 비밀정보 | Refresh Token, Kakao provider token, API 키를 사용자 JWT 대신 받지 않는다. 토큰을 query·로그·AI 입력에 넣지 않는다. |
| 인가 | 로그인·사업자 검증·사업주 확인·매장 권한은 별개다. 사용자 프로필을 매장·관리자 권한 근거로 쓰지 않는다. |
| DB | 직접 PostgreSQL 연결에 JWT가 자동 적용되지 않는다. 사용자 문맥·최소 권한 역할·RLS는 별도 구현한다. |

## 이번 Backend 구현 결정

아래는 검증기를 위한 Backend 기술 결정이다. Frontend가 세부 수치와 정책까지 승인한 것으로
표시하지 않는다. 설정값은 실제 프로젝트에 맞춰 운영자가 명시하며 토큰의 미검증 값에서 추정하지 않는다.

- `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ALGORITHMS`를 필수로 받는다.
  허용 구현은 ES256·RS256이며 HS256·unsigned JWT는 받지 않는다.
  지원하는 알고리즘 전체를 실제 프로젝트에서 자동 허용하지 않는다.
- 기본 issuer는 `SUPABASE_URL`의 `/auth/v1`이다. 별도 issuer 설정 시에도 검증된 설정값과 정확히 비교한다.
  JWKS는 같은 프로젝트 HTTPS origin의 `/auth/v1/.well-known/jwks.json`으로 제한한다.
  TLS 검증을 켜고 리다이렉트·토큰 헤더의 외부 키 URL을 사용하지 않는다.
- 서명과 `iss`, `aud`, `sub`, `exp`, `iat`를 검증한다. `nbf`가 있으면 함께 검증한다.
  시간값은 유한한 숫자, `sub`는 UUID여야 한다. 반환하는 사용자 문맥에는 검증된 사용자 ID와 만료만 담는다.
- JWKS 캐시 기본 유효기간은 300초, 새 키·실패 재조회 간격은 30초, 전체 조회 제한은 5초다.
  응답은 압축을 받지 않고 최대 64 KiB·키 64개, JWT는 최대 16 KiB로 제한한다.
  병렬 요청의 키 조회를 합치고 알 수 없는 `kid`를 무제한 보관하지 않는다.
- 30초는 백엔드의 직전 JWKS 조회 시도 이후 다음 조회가 가능해질 때까지의 대기 간격이다.
  실제 재조회는 필요한 검증 요청이 들어왔을 때 수행하며 새 키 반영·키 폐기 완료 시간의 상한이 아니다.
  [Supabase Edge는 JWKS를 10분간 캐시](https://supabase.com/docs/guides/auth/signing-keys#public-key-discovery-and-caching)한다.
  따라서 백엔드가 재조회해도 새 키가 없거나 폐기된 키가 남은 응답을 받아 다시 캐시할 수 있다.
  로컬 캐시 300초와 재조회 간격 30초만으로 전체 전파·철회 시간을 단정하지 않는다.
  로컬 캐시가 만료되면 조회 실패 시 오래된 키로 검증하지 않는다. 아직 유효한 로컬 캐시의 기존 키는
  다른 키의 조회 장애 중에도 사용할 수 있다. 이 정책은 상위 캐시가 반환한 키의 최신성을 보장하지 않는다.
- 내부 실패는 토큰 누락·토큰 무효·키 조회 장애로 나누며 토큰·외부 오류 본문을 노출하지 않는다.
  서명 검증은 로그아웃·권한 회수에 따른 즉시 JWT 폐기 확인을 수행하지 않는다.

`app/security/`에는 독립 검증기와 Bearer 헤더용 FastAPI 의존성을 제공한다.
현재 앱 lifespan·라우터에는 연결하지 않는다. `/health`는 기존 공개 응답을 유지한다.
의존성을 실제 업무 API에 연결할 때 내부 예외의 HTTP 변환과 자원 lifecycle을 함께 구성해야 한다.

## 후속 협의와 반영 경계

- Frontend의 SPA/SSR 구성, 토큰 저장·지속·복원, 갱신 중복 방지와 실패 처리,
  로그아웃 범위·사용자별 캐시 정리, 쓰기 재요청과 멱등성.
- 환경별 실제 audience·issuer·서명 알고리즘, 키 교체·철회 운영 절차와 캐시 허용 시간.
- 키 교체 전 예비 키의 `kid`·알고리즘·공개키가 실제 프로젝트 JWKS 응답에 나타났는지 확인하고,
  모든 백엔드 인스턴스의 캐시에도 반영됐는지 확인하는 절차를 인프라 담당과 구체화한다.
  Supabase Edge·로컬 캐시를 함께 고려하며 대기 시간 경과만으로 반영 완료로 판단하지 않는다.
  인스턴스별 확인 수단·관측 항목과 긴급 철회 시 캐시 무효화 방법은 미구현 후속 항목이다.
  운영 키 생성·교체·폐기나 Supabase 설정 변경은 이번 작업에서 수행하지 않는다.
- 공개·보호 API 목록, 인증 실패·권한 부족·키 장애의 HTTP 상태·오류 형식,
  비공개 응답 캐시 정책, CORS origin·복귀 경로.
- 매장·관리자 인가, DB 역할·트랜잭션별 사용자 문맥·RLS 및 통합 검증.
- `docs/API_SPEC.md`, `docs/SECURITY.md`, `shared/contracts/`, 공용 `.env.example` 반영은
  사용자 승인과 관련 Frontend·인프라·보안 리뷰를 거치는 별도 변경이다.

이번 변경의 소비자는 Backend 내부 코드이며 다른 pipeline이나 공용 파일은 수정하지 않는다.
검증은 가짜 서명키·토큰·HTTP 응답으로 수행하고 실제 로그인·Supabase 설정·DB를 변경하지 않는다.

## 구현 참고

- [Supabase JWT 필드](https://supabase.com/docs/guides/auth/jwt-fields)
- [Supabase 서명키](https://supabase.com/docs/guides/auth/signing-keys)
- [PyJWT 검증 API와 알고리즘 제한](https://pyjwt.readthedocs.io/en/latest/api.html)
