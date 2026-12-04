import type { ImageSourcePropType } from 'react-native'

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
    fullbody: require('./christmas/truku_christmas_00_fullbody_hd.png'),
    actions: [
      { key: 'hello', label: '인사', source: require('./christmas/truku_christmas_01_hello.png') },
      { key: 'excited', label: '신남', source: require('./christmas/truku_christmas_02_excited.png') },
      { key: 'gift', label: '선물', source: require('./christmas/truku_christmas_03_gift.png') },
      { key: 'together', label: '함께', source: require('./christmas/truku_christmas_04_together.png') },
      { key: 'event', label: '이벤트', source: require('./christmas/truku_christmas_05_event.png') },
      { key: 'tree', label: '트리', source: require('./christmas/truku_christmas_06_tree.png') },
      { key: 'warm-cocoa', label: '따뜻한 코코아', source: require('./christmas/truku_christmas_07_warm_cocoa.png') },
      { key: 'resting', label: '휴식', source: require('./christmas/truku_christmas_08_resting.png') },
    ],
  },
}
