const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const { LOCAL_HISTORY_LIMIT, addRecentValue, readLocalStringList, removeRecentValue } = require('../src/features/customer/localHistory.ts')
const { boundsFromCorners, isWithinBounds } = require('../src/features/map/visibleBounds.ts')
const { kakaoDirectionsUrl, kakaoSearchUrl } = require('../src/features/map/kakaoLinks.ts')
const { buildDuplicatedAdTitle, createDuplicatedAdRecord, filterAndSortAds } = require('../src/features/advertising/library.ts')
const { decideAdminAdReview, initialAdminAdReviews } = require('../src/features/adminAdvertising/model.ts')
const { LLM_AD_LIMITS, countGraphemes, validateEditableAdOutput } = require('../src/features/advertising/validation.ts')

// 1. Local history (recent searches / recent viewed)
assert.deepEqual(addRecentValue([], '  성수동  '), ['성수동'])
assert.deepEqual(addRecentValue(['서울숲', '성수동'], '성수동'), ['성수동', '서울숲'])
assert.equal(addRecentValue(Array.from({ length: 8 }, (_, index) => String(index)), '새 검색').length, LOCAL_HISTORY_LIMIT)
assert.deepEqual(addRecentValue(['이전'], '   '), ['이전'])
assert.deepEqual(removeRecentValue(['서울숲', '성수동'], '서울숲'), ['성수동'])
assert.deepEqual(readLocalStringList('{invalid'), null)
assert.deepEqual(readLocalStringList(JSON.stringify(['서울숲', 12, '', '성수동'])), ['서울숲', '성수동'])

// 2. Map bounds and Kakao map links
const bounds = boundsFromCorners({ latitude: 37.6, longitude: 127.1 }, { latitude: 37.5, longitude: 127.0 })
assert.deepEqual(bounds, { minLatitude: 37.5, maxLatitude: 37.6, minLongitude: 127.0, maxLongitude: 127.1 })
assert.equal(isWithinBounds({ latitude: 37.55, longitude: 127.05 }, bounds), true)
assert.equal(isWithinBounds({ latitude: 37.7, longitude: 127.05 }, bounds), false)
assert.equal(boundsFromCorners({ latitude: 91, longitude: 127 }, { latitude: 37, longitude: 127 }), null)
assert.equal(kakaoDirectionsUrl('성수 트럭', { latitude: 37.5, longitude: 127.1 }), 'https://map.kakao.com/link/to/%EC%84%B1%EC%88%98%20%ED%8A%B8%EB%9F%AD,37.5,127.1')
assert.equal(kakaoDirectionsUrl('매장', { latitude: 91, longitude: 127.1 }), null)
assert.equal(kakaoSearchUrl(' 서울숲 '), 'https://map.kakao.com/link/search/%EC%84%9C%EC%9A%B8%EC%88%B2')

// 3. Ad library filter, sort, archive, duplicate + title limit compliance
const longTitleCopy = buildDuplicatedAdTitle('아주아주긴겨울붕어빵광고제목')
assert.ok(countGraphemes(longTitleCopy) <= LLM_AD_LIMITS.adTitle, '복제 제목은 광고 제목 최대 길이를 초과하지 않음')
assert.match(longTitleCopy, /복제$/)

const baseAd = {
  id: 'ad-1',
  featuredName: '붕어빵 (팥)',
  title: '오늘의 붕어빵',
  promoCopy: '퇴근길 따뜻한 한입',
  instagramCaption: '가'.repeat(160),
  hashtags: ['#행복붕어빵', '#서울숲', '#붕어빵', '#푸드트럭', '#오늘간식'],
  createdAt: '2026.11.27',
  status: 'saved',
  archived: false,
}
const copiedAd = createDuplicatedAdRecord(baseAd, 'ad-2', '2026.12.14')
assert.equal(copiedAd.id, 'ad-2')
assert.equal(copiedAd.status, 'draft')
assert.equal(copiedAd.archived, false)
assert.equal(validateEditableAdOutput(copiedAd).length, 0, '복제된 광고는 LLM 출력 검증 규칙을 통과함')

const archivedAd = { ...baseAd, id: 'ad-3', title: '겨울 붕어빵', createdAt: '2026.11.20', archived: true }
assert.deepEqual(filterAndSortAds([baseAd, copiedAd, archivedAd], { query: '', filter: 'active', sort: 'newest' }).map((a) => a.id), ['ad-2', 'ad-1'])
assert.deepEqual(filterAndSortAds([baseAd, copiedAd, archivedAd], { query: '', filter: 'active', sort: 'oldest' }).map((a) => a.id), ['ad-1', 'ad-2'])
assert.deepEqual(filterAndSortAds([baseAd, copiedAd, archivedAd], { query: '', filter: 'archived', sort: 'newest' }).map((a) => a.id), ['ad-3'])
assert.deepEqual(filterAndSortAds([baseAd, copiedAd, archivedAd], { query: '겨울', filter: 'all', sort: 'newest' }).map((a) => a.id), ['ad-3'])

// 4. Admin ad review history
const pendingReview = initialAdminAdReviews[0]
assert.equal(pendingReview.history.length, 1)
const rejectedReview = decideAdminAdReview(pendingReview, 'reject', '가격 확인 필요', '2026-12-14T10:00:00.000Z')
assert.equal(rejectedReview.status, 'rejected')
assert.equal(rejectedReview.history.length, 2)
assert.equal(rejectedReview.history[1].status, 'rejected')
assert.equal(rejectedReview.history[1].reason, '가격 확인 필요')
const duplicateDecision = decideAdminAdReview(rejectedReview, 'approve', '', '2026-12-14T10:05:00.000Z')
assert.equal(duplicateDecision.history.length, 2, '이미 처리된 광고 심사는 중복 이력을 추가하지 않음')

// 5. Screen boundary & feature presence checks
const read = (file) => fs.readFileSync(path.join(__dirname, '..', file), 'utf8')
assert.match(read('src/pages/customer/CustomerMapScreen.tsx'), /openNow: openOnly \? true : undefined/)
assert.match(read('src/pages/customer/CustomerMapScreen.tsx'), /현재 지도 영역만 재검색하는 공개 API는 준비 중입니다/)
assert.match(read('src/pages/customer/CustomerMapScreen.tsx'), /showList \? '지도 보기' : '목록 보기'/)
assert.match(read('src/pages/customer/CustomerMapScreen.tsx'), /openSelectedDirections/)
assert.match(read('src/pages/customer/CustomerHomeScreen.tsx'), /SkeletonCard/)
assert.match(read('src/pages/customer/CustomerHomeScreen.tsx'), /RefreshControl/)
assert.match(read('src/pages/customer/CustomerHomeScreen.tsx'), /addRecentSearch/)
assert.match(read('src/pages/customer/CustomerSearchScreen.tsx'), /removeRecentSearch/)
assert.match(read('src/pages/customer/CustomerFavoritesScreen.tsx'), /최근 본 매장/)
assert.match(read('src/pages/customer/CustomerProfileScreen.tsx'), /profileAlias/)
assert.match(read('src/pages/customer/CustomerProfileScreen.tsx'), /알림 센터/)
assert.match(read('src/pages/customer/CustomerInfoScreen.tsx'), /찜한 매장 영업 시작 알림/)
assert.match(read('src/pages/customer/CustomerInfoScreen.tsx'), /찜한 매장 영업 알림 연동 준비/)
assert.match(read('src/pages/customer/TruckDetailScreen.tsx'), /SkeletonCard/)
assert.match(read('src/pages/customer/TruckDetailScreen.tsx'), /RefreshControl/)
assert.match(read('src/pages/auth/AccountSettingsScreen.tsx'), /다른 계정으로 로그인/)
assert.match(read('src/pages/auth/AccountSettingsScreen.tsx'), /탈퇴 API와 본인 확인 계약이 확정되지 않아/)
assert.match(read('src/pages/auth/AccountSettingsScreen.tsx'), /회원 탈퇴 · API 연동 준비 중/)
assert.match(read('src/pages/owner/OwnerProfileSettingsScreen.tsx'), /profileAlias/)
assert.match(read('src/pages/owner/ScheduleManagementScreen.tsx'), /개발용 일정 미리보기입니다/)
assert.match(read('src/pages/owner/ScheduleManagementScreen.tsx'), /현재 영업 상태 미리보기/)
assert.match(read('src/pages/owner/MenuManagementScreen.tsx'), /개발용 메뉴 미리보기입니다/)
assert.match(read('src/pages/owner/MenuManagementScreen.tsx'), /saveLockRef/)
assert.match(read('src/pages/owner/TruckManagementScreen.tsx'), /saveLockRef/)
assert.match(read('src/pages/owner/AdManagementScreen.tsx'), /filterAndSortAds/)
assert.match(read('src/pages/owner/AdManagementScreen.tsx'), /보관함/)
assert.match(read('src/pages/owner/AdDetailScreen.tsx'), /초안 복제/)
assert.match(read('src/pages/owner/AdDetailScreen.tsx'), /보관함 이동/)
assert.match(read('src/pages/admin/AdminAdReviewsScreen.tsx'), /개발용 상태/)
assert.match(read('src/pages/admin/AdminAdReviewDetailScreen.tsx'), /심사 이력/)
assert.match(read('src/pages/admin/AdminApplicationsScreen.tsx'), /개발용 상태/)
assert.match(read('src/pages/admin/AdminApplicationDetailScreen.tsx'), /processingRef/)
assert.match(read('src/components/AppScreen.tsx'), /OfflineBanner/)
assert.match(read('src/components/AppScreen.tsx'), /maxWidth: 720/)
assert.match(read('public/landing/landing.js'), /params\.has\('storeId'\) \|\| params\.get\('empty'\)/)
assert.match(read('src/pages/landing/PublicLandingScreen.tsx'), /isOfficialPublicReadBackendEnabled\(\)/)
assert.match(read('src/pages/landing/PublicLandingScreen.tsx'), /kakaoSearchUrl/)
assert.doesNotMatch(read('src/pages/landing/PublicLandingScreen.tsx'), /example\.invalid/)
assert.doesNotMatch(read('App.tsx'), /Reservation/i, '픽업 예약 경로는 활성 앱 라우트에 연결하지 않음')

// 6. Final integration, contract consistency, branding & packaging boundary checks
assert.equal(LLM_AD_LIMITS.storeIntro, 50, 'LLM 한 줄 소개 계약은 50자')
assert.match(read('src/pages/owner/TruckManagementScreen.tsx'), /LLM_AD_LIMITS\.storeIntro/)
assert.match(read('src/pages/auth/OwnerRegistrationScreen.tsx'), /LLM_AD_LIMITS\.storeIntro/)
assert.match(read('src/pages/customer/CustomerProfileScreen.tsx'), /if \(hasOwnerAccess\) \{ navigation\.navigate\('OwnerTabs'\); return \}/)
assert.match(read('src/pages/owner/BackendAdFlowScreens.tsx'), /메뉴·영업 회차 선택 API 연동 대기 중/)
assert.match(read('src/pages/owner/BackendAdFlowScreens.tsx'), /개발·리허설용 식별자 직접 입력 열기/)
assert.match(read('src/pages/owner/BackendAdFlowScreens.tsx'), /확정 결과 이미지 전체화면 보기/)
assert.match(read('src/pages/owner/OwnerArchiveReviewScreen.tsx'), /확대 보기/)
assert.match(read('src/pages/owner/OwnerArchiveReviewScreen.tsx'), /view\.cancelForImage/)
assert.match(read('src/pages/owner/OwnerArchiveReviewScreen.tsx'), /state\.phase === 'error' \|\| !state\.signal\.aborted/)
assert.match(read('src/api/ownerArchiveReview.ts'), /cancelForImage\(uri: string\)/)
assert.match(read('src/api/ownerAdResults.ts'), /item\.mode === 'archive'/)
assert.match(read('src/api/ownerArchiveReview.ts'), /item\.mode !== 'archive'/)
assert.match(read('src/features/map/useLocationSearch.ts'), /if \(backendMode\) \{ setStatus\('unavailable'\); return \}/)
assert.match(read('App.tsx'), /Keyboard\.dismiss\(\)/)
assert.match(read('src/components/Brand.tsx'), /트럭세권/)
assert.doesNotMatch(read('src/components/StatusView.tsx'), /tuku/)
assert.doesNotMatch(read('src/components/WinterAccent.tsx'), /tuku/)
assert.doesNotMatch(read('src/pages/customer/CustomerHomeScreen.tsx'), /tuku/)
assert.doesNotMatch(read('src/pages/customer/OnboardingScreen.tsx'), /tuku/)
assert.doesNotMatch(read('public/landing/index.html'), /Quokka Foodtruck|🦫/)
assert.match(read('public/landing/index.html'), /트럭세권/)
assert.match(read('public/landing/index.html'), /truku-empty\.png/)
assert.match(read('src/pages/admin/AdminDashboardScreen.tsx'), /christmasPose="admin"/)
const appConfig = JSON.parse(read('app.json'))
assert.equal(appConfig.expo.name, '트럭세권')
assert.equal(appConfig.expo.android.package, 'com.quokka.foodtruck')
assert.equal(appConfig.expo.scheme, 'quokkafoodtruck')

console.log('service quality boundary validation: passed')
