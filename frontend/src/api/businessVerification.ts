import { ApiClientError } from './client.ts'
import { requestAuthenticatedJson, type AuthenticatedRequester } from './authenticatedClient.ts'

export type BusinessState = 'active' | 'suspended' | 'closed' | null
export interface BusinessVerificationInput { businessNumber: string; openingDate: string; representativeName: string }
export interface BusinessVerificationResult {
  matched: boolean
  businessState: BusinessState
  verificationRef?: string | null
  expiresAt?: string | null
}

const OPTIONAL_RESULT_KEYS = new Set(['verification_ref', 'expires_at'])
const VERIFICATION_REF = /^[\x21-\x7E]{32,128}$/u
const ISO_TIME_WITH_TZ = /(?:Z|[+-]\d{2}:\d{2})$/u

function invalid(message: string): never { throw new ApiClientError(message, 'invalid-response') }
function plain(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}
function exactKeys(value: Record<string, unknown>, keys: readonly string[]) {
  return Object.keys(value).length === keys.length && keys.every((key) => key in value)
}
function hasOnlyAllowedKeys(value: Record<string, unknown>, required: readonly string[], optional: ReadonlySet<string>) {
  const actual = Object.keys(value)
  return required.every((key) => key in value) && actual.every((key) => required.includes(key) || optional.has(key))
}

export function normalizeBusinessVerificationInput(input: BusinessVerificationInput) {
  const business_number = input.businessNumber.replace(/-/gu, '')
  const opening_date = input.openingDate.replace(/[.\-/\s]/gu, '')
  const representative_name = input.representativeName.normalize('NFC').trim()
  if (!/^\d{10}$/u.test(business_number)) throw new TypeError('business_number must be 10 digits')
  if (!/^\d{8}$/u.test(opening_date)) throw new TypeError('opening_date must be YYYYMMDD')
  if (!representative_name || representative_name.length > 100 || /[\u0000-\u001F\u007F]/u.test(representative_name)) throw new TypeError('representative_name is invalid')
  return { business_number, opening_date, representative_name }
}

export function parseBusinessVerificationResponse(value: unknown): BusinessVerificationResult {
  if (!plain(value) || !exactKeys(value, ['item']) || !plain(value.item) || !hasOnlyAllowedKeys(value.item, ['matched', 'business_state'], OPTIONAL_RESULT_KEYS)) {
    invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
  }
  const { matched, business_state } = value.item
  if (typeof matched !== 'boolean' || ![null, 'active', 'suspended', 'closed'].includes(business_state as BusinessState)) {
    invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
  }
  const result: BusinessVerificationResult = { matched, businessState: business_state as BusinessState }
  if ('verification_ref' in value.item) {
    const rawRef = value.item.verification_ref
    if (rawRef !== null && (typeof rawRef !== 'string' || !VERIFICATION_REF.test(rawRef))) {
      invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
    }
    result.verificationRef = rawRef as string | null
  }
  if ('expires_at' in value.item) {
    const rawExpiresAt = value.item.expires_at
    if (rawExpiresAt !== null && (typeof rawExpiresAt !== 'string' || rawExpiresAt.length > 64 || !ISO_TIME_WITH_TZ.test(rawExpiresAt) || !Number.isFinite(Date.parse(rawExpiresAt)))) {
      invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
    }
    result.expiresAt = rawExpiresAt as string | null
  }
  return result
}

export async function validateBusiness(
  input: BusinessVerificationInput,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
) {
  const response = await requester<unknown>('/verification/business/validate', {
    method: 'POST', accessToken, signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(normalizeBusinessVerificationInput(input)),
  })
  if (response.status !== 200) invalid('사업자 검증 응답 상태가 올바르지 않습니다.')
  return parseBusinessVerificationResponse(response.data)
}
