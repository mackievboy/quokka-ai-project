> 이 문서는 프로젝트 초기 협업을 위한 초안이며, 해당 영역 담당자가 세부 개발 규칙 및 기술적 의사결정을 수정하고 보완해야 한다.

# System Architecture & DevOps 작업 지침

- 상위 AGENTS.md를 적용한다. 담당자: 김민협(seolwoom), 주 담당: infrastructure/, CI/CD: .github/workflows/, 공통 실행: docker-compose.yml.
- 현재 Controller는 설명문, k8s·monitoring·cloudflare·scripts는 골격, Compose는 services: {}다. 배포·클러스터·큐·CI가 구성된 상태가 아니다.

## 경로별 책임

- k8s/deployments/: 실행 워크로드, k8s/services/: 서비스 연결, k8s/ingress/: 진입 경로·TLS.
- k8s/cronjobs/: 예약 실행되는 인프라·정리 작업이다. 보류된 사용자 예약 기능과 구분한다.
- k8s/rbac/: 서비스 계정·Role·권한 범위, controllers/deployment_manager.py: 랜딩 배포.
- controllers/cleanup_controller.py: 랜딩 만료·삭제·정리, monitoring/: 로그·지표·장애 감지.
- cloudflare/: 네트워크 보안·CDN·R2 구성, scripts/: 환경 실행·관리 자동화.

## 목표 기술·연동

- GCP·Docker·Docker Compose·Kubernetes·K3s·Kubernetes API·Cloudflare·R2·GitHub Actions가 목표다.
- 서비스 Python 기준은 3.12다. 현재 서비스 Dockerfile의 3.13 불일치는 관련 담당자와 별도 변경 작업으로 해소한다.
- 로컬 개발과 GCP 통합·GPU·배포 테스트를 지원하고 실행할 Git 버전·환경변수·비밀정보·자원을 구분한다.
- 모델 서빙 실행 환경·작업 대기열 인프라는 Backend·AI 담당자와 협의한다. 별도 ai/serving/을 추가하지 않는다.
- Backend landing.py는 데이터·요청·상태, Frontend는 UI, 이 영역은 실제 배포·만료·삭제 실행을 담당한다.
- 배포/정리 요청·멱등성·결과·오류·대조 계약을 shared/에서 합의한다. K3s 배포 단위·기간·SNS 순서를 임의 확정하지 않는다.
- 최소 권한 RBAC·서비스 계정·네트워크 접근을 적용한다. 백엔드에 클러스터 관리자 권한을 기본 부여하지 않는다.
- HTTPS·DDoS·Turnstile·캐시·원본 우회 방지, R2 버킷·CDN·Lifecycle·접근 정책은 Backend 보안·파일 정책과 맞춘다.
- 비공개 API 공유 캐시·공개 원본 노출을 방지한다. ComfyUI 포트를 인터넷에 직접 공개하지 않는다.
- 공유 GPU·운영 환경, GCP 시스템·방화벽·드라이버·타인 프로세스는 승인 없이 변경·종료하지 않는다.
- 다른 담당자의 코드와 서비스 Dockerfile·공동 설정은 루트 변경 경계를 따른다. 인프라 변경에는 보안 검토·서비스 영향을 포함한다.

## 기본 검증

- 향후 설정의 정적 검증·로컬 통합·헬스체크·권한 최소화·비밀정보 비노출·이미지 취약점 검토.
- 랜딩 배포·중복 요청·실패·만료·삭제·캐시·DB 상태 불일치 복구, 자원 회수와 다른 매장 리소스 보호.
- 변경 전후 자원·GPU·비용·네트워크·롤백 영향을 확인한다. 실제 배포·운영 종료는 승인 없이 실행하지 않는다.
- 도구·실행 명령·CI가 미구성인 상태를 명시하고 실제 검증 결과와 미실행 이유를 기록한다.

## TODO

- GCP·GPU·K3s·네트워크·Cloudflare/R2 세부 구성, 큐·서빙·비밀정보·모니터링·장애 대응.
- Compose 통합 실행·랜딩 배포 단위/기간·정리/복구·CI/CD·비용 제한·Python 3.12 전환·승인 정책.
