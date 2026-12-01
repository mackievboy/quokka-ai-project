// 화면과 기능에서 사용하는 도메인 타입입니다. Backend JSON DTO와 직접 동일시하지 않습니다.
export interface MenuItem {
  id: string
  name: string
  price: number
  emoji: string
}

export interface FoodTruck {
  id: string
  name: string
  category: string
  distance: string
  rating: number
  reviewCount: number
  open: boolean
  area: string
  description: string
  heroEmoji: string
  heroColor: string
  menus: MenuItem[]
}

export interface BusinessSchedule {
  id: string
  date: string
  startAt: string
  endAt: string
  place: string
}

export interface FavoriteFoodTruck {
  truckId: string
}

export interface AdvertisementSummary {
  id: string
  title: string
  status: string
  views: number
}

export type DataSourceKind = 'mock' | 'backend'
