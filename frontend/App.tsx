import { MaterialCommunityIcons } from '@expo/vector-icons'
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs'
import { DefaultTheme, NavigationContainer, useNavigation } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Linking from 'expo-linking'
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context'
import type { ComponentProps } from 'react'
import { Keyboard, Pressable, View, StyleSheet, Text } from 'react-native'
import type { NativeStackHeaderProps, NativeStackNavigationProp } from '@react-navigation/native-stack'

import { AppStateProvider, useAppState } from './src/hooks/useAppState'
import { SeasonalThemeProvider, useSeasonalTheme } from './src/features/seasonal/SeasonalTheme'
import type { CustomerTabParamList, OwnerTabParamList, RootStackParamList } from './src/navigation/types'
import { AdminApplicationsScreen } from './src/pages/admin/AdminApplicationsScreen'
import { AdminDashboardScreen } from './src/pages/admin/AdminDashboardScreen'
import { AdminApplicationDetailScreen } from './src/pages/admin/AdminApplicationDetailScreen'
import { AdminAdReviewDetailScreen } from './src/pages/admin/AdminAdReviewDetailScreen'
import { AdminAdReviewsScreen } from './src/pages/admin/AdminAdReviewsScreen'
import { AccountSettingsScreen } from './src/pages/auth/AccountSettingsScreen'
import { OwnerApplicationStatusScreen } from './src/pages/auth/OwnerApplicationStatusScreen'
import { OwnerLoginScreen } from './src/pages/auth/OwnerLoginScreen'
import { OwnerRegistrationScreen } from './src/pages/auth/OwnerRegistrationScreen'
import { SessionBootstrapScreen } from './src/pages/auth/SessionBootstrapScreen'
import { CustomerFavoritesScreen } from './src/pages/customer/CustomerFavoritesScreen'
import { CustomerHomeScreen } from './src/pages/customer/CustomerHomeScreen'
import { CustomerInfoScreen } from './src/pages/customer/CustomerInfoScreen'
import { CustomerMapScreen } from './src/pages/customer/CustomerMapScreen'
import { CustomerProfileScreen } from './src/pages/customer/CustomerProfileScreen'
import { CustomerSearchScreen } from './src/pages/customer/CustomerSearchScreen'
import { TrukuGalleryScreen } from './src/pages/dev/TrukuGalleryScreen'
import { TrukuHomeConceptScreen } from './src/pages/dev/TrukuHomeConceptScreen'
import { ChristmasAssetGalleryScreen } from './src/pages/dev/ChristmasAssetGalleryScreen'
import { OnboardingScreen } from './src/pages/customer/OnboardingScreen'
import { PublicReadPreviewScreen } from './src/pages/customer/PublicReadPreviewScreen'
import { SplashScreen } from './src/pages/customer/SplashScreen'
import { TruckDetailScreen } from './src/pages/customer/TruckDetailScreen'
import { AdCreatorScreen } from './src/pages/owner/AdCreatorScreen'
import { AdDetailScreen } from './src/pages/owner/AdDetailScreen'
import { AdGeneratingScreen } from './src/pages/owner/AdGeneratingScreen'
import { AdManagementScreen } from './src/pages/owner/AdManagementScreen'
import { AdResultScreen } from './src/pages/owner/AdResultScreen'
import { AdReviewScreen } from './src/pages/owner/AdReviewScreen'
import { BackendAdCreatorScreen, BackendAdHistoryScreen, BackendAdReviewScreen, BackendAdJobScreen } from './src/pages/owner/BackendAdFlowScreens'
import { BackendMenuManagementScreen, BackendScheduleManagementScreen, BackendStoreManagementScreen } from './src/pages/owner/BackendOwnerManagementScreens'
import { OwnerArchiveReviewScreen } from './src/pages/owner/OwnerArchiveReviewScreen'
import { OwnerRc2ResultReviewScreen } from './src/pages/owner/OwnerRc2ResultReviewScreen'
import { isDevArchiveReviewEnabled } from './src/features/ownerApi/archiveReviewTarget'
import { isDevRc2ResultReviewEnabled } from './src/features/ownerApi/rc2ResultReviewTarget'
import { MenuManagementScreen } from './src/pages/owner/MenuManagementScreen'
import { OwnerAccessRequiredScreen } from './src/pages/owner/OwnerAccessRequiredScreen'
import { OwnerDashboardScreen } from './src/pages/owner/OwnerDashboardScreen'
import { OwnerProfileSettingsScreen } from './src/pages/owner/OwnerProfileSettingsScreen'
import { ScheduleManagementScreen } from './src/pages/owner/ScheduleManagementScreen'
import { TruckManagementScreen } from './src/pages/owner/TruckManagementScreen'
import { UIStateGalleryScreen } from './src/pages/owner/UIStateGalleryScreen'
import { PublicLandingScreen } from './src/pages/landing/PublicLandingScreen'
import { AppButton } from './src/components/AppButton'
import { AppCard } from './src/components/AppCard'
import { AppScreen } from './src/components/AppScreen'
import { StatusView } from './src/components/StatusView'
import { colors, premiumColors } from './src/styles/theme'

function CompactStackHeader({ navigation, back }: NativeStackHeaderProps) {
  const insets = useSafeAreaInsets()
  return <View style={[headerStyles.safe, { paddingTop: insets.top, paddingLeft: insets.left, paddingRight: insets.right }]}>
    <View style={headerStyles.row}>
      {back ? <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => { Keyboard.dismiss(); navigation.goBack() }} style={headerStyles.back}><MaterialCommunityIcons name="arrow-left" size={20} color={colors.brown} /></Pressable> : null}
    </View>
  </View>
}
const headerStyles = StyleSheet.create({ safe: { backgroundColor: colors.background }, row: { height: 48, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12 }, back: { width: 44, height: 44, justifyContent: 'center', alignItems: 'center' } })

const RootStack = createNativeStackNavigator<RootStackParamList>()
const CustomerTabs = createBottomTabNavigator<CustomerTabParamList>()
const OwnerTabs = createBottomTabNavigator<OwnerTabParamList>()

const ownerTabScreenOptions = (holiday: boolean, bottomInset: number) => ({ route }: { route: { name: string } }) => ({
  headerShown: false,
  tabBarActiveTintColor: colors.orange,
  tabBarInactiveTintColor: colors.brownSoft,
  tabBarStyle: { height: 68 + bottomInset, paddingTop: 7, paddingBottom: 8 + bottomInset, borderTopColor: holiday ? '#D9C09F' : colors.line, borderTopWidth: holiday ? 2 : 1, backgroundColor: holiday ? '#FFFCF7' : colors.white },
  tabBarLabelStyle: { fontSize: 10, fontWeight: '800' as const },
  tabBarIcon: ({ color, focused, size }: { color: string; focused: boolean; size: number }) => {
    const icons: Record<string, [keyof typeof MaterialCommunityIcons.glyphMap, keyof typeof MaterialCommunityIcons.glyphMap]> = {
      OwnerDashboard: ['home-variant-outline', 'home-variant'], OwnerTruck: ['truck-outline', 'truck'], OwnerMenu: ['food-outline', 'food'], OwnerAds: ['bullhorn-outline', 'bullhorn'],
    }
    const pair = icons[route.name] ?? ['circle-outline', 'circle']
    return <MaterialCommunityIcons name={focused ? pair[1] : pair[0]} size={size} color={color} />
  },
})

const customerTabScreenOptions = (holiday: boolean, bottomInset: number) => ({ route }: { route: { name: string } }) => ({
  headerShown: false,
  tabBarActiveTintColor: premiumColors.accent,
  tabBarInactiveTintColor: premiumColors.inkMuted,
  tabBarStyle: { height: 72 + bottomInset, paddingTop: 8, paddingBottom: 9 + bottomInset, borderTopWidth: holiday ? 2 : 1, borderTopColor: holiday ? '#D9C09F' : premiumColors.borderSoft, backgroundColor: holiday ? '#FFFCF7' : premiumColors.paper },
  tabBarLabelStyle: { fontSize: 9, fontWeight: '800' as const },
  tabBarIcon: ({ color, focused, size }: { color: string; focused: boolean; size: number }) => {
    const icons: Record<string, [keyof typeof MaterialCommunityIcons.glyphMap, keyof typeof MaterialCommunityIcons.glyphMap]> = {
      CustomerHome: ['home-outline', 'home'],
      CustomerMap: ['map-marker-outline', 'map-marker'],
      CustomerSearchTab: ['magnify', 'magnify'],
      CustomerFavorites: ['heart-outline', 'heart'],
      CustomerProfile: ['account-outline', 'account'],
    }
    const pair = icons[route.name] ?? ['circle-outline', 'circle']
    return <MaterialCommunityIcons name={focused ? pair[1] : pair[0]} size={size} color={color} />
  },
})

function CustomerTabNavigator() {
  const { bottom } = useSafeAreaInsets()
  const { season } = useSeasonalTheme()
  return (
    <CustomerTabs.Navigator screenOptions={customerTabScreenOptions(season === 'christmas', bottom)}>
      <CustomerTabs.Screen name="CustomerHome" component={CustomerHomeScreen} options={{ title: '홈' }} />
      <CustomerTabs.Screen name="CustomerMap" component={CustomerMapScreen} options={{ title: '지도' }} />
      <CustomerTabs.Screen name="CustomerSearchTab" component={CustomerSearchScreen} options={{ title: '검색' }} />
      <CustomerTabs.Screen name="CustomerFavorites" component={CustomerFavoritesScreen} options={{ title: '찜' }} />
      <CustomerTabs.Screen name="CustomerProfile" component={CustomerProfileScreen} options={{ title: '내 정보' }} />
    </CustomerTabs.Navigator>
  )
}

function OwnerTabNavigator() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { bottom } = useSafeAreaInsets()
  const { hasOwnerAccess, ownerApiMode, backendOwnerLoading, backendOwnerStores, refreshBackendOwnerStores } = useAppState()
  const { season } = useSeasonalTheme()
  if (ownerApiMode === 'backend' && backendOwnerLoading) return <AppScreen eyebrow="OWNER STUDIO" title="점주 스튜디오"><StatusView tone="loading" title="매장 관리 권한을 확인하고 있어요" description="서버에서 관리 가능한 매장 정보를 불러오는 중입니다." /></AppScreen>
  if (!hasOwnerAccess) return <OwnerAccessRequiredScreen />
  if (ownerApiMode === 'backend') return <AppScreen eyebrow="OWNER STUDIO · REAL API" title="관리 매장 (실제 Backend)" subtitle="서버에서 확인된 관리 매장을 실제 PR #114·#115 API로 관리합니다.">{backendOwnerStores.map(store => <AppCard key={store.id}><Text style={{ color: colors.brown, fontSize: 15, fontWeight: '900' }}>{store.name}</Text><Text style={{ color: colors.brownSoft, marginTop: 4, fontSize: 11 }}>실제 서버 매장 권한 확인 완료 · 카테고리 {store.categoryCode}</Text></AppCard>)}<StatusView tone="info" title="실제 Backend API 연동 모드 (Mock 미리보기와 분리)" description="매장·메뉴·영업 일정 관리, raw JPEG 원본 업로드(source_asset_id), 광고 접수·결과 조회 및 Instagram 준비·명시적 승인(If-Match)이 실제 Backend API로 연결되어 있습니다." />{isDevRc2ResultReviewEnabled() ? <AppButton variant="secondary" label="RC2 결과 조회 (읽기 전용)" onPress={() => navigation.navigate('OwnerRc2ResultReview')} /> : null}<AppButton label="매장 관리 (실제 API)" onPress={() => navigation.navigate('BackendStoreManagement')} /><AppButton variant="secondary" label="메뉴 관리 (실제 API)" onPress={() => navigation.navigate('BackendMenuManagement')} /><AppButton variant="secondary" label="영업 일정 관리 (실제 API)" onPress={() => navigation.navigate('BackendScheduleManagement')} /><AppButton label="광고 작업 접수" onPress={() => navigation.navigate('OwnerAdCreator')} /><AppButton variant="secondary" label="광고 작업 이력" onPress={() => navigation.navigate('BackendAdHistory')} /><AppButton variant="secondary" label="관리 매장 새로고침" onPress={refreshBackendOwnerStores} /><AppButton variant="ghost" label="계정 설정" onPress={() => navigation.navigate('AccountSettings')} /><AppButton variant="ghost" label="소비자 화면으로 돌아가기" onPress={() => navigation.navigate('CustomerTabs')} /></AppScreen>
  return (
    <OwnerTabs.Navigator screenOptions={ownerTabScreenOptions(season === 'christmas', bottom)}>
      <OwnerTabs.Screen name="OwnerDashboard" component={OwnerDashboardScreen} options={{ title: '홈' }} />
      <OwnerTabs.Screen name="OwnerTruck" component={TruckManagementScreen} options={{ title: '매장' }} />
      <OwnerTabs.Screen name="OwnerMenu" component={MenuManagementScreen} options={{ title: '메뉴' }} />
      <OwnerTabs.Screen name="OwnerAds" component={AdManagementScreen} options={{ title: '광고' }} />
    </OwnerTabs.Navigator>
  )
}

function ApprovedSchedule() { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <ScheduleManagementScreen /> : <OwnerAccessRequiredScreen /> }
function ApprovedAdCreator(props: ComponentProps<typeof BackendAdCreatorScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return !hasOwnerAccess ? <OwnerAccessRequiredScreen /> : ownerApiMode === 'backend' ? <BackendAdCreatorScreen {...props} /> : <AdCreatorScreen /> }
function ApprovedAdReview(props: ComponentProps<typeof AdReviewScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <AdReviewScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedAdGenerating(props: ComponentProps<typeof AdGeneratingScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <AdGeneratingScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendAdReview(props: ComponentProps<typeof BackendAdReviewScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendAdReviewScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendAdJob(props: ComponentProps<typeof BackendAdJobScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendAdJobScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendAdHistory(props: ComponentProps<typeof BackendAdHistoryScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendAdHistoryScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendStoreManagement(props: ComponentProps<typeof BackendStoreManagementScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendStoreManagementScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendMenuManagement(props: ComponentProps<typeof BackendMenuManagementScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendMenuManagementScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedBackendScheduleManagement(props: ComponentProps<typeof BackendScheduleManagementScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'backend' ? <BackendScheduleManagementScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedAdResult(props: ComponentProps<typeof AdResultScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <AdResultScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedAdDetail(props: ComponentProps<typeof AdDetailScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <AdDetailScreen {...props} /> : <OwnerAccessRequiredScreen /> }
function ApprovedOwnerProfile(props: ComponentProps<typeof OwnerProfileSettingsScreen>) { const { hasOwnerAccess, ownerApiMode } = useAppState(); return hasOwnerAccess && ownerApiMode === 'mock' ? <OwnerProfileSettingsScreen {...props} /> : <OwnerAccessRequiredScreen /> }

function OwnerApplicationStatusRoute(props: ComponentProps<typeof OwnerApplicationStatusScreen>) { const { ownerApiMode } = useAppState(); return ownerApiMode === 'backend' ? <OwnerAccessRequiredScreen /> : <OwnerApplicationStatusScreen {...props} /> }

function AdminDemoBlocked() {
  return <AppScreen eyebrow="ADMIN" title="관리자 접근"><StatusView tone="locked" title="관리자 권한이 없습니다" description="관리자 권한이 있는 계정으로 이용해 주세요." /></AppScreen>
}
function AdminDashboardRoute(props: ComponentProps<typeof AdminDashboardScreen>) { const { ownerApiMode } = useAppState(); return __DEV__ && ownerApiMode === 'mock' ? <AdminDashboardScreen {...props} /> : <AdminDemoBlocked /> }
function AdminApplicationsRoute(props: ComponentProps<typeof AdminApplicationsScreen>) { const { ownerApiMode } = useAppState(); return __DEV__ && ownerApiMode === 'mock' ? <AdminApplicationsScreen {...props} /> : <AdminDemoBlocked /> }
function AdminApplicationDetailRoute(props: ComponentProps<typeof AdminApplicationDetailScreen>) { const { ownerApiMode } = useAppState(); return __DEV__ && ownerApiMode === 'mock' ? <AdminApplicationDetailScreen {...props} /> : <AdminDemoBlocked /> }
function AdminAdReviewsRoute(props: ComponentProps<typeof AdminAdReviewsScreen>) { const { ownerApiMode } = useAppState(); return __DEV__ && ownerApiMode === 'mock' ? <AdminAdReviewsScreen {...props} /> : <AdminDemoBlocked /> }
function AdminAdReviewDetailRoute(props: ComponentProps<typeof AdminAdReviewDetailScreen>) { const { ownerApiMode } = useAppState(); return __DEV__ && ownerApiMode === 'mock' ? <AdminAdReviewDetailScreen {...props} /> : <AdminDemoBlocked /> }

const linking = {
  prefixes: [Linking.createURL('/'), 'quokkafoodtruck://'],
  config: { screens: { PublicLanding: 'share/truck/:truckId', TruckDetail: 'trucks/:truckId', OwnerAdDetail: 'ads/:adId', ...(isDevArchiveReviewEnabled() ? { OwnerArchiveReview: 'dev/owner/archive-review' } : {}), ...(isDevRc2ResultReviewEnabled() ? { OwnerRc2ResultReview: 'dev/owner/rc2-result-review' } : {}), ...(__DEV__ ? { TrukuGallery: 'dev/truku-gallery', TrukuHomeConcept: 'dev/truku-home-concept', ChristmasAssetGallery: 'dev/christmas-assets' } : {}) } },
}

const navigationTheme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: colors.background, card: colors.background, text: colors.brown, border: colors.line, primary: colors.orange },
}

export default function App() {
  return (
    <SafeAreaProvider style={{ flex: 1, minHeight: 0 }}>
      <AppStateProvider>
        <SeasonalThemeProvider>
        <NavigationContainer theme={navigationTheme} linking={linking}>
          <StatusBar style="dark" />
          <RootStack.Navigator screenOptions={{ header: (props) => <CompactStackHeader {...props} />, headerShadowVisible: false, headerStyle: { backgroundColor: colors.background }, headerTintColor: colors.brown, headerTitleStyle: { fontWeight: '900' }, contentStyle: { backgroundColor: colors.background } }}>
            <RootStack.Screen name="SessionBootstrap" component={SessionBootstrapScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="Splash" component={SplashScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="Onboarding" component={OnboardingScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="CustomerTabs" component={CustomerTabNavigator} options={{ headerShown: false }} />
            <RootStack.Screen name="CustomerSearch" component={CustomerSearchScreen} options={{ headerShown: false }} />
            {__DEV__ ? <RootStack.Screen name="PublicReadPreview" component={PublicReadPreviewScreen} options={{ title: '' }} /> : null}
            <RootStack.Screen name="TruckDetail" component={TruckDetailScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="CustomerInfo" component={CustomerInfoScreen} options={{ title: '' }} />
            <RootStack.Screen name="AccountSettings" component={AccountSettingsScreen} options={{ title: '' }} />
            <RootStack.Screen name="PublicLanding" component={PublicLandingScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerLogin" component={OwnerLoginScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="OwnerRegistration" component={OwnerRegistrationScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerApplicationStatus" component={OwnerApplicationStatusRoute} options={{ title: '' }} />
            <RootStack.Screen name="OwnerTabs" component={OwnerTabNavigator} options={{ headerShown: false }} />
            <RootStack.Screen name="OwnerSchedule" component={ApprovedSchedule} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdCreator" component={ApprovedAdCreator} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdReview" component={ApprovedAdReview} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdGenerating" component={ApprovedAdGenerating} options={{ title: '' }} />
            <RootStack.Screen name="BackendAdReview" component={ApprovedBackendAdReview} options={{ title: '' }} />
            <RootStack.Screen name="BackendAdJob" component={ApprovedBackendAdJob} options={{ title: '' }} />
            <RootStack.Screen name="BackendAdHistory" component={ApprovedBackendAdHistory} options={{ title: '' }} />
            <RootStack.Screen name="BackendStoreManagement" component={ApprovedBackendStoreManagement} options={{ title: '' }} />
            <RootStack.Screen name="BackendMenuManagement" component={ApprovedBackendMenuManagement} options={{ title: '' }} />
            <RootStack.Screen name="BackendScheduleManagement" component={ApprovedBackendScheduleManagement} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdResult" component={ApprovedAdResult} options={{ title: '' }} />
            {isDevArchiveReviewEnabled() ? <RootStack.Screen name="OwnerArchiveReview" component={OwnerArchiveReviewScreen} options={{ title: 'X-024 비게시 결과' }} /> : null}
            {isDevRc2ResultReviewEnabled() ? <RootStack.Screen name="OwnerRc2ResultReview" component={OwnerRc2ResultReviewScreen} options={{ title: 'RC2 결과 조회 (읽기 전용)' }} /> : null}
            <RootStack.Screen name="OwnerAdDetail" component={ApprovedAdDetail} options={{ title: '' }} />
            <RootStack.Screen name="OwnerProfileSettings" component={ApprovedOwnerProfile} options={{ title: '' }} />
            <RootStack.Screen name="UIStateGallery" component={UIStateGalleryScreen} options={{ title: '' }} />
            {__DEV__ ? <RootStack.Screen name="TrukuGallery" component={TrukuGalleryScreen} options={{ headerShown: false }} /> : null}
            {__DEV__ ? <RootStack.Screen name="TrukuHomeConcept" component={TrukuHomeConceptScreen} options={{ headerShown: false }} /> : null}
            {__DEV__ ? <RootStack.Screen name="ChristmasAssetGallery" component={ChristmasAssetGalleryScreen} options={{ headerShown: false }} /> : null}
            <RootStack.Screen name="AdminDashboard" component={AdminDashboardRoute} options={{ title: '' }} />
            <RootStack.Screen name="AdminApplications" component={AdminApplicationsRoute} options={{ title: '' }} />
            <RootStack.Screen name="AdminApplicationDetail" component={AdminApplicationDetailRoute} options={{ title: '' }} />
            <RootStack.Screen name="AdminAdReviews" component={AdminAdReviewsRoute} options={{ title: '' }} />
            <RootStack.Screen name="AdminAdReviewDetail" component={AdminAdReviewDetailRoute} options={{ title: '' }} />
          </RootStack.Navigator>
        </NavigationContainer>
        </SeasonalThemeProvider>
      </AppStateProvider>
    </SafeAreaProvider>
  )
}
