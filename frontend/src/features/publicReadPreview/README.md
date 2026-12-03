# 공개 조회 개발 미리보기

- Backend PR #29 후보 JSON을 `createPublicReadPreviewRequester()`에 명시적으로 주입합니다.
- 모든 JSON은 기존 공개 조회 parser와 Adapter를 통과하며 실제 HTTP 요청은 수행하지 않습니다.
- 매장·메뉴·카테고리·지역 값은 UI 상태 확인용 가상 데이터이며 운영 catalog가 아닙니다.
- `PublicReadPreview` route는 `__DEV__` 빌드에서만 등록합니다. 기존 소비자 Mock 화면의 데이터 소스는 변경하지 않습니다.
- 실제 연동 시 fixture requester를 Backend data source로 교체하고 loading/error/cursor 상태는 이 화면의 처리 경계를 재사용합니다.
