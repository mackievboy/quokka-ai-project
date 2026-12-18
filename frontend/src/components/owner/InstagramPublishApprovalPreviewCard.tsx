import { useState } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'

import type { InstagramPublishWorkflowView } from '../../features/ownerApi/instagramPublishState'
import { AppButton } from '../AppButton'
import { AppCard } from '../AppCard'
import { ConfirmModal } from '../ConfirmModal'
import { StatusBadge } from '../StatusBadge'
import { StatusView } from '../StatusView'
import { colors, radius, spacing } from '../../styles/theme'

export interface InstagramPublishApprovalPreviewCardProps {
  readonly workflow: InstagramPublishWorkflowView
  readonly previewImageUri: string | null
  readonly confirmedCaption: string | null
  readonly confirmedHashtags: readonly string[]
  readonly busyAction: 'none' | 'publish-asset' | 'issue-approval' | 'revoke-approval'
  readonly onRequestPublishAsset: () => void
  readonly onConfirmIssueApproval: () => void
  readonly onConfirmRevokeApproval: () => void
}

/**
 * Pure presentational card for the separated Instagram Publish JPEG preview &
 * explicit owner approval step. Contains ZERO network calls and ZERO hardcoded
 * unconfirmed API paths; ready to wire into OwnerInstagramPublishSection once
 * Backend finalizes the approval-issuance HTTP contract.
 */
export function InstagramPublishApprovalPreviewCard({
  workflow,
  previewImageUri,
  confirmedCaption,
  confirmedHashtags,
  busyAction,
  onRequestPublishAsset,
  onConfirmIssueApproval,
  onConfirmRevokeApproval,
}: InstagramPublishApprovalPreviewCardProps) {
  const [confirmApproveOpen, setConfirmApproveOpen] = useState(false)
  const [confirmRevokeOpen, setConfirmRevokeOpen] = useState(false)
  const asset = workflow.visiblePublishAsset
  const approval = workflow.visibleApproval
  const isBusy = busyAction !== 'none'

  return (
    <AppCard style={styles.card}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>Instagram 게시용 JPEG · 점주 승인</Text>
        <StatusBadge tone={workflow.tone} label={workflow.label} />
      </View>

      <Text style={styles.small}>
        원본 입력 사진과 분리된 Instagram 게시 전용 JPEG(확정 sns_final PNG 파생 · ≤8MB · 4:5~1.91:1)와 확정 문구(해시태그·영업 정보 포함)를 확인한 뒤 명시적으로 승인 기록을 발급합니다. 자동 승인·자동 크롭·자동 재게시하지 않습니다.
      </Text>

      {workflow.phase === 'unsupported_image_422' ? (
        <StatusView
          tone="error"
          title="Instagram 이미지 규격 미충족 (422)"
          description={workflow.description}
        />
      ) : workflow.phase === 'meta_published_id_unknown' ? (
        <StatusView
          tone="error"
          title="외부 게시물 ID 미확정 · 중복 게시·철회 차단"
          description={workflow.description}
        />
      ) : workflow.phase === 'locked_duplicate_or_unknown' ? (
        <StatusView
          tone="locked"
          title="중복 게시·승인 철회 차단"
          description={workflow.description}
        />
      ) : workflow.phase === 'server_status_unconfirmed' ? (
        <StatusView
          tone="locked"
          title="서버 게시 상태 확인 대기"
          description={workflow.description}
        />
      ) : workflow.phase === 'reapproval_required' ? (
        <StatusView
          tone="locked"
          title={workflow.requiresNewRevisionForReprepare ? '새 리비전 재생성 필요' : '콘텐츠 변경·만료 감지 · 재승인 필요'}
          description={workflow.description}
        />
      ) : (
        <Text style={styles.text}>{workflow.description}</Text>
      )}

      {asset ? (
        <View style={styles.previewBox}>
          <View style={styles.rowBetween}>
            <Text style={styles.subHeading}>서버 변환 게시용 JPEG 미리보기</Text>
            <StatusBadge tone="green" label={`${asset.width}×${asset.height} · ${(asset.byteLength / 1024).toFixed(0)}KB`} />
          </View>
          {previewImageUri ? (
            <Image
              accessibilityLabel="Instagram 게시용 변환 JPEG 미리보기"
              source={{ uri: previewImageUri }}
              style={styles.previewImage}
            />
          ) : (
            <Text style={styles.small}>인증된 게시용 JPEG 미리보기를 불러온 뒤 확인해 주세요.</Text>
          )}
          <Text style={styles.small}>
            revision {asset.revision} · attempt {asset.snsAttempt} · 게시 JPEG SHA {asset.assetSha256.slice(0, 12)}… · 원본 PNG SHA {asset.sourcePngSha256.slice(0, 12)}… · 문구 지문 {asset.publishContentSha256.slice(0, 12)}…
          </Text>
        </View>
      ) : null}

      {asset && confirmedCaption ? (
        <View style={styles.copyBox}>
          <Text style={styles.subHeading}>승인 대상 확정 문구 (해시태그·영업 정보 지문 포함)</Text>
          <Text selectable style={styles.text}>{confirmedCaption}</Text>
          {confirmedHashtags.length > 0 ? (
            <Text selectable style={styles.small}>{confirmedHashtags.join(' ')}</Text>
          ) : null}
          <Text style={styles.small}>
            가게 이름·장소·영업 시간 및 지역 해시태그가 조합된 최종 Meta 캡션(plan.caption)은 Meta 준비 후 최종 승인 단계(If-Match)에서 한 번 더 고정·검증됩니다.
          </Text>
        </View>
      ) : null}

      {approval && approval.revokedAt === null ? (
        <Text style={styles.approvedMeta}>
          승인 기록 발급 완료 ({approval.approvalId.slice(0, 8)}…) · 유효기한 {approval.validUntil}
        </Text>
      ) : null}

      <View style={styles.actions}>
        <AppButton
          style={styles.actionBtn}
          variant="secondary"
          label={busyAction === 'publish-asset' ? '게시용 JPEG 준비 중…' : asset ? '게시용 JPEG 다시 확인' : '게시용 JPEG 준비'}
          loading={busyAction === 'publish-asset'}
          disabled={isBusy || !workflow.canRequestPublishAsset}
          onPress={onRequestPublishAsset}
        />
        <AppButton
          style={styles.actionBtn}
          label={busyAction === 'issue-approval' ? '승인 발급 중…' : '게시 승인 기록 발급'}
          loading={busyAction === 'issue-approval'}
          disabled={isBusy || !workflow.canIssueApproval}
          onPress={() => setConfirmApproveOpen(true)}
        />
      </View>

      {workflow.canRevokeApproval ? (
        <AppButton
          variant="ghost"
          label={busyAction === 'revoke-approval' ? '승인 철회 중…' : '게시 승인 철회'}
          loading={busyAction === 'revoke-approval'}
          disabled={isBusy}
          onPress={() => setConfirmRevokeOpen(true)}
        />
      ) : null}

      <ConfirmModal
        visible={confirmApproveOpen && Boolean(asset)}
        title="게시 승인 기록을 발급할까요?"
        description={
          asset
            ? `revision ${asset.revision}의 확정 문구(해시태그·영업 정보 지문 ${asset.publishContentSha256.slice(0, 12)}…)와 게시용 JPEG(${asset.width}×${asset.height}, SHA ${asset.assetSha256.slice(0, 12)}…)에 대한 점주 승인 기록을 서버에 저장합니다. 승인 기록 발급만으로 Meta에 즉시 게시되지 않습니다.`
            : ''
        }
        confirmLabel="승인 기록 발급"
        onCancel={() => setConfirmApproveOpen(false)}
        onConfirm={() => {
          setConfirmApproveOpen(false)
          onConfirmIssueApproval()
        }}
      />

      <ConfirmModal
        visible={confirmRevokeOpen}
        danger
        title="활성 게시 승인을 철회할까요?"
        description="Meta 전송 시작 전 단계에서만 철회할 수 있으며, 철회 후에는 다시 승인하기 전까지 게시 준비·전송이 차단됩니다."
        confirmLabel="승인 철회"
        onCancel={() => setConfirmRevokeOpen(false)}
        onConfirm={() => {
          setConfirmRevokeOpen(false)
          onConfirmRevokeApproval()
        }}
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
  previewBox: { gap: spacing.xs, paddingTop: spacing.xs, borderTopWidth: 1, borderTopColor: colors.line },
  previewImage: { width: '100%', height: 190, borderRadius: radius.md, resizeMode: 'contain', backgroundColor: colors.surface },
  copyBox: { gap: 4, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  approvedMeta: { color: colors.green, fontSize: 12, fontWeight: '800' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  actionBtn: { flex: 1 },
})
