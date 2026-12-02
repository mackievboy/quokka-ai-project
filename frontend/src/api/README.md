# Frontend API boundary

- `models.ts`: 화면과 기능에서 사용하는 도메인 타입입니다. Backend JSON DTO가 아닙니다.
- `dto/`: 실제로 합의·제공된 Backend 응답 모양만 둡니다. 현재는 `GET /health`만 포함합니다.
- `adapters/`: DTO를 검증하고 화면 도메인 타입으로 바꾸는 경계입니다.
- `dataSources.ts`: 화면이 의존하는 조회·변경 인터페이스입니다. Mock과 Backend 구현이 같은 도메인 값을 반환합니다.
- `mockData.ts`: 소비자·점주 UI 확인용 가상 데이터입니다.
- `client.ts`: 공통 HTTP·timeout·안전한 오류 정보 처리입니다.

PR #16의 공개 매장·메뉴·일정 DTO는 협의 중이므로 공식 타입으로 고정하지 않습니다. 계약이 확정되면 `dto/`와 `adapters/`에 추가하고 화면은 `dataSources.ts` 경계를 통해 사용합니다.
