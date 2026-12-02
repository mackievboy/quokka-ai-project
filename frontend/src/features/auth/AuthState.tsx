import AsyncStorage from '@react-native-async-storage/async-storage'
import { createContext, type PropsWithChildren, useContext, useEffect, useMemo, useState } from 'react'

export type SocialProvider = 'kakao' | 'naver'

export interface MockAccount {
  id: string
  displayName: string
  provider: SocialProvider
}

interface AuthStateValue {
  account: MockAccount | null
  authReady: boolean
  signIn: (provider: SocialProvider, testAccount?: 'primary' | 'secondary') => void
  signOut: () => void
}

const MOCK_ACCOUNT_KEY = 'quokka:mock-account'
const AuthStateContext = createContext<AuthStateValue | null>(null)

export function AuthStateProvider({ children }: PropsWithChildren) {
  const [account, setAccount] = useState<MockAccount | null>(null)
  const [authReady, setAuthReady] = useState(false)

  useEffect(() => {
    const restore = async () => {
      try {
        const stored = await AsyncStorage.getItem(MOCK_ACCOUNT_KEY)
        if (stored) setAccount(JSON.parse(stored) as MockAccount)
      } catch {
        // Mock 세션 복원 실패가 비로그인 소비자 탐색을 막지 않게 합니다.
      } finally {
        setAuthReady(true)
      }
    }
    void restore()
  }, [])

  const value = useMemo<AuthStateValue>(() => ({
    account,
    authReady,
    signIn: (provider, testAccount = 'primary') => {
      const suffix = testAccount === 'secondary' ? 'b' : 'a'
      const nextAccount: MockAccount = {
        id: `mock-${provider}-account-${suffix}`,
        displayName: provider === 'kakao'
          ? `카카오 테스트 사용자 ${suffix.toUpperCase()}`
          : `네이버 테스트 사용자 ${suffix.toUpperCase()}`,
        provider,
      }
      setAccount(nextAccount)
      void AsyncStorage.setItem(MOCK_ACCOUNT_KEY, JSON.stringify(nextAccount))
    },
    signOut: () => {
      setAccount(null)
      void AsyncStorage.removeItem(MOCK_ACCOUNT_KEY)
    },
  }), [account, authReady])

  return <AuthStateContext.Provider value={value}>{children}</AuthStateContext.Provider>
}

export function useAuthState() {
  const context = useContext(AuthStateContext)
  if (!context) throw new Error('useAuthState must be used inside AuthStateProvider')
  return context
}
