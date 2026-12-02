# Quokka Foodtruck Frontend 시연 준비도

기준일: 2026-12-02
발표 예정일: 2026-12-18

이 문서는 현재 Expo Android 앱을 코드와 자동 검증 기준으로 정리한 체크리스트다. Android 실기기에서 직접 확인하지 않은 시각·터치 항목은 완료로 간주하지 않는다.

## 1. 현재 시연 가능한 기능

- 첫 실행 온보딩, 소비자 홈·검색·카테고리·지도 Mock·상세·찜·공유·내 정보 이동
- 카카오 우선 Mock 로그인, 점주 신청, 자동 승인과 예외 관리자 심사 상태 전환
- 승인된 점주의 매장·메뉴·영업 일정 로컬 편집
- 광고 입력 검증, 생성 진행 Mock, 결과 수정·검증·저장·상세·공유
- 공통 Loading, Empty, Error, 404, 권한 없음, 저장 성공·실패 상태
- 개발 전용 공개 조회 미리보기의 목록·상세·메뉴, 검색, 목록/메뉴 pagination, cursor 1회 복구
- 공개 조회 미리보기의 Fixture/Backend development 명시적 전환. 기본값은 Fixture이며 Backend 실패 시 가짜 데이터로 자동 전환하지 않음

## 2. Mock 또는 Fixture로만 동작하는 기능

- 기존 CustomerHome, CustomerSearch, TruckDetail의 매장·메뉴·평점·위치·영업 정보
- 실제 지도, 위치 검색, 알림, 찜 영구 저장, 외부 공개 랜딩 배포
- 소셜 OAuth, 국세청 검증, 운영 권한 확인, 관리자 권한·승인 처리
- 점주 매장·메뉴·일정 저장, 이미지 업로드
- LLM·ComfyUI 광고 생성, 광고 이미지 다운로드와 SNS 게시
- 공개 조회 미리보기의 기본 데이터와 카테고리·지역 값

각 화면은 `Mock`, `데모`, `Fixture`, `DEVELOPMENT ONLY` 안내를 유지한다. Fixture 값은 실제 서비스 데이터로 설명하지 않는다.

## 3. 실제 API 연동이 필요한 기능

| 항목 | 현재 준비 | 선행 담당/조건 |
|---|---|---|
| Frontend DTO·runtime parser·Adapter | 준비됨 | 계약 변경 시 Frontend/Backend 공동 회귀 검증 |
| 실제 HTTP requester | 개발 전용 명시적 주입 준비됨 | 공개 가능한 `EXPO_PUBLIC_API_BASE_URL` |
| Backend SQL 공급자 | PR #36 후보 구현 | Backend 리뷰·병합 및 runtime 주입 |
| 공개 Router | 기본 `app`에서 비활성 | Backend가 제한 pool·cursor codec과 함께 명시적으로 활성화 |
| 제한 DB 계정·TLS | PR #36 개발 환경 검증 후보 | Backend/Infra가 환경별 자격증명·TLS를 안전하게 공급 |
| 외부 HTTPS·origin 보호 | 미준비 | Infra의 HTTPS, CORS, rate limit, 로그 비노출 검증 |
| Cursor 설정 | 코드 후보만 존재 | Backend/Infra의 환경별 key·environment·version·rotation |
| Timeout budget | Frontend 5초 | Gateway/Backend/DB가 5초보다 작은 내부 예산과 취소·관측 정책 합의 |
| Category/Region catalog | 공개 API 없음 | Backend/Frontend가 source와 UX 계약 합의 |
| Android 통합 | 미검증 | 공개 개발 URL 준비 후 실기기 네트워크·HTTPS 검증 |

## 4. 발표 전에 반드시 확인할 사항

- 발표용 커밋과 Expo SDK/Node 24 설치 상태를 고정하고 `npm install` 직후 전체 검증 실행
- 발표 기기에서 앱 시작, 온보딩 분기, 화면 이동, 뒤로가기, 키보드 닫힘을 확인
- 공개 조회는 기본 Fixture로 시작하고 화면에 `가상 응답 전용` 안내가 보이는지 확인
- 실제 Backend를 시연할 경우에만 개발 모드에서 명시적으로 전환하고, 실패 시 Fixture 자동 전환이 없음을 사전에 설명
- 점주 Mock 계정과 자동 승인/예외 심사 시나리오를 발표 전에 초기 상태로 준비
- 광고 Mock 기본값이 검증을 통과하고 저장·상세 화면까지 이동하는지 확인
- 네트워크가 없어도 Fixture/Mock 시연 흐름이 유지되는지 비행기 모드에서 사전 확인

## 5. Android 실기기 수동 테스트 체크리스트

- [ ] 360px급 작은 화면에서 헤더, 카드, 버튼, 긴 한글이 잘리거나 겹치지 않음
- [ ] 시스템 글꼴 확대에서 제목·오류 안내·버튼이 읽히고 스크롤 가능
- [ ] 키보드가 검색·점주 등록·메뉴·일정·광고 입력 및 저장 버튼을 가리지 않음
- [ ] 빠른 검색 연속 입력, 목록 더 보기 연타, 빠른 매장 선택에서 오래된 응답이 나타나지 않음
- [ ] 메뉴 더 보기 중 매장 변경·뒤로가기 시 요청이 취소되고 화면 경고가 발생하지 않음
- [ ] Backend development 주소 미설정, 네트워크 단절, timeout, 404/500/503가 서로 구분됨
- [ ] Fixture/Backend 모드 전환 후 이전 목록·상세·메뉴가 남지 않음
- [ ] 이미지 선택 권한 거부·취소·앱 설정 이동이 멈추지 않음
- [ ] Android 뒤로가기 중 Mock 로그인·광고 생성 timer가 늦게 화면을 바꾸지 않음
- [ ] 외부 지도·공유 시트가 없는 환경에서도 앱으로 안전하게 돌아옴
- [ ] TalkBack에서 주요 버튼·검색 입력·푸드트럭 카드의 역할과 라벨을 확인

## 6. 권장 시연 순서와 안전한 복구

1. 소비자 홈 → 검색 → 푸드트럭 상세 → 찜·공유
2. 개발 도구 → 공개 조회 미리보기(Fixture) → 검색 → 목록 더 보기 → 메뉴 더 보기
3. Loading/Empty/Network/Timeout/404/503/Cursor 만료 상태 전환
4. 카카오 Mock 로그인 → 점주 신청 정상 자동 승인 → 점주 대시보드
5. 매장·메뉴·일정 → 광고 입력 → 생성 Mock → 결과 수정·저장·상세

공개 Backend 시연이 실패하면 오류 상태를 그대로 설명한 뒤 `Fixture`를 직접 선택한다. 자동 fallback으로 성공처럼 보이게 하지 않는다. 화면 상태가 꼬이면 공개 조회 미리보기에서 검색 초기화 또는 Fixture 재선택을 사용하고, 앱 전체 문제가 생기면 Expo 앱을 다시 열어 준비된 Mock 흐름으로 복귀한다.

## 코드 점검에서 분리한 후속 후보

- **P1:** 현재 코드 점검에서 발견하지 못함.
- **P2:** 보호된 점주 광고의 중간·상세 route는 직접 딥링크 진입 시 승인 guard를 일관되게 적용할 필요가 있다. 실제 업무 API 연결 전 별도 권한 회귀 PR이 필요하다.
- **P2:** 관리자 데모는 화면 로컬 상태로 접근을 허용할 수 있다. 실제 관리자 API 연결 전 개발 빌드 한정과 Backend role 검증 경계를 강화해야 한다.
- **P2:** 이미지 선택과 외부 지도 호출의 native promise 실패를 일부 화면이 별도 catch하지 않는다. 발표 실기기에서 권한·앱 부재 시나리오를 재현한 뒤 공통 오류 처리를 별도 PR로 보완한다.
- **P3:** CustomerSearch 입력과 일부 아이콘 Pressable의 접근성 라벨·역할을 일괄 점검한다.
- **P3:** 작은 화면·시스템 글꼴 확대·TalkBack·실제 기기 그림자/줄바꿈은 정적 검사만으로 완료할 수 없다.
