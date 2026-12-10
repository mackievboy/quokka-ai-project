const assert = require('node:assert/strict')

const { createMockAuthProvider } = require('../src/features/auth/provider.ts')
const { readSupabasePublicConfiguration } = require('../src/features/auth/supabaseConfiguration.ts')

async function main() {
  const previous = {
    url: process.env.EXPO_PUBLIC_SUPABASE_URL,
    key: process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY,
    redirect: process.env.EXPO_PUBLIC_AUTH_REDIRECT_URI,
  }
  try {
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
  } finally {
    for (const [name, value] of [['EXPO_PUBLIC_SUPABASE_URL', previous.url], ['EXPO_PUBLIC_SUPABASE_ANON_KEY', previous.key], ['EXPO_PUBLIC_AUTH_REDIRECT_URI', previous.redirect]]) {
      if (value === undefined) delete process.env[name]
      else process.env[name] = value
    }
  }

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
