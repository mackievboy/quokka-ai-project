# ComfyUI 실행 환경과 배포 초안

기준일: 2026-11-27. GCP 서버의 실행 환경, GPU 상태 조회 복구 이력, 로컬 빌드와 GCP 테스트 결과를 기록한다.

이 폴더의 Dockerfile로 빌드한 검증용 ComfyUI에서 기본 워크플로의 PNG 생성을 확인했다. 기존 서버를 Compose로 전환하는 작업은 남아 있다.

## 파일과 책임

| 파일 | 역할 |
| --- | --- |
| `Dockerfile` | 서버의 Dockerfile 내용을 바탕으로 ComfyUI 소스 커밋을 고정한 빌드 초안 |
| `compose.yaml` | GPU, 루프백 포트, 네트워크, 데이터 연결을 명시한 실행 초안 |
| `.env.example` | 데이터 경로 설정 예시. 비밀정보 없음 |
| `.dockerignore` | 로컬 데이터와 환경변수 파일을 빌드 컨텍스트에서 제외 |

주 관리 영역은 인프라다. 이미지 담당자와 ComfyUI·모델·커스텀 노드 호환성을, 백엔드 담당자와 접속 주소·중단 영향을 검토한다. 이 파일 추가는 실제 서비스 간 요청·응답 계약을 확정하지 않는다.

## 확인된 실행 환경

| 항목 | 2026-11-27 확인 값 |
| --- | --- |
| 서버 GPU | NVIDIA L4 1개, 메모리 23,034MiB |
| 서버 드라이버 | `620.70.06` |
| Docker | `29.1.3` |
| cgroup | 드라이버 `systemd`, 버전 `2` |
| 실행 컨테이너 | `quokka-comfyui` |
| 현재 이미지 태그 | `quokka-comfyui:1` |
| 현재 이미지 ID | `sha256:e638faa527f4d376099bc1aeba163e460d2d0f7f2e38edbb475baad0e3252eaa` |
| 현재 이미지 RepoDigest | `quokka-comfyui@sha256:e638faa527f4d376099bc1aeba163e460d2d0f7f2e38edbb475baad0e3252eaa` |
| 이미지 플랫폼 | `linux/amd64` |
| 발견한 서버 Dockerfile | `/home/spai1316/comfyui-deploy/Dockerfile` |
| 서버 Dockerfile의 기반 이미지 | `pytorch/pytorch:2.13.0-cuda13.0-cudnn9-runtime` |
| 실제 Python | `3.12.3` |
| 실제 PyTorch | `2.13.0+cu130` |
| PyTorch 빌드의 CUDA | `13.0` |
| 실행 컨테이너의 ComfyUI 커밋 | `5ea159fa614bca9fb38a25a099189d6d0b4f3597` |
| 작업 경로 | `/opt/ComfyUI` |
| Entrypoint | `null` |
| 시작 명령 | `/opt/venv/bin/python main.py --listen 0.0.0.0 --port 8188` |
| GPU 요청 | 사용 가능한 GPU 전체. `Count: -1`, `Capabilities: [[gpu]]` |
| 컨테이너 런타임 | `runc` |
| 재시작 정책 | `unless-stopped` |
| 현재 네트워크 | `quokka-app-net`과 기본 `bridge` |
| 호스트 포트 | `127.0.0.1:8188` → 컨테이너 `8188` |

RepoDigest 조회 결과만으로 외부 레지스트리에서 이미지를 내려받을 수 있다고 판단하지 않는다. 서버 Dockerfile의 시작 명령과 기반 이미지 이름은 실행 환경과 일치하지만, 해당 파일로 현재 이미지가 만들어졌는지는 빌드 이력으로 확인하지 못했다.

### 데이터와 파일 보존

다섯 경로 모두 읽기·쓰기가 가능한 bind mount다. 접속 사용자의 홈은 `/home/spai1318`이지만 데이터는 `/home/spai1316` 아래에 있으므로 `~/comfyui-data`로 대체하지 않는다.

| 서버 경로 | 컨테이너 경로 | 용도 |
| --- | --- | --- |
| `/home/spai1316/comfyui-data/input` | `/opt/ComfyUI/input` | 입력 이미지 |
| `/home/spai1316/comfyui-data/output` | `/opt/ComfyUI/output` | 생성 이미지 |
| `/home/spai1316/comfyui-data/user` | `/opt/ComfyUI/user` | 사용자 설정 |
| `/home/spai1316/comfyui-data/custom_nodes` | `/opt/ComfyUI/custom_nodes` | 커스텀 노드 |
| `/home/spai1316/comfyui-data/models` | `/opt/ComfyUI/models` | 모델 |

이 폴더들은 컨테이너 삭제와 별개로 호스트에 남는다. 호스트 디스크 장애에 대비한 별도 백업, 파일 권한, 커스텀 노드 버전·추가 의존성은 아직 확인하지 않았다. 위 경로 밖의 컨테이너 내부 변경도 보존 여부를 별도로 확인해야 한다.

### 테스트 API와 연결

- 컨테이너: `quokka-api-check-api-check-1`
- 호스트 포트: `127.0.0.1:8001` → 컨테이너 `8000`
- 네트워크: `quokka-app-net`
- 재시작 정책: `unless-stopped`
- API에서 ComfyUI로 접속하는 주소: `http://quokka-comfyui:8188`
- 서버의 테스트 API 자료: `/home/spai1318/foodtruck-api-check/`
- 저장소의 자료와 회귀 테스트: [테스트 API README](../../backend/tests/foodtruck-api-check/README.md)

## GPU 상태 조회 오류와 복구 이력

2026-11-27 사용자가 다음 순서로 점검했다.

1. 컨테이너 내부 `nvidia-smi`가 `Failed to initialize NVML: Unknown Error`로 실패했다.
2. 호스트 `nvidia-smi`는 L4를 정상 조회했다. PID `15221`의 ComfyUI Python 프로세스가 약 2.3GiB를 점유했다.
3. ComfyUI `/queue`의 실행·대기 작업이 모두 0개임을 확인했다.
4. 사용자가 ComfyUI 컨테이너를 재시작했다.
5. 컨테이너 내부 `nvidia-smi`가 정상으로 복구됐다. 당시 ComfyUI 프로세스의 GPU 메모리는 약 186MiB였다.
6. 테스트 API `/health`와 `/checks/comfyui`의 정상 응답을 확인했다.

이 복구 점검에서는 기존 컨테이너의 GPU 상태 조회와 HTTP 연결을 확인했다. 이미지 생성은 아래 GCP 점검에서 별도 컨테이너로 확인했다.

NVIDIA는 컨테이너 설정 갱신이나 일부 `systemd` cgroup 환경에서 GPU 접근이 유실되는 사례를 설명한다. 현재 증상과 관련된 원인 후보이지만, 이 서버에서 `daemon-reload`가 실행됐는지와 직접 원인은 미확인이다. 이번 재시작이 재발 방지 조치까지 완료했다는 의미는 아니다. [NVIDIA 공식 문제 해결 문서](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/troubleshooting.html#containers-losing-access-to-gpus-with-error-failed-to-initialize-nvml-unknown-error)

### 같은 증상이 발생했을 때의 조회

아래 명령은 GCP 서버 SSH 터미널에서 실행한다.

```bash
nvidia-smi
sudo docker exec quokka-comfyui nvidia-smi
sudo docker top quokka-comfyui -eo pid,args
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8188/queue \
  | python3 -c 'import json,sys; q=json.load(sys.stdin); print("실행 중:", len(q["queue_running"])); print("대기 중:", len(q["queue_pending"]))'
```

진행·대기 작업과 팀원의 사용 여부를 확인하고 중단 승인을 받은 뒤, 이번에 효과가 확인된 복구 시도는 다음과 같다. 승인 시점과 점검 사이에 새 요청이 들어오지 않도록 사용 시간을 조율한다.

```bash
sudo docker restart quokka-comfyui
sudo docker exec quokka-comfyui nvidia-smi
curl --fail-with-body --max-time 10 http://127.0.0.1:8001/health
curl --fail-with-body --max-time 10 http://127.0.0.1:8001/checks/comfyui
```

기대 HTTP 응답은 각각 `{"status":"ok"}`, `{"status":"ok","comfyui":"reachable"}`다. 같은 오류가 반복되거나 재시작 후에도 지속되면 런타임·Toolkit 버전과 장애 발생 시점 기록을 추가 수집한다. Docker 전체 재시작, 드라이버 교체, cgroup 변경은 다른 컨테이너에 영향이 있으므로 별도 협의한다.

## 배포 초안과 현재 서버의 차이

| 항목 | 현재 확인 값 | 이 폴더의 초안 |
| --- | --- | --- |
| ComfyUI 소스 | Dockerfile은 기본 브랜치를 얕게 clone | 확인된 전체 커밋 SHA를 fetch·checkout하고 일치 검사 |
| 이미지 태그 | `quokka-comfyui:1` | `quokka-comfyui:5ea159f-draft`로 분리 |
| 네트워크 | 기본 `bridge`와 `quokka-app-net` | 서비스 간 연결에 쓰는 `quokka-app-net`만 명시. 기본 `bridge`에 의존하는 사용처가 없는지 적용 전 확인 |
| GPU 설정 | 사용 가능한 GPU 전체 요청 | Compose의 NVIDIA GPU 예약에서 `count: all`로 명시 |
| 데이터 경로 | 다섯 bind mount | 동일한 하위 경로를 사용. `COMFYUI_DATA_DIR` 필수, 없는 폴더를 자동 생성하지 않음 |
| 관리 방식 | 현재 컨테이너의 원래 생성 명령 미확인 | 프로젝트 `quokka-comfyui-deploy`의 Compose 서비스 `comfyui` |

초안은 기존 컨테이너 이름과 접속 주소를 유지하도록 `container_name: quokka-comfyui`를 사용한다. 현재 컨테이너가 존재하면 새 Compose가 그대로 인수하지 않으며 이름·포트 충돌이 발생할 수 있다. 전환 절차와 복구 계획을 준비하기 전에는 `up`이나 기존 컨테이너 삭제를 실행하지 않는다.

### 재현성의 현재 범위

ComfyUI 소스 커밋을 고정했지만 기반 이미지는 태그 기준이며, apt·pip 패키지와 외부 볼륨의 커스텀 노드·모델은 완전히 고정하지 않았다. 따라서 기존 이미지와의 동일성이나 비트 단위 재현성을 보장하지 않는다. 기반 이미지 digest 확보, 전체 의존성 기록, 커스텀 노드·모델 목록 관리는 후속 과제다.

## 로컬 정적 검증

저장소 루트에서 Docker Compose 플러그인으로 실행한다. 아래 명령은 설정을 해석하며, 이미지를 빌드하거나 GPU 컨테이너를 시작하지 않는다. 예시 파일은 서버 데이터 경로를 지정하지만 실제 경로 존재·권한까지 검증하지는 않는다.

```bash
docker compose --env-file infrastructure/comfyui/.env.example -f infrastructure/comfyui/compose.yaml config --quiet
```

실제 설정은 `.env.example`을 참고해 별도 `.env`에 작성한다. `.env`는 Git에 포함하지 않는다. 서버에서 필요한 `quokka-app-net`과 데이터 폴더가 이미 존재하는지 적용 전에 별도로 확인한다. 이 초안은 공용 네트워크를 자동 생성하지 않는다.

### 검증 상태

- 서버 확인 완료: 기존 컨테이너의 GPU 조회 복구, 테스트 API 상태, API에서 ComfyUI로 HTTP 연결.
- 로컬 확인 완료(2026-11-27, Docker Compose `v5.6.1`): Compose 구문·변수 해석, 데이터 경로 설정 누락·빈 값의 거부, 루프백 포트·전체 GPU 요청·외부 네트워크·다섯 bind mount와 자동 폴더 생성 방지 설정.
- 로컬 빌드 확인: 사용자가 Windows PC에서 빌드한 `quokka-comfyui:5ea159f-draft`에서 `git rev-parse HEAD`를 실행했다. 출력 `5ea159fa614bca9fb38a25a099189d6d0b4f3597`이 Dockerfile에 지정한 커밋과 일치했다.
- 새 이미지의 런타임 확인: 로컬 임시 컨테이너에서 Python `3.12.3`, PyTorch `2.13.0+cu130`, PyTorch 빌드의 CUDA `13.0`을 확인했다. GPU를 연결하지 않고 PyTorch를 가져오는 것까지 검증했다.

### GCP에서 기본 이미지 생성

GCP에서 같은 Dockerfile로 `quokka-comfyui:5ea159f-draft`를 빌드하고 `quokka-comfyui-verify`를 `127.0.0.1:18188`에 띄웠다. 기존 ComfyUI는 `8188`에서 실행을 유지했다. 검증용 컨테이너에는 기존 모델 폴더를 읽기 전용으로 연결했다.

테스트 워크플로 `sd15_background_v1.json`을 검증용 ComfyUI의 `POST /prompt`에 직접 제출했다. 사용자가 검증용 컨테이너의 `/opt/ComfyUI/output`에 PNG가 생성된 것을 확인했다. 이 결과로 새 이미지의 서버 시작, 기본 모델 읽기, 워크플로 실행과 파일 저장을 확인했다.

새 컨테이너의 CUDA 장치 조회 출력과 요청별 완료 이력은 기록되지 않았다. 새 컨테이너의 FastAPI 연동, 커스텀 노드 호환성, 기존 서비스의 Compose 전환, 서버 재부팅 복구는 별도 검증 항목이다.

## 서버 적용 전 남은 작업

1. 로컬 정적 검증 결과를 검토하고, 이미지 담당자와 커스텀 노드·모델 및 의존성을 확인한다.
2. 기존 컨테이너의 원래 실행 옵션, 마운트 밖 변경, 데이터 백업과 기존 이미지 보존·롤백 방법을 확보한다.
3. 검증용 컨테이너의 CUDA 장치 조회 결과를 기록하고, 기존 서비스 전환 전에 필요한 커스텀 노드와 워크플로를 점검한다.
4. 공유 서버의 중단 시간을 조율한 뒤 기존 컨테이너를 Compose 관리로 옮기고, GPU 인식, FastAPI 연동, 실제 이미지 생성을 검증한다.
5. 재부팅 복구와 NVML 오류 재발 여부를 별도 검증한다.

실제 백엔드 구조가 정해지면 해당 서비스의 연결 계약을 별도 반영한다. 테스트용 코드에 대한 CI 추가는 이번 초안에 포함하지 않는다.

## 참고

- [고정한 ComfyUI 커밋](https://github.com/Comfy-Org/ComfyUI/commit/5ea159fa614bca9fb38a25a099189d6d0b4f3597)
- [Docker Compose GPU 설정](https://docs.docker.com/compose/how-tos/gpu-support/)
- [Docker Compose 네트워크](https://docs.docker.com/reference/compose-file/networks/)
