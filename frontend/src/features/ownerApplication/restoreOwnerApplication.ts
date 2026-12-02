import type { OwnerApplicationState } from './model'
import type { OwnerApplicationRepository } from './mockRepository'

export interface OwnerApplicationRestoreSnapshot {
  ownerState: OwnerApplicationState
  adminStates: OwnerApplicationState[]
  recoveredFromStorageError: boolean
}

interface RestoreOwnerApplicationOptions {
  accountId: string | null
  repository: OwnerApplicationRepository
  createEmptyState: (accountId?: string) => OwnerApplicationState
  isCurrent?: () => boolean
}

function safeOwnerState(accountId: string, restored: OwnerApplicationState, createEmptyState: RestoreOwnerApplicationOptions['createEmptyState']) {
  const applicationMatchesAccount = restored.application === null || restored.application.accountId === accountId
  const approvalIsVerified = restored.status !== 'approved'
    || (restored.application !== null && (restored.approvalSource === 'automatic' || restored.approvalSource === 'administrator'))

  if (restored.accountId !== accountId || !applicationMatchesAccount || !approvalIsVerified) {
    return createEmptyState(accountId)
  }
  return restored
}

/**
 * 저장소 오류를 앱 시작 실패와 분리하고, 계정 전환으로 오래된 복원이 된 경우 null을 반환합니다.
 */
export async function restoreOwnerApplicationSnapshot({
  accountId,
  repository,
  createEmptyState,
  isCurrent = () => true,
}: RestoreOwnerApplicationOptions): Promise<OwnerApplicationRestoreSnapshot | null> {
  let recoveredFromStorageError = false

  try {
    await repository.clearLegacySharedState()
  } catch {
    // 레거시 공용 키는 읽지 않으므로 제거 실패가 현재 계정 데이터를 노출하지는 않습니다.
    recoveredFromStorageError = true
  }
  if (!isCurrent()) return null

  let ownerState = createEmptyState(accountId ?? '')
  if (accountId) {
    try {
      ownerState = safeOwnerState(accountId, await repository.loadForAccount(accountId), createEmptyState)
    } catch {
      ownerState = createEmptyState(accountId)
      recoveredFromStorageError = true
    }
  }
  if (!isCurrent()) return null

  let adminStates: OwnerApplicationState[] = []
  try {
    adminStates = await repository.listAll()
  } catch {
    recoveredFromStorageError = true
  }
  if (!isCurrent()) return null

  return { ownerState, adminStates, recoveredFromStorageError }
}
