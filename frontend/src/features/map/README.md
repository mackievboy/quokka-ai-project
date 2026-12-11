# Map provider boundary

소비자 지도는 기본적으로 `Mock` 캔버스와 `expo-location` 권한 흐름을 사용합니다. `EXPO_PUBLIC_MAP_MODE=kakao`와 `EXPO_PUBLIC_KAKAO_NATIVE_APP_KEY`가 설정되고 Android/iOS Development Build에 SDK가 포함된 경우에만 `KakaoMapView`를 초기화합니다.

카카오 네이티브 지도 사용에는 다음 선행 조건이 필요합니다.

1. 카카오 개발자 앱과 Android 플랫폼 등록
2. Native App Key와 앱 key hash 등록
3. `@react-native-kakao/map` 3.2.0 네이티브 모듈이 포함된 Development Build
4. Expo Go가 아닌 Development Build와 config plugin/CNG 설정
5. 공개 매장 API가 제공하는 좌표·위치 공개 정책
6. 앱 키 제한, 장애·빈 좌표·빠른 marker 선택 회귀 테스트

`EXPO_PUBLIC_MAP_MODE=kakao`만 설정하거나 키·네이티브 모듈이 없으면 실제 지도로 전환하지 않습니다. 웹과 Expo Go에서는 Mock 캔버스/설정 상태를 유지하며 자동 fallback으로 실제 지도가 표시된 것으로 오인시키지 않습니다. SDK 초기화 실패도 별도 오류 상태로 표시하고 Mock 지도와 자동 교체하지 않습니다. 앱 번들에는 Native App Key만 허용하며 REST secret이나 Admin Key를 넣지 않습니다.

실제 지도 라벨은 공개 API에서 `displayLocation.latitude/longitude`가 유효한 매장만 사용합니다. `null` 위치·좌표와 빈 목록은 라벨에서 제외하며, 화면의 매장 수 역시 좌표가 확인된 매장만 집계합니다. 라벨 선택은 `onLabelClick`의 매장 UUID로 기존 상세 카드와 연결하고, 위치 권한 성공 시 `onMapReady` 이후 `moveCamera`로 현재 좌표를 이동합니다.

공개 Backend의 `/stores`에는 활성 catalog code용 `region` 필터가 있지만, 현재 Frontend에 catalog를 제공하거나 지역명을 좌표로 변환하는 지오코딩/검색 API는 승인된 계약에 없습니다. 따라서 한글 입력을 임의 code로 전송하지 않으며 지역 검색은 미지원 상태로 표시합니다. Kakao Local REST API를 추가하려면 별도 Backend 프록시와 보안·계약 승인이 필요합니다. 응답에 실제 좌표가 있는 매장 선택과 GPS 좌표만 지도 카메라를 이동합니다.
