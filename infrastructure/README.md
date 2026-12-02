# 인프라 실행 환경

- [ComfyUI 실행 환경과 배포 초안](comfyui/README.md): 2026-11-27 서버 점검 결과, GPU 조회 오류의 복구 이력, 커밋을 고정한 Dockerfile과 Compose 초안.
- [GPU VM 백엔드와 Cloudflare 관리형 Tunnel](cloudflare/README.md)에서 개발용 백엔드 배포, HTTPS 연결 검증과 복구 절차를 볼 수 있다.
- [ngrok 고정 개발 주소](ngrok/README.md)에서 현재 `/health` 연결 구성, 주소 불일치 해결 과정과 기존 테스트 API 중지 결과를 볼 수 있다.
- [개발용 R2 권한 초안](cloudflare/r2-dev-permissions.md)에 권한 설계와 실제 개발 버킷의 작업·객체 키 제한 검증을 기록했다. [임시 자격증명 만료 검증](cloudflare/r2-dev-permissions.md#임시-자격증명-만료)에서는 만료 전 읽기 성공, 만료 후 접근 차단, 새 자격증명으로 읽기 성공을 확인했다.
- [테스트 FastAPI 연결 검증](../backend/tests/foodtruck-api-check/README.md): 기존 FastAPI–ComfyUI 배포·연결 검증과 Mock 회귀 테스트.

ComfyUI 배포 초안은 실제 서버에 적용하지 않았다. 실제 백엔드와 이미지 서비스의 업무 API 및 통합 배포 계약은 관련 담당자와 협의한다.
