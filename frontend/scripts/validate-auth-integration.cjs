const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { dirname, resolve } = require('node:path')
const { runInThisContext } = require('node:vm')
const ts = require('typescript')

const { createMockAuthProvider } = require('../src/features/auth/provider.ts')
const { parseOAuthCallback, isPendingOAuth, isPkceAuthorizeUrl, NATIVE_CALLBACK } = require('../src/features/auth/oauthCallback.ts')
const { readSupabasePublicConfiguration } = require('../src/features/auth/supabaseConfiguration.ts')
const { DEV_FRONTEND_ORIGIN } = require('../src/features/ownerApi/archiveReviewTarget.ts')

async function validateSupabaseSessions() {
  const project = 'https://project.supabase.co'
  const redirect = `${DEV_FRONTEND_ORIGIN}/auth/callback`
  process.env.EXPO_PUBLIC_AUTH_MODE = 'supabase'
  process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = '1'
  process.env.EXPO_PUBLIC_SUPABASE_URL = project
  process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY = 'sb_publishable_test_fixture'
  process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI = redirect
  process.env.EXPO_PUBLIC_AUTH_NATIVE_REDIRECT_URI = NATIVE_CALLBACK

  const values = new Map()
  const storage = {
    getItem: async key => values.get(key) ?? null,
    setItem: async (key, value) => { values.set(key, value) },
    removeItem: async key => { values.delete(key) },
  }
  const email = 'owner@example.test'
  const emailSession = { user: { id: 'email-owner', email, app_metadata: { provider: 'email' } }, access_token: 'email-fixture-token' }
  const kakaoSession = { user: { id: 'kakao-owner', app_metadata: { provider: 'kakao' }, user_metadata: {} }, access_token: 'kakao-fixture-token' }
  let session = null
  let verifyCalls = 0
  let exchanges = 0
  let nativeReturn = NATIVE_CALLBACK
  let verify = async () => emailSession
  const auth = {
    getSession: async () => ({ data: { session }, error: null }),
    verifyOtp: async input => {
      verifyCalls += 1
      assert.deepEqual(input, { email, token: '123456', type: 'email' })
      const result = await verify()
      if (!result.user) return { data: { session: null }, error: result }
      session = result
      return { data: { session }, error: null }
    },
    signOut: async options => {
      assert.deepEqual(options, { scope: 'local' })
      session = null
      return { error: null }
    },
    signInWithOAuth: async ({ provider, options }) => {
      assert.equal(provider, 'kakao')
      assert.equal(options.skipBrowserRedirect, true)
      const query = new URLSearchParams({ provider, redirect_to: options.redirectTo, code_challenge: 'A'.repeat(43), code_challenge_method: 's256' })
      return { data: { url: `${project}/auth/v1/authorize?${query}` }, error: null }
    },
    exchangeCodeForSession: async code => {
      assert.equal(code, 'fixture-code')
      exchanges += 1
      session = kakaoSession
      return { data: { session }, error: null }
    },
  }
  const platform = { OS: 'web' }
  const stubs = {
    'react-native-url-polyfill/auto.js': {},
    'react-native': { Platform: platform },
    'expo-linking': { getInitialURL: async () => null },
    'expo-web-browser': { openAuthSessionAsync: async () => ({ type: 'success', url: nativeReturn }) },
    '@react-native-async-storage/async-storage': { __esModule: true, default: storage },
    '@supabase/supabase-js': { createClient: (_url, _key, options) => {
      assert.equal(options.auth.flowType, 'pkce')
      return { auth }
    } },
    './nativePkceCrypto': { ensureNativePkceCrypto: () => true },
  }
  const filename = resolve(__dirname, '../src/features/auth/supabaseProvider.ts')
  const compiled = ts.transpileModule(readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exports = {}
  runInThisContext(`(function(require, exports) {${compiled}\n})`, { filename })(specifier => {
    if (Object.hasOwn(stubs, specifier)) return stubs[specifier]
    return require(resolve(dirname(filename), `${specifier}.ts`))
  }, exports)
  const createProvider = exports.createSupabaseAuthProvider
  const setLocation = href => {
    globalThis.window = { location: new URL(href), history: { replaceState: (_data, _title, next) => setLocation(next) } }
  }
  setLocation(`${DEV_FRONTEND_ORIGIN}/dev/owner/archive-review`)
  const provider = createProvider()
  const signIn = (on = provider, signal) => on.signInWithEmailCode(email, '123456', signal)
  for (const code of ['otp_expired', 'invalid_otp']) {
    verify = async () => ({ code })
    await assert.rejects(signIn(), { code: 'failed' })
    assert.equal(await provider.restoreSession(), null)
    assert.equal(await provider.getAccessToken(emailSession.user.id), null)
  }

  const enteredVerify = Promise.withResolvers()
  const finishVerify = Promise.withResolvers()
  verify = () => { enteredVerify.resolve(); return finishVerify.promise }
  const cancellation = new AbortController()
  const pending = signIn(provider, cancellation.signal)
  await enteredVerify.promise
  cancellation.abort()
  session = emailSession // The SDK can persist a successful response before resolving verifyOtp.
  assert.equal(await provider.restoreSession(), null)
  assert.equal(await provider.getAccessToken(emailSession.user.id), null)
  finishVerify.resolve(emailSession)
  await assert.rejects(pending, { code: 'cancelled' })
  assert.equal(await createProvider().restoreSession(), null)

  verify = async () => emailSession
  assert.equal((await signIn()).provider, 'email')
  const refreshed = createProvider()
  assert.equal((await refreshed.restoreSession()).id, emailSession.user.id)
  assert.equal(await refreshed.getAccessToken(emailSession.user.id), emailSession.access_token)
  assert.equal(await refreshed.getAccessToken(kakaoSession.user.id), null)
  await refreshed.signOut()
  assert.equal(await createProvider().restoreSession(), null)

  const previousVerifyCalls = verifyCalls
  process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = '0'
  await assert.rejects(signIn(createProvider()), { code: 'configuration' })
  process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = '1'
  setLocation('https://other.example.test/')
  assert.equal(createProvider().signInWithEmailCode, undefined)
  platform.OS = 'android'
  await assert.rejects(signIn(createProvider()), { code: 'configuration' })
  assert.equal(verifyCalls, previousVerifyCalls)
  nativeReturn = `${NATIVE_CALLBACK}?code=fixture-code`
  assert.equal((await createProvider().signIn('kakao', 'primary')).provider, 'kakao')
  assert.equal(exchanges, 1)

  platform.OS = 'web'
  await storage.setItem(`quokka:oauth-pending:${project}:${redirect}`, JSON.stringify({ redirect, startedAt: Date.now() }))
  setLocation(`${redirect}?code=fixture-code`)
  const webReturn = createProvider()
  setLocation(`${DEV_FRONTEND_ORIGIN}/SessionBootstrap`)
  assert.equal((await webReturn.restoreSession()).provider, 'kakao')
  assert.equal((await webReturn.restoreSession()).provider, 'kakao')
  assert.equal(exchanges, 2)
  assert.equal(window.location.pathname, '/SessionBootstrap')
}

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

  // PR #42 review 6327110835 regression: cancelling during second setItem must NOT persist session across restart.
  {
    const delayedValues = new Map()
    let writeCount = 0
    const enteredSecondWrite = Promise.withResolvers()
    const finishSecondWrite = Promise.withResolvers()
    const delayedStorage = {
      getItem: async (key) => delayedValues.get(key) ?? null,
      setItem: async (key, value) => {
        writeCount += 1
        if (writeCount === 2) {
          enteredSecondWrite.resolve()
          await finishSecondWrite.promise
        }
        delayedValues.set(key, value)
      },
      removeItem: async (key) => { delayedValues.delete(key) },
    }
    const provider = createMockAuthProvider(delayedStorage)
    const cancelController = new AbortController()
    const pending = provider.signIn('kakao', 'primary', cancelController.signal)
    await enteredSecondWrite.promise
    cancelController.abort()
    finishSecondWrite.resolve()
    await assert.rejects(pending, { code: 'cancelled' })
    // Simulate full app restart with a fresh provider instance backed by the same storage.
    assert.equal(await createMockAuthProvider(delayedStorage).restoreSession(), null)
  }

  // PR #42 race protection: cancelling account A during second setItem must NOT wipe subsequent account B's session.
  {
    const raceValues = new Map()
    let aWrites = 0
    const enteredSecondA = Promise.withResolvers()
    const finishSecondA = Promise.withResolvers()
    const raceStorage = {
      getItem: async (key) => raceValues.get(key) ?? null,
      setItem: async (key, value) => {
        if (value.includes('mock-kakao-account-a')) {
          aWrites += 1
          if (aWrites === 2) {
            enteredSecondA.resolve()
            await finishSecondA.promise
          }
        }
        raceValues.set(key, value)
      },
      removeItem: async (key) => { raceValues.delete(key) },
    }
    const provider = createMockAuthProvider(raceStorage)
    const cancelA = new AbortController()
    const pendingA = provider.signIn('kakao', 'primary', cancelA.signal)
    await enteredSecondA.promise
    cancelA.abort()
    const pendingB = provider.signIn('kakao', 'secondary')
    finishSecondA.resolve()
    await assert.rejects(pendingA, { code: 'cancelled' })
    const sessionB = await pendingB
    assert.equal(sessionB.id, 'mock-kakao-account-b')
    assert.equal((await createMockAuthProvider(raceStorage).restoreSession())?.id, 'mock-kakao-account-b')
  }

  await validateSupabaseSessions()
  console.log('auth integration validation: OTP failures, cancellation, reload, logout and Kakao PKCE passed')
}

main().catch((error) => { console.error(error); process.exitCode = 1 })
