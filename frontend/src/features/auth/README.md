# Frontend 인증 연동 경계

기본값은 `EXPO_PUBLIC_AUTH_MODE=mock`이다. `supabase`를 명시하면 실제 Supabase 세션만 사용하며, 설정 오류나 네트워크 실패를 Mock 계정으로 전환하지 않는다.

## 공개 설정

- `EXPO_PUBLIC_SUPABASE_URL`: HTTPS Supabase project URL
- `EXPO_PUBLIC_SUPABASE_ANON_KEY`: 브라우저/앱 공개용 anon 또는 publishable key. `service_role`과 OAuth provider secret은 금지
- `EXPO_PUBLIC_AUTH_REDIRECT_URI`: Supabase와 Kakao에 등록된 HTTPS callback URI
- `EXPO_PUBLIC_API_BASE_URL`: 인증 요청을 전달할 HTTPS Gateway. 사용자정보·query·fragment가 포함된 URL은 거부

OAuth Redirect URI와 Kakao provider Dashboard 등록값 및 Development Build callback은 Backend/Auth 담당자와 확정해야 한다. 실제 환경 설정 전에는 시작을 차단하며 Mock으로 우회하지 않는다.

`AuthProvider.getAccessToken()`은 Supabase SDK가 관리하는 현재 세션에서 토큰을 읽어 인증 API 호출에만 전달한다. 토큰은 애플리케이션 상태, 로그, 오류 메시지, AsyncStorage의 별도 사용자 키에 복제하지 않는다.

사업자 진위확인 성공은 점주 권한이 아니다. `EXPO_PUBLIC_OWNER_API_MODE=backend`에서는 `GET /owner/stores`가 반환한 관리 가능 매장이 있어야 현재 계정에 귀속된 조회 결과가 있을 때 읽기 전용 관리 매장 화면에 접근할 수 있다. 실제 모드에서 Mock CRUD·생성 결과·관리자 화면으로 자동 전환하지 않는다. 권한이 추가되면 새로고침한다. 광고 접수 Adapter는 합성 테스트로 검증하며, 실제 접수 UI는 메뉴·회차 선택 계약 및 승인된 fixture 확보 이후 연결한다.

HTTPS 및 Native callback 등록은 아직 협의 대상이다. localhost HTTP OAuth는 지원하지 않는다. 공개키 런타임 검사는 보조 장치이며 `EXPO_PUBLIC_*`에는 처음부터 비밀키를 절대 설정하지 않는다. SDK 세션 저장은 현재 AsyncStorage이며 운영 보안 검토는 별도다.

## PKCE / Native OAuth 후속 후보

- `EXPO_PUBLIC_AUTH_REDIRECT_URI`: 개발 웹의 등록된 HTTPS 복귀 URI(동일 웹 origin).
- `EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI`: 등록 합의 후 `quokkafoodtruck://auth/callback`을 명시한다. 임의 scheme/경로는 허용하지 않는다. Android package `com.quokka.foodtruck`과 현재 app scheme `quokkafoodtruck`은 유지한다.
- Kakao→Supabase의 callback(해당 프로젝트의 `/auth/v1/callback`)과 Supabase→앱/웹 복귀 URI는 다른 등록값이다. Kakao Client Secret은 Supabase 서버 설정에만 공급한다.
- SDK PKCE를 사용하며, 브라우저를 열기 전 지정 Supabase origin의 authorize URL, provider, redirect, S256 challenge를 검사한다. Native Web Crypto가 부족하면 Expo Crypto의 난수 및 SHA-256만 보완한다. 실패 시 차단한다.
- Native는 `expo-web-browser.openAuthSessionAsync`의 활성 세션 반환과 `Linking.getInitialURL()`의 앱 최초 복귀를 처리한다. 웹은 같은 origin에서 전체 페이지 이동 후 초기 복원 단계에서 코드를 교환한다. 콜백에 허용하지 않는 필드/중복/fragment/토큰이 있으면 교환하지 않는다. 프로젝트·복귀 URI별 짧은 수명의 시작 표식은 1회 소비한다. SDK의 code verifier와 세션은 기존 SDK storage에 맡기며 표식에는 토큰/코드가 없다. 취소 및 중복 시작은 차단한다.
- 세션 상실을 감지해 UI 권한을 제거하고, Native foreground에서 SDK 자동 갱신을 켜며 background에서 끈다. 보호 요청은 기존 account ID와 토큰 연결을 유지한다.
- 새 의존성은 설치 환경의 Expo SDK 호환 버전으로 `npx expo install expo-web-browser expo-crypto expo-dev-client`를 실행하고 package.json/lock을 함께 검토한다. Expo Go를 실제 custom scheme 검증 완료로 취급하지 않는다. Native Development Build는 Android SDK 또는 승인된 빌드 환경이 필요하다.
- #71 공동 인수: 실제 개발 Kakao 로그인 및 복귀 → 권한 없는 계정과 활성 membership 계정의 `GET /owner/stores` 비교 → Backend 담당자의 읽기 전용 JWT 점검 도구로 승인된 HTTPS origin만 검증. 토큰을 채팅/로그/CLI 인자에 출력하지 않는다. 사업자 조회 및 광고 접수는 별도 승인 fixture로 진행한다.
- 합성 검증: `npm run test:auth-integration`, `npm run test:owner-api-integration`, typecheck 및 기존 회귀, Android/Web export. 실제 브라우저 취소, 중복 콜백, 프로세스 종료 후 복귀, 갱신, 로그아웃, 계정 전환, 웹 탭 경쟁은 Development Build/HTTPS 환경에서 별도 검증한다. SDK 저장소는 기존 AsyncStorage이며 운영용 안전한 저장·폐기 정책은 보안 검토가 필요하다.
