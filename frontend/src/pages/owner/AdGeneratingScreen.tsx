import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'
import { readOwnerApiMode } from '../../features/ownerApi/runtime'
import { StatusView } from '../../components/StatusView'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdGenerating'>
const stages = ['입력 정보 확인', '광고 문구 구성', '이미지 레이아웃 준비', '최종 확인']
const stagePoses = ['verify', 'announcement', 'camera', 'form-success'] as const
export function AdGeneratingScreen({ navigation, route }: Props) {
  const backendMode = readOwnerApiMode() === 'backend'
  const [stage, setStage] = useState(0)
  useEffect(() => {
    if (backendMode) return
    if (stage >= stages.length) { const done = setTimeout(() => navigation.replace('OwnerAdResult', { draft: route.params.draft }), 500); return () => clearTimeout(done) }
    const timer = setTimeout(() => setStage((current) => current + 1), 650)
    return () => clearTimeout(timer)
  }, [backendMode, navigation, route.params.draft, stage])
  if (backendMode) return <AppScreen eyebrow="AD JOB" title="광고 접수 준비"><StatusView tone="locked" title="광고 접수에 필요한 정보가 더 필요합니다" description="광고 접수는 아직 이용할 수 없습니다." /></AppScreen>
  return <AppScreen eyebrow="AD STUDIO" title="광고를 준비하고 있어요" subtitle="광고 초안을 미리 확인할 수 있도록 준비합니다.">
    <View style={styles.visual}><TrukuIllustration mood="cooking" christmasPose={stagePoses[Math.min(stage, stagePoses.length - 1)]} size={150} /><View style={styles.progress}><View style={[styles.progressFill, { width: `${Math.min(100, stage / stages.length * 100)}%` }]} /></View><Text accessibilityLiveRegion="polite" style={styles.percent}>{Math.min(100, Math.round(stage / stages.length * 100))}%</Text></View>
    <AppCard>{stages.map((item, index) => <View key={item} style={styles.stage}><Text style={[styles.dot, index < stage && styles.dotDone]}>{index < stage ? '✓' : index === stage ? '…' : '○'}</Text><Text style={[styles.stageText, index <= stage && styles.stageActive]}>{item}</Text></View>)}</AppCard>
    {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label="개발 모드: 생성 실패 화면 보기" onPress={() => navigation.replace('OwnerAdResult', { draft: route.params.draft, failed: true })} /> : null}
    <Text style={styles.notice}>광고 초안이 준비되면 미리보기로 이동합니다.</Text>
  </AppScreen>
}
const styles = StyleSheet.create({ visual: { alignItems: 'center', padding: spacing.xl, borderRadius: radius.lg, backgroundColor: colors.orangeSoft }, progress: { width: '100%', height: 9, marginTop: spacing.md, overflow: 'hidden', borderRadius: 9, backgroundColor: colors.white }, progressFill: { height: '100%', backgroundColor: colors.orange }, percent: { color: colors.brown, marginTop: spacing.sm, fontWeight: '900' }, stage: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.sm }, dot: { width: 24, color: colors.brownSoft, fontSize: 18, fontWeight: '900' }, dotDone: { color: colors.green }, stageText: { flex: 1, minWidth: 0, color: colors.brownSoft, fontSize: 13 }, stageActive: { color: colors.brown, fontWeight: '900' }, notice: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' } })
