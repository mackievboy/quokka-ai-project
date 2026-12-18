export type MapBounds = { minLatitude: number; maxLatitude: number; minLongitude: number; maxLongitude: number }
type Coordinate = { latitude: number; longitude: number }

function valid(coordinate: Coordinate) {
  return Number.isFinite(coordinate.latitude) && Number.isFinite(coordinate.longitude)
    && Math.abs(coordinate.latitude) <= 90 && Math.abs(coordinate.longitude) <= 180
}

export function boundsFromCorners(first: Coordinate, second: Coordinate): MapBounds | null {
  if (!valid(first) || !valid(second)) return null
  return { minLatitude: Math.min(first.latitude, second.latitude), maxLatitude: Math.max(first.latitude, second.latitude), minLongitude: Math.min(first.longitude, second.longitude), maxLongitude: Math.max(first.longitude, second.longitude) }
}

export function isWithinBounds(coordinate: Coordinate, bounds: MapBounds) {
  return valid(coordinate) && coordinate.latitude >= bounds.minLatitude && coordinate.latitude <= bounds.maxLatitude
    && coordinate.longitude >= bounds.minLongitude && coordinate.longitude <= bounds.maxLongitude
}
