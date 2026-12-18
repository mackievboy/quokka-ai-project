export type MapProviderKind = 'mock' | 'kakao-native'

export interface MapPoint {
  id: string
  latitude: number
  longitude: number
}

export interface MapProviderCapability {
  kind: MapProviderKind
  configured: boolean
  reason: string
}

export interface MapProvider {
  readonly capability: MapProviderCapability
  renderMode: 'fixture-canvas' | 'native-view'
}

export function resolveMapProvider(mode: string | undefined, hasNativeBridge = false, hasNativeKey = true): MapProvider {
  if (mode !== 'kakao') {
    return {
      capability: { kind: 'mock', configured: true, reason: '지도 연결 준비 중' },
      renderMode: 'fixture-canvas',
    }
  }
  if (!hasNativeBridge || !hasNativeKey) {
    return {
      capability: {
        kind: 'kakao-native',
        configured: false,
        reason: !hasNativeKey ? '카카오맵 Native App Key가 설정되지 않았습니다.' : '카카오맵 네이티브 모듈과 Development Build가 필요합니다.',
      },
      renderMode: 'fixture-canvas',
    }
  }
  return {
    capability: { kind: 'kakao-native', configured: true, reason: '주입된 카카오맵 네이티브 View 사용' },
    renderMode: 'native-view',
  }
}
