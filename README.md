# Quokka AI

Quokka AI는 소상공인의 광고 제작과 매장 홍보를 돕는 서비스입니다.

이 저장소는 프론트엔드, 백엔드, LLM, 이미지 생성, 인프라를 분리한 모노레포 구조로 시작합니다. 각 영역의 실제 구현과 API 계약은 담당자 합의 후 추가합니다.

## 영역

- `frontend/`: 점주·소비자·랜딩·관리자·인증 화면
- `backend/`: API, 데이터 모델, 보안, 서비스 오케스트레이션
- `llm/`: 광고 문구, 이미지 프롬프트, SNS 문구와 검수
- `ai_image/`: 이미지 전처리, 생성, 합성, 렌더링, 평가
- `infrastructure/`: Kubernetes, 운영 자동화, 모니터링
- `supabase/`: DB 마이그레이션과 RLS 정책
- `shared/`: 팀 공통 스키마와 계약
- `tests/`: 통합·보안·E2E 테스트
- `docs/`: 아키텍처, API, ERD, 보안, 프로젝트 계획

## 현재 상태

초기 폴더 구조와 협업 문서만 준비된 상태입니다. 비밀정보는 커밋하지 말고 `.env.example`에 변수 이름만 추가해 주세요.

## 팀원 및 담당 업무

| 파트 | 담당자 | 주요 개발 내용 |
|---|---|---|
| Frontend | 채윤휘빈센트 | 사용자·점주 UI/UX 및 서비스 연동 |
| LLM | 김현경 | 광고 기획, 카피라이팅, 문구 검증 |
| Image | 황세희 | 자율 광고 창작 엔진, 채널별 이미지 생성, OCR, 정보 레이어 편집, Pipeline C |
| Backend | 유찬혁 | API, DB, 작업 상태 및 권한 관리 |
| Infra | 김민협 | 인프라 구축, 배포, 인증 및 저장소 관리 |

## 협업일지

[프로젝트 공동 협업일지](https://docs.google.com/document/d/1vDkgy8k6FJeuojRW8BnPhVlq78uDtbO0h02xIxO-dlI/edit?tab=t.0)
