import { NATIVE_CALLBACK } from './oauthCallback.ts'

export interface SupabasePublicConfiguration {
  url: string
  anonKey: string
  redirectUri: string
}

function readHttpsUrl(raw: string | undefined, preservePath = false) {
  if (!raw || raw !== raw.trim() || /[\u0000-\u0020\u007F\\]/u.test(raw)) return null
  try {
    const url = new URL(raw)
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) return null
    return preservePath ? url.toString() : url.toString().replace(/\/$/, '')
  } catch {
    return null
  }
}

function isPublicKey(key: string) {
  if (/^sb_publishable_[A-Za-z0-9_-]+$/u.test(key)) return true
  // Legacy anon keys are JWTs. Reject service-role or unknown keys; this does not authenticate the key.
  try {
    const pieces = key.split('.')
    if (pieces.length !== 3 || pieces.some(part => !/^[A-Za-z0-9_-]+$/u.test(part))) return false
    const base64 = (pieces[1] ?? '').replace(/-/gu, '+').replace(/_/gu, '/')
    return JSON.parse(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '='))).role === 'anon'
  } catch { return false }
}

export function readSupabasePublicConfiguration(platform: 'web' | 'native' = 'web'): SupabasePublicConfiguration | null {
  const url = readHttpsUrl(process.env.EXPO_PUBLIC_SUPABASE_URL)
  const nativeRedirect = process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI
  const redirectUri = platform === 'native'
    ? (nativeRedirect === NATIVE_CALLBACK ? nativeRedirect : null)
    : readHttpsUrl(process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI, true)
  const anonKey = process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY?.trim()
  if (!url || new URL(url).pathname !== '/' || !redirectUri || !anonKey || !isPublicKey(anonKey) || anonKey.length > 4096 || /[\u0000-\u001F\u007F]/u.test(anonKey)) return null
  return { url, anonKey, redirectUri }
}
