# Backend R2 읽기 자격증명 발급 클라이언트

2026-12-07. [PR #20의 Backend 검증 기준](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7406563987)과 [Infra 동의](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7406672920), PR #50 읽기 발급기를 소비하는 독립 Backend 구현이다. 기본 앱·공개 API에 자동 연결하지 않는다.

## Infra에 전달할 Backend 설정

| 환경변수 | 공급할 값 |
|---|---|
| `R2_ISSUER_URL` | Infra와 합의한 내부 HTTPS URL 전체. 경로는 `/internal/r2/temporary-credentials` |
| `R2_ISSUER_CA_CERT` | 컨테이너에서는 `/run/secrets/r2-issuer-ca.crt` |
| `R2_ISSUER_SERVICE_BEARER` | Backend 전용 서비스 토큰 원문. `Bearer ` 접두사는 제외 |

CA 인증서를 위 경로에 읽기 전용으로 마운트하고 Backend 실행 사용자에게 읽기 권한을 부여한다. 로컬 Windows에서는 해당 PC의 절대 인증서 경로를 지정한다. 실제 주소·토큰·인증서 내용은 Git/PR/로그에 기록하지 않는다. R2 상위 secret은 발급기에서만 관리한다. Backend는 반환받은 임시 자격증명만 사용한다.

`app/core/r2_issuer.py`의 `load_r2_issuer_settings()`는 명시적 호출 시 기존 `.env` 로딩 방식을 사용하며 프로세스 환경변수가 우선한다. `.env` 문자열 보간은 하지 않는다. 필수 설정 누락·잘못된 URL/토큰·상대 CA 경로를 거부한다. import 시 환경변수·인증서·HTTP client를 읽거나 생성하지 않는다.

CA는 client 진입 시 별도 스레드에서 로드한다. 파일 누락·파싱 실패는 안전한 `client_error`로 처리하고 공개 CA나 검증 해제로 대체하지 않는다. 인증서와 URL 호스트명을 검증하며 환경 proxy/CA 설정·redirect·자동 재시도를 사용하지 않는다. 공급자의 cookie도 저장/전달하지 않는다.

## 사용과 책임

```python
from app.core.r2_issuer import load_r2_issuer_settings
from app.services.r2_issuer import R2IssuerClient

settings = load_r2_issuer_settings()
async with R2IssuerClient(settings) as issuer:
    # 먼저 서버에서 매장·자산 소속·공개 적격·현재 참조를 확인한다.
    credentials = await issuer.issue_read(store_id, asset_id, remaining_seconds=2.0)
    # 내부 R2 reader에만 전달한다. print/log/공개 JSON 직렬화는 하지 않는다.
```

호출자는 lifespan에서 client를 한 번 열어 재사용하고 종료 시 닫을 수 있다. `issue_read()`는 canonical 소문자 하이픈 UUID 두 개를 받아 `store_id`, `asset_id`, `content_type=image/jpeg`, `purpose=relay_read`만 보낸다. bucket/object_key/actions/TTL을 임의 입력받거나 업로드 권한을 요청하지 않는다.

200 응답의 다섯 필드 `object_key/access_key_id/secret_access_key/session_token/expires_at`을 확인한다. 키는 호출자가 지정한 UUID로 계산한 `stores/<store_uuid>/thumbnails/<asset_uuid>.jpg`와 정확히 같아야 한다. 자격증명은 빈값·공백/제어문자·과도한 길이를 거부하고 불투명 값으로 취급한다. 상위 서명 키 없이 세션 토큰의 실제 R2 권한을 검증했다고 주장하지 않는다. 모르는 응답 필드는 제외한다.

`expires_at`은 timezone이 명시된 UTC RFC 3339(`Z` 또는 `+00:00`)여야 한다. 전체 본문 수신 후 현재 시각과 비교해 **잔여 30초 이하 또는 120초 초과**이면 사용하지 않는다. 시계 오차 허용·만료 연장은 추가하지 않았다. 실제 환경에서 양쪽 시각 동기화·왕복 지연을 확인해 후속 합의한다.

기본 호출 상한 2초는 헤더·본문 수신을 포함한다. 후속 coordinator는 최초 발급·만료 재발급의 **누적 2초 예산**과 이미지 전체 15초의 남은 시간을 계산해 `remaining_seconds`로 전달해야 한다. 각 호출은 그 값과 설정 2초 중 작은 값을 사용한다. 새 발급을 할 때마다 누적 예산을 초기화하면 안 된다.

64KiB 수신 상한과 연결 pool 기본 5개(설정 상한 20개)는 이 client의 로컬 자원 제한이며 서비스 전체 할당량·작업 concurrency 정책이 아니다. Content-Length를 신뢰하지 않고 실제 수신 바이트를 확인한다. JSON/UTF-8 오류, 중복 key, 비JSON 값, 압축 응답, 필수값/키/만료 오류를 거부한다.

## 오류와 비노출

`R2IssuerError`는 고정 메시지·내부 `kind`·관측한 `http_status`만 제공한다. 공급자 오류 본문은 읽거나 전달하지 않는다.

| kind | 의미 |
|---|---|
| `invalid_request` | 사전 UUID/예산 검증 실패 또는 발급기 400 |
| `authentication_failed` | 발급기 서비스 인증 401. 사용자 로그인 오류가 아님 |
| `scope_forbidden` | 발급기 403. 자산 없음·공개 철회 판정이 아님 |
| `unavailable` | 발급기/프록시 5xx |
| `http_error` | 그 외 HTTP 상태. redirect/retry하지 않음 |
| `invalid_response` | 200 본문 형식·크기·필수값·키·만료 검증 오류 |
| `timeout` | 호출/잔여 예산 초과 |
| `connection_error` | TLS/연결/전송 실패 |
| `client_error` | CA·client 초기화/수명주기/예상 밖 로컬 오류 |

설정·자격증명 repr과 오류에 비밀값을 포함하지 않는다. HTTP 디버그·APM·프록시에서 Authorization·발급 응답 원문을 수집하지 않도록 실행 환경도 구성해야 한다. 결과는 서버 내부 전용이며 repr 보호만으로 임의 직렬화까지 막지는 않는다.

블록 안의 원래 오류·timeout·취소는 종료 실패로 덮지 않는다. 원래 오류가 없을 때만 종료 실패를 `client_error`로 변환한다. 호출자 취소는 전파하고 응답 스트림을 닫는다. client 자체는 캐시·만료 재발급·재시도를 수행하지 않는다.

후속 공개 중계는 발급 401/403·형식 오류·장애를 기존 합의의 안전한 503/no-store로 변환해야 한다. 실제 공개 자격 없음·철회만 404로 처리한다. 현재는 중계 Router가 없으므로 이 문서의 공개 오류·캐시 규칙은 구현 완료 상태가 아니다.

## 검증과 다음 연결

- Backend 작업 폴더에서 `python -B -m unittest discover -s tests -p 'test_r2_issuer*.py' -v`: 신규 25개 통과.
- Repository root: `python -B backend/scripts/check.py`: PR based on main `d45e7bf` passed Backend 302 tests, ComfyUI Mock 7 tests and pip check. The existing TestClient deprecation warning remains.
- MockTransport로 요청·키·만료 경계·응답 바이트·오류 비노출·timeout/취소·동시 호출 분리·cookie 차단·설정 로딩을 검증했다.
- 로컬 루프백 HTTPS 서버와 실행 시 생성한 합성 CA/서버 인증서를 사용해 신뢰 CA+호스트명 성공, 신뢰하지 않는 CA·호스트명 불일치 거부를 검증했다. 테스트 서버·인증서·키는 종료/정리한다.
- PR #50의 `77f7b4f` 발급기 소스를 메모리 모듈로 실행하고 합성 설정·ASGITransport로 Backend 소비자의 요청·키·만료 처리 호환성을 확인했다. 이 검사는 실제 TLS/R2 권한 검증과 구분한다.
- 공유 VM의 실제 주소·개발 CA·서비스 Bearer·R2 객체를 사용한 검증과 이미지 반환은 수행하지 않았다. Infra의 검증 보고와 Backend 실행 성공을 구분한다.

실제 연결은 CA/비밀 설정 주입 → Backend 발급 호출 → 승인된 R2 endpoint/개발 버킷에서 테스트 JPEG 읽기 → 매 요청 공개 자격·현재 참조를 확인하는 이미지 중계 순서다. R2 reader·자격증명 캐시·자산 참조·DB/RLS·공개 DTO·Router는 이번 독립 클라이언트 구현에 포함하지 않았다. 공통 계약/공용 파일/다른 pipeline 변경이 필요하면 별도 범위 협의 후 진행한다.
