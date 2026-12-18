import type { ImageSourcePropType } from 'react-native'
import { approvedChristmasActions, approvedChristmasPoses } from './approvedChristmas'
export { getChristmasPose, type ChristmasPose } from './approvedChristmas'

export interface TrukuActionAsset {
  key: string
  label: string
  source: ImageSourcePropType
}

export interface TrukuAssetCollection {
  fullbody: ImageSourcePropType
  actions: readonly TrukuActionAsset[]
}

export type TrukuVariant = 'standard' | 'christmas'

export const trukuAssets: Record<TrukuVariant, TrukuAssetCollection> = {
  standard: {
    fullbody: require('./standard/truku_standard_00_fullbody_hd.png'),
    actions: [
      { key: 'hello', label: '인사', source: require('./standard/truku_standard_01_hello.png') },
      { key: 'excited', label: '신남', source: require('./standard/truku_standard_02_excited.png') },
      { key: 'favorite', label: '찜', source: require('./standard/truku_standard_03_favorite.png') },
      { key: 'search', label: '검색', source: require('./standard/truku_standard_04_search.png') },
      { key: 'location', label: '위치', source: require('./standard/truku_standard_05_location.png') },
      { key: 'delicious', label: '맛있다', source: require('./standard/truku_standard_06_delicious.png') },
      { key: 'cooking', label: '요리', source: require('./standard/truku_standard_07_cooking.png') },
      { key: 'resting', label: '휴식', source: require('./standard/truku_standard_08_resting.png') },
    ],
  },
  christmas: {
    fullbody: approvedChristmasPoses.hello,
    actions: approvedChristmasActions,
  },
}
