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
import { StatusView } from '../../components/StatusView'
import { createOwnerAdFlow, ownerAdFailure, ownerAdStateLabel, validatedAdSelection } from '../../features/ownerApi/adFlow'
import type { OwnerAdJobEvent } from '../../api/ownerAdJobs'
import { getOwnerAdResult, ownerResultImageSource, type OwnerAdResult, type OwnerResultAssetName } from '../../api/ownerAdResults'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type CreatorProps = NativeStackScreenProps<RootStackParamList, 'OwnerAdCreator'>
type ReviewProps = NativeStackScreenProps<RootStackParamList, 'BackendAdReview'>
type ProgressProps = NativeStackScreenProps<RootStackParamList, 'BackendAdJob'>

const ASSET_LABELS: Record<OwnerResultAssetName, string> = {
  sns_final: 'SNS 최종 이미지',
  app_thumbnail: '앱 썸네일',
  landing_image: '랜딩 이미지',
}

export function BackendAdCreatorScreen({ navigation }: CreatorProps) {
  const { backendOwnerStores, hasOwnerAccess } = useAppState()
  const [storeId, setStoreId] = useState(backendOwnerStores[0]?.id ?? '')
  const [menuIds, setMenuIds] = useState('')
  const [featuredMenuId, setFeaturedMenuId] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [mood, setMood] = useState('')
  const [promotion, setPromotion] = useState('')
  const [error, setError] = useState('')
  const [showRehearsalInput, setShowRehearsalInput] = useState(false)
  const allowManualRehearsal = __DEV__ || process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1'
  const selectedStore = backendOwnerStores.find(store => store.id === storeId)
  const next = () => {
    Keyboard.dismiss()
    if (!hasOwnerAccess || !selectedStore) return
    try {
      const input = validatedAdSelection(storeId, menuIds, featuredMenuId, sessionId, mood, promotion)
      setError('')
      navigation.navigate('BackendAdReview', { backendSelection: { storeId, storeName: selectedStore.name, input, key: Crypto.randomUUID() } })
    } catch { setError('관리 매장과 실제 메뉴·영업 회차 UUID를 확인해 주세요.') }
  }
  return <AppScreen eyebrow="OWNER · AD JOB" title="광고 접수" subtitle="확정된 Backend 계약과 관리 매장 권한을 기준으로 동작합니다.">
    <AppCard style={styles.form}>
      <Text style={styles.heading}>관리 가능한 매장</Text>
      {backendOwnerStores.map(store => <Pressable key={store.id} accessibilityRole="button" accessibilityState={{ selected: storeId === store.id }} onPress={() => setStoreId(store.id)} style={[styles.store, storeId === store.id && styles.storeSelected]}><Text style={styles.text}>{store.name}</Text><Text style={styles.small}>{storeId === store.id ? '선택됨' : '선택'}</Text></Pressable>)}
    </AppCard>
    <StatusView tone="info" title="메뉴·영업 회차 선택 API 연동 대기 중" description="점주용 메뉴·영업 회차 목록 조회 API가 확정되기 전에는 일반 화면에서 UUID 직접 입력을 요구하지 않습니다. 선택 목록 API 연결 후 메뉴와 회차를 눌러 접수할 수 있습니다." />
    {allowManualRehearsal ? <AppButton variant="ghost" label={showRehearsalInput ? '개발·리허설용 식별자 입력 접기' : '개발·리허설용 식별자 직접 입력 열기'} onPress={() => setShowRehearsalInput(value => !value)} /> : null}
    {allowManualRehearsal && showRehearsalInput ? <>
      <AppCard style={styles.form}>
        <Text style={styles.heading}>개발·리허설용 직접 접수</Text>
        <Text style={styles.small}>Backend에 등록된 실제 UUID만 사용합니다. 이름이나 예시 값을 실제 식별자로 대체하지 않습니다.</Text>
        <FormField label="메뉴 UUID (여러 개는 쉼표로 구분)" value={menuIds} onChangeText={setMenuIds} autoCapitalize="none" />
        <FormField label="대표 메뉴 UUID" value={featuredMenuId} onChangeText={setFeaturedMenuId} autoCapitalize="none" />
        <FormField label="영업 회차 UUID" value={sessionId} onChangeText={setSessionId} autoCapitalize="none" />
        <FormField label="광고 분위기" optional value={mood} onChangeText={setMood} />
        <FormField label="프로모션" optional value={promotion} onChangeText={setPromotion} />
        {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
      </AppCard>
      <AppButton label="접수 내용 확인" disabled={!hasOwnerAccess || !selectedStore} onPress={next} />
    </> : null}
    <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => { Keyboard.dismiss(); navigation.goBack() }} />
  </AppScreen>
}

export function BackendAdReviewScreen({ navigation, route }: ReviewProps) {
  const selection = route.params.backendSelection
  if (!selection) return <AppScreen title="광고 접수"><StatusView tone="error" title="접수 정보를 찾을 수 없어요" description="입력 화면에서 다시 시작해 주세요." /></AppScreen>
  return <AppScreen eyebrow="OWNER · REVIEW" title="접수 정보를 확인해 주세요" subtitle="접수 완료는 광고 생성 완료를 뜻하지 않습니다.">
    <AppCard style={styles.form}><Text style={styles.heading}>{selection.storeName}</Text>
      <Text style={styles.text}>메뉴 {selection.input.menuIds.length}개 · 대표 메뉴 {selection.input.featuredMenuId}</Text>
      <Text style={styles.text}>영업 회차 {selection.input.sessionId}</Text>
      <Text style={styles.small}>메뉴 이름·가격과 영업 정보는 접수 시 Backend가 현재 DB 스냅샷에서 확인합니다.</Text>
    </AppCard>
    <AppButton label="광고 작업 접수" onPress={() => { Keyboard.dismiss(); navigation.replace('BackendAdJob', { backendSelection: selection }) }} />
    <AppButton variant="ghost" label="입력 수정" onPress={() => navigation.goBack()} />
  </AppScreen>
}

export function BackendAdJobScreen({ navigation, route }: ProgressProps) {
  const selection = route.params.backendSelection
  const { authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const flowRef = useRef<{ key: string; value: ReturnType<typeof createOwnerAdFlow> } | null>(null)
  const [jobText, setJobText] = useState('광고 접수를 확인하고 있어요.')
  const [events, setEvents] = useState<OwnerAdJobEvent[]>([])
  const [moreEvents, setMoreEvents] = useState(false)
  const [result, setResult] = useState<OwnerAdResult | null>(null)
  const [resultError, setResultError] = useState('')
  const [selectedAsset, setSelectedAsset] = useState<OwnerResultAssetName>('app_thumbnail')
  const [imageSources, setImageSources] = useState<Partial<Record<OwnerResultAssetName, ReturnType<typeof ownerResultImageSource>>>>({})
  const [imageFailed, setImageFailed] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [actionFeedback, setActionFeedback] = useState('')
  const [sessionExpired, setSessionExpired] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const alive = useRef(false)
  const epoch = useRef(0)
  useEffect(() => {
    alive.current = focused
    if (focused && selection) {
      flowRef.current = { key: selection.key, value: createOwnerAdFlow(selection.storeId, selection.input, selection.key) }
      setJobText('광고 접수를 확인하고 있어요.')
      setEvents([])
      setMoreEvents(false)
      setResult(null)
      setResultError('')
      setImageSources({})
      setImageFailed(false)
      setExpanded(false)
      setZoom(1)
      setActionFeedback('')
      setSessionExpired(false)
      setError('')
      setBusy(false)
    }
    return () => {
      alive.current = false
      epoch.current += 1
      busyRef.current = false
      flowRef.current?.value.cancel()
      flowRef.current = null
    }
  }, [focused, selection?.key])
  const run = async (refresh: boolean) => {
    if (!selection || !hasOwnerAccess || !backendOwnerStores.some(store => store.id === selection.storeId) || busyRef.current || !focused) return
    const currentEpoch = epoch.current
    busyRef.current = true; setBusy(true); setError(''); setSessionExpired(false)
    const flow = flowRef.current?.value
    try {
      const token = await getAccessToken()
      if (!alive.current || currentEpoch !== epoch.current || !flow || !token || authPhase !== 'authenticated') { if (alive.current && currentEpoch === epoch.current) { setSessionExpired(true); setError('세션이 만료되었습니다. 다시 로그인해 주세요.') }; return }
      const response = refresh && flow.job ? await flow.refresh(token) : await flow.submit(token)
      if (!alive.current || currentEpoch !== epoch.current || !response) return
      const job = 'job' in response ? response.job : response.item
      setJobText(`${ownerAdStateLabel[job.state]} · 작업 ${job.id} · 버전 ${job.version}`)
      if ('events' in response) { setEvents(response.events); setMoreEvents(response.nextAfterVersion !== null) }
    } catch (caught) {
      if (alive.current && currentEpoch === epoch.current) {
        if (caught instanceof ApiClientError && caught.status === 401) setSessionExpired(true)
        setError(ownerAdFailure(caught))
      }
    }
    finally { if (currentEpoch === epoch.current) { busyRef.current = false; if (alive.current) setBusy(false) } }
  }
  const readResult = async () => {
    const jobId = flowRef.current?.value.job?.id
    if (!selection || !jobId || busyRef.current || !focused || !hasOwnerAccess) return
    const currentEpoch = epoch.current
    busyRef.current = true; setBusy(true); setResultError(''); setActionFeedback('')
    try {
      const token = await getAccessToken()
      if (!alive.current || currentEpoch !== epoch.current) return
      if (!token || authPhase !== 'authenticated') throw new ApiClientError('세션이 만료되었습니다.', 'http', 401)
      const found = await getOwnerAdResult(selection.storeId, jobId, token)
      if (!alive.current || currentEpoch !== epoch.current) return
      const nextSources: Partial<Record<OwnerResultAssetName, ReturnType<typeof ownerResultImageSource>>> = {}
      const assetNames: OwnerResultAssetName[] = ['sns_final', 'app_thumbnail', 'landing_image']
      for (const name of assetNames) {
        const asset = found.confirmedResult?.assets[name]
        if (asset) nextSources[name] = ownerResultImageSource(asset, token)
      }
      const firstAvailable = assetNames.find(name => Boolean(nextSources[name])) ?? 'app_thumbnail'
      setSelectedAsset(firstAvailable)
      setImageSources(nextSources)
      setImageFailed(false)
      setResult(found)
    } catch (caught) {
      if (alive.current && currentEpoch === epoch.current) {
        if (caught instanceof ApiClientError && caught.status === 401) setSessionExpired(true)
        setResultError(ownerAdFailure(caught))
      }
    }
    finally { if (currentEpoch === epoch.current) { busyRef.current = false; if (alive.current) setBusy(false) } }
  }
  const shareConfirmedCopy = async () => {
    const confirmed = result?.confirmedResult
    if (!confirmed) return
    const text = `${confirmed.caption}\n${confirmed.hashtags.join(' ')}\n${confirmed.landingIntro}`
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(text)
        setActionFeedback('확정된 광고 문구를 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message: text })
    } catch { setActionFeedback('문구 공유를 완료하지 못했습니다.') }
  }
  useEffect(() => { if (focused && selection && hasOwnerAccess && backendOwnerStores.some(store => store.id === selection.storeId)) void run(false) }, [focused, selection?.key, hasOwnerAccess])
  if (!selection || !hasOwnerAccess || !backendOwnerStores.some(store => store.id === selection.storeId)) return <AppScreen title="광고 작업"><StatusView tone="locked" title="매장 관리 권한을 확인할 수 없어요" description="관리 매장 목록을 다시 확인해 주세요." actionLabel="관리 매장으로" onAction={() => navigation.navigate('OwnerTabs')} /></AppScreen>
  const availableAssets = (['sns_final', 'app_thumbnail', 'landing_image'] as const).filter(name => Boolean(imageSources[name]))
  const activeSource = imageSources[selectedAsset] ?? null
  return <AppScreen eyebrow="OWNER · AD JOB" title="광고 작업 상태" subtitle="실제 Backend 작업 상태이며 광고 결과와 게시 승인은 별도입니다.">
    <AppCard style={styles.form}><Text style={styles.heading}>{selection.storeName}</Text><Text style={styles.text}>{jobText}</Text>
      <Text style={styles.small}>접수 응답을 받지 못한 경우에도 같은 키와 입력으로만 다시 확인합니다. 새 광고 작업을 자동 생성하지 않습니다.</Text></AppCard>
    {events.length ? <AppCard style={styles.form}><Text style={styles.heading}>진행 이력</Text>{events.map(event => <Text key={event.version} style={styles.text}>버전 {event.version} · {ownerAdStateLabel[event.state]} · {event.happenedAt}</Text>)}{moreEvents ? <Text style={styles.small}>추가 이력은 현재 화면에 표시되지 않았습니다.</Text> : null}</AppCard> : null}
    {error ? <StatusView tone="error" title="작업 상태를 확인하지 못했어요" description={error} actionLabel={sessionExpired ? '다시 로그인' : undefined} onAction={sessionExpired ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : undefined} /> : null}
    <AppButton label={flowRef.current?.value.job ? '상태·이벤트 다시 조회' : '같은 접수 키로 다시 확인'} loading={busy} disabled={busy} onPress={() => void run(Boolean(flowRef.current?.value.job))} />
    <AppButton variant="ghost" label="확정 결과 조회" disabled={busy || !flowRef.current?.value.job} onPress={() => void readResult()} />
    {resultError ? <StatusView tone="error" title="결과를 확인하지 못했어요" description={resultError} actionLabel={sessionExpired ? '다시 로그인' : undefined} onAction={sessionExpired ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : undefined} /> : null}
    {result?.confirmedResult ? <AppCard style={styles.form}>
      <Text style={styles.heading}>확정된 광고 결과 · revision {result.confirmedResult.revision}</Text>
      {availableAssets.length > 1 ? <View style={styles.chips}>{availableAssets.map(name => <Chip key={name} label={ASSET_LABELS[name]} selected={selectedAsset === name} onPress={() => { setSelectedAsset(name); setImageFailed(false) }} />)}</View> : null}
      {activeSource && !imageFailed ? <Pressable accessibilityRole="button" accessibilityLabel="확정 결과 이미지 전체화면 보기" onPress={() => { setExpanded(true); setZoom(1) }}><Image source={activeSource} style={styles.resultImage} onError={() => setImageFailed(true)} /></Pressable> : <Text style={styles.small}>결과 이미지를 표시할 수 없습니다. 문구는 별도로 확인할 수 있습니다.</Text>}
      <Text selectable style={styles.text}>{result.confirmedResult.caption}</Text>
      <Text selectable style={styles.small}>{result.confirmedResult.hashtags.join(' ')}</Text>
      <Text selectable style={styles.small}>{result.confirmedResult.landingIntro}</Text>
      <View style={styles.chips}>
        <AppButton style={styles.halfButton} variant="secondary" label="문구 공유·복사" onPress={() => void shareConfirmedCopy()} />
        <AppButton style={styles.halfButton} variant="ghost" label="이미지 저장 안내" onPress={() => setActionFeedback('인증된 no-store R2 자산의 기기 파일 다운로드는 후속 연동 범위입니다. 토큰이나 내부 경로는 공유하지 않습니다.')} />
      </View>
      {actionFeedback ? <Text accessibilityRole="alert" style={styles.feedback}>{actionFeedback}</Text> : null}
      <Text style={styles.small}>편집·승인·게시 API는 연결되지 않았습니다. 조회 결과만 표시합니다.</Text>
    </AppCard> : <StatusView tone="empty" title="확정된 광고 결과가 아직 없어요" description="접수·처리·결과 확정은 별개입니다. X-024 비게시 저장 결과와도 별도입니다." />}
    <Modal visible={expanded} animationType="fade" onRequestClose={() => setExpanded(false)}><View style={styles.fullscreen}><View style={styles.zoomActions}><AppButton label="닫기" variant="ghost" onPress={() => setExpanded(false)} /><AppButton label="축소" variant="secondary" disabled={zoom <= 1} onPress={() => setZoom(v => Math.max(1, v - 0.5))} /><AppButton label={`${Math.round(zoom * 100)}%`} variant="ghost" onPress={() => setZoom(1)} /><AppButton label="확대" variant="secondary" disabled={zoom >= 3} onPress={() => setZoom(v => Math.min(3, v + 0.5))} /></View>{activeSource && !imageFailed ? <Image accessibilityLabel="확정 광고 이미지 확대 보기" source={activeSource} style={[styles.fullImage, { transform: [{ scale: zoom }] }]} resizeMode="contain" onError={() => setImageFailed(true)} /> : <Text style={styles.small}>이미지를 불러오지 못했습니다.</Text>}</View></Modal>
    <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.navigate('OwnerTabs')} />
  </AppScreen>
}

const styles = StyleSheet.create({ form: { gap: spacing.md }, heading: { color: colors.brown, fontSize: 17, fontWeight: '900' }, text: { color: colors.brown, fontSize: 13 }, small: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 }, error: { color: colors.danger, fontSize: 12 }, feedback: { color: colors.green, fontSize: 12, fontWeight: '800' }, store: { padding: spacing.md, borderRadius: 14, backgroundColor: colors.orangeSoft, flexDirection: 'row', justifyContent: 'space-between' }, storeSelected: { borderWidth: 1, borderColor: colors.orange }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, halfButton: { flex: 1 }, resultImage: { width: '100%', height: 190, borderRadius: 14, resizeMode: 'cover' }, fullscreen: { flex: 1, justifyContent: 'center', backgroundColor: colors.brown, overflow: 'hidden' }, fullImage: { width: '100%', height: '75%' }, zoomActions: { position: 'absolute', zIndex: 2, top: 56, left: spacing.md, right: spacing.md, flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm } })
