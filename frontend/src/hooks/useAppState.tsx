import AsyncStorage from '@react-native-async-storage/async-storage'
import { createContext, type PropsWithChildren, useContext, useEffect, useMemo, useState } from 'react'

export type SocialProvider = 'kakao' | 'naver'
export type OwnerApplicationStatus = 'not-applied' | 'pending' | 'approved' | 'rejected' | 'resubmittable'

export interface MockAccount {
  id: string
  displayName: string
  provider: SocialProvider
}

export interface OwnerApplicationDraft {
  representativeName: string
  businessNumber: string
  truckName: string
  category: string
  operatingArea: string
  description: string
  evidenceImageUri: string
}

export interface ValidationIssue {
  field: string
  code: string
  message: string
}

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

interface AppStateValue {
  startupReady: boolean
  hasCompletedOnboarding: boolean
  completeOnboarding: () => void
  resetOnboarding: () => void
  favoriteIds: Set<string>
  toggleFavorite: (id: string) => void
  account: MockAccount | null
  signIn: (provider: SocialProvider) => void
  signOut: () => void
  ownerApplication: OwnerApplicationDraft | null
  ownerApplicationStatus: OwnerApplicationStatus
  ownerRejectionReason: string | null
  submitOwnerApplication: (application: OwnerApplicationDraft) => void
  acknowledgeOwnerRejection: () => void
  setMockOwnerApplicationStatus: (status: OwnerApplicationStatus, reason?: string) => void
  advertisements: AdvertisementRecord[]
  saveAdvertisement: (advertisement: AdvertisementRecord) => void
  updateAdvertisement: (advertisement: AdvertisementRecord) => void
  deleteAdvertisement: (id: string) => void
}

const AppStateContext = createContext<AppStateValue | null>(null)

export function AppStateProvider({ children }: PropsWithChildren) {
  const [startupReady, setStartupReady] = useState(false)
  const [hasCompletedOnboarding, setHasCompletedOnboarding] = useState(false)
  const [favoriteIds, setFavoriteIds] = useState(() => new Set<string>(['happy-bungeo']))
  const [account, setAccount] = useState<MockAccount | null>(null)
  const [ownerApplication, setOwnerApplication] = useState<OwnerApplicationDraft | null>(null)
  const [ownerApplicationStatus, setOwnerApplicationStatus] = useState<OwnerApplicationStatus>('not-applied')
  const [ownerRejectionReason, setOwnerRejectionReason] = useState<string | null>(null)
  const [advertisements, setAdvertisements] = useState<AdvertisementRecord[]>([
    {
      id: 'ad-demo-1',
      featuredName: '붕어빵 (팥)',
      price: 2000,
      description: '겉은 바삭하고 속은 따뜻한 팥붕어빵',
      imageUri: null,
      tone: '따뜻하고 맛있어 보이게',
      promotion: '',
      title: '오늘은 붕어빵 먹는 날!',
      promoCopy: '퇴근길을 채우는 따뜻한 한입',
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
        const [onboardingValue, accountValue, applicationValue, statusValue] = await Promise.all([
          AsyncStorage.getItem('quokka:onboarding-complete'),
          AsyncStorage.getItem('quokka:mock-account'),
          AsyncStorage.getItem('quokka:owner-application'),
          AsyncStorage.getItem('quokka:owner-status'),
        ])
        setHasCompletedOnboarding(onboardingValue === 'true')
        if (accountValue) setAccount(JSON.parse(accountValue) as MockAccount)
        if (applicationValue) setOwnerApplication(JSON.parse(applicationValue) as OwnerApplicationDraft)
        if (statusValue) setOwnerApplicationStatus(statusValue as OwnerApplicationStatus)
      } catch {
        // 로컬 Mock 상태 복원 실패는 앱 탐색을 막지 않습니다.
      } finally {
        setStartupReady(true)
      }
    }
    void restore()
  }, [])

  const persistOwnerState = (status: OwnerApplicationStatus, application = ownerApplication) => {
    void AsyncStorage.setItem('quokka:owner-status', status)
    if (application) void AsyncStorage.setItem('quokka:owner-application', JSON.stringify(application))
  }

  const value = useMemo<AppStateValue>(
    () => ({
      startupReady,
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
      account,
      signIn: (provider) => {
        const nextAccount: MockAccount = {
          id: `mock-${provider}-account`,
          displayName: provider === 'kakao' ? '카카오 사용자' : '네이버 사용자',
          provider,
        }
        setAccount(nextAccount)
        void AsyncStorage.setItem('quokka:mock-account', JSON.stringify(nextAccount))
      },
      signOut: () => {
        setAccount(null)
        void AsyncStorage.removeItem('quokka:mock-account')
      },
      ownerApplication,
      ownerApplicationStatus,
      ownerRejectionReason,
      submitOwnerApplication: (application) => {
        setOwnerApplication(application)
        setOwnerRejectionReason(null)
        setOwnerApplicationStatus('pending')
        persistOwnerState('pending', application)
      },
      acknowledgeOwnerRejection: () => {
        setOwnerApplicationStatus('resubmittable')
        persistOwnerState('resubmittable')
      },
      setMockOwnerApplicationStatus: (status, reason) => {
        setOwnerApplicationStatus(status)
        setOwnerRejectionReason(status === 'rejected' ? reason || '제출한 사업자등록 정보와 상호명을 다시 확인해 주세요.' : null)
        persistOwnerState(status)
      },
      advertisements,
      saveAdvertisement: (advertisement) => setAdvertisements((current) => [advertisement, ...current.filter((item) => item.id !== advertisement.id)]),
      updateAdvertisement: (advertisement) => setAdvertisements((current) => current.map((item) => item.id === advertisement.id ? advertisement : item)),
      deleteAdvertisement: (id) => setAdvertisements((current) => current.filter((item) => item.id !== id)),
    }),
    [account, advertisements, favoriteIds, hasCompletedOnboarding, ownerApplication, ownerApplicationStatus, ownerRejectionReason, startupReady],
  )

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>
}

export function useAppState() {
  const context = useContext(AppStateContext)
  if (!context) throw new Error('useAppState must be used inside AppStateProvider')
  return context
}
