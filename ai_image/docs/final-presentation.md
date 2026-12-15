# 이미지 연구와 서비스 검증

[Image 실행 및 연구 인덱스](../README.md) · 2026-12-15 KST 기록 기준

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

## 승인 RC2와 공동 시험

격리된 신규 상품 시험에서 실제 생성 원화 6장으로 자산 18개를 회수했다. 고추전 날짜 신뢰도 미달로 SNS와 썸네일이 보류됐고 랜딩 2개가 반환됐다. 두부김치와 미숫가루는 각 8개가 반환됐다. 승인 RC2의 독립 편집기 검증과 HTTP 편집은 별개이며, HTTP 편집·채널 재시도는 `409 FIRST_GENERATION_ONLY`다. [첫 납품 Notebook](../experiments/presentation/04_rc2_delivery_qa.ipynb)

개발 HTTPS를 통한 인증·매장·pin 대조는 공동 readiness-only 요청에서 확인했다. 실제 신규 광고의 접수·생성·회수·비공개 R2 저장·점주 표시 전체는 공동 시험 범위다. RC2 시험 워커의 이미지 저장과 같은 revision의 Post 검수·결과 확정도 각각 확인한다. [readiness-only 증빙](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7692475714) · [결과 확정 경계](https://github.com/mackievboy/quokka-ai-project/pull/97#issuecomment-7729292405)

## 후처리와 카피 검증

- **격리 R1**은 고추전의 날짜 재판독으로 반환을 2개에서 8개로 회복했다. 시나몬롤의 상호 오기는 보류했다. 4:5 파생본은 6건에서 원화 영역 픽셀 차이 0, 반환 자산 42개의 무결성을 확인했다.
- **격리 R2**는 Vision과 Linux OCR을 교차 대조했다. 전체 카피 자동 통과가 기존 12채널에서 1→3건, 추가 저장본 6채널에서 1건, 합계 **4/18**이었다. 헤드라인은 **6/18**, 음성 시험은 **14/14** 차단했다. 확인된 실제 불일치 4건은 모두 보류됐으며, 고추전 SNS 한자 오기와 누락된 문장부호를 예상값으로 채우지 않았다.
- 자동 판정 범위와 실서비스 증빙이 부족해 **두 후보 모두 배포 보류**다. 신규 작업의 교차 OCR 증빙 수집과 Post 보류 상태 연결은 후속 검증 대상이다. [후처리 Notebook](../experiments/presentation/05_postprocess_candidate_qa.ipynb)

## 자료와 의존 관계

Notebook의 표와 수치는 기존 원본 및 연구 보고서에서 재구성했다. 각 사본 안에서 실행된 Python 셀은 해당 집계의 정합성 검사다. 사진·원화·인계 패키지와 원본 Notebook은 팀 내부 자료이며, 사본에 출처 이름과 SHA-256을 남겼다.

X-008·009 연구는 [#64](https://github.com/mackievboy/quokka-ai-project/pull/64), X-024 저장본 검증은 [#68](https://github.com/mackievboy/quokka-ai-project/pull/68)에서 추적한다. Backend 시험 진입점은 [#69](https://github.com/mackievboy/quokka-ai-project/pull/69), 결과 DTO는 [#78](https://github.com/mackievboy/quokka-ai-project/pull/78), v6z6 연동은 [#84](https://github.com/mackievboy/quokka-ai-project/pull/84)의 범위다.
