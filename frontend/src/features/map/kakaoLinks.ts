type Coordinate = { latitude: number; longitude: number }

export function kakaoDirectionsUrl(name: string, coordinate: Coordinate): string | null {
  if (!Number.isFinite(coordinate.latitude) || !Number.isFinite(coordinate.longitude)
    || Math.abs(coordinate.latitude) > 90 || Math.abs(coordinate.longitude) > 180) return null
  const label = name.trim()
  if (!label) return null
  return `https://map.kakao.com/link/to/${encodeURIComponent(label)},${coordinate.latitude},${coordinate.longitude}`
}

export function kakaoSearchUrl(query: string): string | null {
  const text = query.trim()
  return text ? `https://map.kakao.com/link/search/${encodeURIComponent(text)}` : null
}
