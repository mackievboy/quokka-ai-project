# Frontend 9개 기능 구현·연동 상태

> 기준: `codex/frontend-nine-feature-completion`, 2026-12-03
>
> 이 문서는 Frontend 화면과 개발 Fixture의 준비 상태를 기록한다. 실제 OAuth, 관리자 권한, 예약 확정, 지도, 광고 생성·게시 또는 운영 배포 완료를 의미하지 않는다.

## 1. 기능별 상태

| 기능 | 기존 구현 | 이번 개선 | 현재 상태 | 실제 연동 선행 조건 | 다음 담당 |
|---|---|---|---|---|---|
| 소셜 로그인 | 카카오 우선 Mock 로그인, 취소·실패 UI, 세션 복원·로그아웃 | `AuthProvider` 경계, 손상 세션 정리, AbortSignal 취소, 설정 누락 상태, 세션 만료 흐름 | 화면 완료 · Mock Provider · 실제 API 미연동 | Supabase project URL/anon key의 공개 설정, Kakao provider·redirect URL, 앱 deep link, Backend JWT 검증·갱신 계약 | Frontend + Backend/Auth |
| 사업자 정보 입력 | 3단계 입력, 가상 번호, 자동 승인·예외 심사 Mock | 중복 제출 lock과 Loading, 기존 계정별 격리·재신청 유지 | 화면 완료 · Mock 검증 | 국세청 검증 API, 운영 권한 확인, 입력/오류 DTO, 민감정보 암호화·보관 정책 | Backend/Security |
| 매장·상품 등록 | 매장 이미지, 메뉴 CRUD·정렬·가격 검증 | 매장 카테고리·지역 편집, 저장 중 잠금, 메뉴 설명·품절·저장 중 잠금 | 화면 완료 · 메모리 Mock | 매장·메뉴 CRUD API, category/region catalog, 이미지 업로드·권한·멱등성 계약 | Backend + Frontend |
| 기존 광고 관리 | 목록·상세·삭제·공유·빈 상태 | 저장 광고 문구 수정 경로, 수정 후 관리자 심사 대기 Mock 갱신 | 화면 완료 · 메모리 Mock | 광고 저장/수정/삭제 API, 소유권, 상태 enum, 파일 다운로드 URL | Backend |
| 광고 미리보기 | 생성 입력·검토·진행·실패·결과, LLM 검증, 원본/결과 비교 | 승인 전 딥링크 접근 guard 유지, 수정 경로 연결 | 화면 완료 · 생성 결과 Mock | 광고 job API, LLM/이미지 결과 DTO, 이미지 URL·오류·재생성 계약 | Backend + LLM + Generative AI |
| 모바일 랜딩 템플릿 | 앱 내부 `PublicLandingScreen` | `public/landing` 반응형 HTML/CSS/JS, 누락 데이터·공유·앱 예약 딥링크 | 정적 템플릿 완료 · Fixture | 공개 랜딩 DTO, URL/만료/캐시, 배포·삭제 수명주기, XSS/CSP 검토 | Backend + Infra + Frontend |
| 푸드트럭 지도 | `expo-location` 권한과 Mock 지도·marker | `MapProvider` 경계, Kakao 설정 누락 표시, 공식 Android SDK 선행 조건 문서화 | Mock 지도 완료 · Kakao 미연동 | Kakao 앱/Native Key/key hash, native bridge, Development Build, 공개 좌표 정책·API | Frontend + Infra/Backend |
| 관리자 광고 승인 | 미구현 | 개발용 목록·상세·미리보기·승인·반려·중복 처리 방지, production route 차단 | 화면 완료 · 로컬 Mock · 개발 전용 | 관리자 인증/role, 심사 API, 감사 로그, 멱등성·동시 처리 정책 | Backend/Security + Frontend |
| 픽업 예약 | 미구현 | 매장·날짜·시간·메뉴·수량·확인·진행·성공/불가/오류, 중복·늦은 응답 차단 | 개발 Fixture 완료 · 실제 전송 없음 | 예약 가능 slot, 재고/가격 snapshot, 멱등성, 경쟁 처리, 취소·만료·오류 계약 | Backend + Product |

## 2. 전체 사용자 흐름

### 고객

```text
세션 확인 → 홈 → 검색 또는 Mock 지도 → 푸드트럭 상세
  ├─ 앱 내부 공개 랜딩 → 공유
  └─ 픽업 예약 데모 → 날짜·시간·메뉴 선택 → 데모 결과
```

- 공개 탐색은 로그인 없이 동작한다.
- 잘못된 매장 ID는 다른 매장으로 대체하지 않고 Not Found를 표시한다.
- 픽업 예약은 앱·정적 랜딩에서 진입하지만 실제 예약을 전송하거나 확정하지 않는다.

### 점주

```text
카카오 Mock 로그인 → 점주 등록 3단계 → 사업자 검증 Mock → 운영 권한 확인 Mock
  ├─ 정상: 자동 승인 → 점주 대시보드
  └─ 예외: 관리자 심사/보완/반려 → 수정·재신청

점주 대시보드 → 매장·메뉴·일정 관리 → 광고 입력 → 검토 → 생성 Mock
  → 결과 수정·저장 → 광고 상세·수정·공유·삭제
```

- 승인 전에는 점주 탭, 일정, 광고 작성·상세·프로필 route를 guard한다.
- 실제 권한은 향후 Backend의 인증된 응답만 신뢰한다.

### 관리자

```text
Development Build의 관리자 데모 진입
  ├─ 점주 예외 신청 → 승인/보완/반려
  └─ 광고 심사 → 미리보기 → 승인/반려
```

- production 빌드에서 관리자 route는 권한 없음 화면만 반환한다.
- 개발용 상태를 실제 관리자 role 또는 게시 승인으로 사용하지 않는다.

## 3. 랜딩페이지 연동 계약 후보

Frontend가 필요로 하는 최소 표시 데이터 후보:

- 매장: 공개 ID, 이름, 소개, 대표 이미지 URL, 공개 지역/장소
- 메뉴: 공개 ID, 이름, `price: null | 0 이상 정수`, 이미지 URL, 품절/판매 상태
- 광고: 공개 이미지 URL, 제목, 홍보 문구, 공개 상태
- 영업: 공개된 날짜·시작/종료 시간, 표시 위치
- 링크: 앱 상세·픽업 예약 deep link, 공유 가능한 HTTPS URL, 만료 상태

미확정 사항:

- 랜딩 URL 발급·만료·재배포·삭제와 CDN cache purge
- CSP, 이미지 origin allowlist, 사용자 입력 escape 책임
- 공개 데이터가 철회됐을 때 404/410 정책
- 예약 화면으로 전달할 store/session/menu 식별자

`public/landing/landing.js`는 Fixture를 `textContent`로만 표시한다. 실제 데이터 fetch나 운영 URL을 만들지 않는다.

## 4. 카카오맵 연동 설정

공식 카카오 Android SDK v2는 Native App Key와 Android key hash 등록을 요구한다. Expo에서 custom native code를 쓰려면 Expo Go가 아니라 Development Build와 native module/config plugin 검토가 필요하다.

- Kakao Android SDK: <https://apis.map.kakao.com/android_v2/docs/getting-started/quickstart/>
- Expo custom native code: <https://docs.expo.dev/workflow/customizing/>

필요 작업:

1. 카카오 개발자 앱과 `com.quokka.foodtruck` Android 플랫폼 등록
2. 환경별 key hash 등록과 공개 가능한 Native Key 공급 방식 검토
3. 검토된 React Native binding 또는 Expo local module 구현
4. config plugin과 Development Build 생성
5. 공개 좌표·marker DTO 및 위치 동의/정밀도 정책 합의
6. 지도 Loading/오류/빈 좌표/marker 경쟁 상태 실기기 검증

`EXPO_PUBLIC_MAP_MODE=kakao`만으로 전환하지 않는다. native bridge가 없으면 설정 오류를 표시하고 Mock 지도 경계를 유지한다.

## 5. 실제 예약 API 선행 조건

현재 예약은 제품 기본 범위에서 보류된 기능이지만, 이번 명시 요청에 따라 Frontend 개발 Fixture만 구현했다. 실제 API 전환 전 다음이 필요하다.

- 예약 가능 날짜/시간 slot과 timezone
- 매장·영업 회차·메뉴 ID 및 가격 snapshot
- 품절·재고·최대 수량과 동시 예약 충돌 응답
- 요청 idempotency key와 중복 처리 결과
- 사용자 식별·연락 정보 최소 수집 범위
- 예약 생성·조회·취소·만료 상태와 권한
- 400/401/403/404/409/422/429/500/503 오류 의미
- 결제 포함 여부와 개인정보 보관·삭제 정책

Frontend `PickupReservationRequester` 경계는 이 계약 전까지 Fixture만 제공하며 Backend endpoint를 추측하지 않는다.

## 6. API 미구현 영역

- Supabase/Kakao OAuth와 토큰 갱신·Backend JWT 검증
- 국세청 사업자 검증·운영 권한 확인
- 매장·메뉴·일정 CRUD 및 이미지 업로드
- 광고 job 생성·조회·저장·재생성·다운로드·게시 요청
- 관리자 점주/광고 심사와 감사 로그
- 공개 랜딩 데이터·URL·만료
- 카카오맵 좌표/marker 실제 렌더링
- 픽업 예약 생성·재고·취소

공개 매장 조회 Adapter는 main에 있지만, PR #34와 #38의 공개 조회 UI/API 준비 작업은 이 브랜치에서 수정하거나 복제하지 않았다.

## 7. Android 수동 테스트 목록

- 360~390dp 폭, 글꼴 1.3~1.5배에서 모든 입력·버튼·헤더 겹침 확인
- 카카오 Mock 로그인 도중 뒤로가기/게스트 이동/연속 탭
- 앱 재시작 세션 복원, 손상 저장값, 세션 만료 후 보호 route
- 점주 신청 각 Mock 시나리오와 계정 A/B 격리
- 이미지 권한 거부·선택 취소·대용량 사진 미리보기
- 메뉴 0원·품절·정렬·삭제와 저장 중 연속 탭
- 광고 긴 문구·복합 이모지·원본 복원·수정 저장·잘못된 ad ID
- 지도 권한 거부/GPS off/빠른 marker 선택/앱 외부 지도 없음
- 관리자 production build 차단 및 개발 데모 중복 승인
- 예약 중복 제출, 매장 변경, 화면 이탈, 서버 오류 Fixture
- Android 공유 시트·clipboard·deep link(`pickup/:truckId`) 복귀

실기기에서 수행하지 않은 항목은 자동 테스트 통과와 구분한다.

## 8. 발표 시연 가능 범위

### 지금 바로 앱에서 시연 가능

- 비로그인 소비자 홈·검색·Mock 지도·상세·찜·공유
- 카카오 Mock 로그인과 점주 자동 승인/예외 심사
- 매장·메뉴·일정 로컬 CRUD
- 광고 입력·생성 진행·결과 수정·저장·수정·삭제
- 개발용 관리자 점주·광고 심사
- 픽업 예약 Fixture 정상/불가/오류

### 브라우저에서 시연 가능

```bash
cd frontend
python3 -m http.server 8080 --directory public/landing
```

- `http://127.0.0.1:8080/`: Fixture 랜딩
- `http://127.0.0.1:8080/?empty=1`: 데이터 없음

### 발표 전에 실제 연동 또는 별도 확인 필요

- Android 실기기 레이아웃·권한·공유·딥링크
- 실제 Kakao/Supabase OAuth
- 카카오맵 native Development Build
- 실제 Backend 업무 API와 관리자 권한
- 랜딩 HTTPS 배포와 예약 Backend

## 9. 팀원별 협의 요청

- **Backend:** Auth JWT, 업무 CRUD, 관리자 심사, 광고 job, 랜딩, 예약 계약과 오류·멱등성
- **Infrastructure:** Development Build/키 공급, Kakao 설정, 랜딩 HTTPS/수명주기, CSP·origin·관측
- **LLM:** 광고 입력·결과 검수 규칙과 Backend 경유 DTO
- **Generative AI:** 이미지 입력·결과 비율·실패·재생성·파일 보관 계약
- **Frontend:** Android 실기기, 접근성, Provider 교체, 실제 응답 기반 상태 전이와 회귀 테스트
