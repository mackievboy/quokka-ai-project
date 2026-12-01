# GPU VM 백엔드의 ngrok 고정 개발 주소

팀 도메인이 준비될 때까지 ngrok 무료 계정에 할당된 개발 주소로 기존 GCP GPU VM의 FastAPI에 연결한다. 현재 공개 범위는 `GET /health`다. ngrok 에이전트를 다시 시작해도 같은 개발 주소를 사용하며, VM과 두 컨테이너가 실행 중일 때 접속할 수 있다. [ngrok 개발 도메인](https://ngrok.com/docs/gateway/domains#dev-domains)

```text
Android 앱 → 고정 HTTPS 주소 → quokka-ngrok-dev → quokka-ngrok-health-proxy:8080 → backend:8000
```

두 컨테이너는 `quokka-backend-dev_default` 네트워크에 연결한다. ngrok은 NGINX에 요청을 전달하고, NGINX는 `backend:8000`의 `/health`를 호출한다. 호스트에 포트를 게시하지 않는다. 백엔드 `19d9bdf`의 VM 내부 배포와 Cloudflare Quick Tunnel을 사용한 첫 Android 앱 검증은 [GPU VM 배포 기록](../cloudflare/README.md)에 있다.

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

## GPU VM에서 재현하기

ngrok 대시보드의 **Domains**에서 계정에 배정된 개발 주소를 확인한다. 같은 계정의 **Your Authtoken** 값을 VM에만 저장한다. 아래 명령은 GPU VM의 Bash에서 실행한다. [ngrok 시작 안내](https://ngrok.com/docs/start) · [ngrok Docker 실행 안내](https://ngrok.com/download/docker)

```bash
ngrok_dir="$HOME/.config/quokka-ngrok"
install -d -m 700 "$ngrok_dir"

cat > "$ngrok_dir/health.conf" <<'NGINX'
server {
  listen 8080;
  location = /health {
    if ($request_method != GET) { return 405; }
    proxy_pass http://backend:8000/health;
  }
  location / { return 404; }
}
NGINX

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

## 외부 확인 및 중지

VM 외부에서 실제 개발 주소의 `/health`가 HTTP 200과 `{"status":"ok"}`를 반환하는지 확인한다. `/docs`는 404가 기대 결과이며, `Ngrok-Error-Code: ERR_NGROK_3200`이 있으면 프록시의 404 대신 엔드포인트 오프라인을 뜻한다. Android 앱 검증 시 `EXPO_PUBLIC_API_BASE_URL`에 `/health`를 뺀 주소를 넣고 앱을 전체 Reload한 뒤 점주 대시보드에서 `Backend 응답 확인`을 확인한다.

외부 경로를 중지하려면 `sudo docker stop quokka-ngrok-dev quokka-ngrok-health-proxy`를 실행한다. 다시 공개할 때는 `sudo docker start quokka-ngrok-health-proxy quokka-ngrok-dev`를 실행하고 `/health`를 확인한다. 이전 FastAPI–ComfyUI 연결 검증을 별도로 재현해야 할 때는 `sudo docker start quokka-api-check-api-check-1`로 해당 테스트 API를 다시 켤 수 있다.
