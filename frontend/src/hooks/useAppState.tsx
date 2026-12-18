import AsyncStorage from '@react-native-async-storage/async-storage'
import { createContext, type PropsWithChildren, useContext, useEffect, useMemo, useState } from 'react'

import { AuthStateProvider, useAuthState } from '../features/auth/AuthState'
import {
  decideAdminAdReview as applyAdminAdReviewDecision,
  initialAdminAdReviews,
  type AdminAdReviewDecision,
  type AdminAdReviewRecord,
} from '../features/adminAdvertising/model'
import type { ValidationIssue } from '../features/advertising/validation'
import { OwnerApplicationStateProvider, useOwnerApplicationState } from '../features/ownerApplication/OwnerApplicationState'
import { createEmptyOwnerApplicationState } from '../features/ownerApplication/model'
import { OwnerApiStateProvider, useOwnerApiState } from '../features/ownerApi/OwnerApiState'
import { addRecentValue, readLocalStringList, removeRecentValue } from '../features/customer/localHistory'
import { createDuplicatedAdRecord } from '../features/advertising/library'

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
  archived?: boolean
  issues: ValidationIssue[]
}

export interface NotificationPreferences {
  operations: boolean
  favoriteStoreOpen: boolean
  marketing: boolean
}

interface CoreAppStateValue {
  coreReady: boolean
  hasCompletedOnboarding: boolean
  completeOnboarding: () => void
  resetOnboarding: () => void
  favoriteIds: Set<string>
  toggleFavorite: (id: string) => void
  recentSearches: string[]
  addRecentSearch: (query: string) => void
  removeRecentSearch: (query: string) => void
  clearRecentSearches: () => void
  recentViewedTruckIds: string[]
  recordViewedTruck: (id: string) => void
  notificationPreferences: NotificationPreferences
  setNotificationPreference: (key: keyof NotificationPreferences, enabled: boolean) => void
  advertisements: AdvertisementRecord[]
  adminAdReviews: AdminAdReviewRecord[]
  saveAdvertisement: (advertisement: AdvertisementRecord) => void
  updateAdvertisement: (advertisement: AdvertisementRecord) => void
  duplicateAdvertisement: (id: string) => AdvertisementRecord | null
  toggleArchiveAdvertisement: (id: string) => void
  deleteAdvertisement: (id: string) => void
  decideAdminAdReview: (reviewId: string, decision: AdminAdReviewDecision, reason: string) => void
}

const CoreAppStateContext = createContext<CoreAppStateValue | null>(null)

function CoreAppStateProvider({ children }: PropsWithChildren) {
  const [coreReady, setCoreReady] = useState(false)
  const [hasCompletedOnboarding, setHasCompletedOnboarding] = useState(false)
  const [favoriteIds, setFavoriteIds] = useState(() => new Set<string>(['happy-bungeo']))
  const [recentSearches, setRecentSearches] = useState<string[]>([])
  const [recentViewedTruckIds, setRecentViewedTruckIds] = useState<string[]>([])
  const [notificationPreferences, setNotificationPreferences] = useState<NotificationPreferences>({ operations: false, favoriteStoreOpen: false, marketing: false })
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
      archived: false,
      issues: [],
    },
  ])
  const [adminAdReviews, setAdminAdReviews] = useState<AdminAdReviewRecord[]>(initialAdminAdReviews)

  const queueAdForReview = (advertisement: AdvertisementRecord, note = '초안 검토 접수 (개발용)') => {
    setAdminAdReviews((current) => {
      const existing = current.find((item) => item.advertisementId === advertisement.id)
      const now = new Date().toISOString()
      const review: AdminAdReviewRecord = {
        id: existing?.id ?? `admin-review-${advertisement.id}`,
        advertisementId: advertisement.id,
        storeName: '행복 붕어빵 트럭 · Mock',
        title: advertisement.title,
        promoCopy: advertisement.promoCopy,
        status: 'pending',
        reason: null,
        updatedAt: now,
        history: [
          ...(existing?.history ?? []),
          { status: 'pending', at: now, reason: note },
        ],
      }
      return [review, ...current.filter((item) => item.advertisementId !== advertisement.id)]
    })
  }

  useEffect(() => {
    const restore = async () => {
      try {
        const [onboarding, favorites, searches, viewed, notifications] = await Promise.all([
          AsyncStorage.getItem('quokka:onboarding-complete'),
          AsyncStorage.getItem('quokka:local-favorites:v1'),
          AsyncStorage.getItem('quokka:recent-searches:v1'),
          AsyncStorage.getItem('quokka:recent-viewed:v1'),
          AsyncStorage.getItem('quokka:notification-preferences:v1'),
        ])
        setHasCompletedOnboarding(onboarding === 'true')
        const restoredFavorites = readLocalStringList(favorites, 100)
        if (restoredFavorites) setFavoriteIds(new Set(restoredFavorites))
        setRecentSearches(readLocalStringList(searches) ?? [])
        setRecentViewedTruckIds(readLocalStringList(viewed) ?? [])
        if (notifications) {
          const parsed: unknown = JSON.parse(notifications)
          if (parsed && typeof parsed === 'object') {
            const value = parsed as Record<string, unknown>
            setNotificationPreferences({
              operations: value.operations === true,
              favoriteStoreOpen: value.favoriteStoreOpen === true,
              marketing: value.marketing === true,
            })
          }
        }
      } catch {
        // 로컬 설정 복원 실패는 앱 탐색을 막지 않습니다.
      } finally {
        setCoreReady(true)
      }
    }
    void restore()
  }, [])

  useEffect(() => {
    if (!coreReady) return
    void AsyncStorage.setItem('quokka:local-favorites:v1', JSON.stringify([...favoriteIds]))
    void AsyncStorage.setItem('quokka:recent-searches:v1', JSON.stringify(recentSearches))
    void AsyncStorage.setItem('quokka:recent-viewed:v1', JSON.stringify(recentViewedTruckIds))
    void AsyncStorage.setItem('quokka:notification-preferences:v1', JSON.stringify(notificationPreferences))
  }, [coreReady, favoriteIds, recentSearches, recentViewedTruckIds, notificationPreferences])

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
    recentSearches,
    addRecentSearch: (query) => setRecentSearches((current) => addRecentValue(current, query)),
    removeRecentSearch: (query) => setRecentSearches((current) => removeRecentValue(current, query)),
    clearRecentSearches: () => setRecentSearches([]),
    recentViewedTruckIds,
    recordViewedTruck: (id) => setRecentViewedTruckIds((current) => addRecentValue(current, id)),
    notificationPreferences,
    setNotificationPreference: (key, enabled) => setNotificationPreferences((current) => ({ ...current, [key]: enabled })),
    advertisements,
    adminAdReviews,
    saveAdvertisement: (advertisement) => {
      setAdvertisements((current) => [{ ...advertisement, archived: advertisement.archived ?? false }, ...current.filter((item) => item.id !== advertisement.id)])
      queueAdForReview(advertisement, '초안 저장 및 검토 요청 (개발용)')
    },
    updateAdvertisement: (advertisement) => {
      setAdvertisements((current) => current.map((item) => item.id === advertisement.id ? { ...advertisement, archived: advertisement.archived ?? item.archived ?? false } : item))
      queueAdForReview(advertisement, '초안 수정 및 재검토 요청 (개발용)')
    },
    duplicateAdvertisement: (id) => {
      const source = advertisements.find((item) => item.id === id)
      if (!source) return null
      const copy = createDuplicatedAdRecord(source, `ad-copy-${Date.now()}`, new Date().toLocaleDateString('ko-KR'))
      setAdvertisements((current) => [copy, ...current])
      queueAdForReview(copy, '초안 복제 생성 (개발용)')
      return copy
    },
    toggleArchiveAdvertisement: (id) => {
      setAdvertisements((current) => current.map((item) => item.id === id ? { ...item, archived: !item.archived } : item))
    },
    deleteAdvertisement: (id) => {
      setAdvertisements((current) => current.filter((item) => item.id !== id))
      setAdminAdReviews((current) => current.filter((item) => item.advertisementId !== id))
    },
    decideAdminAdReview: (reviewId, decision, reason) => {
      setAdminAdReviews((current) => current.map((item) => item.id === reviewId
        ? applyAdminAdReviewDecision(item, decision, reason)
        : item))
    },
  }), [adminAdReviews, advertisements, coreReady, favoriteIds, hasCompletedOnboarding, recentSearches, recentViewedTruckIds, notificationPreferences])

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
        <OwnerApiStateProvider><OwnerApplicationStateProvider>{children}</OwnerApplicationStateProvider></OwnerApiStateProvider>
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
  const ownerApi = useOwnerApiState()
  const ownerState = auth.account && owner.ownerApplicationState.accountId === auth.account.id
    ? owner.ownerApplicationState
    : createEmptyOwnerApplicationState(auth.account?.id ?? '')
  const ownerStateMatchesAccount = auth.account
    ? owner.ownerApplicationState.accountId === auth.account.id
    : owner.ownerApplicationState.accountId === ''

  return useMemo(() => ({
    ...core,
    account: auth.account,
    authPhase: auth.authPhase,
    authError: auth.authError,
    profileAlias: auth.profileAlias,
    setProfileAlias: auth.setProfileAlias,
    authProviderKind: auth.authProviderKind,
    signIn: auth.signIn,
    signOut: auth.signOut,
    expireSession: auth.expireSession,
    getAccessToken: auth.getAccessToken,
    ...ownerApi,
    hasOwnerAccess: ownerApi.ownerApiMode === 'backend' ? ownerApi.backendOwnerAccess : ownerState.status === 'approved',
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
  }), [auth, core, owner, ownerApi, ownerState, ownerStateMatchesAccount])
}
