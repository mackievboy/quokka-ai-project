import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'
import { PremiumPublicTruckCard } from '../../components/customer/PremiumPublicTruckCard'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicFavoriteStores } from '../../features/publicRead/usePublicRead'

export function CustomerFavoritesScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { favoriteIds } = useAppState()
  const favorites = foodTrucks.filter((truck) => favoriteIds.has(truck.id))
  const backendMode = isOfficialPublicReadBackendEnabled()
  const publicFavorites = usePublicFavoriteStores(backendMode, Array.from(favoriteIds))
  const favoriteCount = backendMode ? publicFavorites.items.length : favorites.length

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      {focused ? <StatusBar style="dark" /> : null}
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.content}>
        <View style={[styles.header, winter && styles.winterHeader]}>
          <View style={styles.headerCopy}><Text style={[styles.eyebrow, winter && styles.winterEyebrow]}>{winter ? '❄ WINTER · SAVED PLACES' : 'SAVED PLACES'}</Text>
          <Text style={[styles.title, winter && styles.winterTitle]}>찜한 푸드트럭</Text>
          <Text style={[styles.subtitle, winter && styles.winterSubtitle]}>다시 찾고 싶은 거리의 맛을 한곳에 모았어요.</Text></View>{winter ? <TrukuIllustration mood="favorite" christmasPose="favorite" size={54} /> : null}
        </View>
        {!winter ? <View style={styles.savedTrukuBanner}><ChristmasBackdrop scene="profile" style={{opacity: 0.25}} /><ChristmasHeroTrim /><ChristmasTrim corner /><TrukuIllustration mood="favorite" christmasPose="gift" size={75} /><View style={styles.savedTrukuCopy}><Text style={styles.savedTrukuEyebrow}>{winter ? "트쿠의 겨울 추천" : "트쿠의 추천"}</Text><Text style={styles.savedTrukuTitle}>트쿠와 함께 모은 골목의 맛</Text><Text style={styles.savedTrukuSub}>좋아하는 푸드트럭을 다시 만나봐.</Text></View></View> : null}
        <View style={[styles.summaryRow, winter && styles.winterSummaryRow]}>
          <Text style={styles.summary}>{favoriteCount}개의 저장된 매장</Text>

        </View>
        {backendMode && publicFavorites.loading ? <Text style={styles.loading}>찜한 공개 매장을 불러오는 중이에요.</Text> : null}
        {backendMode && publicFavorites.error ? <PublicReadStatus error={publicFavorites.error} onRetry={publicFavorites.reload} /> : null}
        {backendMode && (publicFavorites.loading || publicFavorites.error) ? null : favoriteCount ? (
          <View style={styles.list}>
            {backendMode ? publicFavorites.items.map((store) => <PremiumPublicTruckCard compact key={store.id} store={store} onPress={() => navigation.navigate('TruckDetail', { truckId: store.id })} />) : favorites.map((truck) => <PremiumTruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}
          </View>
        ) : (
          <View style={styles.empty}>
            <TrukuIllustration mood="favorite" size={164} />
            <Text style={styles.emptyTitle}>아직 찜한 푸드트럭이 없어요</Text>
            <Text style={styles.emptyText}>관심 있는 푸드트럭의 하트를 눌러{`\n`}나만의 거리 맛집 목록을 만들어 보세요.</Text>
            <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerSearch')} style={styles.searchButton}><Text style={styles.searchButtonText}>푸드트럭 찾기</Text><MaterialCommunityIcons name="arrow-right" size={18} color={premiumColors.white} /></Pressable>
          </View>
        )}

      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  winterHeader: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingTop: 8, paddingBottom: 12, flexGrow: 0, flexShrink: 0, borderBottomWidth: 1, borderBottomColor: '#DCC39A' },
  winterTitle: { color: '#244C3B' },
  winterEyebrow: { color: '#8A5337' },
  winterSubtitle: { color: premiumColors.inkMuted },

  safeArea: { flex: 1, backgroundColor: premiumColors.canvas },
  content: { minHeight: '100%', paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.xxl, gap: premiumSpacing.lg },
  header: { paddingTop: premiumSpacing.sm },
  headerCopy: { flexShrink: 1, minWidth: 0 },
  savedTrukuBanner: { flexDirection: 'row', alignItems: 'center', gap: 5, borderRadius: 19, borderWidth: 1, borderColor: '#F0D9BD', backgroundColor: '#FFF0DC', paddingHorizontal: 8, paddingVertical: 7 },
  savedTrukuCopy: { flex: 1, gap: 4 },
  savedTrukuEyebrow: { color: premiumColors.accent, fontSize: 8, fontWeight: '900', letterSpacing: 1 },
  savedTrukuTitle: { color: premiumColors.ink, fontSize: 15, fontWeight: '900' },
  savedTrukuSub: { color: premiumColors.inkMuted, fontSize: 10 },
  eyebrow: { color: premiumColors.accent, fontSize: 9, fontWeight: '900', letterSpacing: 1.4 },
  title: { color: premiumColors.ink, marginTop: 3, fontSize: 28, fontWeight: '900', letterSpacing: -1 },
  subtitle: { color: premiumColors.inkMuted, marginTop: premiumSpacing.xs, fontSize: 12, lineHeight: 18 },
  summaryRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingTop: premiumSpacing.sm, borderTopWidth: 1, borderTopColor: premiumColors.borderSoft },
  winterSummaryRow: { borderTopWidth: 0, paddingTop: 0 },
  summary: { color: premiumColors.ink, fontSize: 13, fontWeight: '800' },
  mock: { color: premiumColors.inkMuted, fontSize: 8, fontWeight: '900', letterSpacing: 1 },
  list: { gap: premiumSpacing.md },
  empty: { alignItems: 'center', overflow: 'hidden', paddingHorizontal: premiumSpacing.xl, paddingTop: premiumSpacing.lg, paddingBottom: premiumSpacing.xl, borderWidth: 1, borderColor: '#F1D8BF', borderRadius: premiumRadius.card, backgroundColor: '#FFF1DE' },
  emptyTitle: { color: premiumColors.ink, marginTop: premiumSpacing.xs, fontSize: 18, fontWeight: '900', letterSpacing: -0.5 },
  emptyText: { color: premiumColors.inkMuted, marginTop: premiumSpacing.sm, fontSize: 12, lineHeight: 19, textAlign: 'center' },
  searchButton: { minHeight: 50, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: premiumSpacing.xs, alignSelf: 'stretch', marginTop: premiumSpacing.lg, borderRadius: premiumRadius.control, backgroundColor: premiumColors.accent },
  searchButtonText: { color: premiumColors.white, fontSize: 12, fontWeight: '900' },
  demoNotice: { color: premiumColors.inkMuted, fontSize: 10, lineHeight: 15, textAlign: 'center' },
  loading: { color: premiumColors.inkMuted, paddingVertical: 20, fontSize: 12, textAlign: 'center' },
})
