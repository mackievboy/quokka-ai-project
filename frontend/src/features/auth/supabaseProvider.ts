import 'react-native-url-polyfill/auto.js'

import AsyncStorage from '@react-native-async-storage/async-storage'
import { createClient, type Session } from '@supabase/supabase-js'

import { AuthProviderError, type AuthProvider, type AuthSession, type SocialProvider } from './provider'
import { readSupabasePublicConfiguration } from './supabaseConfiguration'

function socialProvider(session: Session): SocialProvider {
  return session.user.app_metadata.provider === 'naver' ? 'naver' : 'kakao'
}

function toAuthSession(session: Session): AuthSession {
  const metadata = session.user.user_metadata
  const displayName = typeof metadata.name === 'string' && metadata.name.trim()
    ? metadata.name.trim().slice(0, 100)
    : '로그인 사용자'
  return { id: session.user.id, displayName, provider: socialProvider(session) }
}

export function createSupabaseAuthProvider(): AuthProvider {
  const configuration = readSupabasePublicConfiguration()
  if (!configuration) {
    return {
      kind: 'supabase',
      restoreSession: async () => null,
      signIn: async () => { throw new AuthProviderError('configuration') },
      signOut: async () => undefined,
      getAccessToken: async () => null,
    }
  }

  const client = createClient(configuration.url, configuration.anonKey, {
    auth: {
      storage: AsyncStorage,
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: typeof document !== 'undefined',
    },
  })

  return {
    kind: 'supabase',
    async restoreSession() {
      const { data, error } = await client.auth.getSession()
      if (error) throw new AuthProviderError('failed')
      return data.session ? toAuthSession(data.session) : null
    },
    async signIn(provider, _testAccount, signal) {
      if (signal?.aborted) throw new AuthProviderError('cancelled')
      if (typeof document === 'undefined') throw new AuthProviderError('configuration')
      if (provider !== 'kakao') throw new AuthProviderError('configuration')
      const web = typeof document !== 'undefined'
      const { data, error } = await client.auth.signInWithOAuth({
        provider: 'kakao',
        options: { redirectTo: configuration.redirectUri, skipBrowserRedirect: !web },
      })
      if (signal?.aborted) throw new AuthProviderError('cancelled')
      if (error || (!web && data.url)) {
        // Native OAuth callback 처리는 Redirect URI/Development Build 계약 확정 후 연결합니다.
        throw new AuthProviderError(error ? 'failed' : 'configuration')
      }
      const { data: restored, error: restoreError } = await client.auth.getSession()
      if (restoreError || !restored.session) throw new AuthProviderError('failed')
      return toAuthSession(restored.session)
    },
    async signOut() {
      const { error } = await client.auth.signOut()
      if (error) throw new AuthProviderError('failed')
    },
    async getAccessToken(expectedUserId) {
      const { data, error } = await client.auth.getSession()
      if (error || !data.session || !expectedUserId || data.session.user.id !== expectedUserId) return null
      return data.session.access_token
    },
  }
}
