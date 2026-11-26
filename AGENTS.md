# Quokka AI Project 공통 작업 지침

## 목적·우선순위·현재 상태

- Quokka AI Project는 푸드트럭 점주와 일반 소비자를 위한 생성형 AI 광고 콘텐츠 생성·홍보 서비스이며 Monorepo로 관리한다.
- 저장소: https://github.com/mackievboy/quokka-ai-project. 새 서비스 요구사항을 이전 프로젝트 기획보다 우선한다.
- AGENTS는 작업 규칙이다. 상세 API·ERD·아키텍처 명세를 대신하지 않으며 목표 기능을 구현 완료로 해석하지 않는다.
- 사실 근거는 README, docs, 실제 소스·의존성·설정이다. 기획과 구현이 충돌하면 새 요구사항을 따르고 불일치를 보고한다.
- 현재 목표 경로와 파일 골격은 존재한다. 기존 ai/llm/ 대신 llm/, ai/image/ 대신 ai_image/, infra/ 대신 infrastructure/를 사용한다.
- 별도 ai/serving/은 추가하지 않는다. DB Migration·RLS는 supabase/, 공통 규격은 shared/에서 관리한다.
- 현재 backend/app/main.py, llm/app/main.py, ai_image/app/main.py에는 FastAPI 앱과 GET /health만 구현되어 있다.
- 업무 Router·Service·Generator·인프라 Controller는 설명문뿐이다. Auth·DB·RLS·AI 추론·R2·SNS·UI는 미구현이다.
- docs/의 6개 문서는 자리표시자다. shared/, 테스트·Workflow·Migration·정책 폴더는 .gitkeep 골격이며 확정 계약·검증이 없다.
- supabase/seed.sql은 주석만, docker-compose.yml은 services: {}다. 통합 실행·테스트·배포가 구성된 상태가 아니다.

## 개발 범위

- 점주: 카카오 로그인, 사업자등록정보 검증, 매장·메뉴·상품 관리, 영업 위치·일정·시간·상태 관리.
- 점주: 원본 이미지 업로드, AI 광고 이미지·문구 생성, 진행 조회, 미리보기·수정 요청, 콘텐츠·이력 관리 및 이미지 다운로드.
- 점주: 임시 광고 랜딩페이지 생성 및 서비스 제공자 SNS 비즈니스 계정으로 광고 게시 요청.
- 소비자: 로그인 없이 공개 광고 조회·푸드트럭 검색·랜딩페이지 접속, 공개 매장·메뉴·가격·영업 정보와 카카오맵 위치 확인.
- 소비자에게 점주의 비공개 정보, 사업자등록번호 및 내부 관리 데이터를 공개하지 않는다.
- SNS는 서비스 제공자의 비즈니스 계정으로 게시한다. 매장별 요청·성공·실패·외부 게시물 식별자와 이력을 구분한다.
- Instagram API는 목표 연동 기술이다. 인증·권한·검수·게시 승인 정책은 협의하며 점주 개인 SNS 로그인 정보·토큰은 수집하지 않는다.
- 예약 신청·취소·관리 UI·API·테이블은 보류한다. reservations.py는 향후 확장 위치이며 Router를 활성화하지 않는다.
- QR 코드 생성·QR 이벤트·QR 쿠폰 및 점주 개인 SNS 계정 연동은 현재 범위에서 제외한다.
- 기존 예약 파일은 문서 정비를 이유로 삭제하지 않는다. 제외 기능이나 요청하지 않은 기능을 임의로 추가하지 않는다.

## 담당자와 수정 경계

| 담당자 / GitHub ID | 주 관리 경로 | 책임 |
|---|---|---|
| 채윤휘빈센트 / mackievboy | frontend/ | 점주·소비자 모바일 웹, 인증·관리자·랜딩 UI, 카카오맵 |
| 유찬혁 / jins091125 | backend/, supabase/ | API·파이프라인, 인증·인가·개인정보, DB·Migration·RLS |
| 김현경 / HyeongyeongKim | llm/ | 콘셉트·문구·프롬프트·Caption·검수, 실제 SNS 게시 연동 |
| 황세희 / hwangsiiii | ai_image/ | 원본 보존, 전처리·Masking·생성·합성·Rendering·평가 |
| 김민협 / seolwoom | infrastructure/ | 아키텍처·GCP·GPU·컨테이너·K3s·큐 인프라·배포·모니터링 |

- DevOps는 .github/workflows/와 docker-compose.yml도 주 관리하며 공동 실행·배포 영향에 대해 관련 담당자와 협의한다.
- shared/, 루트 tests/, docs/, 루트 AGENTS.md, README.md, .env.example, .gitignore, docker-compose.yml, .github/ 공통 설정은 공동 관리 영역이다.
- 요청된 담당 영역을 우선 수정한다. 다른 영역은 읽고 참조할 수 있지만 사용자 승인 없이 다른 담당자의 코드를 수정하지 않는다.
- 이번 요청처럼 명시적으로 승인된 파일 변경은 재승인을 요구하지 않는다. 승인을 소스 구현이나 다른 파일로 확대하지 않는다.
- 공동 파일 변경에는 목적·이유·영향 경로·소비자·검증·관련 리뷰 대상을 명시한다. 최종 승인권자와 필수 리뷰 정책은 협의 필요다.
- 인프라·인증·개인정보 관련 변경은 보안 검토를 포함한다.
- 공통 API·데이터 계약은 사용자 승인과 별개로 관련 담당자와 협의한다. 타인의 변경을 되돌리거나 무관한 리팩토링을 하지 않는다.
- GitHub ID는 담당자·리뷰 대상 식별용이며 애플리케이션 인증·인가 수단이 아니다.

## 목표 저장소 구조

다음은 목표 경로와 책임이다. 실제 구조와 차이가 생기면 보고하고 경로 존재와 기능 구현을 구분한다.
```text
quokka-ai-project/
├── frontend/
│   ├── src/
│   │   ├── pages/{owner,customer,landing,admin,auth}/
│   │   ├── components/
│   │   ├── hooks/
│   │   ├── api/
│   │   ├── styles/
│   │   └── assets/
│   ├── package.json
│   └── Dockerfile
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/{auth,verification,stores,menus,ads,sessions,reservations,admin}.py
│   │   ├── services/{pipeline,storage,landing}.py
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── security/
│   │   └── core/
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
├── llm/
│   ├── app/
│   │   ├── main.py
│   │   ├── generators/{ad_copy,prompt,caption}.py
│   │   ├── validators/
│   │   └── publishing/
│   ├── prompts/
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
├── ai_image/
│   ├── app/
│   │   ├── main.py
│   │   └── {preprocessing,masking,generation,compositing,rendering,evaluation}/
│   ├── workflows/
│   ├── configs/
│   ├── experiments/
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
├── infrastructure/
│   ├── k8s/{deployments,services,ingress,cronjobs,rbac}/
│   ├── controllers/{deployment_manager,cleanup_controller}.py
│   ├── monitoring/
│   ├── cloudflare/
│   └── scripts/
├── supabase/
│   ├── migrations/
│   ├── policies/
│   └── seed.sql
├── shared/{schemas,contracts}/
├── tests/{integration,security,e2e}/
├── docs/{ARCHITECTURE,API_SPEC,ERD,SECURITY,PROJECT_PLAN,CONTRIBUTING}.md
├── .github/
│   ├── workflows/
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── docker-compose.yml
├── .env.example
├── .gitignore
├── AGENTS.md
└── README.md
```
- 중괄호는 여러 실제 경로의 축약이다. 서비스 단위 테스트는 각 서비스 tests/, 전체 시스템 검증은 루트 tests/에 둔다.

## 아키텍처와 책임 경계

- Frontend → FastAPI: 입력·진행·결과·공개 조회. Frontend는 Supabase Auth와 연동하고 Backend는 JWT를 검증한다.
- 카카오 로그인 → Supabase Auth → FastAPI 토큰 검증 → 국세청 진위·상태 검증 → 최소 정보 저장 → 별도 매장 권한 부여 절차 → 백엔드 인가·RLS를 따른다.
- 로그인 성공, 사업자 검증 성공, 실제 사업주 확인, 매장 관리 권한 부여는 별개다. 국세청 검증만으로 사업주 권한을 확정하지 않는다.
- 광고 입력·원본 업로드 → Backend 검증·작업 등록 → pipeline.py → LLM 문구·프롬프트·검수 → 이미지 전처리·Masking·ComfyUI·합성·Rendering·평가 → R2 이미지 및 PostgreSQL 결과 저장 → 진행·결과 조회.
- Backend는 서비스 작업 수명주기를 제어한다. LLM 프롬프트·이미지 Workflow·추론·품질 평가를 중복 구현하지 않는다.
- DevOps는 큐·모델 서빙 실행 환경을 관리한다. 작업 상태·복구·Timeout·재시도·멱등성은 관련 담당자 계약으로 정한다.
- R2 실제 업로드 수행 주체와 이미지 전달 방식은 미확정이다. Backend는 저장소 연동·메타데이터·권한, DevOps는 저장소 구성을 관리한다.
- 랜딩 요청 → Backend 권한·소유 관계 확인·landing.py 공개 데이터 준비 → 인프라 배포 → K3s 제공 → 만료·정리 상태 동기화.
- 랜딩 UI는 Frontend, 데이터·요청·상태는 Backend, 실제 배포·자동 삭제는 인프라 Controller와 Kubernetes 리소스 책임이다.
- SNS 실제 게시·외부 응답 처리는 llm/app/publishing/, 요청·승인 확인·상태·외부 식별자·이력은 Backend 책임이다.
- SNS와 랜딩 배포의 순서·의존성, 공개 기간·배포 단위는 미확정이다. 외부 성공 여부가 불명확하면 무조건 재시도하지 않는다.

## 계약·기술·의사결정

- 외부 API는 docs/API_SPEC.md, DB는 docs/ERD.md, 보안은 docs/SECURITY.md, 구조는 docs/ARCHITECTURE.md를 참조·갱신한다.
- shared/schemas/는 공통 Schema, shared/contracts/는 서비스 간 요청·응답·오류·작업 상태 계약을 관리한다.
- backend/app/schemas/에는 백엔드 전용 API Schema를 둔다. 공통 규격을 서비스마다 독립적으로 복제하지 않는다.
- 필수·선택·타입·의미·실패·인증·Timeout·재시도·결과 참조·버전·하위 호환성을 합의한다.
- 계약 변경 전 생산자·소비자·이유·영향·전환·검증 방법을 보고한다. 협의할 계약을 에이전트가 단독 확정하지 않는다.
- 목표 지정 기술: React·Supabase SDK·Kakao Maps API, Python·FastAPI·Pydantic·JWT, Supabase Auth·PostgreSQL·RLS·SQL, 국세청 API·Cloudflare R2.
- 목표 지정 기술: LLM·Structured Output·Instagram API, OpenCV·Segmentation·Masking·Inpainting·ComfyUI JSON·Pillow·CV Metrics·PyTorch.
- 목표 지정 기술: GCP·Docker/Compose·Kubernetes/K3s·Kubernetes API·Cloudflare·GitHub Actions. 세부 모델·구성·버전은 별도 협의한다.
- 목표 채택과 현재 설치·연동을 구분한다. 현재 3개 Python requirements에는 버전 미지정 fastapi와 uvicorn[standard]만 있다.
- 현재 Python Dockerfile은 python:3.13-slim, Frontend Dockerfile은 node:24-alpine, package.json은 Node >=24를 명시한다.
- 확정된 Python 기준 버전은 3.12다. 세 서비스 Dockerfile의 3.13 선언은 불일치하며 별도 승인된 환경 작업에서 정합성을 맞춘다.
- Node·라이브러리 버전 및 lock 정책은 위 선언만으로 팀 전체 합의로 해석하지 않는다. Frontend에는 아직 React·Supabase 의존성·scripts가 없다.
- 추가 라이브러리·ORM·모델·도구는 필요성·대안·호환성·영향을 설명하고 담당자 합의 후 해당 의존성 파일에 기록한다.
- 결정 변경은 이유·기존/새 결정·영향·전환·검증을 설계 문서와 PR에 남긴다. 불필요한 빈 계층·범용 프레임워크를 만들지 않는다.

## 공통 보안·데이터 보호

- 개인정보는 최소 수집한다. 사업자번호는 하이픈 없는 10자리 문자열 원문을 PostgreSQL에 복원 가능한 형태로 저장하고 Hash만으로 대체하지 않는다.
- 원문 저장은 평문 저장과 다르다. 중요 데이터 암호화·키 관리 방식은 협의하고 저장값·키·조회 권한을 분리한다.
- 대표자명은 영구 미보관, 사업자등록증 원본은 수집·보관 기능을 추가하지 않는다. 불필요한 검증 입력은 목적 종료 후 보관하지 않는다.
- 사업자번호는 공개 API·광고·로그·AI 입력·Git에 넣지 않는다. 보관·삭제·백업 접근·복구 정책은 데이터별로 합의한다.
- Supabase JWT 검증, 서버의 매장 단위 인가, PostgreSQL RLS를 함께 적용한다. 공개·비공개·관리자·시스템 권한을 분리한다.
- service_role 등 RLS 우회 권한은 일반 점주 요청의 기본 경로로 사용하지 않는다. RLS가 컬럼 접근도 자동 보호한다고 가정하지 않는다.
- HTTPS(TLS), 최소 권한, 입력 검증·업로드 제한·실제 형식 확인·원본 보존, 환경별 비밀정보 관리와 안전한 오류 처리를 적용한다.
- 인증 토큰·API Key·SNS 비즈니스 계정 인증정보를 클라이언트·로그·예시·Git에 노출하지 않는다. 실제 .env·가중치·대용량 생성물은 등록하지 않는다.
- SQL Injection·XSS·CSRF·SSRF·IDOR/BOLA·Path Traversal·악성 업로드·악성 봇과 요청 남용을 검토한다. Cloudflare만으로 서버 보안을 대체하지 않는다.
- 비공개 응답의 공유 CDN 캐시를 차단한다. Turnstile 도입 시 서버 검증, 프록시 헤더 신뢰 범위·원본 서버 우회 접근을 검토한다.

## 환경과 검증

- 개인 개발·단위 테스트는 각자 로컬 PC에서 수행하며 Windows·Linux 호환성을 고려한다. Mock·Stub으로 독립 개발을 지원한다.
- GCP는 통합·GPU 추론·공유 환경·배포 테스트에 사용한다. 공동 코드 편집을 기본으로 하지 않고 합의한 Git 브랜치·버전을 실행한다.
- 개발·테스트·운영 설정·자격증명을 환경변수로 분리한다. .env.example에 비밀값을 넣지 않는다.
- Docker Compose 로컬 통합 실행은 향후 구성한다. 현재 빈 services를 실행 가능한 통합 환경으로 안내하지 않는다.
- GPU 사용 전 자원·일정을 조율한다. 타인 프로세스·공용 의존성·CUDA·드라이버·시스템·방화벽·공유 컨테이너는 승인 없이 변경·종료하지 않는다.
- 무료 한도도 제한된 자원이다. 승인 없이 서비스 배포·종료나 GCP·외부 서비스 설정 변경을 하지 않는다.
- 현재 테스트 코드·도구·명령·Frontend 빌드/lint·CI Workflow는 없다. Dockerfile 실행 선언을 실제 실행 검증으로 보고하지 않는다.
- 도구 도입 후 변경에 맞는 서비스 단위·API·회귀와 루트 통합·보안·E2E를 수행한다. 위치·명령·환경·결과·미실행 이유를 구분한다.
- 실제 개인정보·운영 DB로 테스트하지 않는다. 운영 Migration·운영 데이터 변경·운영 대상 공격성 검사·운영 SNS 게시 테스트는 승인 없이 수행하지 않는다.

## Git·에이전트 절차

- 시작 전 git branch --show-current, git status --short, 상위·하위 AGENTS와 관련 설계·소스·설정을 확인한다.
- 로컬 Clone과 업무 브랜치·PR로 협업하고 main에 직접 Push하지 않는다. 브랜치·커밋 명명은 미확정이므로 권장으로만 제안한다.
- 사용자 승인 없이 commit·push·merge하지 않는다. force push·git reset --hard·git clean 등 파괴적 명령을 임의 실행하지 않는다.
- PR에는 목적·변경·영향·계약 협의·검증·미결정 사항을 기록하고 해당 영역 담당자 리뷰를 받는다. 공동 최종 승인 정책은 협의한다.
- 사용자 변경을 보존한다. 충돌하는 예상 밖 변경은 덮어쓰지 말고 보고한다. 요청 밖 구현·초기화·구조 재편을 하지 않는다.
- 완료 전 git diff --check, git diff, git status --short와 신규 파일 본문을 확인한다. 실패·미실행 검증을 성공으로 보고하지 않는다.
- 변경 파일·이유·검증·제한·협의 사항과 기존 사용자 변경을 구분해 한국어로 보고한다. 비밀값·실제 인증정보는 출력하지 않는다.
- AGENTS 정비 요청은 명시된 AGENTS만 작성한다. 소스·설정·SQL 생성, DB 적용, 패키지 설치, 실행·배포를 포함하지 않는다.

## 협의 필요 사항

- Python 3.12와 기존 설정의 정합성, Node·라이브러리 버전/lock, 추가 백엔드 구조·DB 접근·ORM, Migration 도구·절차·정책 적용, 테이블·ERD.
- 사업자번호 암호화·키 관리, 동일 사업자 중복·다중 매장, 실제 사업주·매장 권한 확인, 관리자 정책, 데이터별 보관·삭제.
- 큐·작업 상태·전이·복구, 모듈 API·공통 Schema 표현·버전, R2 업로드 주체·이미지 전달·접근·보관, LLM·이미지 모델.
- 랜딩 공개 기간·K3s 배포 단위, SNS 승인·검수·인증·권한·배포 순서, API 호출·생성 요청 제한.
- CI/CD, 테스트 도구·명령, Git 명명, 공동 관리 최종 승인·리뷰 정책. 미확정 사항은 TODO로 두고 임의 구현하지 않는다.
