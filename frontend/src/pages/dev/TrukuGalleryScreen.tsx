import { useState } from 'react'
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { trukuAssets, type TrukuVariant } from '../../assets/truku'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

const variantLabels: Record<TrukuVariant, string> = {
  standard: '일반형',
  christmas: '크리스마스형',
}

export function TrukuGalleryScreen() {
  const [variant, setVariant] = useState<TrukuVariant>('christmas')
  const collection = trukuAssets[variant]
  const seasonal = variant === 'christmas'

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          <View style={styles.devBadge}><Text style={styles.devBadgeText}>❄ WINTER ASSET LIBRARY · DEV</Text></View>
          <Text style={styles.title}>트쿠 캐릭터 갤러리</Text>
          <Text style={styles.description}>공식 마스코트의 비율·투명 배경·작은 액션 이미지 품질을 확인하는 개발 전용 화면입니다.</Text>
        </View>

        <View accessibilityRole="tablist" style={styles.segmented}>
          {(['standard', 'christmas'] as const).map((item) => {
            const selected = variant === item
            return (
              <Pressable
                accessibilityRole="tab"
                accessibilityState={{ selected }}
                key={item}
                onPress={() => setVariant(item)}
                style={[styles.segment, selected && styles.segmentSelected]}
              >
                <Text style={[styles.segmentText, selected && styles.segmentTextSelected]}>{variantLabels[item]}</Text>
              </Pressable>
            )
          })}
        </View>

        <View style={[styles.fullbodyCard, seasonal && styles.fullbodyCardSeasonal]}>
          <View style={styles.fullbodyCopy}>
            <Text style={styles.eyebrow}>{seasonal ? 'SEASONAL ASSET' : 'DEFAULT ASSET'}</Text>
            <Text style={styles.cardTitle}>{variantLabels[variant]} 기본 전신</Text>
            <Text style={styles.cardDescription}>{seasonal ? '12월 15일 발표용 크리스마스 UI 전반에 사용합니다.' : '일반 서비스에서 우선 사용하는 기본 캐릭터입니다.'}</Text>
          </View>
          <Image accessibilityLabel={`${variantLabels[variant]} 트쿠 기본 전신`} resizeMode="contain" source={collection.fullbody} style={styles.fullbodyImage} />
        </View>

        <View style={styles.sectionHeader}>
          <View>
            <Text style={styles.sectionTitle}>액션·감정 이미지</Text>
            <Text style={styles.sectionDescription}>원본 표시 크기를 고려해 확대하지 않았습니다.</Text>
          </View>
          <Text style={styles.count}>{collection.actions.length}개</Text>
        </View>

        <View style={styles.grid}>
          {collection.actions.map((asset) => (
            <View key={`${variant}-${asset.key}`} style={styles.actionCard}>
              <View style={styles.checkerSurface}>
                <Image accessibilityLabel={`${variantLabels[variant]} 트쿠 ${asset.label}`} resizeMode="contain" source={asset.source} style={styles.actionImage} />
              </View>
              <Text style={styles.actionLabel}>{asset.label}</Text>
              <Text style={styles.actionKey}>{asset.key}</Text>
            </View>
          ))}
        </View>

        <View style={styles.notice}>
          <Text style={styles.noticeTitle}>에셋 사용 경계</Text>
          <Text style={styles.noticeText}>발표 화면은 크리스마스형이 기본이며 일반형은 원본 비교 전용입니다. 작은 액션 이미지는 상태 안내용으로만 사용하고 큰 히어로 이미지로 확대하지 않습니다.</Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: premiumColors.canvas },
  content: { padding: premiumSpacing.lg, paddingBottom: premiumSpacing.xxl, gap: premiumSpacing.lg },
  header: { gap: premiumSpacing.sm },
  devBadge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.ink },
  devBadgeText: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 1.1 },
  title: { color: premiumColors.ink, fontSize: 28, fontWeight: '900', letterSpacing: -1 },
  description: { color: premiumColors.inkMuted, fontSize: 13, lineHeight: 20 },
  segmented: { flexDirection: 'row', padding: 4, borderRadius: 16, backgroundColor: '#EDE8DF' },
  segment: { flex: 1, minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 12 },
  segmentSelected: { backgroundColor: premiumColors.paper, shadowColor: premiumColors.ink, shadowOffset: { width: 0, height: 3 }, shadowOpacity: 0.08, shadowRadius: 8, elevation: 2 },
  segmentText: { color: premiumColors.inkMuted, fontSize: 13, fontWeight: '800' },
  segmentTextSelected: { color: premiumColors.accent },
  fullbodyCard: { minHeight: 290, overflow: 'hidden', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.card, backgroundColor: '#F5E3C5' },
  fullbodyCardSeasonal: { backgroundColor: '#EFE4DB' },
  fullbodyCopy: { zIndex: 1, maxWidth: 170, padding: premiumSpacing.lg, gap: premiumSpacing.sm },
  eyebrow: { color: premiumColors.accentDark, fontSize: 9, fontWeight: '900', letterSpacing: 1.2 },
  cardTitle: { color: premiumColors.ink, fontSize: 20, fontWeight: '900', letterSpacing: -0.6 },
  cardDescription: { color: premiumColors.inkMuted, fontSize: 12, lineHeight: 18 },
  fullbodyImage: { position: 'absolute', right: -8, bottom: 0, width: 220, height: 275 },
  sectionHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: premiumSpacing.md },
  sectionTitle: { color: premiumColors.ink, fontSize: 20, fontWeight: '900', letterSpacing: -0.5 },
  sectionDescription: { color: premiumColors.inkMuted, marginTop: 4, fontSize: 11 },
  count: { color: premiumColors.accent, fontSize: 12, fontWeight: '900' },
  grid: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', rowGap: premiumSpacing.sm },
  actionCard: { width: '23.5%', padding: premiumSpacing.xs, borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 13, backgroundColor: premiumColors.paper },
  checkerSurface: { height: 68, alignItems: 'center', justifyContent: 'center', borderRadius: 9, backgroundColor: '#F0ECE4' },
  actionImage: { width: 64, height: 64 },
  actionLabel: { color: premiumColors.ink, marginTop: premiumSpacing.xs, fontSize: 10, fontWeight: '900' },
  actionKey: { color: premiumColors.inkMuted, marginTop: 1, fontSize: 7, letterSpacing: 0.2 },
  notice: { padding: premiumSpacing.lg, borderRadius: 16, backgroundColor: premiumColors.sageSoft, gap: premiumSpacing.xs },
  noticeTitle: { color: premiumColors.sage, fontSize: 13, fontWeight: '900' },
  noticeText: { color: premiumColors.inkMuted, fontSize: 11, lineHeight: 17 },
})
