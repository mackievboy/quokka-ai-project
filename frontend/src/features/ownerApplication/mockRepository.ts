import AsyncStorage from '@react-native-async-storage/async-storage'

import {
  createEmptyOwnerApplicationState,
  mockOwnerStorageKey,
  type OwnerApplicationState,
  type OwnerApplicationStatus,
} from './model'

export interface OwnerApplicationRepository {
  clearLegacySharedState: () => Promise<void>
  loadForAccount: (accountId: string) => Promise<OwnerApplicationState>
  listAll: () => Promise<OwnerApplicationState[]>
  saveForAccount: (accountId: string, state: OwnerApplicationState) => Promise<void>
}

const ACCOUNT_INDEX_KEY = 'quokka:mock-owner-application:v2:index'
const LEGACY_SHARED_KEYS = ['quokka:owner-application', 'quokka:owner-status']
const knownStatuses: OwnerApplicationStatus[] = [
  'not-applied',
  'business-verifying',
  'ownership-verifying',
  'approved',
  'verification-failed',
  'verification-unavailable',
  'needs-review',
  'pending-review',
  'supplement-requested',
  'rejected',
  'resubmittable',
]

function isOwnerApplicationState(value: unknown): value is OwnerApplicationState {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<OwnerApplicationState>
  return candidate.version === 2
    && typeof candidate.accountId === 'string'
    && knownStatuses.includes(candidate.status as OwnerApplicationStatus)
    && Array.isArray(candidate.history)
}

async function readAccountIndex() {
  try {
    const raw = await AsyncStorage.getItem(ACCOUNT_INDEX_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

async function loadForAccount(accountId: string) {
  try {
    const raw = await AsyncStorage.getItem(mockOwnerStorageKey(accountId))
    if (!raw) return createEmptyOwnerApplicationState(accountId)
    const parsed: unknown = JSON.parse(raw)
    return isOwnerApplicationState(parsed) && parsed.accountId === accountId
      ? parsed
      : createEmptyOwnerApplicationState(accountId)
  } catch {
    return createEmptyOwnerApplicationState(accountId)
  }
}

export const mockOwnerApplicationRepository: OwnerApplicationRepository = {
  async clearLegacySharedState() {
    await AsyncStorage.multiRemove(LEGACY_SHARED_KEYS)
  },
  loadForAccount,
  async listAll() {
    const accountIds = await readAccountIndex()
    const states = await Promise.all(accountIds.map(loadForAccount))
    return states.filter((state) => state.application !== null)
  },
  async saveForAccount(accountId, state) {
    if (state.accountId !== accountId) throw new Error('Mock owner state account mismatch')
    await AsyncStorage.setItem(mockOwnerStorageKey(accountId), JSON.stringify(state))
    const accountIds = await readAccountIndex()
    if (!accountIds.includes(accountId)) {
      await AsyncStorage.setItem(ACCOUNT_INDEX_KEY, JSON.stringify([...accountIds, accountId]))
    }
  },
}
