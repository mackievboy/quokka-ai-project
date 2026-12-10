# Quokka Foodtruck Android UI

Quokka Foodtruck의 Android 우선 모바일 UI입니다. React Native, Expo, TypeScript로 구성했으며 현재 단계에서는 화면 탐색과 로컬 데모 인터랙션만 제공합니다.

## 실행 환경

- Node.js 24
- npm
- Android Studio Emulator 또는 Expo Go가 설치된 Android 기기

## 설치 및 실행

```bash
cd frontend
nvm use
npm install
npm run start
```

Expo 개발 서버가 열리면 다음 방법 중 하나로 실행합니다.

- Android Emulator: 터미널에서 `a` 입력
- Android 기기: Expo Go로 터미널에 표시된 QR 코드 스캔
- Android 실행 명령: `npm run android`

## 검증

```bash
npm run typecheck
npm run test:http-client
npm run test:public-read-adapter
npm run test:public-read-ui
npm run test:ad-validation
npm run test:owner-state
npm run test:pr19-regressions
npm run test:nine-features
npm run doctor
npm run export:android
```

## Backend 연결 확인

현재 Backend의 공식 프론트 연결점은 `GET /health`뿐입니다. `frontend/.env.example`을 복사해 개발 기기에서 접근 가능한 주소를 설정할 수 있습니다.

```dotenv
EXPO_PUBLIC_API_BASE_URL=
```

- `EXPO_PUBLIC_` 값은 앱 번들에 포함되므로 공개 가능한 Backend 주소만 설정합니다.
- DB 연결 문자열, Supabase Secret 또는 Service Role Key, Kakao Secret, AI API Key는 넣지 않습니다.
- 주소가 비어 있거나 서버에 연결하지 못해도 기존 Mock UI는 정상 동작합니다.
- 개발 빌드의 점주 대시보드에만 `/health` 상태가 나타납니다.
- `/health` 성공은 Backend 프로세스의 응답만 뜻하며 로그인, DB 권한, RLS, 업무 API 연결 성공을 뜻하지 않습니다.

개발 빌드의 `공개 매장 조회 미리보기`는 기본적으로 Fixture를 사용합니다. `Backend development`를 사용자가 직접 선택하면 같은 DTO parser·Adapter와 HTTP client로 `GET /stores`, 상세, 메뉴 후보 API를 호출합니다. 이 모드는 개발 빌드에서만 사용할 수 있고, 실패해도 Fixture로 자동 전환하지 않습니다. 현재 기본 Backend 앱의 공개 Router와 외부 HTTPS가 비활성이므로 실제 연결 완료 상태가 아닙니다.

발표 전 확인 항목과 안전한 Fixture 시연 순서는 [`docs/DEMO_READINESS.md`](docs/DEMO_READINESS.md)에 정리했습니다.

## 화면 구조

- `src/pages/customer`: 스플래시, 3장 온보딩, 홈, 검색·필터·빈 결과, Mock 지도·위치 권한, 푸드트럭 상세·404, 찜, 알림, 가이드, 고객센터, 앱·약관 정보
- `src/pages/auth`: 세션 확인, 카카오 우선 Mock 로그인, 계정 설정, 점주 등록 3단계, 자동 승인·예외 심사·재신청
- `src/pages/owner`: 점주 대시보드·설정, 매장 이미지·정보, 메뉴 추가·수정·삭제·정렬, 영업 일정 CRUD, AI 광고 입력·확인·생성·실패·결과 수정·저장·상세
- `src/pages/admin`: 개발 전용 관리자 대시보드, 점주 신청 및 광고 심사 목록·상세, 승인·반려·처리 실패·중복 처리 차단. 운영 빌드에서는 접근 차단
- `src/pages/landing`: 앱 내부 공유 링크와 공개 랜딩 구조 데모
- `public/landing`: 모바일 브라우저용 반응형 HTML/CSS/JS 랜딩 Fixture. 실제 운영 데이터·배포 URL과 연결되지 않음
- `src/components`: 버튼, 카드, 입력창, 브랜드, 푸드트럭 카드 등 공통 UI
- `src/styles`: 컬러, 간격, 타이포그래피 등 디자인 토큰
- `src/api`: 데모용 Mock 데이터
- `src/api/dto`, `src/api/adapters`: 합의된 Backend DTO와 화면 도메인 변환 경계. 협의 중인 PR #16 DTO는 아직 고정하지 않음
- `src/features/auth`: Mock 인증 세션 상태와 향후 Supabase Auth 교체를 위한 provider 경계
- `src/features/map`: Mock 지도와 Kakao Native SDK 교체를 위한 provider 경계 및 개발 빌드 요구사항
- `src/features/advertising`: LLM 내부 초안과 맞춘 광고 입력·결과 문구 검증 및 Unicode grapheme 계산
- `src/features/ownerApplication`: 계정별 점주 신청 모델·Mock 저장소·자동 승인 상태 전이
- `src/hooks`: 기존 화면 호환용 상태 facade와 앱 공통 로컬 상태

## 현재 동작하는 Mock 기능

- 첫 실행 여부 저장과 온보딩 분기
- 소비자·점주·관리자 주요 흐름 간 이동
- 푸드트럭 검색과 카테고리 필터
- 찜 추가·해제
- 위치 권한 요청·거부·GPS 비활성 안내와 수동 지역 검색
- 카카오 우선 Mock 계정, 로그아웃·탈퇴 확인. 네이버는 후속 지원 예정, Google은 정책 확인 중
- 점주 등록 신청, 사업자 검증·운영 권한 확인·정상 자동 승인 Mock 흐름
- 정보 불일치·외부 검증 장애·추가 확인·관리자 심사·보완 요청·반려·재신청 Mock 흐름
- 관리자 예외 승인·보완·반려 결과와 처리 이력의 점주 상태 공유
- 메뉴 추가·수정·삭제·정렬, 사진·가격 검증
- 영업 날짜·시간·위치 등록·수정·삭제
- 매장 및 광고용 이미지 선택과 기기 내 미리보기
- AI 광고 입력, 최종 확인, 생성 진행·실패, 결과 문구 수정, 원본 비교, 저장·상세·공유·삭제
- 저장한 광고 재편집 및 개발용 관리자 광고 승인·반려 상태 공유
- 모바일 공개 랜딩 Fixture의 공유·길찾기·앱 딥링크 구조
- 네트워크·서버·빈 데이터·404·권한 없음·저장 성공/실패 공통 상태
- `quokkafoodtruck://` 앱 링크 구조와 Android 공유 시트

## Mock 및 미연동 범위

화면에 표시되는 푸드트럭, 메뉴, 영업 정보, 광고, 신청 내역은 모두 데모 데이터입니다. 실제 지도, 지도 검색, 소셜 OAuth, 사업자 검증, AI 광고 생성, 이미지 다운로드, SNS 게시 기능은 연결하지 않았습니다. 온보딩·Mock 계정·점주 신청 상태만 AsyncStorage에 보존되며, 메뉴·일정·광고 편집 상태는 앱 실행 중 로컬 상태로 동작합니다. 예약 기능은 팀 범위 합의 전까지 보류합니다.

점주 신청 Mock은 계정별 저장 키로 격리합니다. 입력한 대표자명·사업자번호·상호명·증빙 원본은 AsyncStorage에 저장하지 않고, 재시작 검증용 가상 사업자번호 `0000000000`, 가상 상호명, 매장 정보와 상태 이력만 저장합니다. 기존 공용 `quokka:owner-application`, `quokka:owner-status` 키는 앱 복원 시 제거합니다. 실제 서비스에서는 Backend·PostgreSQL이 사업자 정보를 암호화 저장하고 권한에 맞게 조회해야 합니다.

LLM 화면은 내부 초안의 `today.featured` 및 `Issue(field, code, message)` 형태를 표현할 수 있게 설계했지만, 이를 Backend–Frontend 공식 API 계약으로 간주하지 않습니다. 모바일 앱은 LLM·ComfyUI를 직접 호출하지 않습니다.

광고 생성용 메뉴 설명은 100자, 메뉴 이름·분위기는 20자, 프로모션은 100자로 검증합니다. LLM 입력 방어 규칙에 맞춰 원문은 화면 글자 제한의 10배 코드포인트 이하, grapheme 하나는 10코드포인트 이하로 제한하며 원문 상한은 grapheme 분할 전에 검사합니다. 결과 편집 화면은 광고 제목 12자와 홍보 문구 20자, 한 줄, 이모지 금지 규칙을 적용합니다. 글자 수는 공백을 포함한 화면 기준 grapheme cluster로 계산하며, `Intl.Segmenter`가 없는 Hermes 환경에서는 Unicode 15 기반 `graphemer`를 사용합니다. 서버의 Unicode 버전과 새 문자 경계가 다를 수 있어 실제 Android fallback 동작은 별도 확인이 필요합니다. 입력을 조용히 자르지 않고 오류를 표시한 뒤 생성·저장을 차단합니다.

## 주요 탐색 흐름

1. 세션 확인 → 스플래시 → 첫 실행 온보딩 → 소비자 홈
2. 소비자 홈 → 검색/지도/상세 → 찜/공유/외부 지도
3. 내 정보 → 카카오 Mock 로그인 → 점주 등록 → 사업자 검증 → 운영 권한 확인 → 자동 승인
4. 예외 시 추가 확인 → 관리자 개발 데모 → 승인/보완/반려 → 점주 신청 상태 반영
5. 승인 상태 → 점주 대시보드 → 매장/메뉴/일정/광고 관리
6. 광고 만들기 → 입력 확인 → 생성 진행 → 결과 수정 → 저장 → 상세/공유/삭제

## 모바일 랜딩 템플릿 확인

정적 랜딩 Fixture는 앱과 별개로 브라우저에서 확인할 수 있습니다.

```bash
cd frontend
python3 -m http.server 8080 --directory public/landing
```

그다음 `http://127.0.0.1:8080/`에 접속합니다. 빈 상태는 `?empty=1`로 확인할 수 있습니다. 이 템플릿은 실제 Backend, 지도 SDK 또는 운영 딥링크와 연결되지 않습니다.

화면 도메인 타입은 `src/api/models.ts`, 향후 교체할 데이터 소스 경계는 `src/api/dataSources.ts`, 화면용 가상 값은 `src/api/mockData.ts`로 분리했습니다. 실제로 합의된 JSON DTO만 `src/api/dto`에 두고 `src/api/adapters`에서 화면 도메인으로 변환합니다. 공식 업무 API가 확정되기 전에는 임의 Endpoint를 구현하거나 호출하지 않습니다.
