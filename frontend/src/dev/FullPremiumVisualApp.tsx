import { NavigationContainer } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { Pressable, ScrollView, Text, View } from 'react-native'
import { SafeAreaProvider } from 'react-native-safe-area-context'

import { AppStateProvider } from '../hooks/useAppState'
import { SeasonalThemeProvider } from '../features/seasonal/SeasonalTheme'
import { CustomerHomeScreen } from '../pages/customer/CustomerHomeScreen'
import { CustomerMapScreen } from '../pages/customer/CustomerMapScreen'
import { CustomerFavoritesScreen } from '../pages/customer/CustomerFavoritesScreen'
import { CustomerProfileScreen } from '../pages/customer/CustomerProfileScreen'
import { OwnerDashboardScreen } from '../pages/owner/OwnerDashboardScreen'
import { MenuManagementScreen } from '../pages/owner/MenuManagementScreen'
import { AdCreatorScreen } from '../pages/owner/AdCreatorScreen'
import { AdminDashboardScreen } from '../pages/admin/AdminDashboardScreen'
import { TrukuGalleryScreen } from '../pages/dev/TrukuGalleryScreen'

const Stack = createNativeStackNavigator()
const gallery = [
  { label: '캡처 홈', route: 'CustomerHome' },
  { label: '캡처 트쿠 갤러리', route: 'TrukuGallery' },
  { label: '캡처 지도', route: 'CustomerMap' },
  { label: '캡처 찜', route: 'CustomerFavorites' },
  { label: '캡처 프로필', route: 'CustomerProfile' },
  { label: '캡처 점주 대시보드', route: 'OwnerDashboard' },
  { label: '캡처 메뉴 관리', route: 'OwnerMenu' },
  { label: '캡처 광고 제작', route: 'OwnerAdCreator' },
  { label: '캡처 관리자 대시보드', route: 'AdminDashboard' },
] as const

// Separate visual-test-only entry point. No real application navigation,
 // backend, mock lifecycle, or production entry points are modified.
function CaptureMenu({ navigation }: { navigation: { navigate: (route: string) => void } }) {
  return <ScrollView style={{ flex: 1, backgroundColor: '#FFF8F1' }} contentContainerStyle={{ padding: 24, gap: 12 }}>
    <Text style={{ fontSize: 24, fontWeight: '900' }}>프리미엄 UI 화면 검수</Text>
    <Text style={{ marginBottom: 12 }}>격리된 Expo Web 실제 컴포넌트 화면 · 데모 데이터</Text>
    {gallery.map((item) => <Pressable accessibilityRole="button" key={item.route} onPress={() => navigation.navigate(item.route)} style={{ backgroundColor: '#FFE8D4', borderRadius: 16, padding: 16 }}>
      <Text style={{ color: '#35241B', fontWeight: '800' }}>{item.label}</Text>
    </Pressable>)}
  </ScrollView>
}

export default function FullPremiumVisualApp() {
  return <SafeAreaProvider><AppStateProvider><SeasonalThemeProvider><NavigationContainer>
    <Stack.Navigator initialRouteName="CaptureMenu" screenOptions={{ headerShown: false }}>
      <Stack.Screen name="CaptureMenu" component={CaptureMenu} />
      <Stack.Screen name="TrukuGallery" component={TrukuGalleryScreen} />
      <Stack.Screen name="CustomerHome" component={CustomerHomeScreen} />
      <Stack.Screen name="CustomerMap" component={CustomerMapScreen} />
      <Stack.Screen name="CustomerFavorites" component={CustomerFavoritesScreen} />
      <Stack.Screen name="CustomerProfile" component={CustomerProfileScreen} />
      <Stack.Screen name="OwnerDashboard" component={OwnerDashboardScreen} />
      <Stack.Screen name="OwnerMenu" component={MenuManagementScreen} />
      <Stack.Screen name="OwnerAdCreator" component={AdCreatorScreen} />
      <Stack.Screen name="AdminDashboard" component={AdminDashboardScreen as any} />
    </Stack.Navigator>
  </NavigationContainer></SeasonalThemeProvider></AppStateProvider></SafeAreaProvider>
}
