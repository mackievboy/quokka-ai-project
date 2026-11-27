import type { ViewStyle } from 'react-native'

export const colors = {
  background: '#FFF8EF',
  surface: '#FFFCF8',
  surfaceStrong: '#FFFFFF',
  orange: '#FF6A1A',
  orangeDark: '#E95208',
  orangeSoft: '#FFE8D5',
  yellow: '#FFD36B',
  brown: '#4A2A1C',
  brownSoft: '#75594A',
  line: '#EEDFD1',
  green: '#78A94B',
  greenSoft: '#E9F4DB',
  pinkSoft: '#FBE8EF',
  blueSoft: '#E8F3F8',
  danger: '#D94B3E',
  white: '#FFFFFF',
  black: '#24170F',
} as const

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const

export const radius = {
  sm: 10,
  md: 16,
  lg: 22,
  pill: 999,
} as const

export const shadow: ViewStyle = {
  shadowColor: '#5A3824',
  shadowOffset: { width: 0, height: 6 },
  shadowOpacity: 0.08,
  shadowRadius: 14,
  elevation: 3,
}
