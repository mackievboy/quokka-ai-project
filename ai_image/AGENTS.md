> 이 문서는 프로젝트 초기 협업을 위한 초안이며, 해당 영역 담당자가 세부 개발 규칙 및 기술적 의사결정을 수정하고 보완해야 한다.

# Generative AI 작업 지침

- 상위 AGENTS.md를 적용한다. 담당자: 황세희(hwangsiiii), 주 담당 경로: ai_image/.
- 현재 FastAPI 앱·GET /health만 구현되어 있고 이미지 처리·Workflow·모델·평가·테스트는 골격이다.

## 경로별 책임

- app/main.py: 이미지 생성 API·앱 조립, app/preprocessing/: 입력 이미지 전처리.
- app/masking/: 배경 제거·영역 분리·Masking, app/generation/: Inpainting·ComfyUI 연동과 광고 배경 생성.
- app/compositing/: 상품·광고 템플릿 합성, app/rendering/: 광고 규격·문구 삽입·Rendering.
- app/evaluation/: 상품 보존·합성·텍스트 품질 및 성능 평가.
- workflows/: ComfyUI JSON, configs/: 생성 설정, experiments/: 모델 비교, tests/: 이미지 생성 검증.

## 목표 기술·경계

- Python 3.12·OpenCV·Segmentation·Masking·Inpainting·ComfyUI/JSON·Pillow·CV Metrics·PyTorch가 목표다.
- 현재 requirements는 fastapi·uvicorn만 선언한다. Dockerfile의 Python 3.13과 기준 3.12의 불일치는 별도 환경 작업에서 조정한다.
- 구체 모델·Workflow·LoRA·ControlNet·품질 평가 방식·추가 라이브러리는 담당자가 확정한다.
- Backend와 입력 이미지·결과 참조·오류·Timeout·작업 ID·R2 업로드 주체를, LLM과 이미지 프롬프트 형식을 shared/에서 합의한다.
- 큐·서빙 실행 환경은 DevOps와 협의한다. 백엔드 작업 상태·DB·SNS 게시를 중복 구현하지 않는다.
- 원본을 덮어쓰지 않는다. 상품 형태·색상·로고·문구 보존, 마스크 정렬·경계·누락을 확인한다.
- 허용 입력 형식·픽셀·메모리·실행 한도를 검증하고 손상 파일·빈 마스크·GPU 메모리 부족을 명확한 실패로 반환한다.
- Workflow·모델·커스텀 노드·환경·해상도·시드·설정 버전을 기록한다. 모델·자료의 출처·상업 이용·배포 조건을 확인한다.
- 모델 가중치·대용량 입력/생성물·실제 개인정보·개인 경로·비밀정보를 Git·Workflow 예시에 넣지 않는다.
- 다른 담당자 코드·공동 파일은 루트 변경 경계를 따른다. 공유 GPU·ComfyUI·드라이버·컨테이너를 임의 변경하지 않는다.

## 기본 검증

- 원본 대비 상품 보존·마스크 경계·배경 자연스러움·합성·광고 규격·텍스트 가독성·계약 준수.
- 손상/대형 파일·빈 마스크·Timeout·추론 오류·메모리 부족, 정상·실패 결과의 일관성.
- 모델/Workflow별 동일 조건의 품질·처리 시간·GPU 메모리를 비교하고 실제 측정과 추정을 구분한다.
- GPU 검증은 일정·자원을 조율한다. 현재 자동 테스트 도구·명령은 없으며 실제 도입 후 기록한다.

## TODO

- 모델·노드·Workflow·라이브러리 버전, 입력/결과 계약·원본 전달·R2 저장 주체.
- 템플릿·Rendering·문구 전달 규격·평가 기준·테스트 데이터·자원 한도·실행 명령.
