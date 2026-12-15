import { ApiClientError } from './client.ts'
import { requestAuthenticatedAsset, requestAuthenticatedJson, readAuthenticatedApiBaseUrl, type AuthenticatedRequester } from './authenticatedClient.ts'

const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
const ASSETS = ['sns_final', 'app_thumbnail', 'landing_image'] as const
const RESULT_STATES = ['processing', 'stored', 'unknown', 'held', 'partial', 'cancelled', 'failed'] as const
const WORKFLOW_STATES = ['queued', 'running', 'stored', 'held', 'partial', 'cancelled', 'failed', 'unknown'] as const
const ADMISSION_STATES = ['accepted', 'processing', 'needs_reconciliation', 'failed'] as const
const CHANNEL_NAMES = ['sns', 'landing'] as const
const CHANNEL_STATES = ['queued', 'running', 'processing', 'stored', 'failed', 'held', 'cancelled', 'unknown'] as const
const JOB_ALLOWED_ACTIONS = ['cancel', 'retry', 'regenerate', 'publish'] as const
const CHANNEL_ALLOWED_ACTIONS = ['retry'] as const
const PUBLISH_STATES = ['not_prepared', 'prepared', 'published', 'unknown'] as const

export type OwnerResultAssetName = typeof ASSETS[number]
export type OwnerResultState = typeof RESULT_STATES[number]
export type OwnerWorkflowState = typeof WORKFLOW_STATES[number]
export type OwnerAdmissionState = typeof ADMISSION_STATES[number]
export type OwnerChannelName = typeof CHANNEL_NAMES[number]
export type OwnerChannelState = typeof CHANNEL_STATES[number]
export type OwnerJobAllowedAction = typeof JOB_ALLOWED_ACTIONS[number]
export type OwnerChannelAllowedAction = typeof CHANNEL_ALLOWED_ACTIONS[number]
export type OwnerPublishContractState = typeof PUBLISH_STATES[number]

export interface OwnerResultAsset {
  uri: string
  contentType: 'image/png' | 'image/jpeg'
}

export interface OwnerChannelStatus {
  channel: OwnerChannelName
  state: OwnerChannelState
  attempt: number
  reasonCode: string | null
  allowedActions: OwnerChannelAllowedAction[]
}

export interface ConfirmedOwnerResult {
  revision: number
  caption: string
  /** PR #78 Dec 15 DTO: null when unready/absent/blank; never copied from instagram_caption. */
  shortPost: string | null
  landingIntro: string
  hashtags: string[]
  assets: Partial<Record<OwnerResultAssetName, OwnerResultAsset>>
}

export interface OwnerAdResult {
  state: OwnerResultState | null
  stage: 'brief' | 'image' | 'post' | null
  admissionState: OwnerAdmissionState
  admissionVersion: number
  currentRevision: number | null
  confirmedRevision: number | null
  workflowState: OwnerWorkflowState | null
  cancelRequested: boolean
  reasonCode: string | null
  channels: OwnerChannelStatus[]
  allowedActions: OwnerJobAllowedAction[]
  publishState: OwnerPublishContractState | null
  confirmedResult: ConfirmedOwnerResult | null
}

function invalid(): never {
  throw new ApiClientError('광고 결과 응답 형식이 올바르지 않습니다.', 'invalid-response')
}

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function revision(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function parseOptionalReasonCode(value: unknown): string | null {
  if (value === undefined || value === null) return null
  if (typeof value !== 'string') invalid()
  const trimmed = value.trim()
  if (!trimmed || trimmed.length > 100 || /[\u0000-\u001F\u007F]/u.test(trimmed)) invalid()
  return trimmed
}

/**
 * PR #78 (Dec 15 Backend DTO):
 * - short_post is string | null (or omitted during transition).
 * - null, undefined, or whitespace-only empty string => null (unready).
 * - Non-string, non-null types (number/boolean/object/array) => invalid-response error.
 * - Never falls back to instagram_caption.
 */
export function parseOptionalShortPost(value: unknown): string | null {
  if (value === undefined || value === null) return null
  if (typeof value !== 'string') invalid()
  const trimmed = value.trim()
  return trimmed.length > 0 ? value : null
}

function parseChannels(raw: unknown): OwnerChannelStatus[] {
  if (raw === undefined) return []
  if (!Array.isArray(raw)) invalid()
  const seen = new Set<string>()
  return raw.map((entry) => {
    if (!record(entry)) invalid()
    if (!CHANNEL_NAMES.includes(entry.channel as OwnerChannelName)) invalid()
    if (seen.has(entry.channel as string)) invalid()
    seen.add(entry.channel as string)
    if (!CHANNEL_STATES.includes(entry.state as OwnerChannelState)) invalid()
    if (typeof entry.attempt !== 'number' || !Number.isInteger(entry.attempt) || entry.attempt < 0) invalid()
    const reasonCode = parseOptionalReasonCode(entry.reason_code)
    let allowedActions: OwnerChannelAllowedAction[] = []
    if (entry.allowed_actions !== undefined) {
      if (!Array.isArray(entry.allowed_actions)) invalid()
      const validActions: OwnerChannelAllowedAction[] = []
      for (const action of entry.allowed_actions) {
        if (typeof action !== 'string') invalid()
        if (CHANNEL_ALLOWED_ACTIONS.includes(action as OwnerChannelAllowedAction) && !validActions.includes(action as OwnerChannelAllowedAction)) {
          validActions.push(action as OwnerChannelAllowedAction)
        }
      }
      allowedActions = validActions
    }
    return {
      channel: entry.channel as OwnerChannelName,
      state: entry.state as OwnerChannelState,
      attempt: entry.attempt,
      reasonCode,
      allowedActions,
    }
  })
}

function parseAllowedActions(raw: unknown): OwnerJobAllowedAction[] {
  if (raw === undefined) return []
  if (!Array.isArray(raw)) invalid()
  const actions: OwnerJobAllowedAction[] = []
  for (const action of raw) {
    if (typeof action !== 'string') invalid()
    if (JOB_ALLOWED_ACTIONS.includes(action as OwnerJobAllowedAction) && !actions.includes(action as OwnerJobAllowedAction)) {
      actions.push(action as OwnerJobAllowedAction)
    }
  }
  return actions
}

function resultPath(storeId: string, jobId: string) {
  if (!UUID.test(storeId) || !UUID.test(jobId)) throw new TypeError('owner result identifiers')
  return `/owner/stores/${storeId}/ad-jobs/${jobId}/result` as const
}

export function parseOwnerAdResult(value: unknown, storeId: string, jobId: string): OwnerAdResult {
  const path = resultPath(storeId, jobId)
  if (!record(value) || !record(value.item)) invalid()
  const item = value.item
  if (item.store_id !== storeId || item.job_id !== jobId || item.mode === 'archive'
    || !(item.state === null || RESULT_STATES.includes(item.state as OwnerResultState))
    || !(item.stage === null || item.stage === 'brief' || item.stage === 'image' || item.stage === 'post')
    || !ADMISSION_STATES.includes(item.admission_state as OwnerAdmissionState)
    || !revision(item.admission_version)
    || !(item.current_revision === undefined || item.current_revision === null || revision(item.current_revision))
    || !(item.confirmed_revision === null || revision(item.confirmed_revision))) invalid()

  const workflowState = item.workflow_state === undefined || item.workflow_state === null
    ? null
    : WORKFLOW_STATES.includes(item.workflow_state as OwnerWorkflowState)
      ? (item.workflow_state as OwnerWorkflowState)
      : invalid()

  if (item.cancel_requested !== undefined && typeof item.cancel_requested !== 'boolean') invalid()
  const cancelRequested = item.cancel_requested === true
  const reasonCode = parseOptionalReasonCode(item.reason_code)
  const channels = parseChannels(item.channels)
  const allowedActions = parseAllowedActions(item.allowed_actions)

  const publishState = item.publish_state === undefined || item.publish_state === null
    ? null
    : PUBLISH_STATES.includes(item.publish_state as OwnerPublishContractState)
      ? (item.publish_state as OwnerPublishContractState)
      : invalid()

  let confirmedResult: ConfirmedOwnerResult | null = null
  if (item.confirmed_result !== null) {
    const confirmed = item.confirmed_result
    if (!record(confirmed) || !revision(confirmed.revision) || confirmed.revision !== item.confirmed_revision
      || typeof confirmed.instagram_caption !== 'string' || !confirmed.instagram_caption.trim()
      || typeof confirmed.landing_intro !== 'string' || !confirmed.landing_intro.trim()
      || !Array.isArray(confirmed.hashtags) || !confirmed.hashtags.every(tag => typeof tag === 'string')
      || !record(confirmed.assets)) invalid()
    const shortPost = parseOptionalShortPost(confirmed.short_post)
    const assets: ConfirmedOwnerResult['assets'] = {}
    for (const [name, raw] of Object.entries(confirmed.assets)) {
      if (!ASSETS.includes(name as OwnerResultAssetName) || !record(raw)
        || raw.uri !== `${path}/assets/${name}`
        || raw.content_type !== (name === 'app_thumbnail' ? 'image/jpeg' : 'image/png')) invalid()
      assets[name as OwnerResultAssetName] = { uri: raw.uri as string, contentType: raw.content_type as OwnerResultAsset['contentType'] }
    }
    confirmedResult = {
      revision: confirmed.revision,
      caption: confirmed.instagram_caption,
      shortPost,
      landingIntro: confirmed.landing_intro,
      hashtags: confirmed.hashtags as string[],
      assets,
    }
  } else if (item.confirmed_revision !== null) invalid()

  return {
    state: item.state as OwnerResultState | null,
    stage: item.stage as 'brief' | 'image' | 'post' | null,
    admissionState: item.admission_state as OwnerAdmissionState,
    admissionVersion: item.admission_version,
    currentRevision: item.current_revision === undefined ? null : (item.current_revision as number | null),
    confirmedRevision: item.confirmed_revision as number | null,
    workflowState,
    cancelRequested,
    reasonCode,
    channels,
    allowedActions,
    publishState,
    confirmedResult,
  }
}

export async function getOwnerAdResult(storeId: string, jobId: string, accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
  const response = await requester<unknown>(resultPath(storeId, jobId), { method: 'GET', accessToken, signal })
  if (response.status !== 200) invalid()
  return parseOwnerAdResult(response.data, storeId, jobId)
}

export function ownerResultImageSource(asset: OwnerResultAsset, accessToken: string) {
  const base = readAuthenticatedApiBaseUrl()
  const match = /^\/owner\/stores\/([^/]+)\/ad-jobs\/([^/]+)\/result\/assets\/(sns_final|app_thumbnail|landing_image)$/u.exec(asset.uri)
  if (!base || !match?.[1] || !match[2] || !UUID.test(match[1]) || !UUID.test(match[2])
    || asset.contentType !== (match[3] === 'app_thumbnail' ? 'image/jpeg' : 'image/png') || !accessToken) {
    throw new ApiClientError('결과 이미지 설정이 올바르지 않습니다.', 'configuration')
  }
  return { uri: `${base}${asset.uri}`, headers: { Authorization: `Bearer ${accessToken}` } }
}

/** The same authenticated asset GET used by RC2; native keeps its image-header path. */
export async function loadOwnerResultImageSources(
  result: OwnerAdResult,
  accessToken: string,
  signal: AbortSignal,
  platform: 'web' | 'native',
) {
  const urls: string[] = []
  const revoke = () => { for (const url of urls.splice(0)) URL.revokeObjectURL(url) }
  signal.addEventListener('abort', revoke, { once: true })
  const dispose = () => {
    signal.removeEventListener('abort', revoke)
    revoke()
  }
  const sources: Partial<Record<OwnerResultAssetName, { uri: string; headers?: { Authorization: string } }>> = {}
  try {
    for (const name of ASSETS) {
      signal.throwIfAborted()
      const asset = result.confirmedResult?.assets[name]
      if (!asset) continue
      if (platform === 'native') {
        sources[name] = ownerResultImageSource(asset, accessToken)
      } else {
        const response = await requestAuthenticatedAsset(asset.uri as `/${string}`, asset.contentType, accessToken, signal)
        signal.throwIfAborted()
        const uri = URL.createObjectURL(response.data)
        urls.push(uri)
        sources[name] = { uri }
      }
    }
    signal.throwIfAborted()
    return { sources, dispose }
  } catch (error) {
    dispose()
    throw error
  }
}
