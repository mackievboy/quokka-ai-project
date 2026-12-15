import AsyncStorage from '@react-native-async-storage/async-storage'
import { createContext, type PropsWithChildren, useContext, useEffect, useMemo, useRef, useState } from 'react'

import {
  AuthProviderError,
  createAuthRunCoordinator,
  createMockAuthProvider,
  type AuthSession,
  type SocialProvider,
  type TestAccount,
} from './provider'
import { createSupabaseAuthProvider } from './supabaseProvider'

export type { SocialProvider } from './provider'

export type MockAccount = AuthSession
export type AuthPhase = 'restoring' | 'anonymous' | 'signing-in' | 'authenticated' | 'expired' | 'error'

interface AuthStateValue {
  authProviderKind: 'mock' | 'supabase'
  account: MockAccount | null
  authReady: boolean
  authPhase: AuthPhase
  authError: string | null
  profileAlias: string | null
  setProfileAlias: (value: string) => Promise<boolean>
  signIn: (provider: SocialProvider, testAccount?: TestAccount, signal?: AbortSignal) => Promise<boolean>
  signInWithEmailCode: (email: string, code: string, signal?: AbortSignal) => Promise<boolean>
  signOut: () => Promise<void>
  expireSession: () => Promise<void>
  getAccessToken: () => Promise<string | null>
}

const AuthStateContext = createContext<AuthStateValue | null>(null)
const configuredProvider = process.env.EXPO_PUBLIC_AUTH_MODE === 'supabase'
  ? createSupabaseAuthProvider()
  : createMockAuthProvider(AsyncStorage)

function aliasKey(accountId: string) { return `quokka:local-profile-alias:v1:${encodeURIComponent(accountId)}` }

async function restoreAlias(accountId: string) {
  const value = await AsyncStorage.getItem(aliasKey(accountId)).catch(() => null)
  return value && Array.from(value).length <= 30 ? value : null
}

export function AuthStateProvider({ children }: PropsWithChildren) {
  const [account, setAccount] = useState<MockAccount | null>(null)
  const [authReady, setAuthReady] = useState(false)
  const [authPhase, setAuthPhase] = useState<AuthPhase>('restoring')
  const [authError, setAuthError] = useState<string | null>(null)
  const [profileAlias, setProfileAliasState] = useState<string | null>(null)
  const authRunsRef = useRef(createAuthRunCoordinator())

  useEffect(() => {
    const run = authRunsRef.current.begin()
    const restore = async () => {
      try {
        const stored = await configuredProvider.restoreSession()
        const alias = stored ? await restoreAlias(stored.id) : null
        if (!authRunsRef.current.accepts(run)) return
        setAccount(stored)
        setProfileAliasState(alias)
        setAuthPhase(stored ? 'authenticated' : 'anonymous')
      } catch {
        if (!authRunsRef.current.accepts(run)) return
        // Mock 세션 복원 실패가 비로그인 소비자 탐색을 막지 않게 합니다.
        setAccount(null)
        setProfileAliasState(null)
        setAuthPhase('error')
        setAuthError('세션을 복원하지 못했습니다. 로그인 없이 탐색할 수 있습니다.')
      } finally {
        setAuthReady(true)
      }
    }
    void restore()
  }, [])

  useEffect(() => {
    if (authPhase !== 'authenticated') return
    return configuredProvider.subscribeSessionLoss?.(() => {
      authRunsRef.current.invalidate()
      setAccount(null)
      setProfileAliasState(null)
      setAuthPhase('expired')
      setAuthError('세션이 만료되었습니다. 다시 로그인해 주세요.')
    })
  }, [authPhase])

  const authGeneration = authRunsRef.current.current()
  const value = useMemo<AuthStateValue>(() => {
    const runSignIn = async (operation: () => Promise<AuthSession>, signal?: AbortSignal) => {
      const run = authRunsRef.current.begin()
      setAccount(null)
      setProfileAliasState(null)
      setAuthPhase('signing-in')
      setAuthError(null)
      try {
        const nextAccount = await operation()
        const alias = await restoreAlias(nextAccount.id)
        if (!authRunsRef.current.accepts(run)) return false
        if (signal?.aborted) { setAuthPhase('anonymous'); return false }
        setAccount(nextAccount)
        setProfileAliasState(alias)
        setAuthPhase('authenticated')
        return true
      } catch (error) {
        if (!authRunsRef.current.accepts(run)) return false
        if (error instanceof AuthProviderError && error.code === 'cancelled') {
          setAuthPhase('anonymous')
          return false
        }
        setAccount(null)
        setProfileAliasState(null)
        setAuthPhase('error')
        setAuthError(error instanceof AuthProviderError && error.code === 'configuration'
          ? '인증 설정이 준비되지 않았습니다.'
          : '로그인에 실패했습니다. 잠시 후 다시 시도해 주세요.')
        return false
      }
    }
    return {
      authProviderKind: configuredProvider.kind,
      account,
      authReady,
      authPhase,
      authError,
      profileAlias,
      setProfileAlias: async (nextValue) => {
        if (!account || authPhase !== 'authenticated') return false
        const trimmed = nextValue.trim()
        if (trimmed && (Array.from(trimmed).length > 30 || /[\x00-\x1f\x7f-\x9f]/u.test(trimmed))) return false
        try {
          if (trimmed) await AsyncStorage.setItem(aliasKey(account.id), trimmed)
          else await AsyncStorage.removeItem(aliasKey(account.id))
          if (!authRunsRef.current.accepts(authGeneration)) return false
          setProfileAliasState(trimmed || null)
          return true
        } catch { return false }
      },
      signIn: (provider, testAccount = 'primary', signal) => runSignIn(() => configuredProvider.signIn(provider, testAccount, signal), signal),
      signInWithEmailCode: (email, code, signal) => runSignIn(() => {
        if (!configuredProvider.signInWithEmailCode) throw new AuthProviderError('configuration')
        return configuredProvider.signInWithEmailCode(email, code, signal)
      }, signal),
      signOut: async () => {
        authRunsRef.current.invalidate()
        setAccount(null)
        setProfileAliasState(null)
        setAuthPhase('anonymous')
        setAuthError(null)
        await configuredProvider.signOut().catch(() => undefined)
      },
      expireSession: async () => {
        authRunsRef.current.invalidate()
        setAccount(null)
        setProfileAliasState(null)
        setAuthPhase('expired')
        setAuthError('세션이 만료되었습니다. 다시 로그인해 주세요.')
        await configuredProvider.signOut().catch(() => undefined)
      },
      getAccessToken: async () => {
        if (!account || authPhase !== 'authenticated' || !authRunsRef.current.accepts(authGeneration)) return null
        const token = await configuredProvider.getAccessToken(account.id)
        return authRunsRef.current.accepts(authGeneration) ? token : null
      },
    }
  }, [account, authError, authPhase, authReady, authGeneration, profileAlias])

  return <AuthStateContext.Provider value={value}>{children}</AuthStateContext.Provider>
}

export function useAuthState() {
  const context = useContext(AuthStateContext)
  if (!context) throw new Error('useAuthState must be used inside AuthStateProvider')
  return context
}
