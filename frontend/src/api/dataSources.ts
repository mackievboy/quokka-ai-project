import type {
  AdvertisementSummary,
  BusinessSchedule,
  FavoriteFoodTruck,
  FoodTruck,
  MenuItem,
} from './models'

// 화면은 이 도메인 경계만 사용하고, 향후 Backend DTO 변환은 api/adapters에서 수행합니다.
interface DataSource {
  readonly kind: 'mock' | 'backend'
}

export interface FoodTruckDataSource extends DataSource {
  list(): Promise<readonly FoodTruck[]>
  getById(id: string): Promise<FoodTruck | null>
}

export interface MenuDataSource extends DataSource {
  listByTruckId(truckId: string): Promise<readonly MenuItem[]>
}

export interface BusinessScheduleDataSource extends DataSource {
  listByTruckId(truckId: string): Promise<readonly BusinessSchedule[]>
}

export interface FavoriteDataSource extends DataSource {
  list(): Promise<readonly FavoriteFoodTruck[]>
  setFavorite(truckId: string, favorite: boolean): Promise<void>
}

export interface AdvertisementDataSource extends DataSource {
  listByTruckId(truckId: string): Promise<readonly AdvertisementSummary[]>
}

export interface AppDataSources {
  foodTrucks: FoodTruckDataSource
  menus: MenuDataSource
  schedules: BusinessScheduleDataSource
  favorites: FavoriteDataSource
  advertisements: AdvertisementDataSource
}

// 실제 업무 API가 합의되면 위 인터페이스를 구현하는 Backend 데이터 소스를 별도로 추가합니다.
// 현재 화면은 기존 로컬 Mock 상태를 사용하며 존재하지 않는 Endpoint를 호출하지 않습니다.
