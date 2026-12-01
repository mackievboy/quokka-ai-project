const assert = require('node:assert/strict')

const {
  MOCK_BUSINESS_NAME,
  MOCK_BUSINESS_NUMBER,
  businessVerificationOutcome,
  canAdminProcess,
  createEmptyOwnerApplicationState,
  createMockBusinessRecord,
  isAdminReviewVisible,
  isOwnerApproved,
  mockOwnerStorageKey,
  ownershipVerificationOutcome,
  transitionOwnerApplication,
} = require('../src/features/ownerApplication/model.ts')
const { parseBackendError } = require('../src/api/errors.ts')

const input = {
  representativeName: '저장하지 않을 이름',
  businessNumber: '1234567890',
  businessName: '쿼카 테스트상사',
  truckName: '쿼카 테스트트럭',
  category: '분식',
  operatingArea: '테스트 지역',
  description: '가상 데이터',
}

assert.notEqual(mockOwnerStorageKey('mock-kakao-account-a'), mockOwnerStorageKey('mock-kakao-account-b'))

const record = createMockBusinessRecord('mock-kakao-account-a', input, 'application-a', '2026-11-30T00:00:00.000Z')
assert.equal(record.businessNumber, MOCK_BUSINESS_NUMBER)
assert.equal(record.businessName, MOCK_BUSINESS_NAME)
assert.equal('representativeName' in record, false)
assert.equal('evidenceImageUri' in record, false)
assert.equal(JSON.stringify(record).includes(input.businessNumber), false)
assert.equal(JSON.stringify(record).includes(input.representativeName), false)
assert.equal(JSON.stringify(record).includes(input.businessName), false)

let automatic = {
  ...createEmptyOwnerApplicationState('mock-kakao-account-a'),
  application: record,
  scenario: 'auto-approve',
}
automatic = transitionOwnerApplication(automatic, 'business-verifying')
assert.equal(businessVerificationOutcome(automatic.scenario), 'ownership-verifying')
automatic = transitionOwnerApplication(automatic, 'ownership-verifying')
assert.equal(ownershipVerificationOutcome(automatic.scenario), 'approved')
automatic = transitionOwnerApplication(automatic, 'approved', { approvalSource: 'automatic' })
assert.equal(isOwnerApproved(automatic.status), true)
assert.equal(isAdminReviewVisible(automatic), false)

let exception = {
  ...createEmptyOwnerApplicationState('mock-kakao-account-b'),
  application: { ...record, id: 'application-b', accountId: 'mock-kakao-account-b' },
  scenario: 'needs-review',
}
exception = transitionOwnerApplication(exception, 'business-verifying')
exception = transitionOwnerApplication(exception, 'ownership-verifying')
exception = transitionOwnerApplication(exception, ownershipVerificationOutcome(exception.scenario))
assert.equal(exception.status, 'needs-review')
assert.equal(isAdminReviewVisible(exception), true)
exception = transitionOwnerApplication(exception, 'pending-review')
assert.equal(canAdminProcess(exception.status), true)
exception = transitionOwnerApplication(exception, 'supplement-requested', { reason: '영업 지역 보완' })
assert.equal(canAdminProcess(exception.status), false)
assert.equal(exception.supplementReason, '영업 지역 보완')

assert.equal(businessVerificationOutcome('business-mismatch'), 'verification-failed')
assert.equal(businessVerificationOutcome('service-unavailable'), 'verification-unavailable')
assert.equal(isOwnerApproved('pending-review'), false)

const restored = JSON.parse(JSON.stringify(exception))
assert.equal(restored.accountId, 'mock-kakao-account-b')
assert.equal(restored.application.accountId, 'mock-kakao-account-b')
assert.equal(restored.status, 'supplement-requested')

assert.deepEqual(parseBackendError({ error: { code: 'FUTURE_CODE', message: '노출하지 않을 서버 원문', fields: ['region', 7] } }), {
  code: 'FUTURE_CODE',
  fields: ['region'],
})
assert.equal(parseBackendError({ message: 'unknown' }), null)

console.log('owner workflow validation: passed')
