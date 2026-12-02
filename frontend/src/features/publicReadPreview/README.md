# 공개 조회 개발 미리보기

- 기본값은 `fixture`이며 Backend PR #29 후보 JSON을 `createPublicReadPreviewRequester()`에 명시적으로 주입합니다.
- `backend`는 개발 빌드에서 사용자가 명시적으로 선택한 경우에만 `requestJson()`을 사용합니다. 주소가 없거나 요청이 실패해도 Fixture로 자동 전환하지 않습니다.
- 모든 성공 응답은 기존 공개 조회 parser와 Adapter를 통과합니다.
- 매장·메뉴·카테고리·지역 값은 UI 상태 확인용 가상 데이터이며 운영 catalog가 아닙니다.
- `PublicReadPreview` route는 `__DEV__` 빌드에서만 등록합니다. 기존 소비자 Mock 화면의 데이터 소스는 변경하지 않습니다.
- 목록과 메뉴는 cursor page를 각각 관리하며 `INVALID_CURSOR`이면 동일 조건의 첫 page를 최대 한 번만 다시 요청합니다.
- 검색·매장 선택·화면 이탈 시 이전 HTTP 요청을 취소하고 generation token으로 늦은 응답을 폐기합니다.
- Backend 모드는 `EXPO_PUBLIC_API_BASE_URL`의 공개 가능한 주소만 사용합니다. 공개 Router와 외부 HTTPS가 준비되기 전에는 연결 성공을 전제로 하지 않습니다.
