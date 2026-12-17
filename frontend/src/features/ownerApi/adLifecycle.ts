import type { OwnerAdJob } from '../../api/ownerAdJobs.ts'
import type {
  OwnerAdResult,
  OwnerChannelName,
  OwnerChannelState,
  OwnerChannelStatus,
  OwnerPublishContractState,
} from '../../api/ownerAdResults.ts'

export type AdLifecycleKey =
  | 'waiting'
  | 'generating'
  | 'imaging'
  | 'held'
  | 'partial'
  | 'stored'
  | 'failed'
  | 'unknown'
  | 'cancelled'

export type AdPublishKey = 'not_prepared' | 'prepared' | 'published' | 'unknown'

export type AdLifecycleTone = 'info' | 'loading' | 'warning' | 'success' | 'error' | 'locked'

export interface AdActionControl {
  /** Backend allowed_actions explicitly permits this action AND safety invariants allow it. */
  allowedByBackend: boolean
  /** Whether a live Backend HTTP control endpoint is currently wired in Frontend. */
  endpointReady: boolean
  /** Final button interactive state (true only when both allowedByBackend and endpointReady). */
  enabled: boolean
  /** Safe user-facing reason when disabled or waiting for Backend HTTP contract. */
  reason: string
}

export interface AdChannelView {
  channel: OwnerChannelName
  label: string
  state: OwnerChannelState
  stateLabel: string
  attempt: number
  reasonLabel: string | null
  retryControl: AdActionControl
}

export interface AdPublishView {
  key: AdPublishKey
  label: string
  description: string
  tone: AdLifecycleTone
  /** PR #88/#94 Instagram publish contract v1 is agreed, Backend HTTP endpoint is not active yet. */
  contractStatusNote: string
  publishControl: AdActionControl
}

export interface AdLifecycleView {
  key: AdLifecycleKey
  label: string
  description: string
  tone: AdLifecycleTone
  /** Strictly true when job, workflow, channel, admission, or publish outcome is unknown. */
  isUnknown: boolean
  /** Blocks duplicate submission, arbitrary regeneration, and duplicate SNS publishing. */
  blocksDuplicateExecution: boolean
  reasonLabel: string | null
  channels: AdChannelView[]
  actions: {
    refreshStatus: { enabled: boolean; reason: string }
    submitNew: AdActionControl
    cancel: AdActionControl
    regenerate: AdActionControl
  }
  publish: AdPublishView
}

const CHANNEL_LABELS: Record<OwnerChannelName, string> = {
  sns: 'SNS 채널',
  landing: '랜딩 채널',
}

const CHANNEL_STATE_LABELS: Record<OwnerChannelState, string> = {
  queued: '대기 중',
  running: '이미지 생성·저장 중',
  processing: '이미지 생성·저장 중',
  stored: '저장 완료',
  failed: '실패',
  held: '검수 보류',
  cancelled: '취소됨',
  unknown: '결과 불명 (대조 필요)',
}

const REASON_CODE_LABELS: Record<string, string> = {
  RESULT_CONFIRMATION_PENDING: '외부 처리 결과를 확인하고 있습니다. 임의 재실행이나 중복 게시를 차단합니다.',
  REVIEW_REQUIRED: '자동 검수 기준에 따라 보류되었습니다. 확인이 필요합니다.',
  CHANNEL_FAILED: '채널 생성 또는 저장 중 오류가 발생했습니다.',
}

export function mapSafeReasonCode(reasonCode: string | null): string | null {
  if (!reasonCode) return null
  return REASON_CODE_LABELS[reasonCode] ?? '서버에서 확인이 필요한 상태로 분류되었습니다.'
}

function resolveLifecycleKey(job: OwnerAdJob | null, result: OwnerAdResult | null): AdLifecycleKey {
  const hasChannelUnknown = result?.channels.some(ch => ch.state === 'unknown') ?? false
  const isUnknown =
    result?.state === 'unknown'
    || result?.workflowState === 'unknown'
    || hasChannelUnknown
    || result?.admissionState === 'needs_reconciliation'
    || job?.state === 'needs_reconciliation'

  // Safety invariant: NEVER downgrade unknown to failed!
  if (isUnknown) return 'unknown'

  if (result?.state === 'stored') return 'stored'
  if (result?.state === 'cancelled' || result?.cancelRequested) return 'cancelled'
  if (result?.state === 'held' || result?.workflowState === 'held') return 'held'
  if (result?.state === 'partial') return 'partial'
  if (result?.state === 'failed' || result?.admissionState === 'failed' || job?.state === 'failed') return 'failed'

  if (result?.state === 'processing') {
    if (result.stage === 'image' || result.channels.some(ch => ch.state === 'running' || ch.state === 'processing')) {
      return 'imaging'
    }
    return 'generating'
  }
  if (job?.state === 'processing') return 'generating'
  return 'waiting'
}

const LIFECYCLE_PRESENTATION: Record<AdLifecycleKey, { label: string; description: string; tone: AdLifecycleTone }> = {
  waiting: {
    label: '접수 대기',
    description: '광고 작업이 서버에 접수되었습니다. 접수 완료는 광고 생성 완료를 뜻하지 않습니다.',
    tone: 'info',
  },
  generating: {
    label: '광고 생성 진행',
    description: '기획(Brief) 또는 게시글 문구(Post)를 생성하고 있습니다.',
    tone: 'loading',
  },
  imaging: {
    label: '채널별 이미지 생성 및 저장 진행',
    description: 'SNS·랜딩 채널별 이미지를 생성하고 비공개 저장소에 검증·저장하고 있습니다.',
    tone: 'loading',
  },
  held: {
    label: '검수 보류',
    description: '검수 보류 상태입니다. 자동 승인이나 게시를 진행하지 않습니다.',
    tone: 'warning',
  },
  partial: {
    label: '부분 성공',
    description: '일부 채널은 저장되었고 다른 채널은 실패·보류·취소 상태입니다. 채널별 허용 동작을 확인하세요.',
    tone: 'warning',
  },
  stored: {
    label: '생성 완료',
    description: '확정된 revision의 광고 문구와 이미지를 조회할 수 있습니다. SNS 게시와는 별도 단계입니다.',
    tone: 'success',
  },
  failed: {
    label: '실패',
    description: '광고 작업 처리에 실패했습니다. 자동 재시도를 수행하지 않으며 허용된 동작만 실행할 수 있습니다.',
    tone: 'error',
  },
  unknown: {
    label: '결과 불명 (대조 필요)',
    description: '외부 처리 결과가 확정되지 않았습니다. 일반 실패로 처리하지 않으며 중복 접수·임의 재생성·SNS 중복 게시를 차단합니다.',
    tone: 'locked',
  },
  cancelled: {
    label: '취소',
    description: '작업 취소가 요청되었거나 취소 완료된 상태입니다.',
    tone: 'info',
  },
}

function resolvePublishView(
  publishState: OwnerPublishContractState | null,
  result: OwnerAdResult | null,
  blocksDuplicateExecution: boolean,
  endpointReady = false,
): AdPublishView {
  const key: AdPublishKey = publishState ?? 'not_prepared'
  const allowedByBackend = Boolean(result?.allowedActions.includes('publish')) && !blocksDuplicateExecution && key !== 'unknown' && key !== 'published'

  const contractStatusNote = endpointReady
    ? 'Instagram 게시 API 연결됨 · 점주 수동 준비 및 If-Match 승인 필요'
    : 'Instagram 게시 계약(PR #88·#94 v1) 합의 완료 · Backend 게시 HTTP API 연동 대기 중 (실제 게시 미활성)'

  if (key === 'unknown') {
    return {
      key,
      label: '게시 결과 불명',
      description: 'Instagram 게시 응답을 확인하지 못했습니다. 자동 재게시와 중복 게시를 차단하고 /reconcile 대조 결과를 기다립니다.',
      tone: 'locked',
      contractStatusNote,
      publishControl: {
        allowedByBackend: false,
        endpointReady,
        enabled: false,
        reason: '게시 결과 불명 상태에서는 중복 게시를 차단합니다. 대조 확인이 필요합니다.',
      },
    }
  }
  if (key === 'published') {
    return {
      key,
      label: '게시 완료',
      description: '서비스 제공자 비즈니스 계정에 게시가 기록되었습니다.',
      tone: 'success',
      contractStatusNote,
      publishControl: {
        allowedByBackend: false,
        endpointReady,
        enabled: false,
        reason: '이미 게시 완료된 결과는 중복 게시하지 않습니다.',
      },
    }
  }
  if (key === 'prepared') {
    return {
      key,
      label: '게시 준비',
      description: 'Instagram 컨테이너가 준비되었습니다(만료 전 게시 확정 대기 · 자동 재전송 차단).',
      tone: 'info',
      contractStatusNote,
      publishControl: {
        allowedByBackend,
        endpointReady,
        enabled: allowedByBackend && endpointReady,
        reason: allowedByBackend && endpointReady
          ? '준비된 게시 내용을 확인하고 수동으로 승인·게시할 수 있습니다.'
          : allowedByBackend
            ? 'Backend 게시 실행 API 연결 후 활성화됩니다.'
            : '현재 상태에서는 게시를 실행할 수 없습니다.',
      },
    }
  }
  return {
    key: 'not_prepared',
    label: '게시 준비 전',
    description: endpointReady
      ? '생성 완료와 SNS 게시는 별도 단계입니다. 게시 자산 준비 및 prepare를 직접 실행해 주세요.'
      : '생성 완료와 SNS 게시는 별도 단계입니다. 게시 준비·실행 API는 아직 연결되지 않았습니다.',
    tone: 'info',
    contractStatusNote,
    publishControl: {
      allowedByBackend,
      endpointReady,
      enabled: allowedByBackend && endpointReady,
      reason: blocksDuplicateExecution
        ? '결과 불명 상태에서는 SNS 게시를 차단합니다.'
        : allowedByBackend && endpointReady
          ? '게시 준비를 시작할 수 있습니다.'
          : allowedByBackend
            ? 'Backend SNS 게시 HTTP API 연결 대기 중입니다.'
            : 'Backend가 게시 동작을 허용한 경우에만 활성화됩니다.',
    },
  }
}

export function resolveAdLifecycleView(
  job: OwnerAdJob | null,
  result: OwnerAdResult | null,
  explicitPublishState?: OwnerPublishContractState | null,
  options?: { publishEndpointReady?: boolean },
): AdLifecycleView {
  const key = resolveLifecycleKey(job, result)
  const publishState = explicitPublishState ?? result?.publishState ?? null
  const isUnknown = key === 'unknown' || publishState === 'unknown'
  const blocksDuplicateExecution = isUnknown

  const allowedSet = new Set(result?.allowedActions ?? [])
  const presentation = LIFECYCLE_PRESENTATION[key]

  const channels: AdChannelView[] = (result?.channels ?? []).map((ch: OwnerChannelStatus) => {
    const channelAllowsRetry = ch.allowedActions.includes('retry') && !blocksDuplicateExecution && ch.state !== 'unknown'
    return {
      channel: ch.channel,
      label: CHANNEL_LABELS[ch.channel],
      state: ch.state,
      stateLabel: CHANNEL_STATE_LABELS[ch.state],
      attempt: ch.attempt,
      reasonLabel: mapSafeReasonCode(ch.reasonCode),
      retryControl: {
        allowedByBackend: channelAllowsRetry,
        endpointReady: false,
        enabled: false,
        reason: blocksDuplicateExecution
          ? '결과 불명 상태에서는 채널 재시도를 차단합니다.'
          : channelAllowsRetry
            ? 'Backend 채널 재시도 HTTP API 연결 대기 중입니다.'
            : 'Backend가 이 채널의 재시도를 허용하지 않았습니다.',
      },
    }
  })

  const canCancelByBackend = allowedSet.has('cancel')
  const canRegenerateByBackend = allowedSet.has('regenerate') && !blocksDuplicateExecution
  const canSubmitNew = !blocksDuplicateExecution && (key === 'failed' || key === 'cancelled' || key === 'stored')

  const publish = resolvePublishView(publishState, result, blocksDuplicateExecution, options?.publishEndpointReady ?? false)

  return {
    key,
    label: presentation.label,
    description: presentation.description,
    tone: presentation.tone,
    isUnknown,
    blocksDuplicateExecution,
    reasonLabel: mapSafeReasonCode(result?.reasonCode ?? null),
    channels,
    actions: {
      refreshStatus: {
        enabled: true,
        reason: '같은 작업 ID로 최신 상태와 확정 결과를 조회합니다.',
      },
      submitNew: {
        allowedByBackend: canSubmitNew,
        endpointReady: false,
        enabled: false,
        reason: blocksDuplicateExecution
          ? '결과 불명(unknown) 상태에서는 중복 접수를 차단합니다.'
          : '새 광고 작업은 메뉴·영업 회차 선택 후 별도 접수로만 생성합니다.',
      },
      cancel: {
        allowedByBackend: canCancelByBackend,
        endpointReady: false,
        enabled: false,
        reason: canCancelByBackend
          ? 'Backend allowed_actions에 cancel이 포함되었으나 취소 HTTP API가 아직 연결되지 않았습니다.'
          : '현재 상태에서는 작업을 취소할 수 없습니다.',
      },
      regenerate: {
        allowedByBackend: canRegenerateByBackend,
        endpointReady: false,
        enabled: false,
        reason: blocksDuplicateExecution
          ? '결과 불명(unknown) 상태에서는 임의 재생성을 차단합니다.'
          : canRegenerateByBackend
            ? 'Backend 재생성 HTTP API 연결 대기 중입니다.'
            : 'Backend가 재생성을 허용하지 않았습니다.',
      },
    },
    publish,
  }
}
