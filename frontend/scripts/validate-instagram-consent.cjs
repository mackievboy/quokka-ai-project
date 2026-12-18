const assert = require('node:assert/strict')
const { getOwnerInstagramConsentPreview, consentOwnerInstagramPublish, classifyOwnerInstagramError, isOwnerInstagramPublicationPending } = require('../src/api/ownerInstagram.ts')
const { ApiClientError } = require('../src/api/client.ts')

const store = '10000000-0000-4000-8000-000000000001'
const job = '40000000-0000-4000-8000-000000000001'
const hash = 'a'.repeat(64)
const captionHash = 'b'.repeat(64)
const fields = { preview_hash: hash, caption_sha256: captionHash, valid_until: '2026-12-19T00:00:00Z' }
const calls = []
const requester = async (path, options) => {
  calls.push({ path, options })
  return path.endsWith('/consent-preview')
    ? { status: 200, data: { ...fields, caption: '최종 광고 문구' } }
    : { status: 201, data: { ...fields, approval_id: 'approval-1' } }
}

async function main() {
  const preview = await getOwnerInstagramConsentPreview(store, job, 'token', requester)
  assert.equal(preview.caption, '최종 광고 문구')
  assert.equal(preview.previewHash, hash)
  const consent = await consentOwnerInstagramPublish(store, job, preview.previewHash, 'token', requester)
  assert.equal(consent.approvalId, 'approval-1')
  assert.equal(calls[0].options.method, 'GET')
  assert.equal(calls[1].options.method, 'POST')
  assert.equal(calls[1].options.headers['If-Match'], `"${hash}"`)
  assert.equal(calls[1].options.headers['X-Instagram-Posting-Scope'], 'single-and-regional-carousel')
  assert.equal(Object.hasOwn(calls[1].options, 'body'), false)
  await assert.rejects(() => consentOwnerInstagramPublish(store, job, hash, 'token', async () => ({
    status: 201, data: { ...fields, preview_hash: 'c'.repeat(64), approval_id: 'approval-2' },
  })), /응답 형식/)
  assert.equal(classifyOwnerInstagramError(new ApiClientError('timeout', 'timeout'), 'consent').blocksRetry, true)
  const missingStatus = classifyOwnerInstagramError(new ApiClientError('missing', 'http', 404, 'PUBLICATION_NOT_FOUND'), 'status')
  assert.equal(isOwnerInstagramPublicationPending('status', missingStatus, true), true)
  assert.equal(isOwnerInstagramPublicationPending('status', missingStatus, false), false)
  console.log('Instagram consent API: passed')
}

main().catch(error => { console.error(error); process.exitCode = 1 })
