// 기존 FoodTruck Mock 모델과 분리한 공개 조회 전용 화면 모델입니다.
// Backend에 없는 평점·리뷰 수·장식용 이미지 기본값을 만들지 않습니다.
export interface PublicCategory {
  code: string
  name: string
}

export interface PublicRegion {
  code: string
  name: string
}

export interface PublicLocation {
  source: 'current-session' | 'next-session' | 'base-region'
  region: PublicRegion | null
  placeName: string | null
  latitude: number | null
  longitude: number | null
}

export interface PublicBusinessSession {
  id: string
  storeId: string
  startAt: string
  endAt: string
  region: PublicRegion | null
  placeName: string | null
  latitude: number | null
  longitude: number | null
}

export interface PublicStoreListItem {
  id: string
  name: string
  category: PublicCategory
  imageUrl: string | null
  isOpen: boolean | null
  displayLocation: PublicLocation | null
  distanceM: number | null
}

export interface PublicStoreDetail extends PublicStoreListItem {
  description: string | null
  currentSession: PublicBusinessSession | null
  nextSession: PublicBusinessSession | null
}

export interface PublicMenuItem {
  id: string
  storeId: string
  name: string
  price: number | null
  currency: 'KRW'
  isSoldOut: boolean
}

export interface PublicPage<T> {
  items: readonly T[]
  nextCursor: string | null
}
