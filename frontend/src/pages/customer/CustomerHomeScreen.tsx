import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { ImageBackground, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

const categories = [
  ['전체', 'silverware-fork-knife'],
  ['한식', 'hamburger'],
  ['분식', 'noodles'],
  ['디저트', 'cupcake'],
  ['음료', 'coffee-outline'],
] as const

export function CustomerHomeScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()

  return (
    <View style={styles.screen}>
      <StatusBar style="light" />
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
        <ImageBackground source={premiumPhotography.hero} resizeMode="cover" style={styles.hero} imageStyle={styles.heroImage}>
          <View style={styles.heroShade} />
          <SafeAreaView edges={['top', 'left', 'right']} style={styles.heroSafe}>
            <View style={styles.topline}>
              <View style={styles.brand}>
                <MaterialCommunityIcons name="truck-outline" size={25} color={premiumColors.white} />
                <Text style={styles.brandText}>트럭세권</Text>
              </View>
              <Pressable accessibilityRole="button" accessibilityLabel="알림" style={styles.heroIconButton} onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })}>
                <MaterialCommunityIcons name="bell-outline" size={23} color={premiumColors.white} />
              </Pressable>
            </View>
            <View style={styles.heroCopy}>
              <View style={styles.demoPill}><Text style={styles.demoPillText}>PHOTO · MOCK CONTENT</Text></View>
              <Text style={styles.heroTitle}>지금, 우리 동네{`\n`}푸드트럭을 만나보세요.</Text>
              <Text style={styles.heroSubtitle}>거리에서 만나는 특별한 맛</Text>
            </View>
            <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭과 메뉴 검색" style={styles.searchBar} onPress={() => navigation.navigate('CustomerSearch')}>
              <MaterialCommunityIcons name="magnify" size={23} color={premiumColors.ink} />
              <Text style={styles.searchText}>음식, 메뉴, 매장 검색</Text>
              <MaterialCommunityIcons name="arrow-right" size={20} color={premiumColors.inkMuted} />
            </Pressable>
          </SafeAreaView>
        </ImageBackground>

        <View style={styles.content}>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.categories}>
            {categories.map(([label, icon], index) => (
              <Pressable accessibilityRole="button" accessibilityLabel={`${label} 카테고리 검색`} key={label} onPress={() => navigation.navigate('CustomerSearch', { initialCategory: label })} style={styles.category}>
                <View style={[styles.categoryIcon, index === 0 && styles.categoryIconActive]}>
                  <MaterialCommunityIcons name={icon} size={22} color={index === 0 ? premiumColors.white : premiumColors.ink} />
                </View>
                <Text style={styles.categoryText}>{label}</Text>
              </Pressable>
            ))}
          </ScrollView>

          <View style={styles.sectionHeader}>
            <View><Text style={styles.sectionEyebrow}>NEARBY DISCOVERY</Text><Text style={styles.sectionTitle}>지금 가장 인기 있는 푸드트럭</Text></View>
            <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerSearch')}><Text style={styles.more}>전체 보기</Text></Pressable>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.truckRow}>
            {foodTrucks.map((truck) => <PremiumTruckCard key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}
          </ScrollView>

          <Pressable accessibilityRole="button" accessibilityLabel="지도에서 가까운 푸드트럭 보기" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })} style={styles.editorialCard}>
            <ImageBackground source={premiumPhotography.editorial} resizeMode="cover" style={styles.editorialImage} imageStyle={styles.editorialImageRadius}>
              <View style={styles.editorialShade} />
              <Text style={styles.editorialEyebrow}>TRUCKSEKWON GUIDE</Text>
              <Text style={styles.editorialTitle}>오늘의 거리에서{`\n`}새로운 한 끼를 발견하세요.</Text>
              <View style={styles.editorialAction}><Text style={styles.editorialActionText}>지도 열기</Text><MaterialCommunityIcons name="arrow-top-right" size={18} color={premiumColors.ink} /></View>
            </ImageBackground>
          </Pressable>
          <Text style={styles.mockNotice}>매장·메뉴·영업 정보와 사진 연결은 UI 검증용 Mock입니다.</Text>
        </View>
      </ScrollView>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: premiumColors.canvas },
  scrollContent: { paddingBottom: premiumSpacing.xxl },
  hero: { height: 410, justifyContent: 'flex-end', backgroundColor: premiumColors.night },
  heroImage: { width: '100%', height: '100%', borderBottomLeftRadius: premiumRadius.sheet, borderBottomRightRadius: premiumRadius.sheet },
  heroShade: { ...StyleSheet.absoluteFill, borderBottomLeftRadius: premiumRadius.sheet, borderBottomRightRadius: premiumRadius.sheet, backgroundColor: 'rgba(15, 15, 13, 0.25)' },
  heroSafe: { flex: 1, paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.lg, justifyContent: 'space-between' },
  topline: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm },
  brandText: { color: premiumColors.white, fontSize: 20, fontWeight: '900', letterSpacing: -0.6 },
  heroIconButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'rgba(255,255,255,0.35)', borderRadius: 22, backgroundColor: 'rgba(20,20,18,0.24)' },
  heroCopy: { marginTop: 52 },
  demoPill: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(255,255,255,0.16)' },
  demoPillText: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  heroTitle: { color: premiumColors.white, marginTop: premiumSpacing.md, fontSize: 30, lineHeight: 38, fontWeight: '900', letterSpacing: -1.2, textShadowColor: 'rgba(0,0,0,0.35)', textShadowOffset: { width: 0, height: 2 }, textShadowRadius: 8 },
  heroSubtitle: { color: 'rgba(255,255,255,0.82)', marginTop: premiumSpacing.sm, fontSize: 13, fontWeight: '600' },
  searchBar: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm, paddingHorizontal: premiumSpacing.lg, borderRadius: premiumRadius.control, backgroundColor: 'rgba(255,255,255,0.96)' },
  searchText: { flex: 1, color: premiumColors.inkMuted, fontSize: 14, fontWeight: '600' },
  content: { paddingTop: premiumSpacing.xl, gap: premiumSpacing.xl },
  categories: { paddingHorizontal: premiumSpacing.lg, gap: premiumSpacing.md },
  category: { width: 52, alignItems: 'center', gap: premiumSpacing.xs },
  categoryIcon: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.border, borderRadius: 24, backgroundColor: premiumColors.paper },
  categoryIconActive: { borderColor: premiumColors.ink, backgroundColor: premiumColors.ink },
  categoryText: { color: premiumColors.ink, fontSize: 11, fontWeight: '700' },
  sectionHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', paddingHorizontal: premiumSpacing.lg, gap: premiumSpacing.md },
  sectionEyebrow: { color: premiumColors.accent, marginBottom: 4, fontSize: 9, fontWeight: '900', letterSpacing: 1.2 },
  sectionTitle: { color: premiumColors.ink, fontSize: 19, fontWeight: '900', letterSpacing: -0.65 },
  more: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '700' },
  truckRow: { paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.sm, gap: premiumSpacing.md },
  editorialCard: { marginHorizontal: premiumSpacing.lg, overflow: 'hidden', borderRadius: premiumRadius.card },
  editorialImage: { minHeight: 210, justifyContent: 'flex-end', padding: premiumSpacing.lg },
  editorialImageRadius: { width: '100%', height: '100%', borderRadius: premiumRadius.card },
  editorialShade: { ...StyleSheet.absoluteFill, borderRadius: premiumRadius.card, backgroundColor: 'rgba(18,17,14,0.48)' },
  editorialEyebrow: { color: '#F2B18F', fontSize: 9, fontWeight: '900', letterSpacing: 1.4 },
  editorialTitle: { color: premiumColors.white, marginTop: premiumSpacing.sm, fontSize: 22, lineHeight: 29, fontWeight: '900', letterSpacing: -0.8 },
  editorialAction: { alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: premiumSpacing.lg, paddingHorizontal: premiumSpacing.md, paddingVertical: premiumSpacing.sm, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.white },
  editorialActionText: { color: premiumColors.ink, fontSize: 11, fontWeight: '900' },
  mockNotice: { color: premiumColors.inkMuted, paddingHorizontal: premiumSpacing.lg, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
