import * as Clipboard from 'expo-clipboard'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Modal, Pressable, StyleSheet, Text, View } from 'react-native'
import {
  createRc2ResultReviewRequest,
  rc2ReviewFailure,
  type Rc2ReviewFailure,
  type Rc2ReviewOutcome,
} from '../../api/ownerRc2ResultReview'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { resolveAdLifecycleView, type AdLifecycleTone } from '../../features/ownerApi/adLifecycle'
import {
  isDevRc2ResultReviewEnabled,
  RC2_RESULT_ASSET_NAMES,
  RC2_RESULT_ASSETS,
  validateRc2QueryInput,
} from '../../features/ownerApi/rc2ResultReviewTarget'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerRc2ResultReview'>

type ActiveRc2Request = ReturnType<typeof createRc2ResultReviewRequest>

type Rc2ViewState =
  | { phase: 'loading'; accountId: string; attempt: number; signal: AbortSignal }
  | { phase: 'error'; accountId: string; attempt: number; signal: AbortSignal; failure: Rc2ReviewFailure }
  | { phase: 'loaded'; accountId: string; attempt: number; signal: AbortSignal; outcome: Rc2ReviewOutcome }

function badgeToneFromLifecycle(tone: AdLifecycleTone): 'orange' | 'green' | 'red' | 'gray' {
  if (tone === 'success') return 'green'
  if (tone === 'error' || tone === 'locked') return 'red'
  if (tone === 'warning' || tone === 'loading') return 'orange'
  return 'gray'
}

function formatByteSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

export function OwnerRc2ResultReviewScreen({ navigation }: Props) {
  const enabled = isDevRc2ResultReviewEnabled()
  const focused = useIsFocused()
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    backendOwnerLoading,
    backendOwnerError,
    refreshBackendOwnerStores,
  } = useAppState()

  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const [selectedStoreId, setSelectedStoreId] = useState('')
  const [jobIdInput, setJobIdInput] = useState('')
  const [expectedRevisionInput, setExpectedRevisionInput] = useState('')
  const [formError, setFormError] = useState('')
  const [viewState, setViewState] = useState<Rc2ViewState | null>(null)
  const [zoomUri, setZoomUri] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [copyFeedback, setCopyFeedback] = useState('')

  const activeRequestRef = useRef<ActiveRc2Request | null>(null)
  const attemptRef = useRef(0)
  const previousAccountIdRef = useRef<string | null>(accountId)

  const clearActiveResult = useCallback(() => {
    activeRequestRef.current?.cancel()
    activeRequestRef.current = null
    setZoomUri(null)
    setZoom(1)
    setCopyFeedback('')
    setViewState(null)
  }, [])

  // 계정 전환, 세션 만료, 화면 이탈, 언마운트 시 이전 결과·blob URL·입력 식별자 즉시 폐기
  useEffect(() => {
    if (previousAccountIdRef.current !== accountId) {
      previousAccountIdRef.current = accountId
      clearActiveResult()
      setSelectedStoreId('')
      setJobIdInput('')
      setExpectedRevisionInput('')
      setFormError('')
    }
  }, [accountId, clearActiveResult])

  useEffect(() => {
    if (!focused || !accountId || backendOwnerError === 'authentication') {
      clearActiveResult()
    }
  }, [accountId, backendOwnerError, clearActiveResult, focused])

  useEffect(() => {
    return () => {
      activeRequestRef.current?.cancel()
      activeRequestRef.current = null
    }
  }, [])

  // 권한 확인된 매장 목록과 선택 상태 동기화 (허용되지 않은 매장 선택 방지)
  useEffect(() => {
    if (backendOwnerStores.length === 0) {
      clearActiveResult()
      setSelectedStoreId('')
      return
    }
    if (backendOwnerStores.length === 1) {
      const onlyStore = backendOwnerStores[0]
      if (onlyStore) {
        if (selectedStoreId && selectedStoreId !== onlyStore.id) clearActiveResult()
        setSelectedStoreId(onlyStore.id)
      }
      return
    }
    if (selectedStoreId && !backendOwnerStores.some(store => store.id === selectedStoreId)) {
      clearActiveResult()
      setSelectedStoreId('')
    }
  }, [backendOwnerStores, clearActiveResult, selectedStoreId])

  const signIn = () => {
    clearActiveResult()
    navigation.replace('OwnerLogin', { intent: 'rc2-review' })
  }

  const copyField = async (label: string, text: string | null) => {
    if (!text || !accountId || !selectedStoreAuthorized || viewState?.phase !== 'loaded'
      || viewState.outcome.storeId !== selectedStoreId || viewState.outcome.status !== 'ready'
      || viewState.signal !== activeRequestRef.current?.signal || viewState.signal.aborted) return
    try {
      await Clipboard.setStringAsync(text)
      setCopyFeedback(`${label}을(를) 클립보드에 복사했습니다.`)
    } catch {
      setCopyFeedback(`${label} 복사에 실패했습니다.`)
    }
  }

  const runReadOnlyLookup = useCallback(() => {
    Keyboard.dismiss()
    if (!enabled || !accountId) return
    setFormError('')
    setCopyFeedback('')

    const allowedStore = backendOwnerStores.find(store => store.id === selectedStoreId)
    if (!allowedStore) {
      setFormError('권한이 확인된 매장을 선택해 주세요. 권한 없는 매장은 조회할 수 없습니다.')
      return
    }

    const validated = validateRc2QueryInput(allowedStore.id, jobIdInput, expectedRevisionInput)
    if (!validated.ok) {
      setFormError(validated.error)
      return
    }

    // 중복 요청 방지: 이전 조회가 남아 있으면 먼저 취소하고 blob URL을 폐기
    activeRequestRef.current?.cancel()
    const request = createRc2ResultReviewRequest()
    activeRequestRef.current = request
    const attempt = attemptRef.current + 1
    attemptRef.current = attempt
    setZoomUri(null)
    setZoom(1)
    setViewState({ phase: 'loading', accountId, attempt, signal: request.signal })

    void (async () => {
      const token = await getAccessToken()
      if (request.signal.aborted) return
      if (!token) {
        setViewState({ phase: 'error', accountId, attempt, signal: request.signal, failure: 'authentication' })
        return
      }
      const outcome = await request.load(
        validated.value.storeId,
        validated.value.jobId,
        validated.value.expectedRevision,
        token,
      )
      if (request.signal.aborted) return
      setViewState({ phase: 'loaded', accountId, attempt, signal: request.signal, outcome })
    })().catch((error) => {
      if (request.signal.aborted) return
      setViewState({
        phase: 'error',
        accountId,
        attempt,
        signal: request.signal,
        failure: rc2ReviewFailure(error),
      })
    })
  }, [accountId, backendOwnerStores, enabled, expectedRevisionInput, getAccessToken, jobIdInput, selectedStoreId])

  if (!enabled) {
    return (
      <AppScreen eyebrow="RC2 READ-ONLY REVIEW" title="RC2 결과 조회">
        <StatusView
          tone="locked"
          title="RC2 통합 시험 결과 조회를 사용할 수 없어요"
          description="이 화면은 개발·통합 시험 전용 설정(EXPO_PUBLIC_DEV_RC2_RESULT_REVIEW=1, Supabase 인증, Backend 점주 모드, 승인 웹 환경)에서만 열립니다."
        />
      </AppScreen>
    )
  }

  const selectedStoreAuthorized = backendOwnerStores.some(store => store.id === selectedStoreId)
  const activeView = focused && selectedStoreAuthorized && viewState?.accountId === accountId && viewState.attempt === attemptRef.current
    && (viewState.phase !== 'loaded' || viewState.outcome.storeId === selectedStoreId)
    && (viewState.phase === 'error' || !viewState.signal.aborted)
    ? viewState
    : null

  const isLoading = activeView?.phase === 'loading'
  const isAuthError = (activeView?.phase === 'error' && activeView.failure === 'authentication')
    || backendOwnerError === 'authentication'

  const renderLifecycleSummary = (outcome: Rc2ReviewOutcome) => {
    const lifecycle = resolveAdLifecycleView(null, outcome.result)
    const result = outcome.result
    return (
      <AppCard style={styles.section}>
        <View style={styles.rowBetween}>
          <Text accessibilityRole="header" style={styles.heading}>작업 및 채널 저장 상태 (읽기 전용)</Text>
          <StatusBadge label={lifecycle.label} tone={badgeToneFromLifecycle(lifecycle.tone)} />
        </View>
        <Text style={styles.body}>{lifecycle.description}</Text>
        <View style={styles.metaList}>
          <Text style={styles.meta}>• 상태(state): {result.state ?? 'null'} · 단계(stage): {result.stage ?? 'null'} · 접수 상태: {result.admissionState}</Text>
          <Text style={styles.meta}>• current_revision: {result.currentRevision ?? '없음'} · confirmed_revision: {result.confirmedRevision ?? '없음'}</Text>
          <Text style={styles.meta}>• 조회 매장 ID 일치 확인: {outcome.storeId}</Text>
          <Text style={styles.meta}>• 조회 작업 ID 일치 확인: {outcome.jobId}</Text>
          <Text style={styles.meta}>• 게시 상태: {lifecycle.publish.label} (실제 SNS 게시 미실행 · 읽기 전용)</Text>
        </View>
        {lifecycle.reasonLabel ? (
          <Text style={styles.warningNote}>사유 안내: {lifecycle.reasonLabel}</Text>
        ) : null}
        {lifecycle.isUnknown ? (
          <Text style={styles.dangerNote}>결과 불명(unknown) 상태입니다. 일반 실패로 처리하지 않으며 중복 접수·재생성·SNS 게시를 금지합니다.</Text>
        ) : null}
        {lifecycle.channels.length > 0 ? (
          <View style={styles.channelList}>
            <Text style={styles.subheading}>채널별 저장 상태</Text>
            {lifecycle.channels.map(channel => (
              <View key={channel.channel} style={styles.channelRow}>
                <View style={styles.rowBetween}>
                  <Text style={styles.channelLabel}>{channel.label} (시도 {channel.attempt}회)</Text>
                  <StatusBadge
                    label={channel.stateLabel}
                    tone={channel.state === 'stored' ? 'green' : channel.state === 'failed' || channel.state === 'unknown' ? 'red' : 'orange'}
                  />
                </View>
                {channel.reasonLabel ? <Text style={styles.meta}>{channel.reasonLabel}</Text> : null}
              </View>
            ))}
          </View>
        ) : (
          <Text style={styles.meta}>채널별 세부 상태 배열이 아직 포함되지 않았습니다.</Text>
        )}
      </AppCard>
    )
  }

  return (
    <AppScreen
      eyebrow="RC2 INTEGRATION · READ-ONLY"
      title="RC2 광고 결과 조회"
      subtitle="신규 광고 접수·생성·수정·게시 없이 기존 작업 ID의 확정 결과만 GET으로 확인합니다."
    >
      <AppCard style={styles.noticeCard}>
        <View style={styles.rowBetween}>
          <Text style={styles.noticeTitle}>읽기 전용 통합 시험 모드</Text>
          <StatusBadge label="GET ONLY" tone="green" />
        </View>
        <Text style={styles.noticeText}>
          이 화면은 기존 X-024 Archive 시연 경로와 완전히 분리되어 있으며, 진입부터 종료까지 POST·PUT·PATCH·DELETE 요청을 보내지 않습니다.
        </Text>
      </AppCard>

      {authPhase === 'restoring' || authPhase === 'signing-in' ? (
        <StatusView tone="loading" title="로그인 세션 확인 중" description="테스트 점주 인증 상태를 확인하고 있어요." />
      ) : !accountId || isAuthError ? (
        <StatusView
          tone="locked"
          title="테스트 점주 로그인이 필요해요"
          description="세션이 만료되었거나 로그인되어 있지 않습니다. 기존 이메일 OTP 또는 점주 계정으로 로그인해 주세요."
          actionLabel="점주 로그인"
          onAction={signIn}
        />
      ) : backendOwnerLoading ? (
        <StatusView tone="loading" title="권한 확인된 매장 조회 중" description="GET /owner/stores로 현재 계정의 활성 점주 권한 매장을 불러오고 있어요." />
      ) : backendOwnerError ? (
        <StatusView
          tone="error"
          title="권한 매장 목록을 불러오지 못했어요"
          description="네트워크 또는 서버 상태를 확인한 뒤 매장 권한을 다시 조회해 주세요."
          actionLabel="권한 매장 다시 조회"
          onAction={refreshBackendOwnerStores}
        />
      ) : backendOwnerStores.length === 0 ? (
        <StatusView
          tone="locked"
          title="조회 가능한 점주 권한 매장이 없어요"
          description="RC2 후보 매장에 대한 활성 점주 권한이 확인된 계정으로 로그인해야 조회할 수 있습니다."
          actionLabel="권한 매장 다시 조회"
          onAction={refreshBackendOwnerStores}
        />
      ) : (
        <>
          <AppCard style={styles.section}>
            <View style={styles.rowBetween}>
              <Text accessibilityRole="header" style={styles.heading}>1. 권한 확인 매장 선택</Text>
              <AppButton label="매장 새로고침" variant="ghost" style={styles.compactBtn} onPress={refreshBackendOwnerStores} />
            </View>
            <View style={styles.storeList}>
              {backendOwnerStores.map((store) => {
                const selected = store.id === selectedStoreId
                return (
                  <Pressable
                    key={store.id}
                    accessibilityRole="button"
                    accessibilityState={{ selected }}
                    onPress={() => { if (selectedStoreId !== store.id) clearActiveResult(); setSelectedStoreId(store.id); setFormError('') }}
                    style={[styles.storeOption, selected && styles.storeOptionSelected]}
                  >
                    <View style={styles.rowBetween}>
                      <Text style={styles.storeName}>{store.name}</Text>
                      <StatusBadge label={selected ? '선택됨' : '선택'} tone={selected ? 'green' : 'gray'} />
                    </View>
                    <Text style={styles.meta}>카테고리 {store.categoryCode} · store_id {store.id}</Text>
                  </Pressable>
                )
              })}
            </View>

            <Text accessibilityRole="header" style={styles.heading}>2. Backend 전달 작업 정보 입력</Text>
            <FormField
              label="Backend 작업 ID (job_id)"
              placeholder="예: 00000000-0000-0000-0000-000000000000"
              value={jobIdInput}
              autoCapitalize="none"
              autoCorrect={false}
              maxLength={36}
              editable={!isLoading}
              onChangeText={(text) => { clearActiveResult(); setJobIdInput(text); setFormError('') }}
              helper="Backend 담당자가 비공개로 전달한 단일 RC2 작업 UUID를 입력합니다."
            />
            <FormField
              label="예상 확정 revision"
              placeholder="예: 1"
              value={expectedRevisionInput}
              keyboardType="number-pad"
              maxLength={6}
              editable={!isLoading}
              onChangeText={(text) => { clearActiveResult(); setExpectedRevisionInput(text.replace(/[^0-9]/gu, '')); setFormError('') }}
              helper="실제 confirmed_revision이 이 값과 다르면 이전 결과를 성공으로 표시하지 않습니다."
            />
            {formError ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.errorText}>{formError}</Text> : null}

            <View style={styles.actionRow}>
              <AppButton
                label={isLoading ? '조회 중…' : '결과 조회 (읽기 전용)'}
                disabled={isLoading}
                onPress={runReadOnlyLookup}
                style={styles.flexBtn}
              />
              <AppButton
                label="새로고침"
                variant="secondary"
                disabled={isLoading || !selectedStoreId || !jobIdInput.trim() || !expectedRevisionInput.trim()}
                onPress={runReadOnlyLookup}
                style={styles.compactBtn}
              />
            </View>
          </AppCard>

          {isLoading ? (
            <StatusView
              tone="loading"
              title="RC2 결과와 이미지 3종 조회 중"
              description="확정 revision 일치 여부를 확인한 뒤 문구와 이미지 자산을 읽기 전용(GET)으로 불러오고 있어요."
            />
          ) : activeView?.phase === 'error' ? (
            activeView.failure === 'missing' ? (
              <StatusView
                tone="locked"
                title="이 작업 결과를 조회할 수 없어요 (403/404)"
                description="선택한 매장의 활성 점주 권한, 작업 ID, 또는 Backend 결과 조회 API 활성화 여부를 확인해 주세요."
                actionLabel="다시 조회"
                onAction={runReadOnlyLookup}
              />
            ) : activeView.failure === 'configuration' ? (
              <StatusView
                tone="error"
                title="결과 조회 환경 설정을 확인해 주세요"
                description="EXPO_PUBLIC_API_BASE_URL(HTTPS Gateway) 또는 개발 웹 설정이 올바르지 않습니다."
              />
            ) : (
              <StatusView
                tone="error"
                title={activeView.failure === 'unavailable' ? '결과 조회가 지연되거나 서버에 연결할 수 없어요 (503/네트워크)' : '결과 응답 형식을 확인하지 못했어요'}
                description="Mock 데이터로 자동 대체하지 않습니다. 네트워크·Gateway 상태를 확인한 뒤 수동으로 다시 조회해 주세요."
                actionLabel="수동 재조회"
                onAction={runReadOnlyLookup}
              />
            )
          ) : activeView?.phase === 'loaded' ? (
            <>
              {renderLifecycleSummary(activeView.outcome)}

              {activeView.outcome.status === 'unconfirmed' ? (
                <AppCard style={styles.warningCard}>
                  <View style={styles.rowBetween}>
                    <Text accessibilityRole="header" style={styles.heading}>확정 결과 미준비 (confirmed_result: null)</Text>
                    <StatusBadge label="미확정" tone="orange" />
                  </View>
                  <Text style={styles.body}>
                    아직 확정된 광고 결과가 등록되지 않았습니다. RC2 이미지 저장 성공과 점주 화면의 확정 결과 조회 성공은 별도로 판단합니다.
                  </Text>
                  <Text style={styles.meta}>
                    예상 revision: {activeView.outcome.expectedRevision} · 현재 confirmed_revision: {activeView.outcome.result.confirmedRevision ?? 'null'}
                  </Text>
                </AppCard>
              ) : activeView.outcome.status === 'revision-mismatch' ? (
                <AppCard style={styles.dangerCard}>
                  <View style={styles.rowBetween}>
                    <Text accessibilityRole="header" style={styles.heading}>확정 revision 불일치 — 이번 시험 결과로 판정 불가</Text>
                    <StatusBadge label="revision 불일치" tone="red" />
                  </View>
                  <Text style={styles.dangerNote}>
                    예상 확정 revision({activeView.outcome.expectedRevision})과 서버의 confirmed_revision({activeView.outcome.actualRevision ?? 'null'})이 일치하지 않습니다.
                    이전 revision의 문구·이미지를 이번 시험의 성공 결과로 표시하지 않습니다.
                  </Text>
                </AppCard>
              ) : (
                <>
                  <AppCard style={styles.section}>
                    <View style={styles.rowBetween}>
                      <Text accessibilityRole="header" style={styles.heading}>확정 revision 검증 요약</Text>
                      <StatusBadge
                        label={`revision ${activeView.outcome.confirmedRevision} 일치`}
                        tone={activeView.outcome.failedAssetCount === 0 && activeView.outcome.missingAssetCount === 0 ? 'green' : 'orange'}
                      />
                    </View>
                    <Text style={styles.meta}>• 예상 revision {activeView.outcome.expectedRevision} = confirmed_revision {activeView.outcome.confirmedRevision} (일치)</Text>
                    <Text style={styles.meta}>
                      • 이미지 조회 상태: 성공 {3 - activeView.outcome.failedAssetCount - activeView.outcome.missingAssetCount}건 · 실패 {activeView.outcome.failedAssetCount}건 · 미포함 {activeView.outcome.missingAssetCount}건
                    </Text>
                    {activeView.outcome.imageRevisionPinnedByPath ? (
                      <Text style={styles.meta}>• 이미지 GET 경로에 revision이 고정되어 있습니다.</Text>
                    ) : (
                      <Text style={styles.warningNote}>
                        주의: 현재 이미지 GET 경로(`/result/assets/{'{name}'}`)는 URL에 revision을 고정하지 않습니다.
                        이미지 조회 전·후 결과 재조회({activeView.outcome.revisionRecheckedAfterImages ? '완료' : '미실행'})로 revision 변경 없음을 교차 확인했으나, 경로 차원의 revision 고정 여부는 Backend 계약 확인이 필요합니다.
                      </Text>
                    )}
                  </AppCard>

                  {activeView.outcome.result.confirmedResult ? (
                    <>
                      <AppCard style={styles.section}>
                        <View style={styles.rowBetween}>
                          <Text accessibilityRole="header" style={styles.heading}>긴 SNS 게시글 (instagram_caption)</Text>
                          <AppButton
                            label="긴 게시글 복사"
                            variant="secondary"
                            style={styles.compactBtn}
                            onPress={() => void copyField('긴 SNS 게시글', activeView.outcome.result.confirmedResult?.caption ?? null)}
                          />
                        </View>
                        <Text selectable style={styles.body}>{activeView.outcome.result.confirmedResult.caption}</Text>
                      </AppCard>

                      <AppCard style={styles.section}>
                        <View style={styles.rowBetween}>
                          <Text accessibilityRole="header" style={styles.heading}>짧은 SNS 게시글 (short_post)</Text>
                          <AppButton
                            label="짧은 게시글 복사"
                            variant="secondary"
                            disabled={!activeView.outcome.result.confirmedResult.shortPost}
                            style={styles.compactBtn}
                            onPress={() => void copyField('짧은 SNS 게시글', activeView.outcome.result.confirmedResult?.shortPost ?? null)}
                          />
                        </View>
                        {activeView.outcome.result.confirmedResult.shortPost ? (
                          <Text selectable style={styles.body}>{activeView.outcome.result.confirmedResult.shortPost}</Text>
                        ) : (
                          <Text style={styles.unready}>
                            미준비 · 서버 응답의 short_post가 null이거나 누락되었습니다. 긴 게시글(instagram_caption)을 임의로 복제하지 않습니다.
                          </Text>
                        )}
                      </AppCard>

                      <AppCard style={styles.section}>
                        <View style={styles.rowBetween}>
                          <Text accessibilityRole="header" style={styles.heading}>해시태그 (hashtags)</Text>
                          <AppButton
                            label="해시태그 복사"
                            variant="ghost"
                            disabled={activeView.outcome.result.confirmedResult.hashtags.length === 0}
                            style={styles.compactBtn}
                            onPress={() => void copyField('해시태그', activeView.outcome.result.confirmedResult?.hashtags.join(' ') ?? null)}
                          />
                        </View>
                        <Text selectable style={styles.body}>
                          {activeView.outcome.result.confirmedResult.hashtags.length > 0
                            ? activeView.outcome.result.confirmedResult.hashtags.join(' ')
                            : '해시태그 없음'}
                        </Text>

                        <View style={styles.rowBetween}>
                          <Text accessibilityRole="header" style={styles.heading}>랜딩 소개 (landing_intro)</Text>
                          <AppButton
                            label="랜딩 소개 복사"
                            variant="ghost"
                            style={styles.compactBtn}
                            onPress={() => void copyField('랜딩 소개', activeView.outcome.result.confirmedResult?.landingIntro ?? null)}
                          />
                        </View>
                        <Text selectable style={styles.body}>{activeView.outcome.result.confirmedResult.landingIntro}</Text>
                        {copyFeedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{copyFeedback}</Text> : null}
                      </AppCard>

                      {RC2_RESULT_ASSET_NAMES.map((name) => {
                        const meta = RC2_RESULT_ASSETS[name]
                        const readyOutcome = activeView.outcome
                        if (readyOutcome.status !== 'ready') return null
                        const slot = readyOutcome.assets[name]
                        return (
                          <AppCard key={name} style={styles.section}>
                            <View style={styles.rowBetween}>
                              <Text accessibilityRole="header" style={styles.heading}>{meta.label}</Text>
                              <StatusBadge
                                label={slot.status === 'ready' ? '조회 완료' : slot.status === 'error' ? '조회 실패' : '응답 미포함'}
                                tone={slot.status === 'ready' ? 'green' : slot.status === 'error' ? 'red' : 'gray'}
                              />
                            </View>
                            {slot.status === 'ready' ? (
                              <>
                                <Pressable
                                  accessibilityRole="button"
                                  accessibilityLabel={`${meta.label} 확대 보기`}
                                  onPress={() => { setZoomUri(slot.uri); setZoom(1) }}
                                  style={styles.imageFrame}
                                >
                                  <Image
                                    accessibilityLabel={meta.label}
                                    accessible
                                    source={{ uri: slot.uri }}
                                    resizeMode="contain"
                                    style={[styles.image, { aspectRatio: meta.defaultAspectRatio }]}
                                    onError={() => {
                                      if (!readyOutcome.cancelForImage(slot.uri)) return
                                      setZoomUri(null)
                                      setViewState((current) =>
                                        current?.phase === 'loaded' && current.signal === activeView.signal
                                          ? { accountId: current.accountId, attempt: current.attempt, signal: current.signal, phase: 'error', failure: 'failed' }
                                          : current,
                                      )
                                    }}
                                  />
                                </Pressable>
                                <Text style={styles.meta}>{slot.contentType} · {formatByteSize(slot.byteLength)} · 탭하여 확대</Text>
                              </>
                            ) : (
                              <Text style={slot.status === 'error' ? styles.dangerNote : styles.unready}>{slot.message}</Text>
                            )}
                          </AppCard>
                        )
                      })}
                    </>
                  ) : null}
                </>
              )}
            </>
          ) : null}

          <Modal visible={Boolean(zoomUri)} animationType="fade" onRequestClose={() => setZoomUri(null)}>
            <View style={styles.fullscreen}>
              <View style={styles.zoomActions}>
                <AppButton label="닫기" variant="ghost" onPress={() => setZoomUri(null)} />
                <AppButton label="축소" variant="secondary" disabled={zoom <= 1} onPress={() => setZoom(v => Math.max(1, v - 0.5))} />
                <AppButton label={`${Math.round(zoom * 100)}%`} variant="ghost" onPress={() => setZoom(1)} />
                <AppButton label="확대" variant="secondary" disabled={zoom >= 3} onPress={() => setZoom(v => Math.min(3, v + 0.5))} />
              </View>
              {zoomUri ? (
                <Image
                  accessibilityLabel="RC2 결과 이미지 확대 보기"
                  source={{ uri: zoomUri }}
                  style={[styles.fullImage, { transform: [{ scale: zoom }] }]}
                  resizeMode="contain"
                  onError={() => {
                    const failedUri = zoomUri
                    setZoomUri(null)
                    if (activeView?.phase === 'loaded' && activeView.outcome.status === 'ready') {
                      if (!activeView.outcome.cancelForImage(failedUri)) return
                      setViewState((current) =>
                        current?.phase === 'loaded' && current.signal === activeView.signal
                          ? { accountId: current.accountId, attempt: current.attempt, signal: current.signal, phase: 'error', failure: 'failed' }
                          : current,
                      )
                    }
                  }}
                />
              ) : null}
            </View>
          </Modal>
        </>
      )}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  section: { gap: spacing.sm },
  noticeCard: { gap: spacing.xs, backgroundColor: '#F3F8F2', borderColor: '#C9DFC7' },
  noticeTitle: { color: colors.green, fontSize: 14, fontWeight: '900' },
  noticeText: { color: colors.brown, fontSize: 12, lineHeight: 18 },
  warningCard: { gap: spacing.sm, backgroundColor: '#FFF7E8', borderColor: '#E8CFA2' },
  dangerCard: { gap: spacing.sm, backgroundColor: '#FCE8E5', borderColor: '#EAB4AC' },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  heading: { color: colors.brown, fontSize: 15, fontWeight: '800' },
  subheading: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  body: { color: colors.brown, fontSize: 13, lineHeight: 21 },
  metaList: { gap: 4 },
  meta: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  unready: { color: colors.brownSoft, fontSize: 12, lineHeight: 19, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  warningNote: { color: '#7A4B00', fontSize: 12, lineHeight: 18, backgroundColor: '#FFF7E8', padding: spacing.sm, borderRadius: radius.sm },
  dangerNote: { color: colors.danger, fontSize: 12, lineHeight: 18, fontWeight: '700' },
  errorText: { color: colors.danger, fontSize: 12, fontWeight: '700' },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800' },
  storeList: { gap: spacing.xs },
  storeOption: { padding: spacing.sm, borderRadius: radius.md, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surface, gap: 4 },
  storeOptionSelected: { borderColor: colors.green, backgroundColor: '#F3F8F2' },
  storeName: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  channelList: { gap: spacing.xs, paddingTop: spacing.xs, borderTopWidth: 1, borderTopColor: colors.line },
  channelRow: { padding: spacing.sm, borderRadius: radius.sm, backgroundColor: colors.surface, gap: 4 },
  channelLabel: { color: colors.brown, fontSize: 12, fontWeight: '800' },
  actionRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  flexBtn: { flex: 1, minWidth: 160 },
  compactBtn: { minHeight: 36, paddingHorizontal: 12, paddingVertical: 6 },
  imageFrame: { width: '100%', maxWidth: 540, alignSelf: 'center', overflow: 'hidden', borderRadius: radius.md, backgroundColor: colors.surface },
  image: { width: '100%' },
  fullscreen: { flex: 1, justifyContent: 'center', backgroundColor: colors.brown, overflow: 'hidden' },
  fullImage: { width: '100%', height: '75%' },
  zoomActions: { position: 'absolute', zIndex: 2, top: 56, left: spacing.md, right: spacing.md, flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
})
