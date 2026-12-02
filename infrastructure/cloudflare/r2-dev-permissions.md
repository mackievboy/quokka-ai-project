# 개발용 R2 권한 초안

개발 환경의 매장 대표 이미지 파생본을 비공개 R2 버킷에 저장한다. Backend는 검증된 파생본을 업로드하고 공개 자격을 확인한 뒤 HTTPS로 중계한다. Infra는 버킷·자격증명과 정리 작업을 관리하고, Backend가 확정한 객체만 삭제한다. 검토 기준은 [PR #20의 이미지 중계·정리 상세안](https://github.com/mackievboy/quokka-ai-project/pull/20)과 [Infra 협의 댓글](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7273794552)이다.

## 버킷과 객체 키

- 개발용 버킷으로 `quokka-dev-store-thumbnails`를 생성해 권한 검증에 사용했다. 운영은 별도 버킷과 자격증명을 사용한다. 개발 버킷에는 `r2.dev` 공개 주소와 버킷 연결 커스텀 도메인을 설정하지 않는다. [Cloudflare 공개 버킷 문서](https://developers.cloudflare.com/r2/buckets/public-buckets/)
- 키 예시는 `stores/<store_uuid>/thumbnails/<asset_uuid>.<ext>`다. Backend가 매장과 자산 식별자를 검증해 키를 생성한다. 원본 파일명·사업자번호·토큰은 키에 넣지 않는다. 교체·재공개는 새 자산 UUID를 사용하고, 삭제한 키도 재사용하지 않는다. 이 UUID는 애플리케이션 버전 식별자다.
- 첫 연동은 대표 이미지 파생본으로 한정한다. `PutObject`에 `If-None-Match: *`를 적용해 기존 키의 덮어쓰기를 막는 방안을 검증한다. 업로드 결과가 불명확하면 같은 작업·개정의 키와 저장된 크기·해시를 대조한다. [Cloudflare 조건부 쓰기 문서](https://developers.cloudflare.com/r2/api/s3/conditional-operations/)

## 실행 주체별 권한

| 주체 | 필요한 R2 작업 | 자격증명 범위 |
| --- | --- | --- |
| Backend 업로드 | `PutObject`, 업로드 결과 검증용 `HeadObject`·`GetObject` | 개발 버킷의 해당 자산 키 |
| Backend 공개 중계 | `GetObject` | Backend가 매 요청에서 공개 자격과 현재 참조를 확인한 자산 키 |
| Infra 정리 작업 | `DeleteObject` | Backend가 발급한 삭제 작업에 적힌 단일 키 |
| Image·Frontend | R2 자격증명 없음 | Image는 인증된 내부 경로로 Backend에 산출물을 제공한다. Frontend는 Backend HTTPS URL을 요청한다. |

Cloudflare 기본 `Object Read & Write` 토큰은 지정 버킷에 범위를 묶을 수 있지만 작업별로 분리할 수 없다. 표의 권한을 스토리지에서 강제하려면 신뢰된 서버 측 발급 주체가 개발 버킷 전용 상위 토큰으로 짧은 수명의 임시 자격증명을 발급하는 방안을 검증한다. Cloudflare 문서상 `actions` 제한은 로컬 서명 방식에서 지원하며, `paths.objectPaths`로 정확한 객체 키를 지정할 수 있다. 상위 토큰은 발급 주체의 비밀 저장소에 두고, 실행 주체에는 각 작업에 필요한 임시 자격증명만 전달한다. 발급 요청의 인증과 대상 검증 방식, 만료·회전 절차는 연동 전에 정한다. [R2 기본 토큰](https://developers.cloudflare.com/r2/api/tokens/#permissions) · [R2 임시 자격증명](https://developers.cloudflare.com/r2/api/s3/temporary-credentials/#permitted-operations)

## 공개 철회와 물리 삭제

- Backend가 버전별 HTTPS URL의 공개 자격을 매번 검사한다. 초기에는 이미지 응답을 `Cache-Control: no-store`로 제공하고 CDN·프록시 캐시를 우회한다. 철회 후 기존 URL에 새 `GET` 요청을 보내 404가 반환되는지 검증한다. 공개 철회는 R2 물리 삭제 전에도 적용한다. [PR #20 Backend 상세안 반영](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7274821112)
- Backend는 참조가 없고 유예 조건을 충족한 자산을 삭제 대기 상태로 전환해 재참조를 막는다. Infra 정리 작업은 인증된 삭제 요청의 `asset_id`, 불변 객체 키, `delete_generation`을 대조해 해당 키만 처리한다. 실패 시 같은 대상을 재시도하고 결과를 해당 작업에 기록한다. 활성·상태 불명 작업과 참조 중인 자산은 보류한다.

## 2026-12-01 개발 버킷 권한 검증

Infra가 실제 개발 버킷에서 임시 자격증명을 로컬 서명 방식으로 발급하고 테스트 텍스트 객체 두 개를 사용했다. 상위 토큰의 `HeadBucket`과 아래 검증이 모두 통과했다.

| 검증 | 결과 |
| --- | --- |
| 업로드 자격증명 | 지정 키의 `PUT`·`HEAD`·`GET`은 HTTP 200. 다른 키의 `PUT`과 지정 키의 `DELETE`는 HTTP 403. |
| 읽기 자격증명 | 지정 키의 `GET`은 HTTP 200. 다른 키의 `GET`과 지정 키의 `PUT`·`DELETE`는 HTTP 403. |
| 삭제 자격증명 | 지정 키의 `DELETE`는 HTTP 204. 지정 키의 `GET`·`PUT`, 버킷 목록 조회, 다른 키의 `DELETE`는 HTTP 403. |
| 서명 없는 접근 | S3 API의 대상 객체 `GET`은 HTTP 400. |
| 삭제 확인과 정리 | 상위 토큰 `HEAD`로 대상 키 HTTP 404와 비교 키 HTTP 200을 확인했다. 최종 정리용 `DELETE` 두 건은 HTTP 204를 반환했다. |

### 임시 자격증명 만료

같은 개발 버킷의 테스트 객체 한 건에 `GetObject`만 허용하는 45초짜리 임시 자격증명을 발급했다. 만료 전에는 HTTP 200을 받았고, 발급 약 50초 뒤 같은 자격증명으로 다시 요청했을 때 HTTP 403(`SignatureDoesNotMatch`)을 받았다. 새 임시 자격증명으로 같은 객체를 읽어 HTTP 200을 확인한 뒤, 상위 토큰으로 테스트 객체를 삭제해 HTTP 204를 받았다.

## 연동 전후에 남은 검증

1. **버킷 공개 설정**. `r2.dev`와 커스텀 도메인 설정을 확인하고, 다른 환경의 자격증명으로 개발 버킷에 접근할 수 없는지 검증한다.
2. **중계와 철회**. Backend 경로가 준비되면 동일 URL로 공개 상태에서 HTTP 200, 철회 후 새 요청에서 HTTP 404를 확인한다.
3. **참조 기반 정리**. 테스트 데이터로 삭제 대상을 미리 산출해 비교한다. 참조 중인 객체가 제외되고 지정된 테스트 키만 삭제되는지 확인한 뒤, 동일 삭제 요청의 재시도 결과가 일관적인지 확인한다.

Backend와 맞출 항목은 애플리케이션 객체 키 형식, 자격증명 발급 주체와 방식, 삭제 작업 전달·인증, 보관·유예 기간과 재시도 한도다. 자동 물리 삭제는 이 기준을 합의하고 테스트한 뒤 활성화한다.
