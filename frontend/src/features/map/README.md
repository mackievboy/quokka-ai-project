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

공개 Backend의 `/stores`에 있는 `region` 필터는 catalog code용입니다. 지도 검색어를 이 필터로 전송하지 않습니다. 지도 검색은 `locationSearch.ts`의 예시 데이터로만 동선을 검증하며, 결과에는 예시 표시를 붙입니다. `EXPO_PUBLIC_PUBLIC_READ_MODE=backend`일 때는 검색 API 준비 중 상태를 표시하고 예시 결과를 반환하지 않습니다. 검색 결과를 선택하면 유효한 좌표로 카카오맵 카메라만 이동합니다. 선택 위치는 매장 마커·영업 위치·저장 데이터에 반영하지 않습니다.

후속 Backend 협의 후보는 `GET /locations/search?q=...&kind=address|keyword&page=...` 및 `items[{name,address,latitude,longitude}], next_page`입니다. #81 최신 `a4452fa`의 시작값에 맞춰 trim 후 1~100 Unicode 코드 포인트·UTF-8 최대 400바이트, 페이지당 10개를 Mock 경계에 적용했습니다. DTO는 이름·주소(각 1~200 코드 포인트, #92 최신 `feefff9`의 표시 문자 제한), 유한한 숫자 좌표와 범위, 페이지 번호를 검사하며 잘못된 페이지는 빈 결과로 처리하지 않습니다. 이 수치는 공개 Router 계약이 아닙니다. PR #92는 내부 Kakao Local 클라이언트만 제공하므로 Router·오류 형식·공개 접근·페이지 제한이 확정되기 전에는 실제 API 호출을 연결하지 않습니다. Frontend의 `LocationSearchRequest` 타입은 연결 지점이며, 전환 시 Backend 담당자와 응답·오류·요청 제한을 확인해야 합니다.

## Android Development Build 지도 검색 QA 준비

1. `adb devices`에서 승인된 실기기가 보이는지 확인합니다. 카카오 지도 네이티브 모듈을 포함하고 카카오 Android 플랫폼 등록이 완료된 Development Build를 사용합니다. Expo Go나 Mock 캔버스로 카메라 이동 성공을 판정하지 않습니다.
2. Frontend 로컬 설정에서 `EXPO_PUBLIC_MAP_MODE=kakao`, `EXPO_PUBLIC_PUBLIC_READ_MODE=fixture`를 사용하고 Native App Key만 주입합니다. 서버 Kakao Local REST Key는 앱에 넣지 않습니다. 새 네이티브 빌드가 필요하면 이 worktree에서 `npm run android -- --device`로 빌드·설치합니다. 이미 호환되는 Development Build가 설치되어 있으면 `npm run start -- --dev-client`로 JS를 연결합니다.
3. 소비자 지도에서 카카오맵이 실제 표시되고 `onMapReady` 이후 `성수`, `서울숲`, 주소 `성수동1가`를 검색합니다. 결과에 **예시** 표시가 있는지 확인하고 결과 하나를 선택해 카메라 중심이 해당 좌표로 이동하는지 화면에서 확인합니다. 검색 선택으로 매장 마커·카드·영업 위치가 추가되거나 바뀌지 않아야 합니다.
4. `서울` 검색으로 첫 10개와 **더 보기**의 나머지 2개를 확인합니다. 빈 검색어·없는 장소·100 코드 포인트 초과 입력의 안내를 확인합니다. 검색 중 입력을 바꿔 이전 목록이 돌아오지 않는지 확인합니다.
5. GPS 버튼 직후 위치 응답 전에 검색 결과를 선택하고, 반대로 검색 위치 선택 후 GPS 버튼을 누릅니다. 각각 마지막 사용자가 선택한 이동 대상이 최종 카메라 중심인지 확인합니다. 이 시험은 지연된 GPS 응답과 이미 진행 중인 네이티브 카메라 애니메이션을 함께 확인해야 합니다.
6. `EXPO_PUBLIC_PUBLIC_READ_MODE=backend`에서는 지역 검색이 준비 중으로 표시되고 Mock 후보가 나오지 않는지 확인합니다. 실제 공개 매장 마커 검증은 #81의 시험 회차·좌표 준비 후 별도로 수행합니다.

이번 작업 환경의 `adb devices`에는 연결된 기기가 없어 위 실기기 항목은 준비 절차이며 완료 기록이 아닙니다.
