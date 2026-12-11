import 'react-native-url-polyfill/auto.js'

import AsyncStorage from '@react-native-async-storage/async-storage'
import { createClient, type Session } from '@supabase/supabase-js'
import * as Linking from 'expo-linking'
import * as WebBrowser from 'expo-web-browser'
import { AppState, Platform } from 'react-native'

import { AuthProviderError, type AuthProvider, type AuthSession, type SocialProvider } from './provider'
import { readSupabasePublicConfiguration } from './supabaseConfiguration'
import { ensureNativePkceCrypto } from './nativePkceCrypto'
import { isPendingOAuth, isPkceAuthorizeUrl, parseOAuthCallback } from './oauthCallback'
import { isDevArchiveReviewEnabled } from '../ownerApi/archiveReviewTarget'

function toAuthSession(session: Session): AuthSession {
  const provider = session.user.app_metadata.provider
  if (provider === 'email' && isDevArchiveReviewEnabled()) {
    return { id: session.user.id, displayName: '테스트 점주', provider }
  }
  if (provider !== 'kakao') throw new AuthProviderError('failed')
  const metadata = session.user.user_metadata
  const displayName = typeof metadata.name === 'string' && metadata.name.trim()
    ? metadata.name.trim().slice(0, 100)
    : '로그인 사용자'
  return { id: session.user.id, displayName, provider }
}

export function createSupabaseAuthProvider(): AuthProvider {
  const web = Platform.OS === 'web'
  const configuration = readSupabasePublicConfiguration(web ? 'web' : 'native')
  const cryptoReady = web ? typeof globalThis.crypto?.getRandomValues === 'function' && typeof globalThis.crypto?.subtle?.digest === 'function' : ensureNativePkceCrypto()
  if (!configuration || !cryptoReady || (web && (typeof window === 'undefined' || window.location.origin !== new URL(configuration.redirectUri).origin))) {
    return {
      kind: 'supabase',
      restoreSession: async () => null,
      signIn: async () => { throw new AuthProviderError('configuration') },
      signOut: async () => undefined,
      getAccessToken: async () => null,
    }
  }
  const { url, anonKey, redirectUri } = configuration
  // Navigation can rewrite the launch URL before the session restore effect runs.
  const initialWebUrl = web ? window.location.href : null
  const pendingKey = `quokka:oauth-pending:${url}:${redirectUri}`
  const client = createClient(url, anonKey, {
    auth: {
      storage: AsyncStorage,
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: false,
      flowType: 'pkce',
    },
  })
  let active: Promise<AuthSession> | null = null
  let activeAbort: AbortController | null = null
  let signingOut = false
  let blocked = false
  let restored = false

  async function exchangeCallback(raw: string, signal?: AbortSignal): Promise<AuthSession> {
    const parsed = parseOAuthCallback(raw, redirectUri)
    const pending = await AsyncStorage.getItem(pendingKey)
    // Consume once before exchange, even if the token exchange fails or the browser repeats its callback.
    await AsyncStorage.removeItem(pendingKey)
    if (signal?.aborted || parsed.kind === 'cancelled') throw new AuthProviderError('cancelled')
    if (parsed.kind !== 'code' || !isPendingOAuth(pending, redirectUri)) throw new AuthProviderError('failed')
    const { data, error } = await client.auth.exchangeCodeForSession(parsed.code)
    if (error || !data.session) throw new AuthProviderError('failed')
    try {
      if (signal?.aborted || signingOut) throw new AuthProviderError('cancelled')
      return toAuthSession(data.session)
    } catch (error) {
      blocked = true
      await client.auth.signOut({ scope: 'local' }).catch(() => undefined)
      throw error
    }
  }

  async function prepareSignIn(signal: AbortSignal) {
    if (signal.aborted) throw new AuthProviderError('cancelled')
    // Do not accept a pre-existing session as the result of a new login.
    const before = await client.auth.getSession()
    if (before.error) throw new AuthProviderError('failed')
    if (before.data.session) {
      const { error } = await client.auth.signOut({ scope: 'local' })
      if (error) throw new AuthProviderError('failed')
    }
    if (signal.aborted) throw new AuthProviderError('cancelled')
    await AsyncStorage.removeItem(pendingKey)
  }

  async function performSignIn(provider: SocialProvider, signal: AbortSignal): Promise<AuthSession> {
    if (provider !== 'kakao') throw new AuthProviderError('configuration')
    await prepareSignIn(signal)
    const { data, error } = await client.auth.signInWithOAuth({
      provider: 'kakao', options: { redirectTo: redirectUri, skipBrowserRedirect: true },
    })
    if (signal.aborted) throw new AuthProviderError('cancelled')
    if (error || !data.url || !isPkceAuthorizeUrl(data.url, url, redirectUri)) throw new AuthProviderError('failed')
    await AsyncStorage.setItem(pendingKey, JSON.stringify({ redirect: redirectUri, startedAt: Date.now() }))
    if (signal.aborted) throw new AuthProviderError('cancelled')
    if (web) {
      // A full-page redirect has no session yet. The next app load consumes the PKCE code.
      window.location.assign(data.url)
      return new Promise<AuthSession>((_resolve, reject) => {
        const cancel = () => { clearTimeout(timer); signal.removeEventListener('abort', cancel); reject(new AuthProviderError('cancelled')) }
        const timer = setTimeout(() => { signal.removeEventListener('abort', cancel); reject(new AuthProviderError('failed')) }, 15000)
        signal.addEventListener('abort', cancel, { once: true })
        if (signal.aborted) cancel()
      })
    }
    const dismiss = () => { try { WebBrowser.dismissAuthSession() } catch { /* callback still guarded by signal */ } }
    signal.addEventListener('abort', dismiss, { once: true })
    try {
      const result = await WebBrowser.openAuthSessionAsync(data.url, redirectUri)
      if (signal.aborted || result.type === 'cancel' || result.type === 'dismiss') throw new AuthProviderError('cancelled')
      if (result.type !== 'success') throw new AuthProviderError('failed')
      return await exchangeCallback(result.url, signal)
    } finally { signal.removeEventListener('abort', dismiss) }
  }

  async function performEmailSignIn(email: string, code: string, signal: AbortSignal): Promise<AuthSession> {
    if (!web || !isDevArchiveReviewEnabled()) throw new AuthProviderError('configuration')
    if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/u.test(email) || !/^\d{6,10}$/u.test(code)) {
      throw new AuthProviderError('failed')
    }
    await prepareSignIn(signal)
    if (signal.aborted || signingOut) throw new AuthProviderError('cancelled')
    const { data, error } = await client.auth.verifyOtp({ email, token: code, type: 'email' })
    if (error || !data.session) throw new AuthProviderError('failed')
    try {
      if (signal.aborted || signingOut) throw new AuthProviderError('cancelled')
      if (data.session.user.app_metadata.provider !== 'email' || data.session.user.email?.toLowerCase() !== email.toLowerCase()) {
        throw new AuthProviderError('failed')
      }
      return toAuthSession(data.session)
    } catch (error) {
      await client.auth.signOut({ scope: 'local' }).catch(() => undefined)
      throw error
    }
  }

  async function runSignIn(operation: (signal: AbortSignal) => Promise<AuthSession>, signal?: AbortSignal) {
    if (signal?.aborted || active || signingOut) throw new AuthProviderError('cancelled')
    const controller = new AbortController()
    activeAbort = controller
    blocked = false
    const abort = () => controller.abort()
    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
    active = operation(controller.signal)
    try {
      const session = await active
      if (controller.signal.aborted || signingOut) {
        await client.auth.signOut({ scope: 'local' }).catch(() => undefined)
        throw new AuthProviderError('cancelled')
      }
      return session
    } catch (error) {
      blocked = true
      await AsyncStorage.removeItem(pendingKey).catch(() => undefined)
      throw error instanceof AuthProviderError ? error : new AuthProviderError('failed')
    } finally {
      signal?.removeEventListener('abort', abort)
      active = null
      activeAbort = null
    }
  }

  return {
    kind: 'supabase',
    async restoreSession() {
      if (blocked || signingOut || active) return null
      if (!restored) {
        restored = true
        const raw = web ? initialWebUrl : await Linking.getInitialURL()
        if (raw) {
          const parsed = parseOAuthCallback(raw, redirectUri)
          const callback = parsed.kind !== 'unrelated' && raw !== redirectUri
          if (callback) {
            const pending = await AsyncStorage.getItem(pendingKey)
            if (web && window.location.href === raw) window.history.replaceState(null, '', redirectUri)
            // A repeated launch URL after successful exchange must not exchange the code again.
            if (isPendingOAuth(pending, redirectUri)) {
              try { return await exchangeCallback(raw) }
              catch (error) { if (error instanceof AuthProviderError && error.code === 'cancelled') return null; throw error }
            }
            await AsyncStorage.removeItem(pendingKey)
            if (web) throw new AuthProviderError('failed')
          }
        }
      }
      const { data, error } = await client.auth.getSession()
      if (blocked || signingOut || active) return null
      if (error) throw new AuthProviderError('failed')
      return data.session ? toAuthSession(data.session) : null
    },
    signIn: (provider, _testAccount, signal) => runSignIn(inner => performSignIn(provider, inner), signal),
    signInWithEmailCode: (email, code, signal) => runSignIn(inner => performEmailSignIn(email, code, inner), signal),
    async signOut() {
      if (signingOut) return
      signingOut = true
      blocked = true
      activeAbort?.abort()
      try {
        await active?.catch(() => undefined)
        await AsyncStorage.removeItem(pendingKey)
        const { error } = await client.auth.signOut({ scope: 'local' })
        if (error) throw new AuthProviderError('failed')
      } finally { signingOut = false }
    },
    async getAccessToken(expectedUserId) {
      if (blocked || signingOut || active) return null
      const { data, error } = await client.auth.getSession()
      if (blocked || signingOut || active || error || !data.session || !expectedUserId || data.session.user.id !== expectedUserId) return null
      return data.session.access_token
    },
    subscribeSessionLoss(onLoss) {
      const { data } = client.auth.onAuthStateChange((event) => {
        // Never call another SDK method inside this callback (SDK lock).
        if (event === 'SIGNED_OUT' && !active && !signingOut) onLoss()
      })
      const update = (state: string | null) => {
        if (!web) { if (state === 'active') client.auth.startAutoRefresh(); else client.auth.stopAutoRefresh() }
      }
      if (!web) update(AppState.currentState ?? null)
      const listener = web ? null : AppState.addEventListener('change', update)
      return () => { data.subscription.unsubscribe(); listener?.remove(); if (!web) client.auth.stopAutoRefresh() }
    },
  }
}
