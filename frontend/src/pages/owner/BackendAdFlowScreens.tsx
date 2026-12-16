import * as Clipboard from 'expo-clipboard'
import * as Crypto from 'expo-crypto'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Modal, Platform, Pressable, Share, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { ApiClientError } from '../../api/client'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { createOwnerAdFlow, loadPublicStoreAdSelection, ownerAdFailure, ownerAdStateLabel, validatedAdSelection, type PublicStoreAdSelectionResult } from '../../features/ownerApi/adFlow'
import { resolveAdLifecycleView, type AdLifecycleTone } from '../../features/ownerApi/adLifecycle'
import type { OwnerAdJob, OwnerAdJobEvent } from '../../api/ownerAdJobs'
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

function shortRef(id: string): string {
  return id.slice(0, 8)
}

function formatKstSessionRange(startIso: string, endIso: string): string {
  const start = new Date(startIso)
  const end = new Date(endIso)
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime())) return `${startIso} ~ ${endIso}`
  try {
    const dateFmt = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', weekday: 'short' })
    const timeFmt = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false })
    return `${dateFmt.format(start)} ${timeFmt.format(start)}–${timeFmt.format(end)}`
  } catch {
    return `${startIso} ~ ${endIso}`
  }
}

export function BackendAdCreatorScreen({ navigation }: CreatorProps) {
  const { backendOwnerStores, hasOwnerAccess } = useAppState()
  const [storeId, setStoreId] = useState(backendOwnerStores[0]?.id ?? '')
  const [catalogReload, setCatalogReload] = useState(0)
  const [catalogLoading, setCatalogLoading] = useState(false)
  const [catalog, setCatalog] = useState<PublicStoreAdSelectionResult | null>(null)
  const [selectedMenuIds, setSelectedMenuIds] = useState<string[]>([])
  const [selectedFeaturedMenuId, setSelectedFeaturedMenuId] = useState('')
  const [selectedSessionId, setSelectedSessionId] = useState('')
  const [menuIds, setMenuIds] = useState('')
  const [featuredMenuId, setFeaturedMenuId] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [mood, setMood] = useState('')
  const [promotion, setPromotion] = useState('')
  const [error, setError] = useState('')
  const [showRehearsalInput, setShowRehearsalInput] = useState(false)
  const allowManualRehearsal = __DEV__ || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'
  const selectedStore = backendOwnerStores.find(store => store.id === storeId)

  useEffect(() => {
    if (backendOwnerStores.length === 0) {
      setStoreId('')
      return
    }
    if (!storeId || !backendOwnerStores.some(store => store.id === storeId)) {
      setStoreId(backendOwnerStores[0]?.id ?? '')
    }
  }, [backendOwnerStores, storeId])

  useEffect(() => {
    setSelectedMenuIds([])
    setSelectedFeaturedMenuId('')
    setSelectedSessionId('')
    setError('')
    if (!hasOwnerAccess || !storeId) {
      setCatalog(null)
      setCatalogLoading(false)
      return
    }
    const controller = new AbortController()
    setCatalogLoading(true)
    void loadPublicStoreAdSelection(storeId, controller.signal).then((loaded) => {
      if (controller.signal.aborted || loaded.status === 'cancelled') return
      setCatalog(loaded)
      if (loaded.status === 'ready') {
        const availableMenus = loaded.menus.filter(item => !item.isSoldOut)
        if (availableMenus.length === 1 && availableMenus[0]) {
          setSelectedMenuIds([availableMenus[0].id])
          setSelectedFeaturedMenuId(availableMenus[0].id)
        }
        if (loaded.sessions.length === 1 && loaded.sessions[0]) {
          setSelectedSessionId(loaded.sessions[0].id)
        }
      }
    }).finally(() => {
      if (!controller.signal.aborted) setCatalogLoading(false)
    })
    return () => controller.abort()
  }, [hasOwnerAccess, storeId, catalogReload])

  const toggleMenu = (id: string) => {
    setError('')
    setSelectedMenuIds((prev) => {
      if (prev.includes(id)) {
        const nextList = prev.filter(item => item !== id)
        if (selectedFeaturedMenuId === id) setSelectedFeaturedMenuId(nextList[0] ?? '')
        return nextList
      }
      if (prev.length >= 10) return prev
      const nextList = [...prev, id]
      if (!selectedFeaturedMenuId) setSelectedFeaturedMenuId(id)
      return nextList
    })
  }

  const proceedWith = (rawMenuIds: string, rawFeaturedId: string, rawSessionId: string) => {
    Keyboard.dismiss()
    if (!hasOwnerAccess || !selectedStore) return
    try {
      const input = validatedAdSelection(storeId, rawMenuIds, rawFeaturedId, rawSessionId, mood, promotion)
      setError('')
      navigation.navigate('BackendAdReview', { backendSelection: { storeId, storeName: selectedStore.name, input, key: Crypto.randomUUID() } })
    } catch {
      setError('관리 매장과 실제 메뉴·영업 회차 선택을 확인해 주세요.')
    }
  }

  const readyMenus = catalog?.status === 'ready' ? catalog.menus : []
  const readySessions = catalog?.status === 'ready' ? catalog.sessions : []
  const canSubmitPublicSelection = Boolean(
    hasOwnerAccess && selectedStore && catalog?.status === 'ready'
    && selectedMenuIds.length > 0 && selectedFeaturedMenuId && selectedSessionId,
  )

  return <AppScreen eyebrow="OWNER · AD JOB" title="광고 접수" subtitle="확정된 Backend 계약과 관리 매장 권한을 기준으로 동작합니다.">
    <AppCard style={styles.form}>
      <Text style={styles.heading}>관리 가능한 매장</Text>
      {backendOwnerStores.map(store => <Pressable key={store.id} accessibilityRole="button" accessibilityState={{ selected: storeId === store.id }} onPress={() => setStoreId(store.id)} style={[styles.store, storeId === store.id && styles.storeSelected]}><Text style={styles.text}>{store.name}</Text><Text style={styles.small}>{storeId === store.id ? '선택됨' : '선택'}</Text></Pressable>)}
    </AppCard>

    {catalogLoading ? (
      <StatusView tone="loading" title="공개 등록 메뉴·영업 회차 불러오는 중" description="선택한 관리 매장의 실제 메뉴와 영업 회차를 조회하고 있습니다." />
    ) : catalog?.status === 'ready' ? (
      <>
        <AppCard style={styles.form}>
          <View style={styles.rowBetween}>
            <Text style={styles.heading}>메뉴 선택 (최대 10개)</Text>
            <AppButton variant="ghost" label="새로고침" style={styles.copyBtn} onPress={() => setCatalogReload(v => v + 1)} />
          </View>
          <Text style={styles.small}>공개 등록된 메뉴·영업 회차 기준입니다. 비공개 메뉴·임시 회차는 점주 전용 선택 목록 API 연동 대기 중입니다.</Text>
          {readyMenus.length === 0 ? (
            <Text style={styles.small}>공개 조회에 등록된 메뉴가 없습니다.</Text>
          ) : readyMenus.map((menu) => {
            const selected = selectedMenuIds.includes(menu.id)
            const featured = selectedFeaturedMenuId === menu.id
            return (
              <Pressable
                key={menu.id}
                accessibilityRole="button"
                accessibilityState={{ selected, disabled: menu.isSoldOut }}
                disabled={menu.isSoldOut}
                onPress={() => toggleMenu(menu.id)}
                style={[styles.store, selected && styles.storeSelected, menu.isSoldOut && styles.disabledOption]}
              >
                <View style={styles.optionBody}>
                  <Text style={styles.text}>{menu.name}{featured ? ' · 대표' : ''}</Text>
                  <Text style={styles.small}>{menu.price !== null ? `${menu.price.toLocaleString('ko-KR')}원` : '가격 미정'}{menu.isSoldOut ? ' · 품절(접수 불가)' : ''}</Text>
                </View>
                <Text style={styles.small}>{menu.isSoldOut ? '품절' : selected ? '선택됨' : '선택'}</Text>
              </Pressable>
            )
          })}
          {selectedMenuIds.length > 1 ? (
            <View style={styles.copySection}>
              <Text style={styles.subHeading}>대표 메뉴 지정</Text>
              <View style={styles.chips}>
                {selectedMenuIds.map((id) => {
                  const found = readyMenus.find(item => item.id === id)
                  return <Chip key={id} label={found?.name ?? shortRef(id)} selected={selectedFeaturedMenuId === id} onPress={() => setSelectedFeaturedMenuId(id)} />
                })}
              </View>
            </View>
          ) : null}
        </AppCard>

        <AppCard style={styles.form}>
          <Text style={styles.heading}>영업 회차 선택</Text>
          {readySessions.length === 0 ? (
            <Text style={styles.small}>공개 조회에 확인된 현재·예정 영업 회차가 없습니다. 비공개·임시 회차는 점주 전용 API 연동 대기 중입니다.</Text>
          ) : readySessions.map((session) => {
            const selected = selectedSessionId === session.id
            return (
              <Pressable
                key={session.id}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                onPress={() => { setSelectedSessionId(session.id); setError('') }}
                style={[styles.store, selected && styles.storeSelected]}
              >
                <View style={styles.optionBody}>
                  <Text style={styles.text}>{session.kind === 'current' ? '현재 영업 회차' : '예정 영업 회차'} · {session.placeName ?? '장소 미지정'}</Text>
                  <Text style={styles.small}>{formatKstSessionRange(session.startAt, session.endAt)}</Text>
                </View>
                <Text style={styles.small}>{selected ? '선택됨' : '선택'}</Text>
              </Pressable>
            )
          })}
        </AppCard>

        <AppCard style={styles.form}>
          <Text style={styles.heading}>광고 문구 옵션</Text>
          <FormField label="광고 분위기 (mood)" optional value={mood} onChangeText={setMood} maxLength={100} helper="v6z6 생성 기준 20자 이내를 권장합니다." />
          <FormField label="프로모션 (promotion)" optional value={promotion} onChangeText={setPromotion} maxLength={1000} />
          {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
        </AppCard>

        <AppButton
          label="접수 내용 확인"
          disabled={!canSubmitPublicSelection}
          onPress={() => proceedWith(selectedMenuIds.join(','), selectedFeaturedMenuId, selectedSessionId)}
        />
      </>
    ) : catalog?.status === 'private-store' ? (
      <StatusView tone="info" title="비공개 관리 매장 · 점주 전용 선택 목록 API 연동 대기 중" description="이 매장은 공개 조회에 노출되지 않은 비공개 매장입니다. 공개 API로 대체하지 않으며 점주 전용 메뉴·영업 회차 목록 API 확정 후 선택 UI가 활성화됩니다." />
    ) : catalog?.status === 'error' ? (
      <StatusView tone="error" title="메뉴·영업 회차 정보를 불러오지 못했어요" description={catalog.message} actionLabel="다시 조회" onAction={() => setCatalogReload(v => v + 1)} />
    ) : (
      <StatusView tone="info" title="메뉴·영업 회차 선택 API 연동 대기 중" description="관리 매장을 선택하면 공개 등록된 메뉴·영업 회차를 확인합니다." />
    )}

    {allowManualRehearsal ? <AppButton variant="ghost" label={showRehearsalInput ? '개발·리허설용 식별자 입력 접기' : '개발·리허설용 식별자 직접 입력 열기'} onPress={() => setShowRehearsalInput(value => !value)} /> : null}
    {allowManualRehearsal && showRehearsalInput ? <>
      <AppCard style={styles.form}>
        <Text style={styles.heading}>개발·리허설용 직접 접수</Text>
        <Text style={styles.small}>Backend에 등록된 실제 식별자만 사용합니다. 이름이나 예시 값을 실제 식별자로 대체하지 않습니다.</Text>
        <FormField label="메뉴 식별자 (여러 개는 쉼표로 구분)" value={menuIds} onChangeText={setMenuIds} autoCapitalize="none" />
        <FormField label="대표 메뉴 식별자" value={featuredMenuId} onChangeText={setFeaturedMenuId} autoCapitalize="none" />
        <FormField label="영업 회차 식별자" value={sessionId} onChangeText={setSessionId} autoCapitalize="none" />
        <FormField label="광고 분위기" optional value={mood} onChangeText={setMood} />
        <FormField label="프로모션" optional value={promotion} onChangeText={setPromotion} />
        {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
      </AppCard>
      <AppButton label="직접 입력으로 접수 내용 확인" disabled={!hasOwnerAccess || !selectedStore} onPress={() => proceedWith(menuIds, featuredMenuId, sessionId)} />
    </> : null}
    <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => { Keyboard.dismiss(); navigation.goBack() }} />
  </AppScreen>
}

export function BackendAdReviewScreen({ navigation, route }: ReviewProps) {
  const selection = route.params.backendSelection
  const showDevIds = __DEV__ || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'
  if (!selection) return <AppScreen title="광고 접수"><StatusView tone="error" title="접수 정보를 찾을 수 없어요" description="입력 화면에서 다시 시작해 주세요." /></AppScreen>
  return <AppScreen eyebrow="OWNER · REVIEW" title="접수 정보를 확인해 주세요" subtitle="접수 완료는 광고 생성 완료를 뜻하지 않습니다.">
    <AppCard style={styles.form}><Text style={styles.heading}>{selection.storeName}</Text>
      <Text style={styles.text}>선택 메뉴 {selection.input.menuIds.length}개 · 대표 메뉴 선택 완료</Text>
      <Text style={styles.text}>영업 회차 연결 준비 완료</Text>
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
  const selection = route.params.backendSelection
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const boundAccountRef = useRef<string | null>(accountId)
  if (accountId && boundAccountRef.current === null) boundAccountRef.current = accountId
  const accountMatches = accountId !== null && accountId === boundAccountRef.current
  const hasStoreAccess = Boolean(selection && accountMatches && hasOwnerAccess && backendOwnerStores.some(store => store.id === selection.storeId))
  const accessContext = JSON.stringify([accountId, selection?.key, selection?.storeId, hasStoreAccess, focused])
  const accessContextRef = useRef(accessContext)
  accessContextRef.current = accessContext
  const flowRef = useRef<{ key: string; value: ReturnType<typeof createOwnerAdFlow> } | null>(null)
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

    if (focused && selection && hasStoreAccess) {
      flowRef.current = { key: selection.key, value: createOwnerAdFlow(selection.storeId, selection.input, selection.key) }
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
  }, [focused, selection?.key, accountId, hasStoreAccess])

  const run = async (refresh: boolean) => {
    if (!selection || !hasStoreAccess || busyRef.current || !focused) return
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
      const response = refresh && flow.job ? await flow.refresh(token) : await flow.submit(token)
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
    if (!selection || !jobId || resultBusyRef.current || !focused || !hasStoreAccess) return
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
      const loaded = await request.load(selection.storeId, jobId, token)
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
      resultSelectionKeyRef.current = selection.key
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
      || resultAccountIdRef.current !== accountId || resultSelectionKeyRef.current !== selection?.key) return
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
      || resultAccountIdRef.current !== accountId || resultSelectionKeyRef.current !== selection?.key) return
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
    if (focused && selection && hasStoreAccess) {
      void run(false)
    }
  }, [focused, selection?.key, accountId, hasStoreAccess])

  if (!selection || !hasStoreAccess) {
    return <AppScreen title="광고 작업"><StatusView tone="locked" title="매장 관리 권한을 확인할 수 없어요" description="관리 매장 목록을 다시 확인해 주세요." actionLabel="관리 매장으로" onAction={() => navigation.navigate('OwnerTabs')} /></AppScreen>
  }

  const visibleResult = focused && hasStoreAccess && resultAccountIdRef.current === accountId
    && resultSelectionKeyRef.current === selection.key ? result : null
  const visibleJob = focused && hasStoreAccess && flowRef.current?.key === selection.key ? currentJob : null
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
        <Text style={styles.heading}>{selection.storeName}</Text>
        <StatusBadge tone={lifecycleBadgeTone(lifecycle.tone)} label={lifecycle.label} />
      </View>
      <Text style={styles.text}>{lifecycle.description}</Text>
      {visibleJob ? <Text style={styles.small}>접수 상태: {ownerAdStateLabel[visibleJob.state]} · 버전 {visibleJob.version}{visibleResult?.currentRevision !== null && visibleResult?.currentRevision !== undefined ? ` · 실행 revision ${visibleResult.currentRevision}` : ''}</Text> : <Text style={styles.small}>광고 접수를 확인하고 있어요.</Text>}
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
      <Text style={styles.small}>응답을 받지 못한 경우에도 같은 접수 키와 입력으로만 다시 확인합니다. 새 광고 작업을 자동 생성하지 않습니다.</Text>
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

    {visibleJob && events.length ? <AppCard style={styles.form}><Text style={styles.heading}>진행 이력</Text>{events.map(event => <Text key={event.version} style={styles.text}>버전 {event.version} · {ownerAdStateLabel[event.state]} · {event.happenedAt}</Text>)}{moreEvents ? <Text style={styles.small}>추가 이력은 현재 화면에 표시되지 않았습니다.</Text> : null}</AppCard> : null}
    {error ? <StatusView tone="error" title="작업 상태를 확인하지 못했어요" description={error} actionLabel={sessionExpired ? '다시 로그인' : '다시 시도'} onAction={sessionExpired ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => void run(Boolean(flowRef.current?.value.job))} /> : null}
    <AppButton label={flowRef.current?.value.job ? '상태·이벤트 다시 조회' : '같은 접수 키로 다시 확인'} loading={busy} disabled={busy} onPress={() => void run(Boolean(flowRef.current?.value.job))} />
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
