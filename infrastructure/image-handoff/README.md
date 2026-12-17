# 매장별 Image 파일 인계

Gateway는 점주 광고 접수를 공통 관리 Backend
`app.owner_management_dev:create_app --factory`로 전달한다. 매장별 location이나
sidecar를 추가할 필요가 없다. 관리 Backend가 JWT와 매장 권한을 확인하고,
완료된 원본이 지정된 경우 기존 원본 바인딩을 같은 DB 트랜잭션에서 보존한다.
그 후 서버 설정에서 해당 `store_id`의 Image scope를 선택한다.

## 서버 설정

모의 인계를 사용하는 관리 Backend에 다음 세 설정을 함께 공급한다. 기본값은 비활성이다.

| 환경 변수 | 값 |
| --- | --- |
| `QUOKKA_IMAGE_MOCK_ADMISSIONS_DIR` | Backend 실행 UID가 소유하는 `0700` 인계 큐의 절대 경로 |
| `QUOKKA_IMAGE_MOCK_ROUTES_FILE` | 아래 형식의 서버 관리 JSON 절대 경로 |
| `QUOKKA_IMAGE_MOCK_UNTIL` | 시간대가 포함된 ISO 8601 종료 시각 |

```json
{
  "00000000-0000-4000-8000-000000000001": "synthetic-first",
  "00000000-0000-4000-8000-000000000002": "synthetic-second"
}
```

JSON 키는 정규화된 매장 UUID다. scope는 1~32자리 소문자 영숫자와 하이픈이다.
한 scope를 여러 매장에 할당하거나 중복 키가 있는 설정은 거부한다. 파일은 root 또는
서비스 계정이 소유하고 다른 계정이 쓸 수 없어야 한다. 컨테이너에는 읽기 전용으로
마운트한다. 운영자가 매장을 추가하거나 scope를 변경할 때만 맵을 갱신하고 Backend를
다시 불러온다. 클라이언트는 scope를 지정할 수 없다. 맵에 없는 매장의 정상 광고
접수는 유지되며 모의 인계 파일은 게시되지 않는다.

## 파일 인계

접수 후 큐 표식에는 Backend 작업·요청·Image 작업 ID, 매장 ID, scope,
`mock_only=true`가 들어간다. 원본 바이트·Brief·인증정보는 들어가지 않는다.
요청 ID와 Image 작업 ID는 Backend 작업 ID에 고정한다. 게시에 실패하면 같은 접수
멱등 키 재시도로 기존 DB 작업을 사용해 복구한다. 재접수에서 기존 scope를 임의로
재할당하거나 이전 파일을 덮어쓰지 않는다.

VM 모의 서비스는 큐를 읽어 SFTP의 `/inbox/<image_job_id>/`를 준비하고
`/outbox/<image_job_id>/`에 합성 입력 4개와 완료 표시를 게시한다.
완료 표시는 운영 전송 형식과 같이 `schema_version: 1`과 파일별 SHA-256만
포함한다. 합성 입력은 운영 승인에 필요한 비용 증빙이나 실사진을 포함하지 않는다.
Mac에서는 운영 승인 발급을 실행하지 않는 모의 응답기가 필요하다.

모의 응답기는 임시 파일을 업로드하고 `issue-result.json`으로 이름을 바꾼다.
응답은 동일한 `request_id`와 `image_job_id`, `mock_only: true`,
`status: "mock_received"`를 포함한다. VM에서 두 ID와 모의 상태를 대조한 뒤
`/var/lib/quokka-image-handoff/inbox/<image_job_id>/issue-result.json`을
Backend UID/GID `1007:1008`, 파일 권한 `0600`으로 게시한다. SFTP 업로드
구역은 계속 쓰기 전용이며 응답 사본을 덮어쓰지 않는다. VM의 기존 큐 표식도
합성 회수 작업을 마칠 수 있도록 읽기 호환성을 유지한다.

## 운영 permit 경계

실제 실행에서는 같은 서버 매핑을 `FileBindingPermitProvider`의
`store_scopes`로 공급할 수 있다. 이 경우 설정에 없는 매장과 사실 정보의
scope가 서버 매핑과 다른 작업을 차단한다. `open_signal_path=None`을 사용하면
각 작업 폴더의 `open.json`을 사용한다. 기존 단건 프로필의 고정 경로도 계속
지원한다. #116의 비용 정책, permit 바인딩, 지문, 만료 및 재처리 검증은 유지한다.
실제 비용 예약, permit 발급·회수, 모델 실행은 승인된 제공자와 정책을 연결할 때까지
활성화하지 않는다.

## 개발 VM 모의 검증

기존 단일 매장 sidecar는 격리 시험용 배포다. 관리 런타임을 적용할 때 공통 점주
upstream으로 전환하고 그 sidecar의 매장 전용 location은 제거한다. 원본 포함 접수는
관리 런타임의 승인된 DB·원본 저장 설정이 먼저 적용돼야 한다.

`quokka-image-mock-handoff.service`는 모의 큐를 읽는 격리 서비스다. 서비스
종료 시각과 SFTP 키의 만료는 별도로 관리한다.

```sh
sudo systemctl status quokka-image-mock-handoff.service --no-pager
sudo journalctl -u quokka-image-mock-handoff.service -n 30 --no-pager
```

`check_vm_spool.py`로 원자적 요청 게시, 응답 유실 후 동일 바이트 복구,
지문 불일치와 같은 요청 ID의 입력 충돌 거부를 시험한다.
