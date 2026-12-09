import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useMemo, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { clampCalendarDay, daysInCalendarMonth, isValidCalendarDate, moveCalendarMonth } from '../../features/scheduling/calendar'
import { colors, radius, spacing } from '../../styles/theme'

interface LocalSchedule { id: string; year: number; day: number; month: number; start: string; end: string; place: string; status: '예정' | '영업 중' | '종료' }
export function ScheduleManagementScreen() {
  const [year, setYear] = useState(2026)
  const [month, setMonth] = useState(11)
  const [day, setDay] = useState(27)
  const [start, setStart] = useState('11:00')
  const [end, setEnd] = useState('17:00')
  const [place, setPlace] = useState('서울숲 가족마당')
  const [schedules, setSchedules] = useState<LocalSchedule[]>([{ id: 'schedule-1', year: 2026, day: 28, month: 11, start: '11:00', end: '17:00', place: '서울숲 가족마당', status: '예정' }])
  const [editing, setEditing] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [saveState, setSaveState] = useState<'idle' | 'saved' | 'failed'>('idle')
  const days = useMemo(() => Array.from({ length: daysInCalendarMonth(year, month) }, (_, index) => index + 1), [month, year])
  const changeMonth = (offset: number) => { const next = moveCalendarMonth(year, month, offset); setYear(next.year); setMonth(next.month); setDay((current) => clampCalendarDay(next.year, next.month, current)); setError(''); setSaveState('idle') }
  const save = () => { if (!isValidCalendarDate(year, month, day)) { setError('선택한 연도와 월에 존재하는 날짜를 선택해 주세요.'); return }; if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(start) || !/^([01]\d|2[0-3]):[0-5]\d$/.test(end) || start >= end) { setError('종료 시간은 시작 시간보다 늦어야 합니다. 예: 11:00 / 17:00'); return }; if (!place.trim()) { setError('영업 위치를 입력해 주세요.'); return }; const value: LocalSchedule = { id: editing ?? `schedule-${Date.now()}`, year, day, month, start, end, place: place.trim(), status: '예정' }; setSchedules((current) => editing ? current.map((item) => item.id === editing ? value : item) : [...current, value]); setEditing(null); setError(''); setSaveState('saved') }
  const edit = (item: LocalSchedule) => { setEditing(item.id); setYear(item.year); setDay(item.day); setMonth(item.month); setStart(item.start); setEnd(item.end); setPlace(item.place); setError(''); setSaveState('idle') }
  return <AppScreen title="영업 일정·위치" subtitle="달력·시간·위치는 로컬 Mock 상태로 연결됩니다.">
    <BrandHero eyebrow="WHERE TO FIND US" title={'우리 푸드트럭은\n오늘 어디에 있을까?'} description="영업할 시간과 장소를 정리해요." mood="location" />
    <AppCard><View style={styles.month}><Pressable accessibilityRole="button" accessibilityLabel="이전 달" onPress={() => changeMonth(-1)}><MaterialCommunityIcons name="chevron-left" size={26} color={colors.brown} /></Pressable><Text style={styles.monthTitle}>{year}년 {month}월</Text><Pressable accessibilityRole="button" accessibilityLabel="다음 달" onPress={() => changeMonth(1)}><MaterialCommunityIcons name="chevron-right" size={26} color={colors.brown} /></Pressable></View><View style={styles.calendar}>{days.map((value) => <Chip key={value} label={String(value)} selected={day === value} onPress={() => { setDay(value); setError('') }} />)}</View></AppCard>
    <AppCard style={styles.form}><Text style={styles.formTitle}>{editing ? '일정 수정' : '새 일정 등록'} · {year}년 {month}월 {day}일</Text><View style={styles.times}><View style={styles.time}><FormField label="시작 시간" value={start} onChangeText={setStart} placeholder="11:00" /></View><View style={styles.time}><FormField label="종료 시간" value={end} onChangeText={setEnd} placeholder="17:00" /></View></View><View style={styles.presets}>{['11:00–17:00', '16:00–21:00'].map((item) => <Chip key={item} label={item} onPress={() => { const [a, b] = item.split('–'); setStart(a!); setEnd(b!) }} />)}</View><FormField label="영업 위치" value={place} onChangeText={setPlace} error={error} /><View style={styles.map}><MaterialCommunityIcons name="map-marker-radius" size={38} color={colors.orange} /><Text style={styles.mapTitle}>위치 선택 Mock</Text><Text style={styles.mapText}>실제 지도 SDK는 연결되지 않았습니다.</Text></View><AppButton label={editing ? '일정 수정 저장' : '일정 등록'} onPress={save} /></AppCard>
    <Text style={styles.section}>등록된 일정</Text>{schedules.map((item) => <AppCard key={item.id} style={styles.schedule}><View style={styles.flex}><View style={styles.statusLine}><Text style={styles.scheduleTitle}>{item.year}년 {item.month}월 {item.day}일 · {item.start}–{item.end}</Text><StatusBadge label={item.status} tone={item.status === '영업 중' ? 'green' : item.status === '종료' ? 'gray' : 'orange'} /></View><Text style={styles.schedulePlace}>{item.place}</Text></View><View style={styles.tools}><Pressable accessibilityLabel="일정 수정" onPress={() => edit(item)}><MaterialCommunityIcons name="pencil-outline" size={22} color={colors.brown} /></Pressable><Pressable accessibilityLabel="일정 삭제" onPress={() => setDeleteId(item.id)}><MaterialCommunityIcons name="trash-can-outline" size={22} color={colors.danger} /></Pressable></View></AppCard>)}
    {saveState === 'saved' ? <Text style={styles.saved}>✓ 일정이 로컬 상태에 저장되었습니다.</Text> : null}{saveState === 'failed' ? <Text style={styles.error}>저장에 실패했습니다. 입력 내용은 유지됩니다.</Text> : null}{__DEV__ ? <AppButton variant="ghost" label="개발 모드: 저장 실패 상태" onPress={() => setSaveState('failed')} /> : null}
    <ConfirmModal visible={Boolean(deleteId)} danger title="영업 일정을 삭제할까요?" description="삭제 후 로컬 목록에서 사라집니다." confirmLabel="삭제" onCancel={() => setDeleteId(null)} onConfirm={() => { setSchedules((current) => current.filter((item) => item.id !== deleteId)); setDeleteId(null) }} />
  </AppScreen>
}
const styles = StyleSheet.create({ month: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg }, monthTitle: { color: '#35241B', fontSize: 19, fontWeight: '900' }, calendar: { flexDirection: 'row', flexWrap: 'wrap', gap: 7 }, form: { gap: spacing.md, backgroundColor: '#FFFEFB' }, formTitle: { color: colors.brown, fontSize: 17, fontWeight: '900' }, times: { flexDirection: 'row', gap: spacing.sm }, time: { flex: 1, minWidth: 0 }, presets: { flexDirection: 'row', gap: spacing.sm }, map: { minHeight: 140, alignItems: 'center', justifyContent: 'center', borderRadius: 21, backgroundColor: '#E7F0E6', borderWidth: 1, borderColor: '#D4E3D0' }, mapTitle: { color: colors.brown, marginTop: spacing.sm, fontWeight: '900' }, mapText: { color: colors.brownSoft, marginTop: 3, fontSize: 11 }, section: { color: colors.brown, fontSize: 17, fontWeight: '900' }, schedule: { flexDirection: 'row', alignItems: 'center', gap: spacing.md }, flex: { flex: 1 }, statusLine: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm }, scheduleTitle: { flex: 1, color: colors.brown, fontWeight: '900' }, schedulePlace: { color: colors.brownSoft, marginTop: 5, fontSize: 11 }, tools: { flexDirection: 'row', gap: spacing.md }, saved: { color: colors.green, fontSize: 12, fontWeight: '900', textAlign: 'center' }, error: { color: colors.danger, fontSize: 11, textAlign: 'center' } })
