import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors } from '../../styles/theme'

const P = {
  canvas: '#FFF8F1',
  paper: '#FFFFFF',
  ink: '#322014',
  muted: '#806456',
  orange: premiumColors.accent,
  cream: '#FFE2BF',
  line: '#F0E0D2',
} as const

export function CustomerFavoritesScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width } = useWindowDimensions()
  const compact = width < 360
  const { favoriteIds } = useAppState()
  const favorites = foodTrucks.filter((truck) => favoriteIds.has(truck.id))
  const openSearch = () => navigation.navigate('CustomerSearch')

  return (
    <SafeAreaView style={styles.safe} edges={['top', 'left', 'right']}>
      <StatusBar style="dark" />
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.content}>
        <View style={styles.topline}>
          <View><Text style={styles.toplineBrand}>트럭세권</Text><Text style={styles.toplineMini}>YOUR LITTLE COLLECTION</Text></View>
          <View style={styles.toplineHeart}><MaterialCommunityIcons name="heart" size={21} color={P.orange} /></View>
        </View>

        <View style={[styles.hero, compact && styles.heroCompact]}>
          <View pointerEvents="none" style={styles.heroOrb} />
          <View style={styles.heroCopy}>
            <Text style={styles.heroEyebrow}>SAVED PLACES</Text>
            <Text style={[styles.heroTitle, compact && styles.heroTitleSmall]}>좋아하는 맛은,{ '\n' }언제든 가까이.</Text>
            <Text style={[styles.heroCaption, compact && styles.heroCaptionSmall]}>다시 가고 싶은 푸드트럭을{ '\n' }여기에 모아둘게.</Text>
          </View>
          <TrukuIllustration mood="favorite" size={compact ? 136 : 160} style={styles.heroMascot} />
        </View>

        <View style={styles.sectionHeader}>
          <View style={styles.sectionCopy}>
            <Text style={styles.sectionEyebrow}>MY FAVORITES · DEMO</Text>
            <Text style={styles.sectionTitle}>찜한 푸드트럭</Text>
          </View>
          <View style={styles.count}><Text style={styles.countText}>{favorites.length}곳 저장</Text></View>
        </View>

        {favorites.length ? (
          <View style={styles.list}>
            {favorites.map((truck) => <PremiumTruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}
            <Pressable accessibilityRole="button" accessibilityLabel="더 많은 푸드트럭 찾아보기" onPress={openSearch} style={styles.explore}>
              <View style={styles.exploreIcon}><MaterialCommunityIcons name="compass-outline" size={23} color={P.orange} /></View>
              <View style={styles.exploreCopy}>
                <Text style={styles.exploreTitle}>새로운 동네 맛집도 찾아볼까?</Text>
                <Text style={styles.exploreCaption}>좋아하는 푸드트럭을 더 모아봐</Text>
              </View>
              <MaterialCommunityIcons name="arrow-right" size={20} color={P.ink} />
            </Pressable>
          </View>
        ) : (
          <View style={styles.empty}>
            <View pointerEvents="none" style={styles.emptyHalo} />
            <TrukuIllustration mood="favorite" size={compact ? 156 : 186} style={styles.emptyMascot} />
            <Text style={styles.emptyTitle}>아직 찜한 푸드트럭이 없네!</Text>
            <Text style={styles.emptyCopy}>마음에 드는 푸드트럭의 하트를 누르면{'\n'}언제든 이곳에서 다시 찾을 수 있어.</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 찾기" onPress={openSearch} style={styles.emptyButton}>
              <Text style={styles.emptyButtonText}>푸드트럭 찾으러 가기</Text><MaterialCommunityIcons name="arrow-right" size={18} color="#FFFFFF" />
            </Pressable>
          </View>
        )}
        <Text style={styles.notice}>매장 정보와 찜 상태는 현재 UI 확인을 위한 데모예요. 계정과 서버에 동기화되지 않아요.</Text>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: P.canvas },
  content: { paddingHorizontal: 18, paddingBottom: 38, gap: 18 },
  topline: { minHeight: 58, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  toplineBrand: { color: P.ink, fontSize: 17, fontWeight: '900', letterSpacing: -0.5 },
  toplineMini: { color: P.orange, marginTop: 2, fontSize: 7, fontWeight: '900', letterSpacing: 1.2 },
  toplineHeart: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 15, backgroundColor: P.paper },
  hero: { minHeight: 210, overflow: 'hidden', borderRadius: 25, backgroundColor: P.cream, position: 'relative' },
  heroCompact: { minHeight: 190 },
  heroOrb: { position: 'absolute', right: -15, top: -65, width: 220, height: 220, borderRadius: 115, backgroundColor: '#FFF0DD' },
  heroCopy: { paddingLeft: 21, paddingTop: 26, width: '65%', zIndex: 2 },
  heroEyebrow: { color: '#B65B1B', fontSize: 9, fontWeight: '900', letterSpacing: 1.15 },
  heroTitle: { color: P.ink, fontSize: 25, lineHeight: 32, marginTop: 10, fontWeight: '900', letterSpacing: -0.85 },
  heroTitleSmall: { fontSize: 21, lineHeight: 28 },
  heroCaption: { color: '#7A5138', fontSize: 11, lineHeight: 18, fontWeight: '700', marginTop: 11 },
  heroCaptionSmall: { fontSize: 10, lineHeight: 16 },
  heroMascot: { position: 'absolute', right: -7, bottom: 0, zIndex: 1 },
  sectionHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: 6, marginTop: 6 },
  sectionCopy: { flex: 1 },
  sectionEyebrow: { color: P.orange, fontSize: 8, fontWeight: '900', letterSpacing: 1.3, marginBottom: 5 },
  sectionTitle: { color: P.ink, fontSize: 23, letterSpacing: -0.8, fontWeight: '900' },
  count: { borderRadius: 999, backgroundColor: '#FFE9D7', paddingHorizontal: 13, paddingVertical: 9 },
  countText: { color: '#B9570A', fontSize: 11, fontWeight: '900' },
  list: { gap: 13 },
  explore: { flexDirection: 'row', alignItems: 'center', gap: 11, minHeight: 86, padding: 13, marginTop: 5, borderRadius: 20, borderWidth: 1, borderColor: P.line, backgroundColor: P.paper },
  exploreIcon: { width: 46, height: 46, borderRadius: 15, justifyContent: 'center', alignItems: 'center', backgroundColor: '#FFF0E2' },
  exploreCopy: { minWidth: 0, flex: 1, gap: 4 },
  exploreTitle: { color: P.ink, fontSize: 12, fontWeight: '900' },
  exploreCaption: { color: P.muted, fontSize: 10 },
  empty: { minHeight: 343, overflow: 'hidden', alignItems: 'center', justifyContent: 'center', paddingHorizontal: 15, paddingBottom: 22, borderRadius: 25, borderWidth: 1, borderColor: P.line, backgroundColor: P.paper },
  emptyHalo: { position: 'absolute', top: 6, width: 230, height: 230, borderRadius: 120, backgroundColor: '#FFF0E2' },
  emptyMascot: { marginTop: 8 },
  emptyTitle: { color: P.ink, marginTop: -3, fontSize: 18, fontWeight: '900', letterSpacing: -0.6, textAlign: 'center' },
  emptyCopy: { color: P.muted, marginTop: 9, fontSize: 12, lineHeight: 19, textAlign: 'center' },
  emptyButton: { minHeight: 50, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, alignSelf: 'stretch', marginTop: 18, borderRadius: 16, backgroundColor: P.orange },
  emptyButtonText: { color: '#FFFFFF', fontSize: 13, fontWeight: '900' },
  notice: { color: P.muted, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
