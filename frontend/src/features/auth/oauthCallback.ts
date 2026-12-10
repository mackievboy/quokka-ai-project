// Pure boundary: neither provider URLs nor callback codes are logged or persisted here.
export const NATIVE_CALLBACK = 'quokkafoodtruck://auth/callback'
export const OAUTH_PENDING_MS = 10 * 60 * 1000
export type OAuthCallback = { kind: 'code'; code: string } | { kind: 'cancelled' | 'invalid' | 'unrelated' }

export function parseOAuthCallback(raw: string, redirect: string): OAuthCallback {
  if (raw !== redirect && !raw.startsWith(`${redirect}?`) && !raw.startsWith(`${redirect}#`)) return { kind: 'unrelated' }
  if (raw.length > 8192 || /[\u0000-\u0020\u007f\\]/u.test(raw)) return { kind: 'invalid' }
  try {
    const url = new URL(raw)
    if (url.hash || url.username || url.password) return { kind: 'invalid' }
    const params = url.searchParams
    const allowed = ['code', 'error', 'error_code', 'error_description']
    let invalid = false
    params.forEach((_value, key) => {
      if (!allowed.includes(key) || params.getAll(key).length !== 1) invalid = true
    })
    if (invalid) return { kind: 'invalid' }
    const code = params.get('code')
    if (params.has('error') || params.has('error_code') || params.has('error_description')) {
      if (code !== null) return { kind: 'invalid' }
      return { kind: params.get('error') === 'access_denied' ? 'cancelled' : 'invalid' }
    }
    if (code && code.length <= 2048 && !/[\u0000-\u0020\u007f]/u.test(code)) return { kind: 'code', code }
    return { kind: 'invalid' }
  } catch { return { kind: 'invalid' } }
}

export function isPkceAuthorizeUrl(raw: string, projectUrl: string, redirect: string): boolean {
  try {
    const url = new URL(raw)
    const project = new URL(projectUrl)
    const p = url.searchParams
    const exactly = (key: string, value: string) => p.getAll(key).length === 1 && p.get(key) === value
    return url.protocol === 'https:' && url.origin === project.origin && url.pathname === '/auth/v1/authorize'
      && !url.username && !url.password && !url.hash
      && exactly('provider', 'kakao') && exactly('redirect_to', redirect)
      && p.getAll('code_challenge_method').length === 1 && p.get('code_challenge_method')?.toLowerCase() === 's256'
      && p.getAll('code_challenge').length === 1 && /^[A-Za-z0-9_-]{43}$/u.test(p.get('code_challenge') ?? '')
  } catch { return false }
}

export function isPendingOAuth(raw: string | null, redirect: string, now = Date.now()): boolean {
  if (!raw) return false
  try {
    const value = JSON.parse(raw) as { redirect?: unknown; startedAt?: unknown }
    return value.redirect === redirect && typeof value.startedAt === 'number' && Number.isFinite(value.startedAt)
      && value.startedAt <= now && now - value.startedAt <= OAUTH_PENDING_MS
  } catch { return false }
}
