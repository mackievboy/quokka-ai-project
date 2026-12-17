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

## 광고 실행 영속 큐 후보 (2026-12-10)

사용자 요청으로 #66 접수 저장 위에 PostgreSQL 기반 실행 후보를 구현하고 Draft PR에서 검토한다. 이전에는 내부 CAS만 있었고 실제 실행권·저장 완료 구조가 없었다. 새 후보는 별도 ad_execution schema의 큐·lease·이력·채널/버전 참조, 명시적 worker 1회 실행과 결과 대조, Backend의 R2 조건부 쓰기/인증 GET을 제공한다. 별도 브로커 의존성을 추가하지 않고 기존 asyncpg를 사용하지만 운영 큐 채택 결정은 Infra 리뷰 대상이다.

입력/원본 인가·동결 → 내부 enqueue → 별도 executor claim/짧은 DB transaction → 주입된 Producer의 외부 생성/조회 → rendered manifest 영속화 → Backend R2 PUT/GET 검증 → 현재 채널과 revision 참조 확정 순서다. 외부 대기 중 DB 연결·잠금을 보유하지 않는다. 원격 불명은 자동 재실행하지 않고 같은 dispatch로 대조한다. 이력은 삭제하지 않으며 기본 앱에서 자동 실행하지 않는다.

PR #69 리뷰 후 공통 revision workflow를 추가했다. `Brief 한 번 → DB 보존 → Image job 한 번 접수 → SNS/landing 개별 결과 회수 → 저장된 SNS 최종 이미지로 Post 한 번 → DB 보존`을 별도 실행권으로 관리한다. 채널별 최초 실행은 같은 Image job 조회이고 실패 채널 재시도만 원격 retry를 호출한다. 랜딩 재시도는 문구를 바꾸지 않는다. Post 예산을 별도 예약하며 두 채널 저장과 검수 통과 문구·SNS 출처를 함께 확정 조건으로 사용한다. LLM 응답 유실은 조회 가능한 원격 작업이 없어 unknown으로 남기며 Image 대조와 구분한다.

실제 LLM `/brief → Image → /post` 서비스 어댑터·원본 registry·서비스 인증·쓰기 issuer·worker scheduler는 후속 연결이다. 기존 공개 API·접수 API·다른 pipeline·인프라 배포는 변경하지 않는다. 생산자는 Backend, 소비자는 Image·LLM·후속 Frontend이며 Infra/보안과 함께 [단일 후보 계약](../shared/contracts/ad-execution-candidate.md)에서 동시성·비용·deadline·취소/대조·R2 쓰기 주체를 검토한다. 적용·전환·복구·검증은 후보 문서와 PR을 따른다.
