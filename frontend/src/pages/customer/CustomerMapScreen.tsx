import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import * as Location from 'expo-location'
import { useState } from 'react'
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { AppButton } from '../../components/AppButton'
import { StatusView } from '../../components/StatusView'
import { TruckCard } from '../../components/TruckCard'
import { resolveMapProvider } from '../../features/map/provider'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type LocationState = 'idle' | 'granted' | 'denied' | 'gps-off'
export function CustomerMapScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const [locationState, setLocationState] = useState<LocationState>('idle')
  const [region, setRegion] = useState('성수동')
  const [layers, setLayers] = useState(false)
  const mapProvider = resolveMapProvider(process.env.EXPO_PUBLIC_MAP_MODE, false)
  const requestLocation = async () => {
    const enabled = await Location.hasServicesEnabledAsync()
    if (!enabled) { setLocationState('gps-off'); return }
    const permission = await Location.requestForegroundPermissionsAsync()
    setLocationState(permission.granted ? 'granted' : 'denied')
  }
  const status = locationState === 'denied' ? { title: '위치 권한이 거부됐어요', description: '권한 없이도 아래 지역 검색으로 푸드트럭을 찾을 수 있습니다.' } : { title: 'GPS가 꺼져 있어요', description: '기기 위치 서비스를 켜거나 지역을 직접 검색해 주세요.' }
  return <SafeAreaView style={styles.screen} edges={['top', 'left', 'right']}>
    <View style={styles.header}><View style={styles.search}><MaterialCommunityIcons name="magnify" size={20} color={colors.brownSoft} /><TextInput accessibilityLabel="지역 직접 검색" value={region} onChangeText={setRegion} placeholder="동네·지역 직접 검색" style={styles.input} /></View><Pressable accessibilityRole="button" accessibilityLabel="지도 레이어 전환" onPress={() => setLayers((value) => !value)} style={[styles.layer, layers && styles.layerActive]}><MaterialCommunityIcons name="layers-outline" size={22} color={colors.brown} /></Pressable></View>
    <View style={[styles.map, layers && styles.mapLayer]} accessibilityLabel="실제 지도가 아닌 위치 탐색 데모">
      {[0, 1, 2, 3, 4].map((row) => <View key={row} style={[styles.road, { top: 70 + row * 88, transform: [{ rotate: row % 2 ? '-7deg' : '5deg' }] }]} />)}
      {[{ top: 120, left: 54 }, { top: 210, right: 58 }, { top: 310, left: 148 }].map((position, index) => <Pressable accessibilityRole="button" accessibilityLabel={`${foodTrucks[index]?.name} 상세 보기`} key={index} style={[styles.pin, position]} onPress={() => navigation.navigate('TruckDetail', { truckId: foodTrucks[index]!.id })}><MaterialCommunityIcons name="truck" size={22} color={colors.white} /></Pressable>)}
      {locationState === 'granted' ? <View style={styles.me}><View style={styles.meDot} /></View> : null}<View style={styles.mockBadge}><Text style={styles.mockText}>MOCK MAP · {region || '지역 미지정'}</Text></View>
      {locationState === 'denied' || locationState === 'gps-off' ? <View style={styles.permission}><StatusView tone="info" title={status.title} description={status.description} actionLabel="다시 확인" onAction={() => void requestLocation()} /></View> : null}
      {locationState === 'idle' ? <View style={styles.locate}><AppButton label="내 위치 사용" onPress={() => void requestLocation()} /><Text style={styles.locateHint}>거부해도 직접 검색할 수 있어요.</Text></View> : null}
    </View>
    <View style={styles.sheet}><Text style={styles.sheetTitle}>{region || '주변'} 푸드트럭 {foodTrucks.length}곳</Text><Text accessibilityLiveRegion="polite" style={[styles.providerNotice, !mapProvider.capability.configured && styles.providerError]}>{mapProvider.capability.reason}</Text><ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.trucks}>{foodTrucks.map((truck) => <TruckCard key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}</ScrollView></View>
  </SafeAreaView>
}
const styles = StyleSheet.create({ screen: { flex: 1, backgroundColor: colors.background }, header: { position: 'absolute', zIndex: 6, top: 52, left: 16, right: 16, flexDirection: 'row', gap: spacing.sm }, search: { flex: 1, minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingHorizontal: spacing.lg, borderRadius: radius.pill, backgroundColor: colors.white }, input: { flex: 1, color: colors.brown, fontSize: 13 }, layer: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderRadius: 24, backgroundColor: colors.white }, layerActive: { backgroundColor: colors.greenSoft }, map: { flex: 1, overflow: 'hidden', backgroundColor: '#F3EEDC' }, mapLayer: { backgroundColor: '#E8F3F8' }, road: { position: 'absolute', left: -60, right: -60, height: 34, backgroundColor: colors.white }, pin: { position: 'absolute', width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 4, borderColor: colors.white, borderRadius: 24, backgroundColor: colors.orange }, me: { position: 'absolute', top: '45%', left: '46%', width: 38, height: 38, alignItems: 'center', justifyContent: 'center', borderRadius: 20, backgroundColor: '#76B6FF55' }, meDot: { width: 14, height: 14, borderWidth: 3, borderColor: colors.white, borderRadius: 8, backgroundColor: '#2A8FFF' }, mockBadge: { position: 'absolute', top: 112, right: 18, paddingHorizontal: 8, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.brown }, mockText: { color: colors.white, fontSize: 9, fontWeight: '900' }, permission: { position: 'absolute', top: 165, left: 16, right: 16 }, locate: { position: 'absolute', top: 165, left: 44, right: 44 }, locateHint: { color: colors.brownSoft, marginTop: 5, fontSize: 10, textAlign: 'center' }, sheet: { paddingTop: spacing.lg, paddingBottom: spacing.sm, backgroundColor: colors.background }, sheetTitle: { color: colors.brown, paddingHorizontal: spacing.lg, marginBottom: spacing.xs, fontSize: 17, fontWeight: '900' }, providerNotice: { color: colors.brownSoft, paddingHorizontal: spacing.lg, marginBottom: spacing.md, fontSize: 10 }, providerError: { color: colors.danger }, trucks: { paddingHorizontal: spacing.lg, gap: spacing.md } })
