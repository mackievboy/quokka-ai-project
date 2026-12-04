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

// Consumer premium refresh tokens. Legacy tokens above remain intact so owner,
// admin, and in-review flows do not change as part of this focused redesign.
export const premiumColors = {
  canvas: '#F7F5F0',
  paper: '#FFFEFB',
  ink: '#211F1C',
  inkMuted: '#6D6962',
  accent: '#D56C45',
  accentDark: '#A94C2E',
  sage: '#637464',
  sageSoft: '#E7ECE6',
  border: '#D9D5CB',
  borderSoft: '#E9E5DC',
  night: '#121416',
  white: '#FFFFFF',
  overlay: 'rgba(15, 15, 13, 0.44)',
  warning: '#B8563C',
} as const

export const premiumSpacing = {
  xxs: 3,
  xs: 6,
  sm: 10,
  md: 14,
  lg: 20,
  xl: 28,
  xxl: 40,
} as const

export const premiumRadius = {
  control: 14,
  card: 18,
  media: 14,
  sheet: 28,
  pill: 999,
} as const

export const premiumShadow: ViewStyle = {
  shadowColor: '#191612',
  shadowOffset: { width: 0, height: 8 },
  shadowOpacity: 0.1,
  shadowRadius: 20,
  elevation: 4,
}
