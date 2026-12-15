# 트럭세권 Image

실물 상품 사진과 승인된 영업정보를 SNS 광고, 독립 랜딩 광고, 앱 썸네일로 만든다. 디자인 엔진은 광고 기획·원화·레터링·정보 조판을 담당한다. Pipeline C는 입력 검증, 실행, 상태, 저장·조회와 반환을 맡고 엔진의 보류 판정을 유지한다.

## 최종 엔진과 실행 범위

| 구분 | 버전과 확보 방법 |
| --- | --- |
| 팀 저장소의 Image 코드 | [FastAPI 앱](app/main.py), [의존성](requirements.txt), [Dockerfile](Dockerfile). 현재 체크아웃에서 검토할 수 있는 기본 서비스다. |
| 승인된 발표용 엔진 | X-051 창작 실행기 + X-050-rc1 처리 엔진 + `x051-demo-live-rc2`. 엔진 호스트, 봉인 패키지, 저장 입력, 검증기는 승인된 비공개 인계 경로에서 받는다. [RC2 인계 및 체크섬](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7694665785) |
| 기존 X-024 Archive | 저장된 작업의 비게시 조회와 복귀 경로다. 팀 검증은 [PR #68](https://github.com/mackievboy/quokka-ai-project/pull/68)에서 추적한다. |
| 연구 후보 | `x051-postprocess-r1-research`, `x051-copy-r2-research`는 격리 검증 후 배포 보류 상태다. [검증 결과](docs/final-presentation.md#후처리와-카피-검증) |

### 팀 저장소에서 실행

저장소 루트에서 기존 Python 환경에 `ai_image/requirements.txt`의 FastAPI·Uvicorn이 설치되어 있다면 기본 앱을 시작할 수 있다. Docker 빌드 기준은 위 Dockerfile을 따른다.

```sh
python -m uvicorn ai_image.app.main:app --host 127.0.0.1 --port 8000
```

### 승인된 비공개 인계 환경에서 검증

1. 승인된 Mac의 X-051 실행 환경, X-050-rc1 봉인 엔진, Docker Linux AMD64 CPU OCR 작업자와 `x051-demo-live-rc2` 패키지를 확보한다. RC2 `release.json` SHA-256은 `3c92777e155ab8697b32104808e8072ac54b9951248ade3ed6ca8e7dc72d0dcc`다. 엔진 ZIP과 OCR 작업자 pin은 인계 기록과 대조한다.
2. 인계 README의 `verify_runtime.py` 절차로 저장 원화 재생과 접수·회수 경계를 먼저 확인한다. 팀 저장소만으로는 RC2 검증기를 실행할 수 없다.
3. 공동 시험은 [PR #69](https://github.com/mackievboy/quokka-ai-project/pull/69)의 승인 절차를 따른다. 인증·매장 scope, 동결 Brief, 고정 작업 ID, 단일 접수 담당을 비공개로 확인한다. Backend 제한 실행 환경은 Python 3.12 기준이다. 승인된 작업 창에서만 인계 호스트의 `x051-demo-live-rc2` 프로필을 사용한다.
4. 결과는 SNS PNG·512×512 JPEG·랜딩 PNG의 실제 디코딩, MIME, 길이, SHA-256 및 썸네일 출처로 검증한다. 같은 revision의 저장·점주 화면 확인은 공동 시험 항목이다. [개발 배포 후보 #97](https://github.com/mackievboy/quokka-ai-project/pull/97)

## 연구 집계 기준

2026-12-15 KST 종결 장부 기준 **Pipeline C 122차**, **디자인 연구 175차**다. Pipeline C는 C-122까지의 기존 C 연구 원장에 등록된 차수다. 디자인 연구는 초기 TS-DESIGN 10차 + Design 64차 + X-001~X-101 101차다. QA·FINAL과 Pipeline C는 디자인 연구 분모에서 제외한다. 두 계열은 각각 표시한다. 회차에는 준비·분석·저장본 검증도 포함되므로 생성 호출이나 성공 건수와 구분한다. 동일 원화의 재노출·복사·조판·리사이즈는 신규 원화나 호출로 세지 않는다.

## 연구 기록

[발표용 기술 요약](docs/final-presentation.md)에서 실패 사례, 엔진 선정과 공동 검증의 범위를 확인할 수 있다. 아래 다섯 권은 과거 실행 기록을 재구성했다. 각 사본에서 실행한 셀은 외부 입력이 필요 없는 수치 정합성 검사 한 개이며, 과거 모델 실행 결과는 서술과 원본 체크섬으로 남겼다.

- [01 전처리·마스크](experiments/presentation/01_preprocessing.ipynb)
- [02 생성 전략 비교](experiments/presentation/02_generation_strategies.ipynb)
- [03 최종 엔진 선정](experiments/presentation/03_engine_selection_x101.ipynb)
- [04 승인 RC2 첫 납품 검증](experiments/presentation/04_rc2_delivery_qa.ipynb)
- [05 격리 후처리·카피 검증](experiments/presentation/05_postprocess_candidate_qa.ipynb)

[기존 연구 및 서비스 협의 문서](docs/ts_pr_002_003_image_strategy.md) · [X-008·009 인계 검토 #64](https://github.com/mackievboy/quokka-ai-project/pull/64)
