import type { ViewStyle } from 'react-native'

export const colors = {
  background: '#F7F5F0',
  surface: '#F1EEE7',
  surfaceStrong: '#FFFFFF',
  orange: '#D56C45',
  orangeDark: '#B85635',
  orangeSoft: '#F2DED4',
  yellow: '#D8B86A',
  brown: '#211F1C',
  brownSoft: '#69645C',
  line: '#D9D5CB',
  green: '#637464',
  greenSoft: '#DFE6DE',
  pinkSoft: '#EFE2E4',
  blueSoft: '#DFE7E9',
  danger: '#B94B40',
  white: '#FFFFFF',
  black: '#171614',
  inkMuted: '#8C877E',
  charcoal: '#292824',
  paper: '#FCFBF8',
} as const

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
  xxxl: 48,
} as const

export const radius = {
  sm: 6,
  md: 10,
  lg: 16,
  pill: 999,
} as const

export const typography = {
  display: { fontSize: 36, lineHeight: 43, fontWeight: '900' as const, letterSpacing: -1.4 },
  title: { fontSize: 24, lineHeight: 31, fontWeight: '900' as const, letterSpacing: -0.8 },
  section: { fontSize: 20, lineHeight: 26, fontWeight: '800' as const, letterSpacing: -0.45 },
  body: { fontSize: 15, lineHeight: 23, fontWeight: '500' as const, letterSpacing: -0.15 },
  label: { fontSize: 13, lineHeight: 18, fontWeight: '700' as const, letterSpacing: -0.1 },
  caption: { fontSize: 11, lineHeight: 16, fontWeight: '600' as const, letterSpacing: 0.1 },
  overline: { fontSize: 10, lineHeight: 14, fontWeight: '800' as const, letterSpacing: 1.5 },
} as const

export const layout = {
  screenGutter: 20,
  contentMaxWidth: 680,
  minimumTouchTarget: 44,
} as const

export const shadow: ViewStyle = {
  shadowColor: '#211F1C',
  shadowOffset: { width: 0, height: 8 },
  shadowOpacity: 0.06,
  shadowRadius: 20,
  elevation: 2,
}
