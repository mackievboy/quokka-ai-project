import { NavigationContainer } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { Pressable, ScrollView, Text } from 'react-native'
import { SafeAreaProvider } from 'react-native-safe-area-context'
import { AppStateProvider } from '../hooks/useAppState'
import { SeasonalThemeProvider } from '../features/seasonal/SeasonalTheme'
import { StatusView } from '../components/StatusView'
import { AppScreen } from '../components/AppScreen'
import { CustomerHomeScreen } from '../pages/customer/CustomerHomeScreen'
import { CustomerMapScreen } from '../pages/customer/CustomerMapScreen'
import { CustomerSearchScreen } from '../pages/customer/CustomerSearchScreen'
import { CustomerFavoritesScreen } from '../pages/customer/CustomerFavoritesScreen'
import { CustomerProfileScreen } from '../pages/customer/CustomerProfileScreen'
import { CustomerInfoScreen } from '../pages/customer/CustomerInfoScreen'
import { OnboardingScreen } from '../pages/customer/OnboardingScreen'
import { SplashScreen } from '../pages/customer/SplashScreen'
import { OwnerLoginScreen } from '../pages/auth/OwnerLoginScreen'
import { OwnerRegistrationScreen } from '../pages/auth/OwnerRegistrationScreen'
import { OwnerApplicationStatusScreen } from '../pages/auth/OwnerApplicationStatusScreen'
import { AccountSettingsScreen } from '../pages/auth/AccountSettingsScreen'
import { OwnerDashboardScreen } from '../pages/owner/OwnerDashboardScreen'
import { TruckManagementScreen } from '../pages/owner/TruckManagementScreen'
import { MenuManagementScreen } from '../pages/owner/MenuManagementScreen'
import { ScheduleManagementScreen } from '../pages/owner/ScheduleManagementScreen'
import { AdManagementScreen } from '../pages/owner/AdManagementScreen'
import { AdCreatorScreen } from '../pages/owner/AdCreatorScreen'
import { OwnerProfileSettingsScreen } from '../pages/owner/OwnerProfileSettingsScreen'
import { OwnerAccessRequiredScreen } from '../pages/owner/OwnerAccessRequiredScreen'
import { AdminDashboardScreen } from '../pages/admin/AdminDashboardScreen'
import { AdminApplicationsScreen } from '../pages/admin/AdminApplicationsScreen'
import { AdminAdReviewsScreen } from '../pages/admin/AdminAdReviewsScreen'
import { PublicLandingScreen } from '../pages/landing/PublicLandingScreen'
import { TrukuIllustration } from '../components/TrukuIllustration'

const Stack = createNativeStackNavigator()
const pages = [
  ['고객 홈', 'CustomerHome', CustomerHomeScreen],
  ['고객 지도', 'CustomerMap', CustomerMapScreen],
  ['고객 검색', 'CustomerSearch', CustomerSearchScreen],
  ['고객 찜', 'CustomerFavorites', CustomerFavoritesScreen],
  ['고객 프로필', 'CustomerProfile', CustomerProfileScreen],
  ['고객 정보', 'CustomerInfo', CustomerInfoScreen],
  ['온보딩', 'Onboarding', OnboardingScreen],
  ['시작 화면', 'Splash', SplashScreen],
  ['사업자 로그인', 'OwnerLogin', OwnerLoginScreen],
  ['사업자 등록', 'OwnerRegistration', OwnerRegistrationScreen],
  ['사업자 신청 상태', 'OwnerApplicationStatus', OwnerApplicationStatusScreen],
  ['계정 설정', 'AccountSettings', AccountSettingsScreen],
  ['사업자 대시보드', 'OwnerDashboard', OwnerDashboardScreen],
  ['사업자 매장', 'OwnerTruck', TruckManagementScreen],
  ['사업자 메뉴', 'OwnerMenu', MenuManagementScreen],
  ['사업자 일정', 'OwnerSchedule', ScheduleManagementScreen],
  ['사업자 광고 관리', 'OwnerAds', AdManagementScreen],
  ['사업자 광고 제작', 'OwnerAdCreator', AdCreatorScreen],
  ['사업자 프로필', 'OwnerProfile', OwnerProfileSettingsScreen],
  ['사업자 권한 없음', 'OwnerAccessRequired', OwnerAccessRequiredScreen],
  ['관리자 대시보드', 'AdminDashboard', AdminDashboardScreen],
  ['관리자 신청 목록', 'AdminApplications', AdminApplicationsScreen],
  ['관리자 광고 심사', 'AdminAdReviews', AdminAdReviewsScreen],
  ['공유 랜딩', 'PublicLanding', PublicLandingScreen],
] as const

const states = [
  ['로딩 중', 'loading', '요청을 처리하고 있어요', '잠시 후 결과가 표시됩니다.'],
  ['검색 결과 없음', 'empty', '검색 결과가 없어요', '다른 검색어로 다시 찾아보세요.'],
  ['네트워크 오류', 'error', '네트워크에 연결할 수 없어요', '연결을 확인하고 다시 시도해 주세요.'],
  ['시간 초과', 'error', '요청 시간이 초과됐어요', '잠시 후 다시 시도해 주세요.'],
  ['서버 오류', 'error', '서버 연결에 실패했어요', '일시적인 문제입니다. 다시 시도해 주세요.'],
  ['서비스 점검', 'error', '서비스를 이용할 수 없어요', '잠시 후 다시 이용해 주세요.'],
  ['페이지 없음', 'error', '페이지를 찾을 수 없어요', '주소를 확인해 주세요.'],
  ['접근 권한 없음', 'locked', '접근 권한이 없어요', '승인된 계정으로 이용해 주세요.'],
  ['저장 완료', 'success', '저장했어요', '변경 내용이 적용되었습니다.'],
  ['저장 실패', 'error', '저장하지 못했어요', '입력 내용을 유지했습니다. 다시 시도해 주세요.'],
] as const

function Menu({navigation}: {navigation: {navigate: (name: string) => void}}) {
  return <ScrollView contentContainerStyle={{padding: 24, gap: 8, backgroundColor: '#FFF8F1'}}>
    <Text style={{fontSize: 23, fontWeight: '900', color: '#45291E'}}>크리스마스 전체 화면 검수</Text>
    <Text style={{fontSize: 12, marginBottom: 8}}>실제 Expo Web 컴포넌트 · 데모/개발용 화면</Text>
    {pages.map(([label,name]) => <Pressable key={name} accessibilityRole="button" onPress={() => navigation.navigate(name)} style={{backgroundColor:'#FFEAD8',padding:12,borderRadius:12}}><Text style={{fontWeight:'800'}}>캡처 {label}</Text></Pressable>)}
    {states.map(([label], i) => <Pressable key={label} accessibilityRole="button" onPress={() => navigation.navigate('State'+i)} style={{backgroundColor:'#FFF2E7',padding:12,borderRadius:12}}><Text style={{fontWeight:'800'}}>캡처 {label}</Text></Pressable>)}
  </ScrollView>
}

function PreviewState({index}: {index:number}) {
  const [,tone,title,description] = states[index] ?? states[0]!
  return <AppScreen eyebrow="WINTER SERVICE" title="트쿠의 안내"><StatusView tone={tone} title={title} description={description}/></AppScreen>
}

export default function ChristmasAllScreensVisualApp() {
  return <SafeAreaProvider><AppStateProvider><SeasonalThemeProvider><NavigationContainer>
    <Stack.Navigator initialRouteName="CaptureMenu" screenOptions={{headerShown:false}}>
      <Stack.Screen name="CaptureMenu" component={Menu as any}/>
      {pages.map(([,name,component]) => <Stack.Screen key={name} name={name} component={component as any}/>)}
      {states.map(([,],i) => <Stack.Screen key={i} name={'State'+i} component={()=><PreviewState index={i}/>}/>)}
    </Stack.Navigator>
  </NavigationContainer></SeasonalThemeProvider></AppStateProvider></SafeAreaProvider>
}
