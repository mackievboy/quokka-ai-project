import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { useState } from 'react'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { AppButton } from '../../components/AppButton'
import { StatusView } from '../../components/StatusView'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { canAdminProcess } from '../../features/ownerApplication/model'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminDashboard'>

export function AdminDashboardScreen({ navigation }: Props) {
  const winter = useSeasonalTheme().season === 'christmas'
  const [allowed, setAllowed] = useState(true)
  const { adminApplicationStates, adminAdReviews } = useAppState()
  const pendingCount = adminApplicationStates.filter((state) => canAdminProcess(state.status)).length
  const approvedCount = adminApplicationStates.filter((state) => state.status === 'approved' && state.approvalSource === 'administrator').length
  const pendingAdCount = adminAdReviews.filter((item) => item.status === 'pending').length
  if (!allowed) return <AppScreen eyebrow="ADMIN" title="관리자 접근"><StatusView tone="locked" title="관리자 권한이 없습니다" description="UI 상태만으로 관리자 권한을 신뢰하지 않습니다. 실제 서비스에서는 Backend 역할 검사가 필요합니다." actionLabel="이전 상태로 돌아가기" onAction={() => setAllowed(true)} /></AppScreen>
  return (
    <AppScreen eyebrow="TRUCKSEKWON · ADMIN" title="운영 대시보드" subtitle="서비스 현황을 한눈에 확인하고 필요한 심사 업무로 이동합니다.">
      <View style={[styles.hero, winter && styles.winterHero]}><ChristmasBackdrop scene="adminCabin" shade={0.63} /><ChristmasHeroTrim />
        <View style={styles.heroCopy}>
          <Text style={[styles.heroEyebrow, winter && styles.winterEyebrow]}>A BETTER FOOD TRUCK CITY</Text>
          <Text style={[styles.heroTitle, winter && styles.winterTitle]}>믿을 수 있는 운영,{'\n'}즐거운 거리의 맛.</Text>
          <Text style={[styles.heroSub, winter && styles.winterSub]}>오늘의 신청과 광고를 확인해요.</Text>
        </View>
        <TrukuIllustration mood="fullbody" christmasPose="admin" size={135} style={styles.heroTruku} />
      </View>
      <View style={styles.metricHeading}><Text style={styles.metricHeadingText}>오늘의 운영 현황</Text></View>
      <View style={styles.metrics}><AppCard style={styles.metric}><Text style={styles.label}>예외 확인 대기</Text><Text style={styles.value}>{pendingCount}</Text></AppCard><AppCard style={styles.metric}><Text style={styles.label}>광고 심사 대기</Text><Text style={styles.value}>{pendingAdCount}</Text></AppCard><AppCard style={styles.metric}><Text style={styles.label}>관리자 승인</Text><Text style={styles.value}>{approvedCount}</Text></AppCard></View>
      <Pressable accessibilityRole="button" accessibilityLabel="예외 신청 목록 열기" onPress={() => navigation.navigate('AdminApplications')}><AppCard style={styles.row}><View style={styles.icon}><MaterialCommunityIcons name="clipboard-account-outline" size={27} color={colors.orange} /></View><View style={styles.copy}><Text style={styles.title}>예외 신청 목록</Text><Text style={styles.text}>자동 승인 불가·추가 확인·보완 요청 건만 검토합니다.</Text></View><MaterialCommunityIcons name="chevron-right" size={23} color={colors.brownSoft} /></AppCard></Pressable>
      <Pressable accessibilityRole="button" accessibilityLabel="광고 심사 목록 열기" onPress={() => navigation.navigate('AdminAdReviews')}><AppCard style={styles.row}><View style={styles.icon}><MaterialCommunityIcons name="advertisements" size={27} color={colors.orange} /></View><View style={styles.copy}><Text style={styles.title}>광고 심사</Text><Text style={styles.text}>광고 미리보기와 승인·반려·심사 이력을 확인합니다.</Text></View><MaterialCommunityIcons name="chevron-right" size={23} color={colors.brownSoft} /></AppCard></Pressable>
      <AppCard style={styles.notice}><Text style={styles.noticeTitle}>관리자 보안 안내</Text><Text style={styles.noticeText}>실서비스에서는 관리자 역할 확인, 감사 로그, 재인증과 최소 권한 정책이 필요합니다.</Text></AppCard>
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label="개발 모드: 권한 없음 화면" onPress={() => setAllowed(false)} /> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  winterHero: { backgroundColor: '#1F4D3A', borderColor: '#D4AD69', borderWidth: 1, minHeight: 180 },
  winterTitle: { color: '#FFFDF8' },
  winterSub: { color: '#F4E9D6' },
  winterEyebrow: { color: '#F3D49A' },
  hero: { position:'relative',minHeight:181,overflow:'hidden',borderRadius:24,backgroundColor:'#F4E6D3' },
  heroCopy: { paddingTop:24,paddingLeft:20,paddingBottom:22,zIndex:2 },
  heroEyebrow: { color:'#B85B21',fontSize:8,fontWeight:'900',letterSpacing:1.1 },
  heroTitle: { color:'#35241B',marginTop:10,fontSize:21,lineHeight:27,fontWeight:'900',letterSpacing:-0.8 },
  heroSub: { color:'#735944',marginTop:10,fontSize:11,fontWeight:'700' },
  heroTruku: {position:'absolute',right:-4,bottom:-8},
  metricHeading: {flexDirection:'row',alignItems:'center',justifyContent:'space-between'},
  metricHeadingText: {color:'#35241B',fontSize:18,fontWeight:'900',letterSpacing:-0.5},
  metricHeadingBadge: {color:'#B56429',fontSize:9,fontWeight:'900',letterSpacing:1.3},

  metrics: { flexDirection: 'row', gap: spacing.md },
  metric: { flex:1,backgroundColor:'#FFF6EB',borderWidth:1,borderColor:'#F5DCC1',borderRadius:20 },
  label: { color:'#725943',fontSize:11,fontWeight:'800' },
  value: { color:'#EF6B13',marginTop:spacing.sm,fontSize:34,fontWeight:'900' },
  row: { flexDirection:'row',alignItems:'center',gap:spacing.md,borderRadius:20,backgroundColor:'#FFFFFF',borderWidth:1,borderColor:'#F0DFCF',minHeight:98 },
  icon: { width:50,height:50,alignItems:'center',justifyContent:'center',borderRadius:17,backgroundColor:'#FFF0DF' },
  copy: { flex: 1 },
  title: { color:'#35241B',fontWeight:'900',fontSize:15 },
  text: { color:'#725943',marginTop:5,fontSize:11,lineHeight:17 },
  notice: { backgroundColor:'#EAF3E7',borderRadius:18 },
  noticeTitle: { color: colors.brown, fontWeight: '900' },
  noticeText: { color: colors.brownSoft, marginTop: 6, fontSize: 12, lineHeight: 19 },
})
