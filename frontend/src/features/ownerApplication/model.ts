export type OwnerApplicationStatus =
  | 'not-applied'
  | 'business-verifying'
  | 'ownership-verifying'
  | 'approved'
  | 'verification-failed'
  | 'verification-unavailable'
  | 'needs-review'
  | 'pending-review'
  | 'supplement-requested'
  | 'rejected'
  | 'resubmittable'

export type OwnerApplicationScenario = 'auto-approve' | 'business-mismatch' | 'service-unavailable' | 'needs-review'
export type OwnerApprovalSource = 'automatic' | 'administrator' | null
export type AdminOwnerDecision = 'approve' | 'reject' | 'request-supplement'

export interface OwnerApplicationInput {
  representativeName: string
  businessNumber: string
  businessName: string
  truckName: string
  category: string
  operatingArea: string
  description: string
}

/**
 * 화면에서 조회하는 사업자 도메인 모델입니다.
 * 실제 서비스에서는 Backend가 암호화 저장하고 권한에 맞는 응답만 제공합니다.
 * Mock 저장소에는 아래 가상 번호만 저장하며 검증 입력 원문은 포함하지 않습니다.
 */
export interface OwnerBusinessRecord {
  id: string
  accountId: string
  businessNumber: string
  businessName: string
  truckName: string
  category: string
  operatingArea: string
  description: string
  submittedAt: string
  updatedAt: string
}

export interface OwnerApplicationTransition {
  status: OwnerApplicationStatus
  at: string
  reason?: string
}

export interface OwnerApplicationState {
  version: 2
  accountId: string
  status: OwnerApplicationStatus
  application: OwnerBusinessRecord | null
  scenario: OwnerApplicationScenario
  approvalSource: OwnerApprovalSource
  rejectionReason: string | null
  supplementReason: string | null
  verificationReason: string | null
  history: OwnerApplicationTransition[]
}

export const MOCK_BUSINESS_NUMBER = '0000000000'
export const MOCK_BUSINESS_NAME = '쿼카 가상상사'

export function createEmptyOwnerApplicationState(accountId = ''): OwnerApplicationState {
  return {
    version: 2,
    accountId,
    status: 'not-applied',
    application: null,
    scenario: 'auto-approve',
    approvalSource: null,
    rejectionReason: null,
    supplementReason: null,
    verificationReason: null,
    history: [],
  }
}

export function createMockBusinessRecord(
  accountId: string,
  input: OwnerApplicationInput,
  previousId?: string,
  now = new Date().toISOString(),
): OwnerBusinessRecord {
  return {
    id: previousId ?? `mock-owner-${accountId}-${Date.now()}`,
    accountId,
    businessNumber: MOCK_BUSINESS_NUMBER,
    businessName: MOCK_BUSINESS_NAME,
    truckName: input.truckName.trim(),
    category: input.category,
    operatingArea: input.operatingArea.trim(),
    description: input.description.trim(),
    submittedAt: now,
    updatedAt: now,
  }
}

export function transitionOwnerApplication(
  state: OwnerApplicationState,
  status: OwnerApplicationStatus,
  options: {
    reason?: string
    approvalSource?: OwnerApprovalSource
    scenario?: OwnerApplicationScenario
  } = {},
  at = new Date().toISOString(),
): OwnerApplicationState {
  return {
    ...state,
    status,
    scenario: options.scenario ?? state.scenario,
    approvalSource: options.approvalSource === undefined ? state.approvalSource : options.approvalSource,
    rejectionReason: status === 'rejected' ? options.reason ?? state.rejectionReason : state.rejectionReason,
    supplementReason: status === 'supplement-requested' ? options.reason ?? state.supplementReason : state.supplementReason,
    verificationReason: status === 'verification-failed' || status === 'verification-unavailable'
      ? options.reason ?? state.verificationReason
      : state.verificationReason,
    application: state.application ? { ...state.application, updatedAt: at } : null,
    history: [...state.history, { status, at, reason: options.reason }],
  }
}

export function businessVerificationOutcome(scenario: OwnerApplicationScenario): OwnerApplicationStatus {
  if (scenario === 'business-mismatch') return 'verification-failed'
  if (scenario === 'service-unavailable') return 'verification-unavailable'
  return 'ownership-verifying'
}

export function ownershipVerificationOutcome(scenario: OwnerApplicationScenario): OwnerApplicationStatus {
  return scenario === 'needs-review' ? 'needs-review' : 'approved'
}

export function isOwnerApproved(status: OwnerApplicationStatus) {
  return status === 'approved'
}

export function isAdminReviewVisible(state: OwnerApplicationState) {
  return state.status === 'needs-review'
    || state.status === 'pending-review'
    || state.status === 'supplement-requested'
    || state.status === 'rejected'
    || (state.status === 'approved' && state.approvalSource === 'administrator')
}

export function canAdminProcess(status: OwnerApplicationStatus) {
  return status === 'needs-review' || status === 'pending-review'
}

export function mockOwnerStorageKey(accountId: string) {
  return `quokka:mock-owner-application:v2:${encodeURIComponent(accountId)}`
}
