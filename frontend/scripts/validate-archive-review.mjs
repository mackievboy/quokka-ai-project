import assert from 'node:assert/strict'
import worker from '../deploy/owner-review-worker.ts'
import { archiveReviewFailure, createArchiveReviewRequest, getArchiveImage, getArchiveReview, parseArchiveReview } from '../src/api/ownerArchiveReview.ts'
import { DEV_FRONTEND_ORIGIN, REVIEW_API_PREFIX, REVIEW_IMAGE_NAMES, REVIEW_IMAGES, REVIEW_JOB_ID,
  REVIEW_RESULT_PATH, REVIEW_STORE_ID, isDevArchiveReviewEnabled } from '../src/features/ownerApi/archiveReviewTarget.ts'

const token = 'synthetic.test.session'
const reviewPath = REVIEW_API_PREFIX + REVIEW_RESULT_PATH
const env = { ASSETS: { fetch: async () => new Response('app shell') } }
const review = {
  item: { store_id: REVIEW_STORE_ID, job_id: REVIEW_JOB_ID, mode: 'archive', fixture_id: 'x024-bindae-pair',
    state: 'stored', publish_eligible: false, confirmed_revision: 1,
    confirmed_result: { revision: 1, instagram_caption: '검토용 문구', landing_intro: '랜딩 소개', hashtags: ['#검토'],
      assets: Object.fromEntries(REVIEW_IMAGE_NAMES.map(name => [name, {
        uri: `${REVIEW_RESULT_PATH}/assets/${name}`, content_type: REVIEW_IMAGES[name].contentType,
      }])) } },
}

const changed = structuredClone(review)
changed.item.confirmed_result.assets.sns_final.uri = 'https://example.invalid/external.png'
assert.throws(() => parseArchiveReview(changed), { kind: 'invalid-response' })
assert.equal(parseArchiveReview({ item: { store_id: REVIEW_STORE_ID, job_id: REVIEW_JOB_ID, confirmed_result: null } }), null)

const send = (path, init) => worker.fetch(new Request(`${DEV_FRONTEND_ORIGIN}${path}`, init), env)
assert.equal(await (await send('/')).text(), 'app shell')
assert.equal((await send(reviewPath)).status, 401)
assert.equal((await send(reviewPath, { method: 'POST' })).status, 405)
assert.equal((await send(`${reviewPath}?scope=other`)).status, 404)
assert.equal((await send(`${reviewPath}/assets/unapproved`)).status, 404)
assert.equal((await worker.fetch(new Request(`https://example.invalid${reviewPath}`), env)).status, 404)

process.env.EXPO_PUBLIC_AUTH_MODE = 'supabase'
process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = '1'
const { signal } = new AbortController()
let fetchCalls = 0
globalThis.fetch = () => { fetchCalls += 1; throw new Error('Blocked requests must not fetch') }
for (const [origin, flag, product] of [
  ['https://example.invalid', '1', 'Gecko'],
  [DEV_FRONTEND_ORIGIN, '0', 'Gecko'],
  [DEV_FRONTEND_ORIGIN, '1', 'ReactNative'],
  [undefined, '1', 'ReactNative'],
]) {
  globalThis.window = { location: { origin } }
  process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = flag
  Object.defineProperty(globalThis.navigator, 'product', { value: product, configurable: true })
  assert.equal(isDevArchiveReviewEnabled(), false)
  await assert.rejects(getArchiveReview(token, signal), { kind: 'configuration' })
  await assert.rejects(getArchiveImage('sns_final', token, signal), { kind: 'configuration' })
}
delete globalThis.navigator.product
globalThis.window.location.origin = DEV_FRONTEND_ORIGIN
assert.equal(isDevArchiveReviewEnabled(), true)
await assert.rejects(getArchiveImage('unapproved', token, signal), { kind: 'configuration' })
assert.equal(fetchCalls, 0)

let resultAttempts = 0
let nextResponse
let failAsset
let holdAsset
const paths = []
const otherToken = 'other.valid.session'
globalThis.fetch = async (target, options) => {
  const url = new URL(target)
  if (url.origin === DEV_FRONTEND_ORIGIN) return worker.fetch(new Request(url, options), env)
  assert.equal(url.origin, 'https://unpledged-preschool-twenty.ngrok-free.dev')
  assert.equal(options.method, 'GET')
  assert.equal(options.redirect, 'manual')
  assert.ok([`Bearer ${token}`, `Bearer ${otherToken}`].includes(options.headers.Authorization))
  paths.push(url.pathname)
  if (options.headers.Authorization === `Bearer ${otherToken}`) {
    return Response.json({ error: { code: 'JOB_NOT_FOUND', fields: [] } }, { status: 404 })
  }
  if (nextResponse) {
    const response = nextResponse
    nextResponse = undefined
    return response
  }
  if (url.pathname === REVIEW_RESULT_PATH) {
    resultAttempts += 1
    return resultAttempts === 1 ? Response.json({ error: { code: 'SERVICE_UNAVAILABLE', fields: [] } }, { status: 503 }) : Response.json(review)
  }
  const asset = url.pathname.split('/').at(-1)
  const image = REVIEW_IMAGES[asset]
  assert.ok(image)
  if (asset === failAsset) {
    failAsset = undefined
    return Response.json({}, { status: 503 })
  }
  if (holdAsset?.name === asset) await holdAsset.wait()
  return new Response(new Uint8Array(image.byteLength), { headers: { 'Content-Type': image.contentType } })
}

await assert.rejects(getArchiveReview(token, signal), error => error.status === 503 && archiveReviewFailure(error) === 'unavailable')
assert.equal(resultAttempts, 1)
assert.equal((await getArchiveReview(token, signal)).caption, '검토용 문구')
assert.equal(resultAttempts, 2)
for (const name of REVIEW_IMAGE_NAMES) assert.equal((await getArchiveImage(name, token, signal)).size, REVIEW_IMAGES[name].byteLength)
await assert.rejects(getArchiveReview(otherToken, signal), error => error.status === 404 && archiveReviewFailure(error) === 'missing')
for (const name of REVIEW_IMAGE_NAMES) await assert.rejects(getArchiveImage(name, otherToken, signal), { status: 404 })

const originalCreate = URL.createObjectURL
const originalRevoke = URL.revokeObjectURL
const activeUrls = new Set()
URL.createObjectURL = blob => {
  const url = originalCreate(blob)
  activeUrls.add(url)
  return url
}
URL.revokeObjectURL = url => {
  assert.ok(activeUrls.delete(url), `Blob URL was already revoked: ${url}`)
  originalRevoke(url)
}
try {
  const successPaths = [REVIEW_RESULT_PATH, ...REVIEW_IMAGE_NAMES.map(name => `${REVIEW_RESULT_PATH}/assets/${name}`)]
  for (const name of ['app_thumbnail', 'landing_image']) {
    const start = paths.length
    failAsset = name
    const failed = createArchiveReviewRequest()
    await assert.rejects(failed.load(token), error => error.status === 503 && archiveReviewFailure(error) === 'unavailable')
    assert.equal(activeUrls.size, 0)
    assert.deepEqual(paths.slice(start), successPaths.slice(0, successPaths.indexOf(`${REVIEW_RESULT_PATH}/assets/${name}`) + 1))

    const retry = createArchiveReviewRequest()
    const ready = await retry.load(token)
    assert.equal(ready.review.caption, '검토용 문구')
    assert.deepEqual(paths.slice(-4), successPaths)
    assert.deepEqual(activeUrls, new Set(Object.values(ready.images)))
    retry.cancel()
    assert.equal(activeUrls.size, 0)
  }

  const started = Promise.withResolvers()
  const finish = Promise.withResolvers()
  holdAsset = { name: 'app_thumbnail', wait: () => { started.resolve(); return finish.promise } }
  const oldRequest = createArchiveReviewRequest()
  const pending = oldRequest.load(token)
  await started.promise
  assert.equal(activeUrls.size, 1)
  oldRequest.cancel()
  assert.equal(activeUrls.size, 0)
  holdAsset = undefined
  const latestRequest = createArchiveReviewRequest()
  const latest = await latestRequest.load(token)
  finish.resolve()
  await assert.rejects(pending, { name: 'AbortError' })
  assert.deepEqual(activeUrls, new Set(Object.values(latest.images)))
  latestRequest.cancel()
  assert.equal(activeUrls.size, 0)

  const firstDisplay = createArchiveReviewRequest()
  const firstResult = await firstDisplay.load(token)
  const failedUri = firstResult.images.app_thumbnail
  const reportOldImageError = () => firstDisplay.cancelForImage(failedUri)
  assert.equal(activeUrls.size, 3)
  assert.equal(reportOldImageError(), true)
  assert.equal(firstDisplay.signal.aborted, true)
  assert.equal(activeUrls.size, 0)
  firstDisplay.cancel()

  const nextDisplay = createArchiveReviewRequest()
  const nextResult = await nextDisplay.load(token)
  assert.equal(reportOldImageError(), false)
  assert.equal(nextDisplay.cancelForImage(failedUri), false)
  assert.equal(nextDisplay.signal.aborted, false)
  assert.deepEqual(activeUrls, new Set(Object.values(nextResult.images)))
  nextDisplay.cancel()
  assert.equal(activeUrls.size, 0)
} finally {
  URL.createObjectURL = originalCreate
  URL.revokeObjectURL = originalRevoke
  for (const url of activeUrls) originalRevoke(url)
}
const signedGet = () => send(reviewPath, { headers: { Authorization: `Bearer ${token}` } })
nextResponse = new Response(null, { status: 302, headers: { Location: 'https://example.invalid' } })
const redirect = await signedGet()
assert.equal(redirect.status, 503)
assert.equal(redirect.headers.get('location'), null)
nextResponse = new Response('<html>unexpected gateway page</html>', { headers: { 'Content-Type': 'text/html' } })
assert.equal((await signedGet()).status, 503)
nextResponse = Response.json({}, { status: 404, headers: { 'Set-Cookie': 'unexpected=1' } })
const denied = await signedGet()
assert.equal(denied.status, 404)
assert.equal(denied.headers.get('set-cookie'), null)
assert.equal(denied.headers.get('cache-control'), 'private, no-store')
console.log('archive review: request allowlist, 404 handling, 503 recovery, cancellation and image decode cleanup passed')
