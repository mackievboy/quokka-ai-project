# FastAPI–ComfyUI 배포 및 연결 테스트

GCP GPU 서버에서 테스트용 FastAPI를 Docker Compose로 실행하고, 기존 ComfyUI 컨테이너에 이미지 생성 요청을 전달하는 구성을 검증한다.

이 폴더의 FastAPI는 배포·연결 확인용이다. 실제 서비스의 영업 정보, 지도 조회, 사용자 인증 API는 포함하지 않는다. 실제 백엔드를 배포할 때는 해당 코드의 의존성, 실행 명령, 환경변수에 맞춰 설정을 조정한다.

## 확인된 결과

2026-11-26 기준, 서버에서 사용자가 다음 항목을 확인했다.

- FastAPI 컨테이너 실행 및 `/health` 정상 응답.
- FastAPI 컨테이너에서 ComfyUI API 접근.
- 워크플로 제출 후 `prompt_id` 수신 및 생성 결과 조회.
- 생성 이미지 다운로드 및 파일 열기.
- SSH 연결 종료·재접속 후에도 FastAPI 정상 응답.

최종 컨테이너 연동 테스트에서는 모든 워크플로 노드가 캐시를 사용했고, 작업 상태는 `success`, `completed: true`였다. 이 결과는 요청 전달과 결과 조회의 성공을 확인한 것이며, 해당 요청에서 새 GPU 계산을 수행했다는 뜻은 아니다. 서버 재부팅 후의 복구는 별도로 검증하지 않았다.

## 구성

```text
GCP 서버의 SSH 터미널
  ├─ 127.0.0.1:8001 → FastAPI 컨테이너의 8000번 포트
  └─ 127.0.0.1:8188 → ComfyUI 컨테이너의 8188번 포트

Docker 사용자 정의 네트워크: quokka-app-net
  api-check → http://quokka-comfyui:8188
```

| 항목 | 설정 |
| --- | --- |
| Compose 프로젝트 | `quokka-api-check` |
| FastAPI 서비스 | `api-check` |
| FastAPI 컨테이너 이름 예시 | `quokka-api-check-api-check-1` |
| 기존 ComfyUI 컨테이너 | `quokka-comfyui` |
| 기존 ComfyUI 이미지 | `quokka-comfyui:1` |
| 공용 Docker 네트워크 | `quokka-app-net` (`external: true`) |
| FastAPI 컨테이너의 `COMFYUI_URL` | `http://quokka-comfyui:8188` |
| FastAPI 컨테이너 재시작 정책 | `unless-stopped` |

ComfyUI는 별도로 실행 중인 컨테이너다. 이 폴더의 Compose는 FastAPI만 생성·관리하며, ComfyUI와 공용 네트워크를 자동으로 만들지 않는다.

## 파일

| 파일 | 역할 |
| --- | --- |
| `main.py` | 상태 확인, ComfyUI 연결 확인, 생성 요청 API |
| `test_main.py` | ComfyUI 응답 검증 및 오류 매핑의 Mock 회귀 테스트 |
| `sd15_background_v1.json` | ComfyUI API 형식의 테스트 워크플로 |
| `requirements.txt` | 테스트 환경에서 추출한 Python 패키지 버전 |
| `dockerfile` | Python 3.12 기반 FastAPI 이미지 빌드 정의 |
| `compose.yaml` | 포트, 환경변수, 네트워크, 재시작 정책 |
| `.dockerignore` | 가상환경, 이미지, 환경변수 파일 등의 빌드 제외 설정 |

## 실행 준비

아래 명령은 GCP 서버의 Linux SSH 터미널에서 실행한다. 저장소를 받은 경우 저장소 루트에서 이 폴더로 이동한다.

```bash
cd backend/tests/foodtruck-api-check
```

기존 테스트 서버에 이 폴더를 `~/foodtruck-api-check`로 복사해 두었다면 다음 경로를 사용한다.

```bash
cd ~/foodtruck-api-check
```

이후의 `docker compose` 명령은 모두 `compose.yaml`이 있는 폴더에서 실행한다.

### 1. Docker와 Compose 확인

```bash
sudo docker --version
sudo docker compose version
sudo docker buildx version
```

검증 서버의 Docker 버전은 `29.1.3`이며, Ubuntu 배포 패키지를 사용했다. 같은 설치 방식에서 Compose 또는 Buildx가 없다면 다음 패키지를 설치한다.

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends docker-compose-v2 docker-buildx
```

설치 후 위 버전 확인 명령을 다시 실행한다.

### 2. 기존 ComfyUI와 모델 확인

```bash
sudo docker ps --format "table {{.Names}}\t{{.Image}}\t{{.Ports}}"
curl --fail-with-body --max-time 10 http://127.0.0.1:8188/system_stats
curl --fail-with-body --max-time 10 http://127.0.0.1:8188/models/checkpoints
```

`quokka-comfyui`가 실행 중이고, 체크포인트 목록에 다음 이름이 있어야 한다.

```text
v1-5-pruned-emaonly-fp16.safetensors
```

워크플로는 이 모델로 512×512 배경 이미지 한 장을 생성한다. 기본 설정은 `seed: 1`, `steps: 20`이며, 이미지 파일 접두사는 `ad_background`다. 모델 파일은 ComfyUI 쪽에서 관리하며 저장소나 FastAPI 이미지에 포함하지 않는다.

### 3. 공용 네트워크 연결

먼저 네트워크 존재 여부를 확인한다.

```bash
sudo docker network inspect quokka-app-net
```

네트워크가 없다는 오류가 나오면 생성한다.

```bash
sudo docker network create quokka-app-net
```

ComfyUI의 현재 연결 목록을 확인한다.

```bash
sudo docker inspect --format '{{json .NetworkSettings.Networks}}' quokka-comfyui
```

목록에 `quokka-app-net`이 없으면 연결한다. 이미 연결돼 있다면 이 명령은 생략한다.

```bash
sudo docker network connect quokka-app-net quokka-comfyui
```

같은 사용자 정의 네트워크에 연결된 FastAPI는 컨테이너 이름으로 ComfyUI에 접근한다. FastAPI 컨테이너 안에서 `127.0.0.1`은 FastAPI 컨테이너 자신을 뜻하므로, Compose에서는 `COMFYUI_URL=http://quokka-comfyui:8188`을 사용한다.

ComfyUI 컨테이너를 삭제하고 새로 만드는 경우에는 이 연결을 다시 적용해야 한다. 이후 ComfyUI의 원래 Docker 실행 명령 또는 Compose 설정에도 공용 네트워크 연결을 반영한다.

## 빌드 및 실행

먼저 Compose 설정을 검사한다.

```bash
sudo docker compose config --quiet
```

오류 없이 끝나면 이미지를 빌드하고 백그라운드로 실행한다.

```bash
sudo docker compose up -d --build
sudo docker compose ps
```

컨테이너가 `Up` 상태이고 포트가 `127.0.0.1:8001->8000/tcp`로 표시되는지 확인한다. `Up`은 프로세스 실행 상태이므로 API 응답은 아래 절차로 별도 확인한다.

## API 및 생성 테스트

| 메서드·경로 | 역할 | 정상 응답 |
| --- | --- | --- |
| `GET /health` | FastAPI 실행 확인 | HTTP 200, `{"status":"ok"}` |
| `GET /checks/comfyui` | ComfyUI `/system_stats` 호출 | HTTP 200, `{"status":"ok","comfyui":"reachable"}` |
| `POST /tests/generate` | 저장된 워크플로를 ComfyUI `/prompt`로 제출 | HTTP 202, `status: accepted`, `prompt_id` |

### 1. 상태 및 연결 확인

```bash
curl --fail-with-body --max-time 10 http://127.0.0.1:8001/health
curl --fail-with-body --max-time 10 http://127.0.0.1:8001/checks/comfyui
```

### 2. 생성 요청

```bash
curl --fail-with-body --max-time 35 -X POST http://127.0.0.1:8001/tests/generate
```

응답 예시:

```json
{
  "status": "accepted",
  "prompt_id": "작업마다 발급되는 번호"
}
```

이 API는 요청 본문을 받지 않고, `main.py` 옆의 `sd15_background_v1.json`을 읽어 제출한다. `accepted`는 작업 접수 성공을 뜻한다. 이미지 생성 완료 여부는 다음 단계에서 확인한다.

ComfyUI의 HTTP 성공 응답도 내용을 검증한다. 응답은 JSON 객체여야 하며, `prompt_id`는 공백만으로 이루어지지 않은 문자열이어야 한다. 비 JSON, 객체가 아닌 JSON, `prompt_id` 누락·`null`·빈 문자열·잘못된 타입은 HTTP 502로 처리한다.

### 3. 생성 결과 조회

아래 변수의 값을 방금 반환된 `prompt_id`로 바꾼다. 결과 조회는 ComfyUI의 8188번 포트에 직접 요청한다.

```bash
TEST_PROMPT_ID="반환된 prompt_id로 교체"
curl --fail-with-body --max-time 10 "http://127.0.0.1:8188/history/${TEST_PROMPT_ID}"
```

- `{}`: 아직 이력에 결과가 없으므로 잠시 후 같은 작업 번호로 다시 조회한다.
- `status.status_str: success`, `status.completed: true`: 작업 성공 및 완료.
- `outputs`의 `images`: 결과 이미지의 `filename`, `subfolder`, `type` 확인.
- `status.status_str: error`: 상태 메시지와 ComfyUI 로그에서 실패 원인 확인.

같은 입력과 `seed`로 요청하면 `execution_cached`가 기록되고 이전 이미지 정보가 재사용될 수 있다. 새 입력에 대한 실행을 확인하려면 워크플로의 5번 `KSampler` 노드에 있는 `seed`를 바꾸고 FastAPI 이미지를 재빌드한다.

### 4. 이미지 다운로드

아래 변수에 조회 결과의 이미지 정보를 넣는다. 현재 워크플로의 `subfolder`는 빈 문자열, `type`은 `output`이다. 파일명은 생성 결과에 나온 값을 사용한다.

```bash
TEST_IMAGE_NAME="조회 결과의 filename으로 교체"
TEST_IMAGE_SUBFOLDER=""
TEST_IMAGE_TYPE="output"

curl --fail --show-error --max-time 30 \
  --get "http://127.0.0.1:8188/view" \
  --data-urlencode "filename=${TEST_IMAGE_NAME}" \
  --data-urlencode "subfolder=${TEST_IMAGE_SUBFOLDER}" \
  --data-urlencode "type=${TEST_IMAGE_TYPE}" \
  --output test-output.png
```

`test-output.png`는 명령을 실행한 GCP 서버의 현재 폴더에 저장된다. PC에서 확인하려면 SSH 파일 전송 기능으로 내려받는다. 원본 결과 이미지는 ComfyUI가 관리하며, 실제 보관 위치와 볼륨 설정은 ComfyUI 담당자가 확인한다.

### 5. SSH 연결 종료 후 확인

SSH 연결을 종료한 뒤 다시 접속해 이 폴더에서 실행한다.

```bash
sudo docker compose ps
curl --fail-with-body --max-time 10 http://127.0.0.1:8001/health
```

컨테이너가 실행 중이고 정상 응답하면 SSH 세션과 관계없이 동작하는 상태다. `restart: unless-stopped`를 설정했지만, 서버 재부팅 후에는 Docker 서비스와 ComfyUI도 함께 복구되는지 별도 검증해야 한다.

## Mock 회귀 테스트

FastAPI와 HTTPX가 설치된 Python 환경에서 이 폴더를 작업 경로로 실행한다. 테스트 실행기는 Python 표준 라이브러리의 `unittest`를 사용하므로 별도 테스트 프레임워크는 필요하지 않다.

```bash
python -m unittest discover -s . -p "test_main.py" -v
```

저장소 루트에서 실행할 경우:

```bash
python -m unittest discover -s backend/tests/foodtruck-api-check -p "test_main.py" -v
```

`httpx.MockTransport`로 ComfyUI 응답을 대신하므로 실제 ComfyUI, Docker, GPU를 사용하지 않는다. 테스트 파일은 실행 이미지에 복사하지 않으므로 소스 폴더에서 실행한다.

검증 범위는 7개 테스트 메서드, 하위 사례를 포함해 총 24개다.

- 정상 작업 번호: HTTP 202와 기존 `accepted` 응답 유지.
- 작업 번호 누락: HTTP 502.
- `null`, 빈 문자열, 공백 문자열 및 숫자·불리언·배열·객체 타입의 작업 번호: HTTP 502.
- 객체가 아닌 JSON 응답: HTTP 502.
- 빈 본문, 비 JSON, 손상된 JSON 및 잘못된 문자 인코딩: HTTP 502.
- ComfyUI HTTP 400·500 응답: 기존 HTTP 502 처리 유지.
- 연결 실패·읽기 타임아웃: 기존 HTTP 503 처리 유지.

## 자주 쓰는 관리 명령

| 작업 | 명령 |
| --- | --- |
| 상태 확인 | `sudo docker compose ps` |
| 최근 로그 | `sudo docker compose logs --tail 50 api-check` |
| 로그 계속 보기 | `sudo docker compose logs -f --tail 50 api-check` |
| ComfyUI 로그 | `sudo docker logs --tail 50 quokka-comfyui` |
| 실행 중인 컨테이너 재시작 | `sudo docker compose restart api-check` |
| 코드·워크플로·의존성 변경 반영 | `sudo docker compose up -d --build` |
| FastAPI 중지 | `sudo docker compose stop api-check` |
| 중지한 FastAPI 시작 | `sudo docker compose start api-check` |
| 테스트 FastAPI 컨테이너 정리 | `sudo docker compose down` |

코드와 워크플로는 이미지 빌드 시 복사된다. 파일을 수정한 뒤에는 재빌드가 필요하며, `restart`만으로는 수정 내용이 반영되지 않는다.

이 Compose에서 `down`을 실행해도 별도로 관리하는 `quokka-comfyui`와 외부 네트워크 `quokka-app-net`은 제거하지 않는다.

## 오류 해결

| 증상 | 확인 및 조치 |
| --- | --- |
| `unknown shorthand flag: 'd'` 또는 `unknown command: docker compose` | `sudo docker compose version` 확인. Ubuntu 배포 Docker라면 위 Compose·Buildx 설치 절차 적용. |
| 외부 네트워크를 찾을 수 없음 | `quokka-app-net` 생성 여부 및 이름 확인. |
| `/checks/comfyui`가 HTTP 503 반환 | ComfyUI 실행 상태, 두 컨테이너의 공용 네트워크 연결, `COMFYUI_URL` 확인. |
| `/tests/generate`가 HTTP 404 반환 | 8001번 포트 사용 여부 확인. `main.py`에 경로가 있는지 확인한 뒤 재빌드. |
| 생성 요청이 HTTP 500 반환 | `sd15_background_v1.json`의 존재·JSON 문법·이미지 포함 여부 확인. |
| 생성 요청이 HTTP 502 반환 | 응답 `detail`과 ComfyUI 로그 확인. 체크포인트·노드·워크플로 입력 또는 응답 JSON과 유효한 `prompt_id`를 확인. 접수 여부가 불명확하면 재요청 전에 큐·이력 확인. |
| 생성 요청이 HTTP 503 반환 | ComfyUI 주소, 네트워크, 응답 지연 및 타임아웃 확인. 접수 여부가 불명확하면 재요청 전에 ComfyUI 큐·이력 확인. |
| 포트 사용 중 오류 | `sudo docker ps`와 `sudo ss -ltnp`로 8001번 사용 주체 확인. 필요하면 Compose의 호스트 포트를 조정. |
| `{}`만 조회됨 | 반환된 작업 번호와 ComfyUI 인스턴스가 맞는지 확인하고, 잠시 후 같은 번호로 재조회. |

등록된 FastAPI 경로는 다음 명령으로 확인할 수 있다.

```bash
curl -fsS http://127.0.0.1:8001/openapi.json | python3 -c 'import json,sys; print("\n".join(json.load(sys.stdin)["paths"]))'
```

## 보안 및 운영 범위

- 현재 포트 게시 설정은 서버 루프백 주소 `127.0.0.1`을 사용한다. 문서의 `curl` 명령도 서버 내부 실행 기준이다.
- 테스트 FastAPI에는 사용자 인증이나 생성 요청 횟수 제한이 구현돼 있지 않다. 외부 공개 시 접근 제어를 포함한 보안 검토가 필요하다.
- 비밀키, 실제 환경변수 파일, 사용자 데이터, 생성 모델 파일은 커밋하지 않는다.
- 이번 검증 범위는 테스트 배포와 ComfyUI 연결이다. 실제 서비스의 인증, HTTPS 경로, R2 저장, 데이터 보관·삭제, 모니터링·CI/CD 구성은 후속 작업이다.

## 실제 백엔드 배포로 전환할 때

백엔드 담당자에게 실제 코드 경로, Python 버전, 의존성, 실행 명령, 환경변수 이름과 전달 방법, 상태 확인 주소를 전달받는다. 이후 빌드 정의의 복사 경로·실행 명령과 Compose 설정을 맞추고 동일한 연결 검증을 수행한다. 서비스 API 요청·응답과 공통 스키마는 저장소의 `shared/contracts/` 또는 `shared/schemas/`에서 합의한다.

## 참고

- [Docker Compose 네트워크](https://docs.docker.com/compose/how-tos/networking/)
- [Docker 네트워크 연결](https://docs.docker.com/reference/cli/docker/network/connect/)
- [Docker Compose 종료 및 제거 범위](https://docs.docker.com/reference/cli/docker/compose/down/)
- [Ubuntu Docker Compose 패키지](https://packages.ubuntu.com/jammy-updates/docker-compose-v2)
- [ComfyUI API 경로](https://docs.comfy.org/development/comfyui-server/comms_routes)
- [ComfyUI 결과 이미지 다운로드 예제](https://github.com/Comfy-Org/ComfyUI/blob/master/script_examples/websockets_api_example.py)
