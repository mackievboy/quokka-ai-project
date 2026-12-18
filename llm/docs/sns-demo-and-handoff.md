# SNS 로컬 시연 및 Backend 전달 자료

운영 코드 기준은 PR #121 HEAD e6396df53a0f744e7842e05b658a89a5c39e02e1이다. 이 문서와 새 캡션 벡터는 해당 HEAD 이후 #121에 추가하는 후속 테스트·자료다. 최신 커밋은 PR #121 본문에서 확인한다.

## Backend에 전달할 한 장

| 자료 | 저장소 경로 및 용도 |
| --- | --- |
| API 계약 | llm/docs/sns-publication-api-candidate.md |
| 캡션 고정 벡터 3종 | llm/tests/fixtures/instagram_prepare/caption-vectors.json. 단일 매장의 preview·prepare·Meta 전송 캡션을 같은 고정 문자열 및 SHA-256과 대조 |
| 정상 prepare 응답 8종 | llm/tests/fixtures/instagram_prepare/responses.json. HTTP 상태·헤더·JSON·correlation·기대 소비 정책 |
| 발생 불가 조합 설명 | llm/tests/fixtures/instagram_prepare/availability.json. META_UNKNOWN/null/최종 ID 있음은 현 생산자 경로에서 발생하지 않음 |
| 합성 decoder 검증 5종 | llm/tests/fixtures/instagram_prepare/decoder-negative.json. correlation·타입·누락·미등록 필드·65,536바이트 초과 |
| 실제 JPEG API fixture 3종 | llm/tests/fixtures/sns_jpeg.json. 합성 PNG의 정상 변환·방향 거부·감마 거부 |
| 상세 검증 및 공동 시험 | llm/docs/sns-backend-handoff.md |

기존 파일의 HEAD 고정 링크는 다음과 같다. 새 캡션 벡터와 본 문서는 해당 기준 커밋 이후의 후속 자료다.

- [API 계약](https://github.com/mackievboy/quokka-ai-project/blob/e6396df53a0f744e7842e05b658a89a5c39e02e1/llm/docs/sns-publication-api-candidate.md)
- [정상 prepare fixture](https://github.com/mackievboy/quokka-ai-project/blob/e6396df53a0f744e7842e05b658a89a5c39e02e1/llm/tests/fixtures/instagram_prepare/responses.json)
- [JPEG fixture](https://github.com/mackievboy/quokka-ai-project/blob/e6396df53a0f744e7842e05b658a89a5c39e02e1/llm/tests/fixtures/sns_jpeg.json)

Backend 확인 순서는 JPEG 경로 /instagram/convert-jpeg 연결, JPEG 지문·치수 검증, 승인 자산 저장·서명 다운로드 대조, prepare decoder의 true/false/null 및 ID 보존, 승인/중복 방지·철회·실패 복구 순서다. 실제 Meta 생성·게시를 승인하기 전에는 producer를 Mock transport로 연결한다.

## 캡션 고정 벡터의 사용법

각 벡터의 store를 POST /instagram/preview의 store 및 단일 이미지 POST /instagram/prepare의 stores[0]에 동일하게 사용한다. expected_caption은 수작업으로 고정한 기대 문자열이고 caption_sha256은 해당 문자열의 UTF-8 바이트 지문이다. 날짜는 합성 데이터이며 실제 영업 정보가 아니다.

1. korean_multiline은 한글·이모지·여러 줄 본문과 2개 해시태그를 확인한다.
2. whitespace_without_hashtags는 매장/장소의 공백·개행 정리, 본문 양끝 공백 제거 및 해시태그 없는 결과를 확인한다.
3. utc_with_five_hashtags는 UTC 영업 시각의 KST 표시와 해시태그 최대 5개를 확인한다.

JSON의 개행은 LF다. 문자열 인코딩은 UTF-8이고 Unicode 정규화는 추가하지 않는다. Backend는 preview가 반환한 최종 caption 자체를 승인 대상으로 보존하고, prepare 결과가 동일한지 비교해야 한다. 입력의 공백을 승인 후 임의로 바꾸거나 다른 caption을 성공으로 수용하지 않는다.

캡션 지문만으로 승인을 인증하거나 중복 호출을 차단할 수 없다. account/store/job/revision/SNS attempt, 승인자, JPEG 자산 ID와 두 이미지 지문 및 최종 caption의 영속 binding은 Backend에서 검증한다. 본 벡터의 생산자 동등성 시험은 이 DB 검증을 대신하지 않는다. preview API의 현재 범위에 맞춰 단일 매장만 다룬다.

## 발표용 로컬 시연 순서

llm/에서 Python 3.12·Pillow 12.3.0과 requirements-dev.txt 의존성이 갖춰진 환경을 사용한다. 이 시연은 pytest가 가짜 자격증명·모델 차단·Mock Meta dependency를 설정하는 경로다. 실제 서비스에 /prepare나 /publish를 수동 호출하는 단계는 없다.

현재 작업 PC에서는 기존 Python 3.12 가상환경과 고정 Pillow overlay를 다음과 같이 사용할 수 있다.

```powershell
Set-Location C:/Users/Owner/orca/workspaces/quokka-ai-project/llm-sns-pr/llm
$demoPython = 'C:/Users/Owner/orca/quokka-ai-project/llm/.venv/Scripts/python.exe'
$env:PYTHONPATH = "$env:TEMP/quokka-llm-review-h3kwtj_y/phase1-deps;$pwd/contracts"
```

다른 PC에서는 Python 3.12 가상환경에 llm/requirements-dev.txt를 설치한 뒤 해당 python 실행 경로를 demoPython으로 사용한다. 운영 .env와 실제 서비스 토큰을 시연에 넣지 않는다.

첫 화면에서 캡션 벡터를 열고, 다음 명령으로 preview와 prepare가 같은 고정 문자열을 만들며 preview가 Meta 클라이언트를 만들지 않는 것을 확인한다. prepare의 가짜 요청은 컨테이너 생성 1회와 상태 GET 1회이며 publish 요청은 0회다.

```powershell
& $demoPython -B -m pytest -p no:cacheprovider -v tests/test_instagram_fixtures.py -k caption_fixed_vector
```

두 번째로 정상 JPEG와 방향·감마 거부, 회색조·투명도 및 중복 IHDR 거부를 보여준다. 기존 불투명 RGB의 치수·지문·근사 색상 보존도 같은 경로에서 검증한다.

```powershell
& $demoPython -B -m pytest -p no:cacheprovider -v tests/test_instagram_fixtures.py -k jpeg_fixture
& $demoPython -B -m pytest -p no:cacheprovider -v tests/test_instagram_api.py -k high_bit_depth_and_duplicate_header
```

마지막으로 prepare의 성공, 명시적 거절, 결과 불명, null과 요청 ID 보존을 보여준다. JSON 파일의 response_json과 expected_backend를 함께 표시한다. 이 결과는 모의 Meta 응답에서 발생한 실제 LLM API 응답이다.

```powershell
& $demoPython -B -m pytest -p no:cacheprovider -v tests/test_instagram_fixtures.py -k producer_fixture
```

이 순서는 외부 Meta·모델·R2·DB·VM을 호출하지 않는다. 재현 테스트가 실패하면 단계를 멈추고 기준 HEAD·Python/Pillow·의존성을 확인한다. 실제 API 호출로 대체하지 않는다. 전체 1,030개 회귀는 이미 검증한 e6396df 결과를 사용하고 시연에서는 위 집중 테스트만 수행한다.

## 검증 범위와 전달 문안

운영 코드 변경 없이 고정 벡터·테스트·문서만 추가했다. 기존 Windows·Linux 전체 1,030 passed, 8 subtests passed 결과는 재사용한다. 새 캡션 벡터는 Windows·Linux에서 각각 3 passed, 12 deselected로 통과했다. Windows에서 새 벡터와 기존 fixture·16비트 PNG 거부를 묶은 발표용 집중 시험도 21 passed, 실패·제외 0으로 통과했다. 전체 1,033개를 실행했다고 보고하지 않는다.

빈센트님·찬혁님께 전달할 문안은 다음과 같다.

> LLM 운영 코드 기준은 #121 e6396df입니다. 기존 응답 fixture와 API 계약에 더해 preview·prepare·Meta 전달 caption이 같은 단일 매장 고정 벡터 3종을 준비했습니다. UTF-8 caption 지문도 포함했습니다. Backend에서 승인 시 저장한 최종 caption과 prepare 응답의 동일성, JPEG 자산/원본 지문 및 승인 범위를 묶어 검증해 주세요. 실제 decoder·R2·서명 URL·DB binding 시험은 Backend 기준 HEAD와 환경이 준비되면 함께 확인하겠습니다. 새 벡터의 커밋별 링크는 PR #121 본문에서 확인해 주세요.
