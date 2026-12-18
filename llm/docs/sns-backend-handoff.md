# SNS Backend 연동 인계 및 검증 기록

기준 브랜치는 feat/llm-sns-approval-contract, 커밋은 58acb5c8687a4e7d704f14c4635a04b8c5d72c8a다. 아래 변경은 이 기준 커밋 이후 #121에 추가한 후속 작업이다. 최신 HEAD는 [PR #121](https://github.com/mackievboy/quokka-ai-project/pull/121)의 커밋 목록과 본문에서 확인한다. sns-rebase의 Backend 미커밋 작업은 보존했다.

## 전달 파일

- API 계약은 `llm/docs/sns-publication-api-candidate.md`다.
- 생산자 정상 응답 8종은 `llm/tests/fixtures/instagram_prepare/responses.json`이다.
- 발생 불가 조합의 이유는 같은 폴더의 `availability.json`이다.
- 소비자 검증용 합성 비정상 응답 5종은 `decoder-negative.json`이다. 과대 응답은 65,536바이트 제한으로 검사한다.
- JPEG 정상 및 방향·감마 거부의 실제 API 요청/응답은 `llm/tests/fixtures/sns_jpeg.json`이다.

## 변경 및 호환성

변환기에 EXIF·색정보 검사를 추가했다. 오류는 기존 HTTP 422 SOURCE_PNG_INVALID를 사용하며, 16비트 알파와 기존 오류 코드를 보존한다. ICC는 생성 시각·프로파일 ID를 정규화한 전체 프로파일 해시로 검증한 MSFT/APPL 기준 2종을 허용한다. 다른 표현의 sRGB, SubIFDs, cICP/mDCv/cLLi는 지원 범위 밖으로 거부한다. 실제 픽셀의 회전·크롭·확대·여백·색변환은 추가하지 않았다.

prepare/publish/reconcile의 운영 코드는 이번 작업에서 변경하지 않았다. 기존 전송 증거, 최종 ID 보존, 요청 격리 및 중복 호출 방지 검증에 fixture와 서명 URL 시험을 추가했다. meta_attempted는 false/true/null을 그대로 보존한다.

## 실행 환경과 회귀 결과

| 환경 | 버전 | 전체 결과 |
| --- | --- | --- |
| Windows | Python 3.12.10, Pillow 12.3.0, httpx2 2.16.2, OpenAI 3.60.0, pytest 9.2.0, FastAPI 0.165.0 | 1,024 passed, 8 subtests passed, 실패·제외 0 |
| Linux Docker | Python 3.12.16, Pillow 12.3.0, httpx2 2.18.1, OpenAI 3.72.0, pytest 9.2.0, FastAPI 0.168.2 | 1,024 passed, 8 subtests passed, 실패·제외 0 |

Windows에서는 기존 Python 3.12 가상환경과 임시 Pillow 12.3.0 overlay를 사용했다. 실제 실행 명령은 llm/에서 다음과 같다. wrapper는 외부 DNS·연결을 차단하고 Windows asyncio 내부 루프백만 허용하며, `pytest -p no:cacheprovider -q --tb=short`를 호출한다.

```powershell
$env:PYTHONPATH="$env:TEMP/quokka-llm-review-h3kwtj_y/phase1-deps;$pwd/contracts"
C:/Users/Owner/orca/quokka-ai-project/llm/.venv/Scripts/python.exe -B "$env:TEMP/quokka-llm-review-h3kwtj_y/phase2-pytest.py"
```

Linux에서는 실제 Dockerfile로 빌드한 quokka-llm-sns-policy:verify-58acb5c에 최신 llm/을 읽기 전용으로 연결하고 `--network none`으로 실행했다. pytest wheel은 별도 임시 폴더에서 읽어 설치했다.

```sh
python -m pip install --no-index --find-links /wheels 'pytest>=9.2,<10'
python -m pip check
python -B -m pytest -p no:cacheprovider -q
```

의존성 검사와 git diff --check를 통과했다. 초기 Linux 회귀에서 플랫폼별 ICC 기준 바이트 차이를 확인하고, 두 기준의 색변환 태그 해시가 같음을 대조해 허용 목록에 반영했다. JPEG fixture는 PNG를 재생성하지 않고 저장 요청 바이트를 재생해 인코더 환경 차이를 피한다. 위 결과는 이 수정 이후 전체 재실행 결과다.

로그는 작업 PC의 임시 `quokka-llm-review-h3kwtj_y/final-policy-windows.log`, `final-policy-linux.log`에 있다. 저장된 fixture가 직접 재생 가능한 검증 자료이며 원본 픽셀은 합성 데이터다.

Docker 빌드는 성공했다. 네트워크를 비활성화한 컨테이너에서 실제 Uvicorn 앱을 실행하고 localhost로 GET /health 200, 저장 JPEG 정상 fixture 200, orientation·gamma 거부 fixture 각각 422 및 전체 JSON 일치를 확인했다. 시험 컨테이너는 종료했다. 이 검증은 로컬 Docker이며 배포 검증과 구분한다.

## prepare 안전성 증빙

| 확인 범위 | 테스트 근거 |
| --- | --- |
| 사전 검증 false, 네 outcome, 실제 최종 ID | test_instagram_fixtures.py의 test_producer_fixture 8종 |
| 요청 헤더 전송 증거와 프록시 CONNECT 분리, null 보존 | test_instagram_api.py의 test_prepare_tracks_completed_meta_header_write |
| 최종 ID·확보한 요청 ID·true를 후속 실패에도 보존 | test_prepare_contract_unknown_preserves_final_id 및 fixture |
| 헤더 수신 후 본문 유실 | test_prepare_keeps_header_request_id_when_body_is_lost 및 실제 루프백 test_prepare_trace_preserves_response_id_before_actual_body_loss |
| 요청 간·동시 요청 격리 | test_prepare_distinct_keys_do_not_leak_meta_evidence, test_prepare_concurrent_meta_calls_keep_response_evidence_separate |
| 동일 Idempotency-Key ID 유지 | test_prepare_contract_precheck_and_stable_key |
| UNKNOWN/null 이후 내부 자동 재호출 금지 | test_prepare_unknown_does_not_retry_creation 및 fixture별 정확한 Meta 요청 수 검사 |
| 검증 실패 시 게시 없음, PUBLISHED 재게시 없음 | 기존 인증·사전 검증 및 이미_PUBLISHED면_보내지_않고_already_published 테스트 |
| 30분 URL과 쿼리 보존, 20분 경계 | test_prepare_signed_url_expiry_and_query_preservation |

## 공동 시험 및 한계

Backend 소비자는 fixture의 JSON과 HTTP 상태를 자신의 decoder로 실행하고, correlation·타입·필수 필드·크기 검사 및 unknown/null 보존을 확인해야 한다. expected_backend는 기대 정책이며 실제 Backend 실행 결과가 아니다. 미등록 필드는 소비자의 합의된 전방 호환 정책을 적용한다.

Backend가 승인 JPEG를 저장한 뒤 30분 GET URL을 발급하고, 다운로드 바이트의 SHA-256이 승인 지문과 같은지 확인해야 한다. LLM은 원문 URL을 Meta에 전달하며 URL 바이트를 직접 다운로드해 검증하지 않는다. 시작 시 20분 미만 잔여는 거부한다.

지정된 Backend 브랜치 feat/backend-instagram-publish-integration-20261217는 확인 시 로컬·원격 refs에 없었다. Backend 담당자가 실제 브랜치/HEAD와 실행 환경을 제공하면 이를 기준으로 공동 시험할 수 있다. Backend 코드·DB·R2·VM·실제 Meta 연동은 이번 실행 범위에 포함되지 않는다. ID 없는 META_UNKNOWN은 기존 reconcile로 해결할 수 없으며 이력을 보존하고 보류한다.

## 팀 전달 문안

빈센트님·찬혁님, 확정 JPEG 색정보/방향 정책과 meta_attempted의 세 값 계약에 맞춰 LLM 수정 및 Windows/Linux 전체 회귀 1,024개와 하위 테스트 8개를 통과했습니다. 위 fixture 3개와 발생 불가 조합 설명을 Backend decoder 시험에 사용해 주세요. JPEG 변환 경로는 /instagram/convert-jpeg입니다. 실제 승인 자산·서명 다운로드·해시 연결과 unknown/null 보존을 공동 검증하려고 하니 Backend 기준 브랜치/HEAD 및 시험 환경을 확인 부탁드립니다. 최신 LLM HEAD와 커밋별 fixture는 PR #121에서 확인해 주세요.

세희님, orientation 없음/1은 허용하고 기타 방향·손상 EXIF와 비표준/충돌 색정보는 422로 거부하도록 반영했습니다. ICC는 이름 검사 대신 검증된 기준 sRGB 프로파일 2종의 전체 해시로 제한했습니다. 실제 SNS 표본 3개의 기존 확인 결과는 인계로 기록했고 이번에는 합성 입력·Pillow 12.3.0 회귀를 수행했습니다.


## 2591dcd 리뷰 후속 수정 검증

민협님·세희님이 보고한 16비트 회색조 명암 포화와 유형 0·2의 tRNS 누락, 독립 검토의 중복 IHDR 우회를 수정했다. IHDR는 최초·13바이트·정확히 한 번이어야 한다. 16비트 알파 및 tRNS가 있는 유형 0·2는 SOURCE_ALPHA_UNSUPPORTED로 거부하고, 불투명 16비트 회색조와 중복 IHDR는 SOURCE_PNG_INVALID로 거부한다. 모두 HTTP 422다. 불투명 16비트 RGB는 기존 동작을 유지한다.

고정 Pillow 12.3.0에서 실제 JPEG HTTP API 회귀 6개를 추가했다. 수정 전 5개가 HTTP 200으로 잘못 통과했고, 수정 후 올바른 422와 Meta 클라이언트 미생성을 검증했다. 정상 16비트 RGB 사례는 치수·지문과 근사 RGB 픽셀 값까지 확인했다.

최신 Windows·Linux 전체 결과는 각각 1,030 passed, 8 subtests passed이며 실패·제외 0이다. 앞의 1,024개 결과는 이전 2591dcd 기준 기록이다. 실제 실행 명령은 앞과 같고 로그 파일은 review-fixes-windows.log 및 review-fixes-linux.log다.

Pillow==12.3.0을 requirements-runtime.txt로 이관했다. requirements.txt가 공통 runtime을 참조하고, 현 Dockerfile은 두 파일을 함께 복사해 설치한다. 추가한 pydantic 범위는 기존 contracts 패키지 및 #101이 요구하는 범위를 명시한 것이다. #101 병합 시 공통 runtime의 Pillow 행을 보존해야 한다.

현재 Dockerfile의 빌드가 성공했다. 별도 임시 컨텍스트에서 #101 공식 wheel Dockerfile/vendor와 수정된 앱·공통 runtime을 결합해 빌드했고, pip check와 fixture 12개·새 HTTP 회귀 6개·/brief 및 /post 대표 성공 2개가 통과했다. 총 20 passed, 실패·제외 0이며 네트워크 비활성화 실행이다. 기존 wheel 해시는 변경하지 않았다. 이 시험은 #101 코드의 실제 병합이나 배포를 의미하지 않는다.

```sh
python -B -m pytest -p no:cacheprovider -q tests/test_instagram_fixtures.py tests/test_instagram_api.py::test_convert_jpeg_high_bit_depth_and_duplicate_header tests/test_brief_api.py::test_정상_생성 tests/test_post_api.py::test_필요한_칸만_돌려줌
```

기존 정상 JPEG 및 prepare fixture의 응답 계약은 유지되므로 JSON을 재생성하지 않았다. Backend 공동 연동·승인 JPEG/R2/서명 다운로드 검증은 앞서 정리한 대로 담당자 환경 준비 후 진행한다.
