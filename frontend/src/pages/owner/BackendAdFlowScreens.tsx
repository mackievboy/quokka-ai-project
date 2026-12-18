import * as Clipboard from 'expo-clipboard'
import * as Crypto from 'expo-crypto'
import * as ImagePicker from 'expo-image-picker'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Modal, Platform, Pressable, Share, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { ApiClientError } from '../../api/client'
import {
  classifyOwnerManagementError,
  type OwnerManagementFailure,
  type OwnerSourceAsset,
  type OwnerSourceAssetImageSource,
} from '../../api/ownerManagement'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import {
  consentOwnerInstagramPublish,
  classifyOwnerInstagramError,
  fetchOwnerInstagramPublishAssetBlob,
  getOwnerInstagramConsentPreview,
  isOwnerInstagramPublicationPending,
  ownerInstagramPublishAssetImageSource,
  registerOwnerInstagramPublishAsset,
  getOwnerInstagramStatus,
  toOwnerPublishContractState,
  type OwnerInstagramAction,
  type OwnerInstagramFailure,
  type OwnerInstagramImageSource,
  type OwnerInstagramPreview,
  type OwnerInstagramConsentPreview,
} from '../../api/ownerInstagram'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import {
  classifyOwnerAdSubmissionFailure,
  createOwnerAdFlow,
  createOwnerExistingAdJobFlow,
  describeMenuUnavailability,
  describeSessionUnavailability,
  formatKstDateTime,
  formatKstSessionRange,
  isAdSessionSelectable,
  loadOwnerAdJobPage,
  loadOwnerBusinessSessionPage,
  loadOwnerMenuPage,
  ownerAdFailure,
  ownerAdStateLabel,
  validatedAdSelection,
  type OwnerAdJobFlow,
  type OwnerAdSubmissionFailure,
  type OwnerListErrorKind,
} from '../../features/ownerApi/adFlow'
import {
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  readAndNormalizePickedPhoto,
  type ManagedPreviewController,
  type PreparedJpegUploadAttempt,
} from '../../features/ownerApi/sourceJpegPicker'
import { resolveAdLifecycleView, type AdLifecycleTone } from '../../features/ownerApi/adLifecycle'
import type { OwnerAdJob, OwnerAdJobEvent, OwnerAdJobState, OwnerBusinessSession, OwnerMenu } from '../../api/ownerAdJobs'
import type { OwnerAdResult, OwnerResultAssetName } from '../../api/ownerAdResults'
import {
  createOwnerAdResultRequest,
  isAuthOrAccessRevocationError,
  OWNER_RESULT_ASSET_NAMES,
  type OwnerResultImageSource,
} from '../../api/ownerResultAssets'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type CreatorProps = NativeStackScreenProps<RootStackParamList, 'OwnerAdCreator'>
type ReviewProps = NativeStackScreenProps<RootStackParamList, 'BackendAdReview'>
type ProgressProps = NativeStackScreenProps<RootStackParamList, 'BackendAdJob'>
type HistoryProps = NativeStackScreenProps<RootStackParamList, 'BackendAdHistory'>

const OWNER_PAGE_LIMIT = 20

const ASSET_LABELS: Record<OwnerResultAssetName, string> = {
  sns_final: 'SNS 최종 이미지',
  app_thumbnail: '앱 썸네일',
  landing_image: '랜딩 이미지',
}

function lifecycleBadgeTone(tone: AdLifecycleTone): 'green' | 'orange' | 'red' | 'gray' {
  if (tone === 'success') return 'green'
  if (tone === 'error') return 'red'
  if (tone === 'warning' || tone === 'locked' || tone === 'loading') return 'orange'
  return 'gray'
}

function admissionBadgeTone(state: OwnerAdJobState): 'orange' | 'red' {
  return state === 'failed' ? 'red' : 'orange'
}

function shortRef(id: string): string {
  return id.slice(0, 8)
}

function mergeById<T extends { id: string }>(prev: readonly T[], incoming: readonly T[]): T[] {
  const seen = new Set(prev.map(item => item.id))
  const next = [...prev]
  for (const item of incoming) {
    if (!seen.has(item.id)) {
      seen.add(item.id)
      next.push(item)
    }
  }
  return next
}

function isRevocationErrorKind(kind: OwnerListErrorKind): boolean {
  return kind === 'auth' || kind === 'forbidden' || kind === 'not-found'
}

function summarizeJobMenus(job: OwnerAdJob): string {
  const featured = job.inputSnapshot.menus.find(menu => menu.id === job.inputSnapshot.featured_menu_id) ?? job.inputSnapshot.menus[0]
  const baseName = featured?.name ?? '메뉴 정보'
  const extra = job.inputSnapshot.menus.length - 1
  return extra > 0 ? `${baseName} 외 ${extra}개` : baseName
}

interface SectionError {
  kind: OwnerListErrorKind
  message: string
}

function AdStepHeader({ current }: { current: 1 | 2 | 3 }) {
  const steps = [
    { num: 1 as const, label: '내용 선택' },
    { num: 2 as const, label: '접수 확인' },
    { num: 3 as const, label: '제작 · 결과' },
  ]
  return (
    <View style={styles.stepBar}>
      {steps.map((step, index) => {
        const done = step.num < current
        const active = step.num === current
        return (
          <View key={step.num} style={styles.stepItemWrap}>
            <View style={styles.stepItem}>
              <View style={[styles.stepCircle, active && styles.stepCircleActive, done && styles.stepCircleDone]}>
                <Text style={[styles.stepNum, (active || done) && styles.stepNumActive]}>{done ? '✓' : step.num}</Text>
              </View>
              <Text style={[styles.stepLabel, active && styles.stepLabelActive, done && styles.stepLabelDone]}>{step.label}</Text>
            </View>
            {index < steps.length - 1 ? <View style={[styles.stepLine, done && styles.stepLineDone]} /> : null}
          </View>
        )
      })}
    </View>
  )
}

export function BackendAdCreatorScreen({ navigation }: CreatorProps) {
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const [storeId, setStoreId] = useState(
    selectedBackendStoreId && backendOwnerStores.some(store => store.id === selectedBackendStoreId)
      ? selectedBackendStoreId
      : (backendOwnerStores[0]?.id ?? ''),
  )
  const selectedStore = backendOwnerStores.find(store => store.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedStore)
  const activeContext = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const activeContextRef = useRef(activeContext)
  activeContextRef.current = activeContext

  const [menus, setMenus] = useState<OwnerMenu[]>([])
  const [menusNextAfter, setMenusNextAfter] = useState<string | null>(null)
  const [menusLoading, setMenusLoading] = useState(false)
  const [menusLoadingMore, setMenusLoadingMore] = useState(false)
  const [menusLoaded, setMenusLoaded] = useState(false)
  const [menusError, setMenusError] = useState<SectionError | null>(null)

  const [sessions, setSessions] = useState<OwnerBusinessSession[]>([])
  const [sessionsNextAfter, setSessionsNextAfter] = useState<string | null>(null)
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [sessionsLoadingMore, setSessionsLoadingMore] = useState(false)
  const [sessionsLoaded, setSessionsLoaded] = useState(false)
  const [sessionsError, setSessionsError] = useState<SectionError | null>(null)

  const [selectedMenuIds, setSelectedMenuIds] = useState<string[]>([])
  const [selectedFeaturedMenuId, setSelectedFeaturedMenuId] = useState('')
  const [selectedSessionId, setSelectedSessionId] = useState('')
  const [menuIds, setMenuIds] = useState('')
  const [featuredMenuId, setFeaturedMenuId] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [manualSourceAssetId, setManualSourceAssetId] = useState('')
  const [uploadedSourceAsset, setUploadedSourceAsset] = useState<OwnerSourceAsset | null>(null)
  const [sourceAssetContext, setSourceAssetContext] = useState('')
  const [sourcePreview, setSourcePreview] = useState<OwnerSourceAssetImageSource | null>(null)
  const [sourcePreviewRevision, setSourcePreviewRevision] = useState(0)
  const [sourcePreviewError, setSourcePreviewError] = useState('')
  const [sourceUploading, setSourceUploading] = useState(false)
  const [sourceError, setSourceError] = useState<OwnerManagementFailure | null>(null)
  const [canRetryPreparedSource, setCanRetryPreparedSource] = useState(false)
  const [mood, setMood] = useState('')
  const [promotion, setPromotion] = useState('')
  const [error, setError] = useState('')
  const [showRehearsalInput, setShowRehearsalInput] = useState(false)

  const menuAbortRef = useRef<AbortController | null>(null)
  const sessionAbortRef = useRef<AbortController | null>(null)
  const sourceAbortRef = useRef<AbortController | null>(null)
  const sourcePreviewRef = useRef<ManagedPreviewController | null>(null)
  const sourceUploadAttemptRef = useRef<PreparedJpegUploadAttempt | null>(null)
  const menuSeqRef = useRef(0)
  const sessionSeqRef = useRef(0)
  const sourceSeqRef = useRef(0)
  const allowManualRehearsal = (typeof __DEV__ !== 'undefined' && __DEV__) || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'

  const clearUploadedSourceState = (disposePreparedAttempt = true) => {
    sourceAbortRef.current?.abort()
    sourceAbortRef.current = null
    sourceSeqRef.current += 1
    sourcePreviewRef.current?.clear()
    if (disposePreparedAttempt) {
      sourceUploadAttemptRef.current?.dispose()
      sourceUploadAttemptRef.current = null
      setCanRetryPreparedSource(false)
    }
    setUploadedSourceAsset(null)
    setSourceAssetContext('')
    setSourcePreview(null)
    setSourcePreviewError('')
  }

  useEffect(() => {
    if (backendOwnerStores.length === 0) {
      setStoreId('')
      return
    }
    if (!storeId || !backendOwnerStores.some(store => store.id === storeId)) {
      setStoreId(backendOwnerStores[0]?.id ?? '')
    }
  }, [backendOwnerStores, storeId])

  const fetchMenuPage = async (targetStoreId: string, after?: string) => {
    const capturedContext = activeContextRef.current
    menuAbortRef.current?.abort()
    const controller = new AbortController()
    menuAbortRef.current = controller
    const seq = ++menuSeqRef.current
    const isAppend = after !== undefined
    if (isAppend) {
      setMenusLoadingMore(true)
    } else {
      setMenusLoading(true)
      setMenusError(null)
    }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== menuSeqRef.current || activeContextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearUploadedSourceState()
        setMenus([])
        setMenusNextAfter(null)
        setMenusLoaded(false)
        setSelectedMenuIds([])
        setSelectedFeaturedMenuId('')
        setMenusError({ kind: 'auth', message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const loaded = await loadOwnerMenuPage(
        targetStoreId,
        token,
        { limit: OWNER_PAGE_LIMIT, after, signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== menuSeqRef.current || activeContextRef.current !== capturedContext || loaded.status === 'cancelled') return
      if (loaded.status === 'error') {
        if (isRevocationErrorKind(loaded.kind)) {
          clearUploadedSourceState()
          setMenus([])
          setMenusNextAfter(null)
          setMenusLoaded(false)
          setSelectedMenuIds([])
          setSelectedFeaturedMenuId('')
        }
        setMenusError({ kind: loaded.kind, message: loaded.message })
        return
      }
      setMenusError(null)
      setMenusLoaded(true)
      setMenusNextAfter(loaded.nextAfter)
      setMenus((prev) => {
        const nextList = isAppend ? mergeById(prev, loaded.items) : [...loaded.items]
        if (!isAppend) {
          const selectable = nextList.filter(item => item.adSelectable)
          if (selectable.length === 1 && selectable[0]) {
            setSelectedMenuIds([selectable[0].id])
            setSelectedFeaturedMenuId(selectable[0].id)
          }
        }
        return nextList
      })
    } finally {
      if (seq === menuSeqRef.current) {
        if (menuAbortRef.current === controller) menuAbortRef.current = null
        setMenusLoading(false)
        setMenusLoadingMore(false)
      }
    }
  }

  const fetchSessionPage = async (targetStoreId: string, after?: string) => {
    const capturedContext = activeContextRef.current
    sessionAbortRef.current?.abort()
    const controller = new AbortController()
    sessionAbortRef.current = controller
    const seq = ++sessionSeqRef.current
    const isAppend = after !== undefined
    if (isAppend) {
      setSessionsLoadingMore(true)
    } else {
      setSessionsLoading(true)
      setSessionsError(null)
    }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== sessionSeqRef.current || activeContextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearUploadedSourceState()
        setSessions([])
        setSessionsNextAfter(null)
        setSessionsLoaded(false)
        setSelectedSessionId('')
        setSessionsError({ kind: 'auth', message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const loaded = await loadOwnerBusinessSessionPage(
        targetStoreId,
        token,
        { limit: OWNER_PAGE_LIMIT, after, signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== sessionSeqRef.current || activeContextRef.current !== capturedContext || loaded.status === 'cancelled') return
      if (loaded.status === 'error') {
        if (isRevocationErrorKind(loaded.kind)) {
          clearUploadedSourceState()
          setSessions([])
          setSessionsNextAfter(null)
          setSessionsLoaded(false)
          setSelectedSessionId('')
        }
        setSessionsError({ kind: loaded.kind, message: loaded.message })
        return
      }
      setSessionsError(null)
      setSessionsLoaded(true)
      setSessionsNextAfter(loaded.nextAfter)
      setSessions((prev) => {
        const nextList = isAppend ? mergeById(prev, loaded.items) : [...loaded.items]
        if (!isAppend) {
          const selectable = nextList.filter(isAdSessionSelectable)
          if (selectable.length === 1 && selectable[0]) {
            setSelectedSessionId(selectable[0].id)
          }
        }
        return nextList
      })
    } finally {
      if (seq === sessionSeqRef.current) {
        if (sessionAbortRef.current === controller) sessionAbortRef.current = null
        setSessionsLoading(false)
        setSessionsLoadingMore(false)
      }
    }
  }

  useEffect(() => {
    menuAbortRef.current?.abort()
    menuAbortRef.current = null
    sessionAbortRef.current?.abort()
    sessionAbortRef.current = null
    sourceAbortRef.current?.abort()
    sourceAbortRef.current = null
    sourcePreviewRef.current?.clear()
    sourceUploadAttemptRef.current?.dispose()
    sourceUploadAttemptRef.current = null
    menuSeqRef.current += 1
    sessionSeqRef.current += 1
    sourceSeqRef.current += 1

    setMenus([])
    setMenusNextAfter(null)
    setMenusLoading(false)
    setMenusLoadingMore(false)
    setMenusLoaded(false)
    setMenusError(null)

    setSessions([])
    setSessionsNextAfter(null)
    setSessionsLoading(false)
    setSessionsLoadingMore(false)
    setSessionsLoaded(false)
    setSessionsError(null)

    setSelectedMenuIds([])
    setSelectedFeaturedMenuId('')
    setSelectedSessionId('')
    setUploadedSourceAsset(null)
    setSourceAssetContext('')
    setSourcePreview(null)
    setSourcePreviewError('')
    setSourceUploading(false)
    setSourceError(null)
    setCanRetryPreparedSource(false)
    setError('')

    if (hasStoreAccess && storeId) {
      void fetchMenuPage(storeId)
      void fetchSessionPage(storeId)
    }

    return () => {
      menuAbortRef.current?.abort()
      menuAbortRef.current = null
      sessionAbortRef.current?.abort()
      sessionAbortRef.current = null
      sourceAbortRef.current?.abort()
      sourceAbortRef.current = null
      sourcePreviewRef.current?.clear()
      sourceUploadAttemptRef.current?.dispose()
      sourceUploadAttemptRef.current = null
      menuSeqRef.current += 1
      sessionSeqRef.current += 1
      sourceSeqRef.current += 1
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const executePreparedSourceUpload = async (attempt: PreparedJpegUploadAttempt) => {
    if (!storeId || !hasStoreAccess || sourceUploading) return
    const capturedContext = activeContextRef.current
    sourceAbortRef.current?.abort()
    const controller = new AbortController()
    sourceAbortRef.current = controller
    const seq = ++sourceSeqRef.current
    setSourceUploading(true)
    setSourceError(null)
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== sourceSeqRef.current || activeContextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setUploadedSourceAsset(null)
        setSourceAssetContext('')
        sourcePreviewRef.current?.clear()
        setSourcePreview(null)
        setSourcePreviewError('')
        setCanRetryPreparedSource(attempt.hasPreservedBytes)
        setSourceError({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      // Preserved converted JPEG bytes are reused identically across retries;
      // only the server-computed sha256 returned in created.item is stored.
      const created = await attempt.upload(token, { signal: controller.signal })
      if (controller.signal.aborted || seq !== sourceSeqRef.current || activeContextRef.current !== capturedContext) return
      sourcePreviewRef.current?.clear()
      setSourcePreview(null)
      setSourcePreviewError('')
      setUploadedSourceAsset(created.item)
      setSourceAssetContext(capturedContext)
      setSourceError(null)
      setCanRetryPreparedSource(false)
      sourceUploadAttemptRef.current = null
      if (!sourcePreviewRef.current) sourcePreviewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
      const preview = await sourcePreviewRef.current.load(storeId, created.item.id, token)
      if (!controller.signal.aborted && seq === sourceSeqRef.current && activeContextRef.current === capturedContext) {
        setSourcePreview(preview)
        setSourcePreviewRevision(rev => rev + 1)
        setSourcePreviewError(preview ? '' : '인증된 원본 JPEG 미리보기를 불러오지 못했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== sourceSeqRef.current || activeContextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '원본 JPEG 사진')
      if (classified.kind !== 'cancelled') {
        if (classified.backendCode === 'SOURCE_UPLOAD_EXPIRED' && attempt.hasPreservedBytes) {
          attempt.rotateKeyForExpiredReservation(`ad-source:${Crypto.randomUUID()}`)
        }
        if (classified.kind === 'auth' || classified.kind === 'forbidden' || classified.kind === 'not-found') {
          setUploadedSourceAsset(null)
          setSourceAssetContext('')
          sourcePreviewRef.current?.clear()
          setSourcePreview(null)
          setSourcePreviewError('')
          if (classified.kind === 'forbidden' || classified.kind === 'not-found') {
            attempt.dispose()
            if (sourceUploadAttemptRef.current === attempt) sourceUploadAttemptRef.current = null
          }
        }
        setCanRetryPreparedSource(attempt.hasPreservedBytes)
        setSourceError(classified)
      }
    } finally {
      if (seq === sourceSeqRef.current) {
        if (sourceAbortRef.current === controller) sourceAbortRef.current = null
        setSourceUploading(false)
      }
    }
  }

  const uploadAdSourceJpeg = async () => {
    if (!storeId || !hasStoreAccess || sourceUploading) return
    const capturedContext = activeContextRef.current
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (!permission.granted) {
      setSourceError({ kind: 'validation', fields: ['file'], message: '사진 라이브러리 권한이 필요합니다.' })
      return
    }
    const picked = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'],
      allowsEditing: false,
      quality: 1,
      exif: true,
    })
    if (picked.canceled || !picked.assets[0]?.uri) return
    if (activeContextRef.current !== capturedContext) return
    const asset = picked.assets[0]
    const exifOrientation = typeof asset.exif?.Orientation === 'number' ? asset.exif.Orientation : null

    sourceAbortRef.current?.abort()
    const convertController = new AbortController()
    sourceAbortRef.current = convertController
    const convertSeq = ++sourceSeqRef.current
    setSourceUploading(true)
    setSourceError(null)

    const normalized = await readAndNormalizePickedPhoto(asset.uri, {
      mimeHint: asset.mimeType ?? null,
      exifHintOrientation: exifOrientation,
      signal: convertController.signal,
    })

    if (convertController.signal.aborted || convertSeq !== sourceSeqRef.current || activeContextRef.current !== capturedContext) {
      if (normalized.ok) {
        void normalized.prepared.cleanupTempFile?.()
      }
      if (convertSeq === sourceSeqRef.current) {
        if (sourceAbortRef.current === convertController) sourceAbortRef.current = null
        setSourceUploading(false)
      }
      return
    }

    if (sourceAbortRef.current === convertController) sourceAbortRef.current = null
    setSourceUploading(false)

    if (!normalized.ok) {
      if (normalized.code === 'CANCELLED') return
      setSourceError({
        kind: 'validation',
        httpStatus: normalized.code === 'TOO_LARGE_AFTER_CONVERSION' ? 413 : 422,
        fields: ['file'],
        message: normalized.message,
      })
      return
    }
    sourceUploadAttemptRef.current?.dispose()
    const attempt = createPreparedJpegUploadAttempt(
      storeId,
      normalized.prepared,
      `ad-source:${Crypto.randomUUID()}`,
    )
    sourceUploadAttemptRef.current = attempt
    setCanRetryPreparedSource(true)
    await executePreparedSourceUpload(attempt)
  }

  const retryPreparedAdSourceJpeg = async () => {
    const existing = sourceUploadAttemptRef.current
    if (!existing || !existing.hasPreservedBytes) {
      await uploadAdSourceJpeg()
      return
    }
    await executePreparedSourceUpload(existing)
  }

  const toggleMenu = (menu: OwnerMenu) => {
    if (!menu.adSelectable) return
    setError('')
    setSelectedMenuIds((prev) => {
      if (prev.includes(menu.id)) {
        const nextList = prev.filter(item => item !== menu.id)
        if (selectedFeaturedMenuId === menu.id) setSelectedFeaturedMenuId(nextList[0] ?? '')
        return nextList
      }
      if (prev.length >= 10) return prev
      const nextList = [...prev, menu.id]
      if (!selectedFeaturedMenuId) setSelectedFeaturedMenuId(menu.id)
      return nextList
    })
  }

  const selectSession = (session: OwnerBusinessSession) => {
    if (!isAdSessionSelectable(session)) return
    setSelectedSessionId(session.id)
    setError('')
  }

  const proceedWith = (rawMenuIds: string, rawFeaturedId: string, rawSessionId: string, rawSourceAssetId?: string) => {
    Keyboard.dismiss()
    if (!hasOwnerAccess || !selectedStore) return
    try {
      const normalizedSourceId = rawSourceAssetId?.trim() ? rawSourceAssetId.trim() : undefined
      const input = validatedAdSelection(storeId, rawMenuIds, rawFeaturedId, rawSessionId, mood, promotion, normalizedSourceId)
      setError('')
      navigation.navigate('BackendAdReview', { backendSelection: { storeId, storeName: selectedStore.name, input, key: Crypto.randomUUID() } })
    } catch {
      setError('관리 매장과 실제 메뉴·영업 회차·원본 사진 식별자를 확인해 주세요.')
    }
  }

  const visibleUploadedSourceAsset = sourceAssetContext === activeContext ? uploadedSourceAsset : null
  const visibleSourcePreview = sourceAssetContext === activeContext ? sourcePreview : null

  const proceedWithLoadedSelection = () => {
    const selectableMenuIds = new Set(menus.filter(item => item.adSelectable).map(item => item.id))
    const selectedSession = sessions.find(item => item.id === selectedSessionId)
    if (selectedSession && !isAdSessionSelectable(selectedSession)) {
      const reason = describeSessionUnavailability(selectedSession)
      setError(reason?.includes('24시간 초과')
        ? '24시간을 초과하는 영업 회차는 광고에 사용할 수 없습니다. 24시간 이내의 확정 영업 회차를 선택해 주세요.'
        : '광고 선택이 가능한 영업 회차를 선택해 주세요.')
      return
    }
    const selectableSessionIds = new Set(sessions.filter(isAdSessionSelectable).map(item => item.id))
    if (
      selectedMenuIds.length === 0
      || !selectedMenuIds.every(id => selectableMenuIds.has(id))
      || !selectableMenuIds.has(selectedFeaturedMenuId)
      || !selectableSessionIds.has(selectedSessionId)
    ) {
      setError('광고 선택이 가능한 메뉴와 24시간 이내의 확정 영업 회차를 선택해 주세요.')
      return
    }
    proceedWith(selectedMenuIds.join(','), selectedFeaturedMenuId, selectedSessionId, visibleUploadedSourceAsset?.id)
  }

  const canSubmitSelection = Boolean(
    hasStoreAccess
    && selectedStore
    && selectedMenuIds.length > 0
    && selectedFeaturedMenuId
    && selectedSessionId,
  )

  return <AppScreen eyebrow="AD STUDIO" title="새 광고 만들기" subtitle="영업 회차와 메뉴, 사진을 고르면 홍보 콘텐츠를 준비해 드려요.">
    <AdStepHeader current={1} />

    <View style={styles.readinessBar}>
      <View style={[styles.readinessPill, selectedMenuIds.length > 0 && styles.readinessPillDone]}>
        <Text style={[styles.readinessText, selectedMenuIds.length > 0 && styles.readinessTextDone]}>
          {selectedMenuIds.length > 0 ? `✓ 메뉴 ${selectedMenuIds.length}개` : '메뉴 선택 필요'}
        </Text>
      </View>
      <View style={[styles.readinessPill, Boolean(selectedSessionId) && styles.readinessPillDone]}>
        <Text style={[styles.readinessText, Boolean(selectedSessionId) && styles.readinessTextDone]}>
          {selectedSessionId ? '✓ 영업 회차 선택됨' : '영업 회차 필요'}
        </Text>
      </View>
      <View style={[styles.readinessPill, Boolean(visibleUploadedSourceAsset) && styles.readinessPillDone]}>
        <Text style={[styles.readinessText, Boolean(visibleUploadedSourceAsset) && styles.readinessTextDone]}>
          {visibleUploadedSourceAsset ? '✓ 사진 첨부됨' : '사진 선택(옵션)'}
        </Text>
      </View>
    </View>

    {backendOwnerStores.length > 1 ? (
      <View style={styles.sectionCard}>
        <Text style={styles.sectionEyebrow}>매장 선택</Text>
        <View style={styles.chips}>
          {backendOwnerStores.map((store) => {
            const selected = storeId === store.id
            return (
              <Pressable
                key={store.id}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                onPress={() => {
                  setStoreId(store.id)
                  setSelectedBackendStoreId(store.id)
                }}
                style={[styles.storeChip, selected && styles.storeChipSelected]}
              >
                <Text style={[styles.storeChipText, selected && styles.storeChipTextSelected]}>{store.name}</Text>
              </Pressable>
            )
          })}
        </View>
      </View>
    ) : selectedStore ? (
      <View style={styles.singleStoreStrip}>
        <Text style={styles.singleStoreLabel}>대상 매장</Text>
        <Text style={styles.singleStoreName}>{selectedStore.name}</Text>
      </View>
    ) : null}

    <View style={styles.sectionCard}>
      <View style={styles.rowBetween}>
        <View style={styles.stepSectionTitleRow}>
          <View style={styles.stepNumBadge}><Text style={styles.stepNumBadgeText}>01</Text></View>
          <Text style={styles.heading}>홍보할 메뉴</Text>
        </View>
        <Pressable
          accessibilityRole="button"
          disabled={!hasStoreAccess || menusLoading || menusLoadingMore}
          onPress={() => { if (storeId) void fetchMenuPage(storeId) }}
          style={styles.inlineRefreshBtn}
        >
          <Text style={styles.inlineRefreshText}>새로고침</Text>
        </Pressable>
      </View>
      <Text style={styles.sectionLead}>광고에 소개할 메뉴를 최대 10개까지 선택해 주세요.</Text>

      {menusLoading ? (
        <StatusView tone="loading" title="메뉴를 불러오는 중이에요" description="매장에 등록된 메뉴 목록을 확인하고 있습니다." />
      ) : null}

      {menusError ? (
        <StatusView
          tone={isRevocationErrorKind(menusError.kind) ? 'locked' : 'error'}
          title={
            menusError.kind === 'auth'
              ? '로그인이 만료되었어요'
              : menusError.kind === 'unavailable'
                ? '메뉴 조회가 잠시 지연되고 있어요'
                : menusError.kind === 'invalid-query'
                  ? '메뉴 목록을 처음부터 다시 불러와 주세요'
                  : '메뉴 목록을 불러오지 못했어요'
          }
          description={menusError.message}
          actionLabel={
            menusError.kind === 'auth'
              ? '다시 로그인'
              : menusError.kind === 'invalid-query'
                ? '처음부터 다시 불러오기'
                : '메뉴 다시 조회'
          }
          onAction={
            menusError.kind === 'auth'
              ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
              : () => { if (storeId) void fetchMenuPage(storeId) }
          }
        />
      ) : null}

      {!menusLoading && menusLoaded && !menusError && menus.length === 0 ? (
        <StatusView tone="empty" title="등록된 메뉴가 없어요" description="메뉴 탭에서 먼저 메뉴를 등록한 뒤 다시 조회해 주세요." />
      ) : null}

      <View style={styles.optionList}>
        {menus.map((menu) => {
          const selected = selectedMenuIds.includes(menu.id)
          const featured = selectedFeaturedMenuId === menu.id
          const unavailableReason = describeMenuUnavailability(menu)
          const disabled = !menu.adSelectable
          return (
            <Pressable
              key={menu.id}
              accessibilityRole="button"
              accessibilityState={{ selected: !disabled && selected, disabled }}
              disabled={disabled}
              onPress={() => toggleMenu(menu)}
              style={[styles.optionCard, !disabled && selected && styles.optionCardSelected, disabled && styles.disabledOption]}
            >
              <View style={[styles.checkCircle, !disabled && selected && styles.checkCircleSelected, disabled && styles.checkCircleDisabled]}>
                {!disabled && selected ? <Text style={styles.checkMark}>✓</Text> : null}
              </View>
              <View style={styles.optionBody}>
                <View style={styles.rowBetween}>
                  <Text style={styles.optionTitle}>{menu.name}</Text>
                  {disabled ? (
                    <StatusBadge tone="gray" label={unavailableReason ?? '선택 불가'} />
                  ) : featured ? (
                    <StatusBadge tone="orange" label="대표 메뉴" />
                  ) : null}
                </View>
                <Text style={styles.optionSub}>
                  {menu.price !== null ? `${menu.price.toLocaleString('ko-KR')}원` : '가격 미입력'}
                </Text>
              </View>
            </Pressable>
          )
        })}
      </View>

      {menusNextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="메뉴 더 불러오기"
          loading={menusLoadingMore}
          disabled={!hasStoreAccess || menusLoading || menusLoadingMore}
          onPress={() => { if (storeId && menusNextAfter) void fetchMenuPage(storeId, menusNextAfter) }}
        />
      ) : null}

      {selectedMenuIds.length > 1 ? (
        <View style={styles.featuredBox}>
          <Text style={styles.subHeading}>대표 메뉴 지정</Text>
          <Text style={styles.small}>광고 이미지와 문구에서 가장 강조할 메뉴 1개를 골라주세요.</Text>
          <View style={styles.chips}>
            {selectedMenuIds.map((id) => {
              const found = menus.find(item => item.id === id)
              return <Chip key={id} label={found?.name ?? shortRef(id)} selected={selectedFeaturedMenuId === id} onPress={() => setSelectedFeaturedMenuId(id)} />
            })}
          </View>
        </View>
      ) : null}
    </View>

    <View style={styles.sectionCard}>
      <View style={styles.rowBetween}>
        <View style={styles.stepSectionTitleRow}>
          <View style={styles.stepNumBadge}><Text style={styles.stepNumBadgeText}>02</Text></View>
          <Text style={styles.heading}>영업 회차 선택</Text>
        </View>
        <Pressable
          accessibilityRole="button"
          disabled={!hasStoreAccess || sessionsLoading || sessionsLoadingMore}
          onPress={() => { if (storeId) void fetchSessionPage(storeId) }}
          style={styles.inlineRefreshBtn}
        >
          <Text style={styles.inlineRefreshText}>새로고침</Text>
        </Pressable>
      </View>
      <Text style={styles.sectionLead}>24시간 이내의 확정된 영업 회차만 선택할 수 있어요.</Text>

      {sessionsLoading ? (
        <StatusView tone="loading" title="영업 회차를 불러오는 중이에요" description="등록된 영업 일정을 확인하고 있습니다." />
      ) : null}

      {sessionsError ? (
        <StatusView
          tone={isRevocationErrorKind(sessionsError.kind) ? 'locked' : 'error'}
          title={
            sessionsError.kind === 'auth'
              ? '로그인이 만료되었어요'
              : sessionsError.kind === 'unavailable'
                ? '영업 회차 조회가 일시 불가 상태예요 (503)'
                : sessionsError.kind === 'invalid-query'
                  ? '영업 회차를 처음부터 다시 불러와 주세요'
                  : '영업 회차 목록을 불러오지 못했어요'
          }
          description={sessionsError.message}
          actionLabel={
            sessionsError.kind === 'auth'
              ? '다시 로그인'
              : sessionsError.kind === 'invalid-query'
                ? '처음부터 다시 불러오기'
                : '영업 회차 다시 조회'
          }
          onAction={
            sessionsError.kind === 'auth'
              ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
              : () => { if (storeId) void fetchSessionPage(storeId) }
          }
        />
      ) : null}

      {!sessionsLoading && sessionsLoaded && !sessionsError && sessions.length === 0 ? (
        <StatusView tone="empty" title="등록된 영업 회차가 없어요" description="영업 일정을 먼저 등록한 뒤 다시 조회해 주세요." />
      ) : null}

      <View style={styles.optionList}>
        {sessions.map((session) => {
          const selected = selectedSessionId === session.id
          const unavailableReason = describeSessionUnavailability(session)
          const disabled = !isAdSessionSelectable(session)
          return (
            <Pressable
              key={session.id}
              accessibilityRole="button"
              accessibilityState={{ selected: !disabled && selected, disabled }}
              disabled={disabled}
              onPress={() => selectSession(session)}
              style={[styles.optionCard, !disabled && selected && styles.optionCardSelected, disabled && styles.disabledOption]}
            >
              <View style={[styles.radioCircle, !disabled && selected && styles.radioCircleSelected, disabled && styles.checkCircleDisabled]}>
                {!disabled && selected ? <View style={styles.radioDot} /> : null}
              </View>
              <View style={styles.optionBody}>
                <View style={styles.rowBetween}>
                  <Text style={styles.optionTitle}>{session.placeName ?? '장소 미지정'}</Text>
                  {disabled ? (
                    <StatusBadge tone="gray" label={unavailableReason ?? '선택 불가'} />
                  ) : selected ? (
                    <StatusBadge tone="green" label="선택됨" />
                  ) : null}
                </View>
                <Text style={styles.optionSub}>{formatKstSessionRange(session.startAt, session.endAt, session.earlyEndAt)}</Text>
              </View>
            </Pressable>
          )
        })}
      </View>

      {sessionsNextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="영업 회차 더 불러오기"
          loading={sessionsLoadingMore}
          disabled={!hasStoreAccess || sessionsLoading || sessionsLoadingMore}
          onPress={() => { if (storeId && sessionsNextAfter) void fetchSessionPage(storeId, sessionsNextAfter) }}
        />
      ) : null}
    </View>

    <View style={styles.sectionCard}>
      <View style={styles.rowBetween}>
        <View style={styles.stepSectionTitleRow}>
          <View style={styles.stepNumBadge}><Text style={styles.stepNumBadgeText}>03</Text></View>
          <Text style={styles.heading}>광고 사진</Text>
        </View>
        <StatusBadge tone={visibleUploadedSourceAsset ? 'green' : 'gray'} label={visibleUploadedSourceAsset ? '첨부 완료' : '선택 사항'} />
      </View>
      <Text style={styles.sectionLead}>사진을 고르면 방향과 크기를 자동으로 맞춰 준비해 드려요.</Text>
      {visibleSourcePreview ? (
        <View style={styles.photoPreviewFrame}>
          <Image
            key={`${visibleUploadedSourceAsset?.id ?? 'none'}:${sourcePreviewRevision}`}
            source={visibleSourcePreview}
            style={styles.resultImage}
            onError={() => {
              sourcePreviewRef.current?.clear()
              setSourcePreview(null)
              setSourcePreviewError('업로드한 사진 미리보기를 표시하지 못했습니다. 사진이 교체되었거나 권한이 만료되었을 수 있습니다.')
            }}
          />
        </View>
      ) : (
        <Pressable
          accessibilityRole="button"
          disabled={!hasStoreAccess || sourceUploading}
          onPress={() => void uploadAdSourceJpeg()}
          style={styles.photoDropzone}
        >
          <Text style={styles.photoDropTitle}>{sourceUploading ? '사진을 준비하고 있어요…' : '눌러서 광고 사진 선택'}</Text>
          <Text style={styles.photoDropSub}>사진을 첨부하지 않아도 문구와 기본 이미지로 진행할 수 있어요.</Text>
        </Pressable>
      )}
      {sourcePreviewError ? <Text style={styles.error}>{sourcePreviewError}</Text> : null}
      {visibleUploadedSourceAsset ? (
        <Text style={styles.feedback}>
          사진 준비 완료 · {visibleUploadedSourceAsset.width}×{visibleUploadedSourceAsset.height} · {(visibleUploadedSourceAsset.byteLength / 1024).toFixed(1)}KB
        </Text>
      ) : null}
      {sourceError ? (
        <StatusView
          tone={sourceError.kind === 'auth' || sourceError.kind === 'forbidden' || sourceError.kind === 'not-found' ? 'locked' : 'error'}
          title={sourceError.kind === 'auth' ? '로그인이 만료되었어요' : '사진 업로드에 실패했어요'}
          description={sourceError.message}
          actionLabel={
            sourceError.kind === 'auth'
              ? '다시 로그인'
              : canRetryPreparedSource
                ? '업로드 다시 시도'
                : '사진 다시 선택'
          }
          onAction={
            sourceError.kind === 'auth'
              ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
              : canRetryPreparedSource
                ? () => void retryPreparedAdSourceJpeg()
                : () => void uploadAdSourceJpeg()
          }
        />
      ) : null}
      {visibleUploadedSourceAsset || sourceUploading ? (
        <View style={styles.chips}>
          <AppButton style={styles.halfButton} variant="secondary" label={sourceUploading ? '사진 업로드 중…' : '사진 다시 선택'} loading={sourceUploading} disabled={!hasStoreAccess || sourceUploading} onPress={() => void uploadAdSourceJpeg()} />
          {visibleUploadedSourceAsset ? (
            <AppButton style={styles.halfButton} variant="ghost" label="사진 해제" disabled={sourceUploading} onPress={() => { clearUploadedSourceState(true); setSourceError(null) }} />
          ) : null}
        </View>
      ) : null}
    </View>

    <View style={styles.sectionCard}>
      <View style={styles.stepSectionTitleRow}>
        <View style={styles.stepNumBadge}><Text style={styles.stepNumBadgeText}>04</Text></View>
        <Text style={styles.heading}>분위기 · 프로모션</Text>
      </View>
      <FormField label="광고 분위기" optional value={mood} onChangeText={setMood} maxLength={20} placeholder="예: 따뜻하고 활기찬 야시장 느낌" helper={`${Array.from(mood.trim()).length}/20자`} />
      <FormField label="프로모션" optional value={promotion} onChangeText={setPromotion} maxLength={100} placeholder="예: 오픈 기념 2,000원 할인" helper={`${Array.from(promotion.trim()).length}/100자`} />
      {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
    </View>

    <View style={styles.ctaStack}>
      <AppButton
        label="접수 내용 확인"
        disabled={!canSubmitSelection || sourceUploading}
        onPress={proceedWithLoadedSelection}
      />
      <View style={styles.secondaryLinksRow}>
        <Pressable accessibilityRole="button" onPress={() => navigation.navigate('BackendAdHistory', storeId ? { initialStoreId: storeId } : undefined)} style={styles.secondaryLinkBtn}>
          <Text style={styles.secondaryLinkText}>광고 이력 보기</Text>
        </Pressable>
        <Pressable accessibilityRole="button" onPress={() => { Keyboard.dismiss(); navigation.goBack() }} style={styles.secondaryLinkBtn}>
          <Text style={styles.secondaryLinkText}>돌아가기</Text>
        </Pressable>
      </View>
    </View>

    {allowManualRehearsal ? <AppButton variant="ghost" label={showRehearsalInput ? '개발·리허설용 식별자 입력 접기' : '개발·리허설용 식별자 직접 입력 열기'} onPress={() => setShowRehearsalInput(value => !value)} /> : null}
    {allowManualRehearsal && showRehearsalInput ? <>
      <AppCard style={styles.form}>
        <Text style={styles.heading}>개발·리허설용 직접 접수</Text>
        <Text style={styles.small}>등록된 식별자만 사용합니다. 이름이나 예시 값을 식별자로 대체하지 않습니다.</Text>
        <FormField label="메뉴 식별자 (여러 개는 쉼표로 구분)" value={menuIds} onChangeText={setMenuIds} autoCapitalize="none" />
        <FormField label="대표 메뉴 식별자" value={featuredMenuId} onChangeText={setFeaturedMenuId} autoCapitalize="none" />
        <FormField label="영업 회차 식별자" value={sessionId} onChangeText={setSessionId} autoCapitalize="none" />
        <FormField label="원본 사진 자산 식별자 (source_asset_id)" optional value={manualSourceAssetId} onChangeText={setManualSourceAssetId} autoCapitalize="none" />
        <FormField label="광고 분위기" optional value={mood} onChangeText={setMood} maxLength={20} helper={`${Array.from(mood.trim()).length}/20자`} />
        <FormField label="프로모션" optional value={promotion} onChangeText={setPromotion} maxLength={100} helper={`${Array.from(promotion.trim()).length}/100자`} />
        {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
      </AppCard>
      <AppButton label="직접 입력으로 접수 내용 확인" disabled={!hasOwnerAccess || !selectedStore} onPress={() => proceedWith(menuIds, featuredMenuId, sessionId, manualSourceAssetId || visibleUploadedSourceAsset?.id)} />
    </> : null}
  </AppScreen>
}

export function BackendAdHistoryScreen({ navigation, route }: HistoryProps) {
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const initialStoreId = requestedStoreId && backendOwnerStores.some(store => store.id === requestedStoreId)
    ? requestedStoreId
    : (selectedBackendStoreId && backendOwnerStores.some(store => store.id === selectedBackendStoreId)
      ? selectedBackendStoreId
      : (backendOwnerStores[0]?.id ?? ''))

  const [storeId, setStoreId] = useState(initialStoreId)
  const selectedStore = backendOwnerStores.find(store => store.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedStore)
  const activeContext = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const activeContextRef = useRef(activeContext)
  activeContextRef.current = activeContext

  const [jobs, setJobs] = useState<OwnerAdJob[]>([])
  const [nextAfter, setNextAfter] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<SectionError | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)

  useEffect(() => {
    if (backendOwnerStores.length === 0) {
      setStoreId('')
      return
    }
    if (!storeId || !backendOwnerStores.some(store => store.id === storeId)) {
      setStoreId(backendOwnerStores[0]?.id ?? '')
    }
  }, [backendOwnerStores, storeId])

  const fetchJobPage = async (targetStoreId: string, after?: string) => {
    const capturedContext = activeContextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    const isAppend = after !== undefined
    if (isAppend) {
      setLoadingMore(true)
    } else {
      setLoading(true)
      setError(null)
    }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || activeContextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setJobs([])
        setNextAfter(null)
        setLoaded(false)
        setError({ kind: 'auth', message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const result = await loadOwnerAdJobPage(
        targetStoreId,
        token,
        { limit: OWNER_PAGE_LIMIT, after, signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== seqRef.current || activeContextRef.current !== capturedContext || result.status === 'cancelled') return
      if (result.status === 'error') {
        if (isRevocationErrorKind(result.kind)) {
          setJobs([])
          setNextAfter(null)
          setLoaded(false)
        }
        setError({ kind: result.kind, message: result.message })
        return
      }
      setError(null)
      setLoaded(true)
      setNextAfter(result.nextAfter)
      setJobs(prev => (isAppend ? mergeById(prev, result.items) : [...result.items]))
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    setJobs([])
    setNextAfter(null)
    setLoading(false)
    setLoadingMore(false)
    setLoaded(false)
    setError(null)

    if (hasStoreAccess && storeId) {
      void fetchJobPage(storeId)
    }

    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  return (
    <AppScreen eyebrow="AD HISTORY" title="광고 이력" subtitle="접수한 광고의 진행 상태와 완성된 결과를 최신순으로 확인할 수 있어요.">
      {backendOwnerStores.length > 1 ? (
        <View style={styles.sectionCard}>
          <View style={styles.rowBetween}>
            <Text style={styles.sectionEyebrow}>매장 선택</Text>
            <Pressable accessibilityRole="button" disabled={!hasStoreAccess || loading || loadingMore} onPress={() => { if (storeId) void fetchJobPage(storeId) }} style={styles.inlineRefreshBtn}>
              <Text style={styles.inlineRefreshText}>새로고침</Text>
            </Pressable>
          </View>
          <View style={styles.chips}>
            {backendOwnerStores.map((store) => {
              const selected = storeId === store.id
              return (
                <Pressable
                  key={store.id}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  onPress={() => {
                    setStoreId(store.id)
                    setSelectedBackendStoreId(store.id)
                  }}
                  style={[styles.storeChip, selected && styles.storeChipSelected]}
                >
                  <Text style={[styles.storeChipText, selected && styles.storeChipTextSelected]}>{store.name}</Text>
                </Pressable>
              )
            })}
          </View>
        </View>
      ) : (
        <View style={styles.rowBetween}>
          <Text style={styles.subHeading}>{selectedStore?.name ?? '내 매장'}</Text>
          <Pressable accessibilityRole="button" disabled={!hasStoreAccess || loading || loadingMore} onPress={() => { if (storeId) void fetchJobPage(storeId) }} style={styles.inlineRefreshBtn}>
            <Text style={styles.inlineRefreshText}>새로고침</Text>
          </Pressable>
        </View>
      )}

      {loading ? (
        <StatusView tone="loading" title="광고 이력을 불러오는 중이에요" description="매장의 광고 접수 내역을 확인하고 있습니다." />
      ) : null}

      {error ? (
        <StatusView
          tone={isRevocationErrorKind(error.kind) ? 'locked' : 'error'}
          title={
            error.kind === 'auth'
              ? '로그인이 만료되었어요'
              : error.kind === 'unavailable'
                ? '이력 조회가 잠시 지연되고 있어요'
                : error.kind === 'invalid-query'
                  ? '이력을 처음부터 다시 불러와 주세요'
                  : '광고 이력을 불러오지 못했어요'
          }
          description={error.message}
          actionLabel={
            error.kind === 'auth'
              ? '다시 로그인'
              : error.kind === 'invalid-query'
                ? '처음부터 다시 불러오기'
                : '다시 조회'
          }
          onAction={
            error.kind === 'auth'
              ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
              : () => { if (storeId) void fetchJobPage(storeId) }
          }
        />
      ) : null}

      {!loading && loaded && !error && jobs.length === 0 ? (
        <StatusView
          tone="empty"
          title="아직 접수한 광고가 없어요"
          description="새 광고를 접수하면 이곳에서 진행 상태와 완성된 결과를 확인할 수 있어요."
          actionLabel="새 광고 만들기"
          onAction={() => navigation.navigate('OwnerAdCreator')}
        />
      ) : null}

      {jobs.map((job) => (
        <Pressable
          key={job.id}
          accessibilityRole="button"
          accessibilityLabel={`광고 작업 상세 보기 · ${summarizeJobMenus(job)} · ${ownerAdStateLabel[job.state]}`}
          onPress={() => {
            if (!selectedStore) return
            navigation.navigate('BackendAdJob', {
              storeId: selectedStore.id,
              storeName: selectedStore.name,
              existingJob: job,
            })
          }}
          style={styles.historyCard}
        >
          <View style={styles.rowBetween}>
            <Text numberOfLines={1} style={styles.optionTitle}>{summarizeJobMenus(job)}</Text>
            <StatusBadge tone={admissionBadgeTone(job.state)} label={`접수 · ${ownerAdStateLabel[job.state]}`} />
          </View>
          <Text style={styles.optionSub}>
            {formatKstSessionRange(job.inputSnapshot.session.start_at, job.inputSnapshot.session.end_at)}
            {job.inputSnapshot.session.place_name ? ` · ${job.inputSnapshot.session.place_name}` : ''}
          </Text>
          {job.inputSnapshot.mood || job.inputSnapshot.promotion ? (
            <View style={styles.chips}>
              {job.inputSnapshot.mood ? <View style={styles.softTag}><Text style={styles.softTagText}>{job.inputSnapshot.mood}</Text></View> : null}
              {job.inputSnapshot.promotion ? <Text numberOfLines={1} style={styles.small}>{job.inputSnapshot.promotion}</Text> : null}
            </View>
          ) : null}
          <View style={styles.historyFooter}>
            <Text style={styles.small}>접수 {formatKstDateTime(job.createdAt)}</Text>
            <Text style={styles.inlineRefreshText}>상세 · 결과 보기 ›</Text>
          </View>
        </Pressable>
      ))}

      {nextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="이전 광고 이력 더 보기"
          loading={loadingMore}
          disabled={!hasStoreAccess || loading || loadingMore}
          onPress={() => { if (storeId && nextAfter) void fetchJobPage(storeId, nextAfter) }}
        />
      ) : null}

      <View style={styles.ctaStack}>
        <AppButton label="새 광고 만들기" onPress={() => navigation.navigate('OwnerAdCreator')} />
        <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.navigate('OwnerTabs')} />
      </View>
    </AppScreen>
  )
}

export function BackendAdReviewScreen({ navigation, route }: ReviewProps) {
  const selection = route.params.backendSelection
  const showDevIds = (typeof __DEV__ !== 'undefined' && __DEV__) || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'
  if (!selection) return <AppScreen title="광고 접수"><StatusView tone="error" title="접수 정보를 찾을 수 없어요" description="입력 화면에서 다시 시작해 주세요." /></AppScreen>
  return <AppScreen eyebrow="AD STUDIO" title="접수 내용을 확인해 주세요" subtitle="선택한 내용으로 광고 제작을 요청합니다.">
    <AdStepHeader current={2} />
    <View style={styles.sectionCard}>
      <View style={styles.reviewStoreHeader}>
        <Text style={styles.sectionEyebrow}>대상 매장</Text>
        <Text style={styles.reviewStoreName}>{selection.storeName}</Text>
      </View>
      <View style={styles.hairline} />
      <View style={styles.summaryRow}>
        <Text style={styles.summaryKey}>선택 메뉴</Text>
        <Text style={styles.summaryValue}>{selection.input.menuIds.length}개 · 대표 메뉴 지정됨</Text>
      </View>
      <View style={styles.summaryRow}>
        <Text style={styles.summaryKey}>영업 회차</Text>
        <Text style={styles.summaryValue}>확정 일정 연결 완료</Text>
      </View>
      <View style={styles.summaryRow}>
        <Text style={styles.summaryKey}>광고 사진</Text>
        <Text style={styles.summaryValue}>{selection.input.sourceAssetId ? '첨부됨' : '미첨부 (선택 사항)'}</Text>
      </View>
      {selection.input.mood ? (
        <View style={styles.summaryRow}>
          <Text style={styles.summaryKey}>분위기</Text>
          <Text style={styles.summaryValue}>{selection.input.mood}</Text>
        </View>
      ) : null}
      {selection.input.promotion ? (
        <View style={styles.summaryRow}>
          <Text style={styles.summaryKey}>프로모션</Text>
          <Text style={styles.summaryValue}>{selection.input.promotion}</Text>
        </View>
      ) : null}
      {showDevIds ? <Text style={styles.small}>리허설 참조 · 대표 {shortRef(selection.input.featuredMenuId)} / 회차 {shortRef(selection.input.sessionId)}</Text> : null}
      <View style={styles.calmNoticeBox}>
        <Text style={styles.calmNoticeText}>접수가 완료되면 제작이 시작됩니다. 완성된 광고 문구와 이미지는 다음 화면에서 확인할 수 있어요.</Text>
      </View>
    </View>
    <View style={styles.ctaStack}>
      <AppButton label="광고 작업 접수" onPress={() => { Keyboard.dismiss(); navigation.replace('BackendAdJob', { backendSelection: selection }) }} />
      <AppButton variant="ghost" label="입력 수정" onPress={() => navigation.goBack()} />
    </View>
  </AppScreen>
}

export function BackendAdJobScreen({ navigation, route }: ProgressProps) {
  const params = route.params
  const selection = params && 'backendSelection' in params ? params.backendSelection : undefined
  const existingJobParam = !selection && params && 'existingJob' in params && params.existingJob
    ? { storeId: params.storeId, storeName: params.storeName, job: params.existingJob }
    : undefined
  const isReadOnlyExisting = Boolean(existingJobParam)
  const targetStoreId = selection?.storeId ?? existingJobParam?.storeId ?? ''
  const targetStoreName = selection?.storeName ?? existingJobParam?.storeName ?? ''
  const targetKey = selection?.key ?? (existingJobParam ? `existing:${existingJobParam.storeId}:${existingJobParam.job.id}` : '')

  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const boundAccountRef = useRef<string | null>(accountId)
  if (accountId && boundAccountRef.current === null) boundAccountRef.current = accountId
  const accountMatches = accountId !== null && accountId === boundAccountRef.current
  const hasStoreAccess = Boolean(
    targetStoreId
    && accountMatches
    && hasOwnerAccess
    && backendOwnerStores.some(store => store.id === targetStoreId)
    && (selection || (existingJobParam && existingJobParam.job.storeId === targetStoreId)),
  )
  const accessContext = JSON.stringify([accountId, targetKey, targetStoreId, hasStoreAccess, focused])
  const accessContextRef = useRef(accessContext)
  accessContextRef.current = accessContext
  const flowRef = useRef<{ key: string; value: OwnerAdJobFlow } | null>(null)
  const pendingResultRequestRef = useRef<ReturnType<typeof createOwnerAdResultRequest> | null>(null)
  const displayResultRequestRef = useRef<ReturnType<typeof createOwnerAdResultRequest> | null>(null)
  const [currentJob, setCurrentJob] = useState<OwnerAdJob | null>(null)
  const [events, setEvents] = useState<OwnerAdJobEvent[]>([])
  const [moreEvents, setMoreEvents] = useState(false)
  const [result, setResult] = useState<OwnerAdResult | null>(null)
  const [resultLoading, setResultLoading] = useState(false)
  const [resultError, setResultError] = useState('')
  const [resultFailureKind, setResultFailureKind] = useState<'none' | 'auth' | 'missing' | 'delayed' | 'error'>('none')
  const [selectedAsset, setSelectedAsset] = useState<OwnerResultAssetName>('app_thumbnail')
  const [imageSources, setImageSources] = useState<Partial<Record<OwnerResultAssetName, OwnerResultImageSource>>>({})
  const [imageRevision, setImageRevision] = useState<number | null>(null)
  const [imageFailed, setImageFailed] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [actionFeedback, setActionFeedback] = useState('')
  const [sessionExpired, setSessionExpired] = useState(false)
  const [error, setError] = useState('')
  const [submissionFailure, setSubmissionFailure] = useState<OwnerAdSubmissionFailure | null>(null)
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const resultBusyRef = useRef(false)
  const resultAccountIdRef = useRef<string | null>(accountId)
  const resultSelectionKeyRef = useRef<string | null>(null)
  const displayedResultRef = useRef<OwnerAdResult | null>(null)
  const alive = useRef(false)
  const epoch = useRef(0)

  const igAbortRef = useRef<AbortController | null>(null)
  const igBlobUrlRef = useRef<string | null>(null)
  const igSeqRef = useRef(0)
  const [igBusyAction, setIgBusyAction] = useState<OwnerInstagramAction | null>(null)
  const [igAssetReady, setIgAssetReady] = useState(false)
  const [igPreviewSource, setIgPreviewSource] = useState<OwnerInstagramImageSource | null>(null)
  const [igPreviewRevision, setIgPreviewRevision] = useState(0)
  const [igStatus, setIgStatus] = useState<OwnerInstagramPreview | null>(null)
  const [igConsentPreview, setIgConsentPreview] = useState<OwnerInstagramConsentPreview | null>(null)
  const [igConsentRecorded, setIgConsentRecorded] = useState(false)
  const [igConfirmConsentOpen, setIgConfirmConsentOpen] = useState(false)
  const [igFailure, setIgFailure] = useState<OwnerInstagramFailure | null>(null)
  const [igFeedback, setIgFeedback] = useState('')
  const [igBlockedByUncertainOutcome, setIgBlockedByUncertainOutcome] = useState(false)

  const revokeIgBlobUrl = () => {
    if (igBlobUrlRef.current && Platform.OS === 'web' && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(igBlobUrlRef.current)
    }
    igBlobUrlRef.current = null
  }

  const clearInstagramState = () => {
    igAbortRef.current?.abort()
    igAbortRef.current = null
    igSeqRef.current += 1
    revokeIgBlobUrl()
    setIgBusyAction(null)
    setIgAssetReady(false)
    setIgPreviewSource(null)
    setIgStatus(null)
    setIgConsentPreview(null)
    setIgConsentRecorded(false)
    setIgConfirmConsentOpen(false)
    setIgFailure(null)
    setIgFeedback('')
    setIgBlockedByUncertainOutcome(false)
  }

  const clearDisplayedResult = () => {
    pendingResultRequestRef.current?.cancel()
    pendingResultRequestRef.current = null
    displayResultRequestRef.current?.cancel()
    displayResultRequestRef.current = null
    resultBusyRef.current = false
    resultAccountIdRef.current = null
    resultSelectionKeyRef.current = null
    displayedResultRef.current = null
    clearInstagramState()
    setResult(null)
    setResultLoading(false)
    setImageSources({})
    setImageRevision(null)
    setImageFailed(false)
    setExpanded(false)
    setZoom(1)
    setActionFeedback('')
  }

  useEffect(() => {
    alive.current = focused && hasStoreAccess
    pendingResultRequestRef.current?.cancel()
    pendingResultRequestRef.current = null
    displayResultRequestRef.current?.cancel()
    displayResultRequestRef.current = null
    resultAccountIdRef.current = null
    resultSelectionKeyRef.current = null
    displayedResultRef.current = null
    setCurrentJob(null)
    setEvents([])
    setMoreEvents(false)
    setResult(null)
    setResultLoading(false)
    setResultError('')
    setResultFailureKind('none')
    setImageSources({})
    setImageRevision(null)
    setImageFailed(false)
    setExpanded(false)
    setZoom(1)
    setActionFeedback('')
    setSessionExpired(false)
    setError('')
    setSubmissionFailure(null)
    setBusy(false)

    if (focused && hasStoreAccess) {
      if (selection) {
        flowRef.current = { key: targetKey, value: createOwnerAdFlow(selection.storeId, selection.input, selection.key) }
      } else if (existingJobParam) {
        flowRef.current = { key: targetKey, value: createOwnerExistingAdJobFlow(existingJobParam.storeId, existingJobParam.job) }
        setCurrentJob(existingJobParam.job)
      } else {
        flowRef.current?.value.cancel()
        flowRef.current = null
      }
    } else {
      flowRef.current?.value.cancel()
      flowRef.current = null
    }

    return () => {
      alive.current = false
      epoch.current += 1
      busyRef.current = false
      resultBusyRef.current = false
      pendingResultRequestRef.current?.cancel()
      pendingResultRequestRef.current = null
      displayResultRequestRef.current?.cancel()
      displayResultRequestRef.current = null
      flowRef.current?.value.cancel()
      flowRef.current = null
    }
  }, [focused, targetKey, accountId, hasStoreAccess])

  const run = async (refresh: boolean) => {
    if (!targetStoreId || !hasStoreAccess || busyRef.current || !focused) return
    const currentEpoch = epoch.current
    const currentAccessContext = accessContext
    busyRef.current = true; setBusy(true); setError(''); setSubmissionFailure(null); setSessionExpired(false)
    const flow = flowRef.current?.value
    try {
      const token = await getAccessToken()
      if (!alive.current || currentEpoch !== epoch.current || currentAccessContext !== accessContextRef.current
        || !flow || !token || authPhase !== 'authenticated') {
        if (alive.current && currentEpoch === epoch.current && currentAccessContext === accessContextRef.current) {
          clearDisplayedResult()
          setCurrentJob(null)
          setEvents([])
          setMoreEvents(false)
          setSessionExpired(true)
          const authFailure: OwnerAdSubmissionFailure = {
            kind: 'auth',
            isDefinitiveRejection: true,
            httpStatus: 401,
            fields: [],
            message: '세션이 만료되었습니다. 다시 로그인해 주세요.',
          }
          setSubmissionFailure(authFailure)
          setError(authFailure.message)
        }
        return
      }
      const response = flow.readOnly
        ? await flow.refresh(token)
        : (refresh && flow.job ? await flow.refresh(token) : await flow.submit!(token))
      if (!alive.current || currentEpoch !== epoch.current || currentAccessContext !== accessContextRef.current || !response) return
      const job = 'job' in response ? response.job : response.item
      setSubmissionFailure(null)
      setCurrentJob(job)
      if ('events' in response) { setEvents(response.events); setMoreEvents(response.nextAfterVersion !== null) }
    } catch (caught) {
      if (alive.current && currentEpoch === epoch.current && currentAccessContext === accessContextRef.current) {
        if (isAuthOrAccessRevocationError(caught)) {
          clearDisplayedResult()
          setCurrentJob(null)
          setEvents([])
          setMoreEvents(false)
          if (caught instanceof ApiClientError && caught.status === 401) setSessionExpired(true)
        }
        const classified = classifyOwnerAdSubmissionFailure(caught)
        setSubmissionFailure(classified)
        setError(classified.message)
      }
    }
    finally { if (currentEpoch === epoch.current) { busyRef.current = false; if (alive.current) setBusy(false) } }
  }

  const readResult = async () => {
    const jobId = flowRef.current?.value.job?.id
    if (!targetStoreId || !jobId || resultBusyRef.current || !focused || !hasStoreAccess) return
    const currentEpoch = epoch.current
    const currentAccessContext = accessContext
    pendingResultRequestRef.current?.cancel()
    const request = createOwnerAdResultRequest({
      useBlobFetch: Platform.OS === 'web',
      isCurrent: () => accessContextRef.current === currentAccessContext,
    })
    pendingResultRequestRef.current = request
    resultBusyRef.current = true
    setResultLoading(true)
    setResultError('')
    setResultFailureKind('none')
    setActionFeedback('')
    setExpanded(false)
    try {
      const token = await getAccessToken()
      if (!alive.current || currentEpoch !== epoch.current || currentAccessContext !== accessContextRef.current || request.signal.aborted) {
        request.cancel()
        return
      }
      if (!token || authPhase !== 'authenticated') throw new ApiClientError('세션이 만료되었습니다.', 'http', 401)
      const loaded = await request.load(targetStoreId, jobId, token)
      if (!alive.current || currentEpoch !== epoch.current || currentAccessContext !== accessContextRef.current || request.signal.aborted) {
        request.cancel()
        return
      }
      // Replace previous displayed Object URLs only after the new revision/assets succeed.
      displayResultRequestRef.current?.cancel()
      displayResultRequestRef.current = request
      if (pendingResultRequestRef.current === request) pendingResultRequestRef.current = null
      const firstAvailable = OWNER_RESULT_ASSET_NAMES.find(name => Boolean(loaded.imageSources[name])) ?? 'app_thumbnail'
      resultAccountIdRef.current = accountId
      resultSelectionKeyRef.current = targetKey
      displayedResultRef.current = loaded.result
      setSelectedAsset(firstAvailable)
      setImageSources(loaded.imageSources)
      setImageRevision(loaded.confirmedRevision)
      setImageFailed(false)
      setResult(loaded.result)
    } catch (caught) {
      const wasAborted = request.signal.aborted
      request.cancel()
      if (alive.current && currentEpoch === epoch.current && currentAccessContext === accessContextRef.current && !wasAborted) {
        if (isAuthOrAccessRevocationError(caught)) {
          // 401/403/404 must immediately remove previous copy, images, Object URLs, copy and share controls.
          clearDisplayedResult()
          if (caught instanceof ApiClientError && caught.status === 401) {
            setSessionExpired(true)
            setResultFailureKind('auth')
          } else {
            setResultFailureKind('missing')
          }
        } else if (caught instanceof ApiClientError && (caught.status === 503 || caught.kind === 'timeout' || caught.kind === 'network')) {
          setResultFailureKind('delayed')
        } else if (caught instanceof ApiClientError && caught.kind === 'invalid-response') {
          clearDisplayedResult()
          setResultFailureKind('error')
        } else {
          setResultFailureKind('error')
        }
        setResultError(ownerAdFailure(caught))
      }
    }
    finally {
      if (pendingResultRequestRef.current === request) pendingResultRequestRef.current = null
      if (currentEpoch === epoch.current) {
        resultBusyRef.current = false
        if (alive.current) setResultLoading(false)
      }
    }
  }

  const copyText = async (label: string, text: string | null) => {
    if (!text || !hasStoreAccess || !result?.confirmedResult || displayedResultRef.current !== result
      || resultAccountIdRef.current !== accountId || resultSelectionKeyRef.current !== targetKey) return
    try {
      await Clipboard.setStringAsync(text)
      setActionFeedback(`${label}을(를) 클립보드에 복사했습니다.`)
    } catch {
      setActionFeedback(`${label} 복사에 실패했습니다.`)
    }
  }

  const shareConfirmedCopy = async () => {
    const confirmed = result?.confirmedResult
    if (!confirmed || !hasStoreAccess || displayedResultRef.current !== result
      || resultAccountIdRef.current !== accountId || resultSelectionKeyRef.current !== targetKey) return
    const parts = [
      confirmed.caption,
      ...(confirmed.shortPost ? [`\n[짧은 게시글]\n${confirmed.shortPost}`] : []),
      confirmed.hashtags.join(' '),
      confirmed.landingIntro,
    ]
    const text = parts.join('\n')
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(text)
        setActionFeedback('확정된 광고 문구를 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message: text })
    } catch { setActionFeedback('문구 공유를 완료하지 못했습니다.') }
  }

  useEffect(() => {
    if (focused && hasStoreAccess) {
      if (selection) {
        void run(false)
      } else if (existingJobParam) {
        void run(true)
        void readResult()
      }
    }
  }, [focused, targetKey, accountId, hasStoreAccess])

  const runInstagramAction = async (action: OwnerInstagramAction) => {
    const jobId = flowRef.current?.value.job?.id
    if (!targetStoreId || !jobId || !hasStoreAccess || !focused || igBusyAction !== null) return
    if (action === 'consent' && (!igConsentPreview || igConsentRecorded || igBlockedByUncertainOutcome || Date.parse(igConsentPreview.validUntil) <= Date.now())) return
    const currentAccessContext = accessContext
    igAbortRef.current?.abort()
    const controller = new AbortController()
    igAbortRef.current = controller
    const seq = ++igSeqRef.current
    setIgBusyAction(action)
    setIgFailure(null)
    setIgFeedback('')
    try {
      const token = await getAccessToken()
      if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current || controller.signal.aborted) return
      if (!token || authPhase !== 'authenticated') {
        clearInstagramState()
        setSessionExpired(true)
        setIgFailure({ kind: 'auth', httpStatus: 401, blocksRetry: false, message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      if (action === 'asset') {
        const assetRes = await registerOwnerInstagramPublishAsset(targetStoreId, jobId, token, undefined, controller.signal)
        if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current) return
        setIgAssetReady(true)
        setIgConsentPreview(null)
        setIgConsentRecorded(false)
        setIgFeedback(assetRes.replayed ? '이미 등록된 게시용 JPEG 자산을 확인했습니다.' : '게시용 JPEG 자산 준비를 완료했습니다.')
      } else if (action === 'preview') {
        revokeIgBlobUrl()
        if (Platform.OS === 'web') {
          const blob = await fetchOwnerInstagramPublishAssetBlob(targetStoreId, jobId, token, controller.signal)
          if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current) return
          const blobUrl = URL.createObjectURL(blob)
          igBlobUrlRef.current = blobUrl
          setIgPreviewSource({ uri: blobUrl })
        } else {
          setIgPreviewSource(ownerInstagramPublishAssetImageSource(targetStoreId, jobId, token))
        }
        setIgAssetReady(true)
        setIgPreviewRevision(prev => prev + 1)
        setIgFeedback('게시용 JPEG 미리보기를 불러왔습니다.')
      } else if (action === 'consent-preview') {
        const preview = await getOwnerInstagramConsentPreview(targetStoreId, jobId, token, undefined, controller.signal)
        if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current) return
        setIgConsentPreview(preview)
        setIgConsentRecorded(false)
        setIgFeedback('최종 문구를 확인하고 게시 범위에 동의해 주세요.')
      } else if (action === 'consent' && igConsentPreview) {
        const recorded = await consentOwnerInstagramPublish(targetStoreId, jobId, igConsentPreview.previewHash, token, undefined, controller.signal)
        if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current) return
        setIgConsentRecorded(true)
        setIgFeedback(`게시 동의가 접수되었습니다. 예약된 일정에 따라 자동 게시될 수 있습니다. 유효 기한: ${recorded.validUntil}`)
      } else if (action === 'status') {
        const nextStatus = await getOwnerInstagramStatus(targetStoreId, jobId, token, undefined, controller.signal)
        if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current) return
        setIgStatus(nextStatus)
        setIgBlockedByUncertainOutcome(nextStatus.state === 'sending' || nextStatus.state === 'unknown')
        setIgFeedback('최신 Instagram 게시 상태를 확인했습니다.')
      }
    } catch (caught) {
      if (!alive.current || seq !== igSeqRef.current || currentAccessContext !== accessContextRef.current || controller.signal.aborted) return
      const classified = classifyOwnerInstagramError(caught, action)
      if (classified.kind !== 'cancelled') {
        if (isOwnerInstagramPublicationPending(action, classified, igConsentRecorded)) {
          setIgFeedback('게시 대기 중입니다. 일정에 따라 자동 게시 요청이 생성되면 상태를 확인할 수 있습니다.')
          return
        }
        if (classified.kind === 'auth') {
          clearInstagramState()
          setSessionExpired(true)
        }
        if (classified.blocksRetry) {
          setIgBlockedByUncertainOutcome(true)
        }
        setIgFailure(classified)
      }
    } finally {
      if (seq === igSeqRef.current) {
        if (igAbortRef.current === controller) igAbortRef.current = null
        setIgBusyAction(null)
      }
    }
  }

  if ((!selection && !existingJobParam) || !hasStoreAccess) {
    return <AppScreen title="광고 작업"><StatusView tone="locked" title="매장 관리 권한을 확인할 수 없어요" description="관리 매장 목록을 다시 확인해 주세요." actionLabel="관리 매장으로" onAction={() => navigation.navigate('OwnerTabs')} /></AppScreen>
  }

  const visibleResult = focused && hasStoreAccess && resultAccountIdRef.current === accountId
    && resultSelectionKeyRef.current === targetKey ? result : null
  const visibleJob = focused && hasStoreAccess && flowRef.current?.key === targetKey ? currentJob : null
  const confirmed = visibleResult?.confirmedResult ?? null
  const derivedPublishState = igStatus || igFailure?.blocksRetry
    ? toOwnerPublishContractState(igStatus, igFailure)
    : undefined
  const lifecycle = resolveAdLifecycleView(visibleJob, visibleResult, derivedPublishState, { publishEndpointReady: true })
  const igEndpointUnavailable = Boolean(igFailure && (igFailure.kind === 'not-found' || igFailure.kind === 'unavailable' || igFailure.kind === 'configuration'))
  const igIsUnknown = Boolean(
    igBlockedByUncertainOutcome
    || lifecycle.publish.key === 'unknown'
    || igStatus?.state === 'sending'
    || igStatus?.state === 'unknown'
    || igFailure?.kind === 'confirmation-pending'
    || igFailure?.blocksRetry,
  )
  const canConsentIg = Boolean(igConsentPreview && !igConsentRecorded && !igIsUnknown && igBusyAction === null
    && Date.parse(igConsentPreview.validUntil) > Date.now())
  const isDefinitiveAdmissionRejection = Boolean(!visibleJob && !isReadOnlyExisting && submissionFailure?.isDefinitiveRejection)
  const statusBadgeTone: 'green' | 'orange' | 'red' | 'gray' = visibleJob
    ? lifecycleBadgeTone(lifecycle.tone)
    : (busy ? 'orange' : isDefinitiveAdmissionRejection ? 'red' : error ? 'orange' : 'gray')
  const statusBadgeLabel = visibleJob
    ? lifecycle.label
    : (busy ? '접수 요청 중' : isDefinitiveAdmissionRejection ? '접수 거절' : error ? '접수 결과 미확인' : '접수 준비 중')
  const statusDescription = visibleJob
    ? lifecycle.description
    : (busy
      ? '광고 작업을 서버에 접수하고 있습니다. 서버 응답이 확인되기 전까지 접수 완료로 표시하지 않습니다.'
      : isDefinitiveAdmissionRejection
        ? '서버가 광고 접수 요청을 거절했습니다. 실제 광고 작업은 생성되지 않았습니다. 입력 조건을 수정한 뒤 다시 접수해 주세요.'
        : error
          ? '서버 응답을 확인하지 못했습니다. 중복 생성을 막기 위해 새 접수 키를 만들지 않고 같은 접수 키로만 다시 확인합니다.'
          : '광고 접수 요청을 준비하고 있습니다.')
  const availableAssets = visibleResult ? OWNER_RESULT_ASSET_NAMES.filter(name => Boolean(imageSources[name])) : []
  const activeSource = visibleResult ? (imageSources[selectedAsset] ?? null) : null
  const confirmedRev = confirmed?.revision ?? null

  const handleImageDecodeError = (failedUri: string) => {
    const activeDisplay = displayResultRequestRef.current
    if (!activeDisplay || !activeDisplay.cancelForImage(failedUri)) return
    displayResultRequestRef.current = null
    setExpanded(false)
    setImageSources({})
    setImageFailed(true)
  }

  const isIndeterminateAdmission = Boolean(!visibleJob && !isReadOnlyExisting && !isDefinitiveAdmissionRejection && error)

  return <AppScreen eyebrow="AD STUDIO" title={confirmed ? '완성된 광고 결과' : '광고 제작 현황'} subtitle={confirmed ? '완성된 문구와 이미지를 복사하거나 공유해 바로 활용해 보세요.' : '진행 상태를 확인하고 완성된 결과를 불러올 수 있어요.'}>
    {!isReadOnlyExisting ? <AdStepHeader current={3} /> : null}

    <View style={[styles.statusHeroCard, isDefinitiveAdmissionRejection && styles.statusHeroRejected, isIndeterminateAdmission && styles.statusHeroWarning]}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>{targetStoreName}</Text>
        <StatusBadge tone={statusBadgeTone} label={statusBadgeLabel} />
      </View>
      <Text style={styles.statusHeroDesc}>{statusDescription}</Text>
      {visibleJob ? (
        <View style={styles.statusMetaBox}>
          <Text style={styles.small}>진행 단계 · {ownerAdStateLabel[visibleJob.state]}</Text>
          <Text style={styles.small}>접수 {formatKstDateTime(visibleJob.createdAt)} · 갱신 {formatKstDateTime(visibleJob.updatedAt)}</Text>
        </View>
      ) : (
        <Text style={styles.small}>
          {busy
            ? '요청을 안전하게 전달하고 있어요. 잠시만 기다려 주세요.'
            : isDefinitiveAdmissionRejection
              ? '요청이 거절되어 광고 작업이 생성되지 않았어요. 입력 조건을 수정한 뒤 다시 접수해 주세요.'
              : error
                ? '접수 완료 여부를 확인하지 못했어요. 중복 생성을 막기 위해 같은 요청으로만 다시 확인합니다.'
                : '광고 접수 요청을 준비하고 있어요.'}
        </Text>
      )}
      {visibleJob && lifecycle.reasonLabel ? <Text style={styles.reasonText}>{lifecycle.reasonLabel}</Text> : null}
      {visibleJob && ((typeof __DEV__ !== 'undefined' && __DEV__) || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? (
        <View style={styles.rowBetween}>
          <Text selectable style={styles.small}>작업 ID: {visibleJob.id}</Text>
          <AppButton
            label="작업 ID 복사"
            variant="ghost"
            style={styles.copyBtn}
            onPress={() => void Clipboard.setStringAsync(visibleJob.id).then(() => setActionFeedback('작업 ID를 클립보드에 복사했습니다.')).catch(() => undefined)}
          />
        </View>
      ) : null}
    </View>

    {visibleJob && lifecycle.isUnknown ? (
      <StatusView
        tone="locked"
        title="결과 확인 중 · 중복 실행 차단"
        description="외부 결과를 확인하는 중입니다. 중복 접수와 재생성을 차단하며 상태 재조회만 허용됩니다."
      />
    ) : null}

    {error ? (
      <StatusView
        tone={sessionExpired ? 'locked' : 'error'}
        title={
          isDefinitiveAdmissionRejection
            ? '광고 접수가 거절되었어요'
            : (!visibleJob && !isReadOnlyExisting)
              ? '광고 접수 응답을 확인하지 못했어요'
              : '작업 상태를 확인하지 못했어요'
        }
        description={error}
        actionLabel={sessionExpired ? '다시 로그인' : isDefinitiveAdmissionRejection ? '입력 화면으로 돌아가기' : '다시 시도'}
        onAction={
          sessionExpired
            ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
            : isDefinitiveAdmissionRejection
              ? () => navigation.replace('OwnerAdCreator')
              : () => void run(isReadOnlyExisting || Boolean(flowRef.current?.value.job))
        }
      />
    ) : null}

    <View style={styles.ctaStack}>
      {isDefinitiveAdmissionRejection ? (
        <AppButton label="광고 입력 다시 선택" onPress={() => navigation.replace('OwnerAdCreator')} />
      ) : (
        <>
          <AppButton
            label={isReadOnlyExisting || flowRef.current?.value.job ? '상태·이벤트 다시 조회' : '같은 접수 키로 다시 확인'}
            loading={busy}
            disabled={busy}
            onPress={() => void run(isReadOnlyExisting || Boolean(flowRef.current?.value.job))}
          />
          <AppButton
            variant="secondary"
            label={resultLoading ? '확정 결과 불러오는 중…' : '확정 결과 조회'}
            loading={resultLoading}
            disabled={busy || resultLoading || !flowRef.current?.value.job}
            onPress={() => void readResult()}
          />
        </>
      )}
    </View>

    {resultLoading ? <StatusView tone="loading" title="확정 결과를 불러오고 있어요" description="완성된 광고 문구와 이미지를 가져오는 중입니다." /> : null}
    {resultError ? (
      <StatusView
        tone={resultFailureKind === 'auth' || resultFailureKind === 'missing' ? 'locked' : 'error'}
        title={
          resultFailureKind === 'auth'
            ? '로그인이 만료되었어요'
            : resultFailureKind === 'missing'
              ? '이 광고 결과를 조회할 권한이 없어요'
              : resultFailureKind === 'delayed'
                ? '결과 조회가 잠시 지연되고 있어요'
                : '결과를 확인하지 못했어요'
        }
        description={resultError}
        actionLabel={sessionExpired ? '다시 로그인' : '수동 재시도'}
        onAction={sessionExpired ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => void readResult()}
      />
    ) : null}

    {confirmed ? (
      <View style={styles.resultShowcase}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>확정된 광고 결과</Text>
          <StatusBadge tone="green" label="준비 완료" />
        </View>

        {availableAssets.length > 1 ? (
          <View style={styles.chips}>
            {availableAssets.map(name => (
              <Chip key={name} label={ASSET_LABELS[name]} selected={selectedAsset === name} onPress={() => { setSelectedAsset(name); setImageFailed(false) }} />
            ))}
          </View>
        ) : null}

        {activeSource && !imageFailed && imageRevision === confirmedRev ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`확정 결과 이미지 전체화면 보기 · ${ASSET_LABELS[selectedAsset]}`}
            onPress={() => { setExpanded(true); setZoom(1) }}
            style={styles.photoPreviewFrame}
          >
            <Image
              source={activeSource}
              style={styles.resultImageLarge}
              onError={() => handleImageDecodeError(activeSource.uri)}
            />
            <View style={styles.zoomHintPill}>
              <Text style={styles.zoomHintText}>눌러서 크게 보기</Text>
            </View>
          </Pressable>
        ) : (
          <View style={styles.calmNoticeBox}>
            <Text style={styles.small}>결과 이미지를 표시할 수 없습니다. 다시 조회하거나 아래 문구를 복사해 사용할 수 있어요.</Text>
          </View>
        )}

        <View style={styles.copyCard}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>긴 SNS 게시글</Text>
            <AppButton label="긴 게시글 복사" variant="secondary" style={styles.copyBtn} onPress={() => void copyText('긴 SNS 게시글', confirmed.caption)} />
          </View>
          <Text selectable style={styles.copyBody}>{confirmed.caption}</Text>
        </View>

        <View style={styles.copyCard}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>짧은 SNS 게시글</Text>
            <AppButton label="짧은 게시글 복사" variant="secondary" disabled={!confirmed.shortPost} style={styles.copyBtn} onPress={() => void copyText('짧은 SNS 게시글', confirmed.shortPost)} />
          </View>
          {confirmed.shortPost ? (
            <Text selectable style={styles.copyBody}>{confirmed.shortPost}</Text>
          ) : (
            <Text style={styles.unready}>미준비 · 짧은 게시글이 아직 제공되지 않았습니다. 긴 게시글을 대신 복제하지 않습니다.</Text>
          )}
        </View>

        <View style={styles.copyCard}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>해시태그</Text>
            <AppButton label="해시태그 복사" variant="ghost" disabled={confirmed.hashtags.length === 0} style={styles.copyBtn} onPress={() => void copyText('해시태그', confirmed.hashtags.join(' '))} />
          </View>
          {confirmed.hashtags.length > 0 ? (
            <Text selectable style={styles.hashtagText}>{confirmed.hashtags.join(' ')}</Text>
          ) : (
            <Text style={styles.unready}>등록된 해시태그가 없습니다.</Text>
          )}
        </View>

        <View style={styles.copyCard}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>랜딩 페이지 소개</Text>
            <AppButton label="랜딩 소개 복사" variant="ghost" style={styles.copyBtn} onPress={() => void copyText('랜딩 페이지 소개', confirmed.landingIntro)} />
          </View>
          <Text selectable style={styles.copyBody}>{confirmed.landingIntro}</Text>
        </View>

        <View style={styles.chips}>
          <AppButton style={styles.halfButton} variant="secondary" label="전체 문구 공유·복사" onPress={() => void shareConfirmedCopy()} />
          <AppButton style={styles.halfButton} variant="ghost" label="이미지 저장 안내" onPress={() => setActionFeedback('이미지 기기 저장 기능은 추후 지원 예정입니다.')} />
        </View>
        {actionFeedback ? (
          <View style={styles.feedbackBanner}>
            <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{actionFeedback}</Text>
          </View>
        ) : null}
      </View>
    ) : visibleJob && !resultLoading && !resultError ? (
      <StatusView tone="empty" title="확정된 광고 결과가 아직 없어요" description="광고가 제작 중이거나 아직 확정되지 않았습니다. 잠시 후 확정 결과 조회를 눌러 다시 확인해 주세요." />
    ) : null}

    {visibleJob && lifecycle.channels.length > 0 ? (
      <View style={styles.sectionCard}>
        <Text style={styles.subHeading}>채널별 진행 상태</Text>
        {lifecycle.channels.map(ch => (
          <View key={ch.channel} style={styles.channelRow}>
            <View style={styles.rowBetween}>
              <Text style={styles.text}>{ch.label} · 시도 {ch.attempt}회</Text>
              <StatusBadge tone={ch.state === 'stored' ? 'green' : ch.state === 'failed' ? 'red' : 'orange'} label={ch.stateLabel} />
            </View>
            {ch.reasonLabel ? <Text style={styles.small}>{ch.reasonLabel}</Text> : null}
            <AppButton
              variant="ghost"
              label={ch.retryControl.allowedByBackend ? `${ch.label} 재시도 (준비 중)` : `${ch.label} 재시도 불가`}
              disabled={!ch.retryControl.enabled}
              onPress={() => undefined}
            />
          </View>
        ))}
      </View>
    ) : null}

    {visibleJob && events.length ? (
      <View style={styles.sectionCard}>
        <Text style={styles.subHeading}>진행 이력</Text>
        <View style={styles.timelineList}>
          {events.map((event) => (
            <View key={event.version} style={styles.timelineRow}>
              <View style={styles.timelineDot} />
              <View style={styles.optionBody}>
                <Text style={styles.text}>{ownerAdStateLabel[event.state]}</Text>
                <Text style={styles.small}>{formatKstDateTime(event.happenedAt)} · v{event.version}</Text>
              </View>
            </View>
          ))}
        </View>
        {moreEvents ? <Text style={styles.small}>이전 이력이 더 있습니다.</Text> : null}
      </View>
    ) : null}

    {confirmed ? (
      <View style={styles.igCard}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>Instagram 게시</Text>
          <StatusBadge
            tone={
              igIsUnknown
                ? 'orange'
                : igStatus?.state === 'published'
                  ? 'green'
                  : igEndpointUnavailable
                    ? 'gray'
                    : igStatus?.state === 'prepared'
                      ? 'orange'
                      : 'gray'
            }
            label={
              igIsUnknown
                ? '결과 확인 필요'
                : igStatus?.state === 'published'
                  ? '게시 완료'
                  : igEndpointUnavailable
                    ? '연결 대기/사용 불가'
                    : igStatus?.state === 'prepared'
                      ? '게시 준비 완료'
                      : igConsentRecorded ? '게시 대기' : '게시 동의 대기'
            }
          />
        </View>
        <Text style={styles.small}>
          {igIsUnknown
            ? '게시 응답을 확정하지 못했습니다. 중복 게시 방지를 위해 재승인·재게시를 차단하며 상태 확인만 허용합니다.'
            : igStatus?.state === 'published'
              ? 'Instagram 게시가 기록되었습니다. 이미 게시 완료된 결과는 중복 게시하지 않습니다.'
              : igEndpointUnavailable
                ? 'Instagram 게시 API가 아직 비활성화되어 있거나 연결 대기 중입니다. 기존 광고 결과 조회·복사 기능은 정상 이용할 수 있습니다.'
                : igConsentRecorded
                  ? '동의가 접수되었습니다. 일정에 따라 서비스 제공자 Instagram 계정에 자동 게시될 수 있습니다. 실제 게시 여부는 게시 상태에서 확인해 주세요.'
                  : '게시용 JPEG를 준비하고 최종 문구를 확인한 뒤 동의할 수 있습니다. 동의한 광고는 일정에 따라 자동 게시될 수 있습니다.'}
        </Text>

        {igPreviewSource ? (
          <Image
            key={`ig-preview:${targetStoreId}:${visibleJob?.id ?? 'none'}:${igPreviewRevision}`}
            source={igPreviewSource}
            style={styles.igPreviewImage}
            onError={() => {
              revokeIgBlobUrl()
              setIgPreviewSource(null)
              setIgFailure({ kind: 'invalid-response', blocksRetry: false, message: '게시용 JPEG 미리보기를 표시하지 못했습니다.' })
            }}
          />
        ) : null}

        {igStatus ? (
          <View style={styles.igMetaBox}>
            <Text style={styles.small}>상태: {igStatus.state} · 리비전: v{igStatus.revision}</Text>
            <Text selectable style={styles.igHashText}>plan_hash: {igStatus.planHash.slice(0, 16)}…{igStatus.planHash.slice(-8)}</Text>
            <Text selectable style={styles.igHashText}>JPEG sha256: {igStatus.imageSha256.slice(0, 16)}…</Text>
            {igStatus.mediaId ? <Text selectable style={styles.small}>media_id: {igStatus.mediaId}</Text> : null}
          </View>
        ) : null}

        {igFailure ? (
          <View style={styles.igNoticeBox}>
            <Text style={igFailure.blocksRetry ? styles.igErrorText : styles.small}>{igFailure.message}</Text>
          </View>
        ) : null}

        {igFeedback ? <Text style={styles.igSuccessText}>{igFeedback}</Text> : null}

        {igConsentPreview ? (
          <View style={styles.igMetaBox}>
            <Text style={styles.subHeading}>자동 게시 동의 미리보기</Text>
            <Text style={styles.text}>{igConsentPreview.caption}</Text>
            <Text style={styles.small}>유효 기한: {igConsentPreview.validUntil}</Text>
            <Text style={styles.small}>동의한 광고는 서비스 제공자의 Instagram 비즈니스 계정에 단독 게시되거나, 같은 지역의 다른 동의 매장 광고와 함께 캐러셀 게시물에 포함될 수 있습니다. 게시 시점은 일정에 따르며 즉시 게시를 뜻하지 않습니다.</Text>
          </View>
        ) : null}
        {!igConsentRecorded ? <Text style={styles.small}>게시 자산과 JPEG 이미지를 확인한 뒤 최종 문구에 동의해 주세요.</Text> : null}

        <View style={styles.chips}>
          <AppButton
            style={styles.halfButton}
            variant="secondary"
            label={igBusyAction === 'consent-preview' ? '최종 문구 확인 중…' : '자동 게시 동의 미리보기'}
            loading={igBusyAction === 'consent-preview'}
            disabled={!igAssetReady || !igPreviewSource || igBusyAction !== null || igIsUnknown || igStatus?.state === 'published'}
            onPress={() => void runInstagramAction('consent-preview')}
          />
          <AppButton
            style={styles.halfButton}
            label={igBusyAction === 'consent' ? '동의 접수 중…' : igConsentRecorded ? '게시 동의 접수 완료' : '자동 게시 동의'}
            loading={igBusyAction === 'consent'}
            disabled={!canConsentIg}
            onPress={() => setIgConfirmConsentOpen(true)}
          />
        </View>

        <View style={styles.chips}>
          <AppButton
            style={styles.halfButton}
            variant="secondary"
            label={igBusyAction === 'asset' ? '자산 준비 중…' : igAssetReady ? '게시 자산 다시 확인' : '게시 자산 준비'}
            loading={igBusyAction === 'asset'}
            disabled={!confirmed || lifecycle.blocksDuplicateExecution || igIsUnknown || igStatus?.state === 'published' || igBusyAction !== null}
            onPress={() => void runInstagramAction('asset')}
          />
          <AppButton
            style={styles.halfButton}
            variant="secondary"
            label={igBusyAction === 'preview' ? '미리보기 로딩…' : 'JPEG 미리보기'}
            loading={igBusyAction === 'preview'}
            disabled={igBusyAction !== null}
            onPress={() => void runInstagramAction('preview')}
          />
        </View>

        <View style={styles.chips}>
          <AppButton
            style={styles.halfButton}
            variant="ghost"
            label={igBusyAction === 'status' ? '상태 확인 중…' : '게시 상태 확인'}
            loading={igBusyAction === 'status'}
            disabled={igBusyAction !== null}
            onPress={() => void runInstagramAction('status')}
          />
        </View>
      </View>
    ) : visibleJob && !isDefinitiveAdmissionRejection ? (
      <View style={styles.igCard}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>Instagram 게시</Text>
          <StatusBadge tone="gray" label="결과 확정 대기" />
        </View>
        <Text style={styles.small}>
          확정된 광고 결과가 준비되면 게시용 JPEG와 최종 문구를 확인하고 자동 게시에 동의할 수 있습니다.
        </Text>
        <AppButton
          label="확정 결과 준비 후 게시 가능"
          variant="secondary"
          disabled
          onPress={() => undefined}
        />
      </View>
    ) : null}

    {!isDefinitiveAdmissionRejection ? (
      <View style={styles.quietFooterCard}>
        <View style={styles.rowBetween}>
          <Text style={styles.quietTitle}>추가 기능 안내</Text>
          <StatusBadge tone="gray" label="추후 지원 예정" />
        </View>
        <Text style={styles.small}>
          {lifecycle.blocksDuplicateExecution ? lifecycle.actions.submitNew.reason : '작업 취소와 재생성 기능은 순차적으로 지원될 예정이에요.'}
        </Text>
        <View style={styles.chips}>
          <AppButton
            style={styles.halfButton}
            variant="ghost"
            label={lifecycle.actions.cancel.allowedByBackend ? '작업 취소 (준비 중)' : '작업 취소 불가'}
            disabled={!lifecycle.actions.cancel.enabled}
            onPress={() => undefined}
          />
          <AppButton
            style={styles.halfButton}
            variant="ghost"
            label={lifecycle.actions.regenerate.allowedByBackend ? '재생성 (준비 중)' : '재생성 불가'}
            disabled={!lifecycle.actions.regenerate.enabled}
            onPress={() => undefined}
          />
        </View>
      </View>
    ) : null}

    <ConfirmModal
      visible={igConfirmConsentOpen && canConsentIg}
      title="자동 게시에 동의할까요?"
      description="확인한 최종 문구와 JPEG 광고가 서비스 제공자 Instagram 계정에 단독 게시되거나, 같은 지역의 다른 동의 매장 광고와 함께 캐러셀로 게시될 수 있습니다. 일정에 따라 자동 게시되며 즉시 게시되지는 않습니다."
      confirmLabel="게시 범위에 동의"
      onCancel={() => setIgConfirmConsentOpen(false)}
      onConfirm={() => {
        setIgConfirmConsentOpen(false)
        void runInstagramAction('consent')
      }}
    />

    <Modal visible={expanded} animationType="fade" onRequestClose={() => setExpanded(false)}>
      <View style={styles.fullscreen}>
        <View style={styles.zoomActions}>
          <AppButton label="닫기" variant="ghost" onPress={() => setExpanded(false)} />
          <AppButton label="축소" variant="secondary" disabled={zoom <= 1} onPress={() => setZoom(v => Math.max(1, v - 0.5))} />
          <AppButton label={`${Math.round(zoom * 100)}%`} variant="ghost" onPress={() => setZoom(1)} />
          <AppButton label="확대" variant="secondary" disabled={zoom >= 3} onPress={() => setZoom(v => Math.min(3, v + 0.5))} />
        </View>
        {activeSource && !imageFailed && imageRevision === confirmedRev ? (
          <Image
            accessibilityLabel="확정 광고 이미지 확대 보기"
            source={activeSource}
            style={[styles.fullImage, { transform: [{ scale: zoom }] }]}
            resizeMode="contain"
            onError={() => handleImageDecodeError(activeSource.uri)}
          />
        ) : (
          <Text style={styles.small}>이미지를 불러오지 못했습니다.</Text>
        )}
      </View>
    </Modal>

    <View style={styles.secondaryLinksRow}>
      {isReadOnlyExisting ? (
        <Pressable accessibilityRole="button" onPress={() => navigation.goBack()} style={styles.secondaryLinkBtn}>
          <Text style={styles.secondaryLinkText}>광고 이력으로 돌아가기</Text>
        </Pressable>
      ) : null}
      <Pressable accessibilityRole="button" onPress={() => navigation.navigate('OwnerTabs')} style={styles.secondaryLinkBtn}>
        <Text style={styles.secondaryLinkText}>관리 매장으로 돌아가기</Text>
      </Pressable>
    </View>
  </AppScreen>
}

const styles = StyleSheet.create({
  stepBar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 14, paddingVertical: 12, borderRadius: 18, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#F3E9DF' },
  stepItemWrap: { flex: 1, flexDirection: 'row', alignItems: 'center' },
  stepItem: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  stepCircle: { width: 22, height: 22, borderRadius: 11, alignItems: 'center', justifyContent: 'center', backgroundColor: '#F3E9DF' },
  stepCircleActive: { backgroundColor: colors.orange },
  stepCircleDone: { backgroundColor: colors.green },
  stepNum: { color: colors.brownSoft, fontSize: 11, fontWeight: '900' },
  stepNumActive: { color: '#FFFFFF' },
  stepLabel: { color: colors.brownSoft, fontSize: 11, fontWeight: '700' },
  stepLabelActive: { color: colors.brown, fontWeight: '900' },
  stepLabelDone: { color: colors.green, fontWeight: '800' },
  stepLine: { flex: 1, height: 1.5, marginHorizontal: 6, backgroundColor: '#EFE3D6' },
  stepLineDone: { backgroundColor: colors.green },

  readinessBar: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  readinessPill: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999, backgroundColor: '#F5EDE4' },
  readinessPillDone: { backgroundColor: '#EEF7E7' },
  readinessText: { color: colors.brownSoft, fontSize: 11, fontWeight: '800' },
  readinessTextDone: { color: colors.green },

  singleStoreStrip: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 12, borderRadius: 16, backgroundColor: '#FFF0E2' },
  singleStoreLabel: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },
  singleStoreName: { color: colors.brown, fontSize: 14, fontWeight: '900' },

  sectionCard: { gap: spacing.md, padding: 18, borderRadius: 22, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#F2E7DC' },
  sectionEyebrow: { color: colors.brownSoft, fontSize: 12, fontWeight: '800' },
  stepSectionTitleRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  stepNumBadge: { width: 26, height: 26, borderRadius: 9, alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFF0E2' },
  stepNumBadgeText: { color: colors.orangeDark, fontSize: 11, fontWeight: '900' },
  sectionLead: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },
  inlineRefreshBtn: { paddingHorizontal: 10, paddingVertical: 5, borderRadius: 999, backgroundColor: '#FFF4EA' },
  inlineRefreshText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },

  storeChip: { paddingHorizontal: 14, paddingVertical: 9, borderRadius: 999, backgroundColor: '#F6EFE8' },
  storeChipSelected: { backgroundColor: colors.brown },
  storeChipText: { color: colors.brown, fontSize: 12, fontWeight: '800' },
  storeChipTextSelected: { color: '#FFFFFF' },

  optionList: { gap: 8 },
  optionCard: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14, borderRadius: 16, backgroundColor: '#FCF8F4', borderWidth: 1, borderColor: '#F1E6DA' },
  optionCardSelected: { backgroundColor: '#FFF4EA', borderColor: colors.orange },
  checkCircle: { width: 22, height: 22, borderRadius: 7, borderWidth: 1.5, borderColor: '#D6C4B4', alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFFFFF' },
  checkCircleSelected: { backgroundColor: colors.orange, borderColor: colors.orange },
  checkCircleDisabled: { backgroundColor: '#EFE7DF', borderColor: '#DDD0C4' },
  checkMark: { color: '#FFFFFF', fontSize: 12, fontWeight: '900' },
  radioCircle: { width: 22, height: 22, borderRadius: 11, borderWidth: 1.5, borderColor: '#D6C4B4', alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFFFFF' },
  radioCircleSelected: { borderColor: colors.orange },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.orange },
  optionTitle: { flexShrink: 1, color: colors.brown, fontSize: 14, fontWeight: '900' },
  optionSub: { color: colors.brownSoft, fontSize: 12, lineHeight: 17 },
  featuredBox: { gap: 8, paddingTop: 12, borderTopWidth: 1, borderTopColor: '#F3E9DF' },

  photoDropzone: { paddingVertical: 26, paddingHorizontal: 18, borderRadius: 18, borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#E5CEB8', backgroundColor: '#FFF9F3', alignItems: 'center', gap: 6 },
  photoDropTitle: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  photoDropSub: { color: colors.brownSoft, fontSize: 12, textAlign: 'center', lineHeight: 17 },
  photoPreviewFrame: { overflow: 'hidden', borderRadius: 18, backgroundColor: '#F6EDE4' },
  zoomHintPill: { position: 'absolute', right: 12, bottom: 12, paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999, backgroundColor: 'rgba(38, 25, 18, 0.72)' },
  zoomHintText: { color: '#FFFFFF', fontSize: 11, fontWeight: '800' },

  reviewStoreHeader: { gap: 4 },
  reviewStoreName: { color: colors.brown, fontSize: 19, fontWeight: '900', letterSpacing: -0.4 },
  hairline: { height: 1, backgroundColor: '#F3E9DF' },
  summaryRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, paddingVertical: 4 },
  summaryKey: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  summaryValue: { flexShrink: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' },
  calmNoticeBox: { padding: 12, borderRadius: 14, backgroundColor: '#FFF8F1' },
  calmNoticeText: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },

  statusHeroCard: { gap: 10, padding: 18, borderRadius: 22, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#F2E7DC' },
  statusHeroRejected: { backgroundColor: '#FFF4F3', borderColor: '#F4C6C2' },
  statusHeroWarning: { backgroundColor: '#FFF9EC', borderColor: '#F0D9A8' },
  statusHeroDesc: { color: colors.brown, fontSize: 14, lineHeight: 21, fontWeight: '600' },
  statusMetaBox: { gap: 3, paddingTop: 10, borderTopWidth: 1, borderTopColor: '#F3E9DF' },

  resultShowcase: { gap: spacing.md, padding: 18, borderRadius: 22, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#E9DFD3' },
  resultImageLarge: { width: '100%', height: 220, resizeMode: 'cover' },
  copyCard: { gap: 8, padding: 14, borderRadius: 16, backgroundColor: '#FCF9F5', borderWidth: 1, borderColor: '#F3E9DF' },
  copyBody: { color: colors.brown, fontSize: 13, lineHeight: 21 },
  hashtagText: { color: colors.orangeDark, fontSize: 12, lineHeight: 19, fontWeight: '700' },
  feedbackBanner: { paddingVertical: 10, paddingHorizontal: 14, borderRadius: 14, backgroundColor: '#EEF7E7', alignItems: 'center' },

  timelineList: { gap: 10 },
  timelineRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10 },
  timelineDot: { width: 8, height: 8, marginTop: 6, borderRadius: 4, backgroundColor: colors.orange },

  quietFooterCard: { gap: 10, padding: 16, borderRadius: 18, backgroundColor: '#FAF5EF' },
  quietTitle: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },
  igCard: { gap: spacing.sm, padding: 18, borderRadius: 22, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#E9DFD3' },
  igMetaBox: { gap: 3, padding: 12, borderRadius: 14, backgroundColor: '#FCF9F5', borderWidth: 1, borderColor: '#F3E9DF' },
  igHashText: { color: colors.brownSoft, fontSize: 11, fontVariant: ['tabular-nums'] },
  igNoticeBox: { padding: 12, borderRadius: 14, backgroundColor: '#FFF8F1', borderWidth: 1, borderColor: '#F0DFCB' },
  igErrorText: { color: colors.danger, fontSize: 12, fontWeight: '700', lineHeight: 18 },
  igSuccessText: { color: colors.green, fontSize: 12, fontWeight: '800', lineHeight: 18 },
  igPreviewImage: { width: '100%', height: 220, borderRadius: 16, resizeMode: 'cover' },

  historyCard: { gap: 8, padding: 16, borderRadius: 20, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#F2E7DC' },
  softTag: { paddingHorizontal: 9, paddingVertical: 4, borderRadius: 999, backgroundColor: '#FFF4EA' },
  softTagText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },
  historyFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingTop: 10, borderTopWidth: 1, borderTopColor: '#F3E9DF' },

  ctaStack: { gap: spacing.sm },
  secondaryLinksRow: { flexDirection: 'row', justifyContent: 'center', gap: 16, paddingVertical: 4 },
  secondaryLinkBtn: { paddingVertical: 8, paddingHorizontal: 10 },
  secondaryLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },

  form: { gap: spacing.md },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  heading: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  subHeading: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  text: { color: colors.brown, fontSize: 13, lineHeight: 20 },
  small: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  reasonText: { color: colors.orangeDark, fontSize: 12, fontWeight: '700', lineHeight: 18 },
  unready: { color: colors.brownSoft, fontSize: 12, lineHeight: 18, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  error: { color: colors.danger, fontSize: 12 },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800' },
  disabledOption: { opacity: 0.55 },
  optionBody: { flex: 1, gap: 2 },
  channelRow: { gap: spacing.xs, paddingTop: spacing.xs, borderTopWidth: 1, borderTopColor: colors.line },
  copySection: { gap: spacing.xs, paddingTop: spacing.sm, borderTopWidth: 1, borderTopColor: colors.line },
  copyBtn: { minHeight: 34, paddingHorizontal: 10, paddingVertical: 6 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  halfButton: { flex: 1 },
  resultImage: { width: '100%', height: 190, borderRadius: 14, resizeMode: 'cover' },
  fullscreen: { flex: 1, justifyContent: 'center', backgroundColor: colors.brown, overflow: 'hidden' },
  fullImage: { width: '100%', height: '75%' },
  zoomActions: { position: 'absolute', zIndex: 2, top: 56, left: spacing.md, right: spacing.md, flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
})
