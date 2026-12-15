import assert from 'node:assert/strict'
import { ApiClientError } from '../src/api/client.ts'
import { loadOwnerResultImageSources, ownerResultImageSource, parseOwnerAdResult } from '../src/api/ownerAdResults.ts'

const storeId = '11111111-1111-4111-8111-111111111111'
const jobId = '22222222-2222-4222-8222-222222222222'
const path = `/owner/stores/${storeId}/ad-jobs/${jobId}/result`
const base = 'https://gateway.example.invalid'
const token = 'synthetic-access-token'
const names = ['sns_final', 'app_thumbnail', 'landing_image']
const mime = { sns_final: 'image/png', app_thumbnail: 'image/jpeg', landing_image: 'image/png' }
const response = { item: {
  store_id: storeId, job_id: jobId, state: 'stored', stage: 'post', admission_state: 'accepted',
  admission_version: 1, current_revision: 2, confirmed_revision: 2, channels: [],
  confirmed_result: { revision: 2, instagram_caption: '긴 문구', short_post: '짧은 문구',
    landing_intro: '랜딩 문구', hashtags: ['#트럭세권'],
    assets: Object.fromEntries(names.map(name => [name, { uri: `${path}/assets/${name}`, content_type: mime[name] }])),
  },
} }
const result = parseOwnerAdResult(response, storeId, jobId)
const oldBase = process.env.EXPO_PUBLIC_API_BASE_URL
const oldFetch = globalThis.fetch
const oldCreate = URL.createObjectURL
const oldRevoke = URL.revokeObjectURL
const active = new Set()
const calls = []
let failingStatus = 0
let failingMime = false
try {
  process.env.EXPO_PUBLIC_API_BASE_URL = base
  URL.createObjectURL = blob => { const url = oldCreate(blob); active.add(url); return url }
  URL.revokeObjectURL = url => { assert.equal(active.delete(url), true); oldRevoke(url) }
  globalThis.fetch = async (url, init) => {
    const parsed = new URL(url)
    calls.push({ url: parsed, init })
    assert.equal(parsed.origin, base)
    assert.equal(parsed.search, '')
    assert.equal(init.method, 'GET')
    assert.equal(init.redirect, 'error')
    assert.equal(init.headers.Authorization, `Bearer ${token}`)
    const name = parsed.pathname.split('/').at(-1)
    assert.equal(parsed.pathname, `${path}/assets/${name}`)
    assert.ok(names.includes(name))
    if (failingStatus && name === 'app_thumbnail') return new Response(null, { status: failingStatus })
    return new Response(new Uint8Array([1, 2, 3]), { status: 200,
      headers: { 'Content-Type': failingMime && name === 'app_thumbnail' ? 'text/html' : mime[name] } })
  }

  const firstController = new AbortController()
  const first = await loadOwnerResultImageSources(result, token, firstController.signal, 'web')
  assert.deepEqual(calls.map(call => call.url.pathname), names.map(name => `${path}/assets/${name}`))
  assert.equal(active.size, 3)
  for (const name of names) {
    assert.match(first.sources[name].uri, /^blob:/u)
    assert.equal(first.sources[name].headers, undefined)
  }
  assert.ok(calls.every(call => !call.url.href.includes(token)))
  first.dispose()
  assert.equal(active.size, 0)

  const replacedController = new AbortController()
  await loadOwnerResultImageSources(result, token, replacedController.signal, 'web')
  assert.equal(active.size, 3)
  replacedController.abort() // screen exit, account switch, or result replacement
  assert.equal(active.size, 0)

  for (const status of [401, 403, 404]) {
    failingStatus = status
    const controller = new AbortController()
    await assert.rejects(loadOwnerResultImageSources(result, token, controller.signal, 'web'),
      error => error instanceof ApiClientError && error.status === status)
    assert.equal(active.size, 0, `prior image must be revoked after ${status}`)
  }
  failingStatus = 0
  failingMime = true
  await assert.rejects(loadOwnerResultImageSources(result, token, new AbortController().signal, 'web'),
    error => error instanceof ApiClientError && error.kind === 'invalid-response')
  assert.equal(active.size, 0)
  failingMime = false

  let releaseLateResponse
  globalThis.fetch = async (_url, init) => {
    await new Promise(resolve => { releaseLateResponse = resolve })
    assert.equal(init.signal.aborted, true)
    return new Response(new Uint8Array([1]), { status: 200, headers: { 'Content-Type': 'image/png' } })
  }
  const lateController = new AbortController()
  const lateLoad = loadOwnerResultImageSources(result, token, lateController.signal, 'web')
  await new Promise(resolve => setImmediate(resolve))
  lateController.abort() // a fetch implementation can still return after abort; it must not create an object URL
  releaseLateResponse()
  await assert.rejects(lateLoad, error => error?.name === 'AbortError')
  assert.equal(active.size, 0)

  const beforeNative = calls.length
  const native = await loadOwnerResultImageSources(result, token, new AbortController().signal, 'native')
  assert.equal(calls.length, beforeNative)
  assert.equal(native.sources.app_thumbnail.uri, `${base}${path}/assets/app_thumbnail`)
  assert.equal(native.sources.app_thumbnail.headers.Authorization, `Bearer ${token}`)
  native.dispose()
  assert.throws(() => ownerResultImageSource({ uri: '/owner/stores/../ad-jobs/x/result/assets/sns_final', contentType: 'image/png' }, token), { kind: 'configuration' })

  const badResponse = structuredClone(response)
  badResponse.item.confirmed_result.assets.sns_final.uri = 'https://external.example.invalid/image.png'
  assert.throws(() => parseOwnerAdResult(badResponse, storeId, jobId), { kind: 'invalid-response' })
  console.log('owner result images: web Bearer GET x3, MIME/status, revoke/abort, denial, native headers, origin guard passed')
} finally {
  globalThis.fetch = oldFetch
  URL.createObjectURL = oldCreate
  URL.revokeObjectURL = oldRevoke
  if (oldBase === undefined) delete process.env.EXPO_PUBLIC_API_BASE_URL
  else process.env.EXPO_PUBLIC_API_BASE_URL = oldBase
  for (const url of active) oldRevoke(url)
}
