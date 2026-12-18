import type { ImageSourcePropType } from 'react-native'
import { christmasBackgrounds, christmasMockVehicles } from '../../assets/christmas'
import { christmasFood } from '../../assets/christmas/food'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { useSeasonalTheme } from './SeasonalTheme'

const vehicleByTruckId: Record<string, ImageSourcePropType> = {
  'happy-bungeo': christmasMockVehicles.redTruck,
  takoyaki: christmasMockVehicles.greenTruck,
  coffee: christmasMockVehicles.coffeeCart,
}
const foodByMenuId: Record<string, ImageSourcePropType> = {
  redbean: christmasFood.bungeoppang, cream: christmasFood.bungeoppang, mini: christmasFood.bungeoppang,
  classic: christmasFood.takoyaki, cheese: christmasFood.takoyaki, latte: christmasFood.latte,
}
// Only local Mock records. Unknown and unmatched menus retain the existing photo;
// uploaded URI / API images remain on their original paths.
export const christmasMockPhotography = {
  hero: christmasBackgrounds.homeHero,
  editorial: christmasBackgrounds.splash,
  guide: christmasBackgrounds.profile,
  truck: (truckId: string) => vehicleByTruckId[truckId] ?? premiumPhotography.truck(truckId),
  menu: (menuId: string) => foodByMenuId[menuId] ?? premiumPhotography.menu(menuId),
}
export function useMockPhotography() {
  return useSeasonalTheme().season === 'christmas' ? christmasMockPhotography : premiumPhotography
}
