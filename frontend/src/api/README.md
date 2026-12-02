# Frontend API boundary

- `models.ts`: 화면과 기능에서 사용하는 도메인 타입입니다. Backend JSON DTO가 아닙니다.
- `dto/`: Backend 응답 후보를 화면 타입과 분리합니다. `publicRead.ts`는 PR #29 후보이며 공식 공통 계약이 아닙니다.
- `adapters/`: DTO를 검증하고 화면 도메인 타입으로 바꾸는 경계입니다.
- `dataSources.ts`: 화면이 의존하는 조회·변경 인터페이스입니다. Mock과 Backend 구현이 같은 도메인 값을 반환합니다.
- `mockData.ts`: 소비자·점주 UI 확인용 가상 데이터입니다.
- `client.ts`: 공통 HTTP·timeout·안전한 오류 정보 처리입니다.

PR #29의 공개 매장·메뉴 조회는 DTO·런타임 검증·Adapter와 선택적 `backend-candidate` 데이터 소스까지만 준비했습니다.
기본 `app.main:app`에 라우터가 없으므로 앱 시작이나 기존 Mock 화면에서 자동 호출하지 않습니다.
기존 `FoodTruck`은 평점·리뷰·항상 존재하는 거리·가격을 요구하므로 공개 조회 응답을 끼워 넣지 않고
`publicReadModels.ts`의 nullable 모델을 사용합니다. 실제 UI 전환은 Backend 라우터 활성화와 공통 계약 합의 뒤 진행합니다.
