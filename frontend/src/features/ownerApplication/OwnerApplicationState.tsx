import { createContext, type PropsWithChildren, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { useAuthState } from '../auth/AuthState'
import {
  businessVerificationOutcome,
  canAdminProcess,
  createEmptyOwnerApplicationState,
  createMockBusinessRecord,
  ownershipVerificationOutcome,
  transitionOwnerApplication,
  type AdminOwnerDecision,
  type OwnerApplicationInput,
  type OwnerApplicationScenario,
  type OwnerApplicationState,
  type OwnerApplicationStatus,
} from './model'
import { mockOwnerApplicationRepository } from './mockRepository'
import { restoreOwnerApplicationSnapshot } from './restoreOwnerApplication'

const MOCK_STEP_DELAY_MS = 650
const BUSINESS_MISMATCH_REASON = '가상 사업자번호와 입력한 상호 정보가 일치하지 않는 Mock 시나리오입니다.'
const SERVICE_UNAVAILABLE_REASON = '국세청 검증 서비스가 일시적으로 응답하지 않는 Mock 시나리오입니다.'

interface OwnerApplicationStateValue {
  ownerReady: boolean
  ownerApplicationState: OwnerApplicationState
  adminApplicationStates: OwnerApplicationState[]
  submitOwnerApplication: (input: OwnerApplicationInput, scenario?: OwnerApplicationScenario) => void
  requestAdminReview: () => void
  retryOwnerVerification: () => void
  acknowledgeOwnerRejection: () => void
  adminDecideOwnerApplication: (applicationId: string, decision: AdminOwnerDecision, reason?: string) => Promise<void>
  setMockOwnerApplicationStatus: (status: OwnerApplicationStatus, reason?: string) => void
  refreshAdminApplications: () => Promise<void>
}

const OwnerApplicationStateContext = createContext<OwnerApplicationStateValue | null>(null)
const delay = (duration: number) => new Promise((resolve) => setTimeout(resolve, duration))

export function OwnerApplicationStateProvider({ children }: PropsWithChildren) {
  const { account, authReady } = useAuthState()
  const [ownerReady, setOwnerReady] = useState(false)
  const [ownerApplicationState, setOwnerApplicationState] = useState(() => createEmptyOwnerApplicationState())
  const [adminApplicationStates, setAdminApplicationStates] = useState<OwnerApplicationState[]>([])
  const activeAccountIdRef = useRef<string | null>(null)
  const runTokensRef = useRef(new Map<string, string>())
  const restoreGenerationRef = useRef(0)

  useEffect(() => {
    activeAccountIdRef.current = account?.id ?? null
  }, [account?.id])

  const refreshAdminApplications = useCallback(async () => {
    try {
      const states = await mockOwnerApplicationRepository.listAll()
      setAdminApplicationStates(states)
    } catch {
      setAdminApplicationStates([])
    }
  }, [])

  const persistAndPublish = useCallback(async (accountId: string, next: OwnerApplicationState) => {
    await mockOwnerApplicationRepository.saveForAccount(accountId, next)
    setAdminApplicationStates((current) => {
      const withoutCurrent = current.filter((item) => item.accountId !== accountId)
      return next.application ? [...withoutCurrent, next] : withoutCurrent
    })
    if (activeAccountIdRef.current === accountId) setOwnerApplicationState(next)
  }, [])

  const runVerification = useCallback(async (accountId: string, initial: OwnerApplicationState) => {
    const runToken = `${initial.application?.id ?? 'none'}:${Date.now()}`
    runTokensRef.current.set(accountId, runToken)

    const isCurrentRun = () => runTokensRef.current.get(accountId) === runToken
    let current = initial
    if (current.status !== 'business-verifying' && current.status !== 'ownership-verifying') return

    if (current.status === 'business-verifying') {
      await delay(MOCK_STEP_DELAY_MS)
      if (!isCurrentRun()) return
      const nextStatus = businessVerificationOutcome(current.scenario)
      const reason = nextStatus === 'verification-failed'
        ? BUSINESS_MISMATCH_REASON
        : nextStatus === 'verification-unavailable'
          ? SERVICE_UNAVAILABLE_REASON
          : undefined
      current = transitionOwnerApplication(current, nextStatus, { reason })
      await persistAndPublish(accountId, current)
      if (nextStatus !== 'ownership-verifying') return
    }

    await delay(MOCK_STEP_DELAY_MS)
    if (!isCurrentRun()) return
    const finalStatus = ownershipVerificationOutcome(current.scenario)
    current = transitionOwnerApplication(current, finalStatus, {
      approvalSource: finalStatus === 'approved' ? 'automatic' : null,
      reason: finalStatus === 'needs-review' ? '운영 권한을 자동으로 확인할 수 없는 Mock 예외입니다.' : undefined,
    })
    await persistAndPublish(accountId, current)
  }, [persistAndPublish])

  useEffect(() => {
    if (!authReady) return
    const accountId = account?.id ?? null
    const generation = ++restoreGenerationRef.current
    const isCurrentRestore = () => restoreGenerationRef.current === generation && activeAccountIdRef.current === accountId
    runTokensRef.current.clear()
    setOwnerReady(false)
    setOwnerApplicationState(createEmptyOwnerApplicationState(accountId ?? ''))

    const restore = async () => {
      try {
        const snapshot = await restoreOwnerApplicationSnapshot({
          accountId,
          repository: mockOwnerApplicationRepository,
          createEmptyState: createEmptyOwnerApplicationState,
          isCurrent: isCurrentRestore,
        })
        if (!snapshot || !isCurrentRestore()) return
        setOwnerApplicationState(snapshot.ownerState)
        setAdminApplicationStates(snapshot.adminStates)
        if (accountId && (snapshot.ownerState.status === 'business-verifying' || snapshot.ownerState.status === 'ownership-verifying')) {
          void runVerification(accountId, snapshot.ownerState)
        }
      } catch {
        if (!isCurrentRestore()) return
        setOwnerApplicationState(createEmptyOwnerApplicationState(accountId ?? ''))
        setAdminApplicationStates([])
      } finally {
        if (isCurrentRestore()) setOwnerReady(true)
      }
    }
    void restore()
    return () => {
      if (restoreGenerationRef.current === generation) restoreGenerationRef.current += 1
    }
  }, [account?.id, authReady, runVerification])

  const value = useMemo<OwnerApplicationStateValue>(() => ({
    ownerReady,
    ownerApplicationState,
    adminApplicationStates,
    submitOwnerApplication: (input, scenario = 'auto-approve') => {
      if (!account) return
      const application = createMockBusinessRecord(account.id, input, ownerApplicationState.application?.id)
      const base: OwnerApplicationState = {
        ...createEmptyOwnerApplicationState(account.id),
        application,
        scenario,
        history: ownerApplicationState.history,
      }
      const next = transitionOwnerApplication(base, 'business-verifying', { scenario, approvalSource: null })
      void persistAndPublish(account.id, next).then(() => runVerification(account.id, next))
    },
    requestAdminReview: () => {
      if (!account || ownerApplicationState.status !== 'needs-review') return
      const next = transitionOwnerApplication(ownerApplicationState, 'pending-review', {
        reason: '사용자가 예외 관리자 심사를 요청했습니다.',
      })
      void persistAndPublish(account.id, next)
    },
    retryOwnerVerification: () => {
      if (!account || !ownerApplicationState.application) return
      const next = transitionOwnerApplication({
        ...ownerApplicationState,
        approvalSource: null,
        verificationReason: null,
        rejectionReason: null,
        supplementReason: null,
      }, 'business-verifying', { scenario: 'auto-approve', approvalSource: null })
      void persistAndPublish(account.id, next).then(() => runVerification(account.id, next))
    },
    acknowledgeOwnerRejection: () => {
      if (!account || ownerApplicationState.status !== 'rejected') return
      const next = transitionOwnerApplication(ownerApplicationState, 'resubmittable', {
        reason: '반려 사유 확인 완료',
        approvalSource: null,
      })
      void persistAndPublish(account.id, next)
    },
    adminDecideOwnerApplication: async (applicationId, decision, reason) => {
      const target = adminApplicationStates.find((state) => state.application?.id === applicationId)
      if (!target || !canAdminProcess(target.status)) return
      const status: OwnerApplicationStatus = decision === 'approve'
        ? 'approved'
        : decision === 'reject'
          ? 'rejected'
          : 'supplement-requested'
      const next = transitionOwnerApplication(target, status, {
        reason,
        approvalSource: decision === 'approve' ? 'administrator' : null,
      })
      await persistAndPublish(target.accountId, next)
    },
    setMockOwnerApplicationStatus: (status, reason) => {
      if (!account) return
      const next = transitionOwnerApplication(ownerApplicationState, status, {
        reason,
        approvalSource: status === 'approved' ? 'automatic' : null,
      })
      void persistAndPublish(account.id, next)
    },
    refreshAdminApplications,
  }), [account, adminApplicationStates, ownerApplicationState, ownerReady, persistAndPublish, refreshAdminApplications, runVerification])

  return <OwnerApplicationStateContext.Provider value={value}>{children}</OwnerApplicationStateContext.Provider>
}

export function useOwnerApplicationState() {
  const context = useContext(OwnerApplicationStateContext)
  if (!context) throw new Error('useOwnerApplicationState must be used inside OwnerApplicationStateProvider')
  return context
}
