import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useEffect, useMemo, useState } from 'react'
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'

import type { PublicRegionItem } from '../../api/ownerManagement'
import { filterRealRegions, resolveRegionSelection } from '../../features/ownerApi/catalogHelpers'
import { colors, radius, spacing } from '../../styles/theme'

interface RegionCascadePickerProps {
  regions: readonly PublicRegionItem[]
  value: string
  onChange: (regionCode: string) => void
  label?: string
  helper?: string
  disabled?: boolean
}

type OpenDropdown = 'sido' | 'sigungu' | null

export function RegionCascadePicker({
  regions,
  value,
  onChange,
  label = '영업 지역',
  helper,
  disabled = false,
}: RegionCascadePickerProps) {
  const realRegions = useMemo(() => filterRealRegions(regions), [regions])
  const sidos = useMemo(
    () => realRegions.filter(r => r.level === 'sido').sort((a, b) => a.name.localeCompare(b.name, 'ko-KR')),
    [realRegions],
  )
  const sigungusByParent = useMemo(() => {
    const map = new Map<string, PublicRegionItem[]>()
    for (const region of realRegions) {
      if (region.level === 'sigungu' && region.parentCode) {
        const list = map.get(region.parentCode) ?? []
        list.push(region)
        map.set(region.parentCode, list)
      }
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.name.localeCompare(b.name, 'ko-KR'))
    }
    return map
  }, [realRegions])

  const resolved = useMemo(() => resolveRegionSelection(regions, value || null), [regions, value])
  const [selectedSidoCode, setSelectedSidoCode] = useState(resolved.sidoCode)
  const [openDropdown, setOpenDropdown] = useState<OpenDropdown>(null)

  useEffect(() => {
    if (resolved.sidoCode) {
      setSelectedSidoCode(resolved.sidoCode)
    } else if (!value) {
      setSelectedSidoCode('')
    }
  }, [resolved.sidoCode, value])

  const selectedSido = useMemo(
    () => sidos.find(item => item.code === selectedSidoCode) ?? null,
    [sidos, selectedSidoCode],
  )
  const availableSigungus = useMemo(
    () => (selectedSidoCode ? (sigungusByParent.get(selectedSidoCode) ?? []) : []),
    [selectedSidoCode, sigungusByParent],
  )
  const selectedSigungu = useMemo(
    () => availableSigungus.find(item => item.code === resolved.sigunguCode) ?? null,
    [availableSigungus, resolved.sigunguCode],
  )

  const handleSelectSido = (sido: PublicRegionItem | null) => {
    setOpenDropdown(null)
    if (!sido) {
      setSelectedSidoCode('')
      onChange('')
      return
    }
    setSelectedSidoCode(sido.code)
    const children = sigungusByParent.get(sido.code) ?? []
    if (children.length === 0) {
      onChange(sido.code)
    } else {
      // 시/도를 변경하면 기존 시/군/구 선택값 초기화
      onChange('')
    }
  }

  const handleSelectSigungu = (sigungu: PublicRegionItem | null) => {
    setOpenDropdown(null)
    if (!sigungu) {
      onChange('')
      return
    }
    onChange(sigungu.code)
  }

  if (sidos.length === 0) {
    return (
      <View style={styles.wrapper}>
        <Text style={styles.label}>{label}</Text>
        <View style={styles.unavailableBox}>
          <MaterialCommunityIcons name="map-marker-outline" size={18} color={colors.brownSoft} />
          <View style={styles.unavailableCopy}>
            <Text style={styles.unavailableTitle}>행정구역 목록을 준비 중이에요</Text>
            <Text style={styles.unavailableDesc}>
              실제 대한민국 시/도·시/군/구 목록이 연결되면 여기에서 바로 선택할 수 있어요.
            </Text>
          </View>
        </View>
      </View>
    )
  }

  const sigunguDisabled = disabled || !selectedSido || availableSigungus.length === 0

  return (
    <View style={styles.wrapper}>
      <Text style={styles.label}>{label}</Text>
      <View style={styles.row}>
        <View style={styles.column}>
          <Text style={styles.fieldCaption}>시/도</Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${label} 시/도 선택`}
            disabled={disabled}
            onPress={() => setOpenDropdown('sido')}
            style={({ pressed }) => [
              styles.dropdownTrigger,
              disabled && styles.dropdownDisabled,
              pressed && !disabled && styles.dropdownPressed,
            ]}
          >
            <Text numberOfLines={1} style={[styles.dropdownText, !selectedSido && styles.dropdownPlaceholder]}>
              {selectedSido ? selectedSido.name : '시/도 선택'}
            </Text>
            <MaterialCommunityIcons name="chevron-down" size={18} color={colors.brownSoft} />
          </Pressable>
        </View>

        <View style={styles.column}>
          <Text style={styles.fieldCaption}>시/군/구</Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${label} 시/군/구 선택`}
            disabled={sigunguDisabled}
            onPress={() => setOpenDropdown('sigungu')}
            style={({ pressed }) => [
              styles.dropdownTrigger,
              sigunguDisabled && styles.dropdownDisabled,
              pressed && !sigunguDisabled && styles.dropdownPressed,
            ]}
          >
            <Text numberOfLines={1} style={[styles.dropdownText, (!selectedSigungu || sigunguDisabled) && styles.dropdownPlaceholder]}>
              {!selectedSido
                ? '시/도를 먼저 선택해 주세요'
                : availableSigungus.length === 0
                  ? '하위 시/군/구 없음'
                  : selectedSigungu
                    ? selectedSigungu.name
                    : '시/군/구 선택'}
            </Text>
            <MaterialCommunityIcons name="chevron-down" size={18} color={sigunguDisabled ? colors.line : colors.brownSoft} />
          </Pressable>
        </View>
      </View>
      {helper ? <Text style={styles.helper}>{helper}</Text> : null}

      <Modal
        visible={openDropdown !== null}
        transparent
        animationType="fade"
        onRequestClose={() => setOpenDropdown(null)}
      >
        <View style={styles.backdrop}>
          <Pressable style={StyleSheet.absoluteFill} onPress={() => setOpenDropdown(null)} />
          <View style={styles.sheet}>
            <View style={styles.sheetHeader}>
              <Text style={styles.sheetTitle}>
                {openDropdown === 'sido' ? '시/도 선택' : `${selectedSido?.name ?? ''} 시/군/구 선택`}
              </Text>
              <Pressable accessibilityRole="button" accessibilityLabel="닫기" onPress={() => setOpenDropdown(null)} style={styles.closeBtn}>
                <MaterialCommunityIcons name="close" size={20} color={colors.brown} />
              </Pressable>
            </View>
            <ScrollView style={styles.optionList} showsVerticalScrollIndicator={false}>
              <Pressable
                accessibilityRole="button"
                onPress={() => openDropdown === 'sido' ? handleSelectSido(null) : handleSelectSigungu(null)}
                style={[
                  styles.optionRow,
                  (openDropdown === 'sido' ? !selectedSidoCode : !selectedSigungu) && styles.optionRowSelected,
                ]}
              >
                <Text style={styles.optionText}>선택 안 함</Text>
                {(openDropdown === 'sido' ? !selectedSidoCode : !selectedSigungu) ? (
                  <MaterialCommunityIcons name="check" size={18} color={colors.orange} />
                ) : null}
              </Pressable>
              {(openDropdown === 'sido' ? sidos : availableSigungus).map(item => {
                const isSelected = openDropdown === 'sido'
                  ? item.code === selectedSidoCode
                  : item.code === selectedSigungu?.code
                return (
                  <Pressable
                    key={item.code}
                    accessibilityRole="button"
                    accessibilityState={{ selected: isSelected }}
                    onPress={() => openDropdown === 'sido' ? handleSelectSido(item) : handleSelectSigungu(item)}
                    style={[styles.optionRow, isSelected && styles.optionRowSelected]}
                  >
                    <Text style={[styles.optionText, isSelected && styles.optionTextSelected]}>{item.name}</Text>
                    {isSelected ? <MaterialCommunityIcons name="check" size={18} color={colors.orange} /> : null}
                  </Pressable>
                )
              })}
            </ScrollView>
          </View>
        </View>
      </Modal>
    </View>
  )
}

const styles = StyleSheet.create({
  wrapper: { gap: spacing.xs },
  label: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  row: { flexDirection: 'row', gap: spacing.sm },
  column: { flex: 1, minWidth: 0, gap: 4 },
  fieldCaption: { color: colors.brownSoft, fontSize: 11, fontWeight: '700' },
  dropdownTrigger: {
    minHeight: 46,
    paddingHorizontal: 12,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.surfaceStrong,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 6,
  },
  dropdownDisabled: { backgroundColor: colors.background, borderColor: '#EAE1D6' },
  dropdownPressed: { borderColor: colors.orange },
  dropdownText: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '700' },
  dropdownPlaceholder: { color: colors.brownSoft, fontWeight: '500' },
  helper: { color: colors.brownSoft, fontSize: 11, lineHeight: 16 },
  unavailableBox: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.background,
  },
  unavailableCopy: { flex: 1, gap: 2 },
  unavailableTitle: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  unavailableDesc: { color: colors.brownSoft, fontSize: 11, lineHeight: 16 },
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(28, 22, 18, 0.42)',
    justifyContent: 'flex-end',
  },
  sheet: {
    maxHeight: '72%',
    backgroundColor: colors.surfaceStrong,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.xl,
  },
  sheetHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingBottom: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
  },
  sheetTitle: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  closeBtn: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  optionList: { marginTop: spacing.xs },
  optionRow: {
    minHeight: 48,
    paddingHorizontal: spacing.sm,
    borderRadius: radius.sm,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  optionRowSelected: { backgroundColor: colors.orangeSoft },
  optionText: { color: colors.brown, fontSize: 14, fontWeight: '600' },
  optionTextSelected: { color: colors.orangeDark, fontWeight: '800' },
})
