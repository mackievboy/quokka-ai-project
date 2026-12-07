# 개발용 R2 읽기 자격증명 발급기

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

공유 환경의 내부 HTTPS, Backend 인증서·호스트명 검증, 환경별 Bearer 공급 및 실제 R2 `GetObject` 권한 확인은 개발 배치 후 검증할 항목이다. [PR #20 발급 합의](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7406672920) · [Cloudflare R2 로컬 서명](https://developers.cloudflare.com/r2/examples/authenticate-r2-temp-credentials/#generate-locally-client-side-signing)
