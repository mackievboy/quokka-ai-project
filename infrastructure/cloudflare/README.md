# GCP GPU VM의 개발 백엔드와 Cloudflare Tunnel

2026-11-30 개발 배치 결정. 공개 API를 Cloud Run으로 분리하는 안은 보류하고, 기존 GPU VM에서 FastAPI와 Cloudflare 관리형 Tunnel을 실행한다. Supabase PostgreSQL은 기존 개발 프로젝트에 둔다. VM을 재시작하는 동안 이 경로를 쓰는 지도와 공개 조회는 일시 중단된다. Docker가 VM 부팅 시 시작하도록 구성돼 있으면 `unless-stopped` 정책으로 백엔드와 Tunnel이 다시 시작된다. 재부팅 후 실제 복구는 팀과 점검 시간을 맞춰 검증한다.

```text
Android 앱 → HTTPS → Cloudflare → cloudflared → backend:8000 → 테스트 Supabase
                                    └─ 두 컨테이너는 같은 Compose 네트워크 사용
```

Compose 프로젝트는 `quokka-backend-dev`다. `backend/Dockerfile`의 Python 3.12, 컨테이너 포트 8000과 Supabase CA를 사용한다. 두 컨테이너의 포트는 호스트에 게시하지 않는다. Tunnel은 VM에서 Cloudflare로 연결하며, 기존 ComfyUI·테스트 API의 네트워크와 분리돼 있다. 첫 공개 경로는 `GET /health`로 잡는다.

## 2026-11-30 GPU VM 내부 배포 결과

GCP 콘솔의 브라우저 SSH로 기존 GPU VM에 접속해 백엔드 커밋 `19d9bdf`와 Compose 설정을 `~/ad-project/quokka-backend-dev-19d9bdf`에 배포했다. VM은 Ubuntu 22.04.5 LTS와 Docker Compose 2.40.3을 사용했다. 배포 파일은 전송 후 SHA-256을 대조했고, 기존 저장소의 `DATABASE_URL` 항목을 `~/.config/quokka-backend-dev/backend.env`에 복사해 테스트 Supabase에 연결했다. 전용 설정 파일에 `DATABASE_POOL_MAX_SIZE=2`를 지정했다.

| 확인 항목 | 결과 |
| --- | --- |
| 백엔드 시작 | 컨테이너 빌드 및 실행 성공. 시작 시 테스트 Supabase 인증, TLS 인증서·호스트명 검증, 읽기 전용 `SELECT 1`을 통과한 뒤 `Backend startup completed.` 로그가 출력됐다. |
| VM 내부 HTTP | 백엔드 컨테이너에서 `GET http://127.0.0.1:8000/health` 호출 결과 HTTP 200과 `{"status":"ok"}`를 받았다. 이 요청은 FastAPI의 응답을 확인하며 DB 검사는 시작 시점에 수행한다. |
| Docker 상태 | `quokka-backend-dev-backend-1`은 `healthy`였다. 호스트에 게시된 포트는 0개였고 재시작 정책은 `unless-stopped`였다. |
| 기존 서비스 | 배포 후 `quokka-comfyui`와 `quokka-api-check-api-check-1`이 계속 실행 중인 것을 확인했다. |

첫 브라우저 전송에서 VM에 0바이트 파일이 도착했다. 작업 폴더에서 아카이브를 다시 만들고 전송한 뒤 로컬과 VM의 SHA-256이 일치하는 것을 확인했다. 브라우저가 전송 성공으로 표시해도 풀기 전에 파일 크기와 체크섬을 확인한다.

이 단계에서 VM 내부 백엔드 실행을 확인했다. 이후 Android 앱의 외부 HTTPS 연결은 아래에 기록했다. VM 재부팅 후 복구는 미검증이다.

## 2026-11-30 Android Expo Go 연결 확인

프론트엔드 담당자가 Android Expo Go(Tunnel 방식)로 실행한 앱의 점주 대시보드에서 `Backend 응답 확인`이 표시됐다고 보고했다.

| 확인 항목 | 결과 |
| --- | --- |
| 프론트엔드 버전 | `codex/android-ui` 브랜치의 `18a63fd`에 로컬 미커밋 수정 사항을 더한 상태에서 실행했다. |
| 연결 경로 | Android 앱 → Cloudflare Quick Tunnel의 임시 HTTPS 주소 → GPU VM의 `/health` 경로. |
| 앱에서 확인한 결과 | 실제 Expo Go 앱에서 `GET /health`가 성공했고 점주 대시보드의 연결 상태가 정상으로 표시됐다. |

이번 앱 검증은 `/health` 호출까지다. 실제 OAuth, 앱에서의 DB 데이터 조회·권한, 업무 API와 GPU 기능은 미검증이다. Cloudflare 관리형 Tunnel과 고정 도메인 연결은 팀 도메인이 준비된 뒤 진행한다.

## 1. VM에서 백엔드 시작

이 단계는 도메인이나 Tunnel 토큰 없이 진행할 수 있다. 팀 도메인이 준비되기 전에는 VM 내부에서 FastAPI와 테스트 Supabase 연결을 검증한다.

Docker Compose가 있는 GPU VM에서 팀이 합의한 커밋의 저장소 루트로 이동한다. 아래 명령은 Bash 기준이다. `sudo` 없이 Docker를 실행하는 계정이면 함수의 `sudo`를 뺀다.

```bash
git rev-parse --short HEAD
docker compose version

quokka_vm_dir="$HOME/.config/quokka-backend-dev"
install -d -m 700 "$quokka_vm_dir"
(umask 077; touch "$quokka_vm_dir/backend.env"
 printf 'QUOKKA_VM_CONFIG_DIR=%s\n' "$quokka_vm_dir" > "$quokka_vm_dir/compose.env")
nano "$quokka_vm_dir/backend.env"
```

`backend.env`에는 테스트 Supabase의 PostgreSQL 연결 URI를 `DATABASE_URL='실제 연결 URI'`로 지정한다. 필요하면 `DATABASE_POOL_MAX_SIZE=2`를 추가한다. CA 경로는 Dockerfile에 들어 있다. 프로젝트 루트의 `.env` 대신 이 백엔드 전용 파일을 사용한다. 실제 URI와 Tunnel 토큰은 저장소나 로그에 남기지 않는다. [`docker compose config`](https://docs.docker.com/reference/cli/docker/compose/config/)는 내용을 출력할 수 있으므로 실제 설정 검사에는 `--quiet`를 사용한다.

```bash
compose_vm() {
  sudo docker compose --env-file "$quokka_vm_dir/compose.env" \
    -f infrastructure/cloudflare/compose.yaml "$@"
}

compose_vm config --quiet
compose_vm up -d --build --wait backend
compose_vm exec -T backend python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5).read().decode())"
```

`{"status":"ok"}`가 나오면 FastAPI와 시작 시점의 Supabase 접속·TLS 검증·`SELECT 1`이 통과한 것이다. `/health` 요청은 DB 쿼리를 실행하지 않는다. 실패하면 `compose_vm logs --tail=50 backend`에서 시작 오류를 확인한다.

## 2. 도메인 준비 후 관리형 Tunnel 연결

Cloudflare에 등록된 팀 도메인과 Tunnel·DNS 설정 권한이 필요하다. Cloudflare 대시보드의 **Networking → Tunnels**에서 `quokka-backend-dev` 관리형 Tunnel을 만든다. Docker 설치 명령에 표시되는 **토큰 값만** VM의 Bash 프롬프트에 붙여 넣는다.

```bash
(
  umask 077
  read -rs -p 'Cloudflare Tunnel token: ' quokka_tunnel_token
  printf '\n'
  test -n "$quokka_tunnel_token" || exit 1
  printf '%s' "$quokka_tunnel_token" > "$quokka_vm_dir/tunnel-token"
  chmod 0444 "$quokka_vm_dir/tunnel-token"
)

test -s "$quokka_vm_dir/tunnel-token" && compose_vm up -d cloudflared
compose_vm ps
```

`cloudflared`는 컨테이너에서 비루트 사용자로 실행되므로 토큰 파일에 읽기 권한이 필요하다. 부모 디렉터리의 `0700` 권한으로 VM의 다른 일반 사용자 접근을 제한하며, Compose는 토큰을 `cloudflared`에만 마운트한다. 연결이 실패하면 `compose_vm logs --tail=50 cloudflared`와 Cloudflare 대시보드 상태를 확인한다. VM에 송신 제한이 있다면 Cloudflare 연결에 필요한 `7844` 아웃바운드도 확인한다. [관리형 Tunnel 만들기](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/) · [토큰 파일 옵션](https://developers.cloudflare.com/tunnel/reference/run-parameters/#token-file)

대시보드에서 Tunnel이 `Healthy`가 되면 **Routes → Add route → Published application**에 아래 값을 설정한다.

| 항목 | 값 |
| --- | --- |
| Subdomain | `api-dev` 또는 팀에서 정한 개발용 이름 |
| Domain | 팀의 Cloudflare 등록 도메인 |
| Path | `^/health$` |
| Service URL | `http://backend:8000` |

## 3. 앱 연결과 복구 확인

VM 밖에서 아래의 `api-dev.example.com`을 실제 개발 호스트로 바꿔 확인한다.

```bash
curl -i --fail-with-body --max-time 10 https://api-dev.example.com/health
curl -sS -o /dev/null -w '%{http_code}\n' --max-time 10 https://api-dev.example.com/docs
```

`/health`의 기대 결과는 HTTP 200과 `{"status":"ok"}`이고 `/docs`는 404다. Expo 앱의 `EXPO_PUBLIC_API_BASE_URL`에는 `/health`를 뺀 HTTPS 주소를 지정하고 실제 Android 기기에서 `getBackendHealth()`를 실행한다. 이후 업무 경로를 공개할 때는 해당 API의 공개 범위, 앱 인증, Cloudflare 캐시 설정을 확인한다.

이 배포를 되돌릴 때는 Cloudflare 대시보드에서 이번에 추가한 Published application 경로와 해당 호스트의 DNS 레코드를 확인해 제거하고, VM에서 `compose_vm down`으로 이 Compose 프로젝트를 내린다. 재시작 검증은 합의한 점검 시간에 진행한다. VM 부팅이 끝난 뒤 `compose_vm ps`, 대시보드의 `Healthy` 상태, 외부 `/health` 응답이 다시 돌아오는지 확인한다.
