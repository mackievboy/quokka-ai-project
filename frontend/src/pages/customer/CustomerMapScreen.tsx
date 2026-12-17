import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Location from 'expo-location'
import { Alert, Animated, Linking, PanResponder, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View } from 'react-native'
import { useEffect, useMemo, useRef, useState } from 'react'
import { SafeAreaView } from 'react-native-safe-area-context'
import { KakaoMapView, initializeKakaoMapSDK, type KakaoMapError, type KakaoMapViewRef, type LabelScene } from '@react-native-kakao/map'

import { foodTrucks } from '../../api/mockData'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { OfflineBanner } from '../../components/OfflineBanner'
import { SkeletonCard } from '../../components/SkeletonCard'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import {
  clampMapSheetHeight,
  cycleMapSheetStage,
  floatingControlBottom,
  resolveMapSheetHeights,
  resolveNextSheetStage,
  stageOnMarkerSelect,
  type MapSheetStage,
} from '../../features/map/bottomSheet'
import { kakaoDirectionsUrl, kakaoSearchUrl } from '../../features/map/kakaoLinks'
import { resolveMapProvider } from '../../features/map/provider'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../../styles/theme'
import { PremiumPublicTruckCard } from '../../components/customer/PremiumPublicTruckCard'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicStoreList } from '../../features/publicRead/usePublicRead'
import { hasMappablePublicLocation, type MappablePublicStore } from '../../features/publicRead/mapLocation'
import { hasValidLocationCoordinates, type LocationSearchItem } from '../../features/map/locationSearch'
import { useLocationSearch } from '../../features/map/useLocationSearch'
import { boundsFromCorners, isWithinBounds, type MapBounds } from '../../features/map/visibleBounds'
import { useAppState } from '../../hooks/useAppState'

type LocationState = 'idle' | 'checking' | 'granted' | 'denied' | 'gps-off' | 'error'
type LocationSource = 'current' | 'last-known' | null
type NativeMapState = 'idle' | 'initializing' | 'ready' | 'error'
type CameraTarget = { source: 'location' | 'store' | 'search'; coordinate: { latitude: number; longitude: number } }

const pinPositions = [
  { top: '36%', left: '21%' },
  { top: '47%', right: '17%' },
  { top: '58%', left: '44%' },
] as const

export function CustomerMapScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width: windowWidth, height: windowHeight } = useWindowDimensions()
  const [mapHeight, setMapHeight] = useState(() => Math.max(460, windowHeight - 80))
  const compact = windowWidth < 360
  const wide = windowWidth >= 680
  const sheetHorizontalInset = wide ? Math.max(premiumSpacing.lg, Math.round((windowWidth - 720) / 2)) : 0
  const overlayHorizontalInset = wide ? sheetHorizontalInset : premiumSpacing.lg
  const sheetHeights = useMemo(() => resolveMapSheetHeights(mapHeight), [mapHeight])
  const [sheetStage, setSheetStage] = useState<MapSheetStage>('default')
  const showList = sheetStage === 'expanded'
  const sheetHeightAnim = useRef(new Animated.Value(resolveMapSheetHeights(Math.max(460, windowHeight - 80)).default)).current
  const currentSheetHeightRef = useRef(sheetHeights.default)
  const dragStartHeightRef = useRef(sheetHeights.default)
  const sheetStageRef = useRef<MapSheetStage>(sheetStage)
  const sheetHeightsRef = useRef(sheetHeights)
  sheetStageRef.current = sheetStage
  sheetHeightsRef.current = sheetHeights
  const [locationState, setLocationState] = useState<LocationState>('idle')
  const backendMode = isOfficialPublicReadBackendEnabled()
  const search = useLocationSearch(backendMode)
  const { recentSearches, addRecentSearch, clearRecentSearches } = useAppState()
  const [openOnly, setOpenOnly] = useState(false)
  const [visibleBounds, setVisibleBounds] = useState<MapBounds | null>(null)
  const [boundsMessage, setBoundsMessage] = useState('')
  const [selectedSearchLocation, setSelectedSearchLocation] = useState<LocationSearchItem | null>(null)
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
  const gpsRequestIdRef = useRef(0)
  const [selectedId, setSelectedId] = useState(foodTrucks[0]?.id)
  // Backend의 region은 활성 catalog code 계약이며 현재 Frontend에는 catalog가 없습니다.
  // 표시용 한글 지역명을 임의 code로 전송하지 않습니다.
  const publicStores = usePublicStoreList(backendMode, { limit: 50, openNow: openOnly ? true : undefined })
  const wasFocusedRef = useRef(focused)
  useEffect(() => {
    if (focused && !wasFocusedRef.current && backendMode) {
      publicStores.reload()
    }
    wasFocusedRef.current = focused
  }, [backendMode, focused])
  const nativeAppKey = process.env.EXPO_PUBLIC_KAKAO_NATIVE_APP_KEY?.trim() ?? ''
  const mapRequested = process.env.EXPO_PUBLIC_MAP_MODE === 'kakao'
  const nativeAvailable = Platform.OS !== 'web' && mapRequested && nativeAppKey.length > 0
  const mapProvider = resolveMapProvider(process.env.EXPO_PUBLIC_MAP_MODE, Platform.OS !== 'web', nativeAppKey.length > 0)
  const visibleMockTrucks = useMemo(() => foodTrucks.filter((truck) => !openOnly || truck.open), [openOnly])
  const selectedTruck = useMemo(() => visibleMockTrucks.find((truck) => truck.id === selectedId) ?? visibleMockTrucks[0], [selectedId, visibleMockTrucks])
  const mappableStores = useMemo(() => publicStores.items.filter(hasMappablePublicLocation), [publicStores.items])
  const displayedMappableStores = useMemo(
    () => visibleBounds ? mappableStores.filter((store) => isWithinBounds(store.displayLocation, visibleBounds)) : mappableStores,
    [mappableStores, visibleBounds],
  )
  const displayedListStores = useMemo(
    () => visibleBounds ? displayedMappableStores : publicStores.items,
    [displayedMappableStores, publicStores.items, visibleBounds],
  )
  const publicBounds = useMemo(() => {
    const latitudes = mappableStores.map((store) => store.displayLocation.latitude)
    const longitudes = mappableStores.map((store) => store.displayLocation.longitude)
    return {
      minLatitude: Math.min(...latitudes), maxLatitude: Math.max(...latitudes),
      minLongitude: Math.min(...longitudes), maxLongitude: Math.max(...longitudes),
    }
  }, [mappableStores])
  const selectedPublicStore = useMemo(
    () => displayedListStores.find((store) => store.id === selectedId) ?? displayedListStores[0] ?? null,
    [displayedListStores, selectedId],
  )
  const mapCoordinate = useMemo(() => {
    if (selectedSearchLocation) return { latitude: selectedSearchLocation.latitude, longitude: selectedSearchLocation.longitude }
    if (currentCoordinate) return currentCoordinate
    if (selectedPublicStore && hasMappablePublicLocation(selectedPublicStore)) return selectedPublicStore.displayLocation
    const firstMappable = displayedMappableStores[0]
    if (firstMappable) return firstMappable.displayLocation
    return { latitude: 37.5446, longitude: 127.0559 }
  }, [currentCoordinate, displayedMappableStores, selectedPublicStore, selectedSearchLocation])
  const nativeLabels = useMemo<LabelScene>(() => ({
    layers: [{ id: 'public-stores', clickable: true, zOrder: 1 }],
    styles: [
      { id: 'store-label', levels: [{ level: 0, textLines: [{ fontSize: 12, color: '#FFFFFF', strokeColor: '#6B2F1B', strokeWidth: 2 }] }] },
      { id: 'current-location-label', levels: [{ level: 0, textLines: [{ fontSize: 18, color: '#2F80ED', strokeColor: '#FFFFFF', strokeWidth: 3 }] }] },
    ],
    labels: [
      ...displayedMappableStores.map((store) => ({
        id: store.id,
        layerId: 'public-stores',
        styleId: 'store-label',
        coordinate: store.displayLocation,
        text: [{ value: '●' }],
        clickable: true,
      })),
      ...(currentCoordinate ? [{ id: 'current-location', layerId: 'public-stores', styleId: 'current-location-label', coordinate: currentCoordinate, text: [{ value: locationSource === 'last-known' ? '◌' : '●' }], clickable: false }] : []),
    ],
  }), [currentCoordinate, locationSource, displayedMappableStores])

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
        if (cameraRequestIdRef.current === requestId) setNativeMapError(target.source === 'location' ? '현재 위치로 지도를 이동하지 못했습니다.' : target.source === 'search' ? '검색 위치로 지도를 이동하지 못했습니다.' : '매장 위치로 지도를 이동하지 못했습니다.')
      }
    })
  }, [cameraTarget, nativeMapReady])
  useEffect(() => {
    const firstStore = displayedListStores[0]
    if (backendMode && firstStore && !displayedListStores.some((store) => store.id === selectedId)) setSelectedId(firstStore.id)
  }, [backendMode, displayedListStores, selectedId])

  const publicPinPosition = (store: MappablePublicStore) => {
    const latitudeSpan = publicBounds.maxLatitude - publicBounds.minLatitude
    const longitudeSpan = publicBounds.maxLongitude - publicBounds.minLongitude
    const vertical = latitudeSpan === 0 ? 0.5 : (publicBounds.maxLatitude - store.displayLocation.latitude) / latitudeSpan
    const horizontal = longitudeSpan === 0 ? 0.5 : (store.displayLocation.longitude - publicBounds.minLongitude) / longitudeSpan
    return { top: `${24 + vertical * 34}%`, left: `${14 + horizontal * 70}%` }
  }

  useEffect(() => {
    const id = sheetHeightAnim.addListener(({ value }) => { currentSheetHeightRef.current = value })
    return () => sheetHeightAnim.removeListener(id)
  }, [sheetHeightAnim])

  useEffect(() => {
    const target = sheetHeights[sheetStage]
    Animated.spring(sheetHeightAnim, {
      toValue: target,
      useNativeDriver: false,
      bounciness: 3,
      speed: 18,
    }).start()
  }, [sheetHeightAnim, sheetHeights, sheetStage])

  const sheetPanResponder = useMemo(() => PanResponder.create({
    onStartShouldSetPanResponder: () => false,
    onMoveShouldSetPanResponder: (_event, gesture) => Math.abs(gesture.dy) > 6 && Math.abs(gesture.dy) > Math.abs(gesture.dx),
    onPanResponderGrant: () => {
      sheetHeightAnim.stopAnimation((value) => {
        currentSheetHeightRef.current = value
        dragStartHeightRef.current = value
      })
    },
    onPanResponderMove: (_event, gesture) => {
      const next = clampMapSheetHeight(dragStartHeightRef.current - gesture.dy, sheetHeightsRef.current)
      sheetHeightAnim.setValue(next)
    },
    onPanResponderRelease: (_event, gesture) => {
      const nextStage = resolveNextSheetStage(sheetStageRef.current, dragStartHeightRef.current, gesture.dy, gesture.vy, sheetHeightsRef.current)
      if (nextStage === sheetStageRef.current) {
        Animated.spring(sheetHeightAnim, { toValue: sheetHeightsRef.current[nextStage], useNativeDriver: false, bounciness: 3, speed: 18 }).start()
      } else {
        setSheetStage(nextStage)
      }
    },
    onPanResponderTerminate: () => {
      Animated.spring(sheetHeightAnim, { toValue: sheetHeightsRef.current[sheetStageRef.current], useNativeDriver: false, bounciness: 3, speed: 18 }).start()
    },
  }), [sheetHeightAnim])

  const floatingBottomAnim = useMemo(() => sheetHeightAnim.interpolate({
    inputRange: [sheetHeights.minimized, sheetHeights.default, sheetHeights.expanded],
    outputRange: [
      floatingControlBottom(sheetHeights.minimized, mapHeight),
      floatingControlBottom(sheetHeights.default, mapHeight),
      floatingControlBottom(sheetHeights.expanded, mapHeight),
    ],
    extrapolate: 'clamp',
  }), [mapHeight, sheetHeightAnim, sheetHeights])

  const selectPublicStore = (storeId: string) => {
    const store = displayedListStores.find((item) => item.id === storeId)
    if (!store) return
    gpsRequestIdRef.current += 1
    cameraRequestIdRef.current += 1
    if (locationState === 'checking') setLocationState('idle')
    setSelectedId(store.id)
    setSelectedSearchLocation(null)
    setSheetStage(stageOnMarkerSelect)
    if (hasMappablePublicLocation(store)) {
      setCameraTarget({ source: 'store', coordinate: store.displayLocation })
    }
  }

  const selectMockTruck = (truckId: string) => {
    setSelectedId(truckId)
    setSheetStage(stageOnMarkerSelect)
  }

  const selectSearchLocation = (item: LocationSearchItem) => {
    if (!hasValidLocationCoordinates(item)) return
    gpsRequestIdRef.current += 1
    cameraRequestIdRef.current += 1
    if (locationState === 'checking') setLocationState('idle')
    setSelectedSearchLocation(item)
    setVisibleBounds(null)
    setNativeMapError(null)
    setCameraTarget({ source: 'search', coordinate: { latitude: item.latitude, longitude: item.longitude } })
    search.reset()
  }
  const submitSearch = () => { addRecentSearch(search.draft); search.submit() }
  const openSelectedDirections = async () => {
    const url = backendMode
      ? (selectedPublicStore && hasMappablePublicLocation(selectedPublicStore)
        ? kakaoDirectionsUrl(selectedPublicStore.name, selectedPublicStore.displayLocation)
        : null)
      : selectedTruck
        ? kakaoSearchUrl(selectedTruck.area)
        : null
    if (!url) return
    try { await Linking.openURL(url) } catch { if (Platform.OS !== 'web') Alert.alert('카카오맵을 열 수 없어요', '잠시 후 다시 시도해 주세요.') }
  }
  const restrictToVisibleStores = async () => {
    if (!backendMode || !nativeMapReady || !mapRef.current) return
    try {
      const { viewport } = await mapRef.current.getMapInfo()
      const [first, second] = await Promise.all([
        mapRef.current.screenToCoordinate({ x: viewport.x, y: viewport.y }),
        mapRef.current.screenToCoordinate({ x: viewport.x + viewport.width, y: viewport.y + viewport.height }),
      ])
      const bounds = boundsFromCorners(first, second)
      if (!bounds) throw new Error('invalid-bounds')
      setVisibleBounds(bounds)
      setBoundsMessage('현재 지도 화면에 보이는 매장만 표시하고 있어요.')
    } catch { setBoundsMessage('지도 영역을 읽지 못했습니다. 잠시 후 다시 시도해 주세요.') }
  }

  const requestLocation = async () => {
    const requestId = ++gpsRequestIdRef.current
    cameraRequestIdRef.current += 1
    setSelectedSearchLocation(null)
    setVisibleBounds(null)
    setLocationState('checking')
    setLocationSource(null)
    setCurrentCoordinate(null)
    setCameraTarget(null)
    let enabled: boolean
    try { enabled = await Location.hasServicesEnabledAsync() } catch { if (gpsRequestIdRef.current === requestId) setLocationState('error'); return }
    if (gpsRequestIdRef.current !== requestId) return
    if (!enabled) { setLocationState('gps-off'); return }
    let permission: Location.PermissionResponse
    try { permission = await Location.requestForegroundPermissionsAsync() } catch { if (gpsRequestIdRef.current === requestId) setLocationState('error'); return }
    if (gpsRequestIdRef.current !== requestId) return
    if (!permission.granted) { setLocationState('denied'); return }
    try {
      const position = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High })
      if (gpsRequestIdRef.current !== requestId) return
      if (!Number.isFinite(position.coords.latitude) || !Number.isFinite(position.coords.longitude)) throw new Error('invalid-coordinate')
      const coordinate = { latitude: position.coords.latitude, longitude: position.coords.longitude }
      setCurrentCoordinate(coordinate)
      setLocationSource('current')
      setCameraTarget({ source: 'location', coordinate })
      setLocationState('granted')
    } catch {
      try {
        const lastKnown = await Location.getLastKnownPositionAsync()
        if (gpsRequestIdRef.current !== requestId) return
        if (!lastKnown || !Number.isFinite(lastKnown.coords.latitude) || !Number.isFinite(lastKnown.coords.longitude)) throw new Error('no-last-known-coordinate')
        const coordinate = { latitude: lastKnown.coords.latitude, longitude: lastKnown.coords.longitude }
        setCurrentCoordinate(coordinate)
        setLocationSource('last-known')
        setCameraTarget({ source: 'location', coordinate })
        setLocationState('granted')
      } catch { if (gpsRequestIdRef.current === requestId) setLocationState('error') }
    }
  }

  const displayedRegion = backendMode
    ? selectedPublicStore?.displayLocation?.region?.name ?? selectedPublicStore?.displayLocation?.placeName ?? '지역 정보 없음'
    : '내 주변'

  const locationMessage = locationState === 'denied'
    ? '위치 권한이 거부되었습니다. 설정에서 권한을 허용해 주세요.'
    : locationState === 'gps-off'
      ? 'GPS가 꺼져 있어요. 기기 설정에서 위치를 켜면 주변 매장을 더 쉽게 찾을 수 있어요.'
      : locationState === 'error'
        ? '현재 위치를 확인하지 못했습니다. GPS 신호와 권한 설정을 확인해 주세요.'
      : mapProvider.capability.reason

  return (
    <View style={styles.screen}>
      {focused ? <StatusBar style="dark" /> : null}
      <View
        onLayout={({ nativeEvent: { layout } }) => { if (layout.height > 0 && Math.abs(layout.height - mapHeight) > 2) setMapHeight(layout.height) }}
        style={[styles.map, layers && styles.mapAlternate]}
        accessibilityLabel={mapProvider.renderMode === 'native-view' && nativeMapState === 'ready' ? '카카오맵 지도' : '위치 탐색 예시'}
      >
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'ready' ? <KakaoMapView ref={mapRef} style={StyleSheet.absoluteFill} initialCamera={{ ...mapCoordinate, zoomLevel: 15, tilt: 0, rotation: 0 }} labels={nativeLabels} options={{ mapType: nativeMapType, gestures: { pan: true, zoom: true, rotate: true, tilt: true }, compass: { visible: true } }} onMapReady={() => setNativeMapReady(true)} onLabelClick={(event) => { if (event.id !== 'current-location') selectPublicStore(event.id) }} onError={(error: KakaoMapError) => { setNativeMapState('error'); setNativeMapError(error.message.slice(0, 160)) }} /> : null}
        {mapRequested && !nativeAvailable ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 사용할 수 없습니다.</Text><Text style={styles.nativeError}>{mapProvider.capability.reason}</Text></View> : null}
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'initializing' ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 준비하고 있어요…</Text></View> : null}
        {mapProvider.renderMode === 'native-view' && nativeMapState === 'error' ? <View style={styles.nativeNotice}><Text style={styles.nativeNoticeText}>카카오맵을 표시할 수 없습니다.</Text><Text style={styles.nativeError}>{nativeMapError ?? mapProvider.capability.reason}</Text></View> : null}
        {!mapRequested ? <>
        <View style={styles.parkOne} /><View style={styles.parkTwo} /><View style={styles.water} />
        {[0, 1, 2, 3, 4, 5].map((row) => <View key={`h-${row}`} style={[styles.roadHorizontal, { top: 62 + row * 69, transform: [{ rotate: row % 2 ? '-5deg' : '3deg' }] }]} />)}
        {[0, 1, 2, 3].map((column) => <View key={`v-${column}`} style={[styles.roadVertical, { left: 36 + column * 98, transform: [{ rotate: column % 2 ? '9deg' : '-7deg' }] }]} />)}

        {(backendMode ? displayedMappableStores : visibleMockTrucks).map((truck, index) => {
          const selected = backendMode ? truck.id === selectedPublicStore?.id : truck.id === selectedTruck?.id
          return (
            <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 지도 핀 선택`} key={truck.id} style={[styles.pin, backendMode ? publicPinPosition(truck as MappablePublicStore) : pinPositions[index], selected && styles.pinSelected]} onPress={() => backendMode ? selectPublicStore(truck.id) : selectMockTruck(truck.id)}>
              <MaterialCommunityIcons name="truck-outline" size={selected ? 21 : 18} color={premiumColors.white} />
            </Pressable>
          )
        })}
        {locationState === 'granted' ? <View style={[styles.me, locationSource === 'last-known' && styles.meLastKnown]}><View style={styles.meDot} /></View> : null}
        </> : null}

        <SafeAreaView edges={['top', 'left', 'right']} style={[styles.headerSafe, { paddingHorizontal: overlayHorizontalInset }]} pointerEvents="box-none">
          <View style={[styles.header, winter && styles.winterHeader]}>
            <ChristmasHeroTrim />
            {backendMode ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="푸드트럭 이름 또는 메뉴 검색"
                onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerSearchTab' })}
                style={styles.search}
              >
                <MaterialCommunityIcons name="magnify" size={21} color={premiumColors.inkMuted} />
                <Text numberOfLines={1} style={styles.searchPlaceholder}>푸드트럭 이름·메뉴 검색</Text>
              </Pressable>
            ) : (
              <View style={styles.search}>
                <MaterialCommunityIcons name="magnify" size={21} color={premiumColors.ink} />
                <TextInput accessibilityLabel="동네, 주소 또는 장소 검색" value={search.draft} onChangeText={search.changeDraft} onSubmitEditing={submitSearch} returnKeyType="search" placeholder="동네·주소·장소 검색" placeholderTextColor={premiumColors.inkMuted} style={styles.input} />
                <Pressable accessibilityRole="button" accessibilityLabel="지역 검색 실행" onPress={submitSearch} style={styles.searchButton}><Text style={styles.searchButtonText}>검색</Text></Pressable>
              </View>
            )}
            <Pressable accessibilityRole="button" accessibilityLabel={mapRequested ? '일반 지도와 스카이뷰 전환' : '지도 레이어 전환'} onPress={() => mapRequested && nativeMapState === 'ready' ? setNativeMapType((value) => value === 'normal' ? 'skyview' : 'normal') : setLayers((value) => !value)} style={[styles.circleButton, (layers || nativeMapType === 'skyview') && styles.circleButtonActive]}>
              <MaterialCommunityIcons name={mapRequested ? 'layers-outline' : 'tune-variant'} size={21} color={premiumColors.ink} />
            </Pressable>
          </View>
          {!mapRequested ? <View style={styles.mockBadge}><Text style={styles.mockBadgeText}>지도 미리보기</Text></View> : null}
          {!backendMode ? (
            <View style={styles.searchKindRow}>
              {(['keyword', 'address'] as const).map((value) => <Pressable key={value} accessibilityRole="button" accessibilityState={{ selected: search.kind === value }} onPress={() => search.changeKind(value)} style={[styles.searchKind, search.kind === value && styles.searchKindActive]}><Text style={styles.searchKindText}>{value === 'keyword' ? '장소·동네' : '주소'}</Text></Pressable>)}
            </View>
          ) : null}
          <View style={styles.searchKindRow}>
            <Pressable accessibilityRole="button" accessibilityState={{ selected: openOnly }} onPress={() => setOpenOnly((value) => !value)} style={[styles.searchKind, openOnly && styles.searchKindActive]}><Text style={styles.searchKindText}>영업 중만</Text></Pressable>
            <Pressable accessibilityRole="button" accessibilityState={{ selected: showList }} onPress={() => setSheetStage((stage) => stage === 'expanded' ? 'default' : 'expanded')} style={[styles.searchKind, showList && styles.searchKindActive]}><Text style={styles.searchKindText}>{showList ? '지도 보기' : '목록 보기'}</Text></Pressable>
            <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerSearchTab' })} style={styles.searchKind}><Text style={styles.searchKindText}>전체 검색</Text></Pressable>
          </View>
          {!backendMode && recentSearches.length ? <ScrollView horizontal keyboardShouldPersistTaps="handled" style={styles.recentRow} contentContainerStyle={styles.recentContent}><Text style={styles.recentLabel}>최근</Text>{recentSearches.slice(0, 3).map((term) => <Pressable key={term} accessibilityRole="button" accessibilityLabel={`${term} 다시 검색`} onPress={() => { search.changeDraft(term); addRecentSearch(term); search.submit(term) }} style={styles.searchKind}><Text style={styles.searchKindText}>{term}</Text></Pressable>)}<Pressable accessibilityRole="button" accessibilityLabel="최근 검색어 삭제" onPress={clearRecentSearches} style={styles.searchKind}><Text style={styles.searchKindText}>삭제</Text></Pressable></ScrollView> : null}
          {!backendMode && search.status !== 'idle' ? <View style={styles.searchResults}>
            <Text style={styles.searchMockNotice}>예시 검색 결과 · 실제 위치 정보가 아닙니다</Text>
            {search.status === 'loading' ? <Text accessibilityLiveRegion="polite" style={styles.searchStatus}>검색 중…</Text> : null}
            {search.status === 'invalid' ? <Text accessibilityLiveRegion="polite" style={styles.searchStatus}>{search.validationError}</Text> : null}
            {search.status === 'unavailable' ? <Text accessibilityLiveRegion="polite" style={styles.searchStatus}>현재 지도에서 직접 지역 검색을 이용할 수 없어요.</Text> : null}
            {search.status === 'empty' ? <Text accessibilityLiveRegion="polite" style={styles.searchStatus}>검색 결과가 없습니다.</Text> : null}
            {search.status === 'error' ? <View><Text accessibilityLiveRegion="polite" style={styles.searchStatus}>검색 중 오류가 발생했습니다.</Text><Pressable accessibilityRole="button" accessibilityLabel="지역 검색 재시도" onPress={search.retry}><Text style={styles.searchAction}>다시 시도</Text></Pressable></View> : null}
            {search.items.length > 0 ? <ScrollView style={styles.searchList} keyboardShouldPersistTaps="handled">{search.items.map((item, index) => <Pressable key={`${item.name}-${item.address}-${index}`} accessibilityRole="button" accessibilityLabel={`${item.name} 위치 선택`} onPress={() => selectSearchLocation(item)} style={styles.searchResult}><Text style={styles.searchResultName}>{item.name}</Text><Text style={styles.searchResultAddress}>{item.address}</Text></Pressable>)}</ScrollView> : null}
            {search.loadingMore ? <Text accessibilityLiveRegion="polite" style={styles.searchStatus}>추가 결과를 불러오는 중…</Text> : null}
            {search.nextPage !== null && search.status === 'results' && !search.loadingMore ? <Pressable accessibilityRole="button" accessibilityLabel="검색 결과 더 보기" onPress={search.loadMore}><Text style={styles.searchAction}>더 보기</Text></Pressable> : null}
          </View> : null}
        </SafeAreaView>

        {sheetStage !== 'expanded' ? (
          <Animated.View pointerEvents="box-none" style={[styles.floatingRow, { left: overlayHorizontalInset, right: overlayHorizontalInset, bottom: floatingBottomAnim }]}>
            {backendMode && nativeMapReady ? <Pressable accessibilityRole="button" accessibilityLabel="현재 화면에 보이는 매장만 보기" onPress={() => void restrictToVisibleStores()} style={styles.areaButton}><Text style={styles.areaButtonText}>현재 화면 매장</Text></Pressable> : <View />}
            <Pressable accessibilityRole="button" accessibilityLabel="내 위치 사용" onPress={() => void requestLocation()} style={styles.locateButton}>
              <MaterialCommunityIcons name="crosshairs-gps" size={22} color={locationState === 'granted' ? premiumColors.accent : premiumColors.ink} />
            </Pressable>
          </Animated.View>
        ) : null}

        <Animated.View style={[styles.bottomPanel, winter && styles.winterBottomPanel, wide && styles.wideSheet, { left: sheetHorizontalInset, right: sheetHorizontalInset, height: sheetHeightAnim }]}>
          <View style={styles.sheetDragArea}>
            <View {...sheetPanResponder.panHandlers}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={sheetStage === 'minimized' ? '푸드트럭 시트 펼치기' : sheetStage === 'expanded' ? '푸드트럭 시트 접기' : '푸드트럭 목록 펼치기'}
                onPress={() => setSheetStage(cycleMapSheetStage)}
                style={styles.handleTouch}
              >
                <View style={styles.handle} />
              </Pressable>
            </View>
            <View style={styles.panelHeader}>
              <View {...sheetPanResponder.panHandlers} style={styles.panelHeaderCopy}>
                <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 시트 크기 전환" onPress={() => setSheetStage(cycleMapSheetStage)}>
                  <Text numberOfLines={1} style={styles.panelEyebrow}>{winter ? '❄ WINTER · NEAR ' : 'NEAR '}{displayedRegion}</Text>
                  <Text numberOfLines={1} style={[styles.panelTitle, compact && styles.panelTitleCompact]}>주변 푸드트럭 {backendMode ? displayedListStores.length : visibleMockTrucks.length}곳</Text>
                </Pressable>
              </View>
              <View style={styles.sheetHeaderRight}>
                <View style={styles.stageButtons}>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={sheetStage === 'minimized' ? '시트 기본 크기로 펼치기' : '시트 최소화하여 지도 크게 보기'}
                    onPress={() => setSheetStage(sheetStage === 'minimized' ? 'default' : 'minimized')}
                    style={styles.stageButton}
                  >
                    <MaterialCommunityIcons name={sheetStage === 'minimized' ? 'chevron-up' : 'chevron-down'} size={18} color={premiumColors.ink} />
                    {!compact ? <Text style={styles.stageButtonText}>{sheetStage === 'minimized' ? '펼치기' : '접기'}</Text> : null}
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={sheetStage === 'expanded' ? '시트 기본 크기로 줄이기' : '푸드트럭 목록 크게 보기'}
                    accessibilityState={{ selected: sheetStage === 'expanded' }}
                    onPress={() => setSheetStage(sheetStage === 'expanded' ? 'default' : 'expanded')}
                    style={[styles.stageButton, sheetStage === 'expanded' && styles.stageButtonActive]}
                  >
                    <Text style={styles.stageButtonText}>{sheetStage === 'expanded' ? '기본' : '목록'}</Text>
                  </Pressable>
                </View>
                <View style={styles.trukuCluster}><ChristmasTrim /><TrukuIllustration mood="location" christmasPose="map" size={compact ? 29 : 34} /></View>
              </View>
            </View>
          </View>

          {sheetStage !== 'minimized' ? (
            <ScrollView
              nestedScrollEnabled
              keyboardShouldPersistTaps="handled"
              showsVerticalScrollIndicator={false}
              style={styles.sheetScroll}
              contentContainerStyle={styles.sheetListContent}
            >
              <OfflineBanner onRetry={backendMode ? publicStores.reload : undefined} />
              {locationState === 'checking' || locationState === 'denied' || locationState === 'gps-off' || locationState === 'error' ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{locationState === 'checking' ? '현재 위치를 확인하고 있어요…' : locationMessage}</Text> : null}
              {locationState === 'granted' && locationSource === 'last-known' ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>마지막으로 확인된 위치를 사용 중이에요. 현재 위치와 다를 수 있습니다.</Text> : null}
              {selectedSearchLocation ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{selectedSearchLocation.name} 선택됨 · {mapProvider.renderMode === 'native-view' && nativeMapReady ? '지도 카메라 이동 요청' : '카카오맵 연결 시 지도 이동 가능'} · 예시 검색 위치</Text> : null}
              {backendMode && publicStores.loading ? <SkeletonCard /> : null}
              {backendMode && publicStores.error ? <PublicReadStatus error={publicStores.error} onRetry={publicStores.reload} /> : null}
              {backendMode && !publicStores.loading && !publicStores.error && displayedListStores.length === 0 ? (
                <View>
                  <Text style={styles.providerNotice}>
                    {visibleBounds
                      ? '현재 지도 화면에 보이는 푸드트럭이 없어요.'
                      : '현재 영업 중이거나 공개된 푸드트럭이 없어요.'}
                  </Text>
                  <Pressable accessibilityRole="button" onPress={publicStores.reload}><Text style={styles.searchAction}>목록 새로고침</Text></Pressable>
                </View>
              ) : null}
              {backendMode && !publicStores.loading && !publicStores.error && displayedListStores.length > 0 && displayedMappableStores.length === 0 ? (
                <Text style={styles.providerNotice}>영업 위치 좌표가 없는 매장은 아래 목록에서 확인할 수 있어요.</Text>
              ) : null}
              {!backendMode && visibleMockTrucks.length === 0 ? <Text style={styles.providerNotice}>조건에 맞는 푸드트럭이 없어요. 영업 중 필터를 해제해 보세요.</Text> : null}
              {boundsMessage ? <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{boundsMessage}</Text> : null}
              {visibleBounds ? <Pressable accessibilityRole="button" onPress={() => { setVisibleBounds(null); setBoundsMessage('') }}><Text style={styles.searchAction}>영역 제한 해제</Text></Pressable> : null}
              {showList ? (
                <>
                  {backendMode
                    ? displayedListStores.map((store) => <PremiumPublicTruckCard compact key={store.id} store={store} onPress={() => navigation.navigate('TruckDetail', { truckId: store.id })} />)
                    : visibleMockTrucks.map((truck) => <PremiumTruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}
                </>
              ) : <>
                {backendMode ? selectedPublicStore ? <PremiumPublicTruckCard compact store={selectedPublicStore} onPress={() => navigation.navigate('TruckDetail', { truckId: selectedPublicStore.id })} /> : null : selectedTruck ? <PremiumTruckCard compact truck={selectedTruck} onPress={() => navigation.navigate('TruckDetail', { truckId: selectedTruck.id })} /> : null}
                {(backendMode ? (selectedPublicStore && hasMappablePublicLocation(selectedPublicStore)) : selectedTruck) ? <Pressable accessibilityRole="button" accessibilityLabel="선택한 매장 카카오맵 길찾기" onPress={() => void openSelectedDirections()} style={styles.directionsRow}><MaterialCommunityIcons name="navigation-variant-outline" size={16} color={premiumColors.accentDark} /><Text style={styles.directionsText}>{backendMode ? '카카오맵 길찾기' : '카카오맵에서 위치 검색'}</Text></Pressable> : null}
              </>}
            </ScrollView>
          ) : null}
        </Animated.View>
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
  headerSafe: { position: 'absolute', top: 0, left: 0, right: 0, zIndex: 6, paddingHorizontal: premiumSpacing.lg },
  winterHeader: { backgroundColor: '#1F4D3A', padding: 10, paddingTop: 19, borderRadius: 18, borderColor: '#D4AD69', borderWidth: 1 },
  header: { flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm },
  search: { flex: 1, minWidth: 0, overflow: 'hidden', minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 14, borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.control, backgroundColor: 'rgba(255,255,255,0.96)', ...premiumShadow },
  input: { flex: 1, minWidth: 0, color: premiumColors.ink, fontSize: 13, fontWeight: '600' },
  searchPlaceholder: { flex: 1, minWidth: 0, color: premiumColors.inkMuted, fontSize: 13, fontWeight: '600' },
  searchButton: { flexShrink: 0, paddingHorizontal: 10, paddingVertical: 8, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.accent },
  searchButtonText: { color: premiumColors.white, fontSize: 11, fontWeight: '900' },
  searchKindRow: { alignSelf: 'flex-start', flexDirection: 'row', gap: 6, marginTop: 8 },
  searchKind: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.paper, borderWidth: 1, borderColor: premiumColors.borderSoft },
  searchKindActive: { backgroundColor: premiumColors.sageSoft },
  searchKindText: { color: premiumColors.ink, fontSize: 10, fontWeight: '800' },
  recentRow: { marginTop: 6, maxHeight: 34 },
  recentContent: { alignItems: 'center', gap: 6 },
  recentLabel: { color: premiumColors.inkMuted, fontSize: 10 },
  searchResults: { marginTop: 8, padding: 12, borderRadius: premiumRadius.control, backgroundColor: premiumColors.paper, borderWidth: 1, borderColor: premiumColors.borderSoft, ...premiumShadow },
  searchMockNotice: { color: premiumColors.accentDark, marginBottom: 5, fontSize: 10, fontWeight: '800' },
  searchStatus: { color: premiumColors.inkMuted, fontSize: 11, lineHeight: 17 },
  searchList: { maxHeight: 190 },
  searchResult: { paddingVertical: 9, borderBottomWidth: 1, borderBottomColor: premiumColors.borderSoft },
  searchResultName: { color: premiumColors.ink, fontSize: 12, fontWeight: '800' },
  searchResultAddress: { color: premiumColors.inkMuted, marginTop: 2, fontSize: 10 },
  searchAction: { color: premiumColors.accentDark, paddingVertical: 8, fontSize: 11, fontWeight: '900' },
  circleButton: { flexShrink: 0, width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 24, backgroundColor: 'rgba(255,255,255,0.96)', ...premiumShadow },
  circleButtonActive: { backgroundColor: premiumColors.sageSoft },
  mockBadge: { alignSelf: 'flex-start', marginTop: premiumSpacing.sm, paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(33,31,28,0.76)' },
  mockBadgeText: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 0.8 },
  pin: { position: 'absolute', width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderWidth: 3, borderColor: premiumColors.white, borderRadius: 20, backgroundColor: premiumColors.accent, ...premiumShadow },
  pinSelected: { width: 48, height: 48, marginLeft: -4, marginTop: -4, borderRadius: 24, backgroundColor: premiumColors.accentDark },
  me: { position: 'absolute', top: '48%', left: '48%', width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 21, backgroundColor: 'rgba(59,140,236,0.20)' },
  meLastKnown: { backgroundColor: 'rgba(120,120,120,0.18)' },
  meDot: { width: 14, height: 14, borderWidth: 3, borderColor: premiumColors.white, borderRadius: 7, backgroundColor: '#3B8CEC' },
  floatingRow: { position: 'absolute', left: premiumSpacing.lg, right: premiumSpacing.lg, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', zIndex: 4 },
  locateButton: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 24, backgroundColor: premiumColors.paper, ...premiumShadow },
  areaButton: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 12, borderRadius: premiumRadius.pill, borderWidth: 1, borderColor: premiumColors.borderSoft, backgroundColor: premiumColors.paper, ...premiumShadow },
  areaButtonText: { color: premiumColors.ink, fontSize: 10, fontWeight: '900' },
  bottomPanel: { position: 'absolute', left: 0, right: 0, bottom: 0, zIndex: 5, overflow: 'hidden', paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.md, borderTopLeftRadius: premiumRadius.sheet, borderTopRightRadius: premiumRadius.sheet, backgroundColor: premiumColors.canvas, borderTopWidth: 1, borderColor: premiumColors.borderSoft, ...premiumShadow },
  winterBottomPanel: { borderColor: '#DCC39A' },
  wideSheet: { borderLeftWidth: 1, borderRightWidth: 1 },
  sheetDragArea: { paddingTop: 6, paddingBottom: 8 },
  handleTouch: { alignSelf: 'stretch', alignItems: 'center', paddingVertical: 6 },
  handle: { width: 42, height: 4, borderRadius: 2, backgroundColor: premiumColors.border },
  sheetScroll: { flex: 1, minHeight: 0 },
  sheetListContent: { gap: 10, paddingTop: 4, paddingBottom: 14 },
  directionsRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, marginTop: 4, minHeight: 42, borderRadius: premiumRadius.control, borderWidth: 1, borderColor: premiumColors.borderSoft, backgroundColor: premiumColors.paper },
  directionsText: { color: premiumColors.accentDark, fontSize: 12, fontWeight: '900' },
  panelHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  panelHeaderCopy: { flex: 1, minWidth: 0 },
  panelEyebrow: { color: premiumColors.accent, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  panelTitle: { color: premiumColors.ink, marginTop: 2, fontSize: 17, fontWeight: '900', letterSpacing: -0.5 },
  panelTitleCompact: { fontSize: 15 },
  sheetHeaderRight: { flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 0 },
  stageButtons: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  stageButton: { minHeight: 34, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 2, paddingHorizontal: 9, borderRadius: premiumRadius.pill, borderWidth: 1, borderColor: premiumColors.borderSoft, backgroundColor: premiumColors.paper },
  stageButtonActive: { backgroundColor: premiumColors.sageSoft, borderColor: '#B5CEBA' },
  stageButtonText: { color: premiumColors.ink, fontSize: 10, fontWeight: '800' },
  trukuCluster: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  demoText: { color: premiumColors.inkMuted, fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  providerNotice: { color: premiumColors.inkMuted, marginTop: 2, marginBottom: 4, fontSize: 10, lineHeight: 15 },
  nativeNotice: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, alignItems: 'center', justifyContent: 'center', padding: 24, backgroundColor: '#ECE9E1' },
  nativeNoticeText: { color: premiumColors.ink, fontSize: 16, fontWeight: '900', textAlign: 'center' },
  nativeError: { color: premiumColors.inkMuted, marginTop: 8, fontSize: 11, textAlign: 'center' },
  mapTypeButton: { alignSelf: 'flex-end', marginTop: premiumSpacing.sm, paddingHorizontal: 12, paddingVertical: 7, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.paper, ...premiumShadow },
  mapTypeText: { color: premiumColors.ink, fontSize: 10, fontWeight: '900' },
})
