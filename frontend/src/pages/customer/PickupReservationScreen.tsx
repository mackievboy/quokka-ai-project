import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { createFixturePickupReservationRequester, PickupReservationError, type PickupReservationScenario, type PickupReservationPreviewResult } from '../../api/pickupReservation'
import { foodTrucks } from '../../api/mockData'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { StatusView } from '../../components/StatusView'
import { createPickupReservationCoordinator, validatePickupReservation } from '../../features/pickupReservation/model'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'PickupReservation'>
type SubmitState = 'idle' | 'submitting' | 'success' | 'unavailable' | 'error'

const dates = ['2026-12-04', '2026-12-05', '2026-12-06']
const times = ['11:30', '12:00', '12:30', '13:00']

export function PickupReservationScreen({ navigation, route }: Props) {
  const truck = foodTrucks.find((item) => item.id === route.params.truckId)
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [quantities, setQuantities] = useState<Record<string, number>>({})
  const [attempted, setAttempted] = useState(false)
  const [submitState, setSubmitState] = useState<SubmitState>('idle')
  const [scenario, setScenario] = useState<PickupReservationScenario>('success')
  const [result, setResult] = useState<PickupReservationPreviewResult | null>(null)
  const coordinatorRef = useRef(createPickupReservationCoordinator())
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => {
    abortRef.current?.abort()
    coordinatorRef.current.invalidate()
  }, [])

  useEffect(() => {
    abortRef.current?.abort()
    coordinatorRef.current.invalidate(route.params.truckId)
    setDate('')
    setTime('')
    setQuantities({})
    setAttempted(false)
    setSubmitState('idle')
    setResult(null)
  }, [route.params.truckId])

  if (!truck) return <AppScreen title="픽업 예약"><StatusView tone="error" title="예약할 푸드트럭을 찾을 수 없어요" description="잘못된 링크이거나 현재 공개되지 않은 매장입니다." actionLabel="푸드트럭 검색" onAction={() => navigation.replace('CustomerSearch')} /></AppScreen>

  const selections = truck.menus.map((menu) => ({ menuId: menu.id, quantity: quantities[menu.id] ?? 0 }))
  const draft = { truckId: truck.id, date, time, selections }
  const issues = validatePickupReservation(draft)
  const issueFor = (field: 'date' | 'time' | 'selections') => attempted ? issues.find((issue) => issue.field === field)?.message : undefined
  const total = truck.menus.reduce((sum, menu) => sum + menu.price * (quantities[menu.id] ?? 0), 0)

  const changeQuantity = (menuId: string, delta: number) => {
    setQuantities((current) => ({ ...current, [menuId]: Math.max(0, Math.min(20, (current[menuId] ?? 0) + delta)) }))
    setSubmitState('idle')
  }

  const submit = async () => {
    setAttempted(true)
    if (issues.length) return
    const run = coordinatorRef.current.begin(truck.id)
    if (!run) return
    const controller = new AbortController()
    abortRef.current?.abort()
    abortRef.current = controller
    setSubmitState('submitting')
    setResult(null)
    try {
      const nextResult = await createFixturePickupReservationRequester(scenario)(draft, controller.signal)
      if (!coordinatorRef.current.accepts(run)) return
      setResult(nextResult)
      setSubmitState('success')
    } catch (error) {
      if (!coordinatorRef.current.accepts(run) || (error instanceof PickupReservationError && error.kind === 'cancelled')) return
      setSubmitState(error instanceof PickupReservationError && error.kind === 'unavailable' ? 'unavailable' : 'error')
    } finally {
      coordinatorRef.current.finish(run)
      if (abortRef.current === controller) abortRef.current = null
    }
  }

  if (submitState === 'success' && result) return <AppScreen eyebrow="PICKUP REQUEST · DEMO" title="예약 내용을 확인했어요"><StatusView tone="success" title="데모 요청이 완료되었습니다" description="실제 예약은 전송되지 않았습니다. Backend 예약·재고 계약이 확정되면 이 결과 화면을 연결합니다." actionLabel="매장 상세로" onAction={() => navigation.replace('TruckDetail', { truckId: truck.id })} secondaryActionLabel="다시 입력" onSecondaryAction={() => { setSubmitState('idle'); setResult(null) }} /><AppCard><Text style={styles.summaryTitle}>{truck.name}</Text><Text style={styles.summaryText}>{date} · {time}</Text><Text style={styles.summaryText}>예상 합계 {total.toLocaleString()}원</Text><Text style={styles.demoReference}>개발 참조값 · {result.demoReference}</Text></AppCard></AppScreen>

  return <AppScreen eyebrow="PICKUP RESERVATION · FIXTURE" title="픽업 예약 내용 확인" subtitle="화면과 중복 요청 방지만 구현된 데모입니다. 날짜·재고·예약 가능 여부는 실제로 확정되지 않습니다.">
    <AppCard style={styles.truck}><View style={styles.truckIcon}><MaterialCommunityIcons name="truck" size={28} color={colors.orange} /></View><View style={styles.flex}><Text style={styles.truckName}>{truck.name}</Text><Text style={styles.truckMeta}>{truck.area} · Mock 매장 정보</Text></View></AppCard>
    <View><Text style={styles.section}>1. 픽업 날짜</Text><View style={styles.chips}>{dates.map((item) => <Chip key={item} label={item.slice(5).replace('-', '/')} selected={date === item} onPress={() => { setDate(item); setSubmitState('idle') }} />)}</View>{issueFor('date') ? <Text style={styles.error}>{issueFor('date')}</Text> : null}</View>
    <View><Text style={styles.section}>2. 픽업 시간</Text><View style={styles.chips}>{times.map((item) => <Chip key={item} label={item} selected={time === item} onPress={() => { setTime(item); setSubmitState('idle') }} />)}</View>{issueFor('time') ? <Text style={styles.error}>{issueFor('time')}</Text> : null}</View>
    <View><Text style={styles.section}>3. 메뉴와 수량</Text><View style={styles.menuList}>{truck.menus.map((menu) => <AppCard key={menu.id} style={styles.menu}><Text style={styles.menuEmoji}>{menu.emoji}</Text><View style={styles.flex}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.menuPrice}>{menu.price.toLocaleString()}원</Text></View><View style={styles.quantity}><Pressable accessibilityRole="button" accessibilityLabel={`${menu.name} 수량 줄이기`} style={styles.quantityButton} onPress={() => changeQuantity(menu.id, -1)}><Text style={styles.quantityButtonText}>−</Text></Pressable><Text accessibilityLabel={`${menu.name} ${quantities[menu.id] ?? 0}개`} style={styles.quantityValue}>{quantities[menu.id] ?? 0}</Text><Pressable accessibilityRole="button" accessibilityLabel={`${menu.name} 수량 늘리기`} style={styles.quantityButton} onPress={() => changeQuantity(menu.id, 1)}><Text style={styles.quantityButtonText}>＋</Text></Pressable></View></AppCard>)}</View>{issueFor('selections') ? <Text style={styles.error}>{issueFor('selections')}</Text> : null}</View>
    <AppCard style={styles.summary}><Text style={styles.summaryTitle}>예약 내용</Text><Text style={styles.summaryText}>{date || '날짜 미선택'} · {time || '시간 미선택'}</Text><Text style={styles.total}>예상 합계 {total.toLocaleString()}원</Text></AppCard>
    {submitState === 'unavailable' ? <StatusView tone="error" title="현재 예약할 수 없어요" description="Fixture에서 예약 불가 상태를 재현했습니다. 입력 내용은 유지됩니다." actionLabel="다시 시도" onAction={() => setSubmitState('idle')} /> : null}
    {submitState === 'error' ? <StatusView tone="error" title="예약 요청을 확인하지 못했어요" description="실제 서버에는 전송되지 않았습니다. 입력 내용은 유지됩니다." actionLabel="다시 시도" onAction={() => setSubmitState('idle')} /> : null}
    <AppButton loading={submitState === 'submitting'} disabled={submitState === 'submitting'} label="데모 예약 요청" onPress={() => void submit()} />
    <AppButton variant="ghost" label="취소하고 매장으로" onPress={() => navigation.goBack()} />
    {__DEV__ ? <View style={styles.dev}><Text style={styles.devTitle}>개발 상태</Text><View style={styles.chips}>{(['success', 'unavailable', 'server-error'] as const).map((item) => <Chip key={item} label={item} selected={scenario === item} onPress={() => setScenario(item)} />)}</View></View> : null}
  </AppScreen>
}

const styles = StyleSheet.create({
  truck: { flexDirection: 'row', alignItems: 'center', gap: spacing.md }, truckIcon: { width: 50, height: 50, alignItems: 'center', justifyContent: 'center', borderRadius: 25, backgroundColor: colors.orangeSoft }, flex: { flex: 1 }, truckName: { color: colors.brown, fontSize: 16, fontWeight: '900' }, truckMeta: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, section: { color: colors.brown, marginBottom: spacing.sm, fontSize: 16, fontWeight: '900' }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, menuList: { gap: spacing.sm }, menu: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, padding: spacing.md }, menuEmoji: { width: 36, fontSize: 25 }, menuName: { color: colors.brown, fontSize: 13, fontWeight: '900' }, menuPrice: { color: colors.brownSoft, marginTop: 3, fontSize: 11 }, quantity: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm }, quantityButton: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, borderRadius: 19, backgroundColor: colors.white }, quantityButtonText: { color: colors.brown, fontSize: 20, fontWeight: '900' }, quantityValue: { minWidth: 24, color: colors.brown, fontSize: 15, fontWeight: '900', textAlign: 'center' }, error: { color: colors.danger, marginTop: spacing.sm, fontSize: 11 }, summary: { backgroundColor: colors.greenSoft }, summaryTitle: { color: colors.brown, fontSize: 16, fontWeight: '900' }, summaryText: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12 }, total: { color: colors.green, marginTop: spacing.sm, fontSize: 18, fontWeight: '900' }, demoReference: { color: colors.brownSoft, marginTop: spacing.md, fontSize: 9 }, dev: { gap: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.orangeSoft }, devTitle: { color: colors.brown, fontSize: 11, fontWeight: '900' },
})
