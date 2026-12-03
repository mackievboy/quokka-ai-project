# Map provider boundary

현재 소비자 지도는 `Mock` 캔버스와 `expo-location` 권한 흐름만 사용합니다. 실제 카카오맵 호출은 하지 않습니다.

카카오 Android SDK v2 연동에는 다음 선행 조건이 필요합니다.

1. 카카오 개발자 앱과 Android 플랫폼 등록
2. Native App Key와 앱 key hash 등록
3. React Native에서 SDK View를 노출하는 검토된 native module 또는 Expo local module
4. Expo Go가 아닌 Development Build와 config plugin/CNG 설정
5. 공개 매장 API가 제공하는 좌표·위치 공개 정책
6. 앱 키 제한, 장애·빈 좌표·빠른 marker 선택 회귀 테스트

`EXPO_PUBLIC_MAP_MODE=kakao`만 설정해도 실제 지도로 전환되지 않습니다. native bridge가 주입되지 않으면 화면은 설정 오류를 표시하고 Mock 지도를 유지합니다. 앱 번들에는 REST secret이나 Admin Key를 넣지 않습니다.
