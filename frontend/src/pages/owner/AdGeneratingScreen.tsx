import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdGenerating'>
const stages = ['입력 정보 확인', '광고 문구 구성', '이미지 레이아웃 준비', '검수 예시 적용']
export function AdGeneratingScreen({ navigation, route }: Props) {
  const [stage, setStage] = useState(0)
  useEffect(() => {
    if (stage >= stages.length) { const done = setTimeout(() => navigation.replace('OwnerAdResult', { draft: route.params.draft }), 500); return () => clearTimeout(done) }
    const timer = setTimeout(() => setStage((current) => current + 1), 650)
    return () => clearTimeout(timer)
  }, [navigation, route.params.draft, stage])
  return <AppScreen eyebrow="MOCK GENERATION" title="광고를 준비하고 있어요" subtitle="실제 AI 호출 없이 진행 상태와 결과 화면을 확인합니다.">
    <View style={styles.visual}><TrukuIllustration mood="delicious" size={150} /><View style={styles.progress}><View style={[styles.progressFill, { width: `${Math.min(100, stage / stages.length * 100)}%` }]} /></View><Text accessibilityLiveRegion="polite" style={styles.percent}>데모 단계 {Math.min(stages.length, stage + 1)}/{stages.length} · 실제 진행률 아님</Text></View>
    <AppCard>{stages.map((item, index) => <View key={item} style={styles.stage}><Text style={[styles.dot, index < stage && styles.dotDone]}>{index < stage ? '✓' : index === stage ? '…' : '○'}</Text><Text style={[styles.stageText, index <= stage && styles.stageActive]}>{item}</Text></View>)}</AppCard>
    {__DEV__ ? <AppButton variant="ghost" label="개발 모드: 생성 실패 화면 보기" onPress={() => navigation.replace('OwnerAdResult', { draft: route.params.draft, failed: true })} /> : null}
    <Text style={styles.notice}>앱을 닫아도 실제 생성 작업은 진행되지 않습니다.</Text>
  </AppScreen>
}
const styles = StyleSheet.create({ visual: { alignItems: 'center', padding: 24, borderRadius: 25, backgroundColor: '#FFE8C8', borderWidth: 1, borderColor: '#F4D6AD' }, progress: { width: '100%', height: 7, marginTop: 16, overflow: 'hidden', borderRadius: 7, backgroundColor: '#FFFFFF' }, progressFill: { height: '100%', backgroundColor: colors.orange }, percent: { color: '#65452E', marginTop: 12, fontSize: 11, fontWeight: '900' }, stage: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: '#F2E4D8' }, dot: { width: 24, color: colors.brownSoft, fontSize: 18, fontWeight: '900' }, dotDone: { color: colors.green }, stageText: { color: colors.brownSoft, fontSize: 13 }, stageActive: { color: colors.brown, fontWeight: '900' }, notice: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' } })
