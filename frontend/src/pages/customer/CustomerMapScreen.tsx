import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Location from 'expo-location'
import { useEffect, useMemo, useState } from 'react'
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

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

type LocationState = 'idle' | 'granted' | 'denied' | 'gps-off'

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
  const [region, setRegion] = useState('성수동')
  const [layers, setLayers] = useState(false)
  const [selectedId, setSelectedId] = useState(foodTrucks[0]?.id)
  const backendMode = isOfficialPublicReadBackendEnabled()
  const publicStores = usePublicStoreList(backendMode, { limit: 50 })
  const mapProvider = resolveMapProvider(process.env.EXPO_PUBLIC_MAP_MODE, false)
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
  const selectedPublicStore = useMemo(() => publicStores.items.find((store) => store.id === selectedId) ?? publicStores.items[0] ?? null, [publicStores.items, selectedId])
  useEffect(() => {
    const firstStore = publicStores.items[0]
    if (backendMode && firstStore && !publicStores.items.some((store) => store.id === selectedId)) setSelectedId(firstStore.id)
  }, [backendMode, publicStores.items, selectedId])

  const publicPinPosition = (store: MappablePublicStore) => {
    const latitudeSpan = publicBounds.maxLatitude - publicBounds.minLatitude
    const longitudeSpan = publicBounds.maxLongitude - publicBounds.minLongitude
    const vertical = latitudeSpan === 0 ? 0.5 : (publicBounds.maxLatitude - store.displayLocation.latitude) / latitudeSpan
    const horizontal = longitudeSpan === 0 ? 0.5 : (store.displayLocation.longitude - publicBounds.minLongitude) / longitudeSpan
    return { top: `${24 + vertical * 34}%`, left: `${14 + horizontal * 70}%` }
  }

  const requestLocation = async () => {
    const enabled = await Location.hasServicesEnabledAsync()
    if (!enabled) { setLocationState('gps-off'); return }
    const permission = await Location.requestForegroundPermissionsAsync()
    setLocationState(permission.granted ? 'granted' : 'denied')
  }

  const locationMessage = locationState === 'denied'
    ? '위치 권한 없이도 지역을 직접 검색할 수 있어요.'
    : locationState === 'gps-off'
      ? 'GPS가 꺼져 있어요. 지역 검색은 계속 사용할 수 있습니다.'
      : mapProvider.capability.reason

  return (
    <View style={styles.screen}>
      {focused ? <StatusBar style="dark" /> : null}
      <View style={[styles.map, layers && styles.mapAlternate]} accessibilityLabel="위치 탐색 예시">
        <View style={styles.parkOne} /><View style={styles.parkTwo} /><View style={styles.water} />
        {[0, 1, 2, 3, 4, 5].map((row) => <View key={`h-${row}`} style={[styles.roadHorizontal, { top: 62 + row * 69, transform: [{ rotate: row % 2 ? '-5deg' : '3deg' }] }]} />)}
        {[0, 1, 2, 3].map((column) => <View key={`v-${column}`} style={[styles.roadVertical, { left: 36 + column * 98, transform: [{ rotate: column % 2 ? '9deg' : '-7deg' }] }]} />)}

        {(backendMode ? mappableStores : foodTrucks).map((truck, index) => {
          const selected = backendMode ? truck.id === selectedPublicStore?.id : truck.id === selectedTruck?.id
          return (
            <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 지도 핀 선택`} key={truck.id} style={[styles.pin, backendMode ? publicPinPosition(truck as MappablePublicStore) : pinPositions[index], selected && styles.pinSelected]} onPress={() => setSelectedId(truck.id)}>
              <MaterialCommunityIcons name="truck-outline" size={selected ? 21 : 18} color={premiumColors.white} />
            </Pressable>
          )
        })}
        {locationState === 'granted' ? <View style={styles.me}><View style={styles.meDot} /></View> : null}

        <SafeAreaView edges={['top', 'left', 'right']} style={styles.headerSafe} pointerEvents="box-none">
          <View style={[styles.header, winter && styles.winterHeader]}>
            <ChristmasHeroTrim />
            <View style={styles.search}>
              <MaterialCommunityIcons name="magnify" size={21} color={premiumColors.ink} />
              <TextInput accessibilityLabel="지역 직접 검색" value={region} onChangeText={setRegion} placeholder="이 지역에서 다시 검색" placeholderTextColor={premiumColors.inkMuted} style={styles.input} />
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel="지도 레이어 전환" onPress={() => setLayers((value) => !value)} style={[styles.circleButton, layers && styles.circleButtonActive]}>
              <MaterialCommunityIcons name="tune-variant" size={21} color={premiumColors.ink} />
            </Pressable>
          </View>
          <View style={styles.mockBadge}><Text style={styles.mockBadgeText}>{backendMode ? '공개 좌표 · Mock 지도 Provider' : winter ? '❄ WINTER MAP · 지도 연결 준비 중' : '지도 연결 준비 중'}</Text></View>
        </SafeAreaView>

        <Pressable accessibilityRole="button" accessibilityLabel="내 위치 사용" onPress={() => void requestLocation()} style={styles.locateButton}>
          <MaterialCommunityIcons name="crosshairs-gps" size={22} color={locationState === 'granted' ? premiumColors.accent : premiumColors.ink} />
        </Pressable>

        <View style={styles.bottomPanel}>
          <View style={styles.handle} />
          <View style={styles.panelHeader}>
            <View><Text style={styles.panelEyebrow}>{winter ? '❄ WINTER · NEAR ' : 'NEAR '}{region || '지역 미지정'}</Text><Text style={styles.panelTitle}>주변 푸드트럭 {backendMode ? publicStores.items.length : foodTrucks.length}곳</Text></View>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 3 }}><ChristmasTrim /><TrukuIllustration mood="location" christmasPose="map" size={35} /></View>
          </View>
          <Text accessibilityLiveRegion="polite" style={styles.providerNotice}>{backendMode ? '서버 공개 좌표를 Mock 지도 위에 표시합니다. 실제 Kakao 지도 전환은 Provider 준비 후 적용됩니다.' : locationMessage}</Text>
          {backendMode && publicStores.error ? <PublicReadStatus error={publicStores.error} onRetry={publicStores.reload} /> : null}
          {backendMode && !publicStores.loading && !publicStores.error && publicStores.items.length === 0 ? <Text style={styles.providerNotice}>현재 지도에 표시할 공개 푸드트럭이 없어요.</Text> : null}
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
  meDot: { width: 14, height: 14, borderWidth: 3, borderColor: premiumColors.white, borderRadius: 7, backgroundColor: '#3B8CEC' },
  locateButton: { position: 'absolute', right: premiumSpacing.lg, bottom: 270, width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 24, backgroundColor: premiumColors.paper, ...premiumShadow },
  bottomPanel: { position: 'absolute', left: 0, right: 0, bottom: 0, minHeight: 250, paddingHorizontal: premiumSpacing.lg, paddingTop: premiumSpacing.sm, paddingBottom: premiumSpacing.lg, borderTopLeftRadius: premiumRadius.sheet, borderTopRightRadius: premiumRadius.sheet, backgroundColor: premiumColors.canvas },
  handle: { alignSelf: 'center', width: 42, height: 4, marginBottom: premiumSpacing.md, borderRadius: 2, backgroundColor: premiumColors.border },
  panelHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between' },
  panelEyebrow: { color: premiumColors.accent, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  panelTitle: { color: premiumColors.ink, marginTop: 3, fontSize: 18, fontWeight: '900', letterSpacing: -0.5 },
  demoText: { color: premiumColors.inkMuted, fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  providerNotice: { color: premiumColors.inkMuted, marginTop: premiumSpacing.xs, marginBottom: premiumSpacing.md, fontSize: 9, lineHeight: 13 },
})
