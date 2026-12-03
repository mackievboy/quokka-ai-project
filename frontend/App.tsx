import { MaterialCommunityIcons } from '@expo/vector-icons'
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs'
import { DefaultTheme, NavigationContainer } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Linking from 'expo-linking'
import { SafeAreaProvider } from 'react-native-safe-area-context'

import { AppStateProvider, useAppState } from './src/hooks/useAppState'
import { isOwnerApproved } from './src/features/ownerApplication/model'
import type { CustomerTabParamList, OwnerTabParamList, RootStackParamList } from './src/navigation/types'
import { AdminApplicationsScreen } from './src/pages/admin/AdminApplicationsScreen'
import { AdminDashboardScreen } from './src/pages/admin/AdminDashboardScreen'
import { AdminApplicationDetailScreen } from './src/pages/admin/AdminApplicationDetailScreen'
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
import { MenuManagementScreen } from './src/pages/owner/MenuManagementScreen'
import { OwnerAccessRequiredScreen } from './src/pages/owner/OwnerAccessRequiredScreen'
import { OwnerDashboardScreen } from './src/pages/owner/OwnerDashboardScreen'
import { OwnerProfileSettingsScreen } from './src/pages/owner/OwnerProfileSettingsScreen'
import { ScheduleManagementScreen } from './src/pages/owner/ScheduleManagementScreen'
import { TruckManagementScreen } from './src/pages/owner/TruckManagementScreen'
import { UIStateGalleryScreen } from './src/pages/owner/UIStateGalleryScreen'
import { PublicLandingScreen } from './src/pages/landing/PublicLandingScreen'
import { colors } from './src/styles/theme'

const RootStack = createNativeStackNavigator<RootStackParamList>()
const CustomerTabs = createBottomTabNavigator<CustomerTabParamList>()
const OwnerTabs = createBottomTabNavigator<OwnerTabParamList>()

const ownerTabScreenOptions = ({ route }: { route: { name: string } }) => ({
  headerShown: false,
  tabBarActiveTintColor: colors.orange,
  tabBarInactiveTintColor: colors.brownSoft,
  tabBarStyle: { height: 68, paddingTop: 7, paddingBottom: 8, borderTopColor: colors.line, backgroundColor: colors.white },
  tabBarLabelStyle: { fontSize: 10, fontWeight: '800' as const },
  tabBarIcon: ({ color, size }: { color: string; size: number }) => {
    const icons: Record<string, keyof typeof MaterialCommunityIcons.glyphMap> = {
      CustomerHome: 'home-variant', CustomerMap: 'map-marker-radius', CustomerFavorites: 'heart', CustomerProfile: 'account',
      OwnerDashboard: 'home-variant', OwnerTruck: 'truck', OwnerMenu: 'food-outline', OwnerAds: 'bullhorn',
    }
    return <MaterialCommunityIcons name={icons[route.name] ?? 'circle'} size={size} color={color} />
  },
})

const customerTabScreenOptions = ({ route }: { route: { name: string } }) => ({
  headerShown: false,
  tabBarActiveTintColor: colors.brown,
  tabBarInactiveTintColor: colors.inkMuted,
  tabBarHideOnKeyboard: true,
  tabBarStyle: {
    height: 72,
    paddingTop: 8,
    paddingBottom: 9,
    borderTopWidth: 1,
    borderTopColor: colors.line,
    backgroundColor: colors.paper,
  },
  tabBarItemStyle: { minHeight: 52 },
  tabBarLabelStyle: { fontSize: 10, fontWeight: '700' as const, letterSpacing: -0.1 },
  tabBarIcon: ({ color, size, focused }: { color: string; size: number; focused: boolean }) => {
    const icons: Record<string, [keyof typeof MaterialCommunityIcons.glyphMap, keyof typeof MaterialCommunityIcons.glyphMap]> = {
      CustomerHome: ['home-outline', 'home'],
      CustomerMap: ['map-marker-outline', 'map-marker'],
      CustomerFavorites: ['heart-outline', 'heart'],
      CustomerProfile: ['account-outline', 'account'],
    }
    const pair = icons[route.name] ?? ['circle-outline', 'circle']
    return <MaterialCommunityIcons name={focused ? pair[1] : pair[0]} size={Math.min(size, 23)} color={color} />
  },
})

function CustomerTabNavigator() {
  return (
    <CustomerTabs.Navigator screenOptions={customerTabScreenOptions}>
      <CustomerTabs.Screen name="CustomerHome" component={CustomerHomeScreen} options={{ title: '홈' }} />
      <CustomerTabs.Screen name="CustomerMap" component={CustomerMapScreen} options={{ title: '지도' }} />
      <CustomerTabs.Screen name="CustomerFavorites" component={CustomerFavoritesScreen} options={{ title: '찜' }} />
      <CustomerTabs.Screen name="CustomerProfile" component={CustomerProfileScreen} options={{ title: '내 정보' }} />
    </CustomerTabs.Navigator>
  )
}

function OwnerTabNavigator() {
  const { ownerApplicationStatus } = useAppState()
  if (!isOwnerApproved(ownerApplicationStatus)) return <OwnerAccessRequiredScreen />
  return (
    <OwnerTabs.Navigator screenOptions={ownerTabScreenOptions}>
      <OwnerTabs.Screen name="OwnerDashboard" component={OwnerDashboardScreen} options={{ title: '홈' }} />
      <OwnerTabs.Screen name="OwnerTruck" component={TruckManagementScreen} options={{ title: '매장' }} />
      <OwnerTabs.Screen name="OwnerMenu" component={MenuManagementScreen} options={{ title: '메뉴' }} />
      <OwnerTabs.Screen name="OwnerAds" component={AdManagementScreen} options={{ title: '광고' }} />
    </OwnerTabs.Navigator>
  )
}

function ApprovedSchedule() { const { ownerApplicationStatus } = useAppState(); return isOwnerApproved(ownerApplicationStatus) ? <ScheduleManagementScreen /> : <OwnerAccessRequiredScreen /> }
function ApprovedAdCreator() { const { ownerApplicationStatus } = useAppState(); return isOwnerApproved(ownerApplicationStatus) ? <AdCreatorScreen /> : <OwnerAccessRequiredScreen /> }

const linking = {
  prefixes: [Linking.createURL('/'), 'quokkafoodtruck://'],
  config: { screens: { PublicLanding: 'share/truck/:truckId', TruckDetail: 'trucks/:truckId', OwnerAdDetail: 'ads/:adId' } },
}

const navigationTheme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: colors.background, card: colors.background, text: colors.brown, border: colors.line, primary: colors.orange },
}

export default function App() {
  return (
    <SafeAreaProvider>
      <AppStateProvider>
        <NavigationContainer theme={navigationTheme} linking={linking}>
          <StatusBar style="dark" />
          <RootStack.Navigator screenOptions={{ headerShadowVisible: false, headerStyle: { backgroundColor: colors.background }, headerTintColor: colors.brown, headerTitleStyle: { fontWeight: '900' }, contentStyle: { backgroundColor: colors.background } }}>
            <RootStack.Screen name="SessionBootstrap" component={SessionBootstrapScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="Splash" component={SplashScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="Onboarding" component={OnboardingScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="CustomerTabs" component={CustomerTabNavigator} options={{ headerShown: false }} />
            <RootStack.Screen name="CustomerSearch" component={CustomerSearchScreen} options={{ title: '' }} />
            {__DEV__ ? <RootStack.Screen name="PublicReadPreview" component={PublicReadPreviewScreen} options={{ title: '' }} /> : null}
            <RootStack.Screen name="TruckDetail" component={TruckDetailScreen} options={{ title: '' }} />
            <RootStack.Screen name="CustomerInfo" component={CustomerInfoScreen} options={{ title: '' }} />
            <RootStack.Screen name="AccountSettings" component={AccountSettingsScreen} options={{ title: '' }} />
            <RootStack.Screen name="PublicLanding" component={PublicLandingScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerLogin" component={OwnerLoginScreen} options={{ headerShown: false }} />
            <RootStack.Screen name="OwnerRegistration" component={OwnerRegistrationScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerApplicationStatus" component={OwnerApplicationStatusScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerTabs" component={OwnerTabNavigator} options={{ headerShown: false }} />
            <RootStack.Screen name="OwnerSchedule" component={ApprovedSchedule} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdCreator" component={ApprovedAdCreator} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdReview" component={AdReviewScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdGenerating" component={AdGeneratingScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdResult" component={AdResultScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerAdDetail" component={AdDetailScreen} options={{ title: '' }} />
            <RootStack.Screen name="OwnerProfileSettings" component={OwnerProfileSettingsScreen} options={{ title: '' }} />
            <RootStack.Screen name="UIStateGallery" component={UIStateGalleryScreen} options={{ title: '' }} />
            <RootStack.Screen name="AdminDashboard" component={AdminDashboardScreen} options={{ title: '' }} />
            <RootStack.Screen name="AdminApplications" component={AdminApplicationsScreen} options={{ title: '' }} />
            <RootStack.Screen name="AdminApplicationDetail" component={AdminApplicationDetailScreen} options={{ title: '' }} />
          </RootStack.Navigator>
        </NavigationContainer>
      </AppStateProvider>
    </SafeAreaProvider>
  )
}
