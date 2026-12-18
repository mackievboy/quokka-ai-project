# 공식 wheel과 SNS 코드 결합 검증

2026-12-18, 로컬 브랜치 `build/llm-wheel-sns-integration-20261218`에서 확인했다.
PR 병합·원격 push·VM 배포·실제 SNS 게시 결과가 아니다.

## 구성

- 앱·프롬프트·테스트: #121 `f1238474fce98f74ee18d3a294c376411b58047c` 그대로 유지.
- Dockerfile·vendor 2개 파일: #101 `ed267818a7c39ad9cfc708b68c5b8e9c8386e51a`에서 가져옴.
- 공통 runtime: #121의 `Pillow==12.3.0`과 나머지 의존성 범위 유지.
- 공식 `quokka-llm-contracts` 0.1.0 wheel SHA-256:
  `6f0f6c3caf5ab0c8bf84cbf450d23dfc719a2c215c66c01440af98d28e821449`.
- 로컬 개발은 기존 `./contracts` 설치를 유지. Docker는 공식 wheel을 해시 확인 후 설치.
- #101의 이전 README는 가져오지 않아 #121의 `/generate` 제거와 SNS API 설명을 보존.

## 이번 실행 결과

| 확인 | 결과 |
| --- | --- |
| 변경 전 Windows Python 3.12.10, Pillow 12.3.0 전체 회귀 | 1,033 passed, 8 subtests passed |
| 결합 Dockerfile의 캐시 없는 빌드 | 성공, wheel 해시 검사 및 pip check 통과 |
| 결합 이미지의 전체 회귀 | 1,033 passed, 8 subtests passed, 실패·제외 0 |
| 결합 이미지 pip check | No broken requirements found |
| 설치된 wheel 출처 메타데이터 | 0.1.0 및 위 SHA-256 일치 |
| 이미지 구성 | vendor·contracts 소스·테스트·wheel 파일 미포함 |
| 실제 Uvicorn GET /health | 200, contracts_version=0.1.0 |
| 실제 JPEG HTTP 정상·EXIF 방향 거부·감마 거부 | 200·422·422, 기존 fixture의 전체 응답과 일치 |
| 실제 POST /generate | 404 |

결합 이미지 환경은 Python 3.12 slim, Pillow 12.3.0, FastAPI 0.168.3,
OpenAI 3.72.0, httpx2 2.18.1, Pydantic 2.14.4다.
Pillow 외 의존성은 기존 범위에서 이번 빌드 시 선택된 버전이며 새 버전 정책으로 확정한 것은 아니다.

이미지 태그는 `quokka-llm-wheel-sns:integration-20261218`이다.
전체 회귀는 앱과 contracts 소스를 덮어쓰지 않고 테스트·pytest.ini만 읽기 전용으로 마운트했다.
pytest 9.2.0과 시험 의존성은 로컬 wheel에서 컨테이너 임시 디렉터리에 설치했다.
테스트와 Uvicorn 확인 모두 `--network none --read-only --user 65534:65534`로 실행했다.
실제 자격증명 없이 합성 데이터와 Mock을 사용했고 OpenAI·Meta·R2·공유 DB를 호출하지 않았다.

## 재검증과 남은 경계

`llm/`에서 `docker build --no-cache -t quokka-llm-wheel-sns:integration-20261218 .`으로 빌드한다.
전체 회귀는 위와 같이 테스트만 마운트하고 오프라인 pytest를 준비한 뒤
`python -B -m pytest -p no:cacheprovider -q --tb=short`로 실행한다.
Docker에는 로컬 `.env`를 전달하지 않는다.

Backend 승인 캡션·JPEG binding, 실제 R2 저장, Migration 적용, VM 배포 및 실제 Meta 게시 검증은
이번 LLM 구성 결합에 포함되지 않는다. 리뷰 대상은 LLM 김현경, Docker/wheel 통합 김민협이며,
Backend는 같은 공식 wheel 버전을 사용하는지 확인한다.
