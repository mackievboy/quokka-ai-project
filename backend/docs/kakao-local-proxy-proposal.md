# Kakao Local 프록시·지도 시험 준비 제안

2026-12-11 작성 · 2026-12-14 협의 반영. Backend 협의용 Draft다.
변경 범위는 이 Backend 문서 한 개다. shared/, 루트 docs/, Frontend·Infra는 변경하지 않는다.

## 현재 확인과 우선 작업

Frontend는 12월 14일 16:42 KST에 개발 HTTPS Gateway를 사용하는 Android 실기기에서
카카오맵, 현재 위치, 공개 매장 조회, 카카오 로그인 흐름을 포함한 기본 동작을 확인했다.
실제 매장 마커·선택 카드와 점주 권한 공동 QA는 시험 데이터 준비 후 진행한다.
[#81 실기기 보고](https://github.com/mackievboy/quokka-ai-project/pull/81#pullrequestreview-6326410839)

Backend가 개발 Gateway의
`GET /stores?limit=50` 및 두 상세 GET을 읽기 전용 호출해 모두 HTTP 200을 확인했다.
두 매장의 current_session/next_session은 null이며 유효한 표시 좌표가 없다.
설정된 개발 DB의 두 매장 membership 조회는 0건이었다. VM의 실제 DB 연결과 같은
대상인지는 확인되지 않았으므로 배포 상태나 계정 부재 전체로 일반화하지 않는다.

지도 시험은 신규 점주 신청·승인 기능이나 Local 프록시 배포를 기다릴 필요가 없다.
승인된 합성 계정과 시험 매장을 연결하고, 지정 장소·시간·좌표의 확정 회차를 준비한다.
개인정보와 계정 식별 정보는 PR에 올리지 않고 기존 비공개 채널로 확인한다.

| 사전 입력 | 현재 상태 | 확인 담당 |
|---|---|---|
| 대상 시험 매장 | 공개 fixture 두 곳 중 선택 필요 | Backend·Frontend |
| 승인된 Supabase 사용자 UUID | Android 로그인 계정과 연결 미확인 | 계정 관리자·Frontend |
| 실제 시험 장소와 좌표 | 미지정; 임의로 사용자 위치를 선택하지 않음 | Frontend·시험 진행자 |
| 시작·종료·시간대 | 미지정; timezone-aware 입력 필요 | 시험 진행자 |
| 개발 DB·Gateway·실행 SHA | 실기기 Gateway 일치 확인. Infra가 확인한 VM의 개발 DB와 Backend 로컬 설정은 비공개로 대조할 예정 | Infra·Backend |

실제 등록 전 대상 DB·계정·매장·등록할 회차를 확인하고 기존 사용자 데이터는 덮어쓰지 않는다.
동일 매장의 기존 confirmed 비휴무 회차와 겹치면 중단한다. 현재 또는 다음 회차로 선택되는
유효한 기간이어야 하며, 단순히 과거 회차에 좌표를 넣어서는 목록에 표시되지 않는다.
현재 회차의 좌표가 없다고 다른 회차의 좌표로 채우거나 기본 지역 중심을 영업 위치로 쓰지 않는다.
등록 후 목록·상세 좌표 일치, 현재/예정 표시, Android 마커, 권한 있는 계정의
`GET /owner/stores`, 권한 없는 계정의 비공개 접근 차단을 확인한다.
공개 데이터·membership 등록은 본 PR에서 수행하지 않는다.

## 주소·장소 검색 API 협의

주소 검색과 장소 키워드 검색을 구분한 `GET /locations/search`를 제안한다.
`q`는 trim 후 비어 있지 않은 검색어, `kind`는 address 또는 keyword다.
Frontend는 읽기 전용 경계와 `items`/`next_page` 방식에 동의했다. 항목 후보는
`name`, `address`, `latitude`, `longitude`이며 마지막 페이지의 `next_page`는 null로 제안한다.
[#81 Frontend 의견](https://github.com/mackievboy/quokka-ai-project/pull/81#pullrequestreview-6326001985)

계약 검토 시작값으로 trim 후 검색어 1~100자(UTF-8 최대 400바이트), `page` 1부터 시작,
페이지당 10개 고정을 제안한다. 공개 최대 페이지는 공급자 범위와 앱 화면 요구에 맞춰 정한다.
정상 빈 결과는 200이다. 입력 오류, 서비스 호출 한도 초과, 공급자 장애, timeout의
상태 코드·공통 오류 형식은 기존 Backend API와 대조해 확정한다.
카카오 원본 documents와 응답 DTO를 그대로 동일시하지 않는다.

Local의 주소→좌표와 장소 키워드 검색은 서로 다른 API다.
Kakao의 x는 경도, y는 위도이며 Backend DTO에서는 longitude/latitude로 명시한다.
문자열 좌표는 유한한 수치와 범위를 검증하고 잘못된 항목을 정상 좌표로 바꾸지 않는다.
좌표계 변환이나 좌표→주소는 별도 요구가 확인되기 전 추가하지 않는다.
지역명 검색 결과의 좌표와 기존 regions.code는 별개다. 검색 결과만으로 내부 지역 FK를
만들거나 카카오 장소 ID를 행정구역 코드로 저장하지 않는다.

근거: [Kakao Local 공식 REST API 문서](https://developers.kakao.com/docs/en/local/dev-guide).
주소 검색과 키워드 검색의 공식 설명을 2026-12-11 확인했다. 실제 API를 호출하지 않았다.

## 보안·장애·실행 제안

- 고정 `https://dapi.kakao.com`의 승인된 경로만 호출한다. 임의 upstream URL을 받지 않는다.
- REST API 키는 서버 자격증명 공급자로 주입하고 앱·응답·로그·Git에 넣지 않는다.
  Native 지도 SDK 키와 서버 Local REST 키를 혼동하지 않는다.
- 소비자 검색에도 필요한 기능이므로 무조건 점주 JWT를 요구하는 안으로 확정하지 않는다.
  공개 접근 여부, 서버/게이트웨이 요청 제한·동시성·할당량·재시작/다중 인스턴스 책임을 합의한다.
- HTTPS 검증, 연결/전체 timeout, 요청/응답 크기 상한, redirect 금지, 자동 재시도 금지를 제안한다.
  구체 수치는 Infra와 공유 호출량을 검토하고 정한다.
- 검색어·위치의 원문 로그를 남기지 않는다. 캐시와 보관은 별도 검토 전 활성화하지 않는다.
- 잘못된 입력, 검색 결과 없음, 공급자 인증/할당량/timeout/비정상 응답을 구분한다.
  공급자 장애를 정상 빈 목록이나 임의 좌표로 바꾸지 않는다.

## 리뷰 요청과 구현 순서

| 리뷰 담당 | 결정할 내용 |
|---|---|
| Frontend @mackievboy | 주소/키워드 사용 화면, 입력·DTO·페이지·선택 좌표 확인 동선 |
| Infra @seolwoom | 서버 키 공급·허용 경로·HTTPS upstream·할당량·Gateway 제한 |
| Backend/Supabase | 스키마 검증·오류 매핑·제한·개인정보·기존 지역 카탈로그와 분리 |

[PR #92](https://github.com/mackievboy/quokka-ai-project/pull/92)에 내부 HTTP 클라이언트와 Mock 검증을 분리했다.
주소·키워드 검색, 좌표 범위·응답 상한, 빈 결과와 장애 구분, 검색어·키 로그 비노출을 검증했다.
현재 PR은 문서 범위이며 공개 Router는 상세 계약·요청 제한 합의 후 별도로 구현한다.
공통 파일 반영은 사용자에게 영향·소비자·검증 계획을 보고한 후 별도 경계에서 진행한다.

이 문서의 대조 근거는 위 읽기 전용 점검, Frontend 실기기 보고와 #92 검증 기록이다.
실제 Kakao Local 호출과 시험 데이터 적용은 후속 범위다.
