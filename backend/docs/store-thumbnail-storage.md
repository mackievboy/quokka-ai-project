# 매장 공개 썸네일 Backend 연결

PR #127의 `5ab83b029b5cd254818f5aea35faca8ea73201d9`에 대한 Backend 보완이다.
생산자는 R2 발급기, 소비자는 점주 관리 API와 단건/일괄 백필이다. 공개 API 필드와
발급기의 기존 요청·응답·권한 계약은 유지한다. 리뷰 대상은 Backend·DB 담당
`jins091125`, 발급기·TLS·배포 설정은 인프라 담당 `seolwoom`이다.

## 동일 factory 설정

관리 API와 백필 프로세스 모두 아래 값을 사용한다. 자동 활성화하지 않는다.

```dotenv
OWNER_THUMBNAIL_STORAGE_FACTORY=app.store_thumbnail_storage:create_thumbnail_storage
THUMBNAIL_MAX_BYTES=1048576
```

아래 값은 환경별 배포 설정으로 공급한다. 문서·Git·클라이언트에 실제 비밀값을 쓰지 않는다.

| 환경변수 | 값과 의미 |
|---|---|
| `OWNER_THUMBNAIL_R2_ENDPOINT` | 발급기의 계정과 동일한 `https://<32자리 계정 ID>.r2.cloudflarestorage.com` |
| `OWNER_THUMBNAIL_ISSUER_ORIGIN` | 신뢰한 발급기의 HTTPS origin. 경로·query·fragment 없음 |
| `OWNER_THUMBNAIL_ISSUER_CA_CERT` | 해당 프로세스에서 읽을 수 있는 발급기 CA 파일의 절대 경로 |
| `OWNER_THUMBNAIL_ISSUER_UPLOAD_BEARER` | 발급기 `R2_THUMBNAIL_UPLOAD_SERVICE_BEARER`와 같은 전용 비밀값 |

썸네일 Bearer는 원본 사진·공개 읽기·광고 결과 발급 Bearer와 분리한다.
factory는 `/internal/r2/store-thumbnail-upload-credentials`에 `store_id`, `asset_id`만
전송하고, 버킷 `quokka-dev-store-thumbnails`·객체 key·R2 endpoint·만료·인증정보
형식을 확인한다. 임시 자격증명은 썸네일 단일 key의 `PutObject + GetObject`를 유지한다.
R2는 업로드 전 GET, 조건부 PUT, 업로드 후 GET과 SHA-256 검증을 수행한다.
PUT 응답이 유실되어도 같은 key를 GET으로 확인하고 PUT을 반복하지 않는다.

원본 다운로드에는 기존 `OWNER_SOURCE_STORAGE_FACTORY`와 원본 버킷 자격증명을
그대로 사용한다. 원본 업로드 예약 시간 `OWNER_SOURCE_RESERVATION_SECONDS`도 필요하다.
백필에서 원본 읽기만 필요하다면 기존 `app.owner_source_storage:create_worker_read_storage`를
`OWNER_SOURCE_STORAGE_FACTORY`로 지정할 수 있다. 썸네일 factory 값은 관리 API와 동일하다.

`backend/Dockerfile*`의 `COPY app/ ./app/`에 새 모듈이 포함된다. 기본 API 이미지의
requirements만으로는 JPEG 처리에 필요한 의존성이 준비되지 않는다. 기존 점주 원본
사진 기능에 사용하는 승인된 이미지 처리 의존성(Pillow 11.1.0 및 검증 패키지)을
포함한 실행 프로필을 유지해야 한다. `Dockerfile.v6z6`에는 백필 스크립트도 포함한다.
관리 API 명령을 명시적으로 지정하는 기존 방식은 유지한다. 이 변경은 의존성 파일이나
이미지 배포를 변경하지 않는다.

## 정합성과 실패 추적

- 시작 시 권한 감사뿐 아니라 매 요청의 DB 트랜잭션 감사에도 썸네일 활성화 설정을 전달한다.
  원본 읽기 전용 역할의 감사는 유지한다. Migration과 기능 활성화 설정을 함께 맞춘다.
- 기존 썸네일 재사용 시 매장 잠금과 행 잠금 안에서 원본 ID·썸네일 ID·공개 가능 상태를
  다시 확인하고 썸네일 행도 잠근다. 중간 변경은 기존 `VERSION_CONFLICT` 409로 반환한다.
- 업로드 시도 전에 `store_thumbnail event=upload_started`와 `store_id`, `asset_id`,
  `object_key`를 기록한다. 업로드 검증 후 `uploaded`, DB commit 확인 후 `linked`를 기록한다.
  오류·취소·복구 중 경쟁으로 연결을 건너뛰면 `upload_uncertain`, `link_uncertain`,
  `link_skipped`로 대조 대상을 남긴다. 원본 바이트·JWT·Bearer·R2 자격증명은 기록하지 않는다.
- 프로세스 종료나 DB commit 응답 유실을 포함하여 `linked` 로그가 없다는 이유만으로
  객체를 삭제하면 안 된다. 로그를 보존하고, 작업 종료 후 해당 UUID가 `stores.thumbnail_asset_id`에
  참조되는지와 `image_assets` 상태를 별도의 승인된 읽기 세션에서 대조한다. 참조가 있거나
  진행 중인 작업·commit 결과가 불명확하면 보존한다. 미참조로 확인한 후보의 삭제 시점·권한은
  인프라 담당자와 협의한다. 이 변경은 DeleteObject 권한이나 자동 삭제 작업을 추가하지 않는다.

## 검증과 적용 순서

로컬 검증은 합성 데이터·HTTP 모의 전송·가짜 DB 연결만 사용한다. 새 factory를 통한
GET → PUT 응답 유실 → GET·SHA-256 검증, 잘못된 버킷·key·endpoint·만료 거부,
원본 읽기 경로 회귀, 잠금 안에서의 썸네일 재사용 충돌을 확인한다.

2026-12-18 Windows / Python 3.12.10 / 격리된 Pillow 11.1.0 환경에서 관련 16개
테스트 모듈을 실행했다. 전체 222건 중 200건 통과, 기존 이미지 검증 패키지에 의존하는
22건 Skip, 실패·오류 0건이다. 썸네일·새 factory·백필 테스트 26건은 모두 실행했다.
전체 Backend 테스트, 실제 PostgreSQL RLS·R2·발급기 공동 연결, Docker 이미지 빌드,
실제 앱은 이번 검증에 포함하지 않았다. 백필 `--help` 직접 실행과 `git diff --check`도 확인했다.

썸네일 관련 테스트만 다시 실행하는 명령은 다음과 같다. 저장소 루트에서 실행하며
승인된 테스트 의존성과 `backend`, `backend/tests`를 Python import 경로에 준비한다.

```text
python -m unittest discover -s backend/tests -p "test_store*thumbnail*.py"
```

개발 환경 공동 검증은 별도 승인된 세션에서 Migration·발급기 설정·Backend 이미지를
맞춘 뒤 수행한다. 관리 API 활성화와 백필에 위 factory 값을 동일하게 지정하고,
쿼카 닭강정 매장 한 건의 `thumbnail_asset_id`, 공개 `thumbnail_url`, 실제 앱 사진을 확인한다.
이 문서의 작성이나 로컬 테스트는 DB 적용·발급기 배포·실서비스 확인을 의미하지 않는다.

백필은 기본 dry-run이다. 예시 명령은 저장소 루트에서 실행한다.

```text
python backend/scripts/backfill_store_public_thumbnails.py --dry-run --store-id <UUID>
```

`--apply`는 DB와 R2를 변경하므로 대상 환경·단건 UUID를 확인한 승인된 실행에서만 사용한다.
