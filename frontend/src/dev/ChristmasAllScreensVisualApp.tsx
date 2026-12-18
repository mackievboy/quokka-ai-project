import AsyncStorage from '@react-native-async-storage/async-storage'
import { NavigationContainer } from '@react-navigation/native'
import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { useEffect, useState, type PropsWithChildren } from 'react'
import { ActivityIndicator, Pressable, ScrollView, Text, View } from 'react-native'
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
import { PublicReadPreviewScreen } from '../pages/customer/PublicReadPreviewScreen'
import { TruckDetailScreen } from '../pages/customer/TruckDetailScreen'
import { OnboardingScreen } from '../pages/customer/OnboardingScreen'
import { SplashScreen } from '../pages/customer/SplashScreen'
import { SessionBootstrapScreen } from '../pages/auth/SessionBootstrapScreen'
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
import { AdDetailScreen } from '../pages/owner/AdDetailScreen'
import { AdResultScreen } from '../pages/owner/AdResultScreen'
import { AdGeneratingScreen } from '../pages/owner/AdGeneratingScreen'
import { AdReviewScreen } from '../pages/owner/AdReviewScreen'
import { OwnerProfileSettingsScreen } from '../pages/owner/OwnerProfileSettingsScreen'
import { UIStateGalleryScreen } from '../pages/owner/UIStateGalleryScreen'
import { OwnerAccessRequiredScreen } from '../pages/owner/OwnerAccessRequiredScreen'
import { AdminDashboardScreen } from '../pages/admin/AdminDashboardScreen'
import { AdminApplicationDetailScreen } from '../pages/admin/AdminApplicationDetailScreen'
import { AdminApplicationsScreen } from '../pages/admin/AdminApplicationsScreen'
import { AdminAdReviewsScreen } from '../pages/admin/AdminAdReviewsScreen'
import { AdminAdReviewDetailScreen } from '../pages/admin/AdminAdReviewDetailScreen'
import { PublicLandingScreen } from '../pages/landing/PublicLandingScreen'
import { foodTrucks } from '../api/mockData'
import { TrukuIllustration } from '../components/TrukuIllustration'
import { TrukuHomeConceptScreen } from '../pages/dev/TrukuHomeConceptScreen'
import { TrukuGalleryScreen } from '../pages/dev/TrukuGalleryScreen'
import { ChristmasAssetGalleryScreen } from '../pages/dev/ChristmasAssetGalleryScreen'
import { MOCK_ACCOUNT_KEY } from '../features/auth/provider'
import { MOCK_BUSINESS_NAME, MOCK_BUSINESS_NUMBER, type OwnerApplicationState } from '../features/ownerApplication/model'
import { mockOwnerApplicationRepository } from '../features/ownerApplication/mockRepository'

const Stack = createNativeStackNavigator()
const captureAccount = {id:'mock-kakao-account-a',displayName:'카카오 테스트 사용자 A',provider:'kakao'} as const
const captureOwnerApplicationId = 'mock-owner-capture-needs-review'
const captureOwnerState: OwnerApplicationState = {
  version: 2,
  accountId: captureAccount.id,
  status: 'pending-review',
  application: {
    id: captureOwnerApplicationId,
    accountId: captureAccount.id,
    businessNumber: MOCK_BUSINESS_NUMBER,
    businessName: MOCK_BUSINESS_NAME,
    truckName: '행복 붕어빵 트럭',
    category: '분식',
    operatingArea: '서울숲·성수동 일대',
    description: '크리스마스 화면 검수용 가상 푸드트럭입니다.',
    submittedAt: '2026-12-09T00:00:00.000Z',
    updatedAt: '2026-12-09T00:00:00.000Z',
  },
  scenario: 'needs-review',
  approvalSource: null,
  rejectionReason: null,
  supplementReason: null,
  verificationReason: null,
  history: [
    {status:'business-verifying',at:'2026-12-09T00:00:00.000Z'},
    {status:'ownership-verifying',at:'2026-12-09T00:00:01.000Z'},
    {status:'needs-review',at:'2026-12-09T00:00:02.000Z',reason:'운영 권한을 자동으로 확인할 수 없는 Mock 예외입니다.'},
    {status:'pending-review',at:'2026-12-09T00:00:03.000Z',reason:'사용자가 예외 관리자 심사를 요청했습니다.'},
  ],
}
const exampleDraft = {featuredName:'붕어빵 (팥)',price:2000,description:'겉은 바삭하고 속은 따뜻한 팥붕어빵',imageUri:null,tone:'따뜻하고 맛있어 보이게',promotion:''}
const initialParamsByScreen: Record<string, object> = {
  CustomerInfo: {page:'guide'},
  CustomerInfoNotifications: {page:'notifications'},
  CustomerInfoNotificationSettings: {page:'notification-settings'},
  CustomerInfoSupport: {page:'support'},
  CustomerInfoAppInfo: {page:'app-info'},
  CustomerInfoPrivacy: {page:'privacy'},
  CustomerInfoTerms: {page:'terms'},
  TruckDetail: {truckId:foodTrucks[0]?.id ?? 'happy-bungeo'},
  PublicLanding: {truckId:foodTrucks[0]?.id ?? 'happy-bungeo'},
  PublicLandingInvalid: {invalid:true},
  OwnerAdReview: {draft:exampleDraft},
  OwnerAdGenerating: {draft:exampleDraft},
  OwnerAdResult: {draft:exampleDraft},
  OwnerAdResultFailed: {draft:exampleDraft,failed:true},
  OwnerAdDetail: {adId:'ad-demo-1'},
  AdminApplicationDetail: {applicationId:captureOwnerApplicationId},
  AdminAdReviewDetail: {reviewId:'admin-ad-review-1'},
}

function CaptureFixtureBootstrap({children}: PropsWithChildren) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState(false)

  useEffect(() => {
    const seed = async () => {
      try {
        await AsyncStorage.setItem(MOCK_ACCOUNT_KEY, JSON.stringify(captureAccount))
        await mockOwnerApplicationRepository.saveForAccount(captureAccount.id, captureOwnerState)
        setReady(true)
      } catch {
        setError(true)
      }
    }
    void seed()
  }, [])

  if (error) return <View style={{flex:1,alignItems:'center',justifyContent:'center',padding:24}}><Text>캡처용 Mock 상태를 준비하지 못했습니다.</Text></View>
  if (!ready) return <View style={{flex:1,alignItems:'center',justifyContent:'center'}}><ActivityIndicator color="#FF6B00" /></View>
  return children
}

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
  ['공유 랜딩 오류', 'PublicLandingInvalid', PublicLandingScreen],
  ['가이드·알림', 'CustomerInfoNotifications', CustomerInfoScreen],
  ['가이드·알림 설정', 'CustomerInfoNotificationSettings', CustomerInfoScreen],
  ['가이드·고객센터', 'CustomerInfoSupport', CustomerInfoScreen],
  ['가이드·앱 정보', 'CustomerInfoAppInfo', CustomerInfoScreen],
  ['가이드·개인정보', 'CustomerInfoPrivacy', CustomerInfoScreen],
  ['가이드·이용약관', 'CustomerInfoTerms', CustomerInfoScreen],
  ['상세 푸드트럭', 'TruckDetail', TruckDetailScreen],
  ['개발 공개 조회', 'PublicReadPreview', PublicReadPreviewScreen],
  ['초기 세션 로딩', 'SessionBootstrap', SessionBootstrapScreen],
  ['트쿠 원본 갤러리', 'TrukuGallery', TrukuGalleryScreen],
  ['크리스마스 에셋 갤러리', 'ChristmasAssetGallery', ChristmasAssetGalleryScreen],
  ['트쿠 홈 개념', 'TrukuHomeConcept', TrukuHomeConceptScreen],
  ['광고 검토', 'OwnerAdReview', AdReviewScreen],
  ['광고 생성 중', 'OwnerAdGenerating', AdGeneratingScreen],
  ['광고 생성 결과', 'OwnerAdResult', AdResultScreen],
  ['광고 생성 실패', 'OwnerAdResultFailed', AdResultScreen],
  ['광고 상세', 'OwnerAdDetail', AdDetailScreen],
  ['공통 상태 갤러리', 'UIStateGallery', UIStateGalleryScreen],
  ['관리자 신청 상세', 'AdminApplicationDetail', AdminApplicationDetailScreen],
  ['관리자 광고 상세', 'AdminAdReviewDetail', AdminAdReviewDetailScreen],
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

function PreviewState({route}: {route: {params?: {index?: number}}}) {
  const index = route.params?.index ?? 0
  const [,tone,title,description] = states[index] ?? states[0]!
  return <AppScreen eyebrow="WINTER SERVICE" title="트쿠의 안내"><StatusView tone={tone} title={title} description={description}/></AppScreen>
}

export default function ChristmasAllScreensVisualApp() {
  return <SafeAreaProvider><CaptureFixtureBootstrap><AppStateProvider><SeasonalThemeProvider><NavigationContainer>
    <Stack.Navigator initialRouteName="CaptureMenu" screenOptions={{headerShown:false}}>
      <Stack.Screen name="CaptureMenu" component={Menu as any}/>
      {pages.map(([,name,component]) => <Stack.Screen key={name} name={name} component={component as any} initialParams={initialParamsByScreen[name]}/>)}
      {states.map(([,],i) => <Stack.Screen key={i} name={'State'+i} component={PreviewState as any} initialParams={{index:i}}/>)}
  </Stack.Navigator>
  </NavigationContainer></SeasonalThemeProvider></AppStateProvider></CaptureFixtureBootstrap></SafeAreaProvider>
}
