import { useEffect, useRef, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import {
  approveOwnerInstagram,
  canExplicitlyApproveInstagram,
  classifyOwnerInstagramError,
  describeInstagramPublicationState,
  getOwnerInstagramStatus,
  isInstagramRepublishBlocked,
  prepareOwnerInstagram,
  type OwnerInstagramFailure,
  type OwnerInstagramPublication,
} from '../../api/ownerSnsPublish'
import { AppButton } from '../AppButton'
import { AppCard } from '../AppCard'
import { ConfirmModal } from '../ConfirmModal'
import { StatusBadge } from '../StatusBadge'
import { StatusView } from '../StatusView'
import { colors, radius, spacing } from '../../styles/theme'

export interface OwnerInstagramPublishSectionProps {
  storeId: string
  jobId: string | null
  accountId: string | null
  hasStoreAccess: boolean
  focused: boolean
  confirmedRevision: number | null
  isJobUnknown: boolean
  getAccessToken: () => Promise<string | null>
  onAuthExpired: () => void
}

/**
 * PR #114 Instagram Prepare · Status Lookup · Explicit Approval UI.
 * - NEVER auto-prepares or auto-approves on mount or status lookup.
 * - NEVER auto-retries or auto-republishes on unknown / sending / published / 409 confirmation-pending.
 * - Sends `If-Match: "<64-hex>"` ONLY after explicit user confirmation on a `prepared` plan.
 * - Cancels in-flight requests and wipes previous state on account/store/job/focus switch or unmount.
 */
export function OwnerInstagramPublishSection({
  storeId,
  jobId,
  accountId,
  hasStoreAccess,
  focused,
  confirmedRevision,
  isJobUnknown,
  getAccessToken,
  onAuthExpired,
}: OwnerInstagramPublishSectionProps) {
  const contextKey = JSON.stringify([accountId, storeId, jobId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey
  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)

  const [publication, setPublication] = useState<OwnerInstagramPublication | null>(null)
  const [publicationContext, setPublicationContext] = useState<string>('')
  const [queried, setQueried] = useState(false)
  const [busyAction, setBusyAction] = useState<'none' | 'status' | 'prepare' | 'approve'>('none')
  const [failure, setFailure] = useState<OwnerInstagramFailure | null>(null)
  const [feedback, setFeedback] = useState('')
  const [confirmApproveOpen, setConfirmApproveOpen] = useState(false)

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    setPublication(null)
    setPublicationContext('')
    setQueried(false)
    setBusyAction('none')
    setFailure(null)
    setFeedback('')
    setConfirmApproveOpen(false)

    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
    }
  }, [accountId, storeId, jobId, hasStoreAccess, focused])

  const visiblePublication = publicationContext === contextKey ? publication : null
  const visibleFailure = publicationContext === contextKey ? failure : null
  const visibleQueried = publicationContext === contextKey ? queried : false
  const visibleFeedback = publicationContext === contextKey ? feedback : ''
  const visibleConfirmOpen = publicationContext === contextKey ? confirmApproveOpen : false

  const runAction = async (kind: 'status' | 'prepare' | 'approve') => {
    if (!storeId || !jobId || !hasStoreAccess || !focused || busyAction !== 'none') return
    if (kind === 'approve' && (!visiblePublication || !canExplicitlyApproveInstagram(visiblePublication))) return
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current

    setBusyAction(kind)
    setPublicationContext(capturedContext)
    setFailure(null)
    setFeedback('')
    if (kind === 'approve') setConfirmApproveOpen(false)

    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token) {
        setPublication(null)
        setPublicationContext(capturedContext)
        setQueried(false)
        setFailure({
          kind: 'auth',
          httpStatus: 401,
          message: '세션이 만료되었습니다. 다시 로그인해 주세요.',
          blocksRepublish: false,
        })
        onAuthExpired()
        return
      }

      const next = kind === 'status'
        ? await getOwnerInstagramStatus(storeId, jobId, token, undefined, controller.signal)
        : kind === 'prepare'
          ? await prepareOwnerInstagram(storeId, jobId, token, undefined, controller.signal)
          : await approveOwnerInstagram(storeId, jobId, visiblePublication!.planHash, token, undefined, controller.signal)

      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setPublication(next)
      setPublicationContext(capturedContext)
      setQueried(true)
      setFailure(null)
      if (kind === 'prepare') {
        setFeedback('실제 Backend API에서 Instagram 게시 계획을 준비했습니다. 자동 승인하지 않습니다.')
      } else if (kind === 'approve') {
        setFeedback(
          next.state === 'published'
            ? '실제 Backend API로 Instagram 게시 승인이 완료되었습니다.'
            : '명시적 승인 요청 결과를 반영했습니다. 자동 재게시하지 않습니다.',
        )
      } else {
        setFeedback('실제 Backend API에서 최신 Instagram 게시 상태를 조회했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerInstagramError(caught)
      if (classified.kind === 'cancelled') return
      setPublicationContext(capturedContext)
      if (classified.kind === 'auth' || classified.kind === 'forbidden') {
        setPublication(null)
        setQueried(false)
      }
      if (classified.kind === 'not-found') {
        setPublication(null)
        setQueried(true)
      }
      if (classified.kind === 'input-changed' || classified.kind === 'expired' || classified.kind === 'approval-revoked' || classified.kind === 'stale-approval') {
        setPublication(null)
      }
      setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setBusyAction('none')
      }
    }
  }

  const stateView = visiblePublication ? describeInstagramPublicationState(visiblePublication.state) : null
  const republishBlocked = isJobUnknown || isInstagramRepublishBlocked(visiblePublication, visibleFailure)
  const revisionMatchesConfirmed = Boolean(
    visiblePublication && confirmedRevision !== null && visiblePublication.revision === confirmedRevision,
  )
  const canPrepare = Boolean(
    hasStoreAccess
    && jobId
    && confirmedRevision !== null
    && !isJobUnknown
    && busyAction === 'none'
    && !republishBlocked
    && visiblePublication?.state !== 'prepared',
  )
  const canApprove = Boolean(
    hasStoreAccess
    && jobId
    && !isJobUnknown
    && busyAction === 'none'
    && canExplicitlyApproveInstagram(visiblePublication)
    && revisionMatchesConfirmed
    && !republishBlocked,
  )

  return (
    <AppCard style={styles.card}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>Instagram 게시 (실제 Backend API)</Text>
        <StatusBadge
          tone={stateView ? stateView.tone : visibleFailure?.blocksRepublish ? 'red' : 'gray'}
          label={stateView ? stateView.label : visibleFailure?.kind === 'not-found' ? '미준비 / 권한 확인' : '미조회'}
        />
      </View>

      <Text style={styles.small}>
        서비스 제공자 비즈니스 계정으로 게시 준비·상태 조회·명시적 승인을 수행합니다. 자동 승인 및 자동 재게시하지 않으며, 승인 시 준비 응답의 plan_hash를 If-Match 헤더로 전송합니다.
      </Text>

      {isJobUnknown ? (
        <StatusView
          tone="locked"
          title="작업 결과 불명 · Instagram 게시 차단"
          description="광고 생성 결과가 불명확(unknown)하므로 준비 및 승인을 모두 차단합니다."
        />
      ) : null}

      {!visiblePublication && !visibleFailure && !visibleQueried ? (
        <Text style={styles.infoBox}>
          정상 초기 상태 · 아직 Instagram 게시 상태를 조회하지 않았습니다. 확정 결과가 준비된 뒤 [상태 조회] 또는 [Instagram 게시 준비]를 눌러 주세요.
        </Text>
      ) : null}

      {visibleFailure ? (
        <StatusView
          tone={
            visibleFailure.kind === 'auth' || visibleFailure.kind === 'forbidden' || visibleFailure.blocksRepublish
              ? 'locked'
              : visibleFailure.kind === 'not-found'
                ? 'empty'
                : 'error'
          }
          title={
            visibleFailure.kind === 'auth'
              ? '로그인이 만료되었어요 (401)'
              : visibleFailure.kind === 'forbidden'
                ? 'Instagram 게시 권한이 없어요 (403)'
                : visibleFailure.kind === 'not-found'
                  ? '준비된 게시 계획 없음 또는 별도 권한 미부여 (404)'
                  : visibleFailure.kind === 'confirmation-pending'
                    ? '외부 게시 결과 확인 중 · 자동 재게시 차단 (409)'
                    : visibleFailure.kind === 'unavailable'
                      ? 'Instagram 게시 서비스 일시 불가 (503)'
                      : `Instagram 상태 오류${visibleFailure.httpStatus ? ` (${visibleFailure.httpStatus})` : ''}`
          }
          description={visibleFailure.message}
          actionLabel={visibleFailure.kind === 'auth' ? '다시 로그인' : '상태 다시 조회'}
          onAction={visibleFailure.kind === 'auth' ? onAuthExpired : () => void runAction('status')}
        />
      ) : null}

      {visiblePublication && stateView ? (
        <View style={styles.planBox}>
          <Text style={styles.text}>{stateView.description}</Text>
          <Text style={styles.small}>
            대상 revision {visiblePublication.revision} · plan_hash {visiblePublication.planHash.slice(0, 12)}… · 이미지 SHA {visiblePublication.imageSha256.slice(0, 12)}…
          </Text>
          {visiblePublication.mediaId ? (
            <Text selectable style={styles.mediaId}>외부 게시물 ID (media_id): {visiblePublication.mediaId}</Text>
          ) : null}
          {!revisionMatchesConfirmed && confirmedRevision !== null ? (
            <Text style={styles.warning}>
              준비된 revision({visiblePublication.revision})과 현재 확정 revision({confirmedRevision})이 일치하지 않아 승인을 차단합니다.
            </Text>
          ) : null}
          <View style={styles.captionBox}>
            <Text style={styles.subHeading}>서버 확정 게시 문구</Text>
            <Text selectable style={styles.text}>{visiblePublication.caption}</Text>
          </View>
        </View>
      ) : null}

      {visibleFeedback ? (
        <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>
          {visibleFeedback}
        </Text>
      ) : null}

      <View style={styles.actions}>
        <AppButton
          style={styles.actionBtn}
          variant="ghost"
          label={busyAction === 'status' ? '조회 중…' : 'Instagram 상태 조회'}
          loading={busyAction === 'status'}
          disabled={!hasStoreAccess || !jobId || busyAction !== 'none'}
          onPress={() => void runAction('status')}
        />
        <AppButton
          style={styles.actionBtn}
          variant="secondary"
          label={busyAction === 'prepare' ? '준비 중…' : 'Instagram 게시 준비'}
          loading={busyAction === 'prepare'}
          disabled={!canPrepare}
          onPress={() => void runAction('prepare')}
        />
      </View>

      <AppButton
        label={
          visiblePublication?.state === 'published'
            ? '게시 완료 (중복 게시 차단)'
            : republishBlocked
              ? '자동 재게시·승인 차단됨'
              : busyAction === 'approve'
                ? '명시적 승인 전송 중…'
                : 'Instagram 게시 명시적 승인'
        }
        loading={busyAction === 'approve'}
        disabled={!canApprove}
        onPress={() => { setPublicationContext(contextKey); setConfirmApproveOpen(true) }}
      />

      <ConfirmModal
        visible={visibleConfirmOpen && Boolean(visiblePublication)}
        title="Instagram 게시를 명시적으로 승인할까요?"
        description={
          visiblePublication
            ? `revision ${visiblePublication.revision} (If-Match: "${visiblePublication.planHash.slice(0, 12)}…") 계획을 서비스 제공자 비즈니스 계정으로 게시 요청합니다. 자동 재게시하지 않으며 응답 불명 시 상태 조회로만 확인합니다.`
            : ''
        }
        confirmLabel="명시적 승인 실행"
        onCancel={() => setConfirmApproveOpen(false)}
        onConfirm={() => void runAction('approve')}
      />
    </AppCard>
  )
}

const styles = StyleSheet.create({
  card: { gap: spacing.sm },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  heading: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  subHeading: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  text: { color: colors.brown, fontSize: 13, lineHeight: 20 },
  small: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  infoBox: { color: colors.brownSoft, fontSize: 12, lineHeight: 18, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  planBox: { gap: spacing.xs, paddingTop: spacing.xs, borderTopWidth: 1, borderTopColor: colors.line },
  captionBox: { gap: 4, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  mediaId: { color: colors.green, fontSize: 12, fontWeight: '800' },
  warning: { color: colors.danger, fontSize: 12, fontWeight: '700' },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  actionBtn: { flex: 1 },
})
