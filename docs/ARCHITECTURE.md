# Architecture

서비스 경계와 데이터 흐름은 팀 합의 후 기록합니다.

## Backend PostgreSQL 연결 결정 (2026-11-27)

- 이전 상태: Supabase PostgreSQL 채택만 정해졌고 DB 접근 방식은 미확정이었다.
- 확정: 사용자 결정에 따라 Backend는 PostgreSQL 드라이버로 SQL 연결한다.
  DB 접근에 Supabase Data API를 사용하지 않으며 Supabase Auth는 인증 역할을 유지한다.
- 이유: FastAPI 안에서 SQL 실행·트랜잭션·연결 수명주기를 명시적으로 관리한다.
- 구현 선택: 비동기 드라이버와 풀이 함께 제공되는 `asyncpg==0.31.0`을 사용한다.
  ORM·별도 풀 계층 없이 연결 기반을 제공하며, 동기 드라이버와 별도 풀 도입을 피한다.
- `DATABASE_URL`의 엔드포인트를 사용한다. 직접 엔드포인트와 Supabase 서버 측 pooler는
  구별하며, 드라이버 사용을 pooler 미사용과 동일하게 해석하지 않는다.
- 풀은 FastAPI lifespan에서 만들고 종료한다. 프로세스당 최대 5개가 기본이며
  `DATABASE_POOL_MAX_SIZE`로 1~20개 사이에서 설정한다. 전체 연결 예산은 인프라와 조율한다.
- 현재 구현 범위: TLS 검증, 읽기 전용 풀, 시작 시 `SELECT 1`, 유한한 연결·쿼리·종료 대기.
  테이블·업무 API·SQL 쓰기·JWT 검증·매장 인가·RLS 정책 구현은 포함하지 않는다.
- 전환: 기존 DB 코드·Schema가 없어 데이터 변환은 없다. 실행 환경에 DB 연결 문자열과
  필요한 서버 CA를 제공한다. 연결 확인 실패 시 앱 시작을 실패시키며 `/health` 형식은 유지한다.
- 검증: Mock으로 설정·TLS·연결 실패·풀 정리를 확인하고, 개발 DB 연결은 읽기 전용으로 검증한다.
  Mock 성공을 실제 DB 접속 또는 RLS 통과로 보고하지 않는다.
- 영향 경로·소비자: `backend/app/core/`, `backend/app/main.py`와 향후 백엔드 DB 호출 코드.
- 관련 검토자: 유찬혁(jins091125), 김민협(seolwoom). 공통 최종 승인 정책은 미확정이다.
- TODO: 사용자 JWT 문맥의 트랜잭션 전달, DB 역할·권한, 업무 트랜잭션 경계·ORM 필요성.

근거: [Supabase 연결 안내](https://supabase.com/docs/guides/database/connecting-to-postgres),
[asyncpg API](https://magicstack.github.io/asyncpg/current/api/index.html).
