export type AuthProviderKind = 'mock' | 'supabase'
export type SocialProvider = 'kakao' | 'naver'
export type TestAccount = 'primary' | 'secondary'

export interface AuthSession {
  id: string
  displayName: string
  provider: SocialProvider | 'email'
}

export interface AuthStorage {
  getItem: (key: string) => Promise<string | null>
  setItem: (key: string, value: string) => Promise<void>
  removeItem: (key: string) => Promise<void>
}

export interface AuthProvider {
  readonly kind: AuthProviderKind
  restoreSession: () => Promise<AuthSession | null>
  signIn: (provider: SocialProvider, testAccount: TestAccount, signal?: AbortSignal) => Promise<AuthSession>
  signInWithEmailCode?: (email: string, code: string, signal?: AbortSignal) => Promise<AuthSession>
  signOut: () => Promise<void>
  getAccessToken: (expectedUserId?: string) => Promise<string | null>
  subscribeSessionLoss?: (onLoss: () => void) => () => void
}

export class AuthProviderError extends Error {
  readonly code: 'cancelled' | 'configuration' | 'failed'

  constructor(code: 'cancelled' | 'configuration' | 'failed') {
    super(code)
    this.code = code
    this.name = 'AuthProviderError'
  }
}

export const MOCK_ACCOUNT_KEY = 'quokka:mock-account'

export interface AuthRunCoordinator {
  begin: () => number
  current: () => number
  accepts: (run: number) => boolean
  invalidate: () => void
}

export function createAuthRunCoordinator(): AuthRunCoordinator {
  let generation = 0
  return {
    begin: () => ++generation,
    current: () => generation,
    accepts: (run) => run === generation,
    invalidate: () => { generation += 1 },
  }
}

function isAuthSession(value: unknown): value is AuthSession {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<AuthSession>
  return typeof candidate.id === 'string'
    && typeof candidate.displayName === 'string'
    && (candidate.provider === 'kakao' || candidate.provider === 'naver')
}

export function createMockAuthProvider(storage: AuthStorage): AuthProvider {
  let signInGeneration = 0
  let committedSession: { generation: number; value: string } | null = null
  let reconciliation: Promise<void> = Promise.resolve()
  const reconcile = <T>(operation: () => Promise<T>) => {
    const result = reconciliation.then(operation, operation)
    reconciliation = result.then(() => undefined, () => undefined)
    return result
  }

  return {
    kind: 'mock',
    async restoreSession() {
      const raw = await storage.getItem(MOCK_ACCOUNT_KEY)
      if (!raw) return null
      try {
        const session: unknown = JSON.parse(raw)
        if (!isAuthSession(session)) {
          await storage.removeItem(MOCK_ACCOUNT_KEY)
          return null
        }
        return session
      } catch {
        await storage.removeItem(MOCK_ACCOUNT_KEY)
        return null
      }
    },
    async signIn(provider, testAccount, signal) {
      const generation = ++signInGeneration
      if (signal?.aborted) throw new AuthProviderError('cancelled')
      const suffix = testAccount === 'secondary' ? 'b' : 'a'
      const session: AuthSession = {
        id: `mock-${provider}-account-${suffix}`,
        displayName: provider === 'kakao'
          ? `카카오 테스트 사용자 ${suffix.toUpperCase()}`
          : `네이버 테스트 사용자 ${suffix.toUpperCase()}`,
        provider,
      }
      if (signal?.aborted) throw new AuthProviderError('cancelled')
      const serialized = JSON.stringify(session)
      await storage.setItem(MOCK_ACCOUNT_KEY, serialized)
      return reconcile(async () => {
        if (generation === signInGeneration && !signal?.aborted) {
          // 지연된 이전 쓰기가 뒤늦게 완료돼도 최신 세션이 최종 저장값이 되게 합니다.
          await storage.setItem(MOCK_ACCOUNT_KEY, serialized)
          // 두 번째 저장 도중 취소·로그아웃·다른 로그인으로 generation이 바뀐 경우 세션을 확정하지 않습니다.
          if (generation === signInGeneration && !signal?.aborted) {
            committedSession = { generation, value: serialized }
            return session
          }
        }

        if (committedSession && committedSession.generation > generation) {
          await storage.setItem(MOCK_ACCOUNT_KEY, committedSession.value)
        } else if (await storage.getItem(MOCK_ACCOUNT_KEY) === serialized) {
          await storage.removeItem(MOCK_ACCOUNT_KEY)
        }
        throw new AuthProviderError('cancelled')
      })
    },
    async signOut() {
      signInGeneration += 1
      committedSession = null
      await reconcile(() => storage.removeItem(MOCK_ACCOUNT_KEY))
    },
    getAccessToken: async () => null,
  }
}

/**
 * 실제 Supabase provider는 OAuth redirect/deep link와 Backend JWT 검증 계약이 확정된 뒤
 * 이 인터페이스로 주입합니다. 모바일 번들에는 service_role 또는 provider secret을 넣지 않습니다.
 */
export function createUnavailableSupabaseAuthProvider(): AuthProvider {
  const unavailable = async (): Promise<never> => { throw new AuthProviderError('configuration') }
  return {
    kind: 'supabase',
    restoreSession: async () => null,
    signIn: unavailable,
    signOut: async () => undefined,
    getAccessToken: async () => null,
  }
}
