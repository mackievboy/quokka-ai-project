import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Location from 'expo-location'
import { Platform } from 'react-native'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'
import { KakaoMapView, initializeKakaoMapSDK, type KakaoMapError, type KakaoMapViewRef, type LabelScene } from '@react-native-kakao/map'

import { foodTrucks } from '../../api/mockData'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { resolveMapProvider } from '../../features/map/provider'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../../styles/theme'
import { PremiumPublicTruckCard } from '../../components/customer/PremiumPublicTruckCard'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicStoreList } from '../../features/publicRead/usePublicRead'
import { hasMappablePublicLocation, type MappablePublicStore } from '../../features/publicRead/mapLocation'

type LocationState = 'idle' | 'checking' | 'granted' | 'denied' | 'gps-off' | 'error'
type LocationSource = 'current' | 'last-known' | null
type NativeMapState = 'idle' | 'initializing' | 'ready' | 'error'
type CameraTarget = { source: 'location' | 'store'; coordinate: { latitude: number; longitude: number } }

const pinPositions = [
  { top: '27%', left: '21%' },
  { top: '43%', right: '17%' },
  { top: '57%', left: '44%' },
] as const

export function CustomerMapScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const [locationState, setLocationState] = useState<LocationState>('idle')
  const [region] = useState('')
  const [draftRegion, setDraftRegion] = useState('')
  const [regionSearchMessage, setRegionSearchMessage] = useState<string | null>(null)
  const [layers, setLayers] = useState(false)
  const [nativeMapState, setNativeMapState] = useState<NativeMapState>('idle')
  const [nativeMapReady, setNativeMapReady] = useState(false)
  const [nativeMapError, setNativeMapError] = useState<string | null>(null)
  const [nativeMapType, setNativeMapType] = useState<'normal' | 'skyview'>('normal')
  const mapRef = useRef<KakaoMapViewRef | null>(null)
  const [currentCoordinate, setCurrentCoordinate] = useState<{ latitude: number; longitude: number } | null>(null)
  const [locationSource, setLocationSource] = useState<LocationSource>(null)
  const [cameraTarget, setCameraTarget] = useState<CameraTarget | null>(null)
  const cameraRequestRef = useRef(Promise.resolve())
  const cameraRequestIdRef = useRef(0)
  const [selectedId, setSelectedId] = useState(foodTrucks[0]?.id)
  const backendMode = isOfficialPublicReadBackendEnabled()
  // Backend의 region은 활성 catalog code 계약이며 현재 Frontend에는 catalog가 없습니다.
  // 표시용 한글 지역명을 임의 code로 전송하지 않습니다.
  const publicStores = usePublicStoreList(backendMode, { limit: 50 })
  const nativeAppKey = process.env.EXPO_PUBLIC_KAKAO_NATIVE_APP_KEY?.trim() ?? ''
  const mapRequested = process.env.EXPO_PUBLIC_MAP_MODE === 'kakao'
  const nativeAvailable = Platform.OS !== 'web' && mapRequested && nativeAppKey.length > 0
  const mapProvider = resolveMapProvider(process.env.EXPO_PUBLIC_MAP_MODE, Platform.OS !== 'web', nativeAppKey.length > 0)
  const selectedTruck = useMemo(() => foodTrucks.find((truck) => truck.id === selectedId) ?? foodTrucks[0], [selectedId])
  const mappableStores = useMemo(() => publicStores.items.filter(hasMappablePublicLocation), [publicStores.items])
  const publicBounds = useMemo(() => {
    const latitudes = mappableStores.map((store) => store.displayLocation.latitude)
    const longitudes = mappableStores.map((store) => store.displayLocation.longitude)
    return {
      minLatitude: Math.min(...latitudes), maxLatitude: Math.max(...latitudes),
      minLongitude: Math.min(...longitudes), maxLongitude: Math.max(...longitudes),
    }
  }, [mappableStores])
  const selectedPublicStore = useMemo(() => mappableStores.find((store) => store.id === selectedId) ?? mappableStores[0] ?? null, [mappableStores, selectedId])
  const mapCoordinate = useMemo(() => {
    if (currentCoordinate) return currentCoordinate
    if (selectedPublicStore && hasMappablePublicLocation(selectedPublicStore)) return selectedPublicStore.displayLocation
    return { latitude: 37.5446, longitude: 127.0559 }
  }, [currentCoordinate, selectedPublicStore])
  const nativeLabels = useMemo<LabelScene>(() => ({
    layers: [{ id: 'public-stores', clickable: true, zOrder: 1 }],
    styles: [
      { id: 'store-label', levels: [{ level: 0, textLines: [{ fontSize: 12, color: '#FFFFFF', strokeColor: '#6B2F1B', strokeWidth: 2 }] }] },
      { id: 'current-location-label', levels: [{ level: 0, textLines: [{ fontSize: 18, color: '#2F80ED', strokeColor: '#FFFFFF', strokeWidth: 3 }] }] },
    ],
    labels: [
      ...mappableStores.map((store) => ({
        id: store.id,
        layerId: 'public-stores',
        styleId: 'store-label',
        coordinate: store.displayLocation,
        text: [{ value: '●' }],
        clickable: true,
      })),
      ...(currentCoordinate ? [{ id: 'current-location', layerId: 'public-stores', styleId: 'current-location-label', coordinate: currentCoordinate, text: [{ value: locationSource === 'last-known' ? '◌' : '●' }], clickable: false }] : []),
    ],
  }), [currentCoordinate, locationSource, mappableStores])

  useEffect(() => {
    let active = true
    if (!nativeAvailable) { setNativeMapState('idle'); return () => { active = false } }
    setNativeMapState('initializing'); setNativeMapError(null)
    void initializeKakaoMapSDK(nativeAppKey).then(() => {
      if (active) { setNativeMapState('ready'); setNativeMapReady(false) }
    }).catch((error: unknown) => {
      if (!active) return
      setNativeMapState('error')
      setNativeMapError(error instanceof Error ? error.message.slice(0, 160) : '카카오맵 SDK를 초기화하지 못했습니다.')
    })
    return () => { active = false }
  }, [nativeAppKey, nativeAvailable])
  useEffect(() => {
    if (!nativeMapReady || !cameraTarget) return
    const requestId = ++cameraRequestIdRef.current
    const target = cameraTarget
    cameraRequestRef.current = cameraRequestRef.current.catch(() => undefined).then(async () => {
      if (cameraRequestIdRef.current !== requestId) return
      try {
        await mapRef.current?.moveCamera({ ...target.coordinate, zoomLevel: 15, tilt: 0, rotation: 0 }, { duration: 500 })
      } catch {
        if (cameraRequestIdRef.current === requestId) setNativeMapError(target.source === 'location' ? '현재 위치로 지도를 이동하지 못했습니다.' : '매장 위치로 지도를 이동하지 못했습니다.')
      }
    })
  }, [cameraTarget, nativeMapReady])
  useEffect(() => {
    const firstStore = mappableStores[0]
    if (backendMode && firstStore && !mappableStores.some((store) => store.id === selectedId)) setSelectedId(firstStore.id)
  }, [backendMode, mappableStores, selectedId])

  const publicPinPosition = (store: MappablePublicStore) => {
    const latitudeSpan = publicBounds.maxLatitude - publicBounds.minLatitude
    const longitudeSpan = publicBounds.maxLongitude - publicBounds.minLongitude
    const vertical = latitudeSpan === 0 ? 0.5 : (publicBounds.maxLatitude - store.displayLocation.latitude) / latitudeSpan
    const horizontal = longitudeSpan === 0 ? 0.5 : (store.displayLocation.longitude - publicBounds.minLongitude) / longitudeSpan
    return { top: `${24 + vertical * 34}%`, left: `${14 + horizontal * 70}%` }
  }

  const selectPublicStore = (storeId: string) => {
    const store = mappableStores.find((item) => item.id === storeId)
    if (!store) return
    setSelectedId(store.id)
    setCameraTarget({ source: 'store', coordinate: store.displayLocation })
  }

  const requestLocation = async () => {
    setLocationState('checking')
    setLocationSource(null)
    setCurrentCoordinate(null)
    setCameraTarget(null)
    let enabled: boolean
    try { enabled = await Location.hasServicesEnabledAsync() } catch { setLocationState('error'); return }
    if (!enabled) { setLocationState('gps-off'); return }
    let permission: Location.PermissionResponse
    try { permission = await Location.requestForegroundPermissionsAsync() } catch { setLocationState('error'); return }
    if (!permission.granted) { setLocationState('denied'); return }
    try {
      const position = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High })
      if (!Number.isFinite(position.coords.latitude) || !Number.isFinite(position.coords.longitude)) throw new Error('invalid-coordinate')
      const coordinate = { latitude: position.coords.latitude, longitude: position.coords.longitude }
      setCurrentCoordinate(coordinate)
      setLocationSource('current')
      setCameraTarget({ source: 'location', coordinate })
      setLocationState('granted')
    } catch {
      try {
        const lastKnown = await Location.getLastKnownPositionAsync()
        if (!lastKnown || !Number.isFinite(lastKnown.coords.latitude) || !Number.isFinite(lastKnown.coords.longitude)) throw new Error('no-last-known-coordinate')
        const coordinate = { latitude: lastKnown.coords.latitude, longitude: lastKnown.coords.longitude }
        setCurrentCoordinate(coordinate)
        setLocationSource('last-known')
        setCameraTarget({ source: 'location', coordinate })
        setLocationState('granted')
      } catch { setLocationState('error') }
    }
  }

  const submitRegionSearch = () => {
    const nextRegion = draftRegion.trim()
    if (!nextRegion) return
    setRegionSearchMessage('입력한 지역명은 검색 조건으로 적용되지 않았습니다. 승인된 지역 검색 API가 연결되면 지도 이동을 지원할 수 있어요.')
  }

  const displayedRegion = backendMode
    ? selectedPublicStore?.displayLocation?.region?.name ?? selectedPublicStore?.displayLocation?.placeName ?? '지역 정보 없음'
    : region || '내 주변'

  const locationMessage = locationState === 'denied'
    ? '위치 권한이 거부되었습니다. 설정에서 권한을 허용해 주세요.'
    : locationState === 'gps-off'
      ? 'GPS가 꺼져 있어요. 지역 검색은 계속 사용할 수 있습니다.'
      : locationState === 'error'
        ? '현재 위치를 확인하지 못했습니다. GPS 신호와 권한 설정을 확인해 주세요.'
      : mapProvider.capability.reason

  return (
    <View style={styles.screen}>
      {focused ? <StatusBar style="dark" /> : null}
      <View style={[styles.map, layers && styles.mapAlternate]} accessibilityLabel={mapProvider.renderMode === 'native-view' && nativeMapState === 'ready' ? '카카오맵 지도' : '위치 탐색 예시'}>
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'ready' ? <KakaoMapView ref={mapRef} style={StyleSheet.absoluteFill} initialCamera={{ ...mapCoordinate, zoomLevel: 15, tilt: 0, rotation: 0 }} labels={nativeLabels} options={{ mapType: nativeMapType, gestures: { pan: true, zoom: true, rotate: true, tilt: true }, compass: { visible: true } }} onMapReady={() => setNativeMapReady(true)} onLabelClick={(event) => { if (event.id !== 'current-location') selectPublicStore(event.id) }} onError={(error: KakaoMapError) => { setNativeMapState('error'); setNativeMapError(error.message.slice(0, 160)) }} /> : null}
        {mapRequested && !nativeAvailable ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 사용할 수 없습니다.</Text><Text style={styles.nativeError}>{mapProvider.capability.reason}</Text></View> : null}
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'initializing' ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 준비하고 있어요…</Text></View> : null}
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'error' ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 표시할 수 없습니다.</Text><Text style={styles.nativeError}>{nativeMapError ?? mapProvider.capability.reason}</Text></View> : null}
        {!mapRequested ? <>
        <View style={styles.parkOne} /><View style={styles.parkTwo} /><View style={styles.water} />
        {[0, 1, 2, 3, 4, 5].map((row) => <View key={`h-${row}`} style={[styles.roadHorizontal, { top: 62 + row * 69, transform: [{ rotate: row % 2 ? '-5deg' : '3deg' }] }]} />)}
        {[0, 1, 2, 3].map((column) => <View key={`v-${column}`} style={[styles.roadVertical, { left: 36 + column * 98, transform: [{ rotate: column % 2 ? '9deg' : '-7deg' }] }]} />)}

        {(backendMode ? mappableStores : foodTrucks).map((truck, index) => {
          const selected = backendMode ? truck.id === selectedPublicStore?.id : truck.id === selectedTruck?.id
          return (
            <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 지도 핀 선택`} key={truck.id} style={[styles.pin, backendMode ? publicPinPosition(truck as MappablePublicStore) : pinPositions[index], selected && styles.pinSelected]} onPress={() => backendMode ? selectPublicStore(truck.id) : setSelectedId(truck.id)}>
              <MaterialCommunityIcons name="truck-outline" size={selected ? 21 : 18} color={premiumColors.white} />
            </Pressable>
          )
        })}
        {locationState === 'granted' ? <View style={[styles.me, locationSource === 'last-known' && styles.meLastKnown]}><View style={styles.meDot} /></View> : null}
        </> : null}

        <SafeAreaView edges={['top', 'left', 'right']} style={styles.headerSafe} pointerEvents="box-none">
          <View style={[styles.header, winter && styles.winterHeader]}>
            <ChristmasHeroTrim />
            <View style={styles.search}>
              <MaterialCommunityIcons name="magnify" size={21} color={premiumColors.ink} />
              <TextInput accessibilityLabel="지역 직접 검색" value={draftRegion} onChangeText={setDraftRegion} onSubmitEditing={submitRegionSearch} returnKeyType="search" placeholder="이 지역에서 다시 검색" placeholderTextColor={premiumColors.inkMuted} style={styles.input} />
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel={mapRequested ? '일반 지도와 스카이뷰 전환' : '지도 레이어 전환'} onPress={() => mapRequested && nativeMapState === 'ready' ? setNativeMapType((value) => value === 'normal' ? 'skyview' : 'normal') : setLayers((value) => !value)} style={[styles.circleButton, (layers || nativeMapType === 'skyview') && styles.circleButtonActive]}>
              <MaterialCommunityIcons name={mapRequested ? 'layers-outline' : 'tune-variant'} size={21} color={premiumColors.ink} />
            </Pressable>
          </View>
          {!mapRequested ? <View style={styles.mockBadge}><Text style={styles.mockBadgeText}>지도 미리보기</Text></View> : null}
        </SafeAreaView>

        <Pressable accessibilityRole="button" accessibilityLabel="내 위치 사용" onPress={() => void requestLocation()} style={styles.locateButton}>
          <MaterialCommunityIcons name="crosshairs-gps" size={22} color={locationState === 'granted' ? premiumColors.accent : premiumColors.ink} />
        </Pressable>

        <View style={styles.bottomPanel}>
          <View style={styles.handle} />
          <View style={styles.panelHeader}>
            <View><Text style={styles.panelEyebrow}>{winter ? '❄ WINTER · NEAR ' : 'NEAR '}{displayedRegion}</Text><Text style={styles.panelTitle}>{backendMode ? '지도에 표시 가능한 푸드트럭' : '주변 푸드트럭'} {backendMode ? mappableStores.length : foodTrucks.length}곳</Text></View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 3 }}><ChristmasTrim /><TrukuIllustration mood="location" christmasPose="map" size={35} /></View>
          </View>
          {locationState === 'checking' || locationState === 'denied' || locationState === 'gps-off' || locationState === 'error' ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{locationState === 'checking' ? '현재 위치를 확인하고 있어요…' : locationMessage}</Text> : null}
          {locationState === 'granted' && locationSource === 'last-known' ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>마지막으로 확인된 위치를 사용 중이에요. 현재 위치와 다를 수 있습니다.</Text> : null}
          {regionSearchMessage ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{regionSearchMessage}</Text> : null}
          {backendMode && publicStores.error ? <PublicReadStatus error={publicStores.error} onRetry={publicStores.reload} /> : null}
          {backendMode && !publicStores.loading && !publicStores.error && mappableStores.length === 0 ? <Text style={styles.providerNotice}>현재 지도에 표시할 공개 푸드트럭 좌표가 없어요.</Text> : null}
          {backendMode ? selectedPublicStore ? <PremiumPublicTruckCard compact store={selectedPublicStore} onPress={() => navigation.navigate('TruckDetail', { truckId: selectedPublicStore.id })} /> : null : selectedTruck ? <PremiumTruckCard compact truck={selectedTruck} onPress={() => navigation.navigate('TruckDetail', { truckId: selectedTruck.id })} /> : null}
        </View>
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: premiumColors.canvas },
  map: { flex: 1, minHeight: 0, overflow: 'hidden', backgroundColor: '#ECE9E1' },
  mapAlternate: { backgroundColor: '#E8ECE7' },
  roadHorizontal: { position: 'absolute', left: -80, right: -80, height: 20, borderWidth: 1, borderColor: '#DED9CE', backgroundColor: '#FAF9F5' },
  roadVertical: { position: 'absolute', top: -60, bottom: 190, width: 18, borderWidth: 1, borderColor: '#DED9CE', backgroundColor: '#FAF9F5' },
  parkOne: { position: 'absolute', top: 145, right: -18, width: 135, height: 118, transform: [{ rotate: '-10deg' }], backgroundColor: '#DCE6D5' },
  parkTwo: { position: 'absolute', top: 330, left: -22, width: 132, height: 92, transform: [{ rotate: '8deg' }], backgroundColor: '#D8E1D1' },
  water: { position: 'absolute', left: -30, right: -40, top: '61%', height: 75, transform: [{ rotate: '-8deg' }], backgroundColor: '#D7E6E8' },
  headerSafe: { position: 'absolute', top: 0, left: 0, right: 0, paddingHorizontal: premiumSpacing.lg },
  winterHeader: { backgroundColor: '#1F4D3A', padding: 10, paddingTop: 19, borderRadius: 18, borderColor: '#D4AD69', borderWidth: 1 },
  header: { flexDirection: 'row', gap: premiumSpacing.sm },
  search: { flex: 1, minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm, paddingHorizontal: premiumSpacing.md, borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.control, backgroundColor: 'rgba(255,255,255,0.96)', ...premiumShadow },
  input: { flex: 1, color: premiumColors.ink, fontSize: 13, fontWeight: '600' },
  circleButton: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 26, backgroundColor: 'rgba(255,255,255,0.96)', ...premiumShadow },
  circleButtonActive: { backgroundColor: premiumColors.sageSoft },
  mockBadge: { alignSelf: 'flex-start', marginTop: premiumSpacing.sm, paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(33,31,28,0.76)' },
  mockBadgeText: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 0.8 },
  pin: { position: 'absolute', width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderWidth: 3, borderColor: premiumColors.white, borderRadius: 20, backgroundColor: premiumColors.accent, ...premiumShadow },
  pinSelected: { width: 48, height: 48, marginLeft: -4, marginTop: -4, borderRadius: 24, backgroundColor: premiumColors.accentDark },
  me: { position: 'absolute', top: '48%', left: '48%', width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 21, backgroundColor: 'rgba(59,140,236,0.20)' },
  meLastKnown: { backgroundColor: 'rgba(120,120,120,0.18)' },
  meDot: { width: 14, height: 14, borderWidth: 3, borderColor: premiumColors.white, borderRadius: 7, backgroundColor: '#3B8CEC' },
  locateButton: { position: 'absolute', right: premiumSpacing.lg, bottom: 270, width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 24, backgroundColor: premiumColors.paper, ...premiumShadow },
  bottomPanel: { position: 'absolute', left: 0, right: 0, bottom: 0, minHeight: 250, paddingHorizontal: premiumSpacing.lg, paddingTop: premiumSpacing.sm, paddingBottom: premiumSpacing.lg, borderTopLeftRadius: premiumRadius.sheet, borderTopRightRadius: premiumRadius.sheet, backgroundColor: premiumColors.canvas },
  handle: { alignSelf: 'center', width: 42, height: 4, marginBottom: premiumSpacing.md, borderRadius: 2, backgroundColor: premiumColors.border },
  panelHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between' },
  panelEyebrow: { color: premiumColors.accent, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  panelTitle: { color: premiumColors.ink, marginTop: 3, fontSize: 18, fontWeight: '900', letterSpacing: -0.5 },
  demoText: { color: premiumColors.inkMuted, fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  providerNotice: { color: premiumColors.inkMuted, marginTop: premiumSpacing.xs, marginBottom: premiumSpacing.md, fontSize: 9, lineHeight: 13 },
  nativeNotice: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, alignItems: 'center', justifyContent: 'center', padding: 24, backgroundColor: '#ECE9E1' },
  nativeNoticeText: { color: premiumColors.ink, fontSize: 16, fontWeight: '900', textAlign: 'center' },
  nativeError: { color: premiumColors.inkMuted, marginTop: 8, fontSize: 11, textAlign: 'center' },
  mapTypeButton: { alignSelf: 'flex-end', marginTop: premiumSpacing.sm, paddingHorizontal: 12, paddingVertical: 7, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.paper, ...premiumShadow },
  mapTypeText: { color: premiumColors.ink, fontSize: 10, fontWeight: '900' },
})
