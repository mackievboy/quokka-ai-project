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
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import {
  createOwnerAdFlow,
  createOwnerExistingAdJobFlow,
  describeMenuUnavailability,
  describeSessionUnavailability,
  formatKstDateTime,
  formatKstSessionRange,
  loadOwnerAdJobPage,
  loadOwnerBusinessSessionPage,
  loadOwnerMenuPage,
  ownerAdFailure,
  ownerAdStateLabel,
  validatedAdSelection,
  type OwnerAdJobFlow,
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

export function BackendAdCreatorScreen({ navigation }: CreatorProps) {
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const [storeId, setStoreId] = useState(backendOwnerStores[0]?.id ?? '')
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
  const [sourcePreviewSource, setSourcePreviewSource] = useState<OwnerSourceAssetImageSource | null>(null)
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
          const selectable = nextList.filter(item => item.adSelectable)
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
    setSourcePreviewSource(null)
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
        sourcePreviewRef.current?.clear()
        setSourcePreviewSource(null)
        setCanRetryPreparedSource(attempt.hasPreservedBytes)
        setSourceError({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      // Preserved converted JPEG bytes are reused identically across retries;
      // only the server-computed sha256 returned in created.item is stored.
      const created = await attempt.upload(token, { signal: controller.signal })
      if (controller.signal.aborted || seq !== sourceSeqRef.current || activeContextRef.current !== capturedContext) return
      setUploadedSourceAsset(created.item)
      setSourceAssetContext(capturedContext)
      setSourceError(null)
      setCanRetryPreparedSource(false)
      sourceUploadAttemptRef.current = null
      if (!sourcePreviewRef.current) sourcePreviewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
      const preview = await sourcePreviewRef.current.load(storeId, created.item.id, token)
      if (!controller.signal.aborted && seq === sourceSeqRef.current && activeContextRef.current === capturedContext) {
        setSourcePreviewSource(preview)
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
          sourcePreviewRef.current?.clear()
          setSourcePreviewSource(null)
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
    if (!session.adSelectable) return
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
  const visibleSourcePreviewSource = sourceAssetContext === activeContext ? sourcePreviewSource : null

  const proceedWithLoadedSelection = () => {
    const selectableMenuIds = new Set(menus.filter(item => item.adSelectable).map(item => item.id))
    const selectableSessionIds = new Set(sessions.filter(item => item.adSelectable).map(item => item.id))
    if (
      selectedMenuIds.length === 0
      || !selectedMenuIds.every(id => selectableMenuIds.has(id))
      || !selectableMenuIds.has(selectedFeaturedMenuId)
      || !selectableSessionIds.has(selectedSessionId)
    ) {
      setError('광고 선택이 가능한 메뉴와 영업 회차를 선택해 주세요.')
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

  return <AppScreen eyebrow="OWNER · AD JOB" title="광고 접수" subtitle="인증된 점주 전용 메뉴·영업 회차 목록으로 비공개 매장을 포함해 실제 광고 작업을 접수합니다.">
    <AppCard style={styles.form}>
      <Text style={styles.heading}>관리 가능한 매장</Text>
      {backendOwnerStores.map(store => (
        <Pressable
          key={store.id}
          accessibilityRole="button"
          accessibilityState={{ selected: storeId === store.id }}
          onPress={() => setStoreId(store.id)}
          style={[styles.store, storeId === store.id && styles.storeSelected]}
        >
          <Text style={styles.text}>{store.name}</Text>
          <Text style={styles.small}>{storeId === store.id ? '선택됨' : '선택'}</Text>
        </Pressable>
      ))}
    </AppCard>

    <AppCard style={styles.form}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>메뉴 선택 (최대 10개)</Text>
        <AppButton
          variant="ghost"
          label="새로고침"
          style={styles.copyBtn}
          disabled={!hasStoreAccess || menusLoading || menusLoadingMore}
          onPress={() => { if (storeId) void fetchMenuPage(storeId) }}
        />
      </View>
      <Text style={styles.small}>점주 전용 API에서 비공개 매장·판매 중단·품절·가격 미입력 메뉴를 함께 조회하며, 선택 가능한 메뉴만 접수에 포함할 수 있습니다.</Text>

      {menusLoading ? (
        <StatusView tone="loading" title="메뉴 목록 불러오는 중" description="선택한 관리 매장의 메뉴를 인증 조회하고 있습니다." />
      ) : null}

      {menusError ? (
        <StatusView
          tone={isRevocationErrorKind(menusError.kind) ? 'locked' : 'error'}
          title={
            menusError.kind === 'auth'
              ? '로그인이 만료되었어요'
              : menusError.kind === 'unavailable'
                ? '메뉴 조회 서비스가 일시 지연 중이에요'
                : menusError.kind === 'invalid-query'
                  ? '메뉴 목록 커서가 만료되었어요'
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
        <StatusView tone="empty" title="등록된 메뉴가 없어요" description="이 매장에 등록된 메뉴가 없습니다. 메뉴를 등록한 뒤 다시 조회해 주세요." />
      ) : null}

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
            style={[styles.store, !disabled && selected && styles.storeSelected, disabled && styles.disabledOption]}
          >
            <View style={styles.optionBody}>
              <View style={styles.rowBetween}>
                <Text style={styles.text}>{menu.name}{featured ? ' · 대표' : ''}</Text>
                {disabled ? (
                  <StatusBadge tone="gray" label={unavailableReason ?? '선택 불가'} />
                ) : selected ? (
                  <StatusBadge tone="green" label={featured ? '대표 선택됨' : '선택됨'} />
                ) : null}
              </View>
              <Text style={styles.small}>
                {menu.price !== null ? `${menu.price.toLocaleString('ko-KR')}원` : '가격 미입력'}
                {disabled ? ' · 광고 선택 불가' : ''}
              </Text>
            </View>
            {!disabled ? <Text style={styles.small}>{selected ? '해제' : '선택'}</Text> : null}
          </Pressable>
        )
      })}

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
        <View style={styles.copySection}>
          <Text style={styles.subHeading}>대표 메뉴 지정</Text>
          <View style={styles.chips}>
            {selectedMenuIds.map((id) => {
              const found = menus.find(item => item.id === id)
              return <Chip key={id} label={found?.name ?? shortRef(id)} selected={selectedFeaturedMenuId === id} onPress={() => setSelectedFeaturedMenuId(id)} />
            })}
          </View>
        </View>
      ) : null}
    </AppCard>

    <AppCard style={styles.form}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>영업 회차 선택 (KST)</Text>
        <AppButton
          variant="ghost"
          label="새로고침"
          style={styles.copyBtn}
          disabled={!hasStoreAccess || sessionsLoading || sessionsLoadingMore}
          onPress={() => { if (storeId) void fetchSessionPage(storeId) }}
        />
      </View>
      <Text style={styles.small}>확정된 예정 영업 회차만 선택할 수 있습니다. 임시 휴무·조기 종료·미확정·종료 회차는 상태 사유와 함께 비활성 표시됩니다.</Text>

      {sessionsLoading ? (
        <StatusView tone="loading" title="영업 회차 불러오는 중" description="선택한 관리 매장의 영업 회차를 인증 조회하고 있습니다." />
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
                  ? '영업 회차 커서가 만료되었어요'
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
        <StatusView tone="empty" title="등록된 영업 회차가 없어요" description="이 매장에 등록된 영업 회차가 없습니다. 영업 일정을 등록한 뒤 다시 조회해 주세요." />
      ) : null}

      {sessions.map((session) => {
        const selected = selectedSessionId === session.id
        const unavailableReason = describeSessionUnavailability(session)
        const disabled = !session.adSelectable
        return (
          <Pressable
            key={session.id}
            accessibilityRole="button"
            accessibilityState={{ selected: !disabled && selected, disabled }}
            disabled={disabled}
            onPress={() => selectSession(session)}
            style={[styles.store, !disabled && selected && styles.storeSelected, disabled && styles.disabledOption]}
          >
            <View style={styles.optionBody}>
              <View style={styles.rowBetween}>
                <Text style={styles.text}>{session.placeName ?? '장소 미지정'}</Text>
                {disabled ? (
                  <StatusBadge tone="gray" label={unavailableReason ?? '선택 불가'} />
                ) : selected ? (
                  <StatusBadge tone="green" label="선택됨" />
                ) : null}
              </View>
              <Text style={styles.small}>{formatKstSessionRange(session.startAt, session.endAt, session.earlyEndAt)}</Text>
              {disabled ? <Text style={styles.small}>광고 선택 불가</Text> : null}
            </View>
            {!disabled ? <Text style={styles.small}>{selected ? '선택됨' : '선택'}</Text> : null}
          </Pressable>
        )
      })}

      {sessionsNextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="영업 회차 더 불러오기"
          loading={sessionsLoadingMore}
          disabled={!hasStoreAccess || sessionsLoading || sessionsLoadingMore}
          onPress={() => { if (storeId && sessionsNextAfter) void fetchSessionPage(storeId, sessionsNextAfter) }}
        />
      ) : null}
    </AppCard>

    <AppCard style={styles.form}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>원본 사진 업로드 (raw JPEG · source_asset_id)</Text>
        <StatusBadge tone={visibleUploadedSourceAsset ? 'green' : 'gray'} label={visibleUploadedSourceAsset ? 'JPEG 연결됨' : '선택 사항'} />
      </View>
      <Text style={styles.small}>사진 선택 시 EXIF 방향 반영·비율 유지·업스케일 금지·최대 변 4096px·총 12MP·JPEG 10MiB 이하로 변환하며, 업로드 완료까지 동일 변환 바이트를 보존해 재시도합니다. 해시는 서버가 계산한 SHA-256만 저장합니다.</Text>
      {visibleSourcePreviewSource ? <Image source={visibleSourcePreviewSource} style={styles.resultImage} /> : null}
      {visibleUploadedSourceAsset ? (
        <Text style={styles.feedback}>
          실제 Backend 원본 JPEG 등록 완료 · {visibleUploadedSourceAsset.width}×{visibleUploadedSourceAsset.height} · {(visibleUploadedSourceAsset.byteLength / 1024).toFixed(1)}KB · 서버 계산 SHA-256 {visibleUploadedSourceAsset.sha256.slice(0, 12)}…
        </Text>
      ) : null}
      {sourceError ? (
        <StatusView
          tone={sourceError.kind === 'auth' || sourceError.kind === 'forbidden' || sourceError.kind === 'not-found' ? 'locked' : 'error'}
          title={sourceError.kind === 'auth' ? '로그인이 만료되었어요 (401)' : '원본 JPEG 업로드에 실패했어요'}
          description={sourceError.message}
          actionLabel={
            sourceError.kind === 'auth'
              ? '다시 로그인'
              : canRetryPreparedSource
                ? '보존된 JPEG 바이트로 재시도'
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
      <View style={styles.chips}>
        <AppButton style={styles.halfButton} variant="secondary" label={sourceUploading ? 'JPEG 업로드 중…' : visibleUploadedSourceAsset ? '원본 사진 다시 선택' : '사진 선택·JPEG 업로드'} loading={sourceUploading} disabled={!hasStoreAccess || sourceUploading} onPress={() => void uploadAdSourceJpeg()} />
        {visibleUploadedSourceAsset ? (
          <AppButton style={styles.halfButton} variant="ghost" label="원본 사진 해제" disabled={sourceUploading} onPress={() => { sourceUploadAttemptRef.current?.dispose(); sourceUploadAttemptRef.current = null; setCanRetryPreparedSource(false); setUploadedSourceAsset(null); setSourceAssetContext(''); sourcePreviewRef.current?.clear(); setSourcePreviewSource(null); setSourceError(null) }} />
        ) : null}
      </View>
    </AppCard>

    <AppCard style={styles.form}>
      <Text style={styles.heading}>광고 문구 옵션</Text>
      <FormField label="광고 분위기 (mood)" optional value={mood} onChangeText={setMood} maxLength={20} helper={`${Array.from(mood.trim()).length}/20자 · 실제 LLM 실행 규격 20자 이내`} />
      <FormField label="프로모션 (promotion)" optional value={promotion} onChangeText={setPromotion} maxLength={100} helper={`${Array.from(promotion.trim()).length}/100자 · 실제 LLM 실행 규격 100자 이내`} />
      {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
    </AppCard>

    <AppButton
      label="접수 내용 확인"
      disabled={!canSubmitSelection || sourceUploading}
      onPress={proceedWithLoadedSelection}
    />

    {allowManualRehearsal ? <AppButton variant="ghost" label={showRehearsalInput ? '개발·리허설용 식별자 입력 접기' : '개발·리허설용 식별자 직접 입력 열기'} onPress={() => setShowRehearsalInput(value => !value)} /> : null}
    {allowManualRehearsal && showRehearsalInput ? <>
      <AppCard style={styles.form}>
        <Text style={styles.heading}>개발·리허설용 직접 접수</Text>
        <Text style={styles.small}>Backend에 등록된 실제 식별자만 사용합니다. 이름이나 예시 값을 실제 식별자로 대체하지 않습니다.</Text>
        <FormField label="메뉴 식별자 (여러 개는 쉼표로 구분)" value={menuIds} onChangeText={setMenuIds} autoCapitalize="none" />
        <FormField label="대표 메뉴 식별자" value={featuredMenuId} onChangeText={setFeaturedMenuId} autoCapitalize="none" />
        <FormField label="영업 회차 식별자" value={sessionId} onChangeText={setSessionId} autoCapitalize="none" />
        <FormField label="원본 JPEG 자산 식별자 (source_asset_id)" optional value={manualSourceAssetId} onChangeText={setManualSourceAssetId} autoCapitalize="none" />
        <FormField label="광고 분위기" optional value={mood} onChangeText={setMood} maxLength={20} helper={`${Array.from(mood.trim()).length}/20자`} />
        <FormField label="프로모션" optional value={promotion} onChangeText={setPromotion} maxLength={100} helper={`${Array.from(promotion.trim()).length}/100자`} />
        {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
      </AppCard>
      <AppButton label="직접 입력으로 접수 내용 확인" disabled={!hasOwnerAccess || !selectedStore} onPress={() => proceedWith(menuIds, featuredMenuId, sessionId, manualSourceAssetId || visibleUploadedSourceAsset?.id)} />
    </> : null}
    <AppButton variant="ghost" label="광고 작업 이력 보기" onPress={() => navigation.navigate('BackendAdHistory', storeId ? { initialStoreId: storeId } : undefined)} />
    <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => { Keyboard.dismiss(); navigation.goBack() }} />
  </AppScreen>
}

export function BackendAdHistoryScreen({ navigation, route }: HistoryProps) {
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const initialStoreId = requestedStoreId && backendOwnerStores.some(store => store.id === requestedStoreId)
    ? requestedStoreId
    : (backendOwnerStores[0]?.id ?? '')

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
    <AppScreen eyebrow="OWNER · AD HISTORY" title="광고 작업 이력" subtitle="접수된 광고 작업을 최신순으로 조회합니다. 목록 상태는 접수(admission) 기준이며 생성 완료 여부는 상세 화면의 확정 결과 조회에서 확인합니다.">
      <AppCard style={styles.form}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>조회할 관리 매장</Text>
          <AppButton
            variant="ghost"
            label="새로고침"
            style={styles.copyBtn}
            disabled={!hasStoreAccess || loading || loadingMore}
            onPress={() => { if (storeId) void fetchJobPage(storeId) }}
          />
        </View>
        {backendOwnerStores.map(store => (
          <Pressable
            key={store.id}
            accessibilityRole="button"
            accessibilityState={{ selected: storeId === store.id }}
            onPress={() => setStoreId(store.id)}
            style={[styles.store, storeId === store.id && styles.storeSelected]}
          >
            <Text style={styles.text}>{store.name}</Text>
            <Text style={styles.small}>{storeId === store.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? (
        <StatusView tone="loading" title="광고 작업 이력 불러오는 중" description="선택한 관리 매장의 접수 이력을 조회하고 있습니다." />
      ) : null}

      {error ? (
        <StatusView
          tone={isRevocationErrorKind(error.kind) ? 'locked' : 'error'}
          title={
            error.kind === 'auth'
              ? '로그인이 만료되었어요'
              : error.kind === 'unavailable'
                ? '이력 조회 서비스가 일시 지연 중이에요'
                : error.kind === 'invalid-query'
                  ? '이력 조회 커서가 만료되었어요'
                  : '광고 작업 이력을 불러오지 못했어요'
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
          title="접수된 광고 작업 이력이 없어요"
          description="이 매장에서 접수한 광고 작업이 없습니다. 새 광고 작업을 접수해 보세요."
          actionLabel="광고 작업 접수"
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
        >
          <AppCard style={styles.form}>
            <View style={styles.rowBetween}>
              <Text style={styles.subHeading}>{summarizeJobMenus(job)}</Text>
              <StatusBadge tone={admissionBadgeTone(job.state)} label={`접수 · ${ownerAdStateLabel[job.state]}`} />
            </View>
            <Text style={styles.small}>
              영업 회차: {formatKstSessionRange(job.inputSnapshot.session.start_at, job.inputSnapshot.session.end_at)}
              {job.inputSnapshot.session.place_name ? ` · ${job.inputSnapshot.session.place_name}` : ''}
            </Text>
            {job.inputSnapshot.mood ? <Text style={styles.small}>분위기: {job.inputSnapshot.mood}</Text> : null}
            {job.inputSnapshot.promotion ? <Text style={styles.small}>프로모션: {job.inputSnapshot.promotion}</Text> : null}
            <Text style={styles.small}>접수 시각: {formatKstDateTime(job.createdAt)} · 갱신: {formatKstDateTime(job.updatedAt)}</Text>
            <Text style={styles.small}>버전 {job.version} · 눌러서 상태·확정 결과 조회 (읽기 전용)</Text>
          </AppCard>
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

      <AppButton label="새 광고 작업 접수" onPress={() => navigation.navigate('OwnerAdCreator')} />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.navigate('OwnerTabs')} />
    </AppScreen>
  )
}

export function BackendAdReviewScreen({ navigation, route }: ReviewProps) {
  const selection = route.params.backendSelection
  const showDevIds = (typeof __DEV__ !== 'undefined' && __DEV__) || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'
  if (!selection) return <AppScreen title="광고 접수"><StatusView tone="error" title="접수 정보를 찾을 수 없어요" description="입력 화면에서 다시 시작해 주세요." /></AppScreen>
  return <AppScreen eyebrow="OWNER · REVIEW" title="접수 정보를 확인해 주세요" subtitle="접수 완료는 광고 생성 완료를 뜻하지 않습니다.">
    <AppCard style={styles.form}><Text style={styles.heading}>{selection.storeName}</Text>
      <Text style={styles.text}>선택 메뉴 {selection.input.menuIds.length}개 · 대표 메뉴 선택 완료</Text>
      <Text style={styles.text}>영업 회차 연결 준비 완료</Text>
      <Text style={styles.text}>{selection.input.sourceAssetId ? `원본 JPEG 사진 연결됨 (${shortRef(selection.input.sourceAssetId)}…)` : '원본 사진 미첨부 (선택 사항)'}</Text>
      {selection.input.mood ? <Text style={styles.text}>분위기: {selection.input.mood}</Text> : null}
      {selection.input.promotion ? <Text style={styles.text}>프로모션: {selection.input.promotion}</Text> : null}
      {showDevIds ? <Text style={styles.small}>리허설 참조 · 대표 {shortRef(selection.input.featuredMenuId)} / 회차 {shortRef(selection.input.sessionId)}</Text> : null}
      <Text style={styles.small}>메뉴 이름·가격과 영업 정보는 접수 시 Backend가 현재 DB 스냅샷에서 확인합니다.</Text>
    </AppCard>
    <AppButton label="광고 작업 접수" onPress={() => { Keyboard.dismiss(); navigation.replace('BackendAdJob', { backendSelection: selection }) }} />
    <AppButton variant="ghost" label="입력 수정" onPress={() => navigation.goBack()} />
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
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const resultBusyRef = useRef(false)
  const resultAccountIdRef = useRef<string | null>(accountId)
  const resultSelectionKeyRef = useRef<string | null>(null)
  const displayedResultRef = useRef<OwnerAdResult | null>(null)
  const alive = useRef(false)
  const epoch = useRef(0)

  const clearDisplayedResult = () => {
    pendingResultRequestRef.current?.cancel()
    pendingResultRequestRef.current = null
    displayResultRequestRef.current?.cancel()
    displayResultRequestRef.current = null
    resultBusyRef.current = false
    resultAccountIdRef.current = null
    resultSelectionKeyRef.current = null
    displayedResultRef.current = null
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
    busyRef.current = true; setBusy(true); setError(''); setSessionExpired(false)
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
          setError('세션이 만료되었습니다. 다시 로그인해 주세요.')
        }
        return
      }
      const response = flow.readOnly
        ? await flow.refresh(token)
        : (refresh && flow.job ? await flow.refresh(token) : await flow.submit!(token))
      if (!alive.current || currentEpoch !== epoch.current || currentAccessContext !== accessContextRef.current || !response) return
      const job = 'job' in response ? response.job : response.item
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
        setError(ownerAdFailure(caught))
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

  if ((!selection && !existingJobParam) || !hasStoreAccess) {
    return <AppScreen title="광고 작업"><StatusView tone="locked" title="매장 관리 권한을 확인할 수 없어요" description="관리 매장 목록을 다시 확인해 주세요." actionLabel="관리 매장으로" onAction={() => navigation.navigate('OwnerTabs')} /></AppScreen>
  }

  const visibleResult = focused && hasStoreAccess && resultAccountIdRef.current === accountId
    && resultSelectionKeyRef.current === targetKey ? result : null
  const visibleJob = focused && hasStoreAccess && flowRef.current?.key === targetKey ? currentJob : null
  const lifecycle = resolveAdLifecycleView(visibleJob, visibleResult)
  const availableAssets = visibleResult ? OWNER_RESULT_ASSET_NAMES.filter(name => Boolean(imageSources[name])) : []
  const activeSource = visibleResult ? (imageSources[selectedAsset] ?? null) : null
  const confirmed = visibleResult?.confirmedResult ?? null
  const confirmedRev = confirmed?.revision ?? null

  const handleImageDecodeError = (failedUri: string) => {
    const activeDisplay = displayResultRequestRef.current
    if (!activeDisplay || !activeDisplay.cancelForImage(failedUri)) return
    displayResultRequestRef.current = null
    setExpanded(false)
    setImageSources({})
    setImageFailed(true)
  }

  return <AppScreen eyebrow="OWNER · AD JOB" title="광고 작업 상태" subtitle="Backend 작업 상태·허용 동작(allowed_actions)·확정 결과를 구분해 표시합니다.">
    <AppCard style={styles.form}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>{targetStoreName}</Text>
        <StatusBadge tone={lifecycleBadgeTone(lifecycle.tone)} label={lifecycle.label} />
      </View>
      <Text style={styles.text}>{lifecycle.description}</Text>
      {visibleJob ? <Text style={styles.small}>접수 상태: {ownerAdStateLabel[visibleJob.state]} · 버전 {visibleJob.version}{visibleResult?.currentRevision !== null && visibleResult?.currentRevision !== undefined ? ` · 실행 revision ${visibleResult.currentRevision}` : ''}</Text> : <Text style={styles.small}>광고 접수를 확인하고 있어요.</Text>}
      {visibleJob ? <Text style={styles.small}>접수 시각: {formatKstDateTime(visibleJob.createdAt)} · 갱신: {formatKstDateTime(visibleJob.updatedAt)}</Text> : null}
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
      {lifecycle.reasonLabel ? <Text style={styles.reasonText}>{lifecycle.reasonLabel}</Text> : null}
      <Text style={styles.small}>
        {isReadOnlyExisting
          ? '기존 광고 작업 이력을 읽기 전용으로 조회합니다. 새 광고 작업을 생성(POST)하지 않습니다.'
          : '응답을 받지 못한 경우에도 같은 접수 키와 입력으로만 다시 확인합니다. 새 광고 작업을 자동 생성하지 않습니다.'}
      </Text>
    </AppCard>

    {lifecycle.isUnknown ? (
      <StatusView
        tone="locked"
        title="결과 불명(unknown) · 중복 실행 및 중복 게시 차단"
        description="외부 결과를 확인하는 중입니다. 일반 실패로 전환하지 않으며 중복 접수·임의 재생성·SNS 중복 게시를 모두 차단합니다. 상태 재조회만 허용됩니다."
      />
    ) : null}

    {lifecycle.channels.length > 0 ? (
      <AppCard style={styles.form}>
        <Text style={styles.heading}>채널별 진행 상태</Text>
        {lifecycle.channels.map(ch => (
          <View key={ch.channel} style={styles.channelRow}>
            <View style={styles.rowBetween}>
              <Text style={styles.text}>{ch.label} · 시도 {ch.attempt}회</Text>
              <StatusBadge tone={ch.state === 'stored' ? 'green' : ch.state === 'failed' ? 'red' : 'orange'} label={ch.stateLabel} />
            </View>
            {ch.reasonLabel ? <Text style={styles.small}>{ch.reasonLabel}</Text> : null}
            <AppButton
              variant="ghost"
              label={ch.retryControl.allowedByBackend ? `${ch.label} 재시도 (API 연동 대기)` : `${ch.label} 재시도 불가`}
              disabled={!ch.retryControl.enabled}
              onPress={() => undefined}
            />
          </View>
        ))}
      </AppCard>
    ) : null}

    <AppCard style={styles.form}>
      <Text style={styles.heading}>허용된 작업 제어 (allowed_actions)</Text>
      <View style={styles.chips}>
        <AppButton
          style={styles.halfButton}
          variant="ghost"
          label={lifecycle.actions.cancel.allowedByBackend ? '작업 취소 (API 대기)' : '작업 취소 불가'}
          disabled={!lifecycle.actions.cancel.enabled}
          onPress={() => undefined}
        />
        <AppButton
          style={styles.halfButton}
          variant="ghost"
          label={lifecycle.actions.regenerate.allowedByBackend ? '재생성 (API 대기)' : '재생성 차단'}
          disabled={!lifecycle.actions.regenerate.enabled}
          onPress={() => undefined}
        />
      </View>
      <Text style={styles.small}>
        {lifecycle.blocksDuplicateExecution
          ? lifecycle.actions.submitNew.reason
          : '모든 제어 버튼은 Backend allowed_actions 응답과 실제 HTTP API 연결 여부에 따라 활성화됩니다.'}
      </Text>
    </AppCard>

    <AppCard style={styles.form}>
      <View style={styles.rowBetween}>
        <Text style={styles.heading}>Instagram 게시 상태</Text>
        <StatusBadge tone={lifecycleBadgeTone(lifecycle.publish.tone)} label={lifecycle.publish.label} />
      </View>
      <Text style={styles.text}>{lifecycle.publish.description}</Text>
      <Text style={styles.small}>{lifecycle.publish.contractStatusNote}</Text>
      <AppButton
        variant="secondary"
        label={lifecycle.publish.key === 'unknown' ? '게시 결과 불명 · 중복 게시 차단' : 'SNS 게시 (Backend HTTP 연동 대기)'}
        disabled={!lifecycle.publish.publishControl.enabled}
        onPress={() => undefined}
      />
    </AppCard>

    {visibleJob && events.length ? <AppCard style={styles.form}><Text style={styles.heading}>진행 이력</Text>{events.map(event => <Text key={event.version} style={styles.text}>버전 {event.version} · {ownerAdStateLabel[event.state]} · {formatKstDateTime(event.happenedAt)}</Text>)}{moreEvents ? <Text style={styles.small}>추가 이력은 현재 화면에 표시되지 않았습니다.</Text> : null}</AppCard> : null}
    {error ? <StatusView tone="error" title="작업 상태를 확인하지 못했어요" description={error} actionLabel={sessionExpired ? '다시 로그인' : '다시 시도'} onAction={sessionExpired ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => void run(isReadOnlyExisting || Boolean(flowRef.current?.value.job))} /> : null}
    <AppButton label={isReadOnlyExisting || flowRef.current?.value.job ? '상태·이벤트 다시 조회' : '같은 접수 키로 다시 확인'} loading={busy} disabled={busy} onPress={() => void run(isReadOnlyExisting || Boolean(flowRef.current?.value.job))} />
    <AppButton variant="secondary" label={resultLoading ? '확정 결과 불러오는 중…' : '확정 결과 조회'} loading={resultLoading} disabled={busy || resultLoading || !flowRef.current?.value.job} onPress={() => void readResult()} />

    {resultLoading ? <StatusView tone="loading" title="확정 결과 조회 중" description="동일 revision의 문구(긴 게시글·짧은 게시글)와 이미지를 확인하고 있어요." /> : null}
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
      <AppCard style={styles.form}>
        <Text style={styles.heading}>확정된 광고 결과 · revision {confirmed.revision}</Text>
        <Text style={styles.small}>동일 확정 revision({confirmed.revision})의 문구와 이미지를 함께 표시합니다. 신규 v6z6 저장·조회 연결은 Backend 후속 작업 진행 중입니다.</Text>

        {availableAssets.length > 1 ? (
          <View style={styles.chips}>
            {availableAssets.map(name => (
              <Chip key={name} label={ASSET_LABELS[name]} selected={selectedAsset === name} onPress={() => { setSelectedAsset(name); setImageFailed(false) }} />
            ))}
          </View>
        ) : null}

        {activeSource && !imageFailed && imageRevision === confirmedRev ? (
          <Pressable accessibilityRole="button" accessibilityLabel={`확정 결과 이미지 전체화면 보기 · ${ASSET_LABELS[selectedAsset]}`} onPress={() => { setExpanded(true); setZoom(1) }}>
            <Image
              source={activeSource}
              style={styles.resultImage}
              onError={() => handleImageDecodeError(activeSource.uri)}
            />
          </Pressable>
        ) : (
          <Text style={styles.small}>결과 이미지를 표시할 수 없습니다. 수동 재시도하거나 문구를 별도로 확인할 수 있습니다.</Text>
        )}

        <View style={styles.copySection}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>긴 SNS 게시글</Text>
            <AppButton label="긴 게시글 복사" variant="secondary" style={styles.copyBtn} onPress={() => void copyText('긴 SNS 게시글', confirmed.caption)} />
          </View>
          <Text selectable style={styles.text}>{confirmed.caption}</Text>
        </View>

        <View style={styles.copySection}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>짧은 SNS 게시글</Text>
            <AppButton label="짧은 게시글 복사" variant="secondary" disabled={!confirmed.shortPost} style={styles.copyBtn} onPress={() => void copyText('짧은 SNS 게시글', confirmed.shortPost)} />
          </View>
          {confirmed.shortPost ? (
            <Text selectable style={styles.text}>{confirmed.shortPost}</Text>
          ) : (
            <Text style={styles.unready}>미준비 · 짧은 게시글이 아직 제공되지 않았습니다. 긴 게시글을 대신 복제하지 않습니다.</Text>
          )}
        </View>

        <View style={styles.copySection}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>해시태그</Text>
            <AppButton label="해시태그 복사" variant="ghost" style={styles.copyBtn} onPress={() => void copyText('해시태그', confirmed.hashtags.join(' '))} />
          </View>
          <Text selectable style={styles.small}>{confirmed.hashtags.join(' ')}</Text>
        </View>

        <View style={styles.copySection}>
          <View style={styles.rowBetween}>
            <Text accessibilityRole="header" style={styles.subHeading}>랜딩 페이지 소개</Text>
            <AppButton label="랜딩 소개 복사" variant="ghost" style={styles.copyBtn} onPress={() => void copyText('랜딩 페이지 소개', confirmed.landingIntro)} />
          </View>
          <Text selectable style={styles.small}>{confirmed.landingIntro}</Text>
        </View>

        <View style={styles.chips}>
          <AppButton style={styles.halfButton} variant="secondary" label="전체 문구 공유·복사" onPress={() => void shareConfirmedCopy()} />
          <AppButton style={styles.halfButton} variant="ghost" label="이미지 저장 안내" onPress={() => setActionFeedback('인증된 no-store R2 자산의 기기 파일 다운로드는 후속 연동 범위입니다. 토큰이나 내부 경로는 공유하지 않습니다.')} />
        </View>
        {actionFeedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{actionFeedback}</Text> : null}
        <Text style={styles.small}>편집·승인·게시 API는 연결되지 않았습니다. 확정된 조회 결과만 표시합니다.</Text>
      </AppCard>
    ) : !resultLoading && !resultError ? (
      <StatusView tone="empty" title="확정된 광고 결과가 아직 없어요" description="접수·처리·결과 확정은 별개이며 confirmed_result가 null인 상태입니다. X-024 비게시 Archive 결과와도 분리됩니다." />
    ) : null}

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
    {isReadOnlyExisting ? <AppButton variant="ghost" label="광고 이력으로 돌아가기" onPress={() => navigation.goBack()} /> : null}
    <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.navigate('OwnerTabs')} />
  </AppScreen>
}

const styles = StyleSheet.create({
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
  store: { padding: spacing.md, borderRadius: 14, backgroundColor: colors.orangeSoft, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: spacing.sm },
  storeSelected: { borderWidth: 1, borderColor: colors.orange },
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
