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

### 공유 개발 환경 검증 결과

- **Backend → 내부 발급기 → 개발 R2 (2026-12-08)** — PR #51 병합본 `886cd96`으로 공유 개발 VM에서 검증했다. 자격증명 발급과 지정 JPEG 조회가 모두 `200`을 반환했고, `Content-Type`·바이트 길이·SHA-256이 원본과 일치했다. [PR #50의 연동 검증 기록](https://github.com/mackievboy/quokka-ai-project/pull/50#issuecomment-7502045252)
- **개발 Gateway 이미지 중계 (2026-12-09)** — 이미지 철회 전에는 공개 URL이 `200`을 반환했고, 중계된 JPEG의 SHA-256이 원본과 일치했다. 철회 후 같은 URL의 일반 GET과 조건부 GET은 모두 `404 IMAGE_NOT_FOUND`를 반환했다. 철회 전후 응답에서 `Cache-Control: no-store`를 확인했다. [PR #52의 공유 개발 환경 검증](https://github.com/mackievboy/quokka-ai-project/pull/52)
