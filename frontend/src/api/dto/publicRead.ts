/**
 * Backend PR #29 공개 조회 응답 후보입니다.
 * shared/의 공식 계약이 아니며, 후보 DTO가 바뀌면 Adapter와 함께 갱신해야 합니다.
 */
export interface PublicCategoryDto {
  code: string
  name: string
}

export interface PublicRegionDto {
  code: string
  name: string
}

export interface PublicDisplayLocationDto {
  source: 'current_session' | 'next_session' | 'base_region'
  region: PublicRegionDto | null
  place_name: string | null
  latitude: number | null
  longitude: number | null
}

export interface PublicSessionDto {
  id: string
  store_id: string
  start_at: string
  end_at: string
  region: PublicRegionDto | null
  place_name: string | null
  latitude: number | null
  longitude: number | null
}

export interface PublicStoreSummaryDto {
  id: string
  name: string
  category: PublicCategoryDto
  thumbnail_url: string | null
  is_open: boolean | null
  display_location: PublicDisplayLocationDto | null
  distance_m: number | null
}

export interface PublicStoreDetailDto extends PublicStoreSummaryDto {
  description: string | null
  current_session: PublicSessionDto | null
  next_session: PublicSessionDto | null
}

export interface PublicMenuDto {
  id: string
  store_id: string
  name: string
  price: number | null
  currency: 'KRW'
  is_sold_out: boolean
}

export interface PublicPageDto<T> {
  items: T[]
  next_cursor: string | null
}

export interface PublicStoreDetailResponseDto {
  item: PublicStoreDetailDto
}

export type PublicStorePageDto = PublicPageDto<PublicStoreSummaryDto>
export type PublicMenuPageDto = PublicPageDto<PublicMenuDto>
