export type OwnerApiMode = 'mock' | 'backend'

export function readOwnerApiMode(): OwnerApiMode {
  return process.env.EXPO_PUBLIC_OWNER_API_MODE === 'backend' || process.env.EXPO_PUBLIC_AUTH_MODE === 'supabase' ? 'backend' : 'mock'
}

export function allowsLocalOwnerApproval() {
  return readOwnerApiMode() === 'mock'
}
