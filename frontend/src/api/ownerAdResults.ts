import { ApiClientError } from './client.ts'
import { requestAuthenticatedJson, readAuthenticatedApiBaseUrl, type AuthenticatedRequester } from './authenticatedClient.ts'

const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
const ASSETS = ['sns_final', 'app_thumbnail', 'landing_image'] as const
const RESULT_STATES = ['processing', 'stored', 'unknown', 'held', 'partial', 'cancelled'] as const
const ADMISSION_STATES = ['accepted', 'processing', 'needs_reconciliation', 'failed'] as const
export type OwnerResultAssetName = typeof ASSETS[number]
export interface OwnerResultAsset { uri: string; contentType: 'image/png' | 'image/jpeg' }
export interface ConfirmedOwnerResult { revision: number; caption: string; landingIntro: string; hashtags: string[]; assets: Partial<Record<OwnerResultAssetName, OwnerResultAsset>> }
export interface OwnerAdResult { state: string | null; stage: string | null; admissionState: string; admissionVersion: number; confirmedRevision: number | null; confirmedResult: ConfirmedOwnerResult | null }

function invalid(): never { throw new ApiClientError('광고 결과 응답 형식이 올바르지 않습니다.', 'invalid-response') }
function record(value: unknown): value is Record<string, unknown> { return value !== null && typeof value === 'object' && !Array.isArray(value) }
function revision(value: unknown) { return Number.isInteger(value) && Number(value) >= 0 }
function resultPath(storeId: string, jobId: string) {
  if (!UUID.test(storeId) || !UUID.test(jobId)) throw new TypeError('owner result identifiers')
  return `/owner/stores/${storeId}/ad-jobs/${jobId}/result` as const
}

export function parseOwnerAdResult(value: unknown, storeId: string, jobId: string): OwnerAdResult {
  const path = resultPath(storeId, jobId)
  if (!record(value) || !record(value.item)) invalid()
  const item = value.item
  if (item.store_id !== storeId || item.job_id !== jobId || item.mode === 'archive'
    || !(item.state === null || RESULT_STATES.includes(item.state as typeof RESULT_STATES[number]))
    || !(item.stage === null || item.stage === 'brief' || item.stage === 'image' || item.stage === 'post')
    || !ADMISSION_STATES.includes(item.admission_state as typeof ADMISSION_STATES[number]) || !revision(item.admission_version)
    || !(item.confirmed_revision === null || revision(item.confirmed_revision))) invalid()
  let confirmedResult: ConfirmedOwnerResult | null = null
  if (item.confirmed_result !== null) {
    const confirmed = item.confirmed_result
    if (!record(confirmed) || !revision(confirmed.revision) || confirmed.revision !== item.confirmed_revision
      || typeof confirmed.instagram_caption !== 'string' || !confirmed.instagram_caption.trim()
      || typeof confirmed.landing_intro !== 'string' || !confirmed.landing_intro.trim()
      || !Array.isArray(confirmed.hashtags) || !confirmed.hashtags.every(tag => typeof tag === 'string')
      || !record(confirmed.assets)) invalid()
    const assets: ConfirmedOwnerResult['assets'] = {}
    for (const [name, raw] of Object.entries(confirmed.assets)) {
      if (!ASSETS.includes(name as OwnerResultAssetName) || !record(raw)
        || raw.uri !== `${path}/assets/${name}`
        || raw.content_type !== (name === 'app_thumbnail' ? 'image/jpeg' : 'image/png')) invalid()
      assets[name as OwnerResultAssetName] = { uri: raw.uri as string, contentType: raw.content_type as OwnerResultAsset['contentType'] }
    }
    confirmedResult = { revision: confirmed.revision as number, caption: confirmed.instagram_caption, landingIntro: confirmed.landing_intro, hashtags: confirmed.hashtags as string[], assets }
  } else if (item.confirmed_revision !== null) invalid()
  return { state: item.state as string | null, stage: item.stage as string | null, admissionState: item.admission_state as string, admissionVersion: item.admission_version as number, confirmedRevision: item.confirmed_revision as number | null, confirmedResult }
}

export async function getOwnerAdResult(storeId: string, jobId: string, accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
  const response = await requester<unknown>(resultPath(storeId, jobId), { method: 'GET', accessToken, signal })
  if (response.status !== 200) invalid()
  return parseOwnerAdResult(response.data, storeId, jobId)
}

export function ownerResultImageSource(asset: OwnerResultAsset, accessToken: string) {
  const base = readAuthenticatedApiBaseUrl()
  if (!base || !asset.uri.startsWith('/owner/stores/') || asset.uri.includes('..') || /[?#]/u.test(asset.uri) || !accessToken) throw new ApiClientError('결과 이미지 설정이 올바르지 않습니다.', 'configuration')
  return { uri: `${base}${asset.uri}`, headers: { Authorization: `Bearer ${accessToken}` } }
}
