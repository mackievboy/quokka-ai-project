> 이 문서는 프로젝트 초기 협업을 위한 초안이며, 해당 영역 담당자가 세부 개발 규칙 및 기술적 의사결정을 수정하고 보완해야 한다.

# LLM & Content 작업 지침

- 상위 AGENTS.md를 적용한다. 담당자: 김현경(HyeongyeongKim), 주 담당 경로: llm/.
- 현재 FastAPI 앱·GET /health만 구현되어 있고 Generator는 설명문, validators·publishing·prompts·tests는 골격이다.

## 경로별 책임

- app/main.py: LLM 서비스 진입점·앱 조립.
- app/generators/ad_copy.py: 매장·상품·광고 목적 분석, 콘셉트·광고 문구 생성.
- app/generators/prompt.py: 이미지 생성 프롬프트, app/generators/caption.py: SNS 게시용 Caption.
- app/validators/: 허위·과장·근거 없는 광고 문구 검수, 구조화된 출력 검증.
- app/publishing/: 실제 Instagram API 연동, 서비스 제공자 SNS 비즈니스 계정 게시·외부 응답 처리.
- prompts/: 프롬프트·변경 이력, tests/: LLM 생성·검수·SNS Mock·회귀 검증.

## 목표 기술·경계

- Python 3.12·LLM·Prompt Engineering·Structured Output·Instagram API가 목표다. 현재 fastapi·uvicorn만 requirements에 선언되어 있다.
- Dockerfile의 Python 3.13은 기준 3.12와 불일치한다. 별도 환경 변경 작업에서 정합성을 맞추고 문서 작업 중 바꾸지 않는다.
- 모델·외부 API/로컬 추론 방식·추가 라이브러리·프롬프트 구현 규칙·API 인증/권한은 담당자가 확정한다.
- Backend와 shared/contracts/에 입력·출력·오류·Timeout·재시도·게시 결과 계약을 합의한다. 이미지 담당자와 프롬프트 전달 규격을 맞춘다.
- 광고 사실·가격·상품 정보를 보존하고 없는 혜택·효능을 생성하지 않도록 검수한다. 입력과 모델 출력을 신뢰하지 않고 구조를 검증한다.
- 사업자번호·인증정보·불필요한 개인정보를 입력받거나 프롬프트·로그·평가 자료에 보관하지 않는다.
- Backend는 게시 요청 권한·승인·상태·매장별 이력을 관리하고 이 모듈은 실제 외부 게시·결과 반환을 담당한다.
- 서비스 제공자 비즈니스 계정만 사용한다. 점주 개인 SNS 로그인 정보·토큰 수집은 금지한다.
- 게시 인증정보는 서버에서 최소 권한으로 관리한다. 성공 불명확 응답은 대조할 수 있게 반환하고 무조건 재게시하지 않는다.
- 다른 담당자 코드·공동 파일은 루트 변경 경계를 따른다. DB·RLS·백엔드 파이프라인을 중복 구현하지 않는다.

## 기본 검증

- 대표 상품 입력·누락·악성 입력, Structured Output 준수·빈 결과·허위/과장·상품 불일치·프롬프트 변경 회귀.
- 모델/외부 API Timeout·형식 오류·비밀정보 비노출, SNS Mock 성공·실패·중복·성공 불명확 처리를 검증한다.
- 실제 운영 SNS 게시 테스트는 사용자 승인 없이 수행하지 않는다. 유료 API·공유 GPU 사용은 자원·환경을 확인한다.
- 테스트 도구·명령은 아직 없으므로 실제 도입 후 기록한다.

## TODO

- 모델·비용·추론·검수 기준·프롬프트 버전, 공통 출력 Schema·프롬프트 계약.
- SNS API 인증·권한·게시 승인/검수·대조/재시도·랜딩 의존성, 비밀정보 관리·테스트 도구.
