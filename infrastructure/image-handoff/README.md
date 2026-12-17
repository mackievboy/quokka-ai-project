# Image 승인 파일 전달용 VM 디렉터리

개발 VM의 `/var/lib/quokka-image-handoff`를 root 소유 `0700`으로 준비했다.
아래 두 디렉터리는 기존 Backend 작업 컨테이너의 UID/GID `1007:1008` 소유
`0700`이다. 호스트 경로는 관리자가 제어하고, 작업 컨테이너에는 필요한 하위
경로만 마운트한다. 인계 파일은 `0600`으로 게시한다.

| VM 경로 | 용도 |
| --- | --- |
| `/var/lib/quokka-image-handoff/outbox/<image_job_id>/` | Backend 입력 묶음 게시 |
| `/var/lib/quokka-image-handoff/inbox/<image_job_id>/` | Image 응답 회수 |

## 제한 SFTP 전달

VM의 기존 SSH 진입점에 `quokka-image-sftp` 전용 계정을 구성했다. 이 계정은
`/var/lib/quokka-image-sftp`에 격리되며 셸·포트 포워딩은 닫혀 있다.
SFTP의 `/outbox`에는 필요한 요청 사본을 읽기 전용으로 게시하고, `/inbox`는
응답 업로드 구역으로 사용한다. 업로드 파일은 해당 계정이 읽을 수 없으며
Backend 경로에 직접 쓰지 않는다. 운영자가 응답을 확인한 뒤 Backend inbox에
전용 UID/GID와 `0600`으로 별도 게시한다.

승인 키의 접속 종료 시각은 **2026년 12월 18일 19:00 KST**다. 키 자체의
만료와 별도로 `quokka-image-sftp-expiry.timer`가 등록 키를 비우고 이 계정의
남아 있는 세션에만 종료 신호를 보낸다. 기존 SSH 관리 계정은 이 설정의 대상에서
제외된다. 전용 키 참조와 접속 정보는 비공개로 전달한다.

`sftp_mock_fixture.py`는 해시 검증용 합성 입력 4개와 완료 표시만 게시한다.
비용 예약 참조나 permit을 포함하지 않는다. 회수 시험에서 전달기가
`/inbox/<image_job_id>/.issue-result.tmp`을 업로드한 후 `issue-result.json`으로
이름을 바꾼다. 모의 회수 도구가 기대하는 응답에는 봉투의 `request_id`와
`image_job_id`, `mock_only=true`, `status="mock_received"`만 포함한다.
실제 발급기는 이 시험에 연결하지 않는다.

개발 VM에서 받은 모의 응답을 회수한다.

```sh
sudo python3 -I -B /opt/quokka-image-handoff/sftp_mock_fixture.py \
  import-response "$REQUEST_ID" "$IMAGE_JOB_ID"
```

같은 요청 ID와 응답 바이트로 다시 실행하면 `mock_already_imported`를 반환한다.
최종 경로는 `/var/lib/quokka-image-handoff/inbox/<image_job_id>/issue-result.json`이다.
권한은 루프백 SFTP와 Backend UID 컨테이너에서 검증했다. Mac 전달기의 실제
왕복은 별도 시험이다.

## Backend 접수에서 모의 파일 자동 전달까지

Backend는 `QUOKKA_IMAGE_MOCK_ADMISSIONS_DIR`, `QUOKKA_IMAGE_MOCK_STORE_ID`,
`QUOKKA_IMAGE_MOCK_UNTIL`이 모두 설정되고 허용 시간이 남아 있을 때만 합성 인계를
활성화한다. 정상 인증과 접수가 끝나면 기존 작업 ID를 기반으로 요청 ID와 Image
작업 ID를 고정해 표식을 원자적으로 게시한다. 표식에는 세 ID와 `mock_only=true`만
포함한다. 파일 게시 실패 후 같은 접수 키로 다시 요청하면 저장된 Backend 작업을 재사용한다.
DB 커밋과 파일 게시 사이에서 프로세스가 종료된 경우에도 같은 접수 키로 복구한다.

개발 VM의 `/var/lib/quokka-image-handoff/mock-admissions`는 Backend 컨테이너
UID/GID `65532:65532`의 `0700` 디렉터리다. VM의 `quokka-image-mock-handoff.service`가
표식을 읽어 SFTP 응답 디렉터리를 준비하고 합성 요청 묶음을 게시한다. 응답이 올라오면
두 ID, `mock_only=true`, `status=mock_received`를 대조해 기존 Backend inbox에
UID/GID `1007:1008`과 파일 권한 `0600`으로 게시한다. 회수된 파일은 같은 응답을
다시 올려도 교체하지 않는다. 직접 `import-response`를 실행할 필요가 없다.

모의 서비스는 네트워크가 격리되어 있으며 **2026년 12월 18일 19:00 KST**까지 실행한다.
서비스 이름과 로그 확인 명령은 다음과 같다.

```sh
sudo systemctl status quokka-image-mock-handoff.service --no-pager
sudo journalctl -u quokka-image-mock-handoff.service -n 30 --no-pager
```

공유 개발 Gateway에서는 Hanbit 시험 매장의 광고 접수 경로만
`quokka-owner-api-mock-hanbit`으로 전달한다. 이 컨테이너는 기존 점주 API 배포 이미지와
같은 JWT와 DB 인가를 적용한다. 기존 점주 API 프로세스, 다른 매장과 결과 조회는
변경 대상에서 제외된다. 시험 경로는 `quokka-hanbit-mock-route-expiry.timer`로
**2026년 12월 18일 19:00 KST**에 원상 복구한다. 생성 승인 파일, 비용 증빙, 실행
permit을 만들지 않는다.

## VM 내부 모의 시험

`check_vm_spool.py`는 두 경로에 숨겨진 임시 폴더를 만든다. 합성 입력 4개의
SHA-256을 담은 `handoff-complete.json`까지 게시됐을 때만 모의 응답을 만든다.
같은 요청이 다시 들어오거나 응답 파일이 유실되면 임시 SQLite에서 동일 바이트를
회수하며, 기존 ID의 입력이 바뀌었거나 파일 해시가 틀리면 거부한다.
모의 파일과 모의 원장은 시험 종료 시 정리된다. 이 시험은 Mac 발급기 호환
검증을 대체하지 않는다. 비용 예약 참조와 실행 permit은 만들지 않는다.

시험 명령은 관리자 권한으로 실행하며 Python 3.12 이미지에는 두 디렉터리만
마운트한다. 외부 연결과 자격증명 없이 동작한다.

```sh
sudo docker run --rm --pull never --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges --user 1007:1008 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=8m,mode=1777 \
  --mount type=bind,src=/var/lib/quokka-image-handoff/outbox,dst=/vm-spool/outbox \
  --mount type=bind,src=/var/lib/quokka-image-handoff/inbox,dst=/vm-spool/inbox \
  --entrypoint python -i python:3.12-slim -I -B - < check_vm_spool.py
```
