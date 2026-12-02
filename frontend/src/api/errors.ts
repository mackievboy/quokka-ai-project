export interface ParsedBackendError {
  code: string | null
  fields: string[]
}

/**
 * 공식 업무 오류 enum을 고정하지 않고 안전하게 공통 모양만 읽습니다.
 * 서버의 원문 message는 사용자 화면이나 로그에 그대로 노출하지 않습니다.
 */
export function parseBackendError(value: unknown): ParsedBackendError | null {
  if (!value || typeof value !== 'object' || !('error' in value)) return null
  const error = value.error
  if (!error || typeof error !== 'object') return null
  const code = 'code' in error && typeof error.code === 'string' ? error.code : null
  const fields = 'fields' in error && Array.isArray(error.fields)
    ? error.fields.filter((field): field is string => typeof field === 'string')
    : []
  return { code, fields }
}
