# 인프라 실행 환경

- [ComfyUI 실행 환경과 배포 초안](comfyui/README.md): 2026-11-27 서버 점검 결과, GPU 조회 오류의 복구 이력, 커밋을 고정한 Dockerfile과 Compose 초안.
- [GPU VM 백엔드와 Cloudflare 관리형 Tunnel](cloudflare/README.md)에서 개발용 백엔드 배포, HTTPS 연결 검증과 복구 절차를 볼 수 있다.
- [ngrok 고정 개발 주소](ngrok/README.md)에서 현재 `/health` 연결 구성, 주소 불일치 해결 과정과 기존 테스트 API 중지 결과를 볼 수 있다.
- [테스트 FastAPI 연결 검증](../backend/tests/foodtruck-api-check/README.md): 기존 FastAPI–ComfyUI 배포·연결 검증과 Mock 회귀 테스트.

ComfyUI 배포 초안은 실제 서버에 적용하지 않았다. 실제 백엔드와 이미지 서비스의 업무 API 및 통합 배포 계약은 관련 담당자와 협의한다.
