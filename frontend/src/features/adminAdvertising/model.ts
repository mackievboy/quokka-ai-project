export type AdminAdReviewStatus = 'pending' | 'approved' | 'rejected'

export interface AdminAdReviewHistoryEntry {
  status: AdminAdReviewStatus
  at: string
  reason: string | null
}

export interface AdminAdReviewRecord {
  id: string
  advertisementId: string
  storeName: string
  title: string
  promoCopy: string
  status: AdminAdReviewStatus
  reason: string | null
  updatedAt: string
  history: AdminAdReviewHistoryEntry[]
}

export type AdminAdReviewDecision = 'approve' | 'reject'

export const initialAdminAdReviews: AdminAdReviewRecord[] = [
  {
    id: 'admin-ad-review-1',
    advertisementId: 'ad-demo-1',
    storeName: '행복 붕어빵 트럭',
    title: '오늘의 붕어빵',
    promoCopy: '퇴근길 따뜻한 한입',
    status: 'pending',
    reason: null,
    updatedAt: '2026-12-03T00:00:00.000Z',
    history: [
      {
        status: 'pending',
        at: '2026-12-03T00:00:00.000Z',
        reason: '초안 검토 접수 (개발용)',
      },
    ],
  },
]

export function decideAdminAdReview(
  record: AdminAdReviewRecord,
  decision: AdminAdReviewDecision,
  reason: string,
  now = new Date().toISOString(),
): AdminAdReviewRecord {
  if (record.status !== 'pending') return record
  if (decision === 'reject' && !reason.trim()) return record
  const nextStatus: AdminAdReviewStatus = decision === 'approve' ? 'approved' : 'rejected'
  const nextReason = decision === 'approve' ? null : reason.trim()
  const history = Array.isArray(record.history) ? record.history : []
  return {
    ...record,
    status: nextStatus,
    reason: nextReason,
    updatedAt: now,
    history: [
      ...history,
      {
        status: nextStatus,
        at: now,
        reason: decision === 'approve' ? '관리자 초안 승인 (개발용)' : nextReason,
      },
    ],
  }
}
