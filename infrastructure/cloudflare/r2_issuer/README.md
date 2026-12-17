# 개발용 R2 임시 자격증명 발급기

`POST /internal/r2/temporary-credentials`의 첫 개발 구현이다. Backend가 매장·자산 관계와 공개 적격을 확인한 뒤 호출한다. 발급기는 UUID 두 개와 `content_type`, `purpose`를 검증해 개발 버킷 `quokka-dev-store-thumbnails`의 단일 키를 구성한다. 이 단계의 허용 형식은 `image/jpeg`이며 `relay_read`에만 `GetObject`를 120초 동안 허용한다. 계약에 정의된 `upload`는 이 구현에서 `403`을 반환한다.

설정은 프로세스 환경으로 공급한다. `R2_ISSUER_ACCOUNT_ID`에서 승인된 계정의 S3 호스트를 구성하고, `R2_ISSUER_PARENT_ACCESS_KEY_ID`와 `R2_ISSUER_PARENT_SECRET_ACCESS_KEY`로 로컬 서명한다. `R2_ISSUER_SERVICE_BEARER`로 Backend 서비스 호출을 인증한다. 세 인증값은 로컬 검증에서는 합성값을 사용하고, 개발 환경에서는 발급 서비스의 별도 비밀 설정으로 공급한다.

## 로컬 확인

저장소 루트의 Python 3.12 환경에서 실행한다.

```powershell
python -m pip install -r infrastructure/cloudflare/r2_issuer/requirements.txt httpx==0.28.1
python -m unittest discover -s infrastructure/cloudflare/r2_issuer/tests
```

단위 검증은 서비스 인증, 발급 범위, JWT 서명·만료, 입력 오류·발급 장애 응답을 합성값으로 확인한다. 로컬 HTTP 확인에는 위 환경변수를 합성값으로 설정하고 루프백에서 실행한다.

```powershell
python -m uvicorn infrastructure.cloudflare.r2_issuer.app:create_app --factory --host 127.0.0.1 --port 8081 --no-access-log
```

실제 권한 확인은 개발 버킷의 테스트 JPEG를 대상으로 발급 API가 돌려준 자격증명을 사용한다. 대상 키 읽기, 다른 키 조회·쓰기 거부, 만료 후 접근 거부를 검증한다. [PR #20 발급 합의](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7406672920) · [Cloudflare R2 로컬 서명](https://developers.cloudflare.com/r2/examples/authenticate-r2-temp-credentials/#generate-locally-client-side-signing)

## 공유 개발 VM

별도 Compose 프로젝트의 발급기를 기존 `quokka-backend-dev_default` Docker 네트워크에 연결한다. 서비스 URL은 `https://r2-issuer:8443/internal/r2/temporary-credentials`다. Docker 호스트 포트 게시와 공개 프록시 경로는 구성하지 않는다.

배포 파일이 있는 VM 디렉터리에서 실행한다.

```sh
bash vm.sh prepare
bash vm.sh start
bash vm.sh verify
```

`prepare`는 이미지를 빌드하고 `~/.config/quokka-r2-issuer/tls`에 개발 전용 CA 인증서와 DNS SAN이 `r2-issuer`인 서버 인증서를 생성한다. 인증서는 90일 유효하다. CA 서명 키는 생성 중에만 사용한다. 재발급 시 새 CA 인증서를 Backend에 배포해야 한다.

`start`는 첫 실행에 개발 R2 Account ID와 개발 버킷 전용 S3 키 쌍을 대화형으로 받는다. 읽기 발급 서비스는 개발 버킷에 범위를 제한한 Object Read 상위 토큰을 사용한다. 내부 서비스 Bearer를 별도로 생성하고 설정은 권한 `0600`의 `issuer.env`에 보관한다. Backend에는 CA 인증서와 서비스 Bearer를 별도의 비밀 설정으로 전달한다. R2 상위 자격증명은 발급기에만 공급한다.

`verify`는 기존 Backend 컨테이너에서 내부 DNS와 HTTPS를 사용해 신뢰하지 않는 인증서와 잘못된 호스트명 거부, 인증 없는 `401`, 인증된 `200`, `no-store`, 반환 키와 만료 시각을 확인한다. 다른 Backend 컨테이너는 `bash vm.sh verify CONTAINER`로 지정한다. `bash vm.sh stop`은 발급기 Compose 프로젝트를 내린다.

## Backend 발급 클라이언트 설정

| 환경 변수 | 값 |
| --- | --- |
| `R2_ISSUER_URL` | `https://r2-issuer:8443/internal/r2/temporary-credentials` |
| `R2_ISSUER_CA_CERT` | `/run/secrets/r2-issuer-ca.crt` |
| `R2_ISSUER_SERVICE_BEARER` | 환경별 서비스 토큰 원문 |

VM 배포 디렉터리의 `bash backend-vm.sh prepare`로 Backend 전용 환경 파일과 CA 사본을 `~/.config/quokka-backend-dev/r2-issuer`에 준비한다. Compose 병합 순서는 기본 파일, 기존 공개 조회 설정, `compose.backend-r2.yaml`이다. 마지막 파일에는 `QUOKKA_R2_BACKEND_CONFIG`로 해당 디렉터리를 전달한다. 이 설정은 Backend에 서비스 Bearer를 전달하고 CA를 읽기 전용으로 마운트한다. 토큰이나 CA를 교체할 때는 `prepare`를 다시 실행하고 Backend 컨테이너에 적용한다.

`bash backend-vm.sh verify BASE_COMPOSE [OVERRIDE ...]`는 병합 설정을 검증하고 일회성 Backend 컨테이너에서 내부 발급 API를 호출한다.

## 신규 광고 작업 결과 저장

`POST /internal/r2/ad-job-credentials`는 인증된 v6z6 Backend 워커의
`store_id`, `job_id`, `revision`, SNS·랜딩 최초 `dispatch_ids`, `object_keys`를
검증한다. Backend는 승인된 작업의 DB 레코드에서 dispatch ID를 읽는다. 발급기는
동일 규칙으로 결과 키 8개를 재계산하고 전체가 일치할 때만
`quokka-dev-ad-results`에서 해당 키의 `PutObject`·`GetObject`를 허용하는
120초 임시 자격증명을 발급한다. 응답에는 `Cache-Control: no-store`를 적용한다.

작업 발급을 활성화하려면 기존 발급기 `issuer.env`에 아래 세 값을 함께 공급한다.

| 환경 변수 | 값 |
| --- | --- |
| `R2_JOB_ISSUER_PARENT_ACCESS_KEY_ID` | 개발 결과 버킷에 한정한 Object Read & Write 토큰의 S3 Access Key ID |
| `R2_JOB_ISSUER_PARENT_SECRET_ACCESS_KEY` | 같은 토큰의 S3 Secret Access Key |
| `R2_JOB_ISSUER_SERVICE_BEARER` | v6z6 워커 전용 요청 인증값 |

읽기 발급과 별도의 상위 토큰 및 Bearer를 사용한다. 상위 토큰은 발급기에 보관하고,
워커에는 전용 Bearer와 HTTPS CA를 전달한다. 설정이 적용된 발급 서비스와 동일한
내부 네트워크에서 [v6z6 프로필의 `r2.issuer` 항목](../../../backend/docs/v6z6-native-runtime.md)을
사용한다.

## 점주 JPEG 원본 발급

원본은 개발 전용 비공개 버킷 `quokka-dev-owner-sources`에 저장한다.
두 발급 경로 모두 JSON으로 정규 UUID 문자열 `store_id`와 `asset_id`만 받는다.
발급기는 이 값으로 `stores/{store_id}/sources/{asset_id}.jpg`를 구성한다.

| POST 경로 | 호출 주체 | 임시 권한 |
| --- | --- | --- |
| `/internal/r2/owner-source-upload-credentials` | 관리 API | 단일 키 `PutObject`, `GetObject` |
| `/internal/r2/owner-source-read-credentials` | 관리 API 또는 원본 조회 워커 | 단일 키 `GetObject` |

발급기는 120초 동안 유효한 자격증명을 `Cache-Control: no-store`와 함께 반환한다.
`ListObjects`, `DeleteObject`, 다른 객체 키와 버킷 접근은 발급 범위에서 제외한다.
점주 권한 확인과 원본 ID 결정은 #115의 관리 API 및 워커의 DB 조회가 담당한다.
발급 API는 기존 내부 HTTPS 네트워크에서 서비스 Bearer로만 호출한다.
업로드의 덮어쓰기 방지는 #115 저장소가 서명하는 `If-None-Match: *` 조건부 PUT으로 적용한다.

원본 발급을 활성화하려면 발급기 `issuer.env`에 아래 네 값을 함께 공급한다.

| 환경 변수 | 값 |
| --- | --- |
| `R2_OWNER_SOURCE_ISSUER_PARENT_ACCESS_KEY_ID` | 원본 버킷에 한정한 Object Read & Write 토큰의 S3 Access Key ID |
| `R2_OWNER_SOURCE_ISSUER_PARENT_SECRET_ACCESS_KEY` | 같은 토큰의 S3 Secret Access Key |
| `R2_OWNER_SOURCE_ISSUER_UPLOAD_BEARER` | 관리 API 서비스 Bearer |
| `R2_OWNER_SOURCE_ISSUER_READ_BEARER` | 워커 서비스 Bearer |

다른 발급 기능과 상위 키 및 Bearer를 분리한다. 공개 도메인과 `r2.dev`를 비활성화한
비공개 버킷을 사용하고, 상위 토큰은 발급기에 보관한다.

### PR #115 런타임 연결

관리 API와 워커는 저장소 루트에서 `docker build -f backend/Dockerfile.v6z6 -t <tag> backend`로
빌드한다. 이미지가 `/app/app/owner_source_storage.py`, 해시가 고정된 JPEG 검증 wheel,
워커 실행 스크립트를 포함한다. 아래 환경 변수를 각 런타임에 공급한다.

| 환경 변수 | 값 |
| --- | --- |
| `MANAGEMENT_DATABASE_URL` | 관리 API의 제한된 관리 계정 DSN |
| `OWNER_SOURCE_DATABASE_URL` | 워커의 작업 범위 원본 조회 계정 DSN |
| `OWNER_SOURCE_STORAGE_FACTORY` | 관리 API에 `app.owner_source_storage:create_management_storage` |
| `OWNER_SOURCE_RESERVATION_SECONDS` | Backend 리뷰에서 제안한 업로드 예약 시간 `600`초 |
| `OWNER_SOURCE_ISSUER_ORIGIN` | `https://r2-issuer:8443` |
| `OWNER_SOURCE_ISSUER_CA_CERT` | 마운트한 내부 발급기 CA의 경로 |
| `OWNER_SOURCE_R2_ENDPOINT` | `https://<account_id>.r2.cloudflarestorage.com` |
| `OWNER_SOURCE_ISSUER_UPLOAD_BEARER` | 관리 API에 공급할 업로드 Bearer |
| `OWNER_SOURCE_ISSUER_READ_BEARER` | 워커에 공급할 조회 전용 Bearer |

관리 API의 다운로드와 워커의 다운로드는 읽기 전용 자격증명을 사용한다. 워커 연동 시
`create_worker_read_storage()`로 저장소를 열고, DB에서 권한이 확인된 작업의 원본을
`fetch`로 조회한다. 관리 API에는 워커 Bearer를 주입할 필요가 없다.
활성화 전 테스트 객체로 조건부 PUT과 GET을 확인하고, 다른 키·삭제·목록·조회 전용
자격증명의 쓰기·만료 자격증명이 R2에서 거절되는지 확인한다.

## SNS 게시용 JPEG 저장과 서명 GET URL

Backend는 게시 준비 직전에 `POST https://r2-issuer:8443/internal/r2/publish-jpeg-get-url`을
호출한다. 기존 내부 발급기 CA로 HTTPS 호스트명을 검증한다. 호출마다 현재 게시 권한과
승인 레코드를 확인하고, 승인된 게시용 JPEG의 자산 ID와 SHA-256을 서버에서 읽는다.
이 값은 SNS 최종 PNG 또는 앱 썸네일의 ID와 해시와 별개다.

발급기 설정은 다음 세 값을 함께 공급해 활성화한다.

| 환경 변수 | 값 |
| --- | --- |
| `R2_PUBLISH_JPEG_ACCESS_KEY_ID` | `quokka-dev-sns-publish-jpegs`에 한정한 Object Read 토큰의 S3 Access Key ID |
| `R2_PUBLISH_JPEG_SECRET_ACCESS_KEY` | 같은 토큰의 S3 Secret Access Key. 발급기에만 주입 |
| `R2_PUBLISH_JPEG_LOCK_API_TOKEN` | 해당 Cloudflare 계정의 `Workers R2 Storage Read` API 토큰. 발급기가 게시 버킷의 잠금 정책을 조회할 때만 사용 |
| `R2_PUBLISH_JPEG_APPROVAL_SECRET` | Backend와 발급기에만 주입하는 별도의 HS256 키. 32바이트 이상의 무작위 문자열 |
| `R2_PUBLISH_JPEG_WRITE_ACCESS_KEY_ID` | 게시 버킷에만 한정한 별도 Object Read & Write 토큰의 S3 Access Key ID |
| `R2_PUBLISH_JPEG_WRITE_SECRET_ACCESS_KEY` | 같은 쓰기 토큰의 S3 Secret Access Key. 발급기에만 주입 |
| `R2_PUBLISH_JPEG_UPLOAD_BEARER` | 게시 JPEG 생산자와 내부 발급기에만 주입하는 별도의 Bearer |

### Backend 인증과 요청

`Authorization: Bearer <approval-jwt>`와 `Content-Type: application/json`을 사용한다.
승인 레코드에서 생성한 아래 본문과 같은 값을 JWT에도 넣는다. JWT는 HS256, `iss`는
`quokka-backend-sns`, `aud`는 `quokka-r2-publish-jpeg`다. `iat`와 `exp`는 UTC Unix
초 정수이며 유효시간은 최대 60초다. 기존 썸네일·광고 작업·원본 발급 Bearer와 분리한다.

```json
{
  "approval_id": "00000000-0000-4000-8000-000000000001",
  "store_id": "00000000-0000-4000-8000-000000000002",
  "asset_id": "00000000-0000-4000-8000-000000000003",
  "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

아래 예시에서 `payload`는 로그인 사용자의 입력 대신 서버가 읽은 승인 레코드로 구성한다.
`jwt`는 PyJWT 모듈이다.

```python
now = int(time.time())
proof = jwt.encode(
    {**payload, "iss": "quokka-backend-sns", "aud": "quokka-r2-publish-jpeg",
     "iat": now, "exp": now + 60},
    os.environ["R2_PUBLISH_JPEG_APPROVAL_SECRET"],
    algorithm="HS256",
)
response = await issuer_client.post(
    "https://r2-issuer:8443/internal/r2/publish-jpeg-get-url",
    json=payload,
    headers={"Authorization": f"Bearer {proof}"},
)
response.raise_for_status()
result = response.json()
```

`issuer_client`는 발급기 CA로 검증하는 내부 HTTPS 클라이언트다. 토큰·응답 본문·URL은
로그에 남기지 않는다. 현재 승인 검사는 Backend가 담당하므로 취소나 권한 회수 뒤에는
새 토큰을 만들지 않는다. 같은 승인 자산에 재발급이 필요하면 현재 승인부터 다시 확인한다.

### 응답과 저장소 계약

발급기는 본문과 JWT의 승인 ID·매장 ID·JPEG 자산 ID·SHA-256이 일치하는지 확인한다.
### 저장 요청

생산자는 승인된 JPEG 바이트를 `POST https://r2-issuer:8443/internal/r2/publish-jpeg-store`에
전송한다. `Authorization: Bearer <R2_PUBLISH_JPEG_UPLOAD_BEARER>`,
`X-Publish-Approval: <승인 JWT>`, `Content-Type: image/jpeg`를 지정한다.
본문은 8,000,000바이트 이하의 JPEG 원본 바이트이며 URL·버킷·키를 요청에서 지정할 수 없다.
저장 키와 기대 SHA-256은 승인 JWT로 확정한다.

발급기는 대상 키에만 적용되는 `PutObject` 세션을 쓰기 토큰으로, `GetObject` 세션을
읽기 토큰으로 각각 발급한다. 두 세션은 120초 후 만료되며 발급기 내부에서만 사용한다.
`If-None-Match: *`를 포함해 PUT에 서명하고, 인증 GET으로 MIME·길이·바이트 SHA-256을
대조한다. 이미 존재하는 동일 키의 `412` 또는 Bucket Lock의 `409`에서도 일치하는 바이트를
읽은 경우에만 저장 성공으로 응답한다. URL 발급 직전에도 별도의 단일 키 읽기 세션으로 재검증한다.

성공 응답은 `200`과 `approval_id`, `store_id`, `asset_id`, `sha256`, `object_key`다.
미인증·만료는 `401`, 크기 초과는 `413`, MIME이나 인코딩 불일치는 `415`, 누락 또는
바이트 불일치는 `409`, R2 호출 실패는 `503`이다. 30분 다운로드 URL은 기존
`/internal/r2/publish-jpeg-get-url`에 승인 proof를 제출해 별도로 받는다.

### 게시 객체 교체 방지

대상 버킷 `quokka-dev-sns-publish-jpegs`는 비공개로 운영하며 `stores/` 접두사에 1일
Bucket Lock 규칙이 적용되어 있다. 서명 URL을 발급할 때마다 발급기는 인증된 R2 GET으로
JPEG의 SHA-256을 대조하고, [Bucket Lock Rules API](https://developers.cloudflare.com/api/r2/buckets/locks/methods/get/)에서
현재 활성 정책을 다시 읽는다. 기간제(`Age`) 잠금은 **같은 인증 GET**의 R2 시스템
`Last-Modified`에 규칙의 기간을 더해 판단한다. 고정 날짜(`Date`)와 무기한(`Indefinite`)
규칙은 적용되는 접두사의 정책값으로 판단한다. 요청 본문이나 사용자 지정 객체 메타데이터의
잠금 기한은 사용하지 않는다.

URL 발급 직전 시각 기준으로 확인된 보호 기간이 30분을 포함할 때만 기존 1,800초 서명을
반환한다. 적용 규칙이나 유효한 기한을 확인할 수 없거나 남은 시간이 30분 미만이면
`409 PUBLISH_JPEG_PROTECTION_INSUFFICIENT`다. 정책 조회용 토큰이 없거나 Cloudflare
조회가 실패하면 `503`이며, 저장 API는 기존 계약을 따른다. 1일 규칙에서는 같은 객체의
업로드 시각으로부터 약 23시간 30분이 지나면 30분 URL을 재발급할 수 없다.
이미 발급한 URL이 만료되기 전에 적용 규칙을 단축하거나 제거하면 보호가 중단된다.
운영 시 정책을 변경하려면 신규 발급을 먼저 중지하고 발급된 URL 만료를 기다린다.

비공개 `quokka-dev-sns-publish-jpegs-test`에서는 합성 매장 접두사에 1일 Bucket Lock을
설정해 확인했다. 잠금 밖 대조 객체는 조건 없는 PUT 및 DELETE를 허용했다. 보호된
합성 JPEG에 대해서는 유효한 PUT 전용 세션과 상위 테스트 키의 조건 없는 PUT, 상위
테스트 키의 DELETE가 모두 `409 ObjectLockedByBucketPolicy`로 거절됐다. 같은
30분 서명 GET URL은 변경 시도 후에도 `200`을 반환했고 SHA-256이 유지됐다.
PUT/GET 전용 세션의 반대 작업, DELETE 및 다른 키 접근은 `403`으로 거절됐다.
검증용 상위 키는 폐기했으며 수정 방지용 합성 객체는 테스트 접두사에만 남겼다.

### 서명 GET URL 응답

저장 키는 `stores/{store_id}/publish-jpegs/{asset_id}/{sha256}.jpg`로 고정한다.
호출자가 외부 URL, 버킷, 객체 키, HTTP 메서드 또는 만료시간을 지정할 수 없다.
발급기는 서명된 내부 GET으로 객체의 MIME, 크기(최대 8,000,000바이트), JPEG 시작·끝
마커 및 다운로드한 원본 바이트의 SHA-256을 점검한다. 게시용 JPEG의 완전 디코딩과 치수
검사는 기존 Image 생산 경계에서 수행한다.

`200 OK`와 `Cache-Control: no-store` 응답 예시다. 표시한 URL은 서명값을 생략한 예시다.

```json
{
  "approval_id": "00000000-0000-4000-8000-000000000001",
  "store_id": "00000000-0000-4000-8000-000000000002",
  "asset_id": "00000000-0000-4000-8000-000000000003",
  "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "get_url": "https://<account_id>.r2.cloudflarestorage.com/<bucket>/<object_key>?X-Amz-Expires=1800&...",
  "expires_at": "2026-12-17T10:30:00Z"
}
```

Backend는 응답의 자산 정보와 만료 시각을 확인하고, 캐러셀에는 동일한 사진 순서로
URL을 전달한다. 공통 `url_expires_at`에는 발급된 주소 중 가장 이른 만료 시각을 사용한다.

| HTTP | 의미 |
| --- | --- |
| 400 | 본문 형식이나 필드가 잘못됨 |
| 401 | 승인 JWT 누락, 서명·대상 불일치 또는 만료 |
| 403 | 승인 JWT와 요청 본문의 자산 정보 불일치 |
| 409 | R2 객체가 없거나 JPEG·크기·SHA-256 대조 실패, 또는 잠금 기한이 URL 만료까지 확인되지 않음 |
| 503 | R2 권한·응답·연결, 발급기 또는 잠금 정책 조회 오류 |

게시 버킷은 비공개로 유지한다. 생산자는 조건부 쓰기(`If-None-Match: *`)를 사용하고,
검증을 마친 객체가 URL 유효시간 안에 교체되지 않도록 버킷 잠금이나 동등한 저장 정책을
운영한다. 읽기 URL은 30분간 URL을 받은 주체가 사용할 수 있으며 발급된 개별 URL의
즉시 폐기는 지원하지 않는다. 실제 환경에 연결할 때 외부 HTTPS GET, 30분 만료, 변조 거절,
객체 교체 차단을 확인한다.

### 게시용 JPEG 격리 R2 검증

2026-12-17에 비공개 테스트 버킷과 로컬 발급기로 합성 JPEG 두 개를 검증했다.

| 검증 | 결과 |
| --- | --- |
| 외부 HTTPS GET | `200`, 다운로드한 JPEG의 SHA-256 일치 |
| 30분 서명 만료 | `1800`초 TTL로 고정하고 서명 시각만 조정했다. 29분 30초가 지난 URL은 `200`, 30분 30초가 지난 URL은 `403 ExpiredRequest` |
| 승인 대조 | 요청 SHA-256과 승인 JWT가 다르면 `403`, R2 바이트와 승인 SHA-256이 다르면 `409` |
| 덮어쓰기 차단 | 동일 객체 키의 조건부 PUT은 `412 PreconditionFailed`, 서명 GET URL을 PUT에 사용하면 `403`. 기존 SHA-256 유지 |

테스트 객체의 삭제를 확인했다. 버킷 잠금에 의한 조건 없는 PUT 차단은 이 시험에 포함되지 않았다.

## 배포 순서와 복구

1. 기존 발급기 이미지 태그와 배포 설정을 보관한다. 새 이미지를 적용한 뒤 기존 발급기 내부 HTTPS와 썸네일 읽기 경로부터 확인한다.
2. 사용할 기능별로 별도 버킷·토큰·서비스 인증값을 공급한다. 신규 발급 경로는 해당 설정이 있을 때만 등록한다. 발급기 경로는 공개 Gateway에 추가하지 않는다.
3. v6z6 자동 발급은 대상 워커의 `r2.issuer` 프로필을 사용한다. 점주 원본 저장소 어댑터는 #115 런타임과 해당 DB·Gateway 준비 이후 연결한다.
4. 게시 준비는 Backend가 승인 정보를 재확인해 단기 JWT를 생성하도록 연결한다. 게시 버킷에서 외부 GET과 SHA-256, URL 유효기간 중 객체 교체 방지 정책을 확인한 뒤 사용한다.
5. 문제가 발생하면 해당 소비자의 신규 경로 사용을 중단하고 이전 이미지와 설정으로 복구한다. v6z6은 필요 시 검증된 기존 `credentials_dir` 프로필을 사용할 수 있다. DB와 R2 데이터를 보존한다.

### 공유 개발 환경 검증 결과

- **Backend → 내부 발급기 → 개발 R2 (2026-12-08)** — PR #51 병합본 `886cd96`으로 공유 개발 VM에서 검증했다. 자격증명 발급과 지정 JPEG 조회가 모두 `200`을 반환했고, `Content-Type`·바이트 길이·SHA-256이 원본과 일치했다. [PR #50의 연동 검증 기록](https://github.com/mackievboy/quokka-ai-project/pull/50#issuecomment-7502045252)
- **개발 Gateway 이미지 중계 (2026-12-09)** — 이미지 철회 전에는 공개 URL이 `200`을 반환했고, 중계된 JPEG의 SHA-256이 원본과 일치했다. 철회 후 같은 URL의 일반 GET과 조건부 GET은 모두 `404 IMAGE_NOT_FOUND`를 반환했다. 철회 전후 응답에서 `Cache-Control: no-store`를 확인했다. [PR #52의 공유 개발 환경 검증](https://github.com/mackievboy/quokka-ai-project/pull/52)
