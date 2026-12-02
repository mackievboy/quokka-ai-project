const assert = require('node:assert/strict')

const { createMockLoginRunController } = require('../src/features/auth/mockLoginRun.ts')
const {
  createEmptyOwnerApplicationState,
  createMockBusinessRecord,
  transitionOwnerApplication,
} = require('../src/features/ownerApplication/model.ts')
const { restoreOwnerApplicationSnapshot } = require('../src/features/ownerApplication/restoreOwnerApplication.ts')
const {
  clampCalendarDay,
  daysInCalendarMonth,
  isValidCalendarDate,
  moveCalendarMonth,
} = require('../src/features/scheduling/calendar.ts')

const testInput = {
  representativeName: '저장하지 않을 이름',
  businessNumber: '1234567890',
  businessName: '가상 상호',
  truckName: '테스트 푸드트럭',
  category: '분식',
  operatingArea: '테스트 지역',
  description: '가상 데이터',
}

function approvedState(accountId) {
  const application = createMockBusinessRecord(accountId, testInput, `application-${accountId}`, '2026-11-30T00:00:00.000Z')
  return transitionOwnerApplication({
    ...createEmptyOwnerApplicationState(accountId),
    application,
  }, 'approved', { approvalSource: 'automatic' }, '2026-11-30T00:01:00.000Z')
}

function createRepository(overrides = {}) {
  return {
    clearLegacySharedState: async () => {},
    loadForAccount: async (accountId) => createEmptyOwnerApplicationState(accountId),
    listAll: async () => [],
    saveForAccount: async () => {},
    ...overrides,
  }
}

function createFakeScheduler() {
  let nextId = 0
  const callbacks = new Map()
  return {
    scheduler: {
      schedule(callback) {
        const id = ++nextId
        callbacks.set(id, callback)
        return id
      },
      cancel() {
        // 취소 뒤 늦게 콜백이 도착하는 상황을 검증하기 위해 콜백은 보존합니다.
      },
    },
    latestId: () => nextId,
    fire: (id) => callbacks.get(id)?.(),
  }
}

async function testOwnerRestore() {
  let legacyClearCount = 0
  const guest = await restoreOwnerApplicationSnapshot({
    accountId: null,
    repository: createRepository({ clearLegacySharedState: async () => { legacyClearCount += 1 } }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  assert.equal(legacyClearCount, 1)
  assert.equal(guest?.ownerState.status, 'not-applied')
  assert.equal(guest?.ownerState.accountId, '')
  assert.equal(guest?.recoveredFromStorageError, false)

  const legacyFailure = await restoreOwnerApplicationSnapshot({
    accountId: null,
    repository: createRepository({ clearLegacySharedState: async () => { throw new Error('legacy failure') } }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  assert.equal(legacyFailure?.ownerState.status, 'not-applied')
  assert.equal(legacyFailure?.recoveredFromStorageError, true)

  const restoreFailure = await restoreOwnerApplicationSnapshot({
    accountId: 'account-a',
    repository: createRepository({ loadForAccount: async () => { throw new Error('restore failure') } }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  assert.equal(restoreFailure?.ownerState.accountId, 'account-a')
  assert.equal(restoreFailure?.ownerState.status, 'not-applied')
  assert.equal(restoreFailure?.ownerState.approvalSource, null)
  assert.equal(restoreFailure?.recoveredFromStorageError, true)

  const unverifiedApproval = { ...approvedState('account-a'), approvalSource: null }
  const unsafeApproval = await restoreOwnerApplicationSnapshot({
    accountId: 'account-a',
    repository: createRepository({ loadForAccount: async () => unverifiedApproval }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  assert.equal(unsafeApproval?.ownerState.status, 'not-applied')

  const wrongAccount = await restoreOwnerApplicationSnapshot({
    accountId: 'account-b',
    repository: createRepository({ loadForAccount: async () => approvedState('account-a') }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  assert.equal(wrongAccount?.ownerState.accountId, 'account-b')
  assert.equal(wrongAccount?.ownerState.status, 'not-applied')

  let releaseAccountA
  let signalAccountALoadStarted
  const accountALoadStarted = new Promise((resolve) => { signalAccountALoadStarted = resolve })
  let accountAIsCurrent = true
  const accountARestore = restoreOwnerApplicationSnapshot({
    accountId: 'account-a',
    repository: createRepository({
      loadForAccount: async () => {
        signalAccountALoadStarted()
        return new Promise((resolve) => { releaseAccountA = resolve })
      },
    }),
    createEmptyState: createEmptyOwnerApplicationState,
    isCurrent: () => accountAIsCurrent,
  })
  await accountALoadStarted
  accountAIsCurrent = false
  const accountBRestore = await restoreOwnerApplicationSnapshot({
    accountId: 'account-b',
    repository: createRepository({ loadForAccount: async () => approvedState('account-b') }),
    createEmptyState: createEmptyOwnerApplicationState,
  })
  releaseAccountA(approvedState('account-a'))
  assert.equal(await accountARestore, null)
  assert.equal(accountBRestore?.ownerState.accountId, 'account-b')
  assert.equal(accountBRestore?.ownerState.status, 'approved')
}

function testLoginCancellation() {
  const normalClock = createFakeScheduler()
  const normalRun = createMockLoginRunController(normalClock.scheduler)
  let normalSignIns = 0
  assert.equal(normalRun.start(() => { normalSignIns += 1 }, 450), true)
  assert.equal(normalRun.isPending(), true)
  normalClock.fire(normalClock.latestId())
  assert.equal(normalSignIns, 1)
  assert.equal(normalRun.isPending(), false)

  for (const reason of ['guest-navigation', 'android-back', 'unmount']) {
    const clock = createFakeScheduler()
    const run = createMockLoginRunController(clock.scheduler)
    let signIns = 0
    assert.equal(run.start(() => { signIns += 1 }, 450), true, reason)
    assert.equal(run.cancel(), true, reason)
    clock.fire(clock.latestId())
    assert.equal(signIns, 0, reason)
  }

  const duplicateClock = createFakeScheduler()
  const duplicateRun = createMockLoginRunController(duplicateClock.scheduler)
  let duplicateSignIns = 0
  assert.equal(duplicateRun.start(() => { duplicateSignIns += 1 }, 450), true)
  assert.equal(duplicateRun.start(() => { duplicateSignIns += 100 }, 450), false)
  const lateCallbackId = duplicateClock.latestId()
  duplicateRun.cancel()
  duplicateClock.fire(lateCallbackId)
  assert.equal(duplicateSignIns, 0)
}

function testCalendarDates() {
  assert.equal(daysInCalendarMonth(2026, 2), 28)
  assert.equal(isValidCalendarDate(2026, 2, 28), true)
  assert.equal(isValidCalendarDate(2026, 2, 29), false)
  assert.equal(daysInCalendarMonth(2028, 2), 29)
  assert.equal(isValidCalendarDate(2028, 2, 29), true)
  assert.equal(isValidCalendarDate(2028, 2, 30), false)
  for (const month of [1, 3, 5, 7, 8, 10, 12]) assert.equal(daysInCalendarMonth(2026, month), 31)
  assert.deepEqual(moveCalendarMonth(2026, 12, 1), { year: 2027, month: 1 })
  assert.deepEqual(moveCalendarMonth(2026, 1, -1), { year: 2025, month: 12 })
  assert.equal(clampCalendarDay(2026, 2, 31), 28)
  assert.equal(clampCalendarDay(2028, 2, 31), 29)
}

async function main() {
  await testOwnerRestore()
  testLoginCancellation()
  testCalendarDates()
  console.log('PR #19 regression validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
