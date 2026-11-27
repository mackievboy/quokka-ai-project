import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Image, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdReview'>
export function AdReviewScreen({ navigation, route }: Props) {
  const { draft } = route.params
  const rows = [['메뉴', draft.featuredName], ['가격', draft.price === null ? '가격 표시 안 함' : draft.price === 0 ? '무료' : `${draft.price.toLocaleString()}원`], ['설명', draft.description || '입력 안 함'], ['분위기', draft.tone], ['프로모션', draft.promotion || '입력 안 함']]
  return <AppScreen eyebrow="STEP 2 · REVIEW" title="광고 정보를 확인해 주세요" subtitle="생성 요청 전에 입력 내용을 마지막으로 확인합니다.">
    {draft.imageUri ? <Image source={{ uri: draft.imageUri }} style={styles.image} /> : <View style={styles.placeholder}><Text style={styles.emoji}>🐟</Text><Text style={styles.placeholderText}>사진 없이 진행하는 데모</Text></View>}
    <AppCard>{rows.map(([label, value]) => <View key={label} style={styles.row}><Text style={styles.label}>{label}</Text><Text style={styles.value}>{value}</Text></View>)}</AppCard>
    <AppCard style={styles.contract}><Text style={styles.contractTitle}>데이터 계약 주의</Text><Text style={styles.contractText}>화면 구조는 LLM 내부 초안의 today.featured와 연결할 수 있게 준비했지만, 모바일 앱이 LLM을 직접 호출하지 않으며 Backend 요청 형식으로 확정하지 않았습니다.</Text></AppCard>
    <View style={styles.actions}><AppButton style={styles.button} label="입력 수정" variant="ghost" onPress={() => navigation.goBack()} /><AppButton style={styles.button} label="데모 생성 요청" onPress={() => navigation.replace('OwnerAdGenerating', { draft })} /></View>
  </AppScreen>
}
const styles = StyleSheet.create({ image: { width: '100%', height: 240, borderRadius: radius.lg, resizeMode: 'cover' }, placeholder: { height: 220, alignItems: 'center', justifyContent: 'center', borderRadius: radius.lg, backgroundColor: colors.orangeSoft }, emoji: { fontSize: 78 }, placeholderText: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12 }, row: { flexDirection: 'row', gap: spacing.md, justifyContent: 'space-between', paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.line }, label: { color: colors.brownSoft, fontSize: 12 }, value: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' }, contract: { backgroundColor: colors.greenSoft }, contractTitle: { color: colors.brown, fontWeight: '900' }, contractText: { color: colors.brownSoft, marginTop: 6, fontSize: 11, lineHeight: 17 }, actions: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 } })
