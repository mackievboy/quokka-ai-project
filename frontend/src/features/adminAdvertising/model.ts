export type AdminAdReviewStatus = 'pending' | 'approved' | 'rejected'

export interface AdminAdReviewRecord {
  id: string
  advertisementId: string
  storeName: string
  title: string
  promoCopy: string
  status: AdminAdReviewStatus
  reason: string | null
  updatedAt: string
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
  return {
    ...record,
    status: decision === 'approve' ? 'approved' : 'rejected',
    reason: decision === 'approve' ? null : reason.trim(),
    updatedAt: now,
  }
}
