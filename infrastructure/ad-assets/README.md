# 원본 사진과 생성 결과의 저장 경로

## VM 비공개 원본 업로드

Backend가 매장 권한을 확인하고 원본에 배정한 `store_id`와 `source_asset_id`,
해당 런타임의 이미지 제한값을 VM 운영자에게 제공한다. 운영자는 승인된 비공개 경로로
사진을 받아 개발 VM에서 다음 명령을 실행한다. 제한값은 기존 실행 프로필과 일치해야 한다.

```sh
sudo bash /opt/quokka-ad-assets/stage-source-vm.sh \
  "$STORE_ID" "$SOURCE_ASSET_ID" "$MAX_WIDTH" "$MAX_HEIGHT" "$MAX_PIXELS" < "$SOURCE_PHOTO"
```

완료 경로는 `/var/lib/quokka-ad-assets/sources/<store_id>/<source_asset_id>/`다.

- `original`에 원본 바이트, `photo_asset.json`에 기존 v6z6 형식의 ID·매장 ID·MIME·길이·SHA-256·치수를 보관한다.
- JPEG와 단일 프레임 PNG, 최대 10 MiB를 허용한다. 확장자 대신 파일 형식과 실제 디코딩을 검사한다.
- 원본과 메타데이터를 함께 저장한 뒤 디렉터리 이름을 한 번에 바꾼다. 동일 ID와 동일 바이트는 `already_staged`를 반환하며 다른 바이트는 거절한다.
- VM 실행 UID/GID는 `1007:1008`이다. 디렉터리는 `0700`, 파일은 `0600`이다.
  도구는 기존 실행 이미지의 Pillow·Image 검증기를 사용하며 Docker 네트워크는 차단한다.
- 업로드 도구는 운영자용이다. 점주 앱의 사진 접수, 점주별 저장 한도, 보관·삭제,
  완료 파일을 광고 작업과 연결하는 처리는 Backend 작업 인계 규격과 함께 연결한다.

인계 시 승인된 작업의 `store_id`, `source_asset_id`, `source_sha256`을 메타데이터와
대조한다. 그 작업의 private profile에서 `photo_asset_file`은 해당 JSON을, 기존
`submission_file`의 `photo_base64`는 `original`의 동일한 바이트를 사용한다.
작업에 해당하는 번들만 읽기 전용으로 전달한다. 기존 소유권·매장 권한·실행 승인
검사는 그대로 적용된다.

## 생성 결과의 R2 저장과 조회

`feat/v6z6-r2-job-credentials`의 기존 방식에 따라 Backend 워커가 DB에 저장된 SNS·랜딩
dispatch ID로 결과 키 8개를 계산한다. 내부 발급기의 120초 자격증명을 사용해
`quokka-dev-ad-results` 버킷에 저장한다.

```text
stores/<store_id>/ad-jobs/<job_id>/revisions/<revision>/<channel>/<attempt>/<asset_uuid>.<ext>
```

키에 쓰기 전 기존 객체를 확인하고, 새 객체는 조건부 PUT으로 저장한다. 응답 유실이나
객체 존재 시 같은 키를 GET하여 내용·길이·SHA-256을 대조한다. 원본은 발급 대상에
포함되지 않는다. 점주 결과 이미지 조회는 기존 Backend 인증 경로에서 별도의 읽기
자격증명을 사용한다.

검증은 합성 JPEG/PNG의 업로드와 같은 파일 재처리, 충돌·손상·권한 차단, 결과 키 계산과
임시 권한, 모의 PUT·GET으로 수행한다. 운영자 도구 설치와 점주 앱의 파일 업로드 API
배포는 별개다.
