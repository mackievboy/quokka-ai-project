# GPU VM 백엔드의 ngrok 고정 개발 주소

팀 도메인이 준비될 때까지 ngrok 무료 계정에 할당된 개발 주소로 기존 GCP GPU VM의 FastAPI에 연결한다. 현재 공개 범위는 `GET /health`다. ngrok 에이전트를 다시 시작해도 같은 개발 주소를 사용하며, VM과 두 컨테이너가 실행 중일 때 접속할 수 있다. [ngrok 개발 도메인](https://ngrok.com/docs/gateway/domains#dev-domains)

```text
Android 앱 → 고정 HTTPS 주소 → quokka-ngrok-dev → quokka-ngrok-health-proxy:8080 → backend:8000
```

두 컨테이너는 `quokka-backend-dev_default` 네트워크에 연결한다. ngrok은 NGINX에 요청을 전달하고, NGINX는 `backend:8000`의 `/health`를 호출한다. 호스트에 포트를 게시하지 않는다. [NGINX 설정](health.conf)은 Docker 내장 DNS `127.0.0.11`로 `backend`의 주소를 다시 조회한다. DNS 응답은 5초간 캐시한다. 백엔드가 다른 IP로 재생성돼도 프록시는 실행 중에 새 주소를 찾는다. 이 설정에는 NGINX 1.27.3 이상이 필요하다. [Docker 내장 DNS](https://docs.docker.com/engine/network/#dns-services) · [NGINX upstream `resolve`](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#resolve)

백엔드 `19d9bdf`의 VM 내부 배포와 Cloudflare Quick Tunnel을 사용한 첫 Android 앱 검증은 [GPU VM 배포 기록](../cloudflare/README.md)에 있다.

## 2026-11-30 확인 결과

| 항목 | 확인 내용 |
| --- | --- |
| ngrok 실행 | 사용자 제공 로그에서 에이전트 세션 연결과 `started tunnel`을 확인했다. 최초 실행에서는 대시보드에서 확인한 주소와 로그의 `url=` 값이 달랐다. 대시보드 주소로 요청하면 ngrok에서 `ERR_NGROK_3200`을 반환했다. |
| 고정 주소 지정 | 배정받은 개발 주소를 `--url`에 명시해 ngrok 컨테이너를 다시 만들었다. `docker ps`에서 ngrok, `/health` 프록시, 백엔드가 실행 중이었고 백엔드는 `healthy`였다. |
| 기존 테스트 API 종료 | 사용자가 `quokka-api-check-api-check-1`을 중지한 후 고정 ngrok 주소의 `/health`가 계속 정상 응답하는 것을 확인했다. 새 주소의 검증 경로는 기존 `127.0.0.1:8001` 테스트 API를 사용하지 않는다. |
| Android 앱 연결 | 사용자가 고정 ngrok 주소를 설정한 실제 Android 앱에서 `GET /health` 호출에 성공했다고 보고했다. |
| 서버 로그 대조 | NGINX와 Backend 양쪽 로그에서 15:24:34 KST의 Mac `curl` 요청과 Android 앱 요청으로 추정되는 `okhttp` 요청 3건(15:25:32, 15:26:20, 15:26:21 KST)이 모두 HTTP 200을 반환한 것을 확인했다. 15:27경 Android 앱의 성공 화면에 해당하는 요청은 미확인이다. [PR #20 서버 로그 대조](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7273794552) |
| 외부 경로 제한 | 사용자가 고정 ngrok 주소의 `/docs`가 HTTP 404를 반환하는 것을 확인했다. |

고정 ngrok 주소의 검증 범위는 실제 Android 앱의 `/health` 호출과 외부 `/docs` 차단이다. VM 재부팅 후 복구는 아직 확인하지 않았다. 앞선 Android Expo Go 검증은 Cloudflare Quick Tunnel 주소로 진행했다.

## 2026-12-01 로컬 Docker에서 백엔드 IP 교체 확인

별도 Docker 네트워크에서 NGINX 1.30.8의 `nginx -t`를 통과했다. 기존 설정과 새 설정의 프록시가 같은 테스트 백엔드를 읽는 것을 확인한 뒤, `backend` 별칭을 `172.18.0.2`에서 `172.18.0.5`의 새 컨테이너로 옮겼다. 기존 설정은 3초 제한 안에 응답하지 않았고, 새 설정은 기존 백엔드를 제거한 뒤 약 4.5초 만에 `/health` HTTP 200과 새 백엔드의 응답 본문을 받았다. 새 프록시의 컨테이너 ID·시작 시각·재시작 횟수는 같았고 `/docs`는 HTTP 404, `POST /health`는 HTTP 405를 반환했다. 실제 ngrok 주소에서 확인하는 절차는 아래 [기존 프록시 갱신과 백엔드 교체 검증](#기존-프록시-갱신과-백엔드-교체-검증)에 있다.

## 프록시 접근 로그

NGINX 접근 로그는 요청마다 요청 ID, 쿼리를 제외한 경로(`$uri`), 상태 코드, 처리 시간(초)을 JSON으로 기록한다. 전체 요청 줄과 Referer를 제외해 URL의 검색어·좌표·cursor를 접근 로그에 남기지 않는다. 공개 조회 API가 연결되면 Backend, ngrok과 NGINX 오류 로그에도 원문 쿼리가 남는지 별도로 확인한다. [NGINX 접근 로그 형식](https://nginx.org/en/docs/http/ngx_http_log_module.html#log_format)

2026-12-02 로컬 Docker의 NGINX 1.30.8에서 기본 로그에 가짜 쿼리와 Referer 값이 기록되는 것을 확인했다. 새 설정은 `nginx -t`를 통과했고, 동일한 가짜 입력으로 `GET /health` 200, `GET /docs` 404, `POST /health` 405를 확인했다. 세 요청의 접근 로그에는 위 네 필드가 있었고 가짜 값은 나타나지 않았다.

## GPU VM에서 재현하기

ngrok 대시보드의 **Domains**에서 계정에 배정된 개발 주소를 확인한다. 같은 계정의 **Your Authtoken** 값을 VM에만 저장한다. 아래 명령은 GPU VM에서 `infrastructure/ngrok/health.conf`가 있는 저장소 루트로 이동한 뒤 Bash에서 실행한다. 기존 프록시에 적용하는 경우 [설정 갱신 절차](#기존-프록시-갱신과-백엔드-교체-검증)를 사용한다. [ngrok 시작 안내](https://ngrok.com/docs/start) · [ngrok Docker 실행 안내](https://ngrok.com/download/docker)

```bash
ngrok_dir="$HOME/.config/quokka-ngrok"
install -d -m 700 "$ngrok_dir"
install -m 600 infrastructure/ngrok/health.conf "$ngrok_dir/health.conf"

sudo docker run -d --restart unless-stopped \
  --name quokka-ngrok-health-proxy \
  --network quokka-backend-dev_default \
  --mount "type=bind,source=$ngrok_dir/health.conf,target=/etc/nginx/conf.d/default.conf,readonly" \
  nginx:stable-alpine
```

새로 설치할 때 아래 주소를 대시보드의 개발 주소로 바꾸고 입력 프롬프트에 Authtoken을 입력한다. 이미 `agent.env`를 만들었다면 토큰 저장 단계는 생략한다.

```bash
(
  umask 077
  read -rsp 'ngrok Authtoken: ' ngrok_token
  printf '\n'
  test -n "$ngrok_token" || exit 1
  printf 'NGROK_AUTHTOKEN=%s\n' "$ngrok_token" > "$ngrok_dir/agent.env"
)
```

```bash
ngrok_url='https://your-assigned-name.ngrok-free.dev'
sudo docker run -d --restart unless-stopped \
  --name quokka-ngrok-dev \
  --network quokka-backend-dev_default \
  --env-file "$ngrok_dir/agent.env" \
  ngrok/ngrok:latest http http://quokka-ngrok-health-proxy:8080 \
  --url "$ngrok_url" --inspect=false --log=stdout

sudo docker logs --tail 20 quokka-ngrok-dev
```

`started tunnel`의 `url=`이 대시보드의 개발 주소와 일치하는지 확인한다. `ERR_NGROK_3200`이면 요청한 호스트에 활성 엔드포인트가 없는 상태다. 컨테이너의 실행 상태와 로그의 주소부터 확인한다. 실행 중인 ngrok 컨테이너의 `--url`을 바꿀 때는 해당 컨테이너만 중지·제거하고 위 명령으로 다시 만든다. [ngrok 오류 안내](https://ngrok.com/docs/errors/err_ngrok_3200)

## 기존 프록시 갱신과 백엔드 교체 검증

먼저 실행 중인 프록시와 같은 이미지로 새 설정을 검사한다.

```bash
ngrok_dir="$HOME/.config/quokka-ngrok"
proxy_name=quokka-ngrok-health-proxy
proxy_image=$(sudo docker inspect --format '{{.Image}}' "$proxy_name")

sudo docker run --rm --network quokka-backend-dev_default \
  --mount "type=bind,source=$PWD/infrastructure/ngrok/health.conf,target=/etc/nginx/conf.d/default.conf,readonly" \
  "$proxy_image" nginx -t
```

검사가 통과하면 기존 설정을 백업하고, 이미 마운트된 파일에 새 내용을 쓴 뒤 NGINX를 reload한다. 단일 파일 bind mount는 기존 파일을 참조하므로 새 파일로 교체하면 reload 시에도 이전 내용을 읽을 수 있다. [Docker bind mount](https://docs.docker.com/engine/storage/bind-mounts/) · [NGINX 설정 reload](https://nginx.org/en/docs/control.html)

```bash
cp "$ngrok_dir/health.conf" "$ngrok_dir/health.conf.bak" &&
  cat infrastructure/ngrok/health.conf > "$ngrok_dir/health.conf" &&
  sudo docker exec "$proxy_name" nginx -t &&
  sudo docker exec "$proxy_name" nginx -s reload
```

외부 `/health` HTTP 200과 `/docs` HTTP 404를 확인한다. 설정 검사나 외부 확인이 실패하면 `cat "$ngrok_dir/health.conf.bak" > "$ngrok_dir/health.conf"`로 복원한 뒤 같은 `nginx -t`와 reload를 실행한다.

백엔드 재배포 전후에는 백엔드 컨테이너 IP와 프록시의 컨테이너 ID·시작 시각을 기록한다. 백엔드가 `healthy`가 된 뒤 프록시 재시작 없이 외부 `/health`가 HTTP 200으로 돌아오고 `/docs`가 HTTP 404를 유지하는지 확인한다. 재배포 후에도 같은 IP가 할당됐다면 IP 변경 복구는 별도 검증이 필요하다. [Docker 컨테이너 갱신 동작](https://docs.docker.com/compose/how-tos/networking/#updating-containers-on-the-network)

## 외부 확인 및 중지

VM 외부에서 실제 개발 주소의 `/health`가 HTTP 200과 `{"status":"ok"}`를 반환하는지 확인한다. `/docs`는 404가 기대 결과이며, `Ngrok-Error-Code: ERR_NGROK_3200`이 있으면 프록시의 404 대신 엔드포인트 오프라인을 뜻한다. Android 앱 검증 시 `EXPO_PUBLIC_API_BASE_URL`에 `/health`를 뺀 주소를 넣고 앱을 전체 Reload한 뒤 점주 대시보드에서 `Backend 응답 확인`을 확인한다.

외부 경로를 중지하려면 `sudo docker stop quokka-ngrok-dev quokka-ngrok-health-proxy`를 실행한다. 다시 공개할 때는 `sudo docker start quokka-ngrok-health-proxy quokka-ngrok-dev`를 실행하고 `/health`를 확인한다. 이전 FastAPI–ComfyUI 연결 검증을 별도로 재현해야 할 때는 `sudo docker start quokka-api-check-api-check-1`로 해당 테스트 API를 다시 켤 수 있다.
