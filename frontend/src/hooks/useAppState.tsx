import AsyncStorage from '@react-native-async-storage/async-storage'
import { createContext, type PropsWithChildren, useContext, useEffect, useMemo, useState } from 'react'

import { AuthStateProvider, useAuthState } from '../features/auth/AuthState'
import type { ValidationIssue } from '../features/advertising/validation'
import { OwnerApplicationStateProvider, useOwnerApplicationState } from '../features/ownerApplication/OwnerApplicationState'
import { createEmptyOwnerApplicationState } from '../features/ownerApplication/model'

export type { MockAccount, SocialProvider } from '../features/auth/AuthState'
export type { ValidationIssue } from '../features/advertising/validation'
export type {
  AdminOwnerDecision,
  OwnerApplicationInput,
  OwnerApplicationScenario,
  OwnerApplicationState,
  OwnerApplicationStatus,
  OwnerApplicationTransition,
  OwnerApprovalSource,
  OwnerBusinessRecord,
} from '../features/ownerApplication/model'

export interface AdvertisementDraft {
  featuredName: string
  price: number | null
  description: string
  imageUri: string | null
  tone: string
  promotion: string
}

export interface AdvertisementRecord extends AdvertisementDraft {
  id: string
  title: string
  promoCopy: string
  instagramCaption: string
  hashtags: string[]
  createdAt: string
  status: 'draft' | 'saved'
  issues: ValidationIssue[]
}

interface CoreAppStateValue {
  coreReady: boolean
  hasCompletedOnboarding: boolean
  completeOnboarding: () => void
  resetOnboarding: () => void
  favoriteIds: Set<string>
  toggleFavorite: (id: string) => void
  advertisements: AdvertisementRecord[]
  saveAdvertisement: (advertisement: AdvertisementRecord) => void
  updateAdvertisement: (advertisement: AdvertisementRecord) => void
  deleteAdvertisement: (id: string) => void
}

const CoreAppStateContext = createContext<CoreAppStateValue | null>(null)

function CoreAppStateProvider({ children }: PropsWithChildren) {
  const [coreReady, setCoreReady] = useState(false)
  const [hasCompletedOnboarding, setHasCompletedOnboarding] = useState(false)
  const [favoriteIds, setFavoriteIds] = useState(() => new Set<string>(['happy-bungeo']))
  const [advertisements, setAdvertisements] = useState<AdvertisementRecord[]>([
    {
      id: 'ad-demo-1',
      featuredName: '붕어빵 (팥)',
      price: 2000,
      description: '겉은 바삭하고 속은 따뜻한 팥붕어빵',
      imageUri: null,
      tone: '따뜻하고 맛있어 보이게',
      promotion: '',
      title: '오늘의 붕어빵',
      promoCopy: '퇴근길 따뜻한 한입',
      instagramCaption: '오늘도 따뜻하게 구운 붕어빵을 준비했어요. 서울숲에서 만나요.',
      hashtags: ['#행복붕어빵', '#서울숲', '#붕어빵', '#푸드트럭', '#오늘간식'],
      createdAt: '2026.11.27',
      status: 'saved',
      issues: [],
    },
  ])

  useEffect(() => {
    const restore = async () => {
      try {
        setHasCompletedOnboarding(await AsyncStorage.getItem('quokka:onboarding-complete') === 'true')
      } catch {
        // 로컬 설정 복원 실패는 앱 탐색을 막지 않습니다.
      } finally {
        setCoreReady(true)
      }
    }
    void restore()
  }, [])

  const value = useMemo<CoreAppStateValue>(() => ({
    coreReady,
    hasCompletedOnboarding,
    completeOnboarding: () => {
      setHasCompletedOnboarding(true)
      void AsyncStorage.setItem('quokka:onboarding-complete', 'true')
    },
    resetOnboarding: () => {
      setHasCompletedOnboarding(false)
      void AsyncStorage.removeItem('quokka:onboarding-complete')
    },
    favoriteIds,
    toggleFavorite: (id) => {
      setFavoriteIds((current) => {
        const next = new Set(current)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
    },
    advertisements,
    saveAdvertisement: (advertisement) => setAdvertisements((current) => [advertisement, ...current.filter((item) => item.id !== advertisement.id)]),
    updateAdvertisement: (advertisement) => setAdvertisements((current) => current.map((item) => item.id === advertisement.id ? advertisement : item)),
    deleteAdvertisement: (id) => setAdvertisements((current) => current.filter((item) => item.id !== id)),
  }), [advertisements, coreReady, favoriteIds, hasCompletedOnboarding])

  return <CoreAppStateContext.Provider value={value}>{children}</CoreAppStateContext.Provider>
}

function useCoreAppState() {
  const context = useContext(CoreAppStateContext)
  if (!context) throw new Error('useCoreAppState must be used inside CoreAppStateProvider')
  return context
}

export function AppStateProvider({ children }: PropsWithChildren) {
  return (
    <CoreAppStateProvider>
      <AuthStateProvider>
        <OwnerApplicationStateProvider>{children}</OwnerApplicationStateProvider>
      </AuthStateProvider>
    </CoreAppStateProvider>
  )
}

/**
 * 기존 화면의 변경 범위를 줄이는 facade입니다.
 * 내부 상태는 Core/Auth/OwnerApplication Provider로 분리되어 있습니다.
 */
export function useAppState() {
  const core = useCoreAppState()
  const auth = useAuthState()
  const owner = useOwnerApplicationState()
  const ownerState = auth.account && owner.ownerApplicationState.accountId === auth.account.id
    ? owner.ownerApplicationState
    : createEmptyOwnerApplicationState(auth.account?.id ?? '')
  const ownerStateMatchesAccount = auth.account
    ? owner.ownerApplicationState.accountId === auth.account.id
    : owner.ownerApplicationState.accountId === ''

  return useMemo(() => ({
    ...core,
    account: auth.account,
    signIn: auth.signIn,
    signOut: auth.signOut,
    startupReady: core.coreReady && auth.authReady && owner.ownerReady && ownerStateMatchesAccount,
    ownerApplication: ownerState.application,
    ownerApplicationStatus: ownerState.status,
    ownerApprovalSource: ownerState.approvalSource,
    ownerRejectionReason: ownerState.rejectionReason,
    ownerSupplementReason: ownerState.supplementReason,
    ownerVerificationReason: ownerState.verificationReason,
    ownerApplicationHistory: ownerState.history,
    ownerApplicationScenario: ownerState.scenario,
    adminApplicationStates: owner.adminApplicationStates,
    submitOwnerApplication: owner.submitOwnerApplication,
    requestAdminReview: owner.requestAdminReview,
    retryOwnerVerification: owner.retryOwnerVerification,
    acknowledgeOwnerRejection: owner.acknowledgeOwnerRejection,
    adminDecideOwnerApplication: owner.adminDecideOwnerApplication,
    setMockOwnerApplicationStatus: owner.setMockOwnerApplicationStatus,
    refreshAdminApplications: owner.refreshAdminApplications,
  }), [auth, core, owner, ownerState, ownerStateMatchesAccount])
}
