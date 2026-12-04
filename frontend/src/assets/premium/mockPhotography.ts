import type { ImageSourcePropType } from 'react-native'

const nightFoodTruckHero = require('./night-food-truck-hero.jpg') as ImageSourcePropType
const nightStreetFoodCrop = require('./night-street-food-crop.jpg') as ImageSourcePropType
const pastryDark = require('./pastry-dark.jpg') as ImageSourcePropType
const coffeePastry = require('./coffee-pastry.jpg') as ImageSourcePropType
const pastryCloseup = require('./pastry-closeup.jpg') as ImageSourcePropType
const takoyaki = require('./takoyaki.jpg') as ImageSourcePropType
const coffeeCloseup = require('./coffee-closeup.jpg') as ImageSourcePropType

const truckPhotos: Record<string, ImageSourcePropType> = {
  'happy-bungeo': pastryCloseup,
  takoyaki,
  coffee: coffeeCloseup,
}

const menuPhotos: Record<string, ImageSourcePropType> = {
  redbean: pastryDark,
  cream: coffeePastry,
  mini: pastryDark,
  classic: takoyaki,
  cheese: pastryCloseup,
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
