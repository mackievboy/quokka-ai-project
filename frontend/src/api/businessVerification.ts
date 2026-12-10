import { ApiClientError } from './client.ts'
import { requestAuthenticatedJson, type AuthenticatedRequester } from './authenticatedClient.ts'

export type BusinessState = 'active' | 'suspended' | 'closed' | null
export interface BusinessVerificationInput { businessNumber: string; openingDate: string; representativeName: string }
export interface BusinessVerificationResult { matched: boolean; businessState: BusinessState }

function invalid(message: string): never { throw new ApiClientError(message, 'invalid-response') }
function plain(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}
function exactKeys(value: Record<string, unknown>, keys: readonly string[]) {
  return Object.keys(value).length === keys.length && keys.every((key) => key in value)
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
  if (!plain(value) || !exactKeys(value, ['item']) || !plain(value.item) || !exactKeys(value.item, ['matched', 'business_state'])) invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
  const { matched, business_state } = value.item
  if (typeof matched !== 'boolean' || ![null, 'active', 'suspended', 'closed'].includes(business_state as BusinessState)) invalid('사업자 검증 응답 형식이 올바르지 않습니다.')
  return { matched, businessState: business_state as BusinessState }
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
