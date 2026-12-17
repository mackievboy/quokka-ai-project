import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  type ScrollViewInstance,
} from 'react-native'

import { AppButton } from '../AppButton'
import { colors, radius, spacing } from '../../styles/theme'

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'] as const
const WHEEL_ITEM_HEIGHT = 44
const WHEEL_VISIBLE_COUNT = 5
const WHEEL_PADDING = WHEEL_ITEM_HEIGHT * 2
const HOURS = Array.from({ length: 24 }, (_, i) => i)
const MINUTES = Array.from({ length: 60 }, (_, i) => i)

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

function parseDateString(value: string): { year: number; month: number; day: number } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/u.exec(value.trim())
  if (match) {
    const year = Number(match[1])
    const month = Number(match[2])
    const day = Number(match[3])
    if (month >= 1 && month <= 12 && day >= 1 && day <= 31) {
      return { year, month, day }
    }
  }
  const nowKst = new Date(Date.now() + 9 * 60 * 60 * 1000)
  return {
    year: nowKst.getUTCFullYear(),
    month: nowKst.getUTCMonth() + 1,
    day: nowKst.getUTCDate(),
  }
}

function parseTimeString(value: string, fallbackHour = 11, fallbackMinute = 0): { hour: number; minute: number } {
  const match = /^([01]\d|2[0-3]):([0-5]\d)$/u.exec(value.trim())
  if (match) {
    return { hour: Number(match[1]), minute: Number(match[2]) }
  }
  return { hour: fallbackHour, minute: fallbackMinute }
}

export function formatKoreanDateLabel(dateStr: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/u.exec(dateStr.trim())
  if (!match) return ''
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const dow = new Date(Date.UTC(year, month - 1, day)).getUTCDay()
  return `${year}.${pad2(month)}.${pad2(day)} (${WEEKDAYS[dow]})`
}

interface CalendarDatePickerModalProps {
  visible: boolean
  title: string
  value: string
  onClose: () => void
  onConfirm: (dateStr: string) => void
}

export function CalendarDatePickerModal({
  visible,
  title,
  value,
  onClose,
  onConfirm,
}: CalendarDatePickerModalProps) {
  const initial = useMemo(() => parseDateString(value), [value])
  const [viewYear, setViewYear] = useState(initial.year)
  const [viewMonth, setViewMonth] = useState(initial.month)
  const [selected, setSelected] = useState(initial)

  useEffect(() => {
    if (visible) {
      const next = parseDateString(value)
      setViewYear(next.year)
      setViewMonth(next.month)
      setSelected(next)
    }
  }, [visible, value])

  const today = useMemo(() => {
    const nowKst = new Date(Date.now() + 9 * 60 * 60 * 1000)
    return {
      year: nowKst.getUTCFullYear(),
      month: nowKst.getUTCMonth() + 1,
      day: nowKst.getUTCDate(),
    }
  }, [])

  const calendarCells = useMemo(() => {
    const firstDow = new Date(Date.UTC(viewYear, viewMonth - 1, 1)).getUTCDay()
    const daysInMonth = new Date(Date.UTC(viewYear, viewMonth, 0)).getUTCDate()
    const cells: Array<number | null> = []
    for (let i = 0; i < firstDow; i += 1) cells.push(null)
    for (let d = 1; d <= daysInMonth; d += 1) cells.push(d)
    while (cells.length % 7 !== 0) cells.push(null)
    return cells
  }, [viewYear, viewMonth])

  const moveMonth = (delta: number) => {
    const next = new Date(Date.UTC(viewYear, viewMonth - 1 + delta, 1))
    setViewYear(next.getUTCFullYear())
    setViewMonth(next.getUTCMonth() + 1)
  }

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} />
        <View style={styles.sheet}>
          <View style={styles.header}>
            <Text style={styles.title}>{title}</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="닫기" onPress={onClose} style={styles.iconBtn}>
              <MaterialCommunityIcons name="close" size={20} color={colors.brown} />
            </Pressable>
          </View>

          <View style={styles.monthBar}>
            <Pressable accessibilityRole="button" accessibilityLabel="이전 달" onPress={() => moveMonth(-1)} style={styles.iconBtn}>
              <MaterialCommunityIcons name="chevron-left" size={22} color={colors.brown} />
            </Pressable>
            <Text style={styles.monthLabel}>{viewYear}년 {viewMonth}월</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="다음 달" onPress={() => moveMonth(1)} style={styles.iconBtn}>
              <MaterialCommunityIcons name="chevron-right" size={22} color={colors.brown} />
            </Pressable>
          </View>

          <View style={styles.weekRow}>
            {WEEKDAYS.map((day, idx) => (
              <Text
                key={day}
                style={[styles.weekCell, idx === 0 && styles.sundayText, idx === 6 && styles.saturdayText]}
              >
                {day}
              </Text>
            ))}
          </View>

          <View style={styles.daysGrid}>
            {calendarCells.map((day, index) => {
              if (day === null) {
                return <View key={`empty-${index}`} style={styles.dayCell} />
              }
              const isSelected = selected.year === viewYear && selected.month === viewMonth && selected.day === day
              const isToday = today.year === viewYear && today.month === viewMonth && today.day === day
              const col = index % 7
              return (
                <Pressable
                  key={`${viewYear}-${viewMonth}-${day}`}
                  accessibilityRole="button"
                  accessibilityState={{ selected: isSelected }}
                  onPress={() => setSelected({ year: viewYear, month: viewMonth, day })}
                  style={styles.dayCell}
                >
                  <View style={[styles.dayCircle, isToday && !isSelected && styles.dayToday, isSelected && styles.daySelected]}>
                    <Text
                      style={[
                        styles.dayText,
                        col === 0 && !isSelected && styles.sundayText,
                        col === 6 && !isSelected && styles.saturdayText,
                        isSelected && styles.dayTextSelected,
                      ]}
                    >
                      {day}
                    </Text>
                  </View>
                </Pressable>
              )
            })}
          </View>

          <View style={styles.footerActions}>
            <AppButton
              label={`${selected.year}.${pad2(selected.month)}.${pad2(selected.day)} 선택`}
              onPress={() => onConfirm(`${selected.year}-${pad2(selected.month)}-${pad2(selected.day)}`)}
            />
            <Pressable accessibilityRole="button" onPress={onClose} style={styles.cancelLink}>
              <Text style={styles.cancelLinkText}>취소</Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  )
}

interface WheelTimePickerModalProps {
  visible: boolean
  title: string
  value: string
  defaultHour?: number
  defaultMinute?: number
  allowClear?: boolean
  onClose: () => void
  onConfirm: (timeStr: string) => void
  onClear?: () => void
}

export function WheelTimePickerModal({
  visible,
  title,
  value,
  defaultHour = 11,
  defaultMinute = 0,
  allowClear = false,
  onClose,
  onConfirm,
  onClear,
}: WheelTimePickerModalProps) {
  const initial = useMemo(() => parseTimeString(value, defaultHour, defaultMinute), [value, defaultHour, defaultMinute])
  const [hour, setHour] = useState(initial.hour)
  const [minute, setMinute] = useState(initial.minute)
  const hourScrollRef = useRef<ScrollViewInstance | null>(null)
  const minuteScrollRef = useRef<ScrollViewInstance | null>(null)

  useEffect(() => {
    if (!visible) return
    const next = parseTimeString(value, defaultHour, defaultMinute)
    setHour(next.hour)
    setMinute(next.minute)
    const timer = setTimeout(() => {
      hourScrollRef.current?.scrollTo({ y: next.hour * WHEEL_ITEM_HEIGHT, animated: false })
      minuteScrollRef.current?.scrollTo({ y: next.minute * WHEEL_ITEM_HEIGHT, animated: false })
    }, 30)
    return () => clearTimeout(timer)
  }, [visible, value, defaultHour, defaultMinute])

  const handleWheelEnd = (
    event: NativeSyntheticEvent<NativeScrollEvent>,
    max: number,
    setter: (v: number) => void,
  ) => {
    const offsetY = event.nativeEvent.contentOffset.y
    const index = Math.max(0, Math.min(max, Math.round(offsetY / WHEEL_ITEM_HEIGHT)))
    setter(index)
  }

  const selectHour = (h: number) => {
    setHour(h)
    hourScrollRef.current?.scrollTo({ y: h * WHEEL_ITEM_HEIGHT, animated: true })
  }

  const selectMinute = (m: number) => {
    setMinute(m)
    minuteScrollRef.current?.scrollTo({ y: m * WHEEL_ITEM_HEIGHT, animated: true })
  }

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} />
        <View style={styles.sheet}>
          <View style={styles.header}>
            <Text style={styles.title}>{title}</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="닫기" onPress={onClose} style={styles.iconBtn}>
              <MaterialCommunityIcons name="close" size={20} color={colors.brown} />
            </Pressable>
          </View>

          <Text style={styles.selectedPreview}>{pad2(hour)}:{pad2(minute)}</Text>

          <View style={styles.wheelContainer}>
            <View pointerEvents="none" style={styles.wheelHighlight} />

            <View style={styles.wheelColumn}>
              <Text style={styles.wheelColumnLabel}>시</Text>
              <ScrollView
                ref={hourScrollRef}
                showsVerticalScrollIndicator={false}
                snapToInterval={WHEEL_ITEM_HEIGHT}
                decelerationRate="fast"
                nestedScrollEnabled
                onMomentumScrollEnd={(e) => handleWheelEnd(e, 23, setHour)}
                onScrollEndDrag={(e) => handleWheelEnd(e, 23, setHour)}
                contentContainerStyle={{ paddingVertical: WHEEL_PADDING }}
                style={styles.wheelScroll}
              >
                {HOURS.map((h) => (
                  <Pressable key={h} onPress={() => selectHour(h)} style={styles.wheelItem}>
                    <Text style={[styles.wheelItemText, hour === h && styles.wheelItemTextActive]}>{pad2(h)}</Text>
                  </Pressable>
                ))}
              </ScrollView>
            </View>

            <Text style={styles.wheelColon}>:</Text>

            <View style={styles.wheelColumn}>
              <Text style={styles.wheelColumnLabel}>분</Text>
              <ScrollView
                ref={minuteScrollRef}
                showsVerticalScrollIndicator={false}
                snapToInterval={WHEEL_ITEM_HEIGHT}
                decelerationRate="fast"
                nestedScrollEnabled
                onMomentumScrollEnd={(e) => handleWheelEnd(e, 59, setMinute)}
                onScrollEndDrag={(e) => handleWheelEnd(e, 59, setMinute)}
                contentContainerStyle={{ paddingVertical: WHEEL_PADDING }}
                style={styles.wheelScroll}
              >
                {MINUTES.map((m) => (
                  <Pressable key={m} onPress={() => selectMinute(m)} style={styles.wheelItem}>
                    <Text style={[styles.wheelItemText, minute === m && styles.wheelItemTextActive]}>{pad2(m)}</Text>
                  </Pressable>
                ))}
              </ScrollView>
            </View>
          </View>

          <View style={styles.footerActions}>
            <AppButton label={`${pad2(hour)}:${pad2(minute)} 선택`} onPress={() => onConfirm(`${pad2(hour)}:${pad2(minute)}`)} />
            <View style={styles.secondaryFooterRow}>
              {allowClear && onClear ? (
                <Pressable accessibilityRole="button" onPress={onClear} style={styles.cancelLink}>
                  <Text style={styles.clearLinkText}>설정 해제</Text>
                </Pressable>
              ) : null}
              <Pressable accessibilityRole="button" onPress={onClose} style={styles.cancelLink}>
                <Text style={styles.cancelLinkText}>취소</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </View>
    </Modal>
  )
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(28, 22, 18, 0.44)',
    justifyContent: 'flex-end',
  },
  sheet: {
    backgroundColor: colors.surfaceStrong,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.xl,
    gap: spacing.sm,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  title: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  iconBtn: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center' },
  monthBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 4,
  },
  monthLabel: { color: colors.brown, fontSize: 15, fontWeight: '900' },
  weekRow: { flexDirection: 'row', marginTop: 4 },
  weekCell: { flex: 1, textAlign: 'center', color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  sundayText: { color: colors.danger },
  saturdayText: { color: '#3B73C5' },
  daysGrid: { flexDirection: 'row', flexWrap: 'wrap', paddingVertical: 4 },
  dayCell: { width: '14.2857%', height: 42, alignItems: 'center', justifyContent: 'center' },
  dayCircle: { width: 34, height: 34, borderRadius: 17, alignItems: 'center', justifyContent: 'center' },
  dayToday: { borderWidth: 1, borderColor: colors.orange },
  daySelected: { backgroundColor: colors.orange },
  dayText: { color: colors.brown, fontSize: 14, fontWeight: '600' },
  dayTextSelected: { color: colors.surfaceStrong, fontWeight: '900' },
  selectedPreview: {
    textAlign: 'center',
    color: colors.orangeDark,
    fontSize: 22,
    fontWeight: '900',
    letterSpacing: 1,
  },
  wheelContainer: {
    height: WHEEL_ITEM_HEIGHT * WHEEL_VISIBLE_COUNT + 22,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    position: 'relative',
  },
  wheelHighlight: {
    position: 'absolute',
    left: spacing.md,
    right: spacing.md,
    top: 22 + WHEEL_PADDING,
    height: WHEEL_ITEM_HEIGHT,
    borderRadius: radius.md,
    backgroundColor: colors.orangeSoft,
    borderWidth: 1,
    borderColor: '#F3D2B6',
  },
  wheelColumn: { flex: 1, alignItems: 'center' },
  wheelColumnLabel: { color: colors.brownSoft, fontSize: 11, fontWeight: '700', height: 22 },
  wheelScroll: { height: WHEEL_ITEM_HEIGHT * WHEEL_VISIBLE_COUNT, width: '100%' },
  wheelItem: { height: WHEEL_ITEM_HEIGHT, alignItems: 'center', justifyContent: 'center' },
  wheelItemText: { color: colors.brownSoft, fontSize: 18, fontWeight: '600' },
  wheelItemTextActive: { color: colors.brown, fontSize: 21, fontWeight: '900' },
  wheelColon: { color: colors.brown, fontSize: 22, fontWeight: '900', marginTop: 20, width: 18, textAlign: 'center' },
  footerActions: { marginTop: spacing.sm, gap: spacing.xs },
  secondaryFooterRow: { flexDirection: 'row', justifyContent: 'center', gap: spacing.xl },
  cancelLink: { alignSelf: 'center', paddingVertical: 8, paddingHorizontal: 14 },
  cancelLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  clearLinkText: { color: colors.danger, fontSize: 13, fontWeight: '700' },
})
