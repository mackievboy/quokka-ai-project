import type { BackendHealthDto } from '../dto/health'

export function parseBackendHealthDto(value: unknown): BackendHealthDto | null {
  if (!value || typeof value !== 'object' || !('status' in value) || typeof value.status !== 'string') return null
  return { status: value.status }
}
