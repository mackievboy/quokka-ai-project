# 트럭세권 Premium Consumer UI System

> 상태: 승인 시안 A를 기준으로 한 1단계 구현. 소비자 홈·검색·지도·상세·내 정보에만 적용하며, 점주·관리자 화면의 기존 토큰은 유지한다.

## 1. 시각 원칙

- **콘텐츠 우선**: 장식 이모지 대신 음식·공간 사진을 화면의 첫 정보로 사용한다.
- **Editorial hierarchy**: 영문 eyebrow, 강한 한글 제목, 절제된 보조 문장 순으로 위계를 만든다.
- **Quiet chrome**: 버튼과 필터는 저채도 표면과 1px 경계선을 기본으로 하고 Accent는 선택·핵심 행동에만 사용한다.
- **Honest demo boundary**: 실제 API와 연결되지 않은 사진·매장·지도에는 `MOCK` 또는 데모 안내를 가까이 표시한다.
- **Shape variety**: 미디어 카드는 18px, 입력은 14px, 상세 sheet는 28px을 사용해 모든 요소가 같은 둥근 카드로 보이지 않게 한다.

## 2. 토큰

`src/styles/theme.ts`의 `premium*` export를 소비자 프리미엄 화면 전용으로 사용한다.

| 역할 | 값 |
| --- | --- |
| Canvas | `#F7F5F0` |
| Paper | `#FFFEFB` |
| Primary text | `#211F1C` |
| Muted text | `#6D6962` |
| Accent | `#D56C45` |
| Secondary accent | `#637464` |
| Border | `#D9D5CB` |

타이포그래피는 Android 기본 한글 폰트에서 안정적으로 동작하도록 추가 폰트 패키지 없이 weight·size·letter spacing으로 계층을 만든다. 향후 브랜드 폰트가 확정되면 `expo-font` 기반의 단일 로더에서 교체한다.

## 3. 컴포넌트 규칙

- 최소 터치 영역은 44×44dp다.
- 사진은 `cover`로 채우고, 텍스트가 겹칠 때만 반투명 shade를 둔다.
- 카드 내부 찜 버튼은 본문 Pressable과 형제 구조로 둬 중첩 터치 충돌을 피한다.
- 영업 상태는 green/neutral 텍스트로 구분하고 orange 배경 남용을 피한다.
- 정보가 없는 영업 일정·지도·사진 관계는 기본값을 만들지 않고 미연동 문구를 표시한다.

## 4. 다음 확장 순서

1. 공통 상태 화면의 색상·타입 계층을 premium 토큰으로 확장한다.
2. Backend 공개 조회가 활성화되면 사진 URL의 null/실패 placeholder를 추가한다.
3. 실제 category catalog 확정 후 홈 shortcut과 검색 filter를 서버 값으로 교체한다.
4. 점주·관리자 화면은 기능 회귀 테스트와 별도의 승인 시안을 거쳐 단계적으로 전환한다.

## 5. 사진 에셋 경계

사진 출처와 라이선스 확인 기록은 `src/assets/premium/ATTRIBUTION.md`에 있다. 현재 사진은 레이아웃 검증용이며 Mock 매장·메뉴와 사실 관계가 없다. 출시 전에는 실제 점주가 제공하거나 운영 정책상 사용 권한이 확인된 매장·메뉴 사진으로 교체해야 한다.
