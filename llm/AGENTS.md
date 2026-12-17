> 이 문서는 프로젝트 초기 협업을 위한 초안이며, 해당 영역 담당자가 세부 개발 규칙 및 기술적 의사결정을 수정하고 보완해야 한다.

# LLM & Content 작업 지침

- 상위 AGENTS.md를 적용한다. 담당자: 김현경(HyeongyeongKim), 주 담당 경로: llm/.
- 현재 FastAPI 앱·GET /health만 구현되어 있고 Generator는 설명문, validators·publishing·prompts·tests는 골격이다.

## 작업 방식

- 파일을 만들거나 고치기 전에 계획을 먼저 보여주고 담당자 승인을 받는다.
- 한 단계씩 진행한다. 단계가 끝나면 멈추고 무엇을 만들었는지와 어떻게 확인하는지를 보고한다.
- 요구사항에 없는 기능을 추가하지 않는다.
- 오류가 나면 고치기 전에 원인부터 설명한다.
- 설명은 한국어로, 논리적인 흐름이 이해되도록 쉽고 자세하게 한다.

## 경로별 책임

- app/main.py: LLM 서비스 진입점·앱 조립.
- app/generators/ad_copy.py: 매장·상품·광고 목적 분석, 콘셉트·광고 문구 생성.
- app/generators/prompt.py: 이미지 생성 프롬프트, app/generators/caption.py: SNS 게시용 Caption.
- app/validators/: 허위·과장·근거 없는 광고 문구 검수, 구조화된 출력 검증.
- app/publishing/: 실제 Instagram API 연동, 서비스 제공자 SNS 비즈니스 계정 게시·외부 응답 처리.
- prompts/: 프롬프트·변경 이력, tests/: LLM 생성·검수·SNS Mock·회귀 검증.

## 목표 기술·경계

- Python 3.12·LLM·Prompt Engineering·Structured Output·Instagram API가 목표다. 현재 fastapi·uvicorn만 requirements에 선언되어 있다.
- Dockerfile도 기준과 같은 Python 3.12(`python:3.12-slim`)를 쓴다. 버전을 바꿀 때는 Dockerfile·가상환경·테스트 기준을 함께 바꾼다.
- 모델·외부 API/로컬 추론 방식·추가 라이브러리·프롬프트 구현 규칙·API 인증/권한은 담당자가 확정한다.
- Backend와 shared/contracts/에 입력·출력·오류·Timeout·재시도·게시 결과 계약을 합의한다. 이미지 담당자와 프롬프트 전달 규격을 맞춘다.
- 광고 사실·가격·상품 정보를 보존하고 없는 혜택·효능을 생성하지 않도록 검수한다. 입력과 모델 출력을 신뢰하지 않고 구조를 검증한다.
- 사업자번호·인증정보·불필요한 개인정보를 입력받거나 프롬프트·로그·평가 자료에 보관하지 않는다.
- Backend는 게시 요청 권한·승인·상태·매장별 이력을 관리하고 이 모듈은 실제 외부 게시·결과 반환을 담당한다.
- 서비스 제공자 비즈니스 계정만 사용한다. 점주 개인 SNS 로그인 정보·토큰 수집은 금지한다.
- 게시 인증정보는 서버에서 최소 권한으로 관리한다. 성공 불명확 응답은 대조할 수 있게 반환하고 무조건 재게시하지 않는다.
- 다른 담당자 코드·공동 파일은 루트 변경 경계를 따른다. DB·RLS·백엔드 파이프라인을 중복 구현하지 않는다.

## OpenAI API 호출

- 팀 공용 OpenAI API 키를 사용한다. 키는 llm/.env에만 두고 출력·로그·예시·Git에 노출하지 않는다.
- 실제 API 호출은 비용이 드므로 담당자가 요청한 호출만, 요청한 횟수만큼 수행한다.
- 스모크 테스트나 추가 반복 호출이 필요하면 실행하기 전에 먼저 묻는다.
- 평소 동작 확인은 실제 API 대신 가짜(Fake) 클라이언트로 한다.
- 실제 호출을 하면 모델·입력·응답 시간·입력/출력 토큰·추정 비용을 기록한다.

## 개발 환경·실행

- 가상환경은 llm/.venv에 Python 3.12로 만든다. .venv/와 .env는 루트 .gitignore로 제외된다.
- Windows: `cd llm` → `py -3.12 -m venv .venv` → `.venv\Scripts\python -m pip install -r requirements.txt`
- Linux·macOS: `cd llm` → `python3.12 -m venv .venv` → `.venv/bin/python -m pip install -r requirements.txt`
- 로컬 실행: llm/에서 `.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8001` 후 `GET /health`로 확인한다.

### Windows 주의

- 파일은 항상 `encoding="utf-8"`로 읽고 쓴다. Windows 기본 인코딩(cp949)으로 읽으면 한국어 프롬프트가 깨진다.
- requirements.txt에 한국어 주석을 넣으면 첫 줄에 `# -*- coding: utf-8 -*-`를 둔다. 없으면 pip가 cp949로 읽다가 UnicodeDecodeError가 난다.
- `import pydantic` 등에서 `DLL load failed`가 나면 Smart App Control이 서명 없는 .pyd 파일을 차단했을 수 있다. 이벤트 로그(CodeIntegrity)에서 차단 기록을 확인한다.

## 기본 검증

- 대표 상품 입력·누락·악성 입력, Structured Output 준수·빈 결과·허위/과장·상품 불일치·프롬프트 변경 회귀.
- 모델/외부 API Timeout·형식 오류·비밀정보 비노출, SNS Mock 성공·실패·중복·성공 불명확 처리를 검증한다.
- 실제 운영 SNS 게시 테스트는 사용자 승인 없이 수행하지 않는다. 유료 API·공유 GPU 사용은 자원·환경을 확인한다.
- 테스트 도구·명령은 아직 없으므로 실제 도입 후 기록한다.

## TODO

- 모델·비용·추론·검수 기준·프롬프트 버전, 공통 출력 Schema·프롬프트 계약.
- SNS API 인증·권한·게시 승인/검수·대조/재시도·랜딩 의존성, 비밀정보 관리·테스트 도구.
