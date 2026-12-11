import assert from 'node:assert/strict'
import worker from '../deploy/owner-review-worker.ts'
import { archiveReviewFailure, getArchiveImage, getArchiveReview, parseArchiveReview } from '../src/api/ownerArchiveReview.ts'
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
globalThis.window = { location: { origin: 'https://example.invalid' } }
assert.equal(isDevArchiveReviewEnabled(), false)
const { signal } = new AbortController()
await assert.rejects(getArchiveReview(token, signal), { kind: 'configuration' })
globalThis.window = { location: { origin: DEV_FRONTEND_ORIGIN } }
assert.equal(isDevArchiveReviewEnabled(), true)
let resultAttempts = 0
let nextResponse
globalThis.fetch = async (target, options) => {
  const url = new URL(target)
  if (url.origin === DEV_FRONTEND_ORIGIN) return worker.fetch(new Request(url, options), env)
  assert.equal(url.origin, 'https://unpledged-preschool-twenty.ngrok-free.dev')
  assert.equal(options.method, 'GET')
  assert.equal(options.redirect, 'manual')
  assert.equal(options.headers.Authorization, `Bearer ${token}`)
  if (nextResponse) {
    const response = nextResponse
    nextResponse = undefined
    return response
  }
  if (url.pathname === REVIEW_RESULT_PATH) {
    resultAttempts += 1
    return resultAttempts === 1 ? Response.json({ error: { code: 'SERVICE_UNAVAILABLE', fields: [] } }, { status: 503 }) : Response.json(review)
  }
  const image = REVIEW_IMAGES[url.pathname.split('/').at(-1)]
  assert.ok(image)
  return new Response(new Uint8Array(image.byteLength), { headers: { 'Content-Type': image.contentType } })
}

await assert.rejects(getArchiveReview(token, signal), error => error.status === 503 && archiveReviewFailure(error) === 'unavailable')
assert.equal(resultAttempts, 1)
assert.equal((await getArchiveReview(token, signal)).caption, '검토용 문구')
assert.equal(resultAttempts, 2)
for (const name of REVIEW_IMAGE_NAMES) assert.equal((await getArchiveImage(name, token, signal)).size, REVIEW_IMAGES[name].byteLength)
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
console.log('archive review: matches approved routes; 503 surfaces once and an explicit retry loads all three images')
