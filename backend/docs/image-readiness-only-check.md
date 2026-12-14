# 16시 읽기 전용 Image 후보 점검

#69의 [Image 인계](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7686653061)를
소비하는 Backend 전용 도구다. 기존 `check_image_ready.py`/`ReadbackValidation`의 personal-live 검사는
변경하지 않는다. 새 도구는 인증된 **GET `/stores/{scope}/readyz` 한 건**만 수행하고 생성 준비를 주장하지 않는다.

## 인계 후보와 무결성

| 항목 | 고정 승인값 |
|---|---|
| 엔진 | X-050-rc1 |
| 엔진 SHA-256 | `5eea8af7e9a71d29cc059d9f039fe04aa37e6e53988f1d32b794d522b0f9371b` |
| 런타임 | x051-readyz-only-rc1 |
| release.json SHA-256 | `10d1f1b9599830c431c90b1214816f4e7b6a69181446e62c53d54989029a0b44` |
| 인계 ZIP | x051-readyz-only-rc1.zip, 11,177바이트 |
| ZIP SHA-256 | `724b2450a05ff3448c526638650f8b43837b4afea14dba361cb5cb4b244a2c37` |

위 값은 응답에서 학습하지 않는다. 새 후보로 바뀌면 패키지·생산자·소비자 검토를 다시 한다.
CLI는 ZIP 길이/전체 digest, release.json digest, 전이 engine policy를 포함한 manifest 파일들을 검증한 뒤
Image의 `readiness_contract.check_readiness()`만 불러온다. 서버 파일도 해시는 확인하지만 import/기동하지 않는다.
ZIP은 임시 ignored 디렉터리에 안전하게 풀며, 경로 이탈·심볼릭 링크·중복/과대 엔트리를 거절한다.
로드된 다른 후보의 `release_pin` 모듈도 재사용하지 않는다. 임시 패키지는 검사 종료 후 제거한다.

이번 수신에서는 GitHub asset digest·동봉 체크섬·ZIP CRC도 대조했다. 실제 인증정보는 포함되지 않았다.
검증 패키지를 내려받거나 서버/프록시를 기동하는 기능은 이 CLI에 없다.

## 실제 시험 전에 필요한 준비

- Image: 승인 Mac에서 읽기 전용 후보를 기동하고 준비 완료를 알린다. Backend 도구는 Mac·Docker·계정·
  구매 크레딧·기존 RC2 생성 조건을 변경하지 않는다.
- Infra: 승인 SSH 포워딩/HTTPS 경로와 호스트명·CA, 시험 시간용 서비스 Bearer 파일·만료 시각을 인계한다.
  포워딩을 쓰더라도 TLS 호스트명/인증서 검증을 끄거나 다른 호스트명으로 임의 치환하지 않는다.
- Backend/Image/Infra: 실제 승인 시험 매장 UUID↔scope와 위 pin을 동일하게 대조한다. fixture나 예시 값을
  승인 없이 실제 시험 설정으로 채택하지 않는다. 서비스 토큰과 점주 JWT도 구분한다.
- 실제 기동·연결 대상·실행 범위의 확인 후 한 번 호출한다. 사전 테스트 통과를 실행 승인으로 확대하지 않는다.

설정은 저장소 밖의 접근 통제된 JSON 파일로 전달한다. 토큰은 별도 제한 파일에 두며 명령행·Git·PR·
공유 채팅·로그에 원문을 넣지 않는다. 설정은 실행 중 교체하지 않도록 관리한다.

| 프로필 키 | 값 |
|---|---|
| origin | 승인된 HTTPS 기본주소. query/userinfo 금지 |
| ca_file | 승인 CA 인증서 파일의 절대 경로 |
| token_file | 서비스 Bearer만 있는 파일의 절대 경로 |
| token_expires_at | 발급자가 확인한 timezone-aware 만료 시각. 파일 값으로 토큰을 연장하지 않음 |
| store_id, scope | 승인 UUID↔scope. scope는 소문자 영숫자/하이픈, 최대 32자 |
| engine_version, engine_sha256 | 위 고정 엔진 값 |
| runtime_revision, runtime_sha256 | 위 고정 런타임 값 |
| timeout_seconds, connect_seconds | Infra와 확인한 양수 예산. 연결 예산은 전체 이하 |
| max_response_bytes | Infra와 확인한 응답 바이트 상한 |

추가/중복 키·상대 인증 파일 경로·잘못된 pin·만료 토큰은 실패한다. .env나 다른 설정 파일을 탐색하지 않는다.
오류 원문·설정 경로·origin·scope·토큰은 CLI 오류 출력에 포함하지 않는다.

## 실행

Python 3.12와 기존 Backend 의존성을 사용한다. Image 서버 requirements를 Backend에 설치하지 않는다.

```text
python -B backend/scripts/check_image_readiness_only.py --profile <private-profile.json> --approved-package-zip <approved-x051-readyz-only-rc1.zip>
```

실제 시험의 origin·매장 매핑·CA·서비스 토큰·유효 시간은 비공개 인계로 맞춘다. 인계된 값은 이 문서에
기록하지 않는다. 위 명령은 실행 방법이며 실제 환경의 readiness GET 성공 기록이 아니다.
도움말 조회는 네트워크·패키지 import·DB·서버 기동을 수행하지 않는다.

## 전송·응답·출력 경계

Backend wrapper는 승인된 Image helper가 지정한 **한 번의 scope GET**만 실제 `ServiceHTTP`에 전달한다.
POST·다른 scope·다른 인증/pin·반환 상태 검사 완화·두 번째 호출·HTTP 없는 성공 반환은 거절한다.
코드가 허용하는 요청 헤더는 네 bind pin과 서비스 Bearer이며, 두 runtime pin은 응답 대조 전용이다.

기존 ServiceHTTP의 TLS/호스트명·토큰 만료·크기 상한·Content-Length 검사와 여섯 응답 pin 검사를 사용한다.
redirect·환경 proxy·cookie·자동 재시도는 사용하지 않는다. 전체 시간은 helper 실행도 포함하며 timeout/cancellation을
다른 호출이나 생성 POST로 우회하지 않는다. helper가 본 응답도 보존된 실제 HTTP 결과와 대조한다.

본문은 아래 JSON 값과 정확히 같아야 하고 세 false 값은 불리언이어야 한다(정수 0 거절).

```json
{
  "status": "ready",
  "mode": "readiness-only",
  "engine_version": "X-050-rc1",
  "new_generation_admission": false,
  "generation_ready": false,
  "simulated_transport": false
}
```

성공 출력은 검사별 boolean뿐이다. `readiness_only=true`, `generation_ready=false`를 함께 기록한다.
개인정보·원시 응답·토큰·scope는 출력하지 않는다. 이 결과는 인증·읽기 바인딩 증빙이며 실제 이미지 생성 준비,
작업 접수/회수/저장·공개·SNS 게시 또는 기존 RC2 호환성 증빙이 아니다.

## 검증과 한계

- `backend/scripts/check.py`: Backend 전체 **533개**, ComfyUI Mock **7개**, pip check 통과.
- 새/기존 점검기 선택 회귀: **29개** 통과. 여섯 pin 누락/중복/불일치, 만료, 잘못된 mode/boolean,
  생성 준비 주장, 401/409/5xx/redirect, Content-Length 불일치, 과대/중복 JSON, timeout/cancel,
  helper의 추가/잘못된 요청 차단, private profile·ZIP/import cache·오류 비노출을 확인했다.
- 승인된 실제 ZIP의 helper·메모리 ASGI 앱과 Backend CLI/ServiceHTTP를 Python 3.12에서 연결했다.
  합성 ID/토큰/CA 프로필로 인증 GET 1건, 여섯 응답 pin, 서버 응답 no-store와 안전한 요약을 확인했다.
  소켓 서버·SSH·실제 HTTPS·Docker·LLM·R2·DB는 실행하지 않았다.
- 실제 Mac 기동·CA/호스트명 TLS handshake·실제 토큰/매장 매핑은 16시 공동 점검에서 별도 확인해야 한다.
  ASGI 시험은 Backend의 기존 Starlette 환경이며 Image Mac의 패키지 설치·실제 실행 검증을 대신하지 않는다.
- 별도 PC 사전 점검에서 인계된 CA·SSH 호스트 키 지문 일치, 기존 계정의 SSH 인증 및 임시 로컬
  포워딩 허용을 확인했다. 당시 VM의 대상 포트는 미리스닝이었고 임시 포워딩은 종료했다.
  Mac 역방향 터널 기동 후 loopback 제한과 실제 TLS를 다시 확인해야 한다. HTTP 요청은 보내지 않았다.
- 기존 배포/공통 계약/Image 코드·worker·SQL·의존성·공유 환경은 변경하지 않았다. 로그/수신 ZIP/메모리
  probe는 ignored `backend/.venv/`에 보존했다. 첫 시험의 UUID import 누락을 보완하고 선택 회귀를 다시 통과했다.

전체 회귀: `python -B backend/scripts/check.py`.
선택 회귀: `cd backend` 후 `python -B -m unittest discover -s tests -p "test_image_read*.py" -v`.

## 함께 확인한 다른 PR의 후속

열린 PR 20개를 확인한 시점의 분류다. #84의 v6z6 소비 어댑터·#83의 통합 검증 자료는 이미 분리했다.
#73 비-200 게시 오류의 구조화된 증빙 소비는 미전송 허용 code/상태 전이 합의가 필요하고,
#82 신청은 일회성 참조 방향에 Infra가 동의했지만 키·TTL·보관·승인·역할 상세가 남았다.
#81 지도 QA는 승인 대상/회차·좌표/계정 인계와 DB 대상 대조가 선행된다. 미정 값을 임의로 구현하거나
공유 DB 데이터를 준비하지 않고, 16시 시험에서 바로 필요한 Backend 점검 소비 경계를 먼저 마련했다.
