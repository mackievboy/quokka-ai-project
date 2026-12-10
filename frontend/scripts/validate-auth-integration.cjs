const assert = require('node:assert/strict')

const { createMockAuthProvider } = require('../src/features/auth/provider.ts')
const { parseOAuthCallback, isPendingOAuth, isPkceAuthorizeUrl, NATIVE_CALLBACK } = require('../src/features/auth/oauthCallback.ts')
const { readSupabasePublicConfiguration } = require('../src/features/auth/supabaseConfiguration.ts')

async function main() {
  const previous = {
    url: process.env.EXPO_PUBLIC_SUPABASE_URL,
    key: process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY,
    redirect: process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI,
    native: process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI,
  }
  try {
    delete process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI
    delete process.env.EXPO_PUBLIC_SUPABASE_URL
    delete process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY
    delete process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI
    assert.equal(readSupabasePublicConfiguration(), null)
    process.env.EXPO_PUBLIC_SUPABASE_URL = 'http://unsafe.example.test'
    process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY = 'sb_publishable_test_fixture'
    process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI = 'https://app.example.test/auth/callback'
    assert.equal(readSupabasePublicConfiguration(), null)
    process.env.EXPO_PUBLIC_SUPABASE_URL = 'https://PROJECT.SUPABASE.CO:443/'
    process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY = 'sb_secret_test_fixture'
    assert.equal(readSupabasePublicConfiguration(), null)
    process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY = 'sb_publishable_test_fixture'
    assert.deepEqual(readSupabasePublicConfiguration(), {
      url: 'https://project.supabase.co',
      anonKey: 'sb_publishable_test_fixture',
      redirectUri: 'https://app.example.test/auth/callback',
    })
    assert.equal(readSupabasePublicConfiguration('native'), null)
    process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI = 'other://auth/callback'
    assert.equal(readSupabasePublicConfiguration('native'), null)
    process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI = NATIVE_CALLBACK
    assert.equal(readSupabasePublicConfiguration('native').redirectUri, NATIVE_CALLBACK)
  } finally {
    for (const [name, value] of [['EXPO_PUBLIC_SUPABASE_URL', previous.url], ['EXPO_PUBLIC_SUPABASE_ANON_KEY', previous.key], ['EXPO_PUBLIC_AUTH_REDIRECT_URI', previous.redirect], ['EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI', previous.native]]) {
      if (value === undefined) delete process.env[name]
      else process.env[name] = value
    }
  }

  const redirect = NATIVE_CALLBACK
  assert.deepEqual(parseOAuthCallback(`${redirect}?code=fixture-code`, redirect), { kind: 'code', code: 'fixture-code' })
  for (const invalid of [
    '?code=a&code=b', '?code=a&access_token=secret', '#access_token=secret', '?code=a&error=access_denied', '?code=', '?code=%0A', '?unexpected=1',
  ]) assert.equal(parseOAuthCallback(redirect + invalid, redirect).kind, 'invalid')
  assert.equal(parseOAuthCallback(`${redirect}?error=access_denied`, redirect).kind, 'cancelled')
  assert.equal(parseOAuthCallback('quokkafoodtruck://auth/callback-evil?code=a', redirect).kind, 'unrelated')
  assert.equal(parseOAuthCallback('https://evil.example.test/auth/callback?code=a', redirect).kind, 'unrelated')
  const now = 1000000
  const marker = JSON.stringify({ redirect, startedAt: now - 1000 })
  assert.equal(isPendingOAuth(marker, redirect, now), true)
  assert.equal(isPendingOAuth(marker, 'other://auth/callback', now), false)
  assert.equal(isPendingOAuth(marker, redirect, now + 600001), false)
  assert.equal(isPendingOAuth(null, redirect, now), false)
  const authorize = new URL('https://project.supabase.co/auth/v1/authorize')
  authorize.search = new URLSearchParams({ provider: 'kakao', redirect_to: redirect, code_challenge: 'A'.repeat(43), code_challenge_method: 's256' }).toString()
  assert.equal(isPkceAuthorizeUrl(authorize.href, 'https://project.supabase.co', redirect), true)
  assert.equal(isPkceAuthorizeUrl(authorize.href, 'https://other.supabase.co', redirect), false)
  authorize.searchParams.set('code_challenge_method', 'plain')
  assert.equal(isPkceAuthorizeUrl(authorize.href, 'https://project.supabase.co', redirect), false)

  const values = new Map()
  const mock = createMockAuthProvider({
    getItem: async (key) => values.get(key) ?? null,
    setItem: async (key, value) => { values.set(key, value) },
    removeItem: async (key) => { values.delete(key) },
  })
  await mock.signIn('kakao', 'primary')
  assert.equal(await mock.getAccessToken(), null)
  assert.equal((await mock.restoreSession()).id, 'mock-kakao-account-a')
  console.log('auth integration validation: passed')
}

main().catch((error) => { console.error(error); process.exitCode = 1 })
