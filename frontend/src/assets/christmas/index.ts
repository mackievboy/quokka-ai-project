import type { ImageSourcePropType } from 'react-native'

export const christmasBackgrounds = {
  homeHero: require('./backgrounds/home-hero-winter-market.webp') as ImageSourcePropType,
  onboarding: require('./backgrounds/onboarding-bright-winter.webp') as ImageSourcePropType,
  ownerWorkspace: require('./backgrounds/owner-winter-workspace.webp') as ImageSourcePropType,
  adminCabin: require('./backgrounds/admin-winter-cabin.webp') as ImageSourcePropType,
  search: require('./backgrounds/search-bright-snow.webp') as ImageSourcePropType,
  map: require('./backgrounds/map-winter-edge.webp') as ImageSourcePropType,
  profile: require('./backgrounds/profile-sunset-winter.webp') as ImageSourcePropType,
  verification: require('./backgrounds/auth-verification-winter.webp') as ImageSourcePropType,
  status: require('./backgrounds/status-ivory-winter.webp') as ImageSourcePropType,
  splash: require('./backgrounds/splash-winter-truck.webp') as ImageSourcePropType,
} as const

export const christmasMockVehicles = {
  redTruck: require('./trucks/truck-red-christmas.webp') as ImageSourcePropType,
  greenTruck: require('./trucks/truck-green-christmas.webp') as ImageSourcePropType,
  orangeTruck: require('./trucks/truck-orange-christmas.webp') as ImageSourcePropType,
  creamTruck: require('./trucks/truck-cream-christmas.webp') as ImageSourcePropType,
  redMarketStall: require('./trucks/market-stall-red.webp') as ImageSourcePropType,
  greenMarketStall: require('./trucks/market-stall-green.webp') as ImageSourcePropType,
  coffeeCart: require('./trucks/cart-coffee.webp') as ImageSourcePropType,
  dessertCart: require('./trucks/cart-dessert.webp') as ImageSourcePropType,
} as const

export type ChristmasBackgroundKey = keyof typeof christmasBackgrounds
export type ChristmasMockVehicleKey = keyof typeof christmasMockVehicles
