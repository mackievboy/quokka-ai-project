import { ChristmasTrim } from '../../components/ChristmasTrim'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { type ElementRef, useRef, useState } from 'react'
import { Dimensions, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { AppButton } from '../../components/AppButton'
import { TrukuIllustration, type TrukuMood } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>

export function OnboardingScreen({ navigation }: Props) {
  const { completeOnboarding } = useAppState()
  const scrollRef = useRef<ElementRef<typeof ScrollView>>(null)
  const [page, setPage] = useState(0)
  const width = Dimensions.get('window').width
  const slides = [
    { eyebrow: '내 주변 푸드트럭', title: '가까운 곳에,\n맛있는 푸드트럭!', description: '위치와 영업 상태를 확인하고 오늘 만날 수 있는 푸드트럭을 발견해요.', mood: 'location' as TrukuMood },
    { eyebrow: '메뉴와 일정', title: '메뉴와 가격을\n미리 둘러보세요', description: '방문 전에 판매 메뉴와 예정된 영업 일정을 확인할 수 있어요.', mood: 'delicious' as TrukuMood },
    { eyebrow: '점주를 위한 운영 도구', title: '매장 운영과 광고 제작을\n한 앱에서 관리하세요', description: '점주 승인을 받은 사용자는 메뉴·일정·AI 광고 데모를 이용할 수 있어요.', mood: 'excited' as TrukuMood },
  ]

  const finish = () => {
    completeOnboarding()
    navigation.replace('CustomerTabs')
  }

  const next = () => {
    if (page === slides.length - 1) {
      finish()
      return
    }
    const nextPage = page + 1
    scrollRef.current?.scrollTo({ x: width * nextPage, animated: true })
    setPage(nextPage)
  }

  return (
    <SafeAreaView style={styles.screen}>
      <View style={styles.skipRow}><Text style={styles.winterLabel}>❄ WINTER STREET · 2026</Text><Text style={styles.skip} onPress={finish}>건너뛰기</Text></View>
      <View style={styles.visual}><ChristmasTrim corner /><TrukuIllustration mood={slides[page]?.mood ?? 'hello'} size={280} /></View>
      <ScrollView ref={scrollRef} horizontal pagingEnabled showsHorizontalScrollIndicator={false} scrollEnabled onMomentumScrollEnd={(event) => setPage(Math.round(event.nativeEvent.contentOffset.x / width))} style={styles.slides}>
        {slides.map((slide) => <View key={slide.title} style={[styles.copy, { width: width - spacing.lg * 2 }]}><Text style={styles.eyebrow}>{slide.eyebrow}</Text><Text style={styles.title}>{slide.title}</Text><Text style={styles.description}>{slide.description}</Text></View>)}
      </ScrollView>
      <View style={styles.dots}>{slides.map((_, index) => <View key={index} style={index === page ? styles.dotActive : styles.dot} />)}</View>
      <AppButton label={page === slides.length - 1 ? '시작하기' : '다음'} onPress={next} />
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, padding: spacing.lg, backgroundColor: colors.background },
  skipRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  winterLabel: { color: '#B65A43', fontSize: 10, fontWeight: '900', letterSpacing: 0.5 },
  skip: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  visual: { flex: 1, minHeight: 280, alignItems: 'center', justifyContent: 'flex-end', marginVertical: spacing.lg, overflow: 'hidden', borderRadius: 28, borderWidth: 1, borderColor: '#F2D9BE', backgroundColor: '#FFEAD1' },
  slides: { flexGrow: 0 },
  copy: { gap: spacing.sm, paddingRight: spacing.xl },
  eyebrow: { color: colors.orange, fontSize: 12, fontWeight: '900' },
  title: { color: colors.brown, fontSize: 29, lineHeight: 38, fontWeight: '900', letterSpacing: -1.1 },
  description: { color: colors.brownSoft, fontSize: 14, lineHeight: 22 },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: 7, marginVertical: spacing.lg },
  dot: { width: 7, height: 7, borderRadius: 7, backgroundColor: colors.line },
  dotActive: { width: 20, height: 7, borderRadius: 7, backgroundColor: colors.orange },
})
