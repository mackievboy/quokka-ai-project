import type { ImageSourcePropType } from 'react-native'

const nightFoodTruckHero = require('./night-food-truck-hero.jpg') as ImageSourcePropType
const nightStreetFoodCrop = require('./night-street-food-crop.jpg') as ImageSourcePropType
const pastryDark = require('./pastry-dark.jpg') as ImageSourcePropType
const coffeePastry = require('./coffee-pastry.jpg') as ImageSourcePropType
const pastryCloseup = require('./pastry-closeup.jpg') as ImageSourcePropType
const takoyaki = require('./takoyaki.jpg') as ImageSourcePropType
const coffeeCloseup = require('./coffee-closeup.jpg') as ImageSourcePropType
const bungeoppangDaylight = require('./concept-bungeoppang-daylight.png') as ImageSourcePropType
const takoyakiDaylight = require('./concept-takoyaki-daylight.png') as ImageSourcePropType

const truckPhotos: Record<string, ImageSourcePropType> = {
  'happy-bungeo': bungeoppangDaylight,
  takoyaki: takoyakiDaylight,
  coffee: coffeeCloseup,
}

const menuPhotos: Record<string, ImageSourcePropType> = {
  redbean: bungeoppangDaylight,
  cream: bungeoppangDaylight,
  mini: bungeoppangDaylight,
  classic: takoyakiDaylight,
  cheese: takoyakiDaylight,
  americano: coffeeCloseup,
  latte: coffeePastry,
}

export const premiumPhotography = {
  hero: nightFoodTruckHero,
  editorial: nightStreetFoodCrop,
  guide: nightFoodTruckHero,
  truck: (truckId: string) => truckPhotos[truckId] ?? nightFoodTruckHero,
  menu: (menuId: string) => menuPhotos[menuId] ?? pastryCloseup,
}
