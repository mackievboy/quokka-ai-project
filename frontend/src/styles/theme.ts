import type { ViewStyle } from 'react-native'

export const colors = {
  background: '#FFF8F1',
  surface: '#FFFBF6',
  surfaceStrong: '#FFFFFF',
  orange: '#FF7300',
  orangeDark: '#F26300',
  orangeSoft: '#FFE8D4',
  yellow: '#FFD36B',
  brown: '#35241B',
  brownSoft: '#76665C',
  line: '#EEE1D5',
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
  sm: 12,
  md: 16,
  lg: 20,
  pill: 999,
} as const

export const shadow: ViewStyle = {
  shadowColor: '#5C3D2B',
  shadowOffset: { width: 0, height: 5 },
  shadowOpacity: 0.07,
  shadowRadius: 12,
  elevation: 2,
}

// Consumer premium refresh tokens. Legacy tokens above remain intact so owner,
// admin, and in-review flows do not change as part of this focused redesign.
export const premiumColors = {
  canvas: '#FFF8F1',
  paper: '#FFFFFF',
  ink: '#35241B',
  inkMuted: '#76665C',
  accent: '#FF7300',
  accentDark: '#F26300',
  sage: '#4E7A3B',
  sageSoft: '#EAF5DE',
  border: '#E7D8CB',
  borderSoft: '#EEE1D5',
  night: '#121416',
  white: '#FFFFFF',
  overlay: 'rgba(15, 15, 13, 0.44)',
  warning: '#C94738',
} as const

export const christmasColors = {
  canvas: '#FFF8F1',
  paper: '#FFFCF7',
  orange: '#FF7300',
  orangeSoft: '#FFE7CE',
  deepGreen: '#1F4D3A',
  fir: '#2F684E',
  berry: '#A52F30',
  gold: '#D4AD69',
  snow: '#FFFDFC',
  border: '#E6D3BE',
  ink: '#35241B',
  muted: '#75645A',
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
