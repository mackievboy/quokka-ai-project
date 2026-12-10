# Frontend 인증 연동 경계

기본값은 `EXPO_PUBLIC_AUTH_MODE=mock`이다. `supabase`를 명시하면 실제 Supabase 세션만 사용하며, 설정 오류나 네트워크 실패를 Mock 계정으로 전환하지 않는다.

## 공개 설정

- `EXPO_PUBLIC_SUPABASE_URL`: HTTPS Supabase project URL
- `EXPO_PUBLIC_SUPABASE_ANON_KEY`: 브라우저/앱 공개용 anon 또는 publishable key. `service_role`과 OAuth provider secret은 금지
- `EXPO_PUBLIC_AUTH_REDIRECT_URI`: Supabase와 Kakao에 등록된 HTTPS callback URI
- `EXPO_PUBLIC_API_BASE_URL`: 인증 요청을 전달할 HTTPS Gateway. 사용자정보·query·fragment가 포함된 URL은 거부

OAuth Redirect URI, Android application ID/scheme, Kakao provider Dashboard 등록값 및 Development Build callback 처리는 Backend/Auth 담당자와 확정해야 한다. 해당 값이 확정되기 전 Android OAuth 시작은 설정 오류로 종료하며, Mock으로 우회하지 않는다.

`AuthProvider.getAccessToken()`은 Supabase SDK가 관리하는 현재 세션에서 토큰을 읽어 인증 API 호출에만 전달한다. 토큰은 애플리케이션 상태, 로그, 오류 메시지, AsyncStorage의 별도 사용자 키에 복제하지 않는다.

사업자 진위확인 성공은 점주 권한이 아니다. `EXPO_PUBLIC_OWNER_API_MODE=backend`에서는 `GET /owner/stores`가 반환한 관리 가능 매장이 있어야 현재 계정에 귀속된 조회 결과가 있을 때 읽기 전용 관리 매장 화면에 접근할 수 있다. 실제 모드에서 Mock CRUD·생성 결과·관리자 화면으로 자동 전환하지 않는다. 권한이 추가되면 새로고침한다. 광고 접수 Adapter는 합성 테스트로 검증하며, 실제 접수 UI는 메뉴·회차 선택 계약 및 승인된 fixture 확보 이후 연결한다.

HTTPS callback은 아직 협의 대상이다. localhost HTTP OAuth 및 Native callback은 이번 범위에 포함되지 않는다. 공개키 런타임 검사는 보조 장치이며 `EXPO_PUBLIC_*`에는 처음부터 비밀키를 절대 설정하지 않는다. SDK 세션 저장은 현재 AsyncStorage이며 운영 보안 검토는 별도다.
