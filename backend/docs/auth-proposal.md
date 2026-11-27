# Frontend–Backend 인증 전달 협의안

- 상태: **Draft / 미합의**, 2026-11-27 작성.
- 목적: 카카오 로그인 이후 Supabase 세션을 Backend API 인증에 사용하는 방식을 협의한다.
- 생산자·소비자: Frontend의 세션·API 클라이언트 → Backend의 JWT 검증·인가.
- 리뷰 대상: Frontend 채윤휘빈센트(mackievboy), Backend 유찬혁(jins091125),
  보안·배포 영향 검토 김민협(seolwoom).
- 백엔드 소유 영역의 제안서이며 기존 공통 계약이나 구현을 확정하지 않는다.
  합의 후 `docs/API_SPEC.md`, `docs/SECURITY.md`, `shared/contracts/`에 반영하는 일은
  별도 변경 승인과 관련 담당자 협의를 거친다.

## 프로젝트 방향과 현재 구현

- Frontend는 Supabase Auth로 카카오 로그인을 연동하고 Backend는 Supabase JWT를 검증한다.
- 로그인 성공·국세청 사업자 검증·실제 사업주 확인·매장 관리 권한은 별개다.
- Backend의 PostgreSQL 연결은 사용자 JWT를 자동 반영하지 않는다.
- DB 연결 기반은 구현됐지만 JWT·매장 인가·RLS 사용자 문맥은 아직 구현되지 않았다.
- 소비자 공개 화면은 로그인 없이 제공하고 점주 비공개 데이터와 내부 정보는 공개하지 않는다.

## 1. 토큰 전달 방식

| 후보 | 흐름 | 검토할 영향 |
|---|---|---|
| A: Bearer 헤더 — 백엔드 제안 | Frontend SDK가 세션을 관리하고 Backend에 Access Token만 전송 | 브라우저 저장·XSS, API 허용 대상, CORS preflight |
| B: 서버 세션·쿠키 | 서버가 세션을 관리하고 브라우저는 쿠키로 요청 | 서버/BFF 책임, 쿠키 속성·도메인, CSRF, CORS credentials, 갱신 구현 |

A는 브라우저 SDK 기반 세션과 연결하기 쉬워 제안하는 **미합의 후보**다.
Frontend의 SPA/SSR 구성과 배포 도메인을 확인한 뒤 결정한다.
SSR의 SDK 공유 쿠키와 서버 전용 HttpOnly 세션을 같은 구조라고 가정하지 않는다.

후보 A의 요청 예시이며 실제 토큰은 문서·로그에 넣지 않는다.

```http
Authorization: Bearer <supabase_access_token>
```

- API 키·Kakao provider token·Refresh Token을 사용자 Access Token으로 받지 않는다.
- 토큰을 URL query·광고 입력·AI 프롬프트로 전달하지 않는다.
- API 클라이언트는 합의한 Backend origin에만 인증 헤더를 붙이고 외부 이미지 URL 등에 붙이지 않는다.

## 2. 세션·저장·갱신 책임

| 항목 | 후보 A의 제안 | 상태 |
|---|---|---|
| 로그인·복귀 | Frontend가 SDK 로그인과 복귀 처리 | 미합의 |
| 토큰 저장 | 메모리/SDK 저장소, 새로고침 복원·브라우저 재시작 후 지속 여부 비교 | 미합의 |
| 갱신 | SDK의 갱신·상태 변경 이벤트 활용, 중복·무한 갱신 루프 방지 | 미합의 |
| API 인증 | Backend가 서명·허용 알고리즘·issuer·audience·만료·사용자 식별자 검증 | Claim·키 정책 협의 필요 |
| 사용자 표시 | Frontend는 세션을 UI에 반영하고 실제 권한은 Backend 응답을 따름 | 세부 API 미합의 |

SDK 기본 저장 동작을 그대로 쓸지 확정하지 않는다. 메모리 보관의 복원 한계와
브라우저 저장소의 XSS 노출 위험을 앱 실행 방식과 함께 검토한다.
JWKS 캐시·키 갱신·키 조회 실패 정책과 허용 Claim 값은 Backend 구현 전에 기록한다.

## 3. 실패·재시도

HTTP 의미에 대한 제안이며 응답 envelope·오류 코드·필드명은 아직 정하지 않는다.

| 상황 | Backend 제안 | Frontend 제안 |
|---|---|---|
| 토큰 누락·위조·만료 | 보호 API에서 401, 비밀값 없는 오류 | 재로그인 또는 제한된 갱신 |
| 인증됐으나 매장 권한 없음 | 403 또는 존재 은닉 정책에 맞는 404를 별도 합의 | 권한 부족 안내, 갱신 반복 금지 |
| 키 조회 장애 등으로 검증 불가 | 잘못된 토큰으로 단정하지 않고 장애로 구분 | 즉시 세션을 삭제하지 않고 장애 안내 |
| 갱신 실패·세션 없음 | 인증된 사용자로 처리하지 않음 | 비공개 상태 정리 후 재로그인 안내 |

- 여러 요청이 함께 실패해도 세션 갱신은 중복 실행되지 않도록 조정한다.
- 갱신 후 재요청은 최대 1회 후보로 검토하며 갱신 경로가 자신을 재시도하지 않는다.
- 쓰기·업로드·광고 생성·SNS 게시의 전송 결과가 불명확하면 자동 재전송하지 않는다.
  안전한 재요청은 멱등성 계약과 함께 합의한다.

## 4. 로그아웃·권한 철회

- Frontend는 SDK 로그아웃 결과를 처리하고 비공개 화면·메모리·사용자별 캐시를 정리한다.
- 현재 기기만 또는 모든 기기 로그아웃인지 명시적으로 합의한다.
- 로그아웃은 이미 발급된 JWT의 즉시 무효화와 같지 않다. 오프라인 서명 검증만 사용하면
  Access Token 만료까지 남을 수 있다. 즉시 철회의 필요성과 수단은 별도 결정한다.
- 매장 권한 회수는 로그인 세션과 별개다. 변경 가능한 사용자 프로필을 관리자·매장 권한 근거로 신뢰하지 않는다.

## 5. 환경·복귀·CORS

- Kakao에 등록하는 Supabase callback URL과 로그인 후 Frontend 복귀 URL을 구분한다.
- 개발·테스트·배포별 Frontend origin, Backend URL, 복귀·실패 경로를 목록화한다.
- A는 Authorization을 포함한 preflight와 필요한 origin·메서드·헤더를 명시한다.
  브라우저 CORS는 서버 인가를 대신하지 않는다.
- B는 credentials·쿠키 속성·CSRF를 함께 설계하며 와일드카드 origin에 credential 사용을 허용하지 않는다.
- Supabase Secret Key·DB 비밀번호·Kakao client secret은 브라우저에 포함하지 않는다.
- 실제 Supabase·Kakao 설정 변경과 운영 로그인 테스트는 이 Draft에 포함하지 않는다.

## 합의·검증 체크리스트

- [ ] Frontend 실행 방식, A/B 선택, 토큰 저장·지속 방식 합의
- [ ] 갱신·실패·재시도·로그아웃 범위 합의
- [ ] 공개/보호 API, 401·403/404·검증 장애 처리 합의
- [ ] 환경별 origin·복귀 URL·CORS·필요 시 CSRF 합의
- [ ] JWT 검증·Claim·키 갱신·권한 철회 정책 합의
- [ ] 가상 토큰으로 누락·만료·위조·다른 프로젝트·권한 부족·갱신 경쟁 검증
- [ ] 로그아웃 후 캐시, 여러 탭, 네트워크 장애, 쓰기 재시도 안전성 검증
- [ ] 직접 SQL 연결의 사용자 문맥·역할·RLS를 별도 계약과 실제 DB 테스트로 검증
- [ ] 공통 계약 승격 범위·버전·생산자/소비자 전환을 별도 승인 후 반영

리뷰에서는 선택한 후보, 수정할 항목과 이유, 검증 기준을 남긴다.
체크되지 않은 항목은 미합의이며 baseline은 인증 방식과 독립적으로 진행한다.

## 참고

- [Frontend 지침](../../frontend/AGENTS.md), [Backend 지침](../AGENTS.md)
- [Supabase 세션·SDK 갱신](https://supabase.com/docs/guides/auth/sessions)
- [Supabase 로그아웃 범위·Access Token 만료](https://supabase.com/docs/guides/auth/signout)
- [Supabase SSR·PKCE·쿠키](https://supabase.com/docs/guides/auth/server-side/advanced-guide)
