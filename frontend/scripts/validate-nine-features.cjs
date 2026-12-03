const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const {
  AuthProviderError,
  MOCK_ACCOUNT_KEY,
  createAuthRunCoordinator,
  createMockAuthProvider,
  createUnavailableSupabaseAuthProvider,
} = require('../src/features/auth/provider.ts')
const { resolveMapProvider } = require('../src/features/map/provider.ts')
const {
  createPickupReservationCoordinator,
  validatePickupReservation,
} = require('../src/features/pickupReservation/model.ts')
const {
  createFixturePickupReservationRequester,
  PickupReservationError,
} = require('../src/api/pickupReservation.ts')
const {
  decideAdminAdReview,
  initialAdminAdReviews,
} = require('../src/features/adminAdvertising/model.ts')

const read = (relativePath) => fs.readFileSync(path.resolve(__dirname, '..', relativePath), 'utf8')

async function main() {
  const values = new Map()
  const storage = {
    async getItem(key) { return values.get(key) ?? null },
    async setItem(key, value) { values.set(key, value) },
    async removeItem(key) { values.delete(key) },
  }
  const auth = createMockAuthProvider(storage)
  assert.equal(auth.kind, 'mock')
  assert.equal(await auth.restoreSession(), null)
  const session = await auth.signIn('kakao', 'primary')
  assert.equal(session.id, 'mock-kakao-account-a')
  assert.deepEqual(await auth.restoreSession(), session)
  await auth.signOut()
  assert.equal(values.has(MOCK_ACCOUNT_KEY), false)

  values.set(MOCK_ACCOUNT_KEY, '{broken')
  assert.equal(await auth.restoreSession(), null)
  assert.equal(values.has(MOCK_ACCOUNT_KEY), false)

  const cancelled = new AbortController()
  cancelled.abort()
  await assert.rejects(() => auth.signIn('kakao', 'primary', cancelled.signal), (error) => error instanceof AuthProviderError && error.code === 'cancelled')
  await assert.rejects(() => createUnavailableSupabaseAuthProvider().signIn('kakao', 'primary'), (error) => error instanceof AuthProviderError && error.code === 'configuration')

  let releaseDelayedWrite
  let delayedWriteStarted
  const delayedWriteGate = new Promise((resolve) => { releaseDelayedWrite = resolve })
  const delayedWriteStartedGate = new Promise((resolve) => { delayedWriteStarted = resolve })
  const racedValues = new Map()
  const racedStorage = {
    async getItem(key) { return racedValues.get(key) ?? null },
    async setItem(key, value) {
      if (value.includes('account-a') && !racedValues.has('delayed-a-started')) {
        racedValues.set('delayed-a-started', 'true')
        delayedWriteStarted()
        await delayedWriteGate
      }
      racedValues.set(key, value)
    },
    async removeItem(key) { racedValues.delete(key) },
  }
  const racedAuth = createMockAuthProvider(racedStorage)
  const authRuns = createAuthRunCoordinator()
  let racedPhase = 'anonymous'
  let racedAccount = null
  const firstRun = authRuns.begin()
  const firstAbort = new AbortController()
  const firstLogin = racedAuth.signIn('kakao', 'primary', firstAbort.signal).then((next) => {
    if (authRuns.accepts(firstRun)) { racedAccount = next; racedPhase = 'authenticated' }
    return true
  }).catch((error) => {
    if (authRuns.accepts(firstRun)) racedPhase = 'anonymous'
    if (!(error instanceof AuthProviderError && error.code === 'cancelled')) throw error
    return false
  })
  await delayedWriteStartedGate
  firstAbort.abort()
  const secondRun = authRuns.begin()
  const secondLogin = await racedAuth.signIn('kakao', 'secondary')
  if (authRuns.accepts(secondRun)) { racedAccount = secondLogin; racedPhase = 'authenticated' }
  releaseDelayedWrite()
  assert.equal(await firstLogin, false, '취소된 A 로그인은 성공 상태를 만들지 않음')
  assert.equal(racedAccount.id, 'mock-kakao-account-b', '최신 B 계정 유지')
  assert.equal(racedPhase, 'authenticated', '지연된 A 정리가 B 인증 상태를 변경하지 않음')
  assert.deepEqual(JSON.parse(racedValues.get(MOCK_ACCOUNT_KEY)), secondLogin, '지연된 A 저장·정리가 B 세션을 삭제하지 않음')

  assert.equal(resolveMapProvider(undefined).capability.kind, 'mock')
  const unconfiguredMap = resolveMapProvider('kakao', false)
  assert.equal(unconfiguredMap.capability.configured, false)
  assert.equal(unconfiguredMap.renderMode, 'fixture-canvas')
  assert.equal(resolveMapProvider('kakao', true).renderMode, 'native-view')

  const validReservation = {
    truckId: 'happy-bungeo',
    date: '2026-12-04',
    time: '11:30',
    selections: [{ menuId: 'redbean', quantity: 1 }],
  }
  assert.deepEqual(validatePickupReservation(validReservation), [])
  assert.equal(validatePickupReservation({ ...validReservation, date: '' }).some((issue) => issue.field === 'date'), true)
  assert.equal(validatePickupReservation({ ...validReservation, time: '' }).some((issue) => issue.field === 'time'), true)
  assert.equal(validatePickupReservation({ ...validReservation, selections: [] }).some((issue) => issue.field === 'selections'), true)
  assert.equal(validatePickupReservation({ ...validReservation, selections: [{ menuId: 'redbean', quantity: 21 }] }).some((issue) => issue.field === 'selections'), true)

  const coordinator = createPickupReservationCoordinator()
  const first = coordinator.begin('happy-bungeo')
  assert.ok(first)
  assert.equal(coordinator.begin('happy-bungeo'), null, '중복 제출 차단')
  coordinator.invalidate('takoyaki')
  assert.equal(coordinator.accepts(first), false, '매장 변경 후 이전 응답 차단')
  const second = coordinator.begin('takoyaki')
  assert.ok(second)
  assert.equal(coordinator.finish(second), true)
  assert.equal(coordinator.isPending(), false)

  const success = await createFixturePickupReservationRequester('success')(validReservation)
  assert.match(success.demoReference, /^DEMO-/)
  await assert.rejects(() => createFixturePickupReservationRequester('unavailable')(validReservation), (error) => error instanceof PickupReservationError && error.kind === 'unavailable')
  await assert.rejects(() => createFixturePickupReservationRequester('server-error')(validReservation), (error) => error instanceof PickupReservationError && error.kind === 'server')
  const abortController = new AbortController()
  const pending = createFixturePickupReservationRequester('success')(validReservation, abortController.signal)
  abortController.abort()
  await assert.rejects(() => pending, (error) => error instanceof PickupReservationError && error.kind === 'cancelled')

  const pendingReview = initialAdminAdReviews[0]
  assert.equal(decideAdminAdReview(pendingReview, 'reject', '').status, 'pending')
  const approved = decideAdminAdReview(pendingReview, 'approve', '', '2026-12-03T01:00:00.000Z')
  assert.equal(approved.status, 'approved')
  assert.equal(decideAdminAdReview(approved, 'reject', '늦은 중복 처리').status, 'approved')
  assert.equal(decideAdminAdReview(pendingReview, 'reject', '문구 확인 필요').status, 'rejected')

  const appSource = read('App.tsx')
  assert.match(appSource, /PickupReservation: 'pickup\/:truckId'/)
  assert.match(appSource, /ApprovedAdDetail/)
  assert.match(appSource, /AdminDemoBlocked/)
  assert.match(appSource, /AdminAdReviewDetail/)

  const detailSource = read('src/pages/customer/TruckDetailScreen.tsx')
  const landingScreenSource = read('src/pages/landing/PublicLandingScreen.tsx')
  const loginSource = read('src/pages/auth/OwnerLoginScreen.tsx')
  const registrationSource = read('src/pages/auth/OwnerRegistrationScreen.tsx')
  const menuSource = read('src/pages/owner/MenuManagementScreen.tsx')
  const adResultSource = read('src/pages/owner/AdResultScreen.tsx')
  const adminAdSource = read('src/pages/admin/AdminAdReviewDetailScreen.tsx')
  assert.match(detailSource, /PickupReservation/)
  assert.match(landingScreenSource, /PickupReservation/)
  assert.match(loginSource, /authPhase === 'expired'/)
  assert.match(registrationSource, /submitLockRef/)
  assert.match(menuSource, /saveState === 'saving'/)
  assert.match(adResultSource, /saveLockRef/)
  assert.match(adminAdSource, /processingRef/)
  assert.match(adminAdSource, /processState === 'failed'/)

  const html = read('public/landing/index.html')
  const css = read('public/landing/landing.css')
  const js = read('public/landing/landing.js')
  assert.match(html, /viewport-fit=cover/)
  assert.match(html, /id="empty-state"/)
  assert.match(html, /id="reservation-link"/)
  assert.match(css, /@media \(min-width: 720px\)/)
  assert.match(css, /env\(safe-area-inset-bottom\)/)
  assert.match(js, /textContent/)
  assert.match(js, /quokkafoodtruck:\/\/pickup\//)
  assert.doesNotMatch(`${html}\n${css}\n${js}`, /service_role|SUPABASE_SERVICE|PRIVATE_KEY/i)

  console.log('nine feature boundary validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
