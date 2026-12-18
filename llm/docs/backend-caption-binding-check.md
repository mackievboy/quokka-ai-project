# Backend 캡션 연결 확인

2026-12-18, LLM #121 `f1238474fce98f74ee18d3a294c376411b58047c`의 앱과
Backend #124 `ab0bd39fb6d4f81a873dfbc62affbfd9217171a1`의 읽기 전용 소스로 확인했다.
LLM 이미지는 앞 단계에서 만든 `quokka-llm-wheel-sns:integration-20261218`을 사용했다.

## 결과

LLM preview → prepare → 모의 Meta 요청의 캡션은 기존 고정 벡터 3종 모두 일치했다.
같은 응답을 실제 Backend HTTP adapter·decoder·OwnerInstagram.prepare·PreparationService로
전달한 정상 사례 3종도 고정 문자열과 UTF-8 SHA-256이 일치했다.

| 응답 캡션 | 사례 수 | Backend prepare | 변경 전 plan hash로 approve |
| --- | --- | --- | --- |
| 원문 | 3 | 수용, 고정 지문 일치 | 이 시험에서 게시 승인하지 않음 |
| 끝 공백 1개 추가 | 3 | 수용, preview 지문과 불일치 | INPUT_CHANGED로 거절 |
| LF를 CRLF로 변경 | 3 | 수용, preview 지문과 불일치 | INPUT_CHANGED로 거절 |
| UNAPPROVED 문장 추가 | 3 | 수용, preview 지문과 불일치 | INPUT_CHANGED로 거절 |

이는 정상 응답 3종과 진단용 변경 응답 9종의 관찰 결과다.
변경 응답을 수용한 9종을 승인 캡션 보존 검증의 성공으로 집계하지 않는다.
Backend approve의 기존 plan hash 대조는 작동하며, 실제 무단 게시를 재현한 결과가 아니다.
모든 사례의 publish 호출은 0회다.

## 코드에서 확인한 경계

- `backend/app/services/sns_prepare_response.py`: 응답 식별자·시간·형식 등을 검사하고
  반환된 caption을 PreparedPublication에 넣는다. 저장된 승인 caption과의 대조는 담당하지 않는다.
- `backend/app/services/sns_owner.py`의 prepare 안 accept: 항목·포함 이미지·현재 입력을 검사하지만
  preview에서 미리 확정한 최종 caption 문자열·지문은 대조하지 않는다.
- 같은 파일의 `_preview`: 저장된 plan과 현재 입력 지문을 확인한다. 이는 기존 준비 결과 확인이며
  LLM `/instagram/preview`에서 얻은 caption의 사전 승인·저장 경로는 아니다.
- approve는 준비된 plan hash와 요청 hash를 비교한다. 준비 뒤 계획의 변경을 막는 기존 보호다.
- #124 본문에도 별도 점주 승인 발급과 승인 후 Meta 실행 순서가 미완료라고 명시되어 있다.

따라서 점주 승인 시 최종 caption·JPEG·원본 지문·매장·작업·리비전·SNS 시도를 저장하고,
그 승인 범위와 prepare 결과를 대조하는 실제 Backend 연결은 아직 검증할 수 없다.
이 동작은 Backend·Frontend와 계약 및 호출 순서를 합의한 뒤 Backend 담당자가 구현해야 한다.
LLM에서 승인 DB나 캡션 조립 규칙을 중복 구현하지 않는다.

## 재현 도구와 환경

`llm/scripts/check_backend_caption.py`는 producer와 consumer를 별도 Python 환경에서 실행한다.
producer는 기존 캡션 fixture를 읽어 실제 LLM ASGI 응답을 생성한다.
consumer는 그 응답을 실제 Backend 코드에 전달하고 문자열·지문·변경 응답 수용 여부를 확인한다.

각 격리 환경 안에서 다음 명령을 사용한다. 경로는 해당 환경에 맞게 지정한다.

```sh
python -B /probe.py producer --root /app < /app/tests/fixtures/instagram_prepare/caption-vectors.json > /output/producer.json
python -B /probe.py consumer --root /backend < /output/producer.json > /output/consumer.json
```

이번 producer 종료 코드는 0이다. consumer는 `caption_binding_gap=true`와 결과 JSON을 쓰고
2로 종료하도록 했다. 이는 현재 미연결 경계를 발견했다는 진단값이며 전체 연동 통과가 아니다.
다른 Backend 버전에서 변경 응답이 거절되면 이 기준 버전용 재현의 assertion이 실패할 수 있다.

LLM 컨테이너는 해당 결합 이미지에 tests와 스크립트만 읽기 전용 마운트했다.
Backend는 `quokka-backend-postgres-review:20261217`의 의존성 환경에 #124 소스와
스크립트만 읽기 전용 마운트했다. 두 컨테이너 모두 network none·읽기 전용 파일시스템·
제한 사용자 65534:65534로 실행했다. 시험 출력만 임시 디렉터리에 기록했다.

권한 조회·승인 입력·JPEG 서명·시계 정책·DB 저장은 합성 double이다. 실제 PostgreSQL에 승인·plan을
저장한 시험이 아니며, JWT 인가·JPEG 자산 검증·R2 저장·실제 Meta 호출도 검증하지 않았다.
LLM·Backend 운영 코드, 계약, 기존 fixture는 수정하지 않았다.

Backend 전달 사항: 미리 확정한 caption과 다른 응답을 거절하는 회귀 9종을 추가하고,
실제 승인 발급/저장 경로가 연결되면 같은 벡터로 DB 저장값까지 공동 검증한다.
리뷰 대상은 Backend 유찬혁, Frontend 채윤휘빈센트, LLM 김현경이다.
