# 이미지 연구와 서비스 검증

[Image 실행 및 연구 인덱스](../README.md) · 연구 장부 2026-12-15 KST · 공동 시험 사전 점검 2026-12-16 KST

## 기술 발전과 주요 실패

| 단계 | 관찰 및 개선 |
| --- | --- |
| 전처리·마스크 | 12장 × 10조건에서 마스크 120개의 RGB를 보존했다. 밝은 용기와 복잡한 조리판의 잘림은 남아 알파 품질을 따로 평가했다. 동일 12장 배경 제거 비교에서 U²-Net은 성공 2·부분 4·실패 6, BiRefNet Lite는 성공 2·부분 7·실패 3이었다. |
| 직접 생성·보호 합성 | 타코야키를 Qwen·FLUX.2로 직접 생성한 두 건 모두 상품 보존에 실패했다. 마스크가 신뢰할 만하면 보호 합성을 쓰고, 용기나 필수 구성 누락 위험이 큰 경우 전체 원본 사진을 사용했다. 구도·시점·조명 자연스러움은 따로 검수했다. |
| 채널·조판 분리 | 중앙 크롭의 요소 잘림을 계기로 SNS와 랜딩을 별도로 제작하고 SNS에서 앱 썸네일을 파생했다. SVG·JSON 호환과 파일 회수 실패를 계기로 manifest, 실제 디코딩, MIME·길이·SHA-256을 확인했다. |
| 서비스 경계 | Pipeline C는 엔진이 반환한 파일·상태를 전달한다. SNS 보류 시 파생 썸네일도 보류하고, 독립 랜딩이 통과하면 해당 자산은 회수할 수 있다. |

[전처리 Notebook](../experiments/presentation/01_preprocessing.ipynb) · [생성 전략 Notebook](../experiments/presentation/02_generation_strategies.ipynb)

## 최종 엔진 선정

X-101 프렌치 어니언 수프 비교에서 채널별 시각 선호가 갈렸다. X-051은 로컬 RC2 재생에서 자산 8개, 영업정보 5/5, 독립 수정·원복 5/5, 보호·복원 차이 0픽셀을 기록했다. X-070은 상호 오기 교정을 보류해 랜딩 자산 2개를 반환했다. 기술 검증과 회수 근거를 바탕으로 X-051 + X-050-rc1 및 기존 승인 RC2를 유지했다. SNS 최종 납품본 간 시각 우열은 미정이다. [선정 Notebook](../experiments/presentation/03_engine_selection_x101.ipynb)

## 선정된 창작·후처리 실행 구조

X-051은 승인된 상품 사진과 점주 정보·동결 Brief로 SNS와 랜딩을 각각 독립적으로 창작한다. 앱 이미지 512×512 JPEG는 같은 SNS 완성 PNG에서 파생하고, 랜딩에는 SNS의 잘라낸 사본을 쓰지 않는다. X-050-rc1의 CPU OCR은 상호·가격·장소·날짜·영업시간을 대조한다. 독립 영업정보 레이어와 원복 검증은 보존된 편집기로 수행했다. Pipeline C는 작업과 채널 attempt를 바인딩하고, 엔진의 보류 및 상호 독립적인 랜딩·SNS 결과를 전달한다.

| 승인 구성 | 검증 대상 | SHA-256 |
| --- | --- | --- |
| X-050-rc1 | 엔진 ZIP | `5eea8af7e9a71d29cc059d9f039fe04aa37e6e53988f1d32b794d522b0f9371b` |
| `x051-demo-live-rc2` | 런타임 manifest `release.json` | `3c92777e155ab8697b32104808e8072ac54b9951248ade3ed6ca8e7dc72d0dcc` |
| `x051-demo-live-rc2` | 비공개 인계 ZIP 원본 바이트 | `6e6d99ab54239ebf5cd2fd7b27e63c0803b5318af5f96a0c6193b6c78c58d7ea` |

RC2 manifest와 그 안에 등록된 파일 6개, 엔진 및 인계 ZIP의 SHA-256을 로컬에서 대조했다. [RC2 버전과 인계](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7694665785) · [Backend 대조 기록](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7720722356)

## 승인 RC2와 공동 시험

격리된 신규 상품 시험에서 실제 생성 원화 6장으로 자산 18개를 회수했다. 고추전 날짜 신뢰도 미달로 SNS와 썸네일이 보류됐고 랜딩 2개가 반환됐다. 두부김치와 미숫가루는 각 8개가 반환됐다. 승인 RC2의 독립 편집기 검증과 HTTP 편집은 별개이며, HTTP 편집·채널 재시도는 `409 FIRST_GENERATION_ONLY`다. [첫 납품 Notebook](../experiments/presentation/04_rc2_delivery_qa.ipynb)

| 구분 | 확인된 범위 |
| --- | --- |
| X-024 Archive | 지정 개발 웹에서 승인 점주의 저장된 비게시 결과와 이미지 3장 표시를 확인했다. 첫 조회 지연 뒤 수동 재조회로 성공했다. [X-024 개발 웹 QA](https://github.com/mackievboy/quokka-ai-project/pull/79#issuecomment-7697224480) |
| 12월 14일 인증 사전 점검 | 읽기 전용 후보의 인증 GET이 실제 HTTPS에서 통과했다. 같은 날 20:05 KST에 별도 승인 RC2 인증 GET도 HTTP 200으로 기록됐고 신규 접수는 닫혀 있었다. 이 기록은 승인된 내부 시험 증빙에 보존돼 있다. [readiness-only 기록](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7692475714) · [RC2 인계 버전과 pin](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7694665785) |
| 12월 16일 RC2 신규 생성 공동 시험 | 승인된 단일 작업 202 → 독립 SNS·랜딩 생성 → OCR 및 512 JPEG·manifest 회수 → Backend 실제 디코딩·MIME·길이·SHA-256 대조 → 비공개 R2 저장 및 인증 GET 검증 → 인가된 동일 revision 점주 화면 대조가 예정 범위다. 인증 창·시험 바인딩과 실제 조회 경로는 최종 확인이 필요하다. Post 검수 등 확정 조건이 없으면 `confirmed_result: null`로 기록하며 이미지 저장과 화면 확정을 별도로 평가한다. 시험 범위는 비게시다. [Backend 통합 후보 #97](https://github.com/mackievboy/quokka-ai-project/pull/97#issuecomment-7729292405) · [Frontend 확인 범위 #70](https://github.com/mackievboy/quokka-ai-project/pull/70#pullrequestreview-6347546013) |

## 후처리와 카피 검증

- **격리 R1**은 고추전의 날짜 재판독으로 반환을 2개에서 8개로 회복했다. 시나몬롤의 상호 오기는 보류했다. 4:5 파생본은 6건에서 원화 영역 픽셀 차이 0, 반환 자산 42개의 무결성을 확인했다.
- **격리 R2**는 Vision과 Linux OCR을 교차 대조했다. 전체 카피 자동 통과가 기존 12채널에서 1→3건, 추가 저장본 6채널에서 1건, 합계 **4/18**이었다. 헤드라인은 **6/18**, 음성 시험은 **14/14** 차단했다. 확인된 실제 불일치 4건은 모두 보류됐으며, 고추전 SNS 한자 오기와 누락된 문장부호를 예상값으로 채우지 않았다.
- 자동 판정 범위와 실서비스 증빙이 부족해 **두 후보 모두 배포 보류**다. 신규 작업의 교차 OCR 증빙 수집과 Post 보류 상태 연결은 후속 검증 대상이다. [후처리 Notebook](../experiments/presentation/05_postprocess_candidate_qa.ipynb)

카피 검증 정책은 영업정보·무결성 검증 통과와 카피 심사를 분리하는 채택 후보로 보존했다. 카피 판독 불확실 시 점주 검토 전용 이미지만 허용하고 확정 결과·미검증 카피·Post·게시를 제한한다. 18채널 저장본 시뮬레이션에서 비카피 선행 조건을 충족한 14채널 중 자동 카피 통과는 4채널이었다. 자동 미리보기 후보 14개에는 사람 검토로 확인한 카피 불일치 2개가 있었고, 이를 수정 검토로 옮기면 일반 미리보기 후보는 12개였다. 팀 승인과 점주·Post 계약 검증을 기다린다.

## 연구 장부

2026-12-15 기준 **Pipeline C 122차**, **디자인 연구 175차**다. 디자인 연구 175차는 TS-DESIGN 10차, Design 64차, X 계열 101차의 합계다. 준비·분석·복원·검증을 포함한 등록 차수다.

## 자료와 의존 관계

Notebook의 표와 수치는 기존 원본 및 연구 보고서에서 재구성했다. 각 사본 안에서 실행된 Python 셀은 해당 집계의 정합성 검사다. 사진·원화·인계 패키지와 원본 Notebook은 팀 내부 자료이며, 사본에 출처 이름과 SHA-256을 남겼다.

X-008·009 연구는 [#64](https://github.com/mackievboy/quokka-ai-project/pull/64), X-024 저장본 검증은 [#68](https://github.com/mackievboy/quokka-ai-project/pull/68)에서 추적한다. Backend 시험 진입점은 [#69](https://github.com/mackievboy/quokka-ai-project/pull/69), 결과 DTO는 [#78](https://github.com/mackievboy/quokka-ai-project/pull/78), v6z6 연동은 [#84](https://github.com/mackievboy/quokka-ai-project/pull/84)의 범위다. `x051-v6z6-worker-rc1`은 별도 오프라인 검증 후보이며 운영 승인 대기 중이다. [Image v6z6 작업자 인계](https://github.com/mackievboy/quokka-ai-project/pull/84#issuecomment-7726775238)

이 브랜치의 변경은 기술 문서와 기존 실행 기록을 재구성한 발표용 Notebook이다.
