import { NavigationContainer } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { SafeAreaProvider } from 'react-native-safe-area-context'
import { AppStateProvider } from '../hooks/useAppState'
import type { RootStackParamList } from '../navigation/types'
import { CustomerHomeScreen } from '../pages/customer/CustomerHomeScreen'
import { CustomerMapScreen } from '../pages/customer/CustomerMapScreen'
import { CustomerFavoritesScreen } from '../pages/customer/CustomerFavoritesScreen'
import { CustomerProfileScreen } from '../pages/customer/CustomerProfileScreen'
import { CustomerSearchScreen } from '../pages/customer/CustomerSearchScreen'
import { CustomerInfoScreen } from '../pages/customer/CustomerInfoScreen'
import { TruckDetailScreen } from '../pages/customer/TruckDetailScreen'
import { OnboardingScreen } from '../pages/customer/OnboardingScreen'
import { OwnerDashboardScreen } from '../pages/owner/OwnerDashboardScreen'
import { TruckManagementScreen } from '../pages/owner/TruckManagementScreen'
import { MenuManagementScreen } from '../pages/owner/MenuManagementScreen'
import { AdManagementScreen } from '../pages/owner/AdManagementScreen'
import { ScheduleManagementScreen } from '../pages/owner/ScheduleManagementScreen'
import { AdCreatorScreen } from '../pages/owner/AdCreatorScreen'
import { OwnerProfileSettingsScreen } from '../pages/owner/OwnerProfileSettingsScreen'
import { OwnerLoginScreen } from '../pages/auth/OwnerLoginScreen'
import { OwnerRegistrationScreen } from '../pages/auth/OwnerRegistrationScreen'
import { AdminDashboardScreen } from '../pages/admin/AdminDashboardScreen'
import { AdminApplicationsScreen } from '../pages/admin/AdminApplicationsScreen'
import { AdminAdReviewsScreen } from '../pages/admin/AdminAdReviewsScreen'
import { PublicLandingScreen } from '../pages/landing/PublicLandingScreen'

// Validation-only dynamic entry. The production App.tsx is unchanged.
const mode = (globalThis as unknown as {location?:{search?:string}}).location?.search?.match(/(?:\?|&)screen=([a-z-]+)/)?.[1] ?? 'home'

function CustomerTabsView() {
  if (mode === 'favorites') return <CustomerFavoritesScreen />
  if (mode === 'profile') return <CustomerProfileScreen />
  if (mode === 'map') return <CustomerMapScreen />
  return <CustomerHomeScreen />
}
function OwnerTabsView() {
  if (mode === 'owner-menu') return <MenuManagementScreen />
  if (mode === 'owner-truck') return <TruckManagementScreen />
  if (mode === 'owner-ads') return <AdManagementScreen />
  return <OwnerDashboardScreen />
}
const initial: keyof RootStackParamList = mode === 'search' ? 'CustomerSearch'
  : mode === 'detail' ? 'TruckDetail'
  : mode === 'customer-info' ? 'CustomerInfo'
  : mode === 'owner-schedule' ? 'OwnerSchedule'
  : mode === 'owner-ad-creator' ? 'OwnerAdCreator'
  : mode === 'owner-profile' ? 'OwnerProfileSettings'
  : mode === 'owner-login' ? 'OwnerLogin'
  : mode === 'owner-register' ? 'OwnerRegistration'
  : mode === 'admin-dashboard' ? 'AdminDashboard'
  : mode === 'admin-applications' ? 'AdminApplications'
  : mode === 'admin-ad-reviews' ? 'AdminAdReviews'
  : mode === 'landing' ? 'PublicLanding'
  : mode === 'onboarding' ? 'Onboarding'
  : mode.startsWith('owner-') ? 'OwnerTabs'
  : 'CustomerTabs'

const Stack = createNativeStackNavigator<RootStackParamList>()
export default function FullPremiumVisualApp() {
  return <SafeAreaProvider><AppStateProvider><NavigationContainer>
    <Stack.Navigator initialRouteName={initial} screenOptions={{headerShown:false}}>
      <Stack.Screen name="CustomerTabs" component={CustomerTabsView} />
      <Stack.Screen name="CustomerSearch" component={CustomerSearchScreen} />
      <Stack.Screen name="TruckDetail" initialParams={{truckId:'happy-bungeo'}} component={TruckDetailScreen} />
      <Stack.Screen name="CustomerInfo" initialParams={{page:'guide'}} component={CustomerInfoScreen} />
      <Stack.Screen name="OwnerTabs" component={OwnerTabsView} />
      <Stack.Screen name="OwnerSchedule" component={ScheduleManagementScreen} />
      <Stack.Screen name="OwnerAdCreator" component={AdCreatorScreen} />
      <Stack.Screen name="OwnerProfileSettings" component={OwnerProfileSettingsScreen} />
      <Stack.Screen name="OwnerLogin" component={OwnerLoginScreen} />
      <Stack.Screen name="OwnerRegistration" component={OwnerRegistrationScreen} />
      <Stack.Screen name="AdminDashboard" component={AdminDashboardScreen} />
      <Stack.Screen name="AdminApplications" component={AdminApplicationsScreen} />
      <Stack.Screen name="AdminAdReviews" component={AdminAdReviewsScreen} />
      <Stack.Screen name="PublicLanding" initialParams={{truckId:'happy-bungeo'}} component={PublicLandingScreen} />
      <Stack.Screen name="Onboarding" component={OnboardingScreen} />
    </Stack.Navigator>
  </NavigationContainer></AppStateProvider></SafeAreaProvider>
}
