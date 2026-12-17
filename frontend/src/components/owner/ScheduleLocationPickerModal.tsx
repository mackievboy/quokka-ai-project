import { MaterialCommunityIcons } from '@expo/vector-icons'
import { KakaoMapView, initializeKakaoMapSDK, type KakaoMapError, type KakaoMapViewRef } from '@react-native-kakao/map'
import * as Location from 'expo-location'
import { useEffect, useRef, useState } from 'react'
import { ActivityIndicator, BackHandler, Platform, Pressable, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { AppButton } from '../AppButton'
import { resolveMapProvider } from '../../features/map/provider'
import { colors, spacing } from '../../styles/theme'

export interface PickedScheduleLocation {
  latitude: number
  longitude: number
  addressLabel: string
  hasResolvedAddress: boolean
}

interface ScheduleLocationPickerModalProps {
  visible: boolean
  initialLatitude: number | null
  initialLongitude: number | null
  onClose: () => void
  onSelect: (picked: PickedScheduleLocation) => void
}

const DEFAULT_CAMERA_CENTER = { latitude: 37.5665, longitude: 126.978 }

function formatReverseGeocodedAddress(place: Location.LocationGeocodedAddress | undefined): string {
  if (!place) return ''
  const parts = [
    place.region,
    place.city && place.city !== place.region ? place.city : null,
    place.district,
    place.street,
    place.streetNumber,
    place.name && place.name !== place.street && place.name !== place.streetNumber ? place.name : null,
  ].filter((part): part is string => Boolean(part && part.trim()))
  const deduped: string[] = []
  for (const part of parts) {
    if (!deduped.includes(part.trim())) deduped.push(part.trim())
  }
  return deduped.join(' ').trim()
}

export function ScheduleLocationPickerModal({
  visible,
  initialLatitude,
  initialLongitude,
  onClose,
  onSelect,
}: ScheduleLocationPickerModalProps) {
  const mapRef = useRef<KakaoMapViewRef | null>(null)
  const lastCameraRef = useRef<{ latitude: number; longitude: number } | null>(null)
  const nativeAppKey = process.env.EXPO_PUBLIC_KAKAO_NATIVE_APP_KEY?.trim() ?? ''
  const mapRequested = process.env.EXPO_PUBLIC_MAP_MODE === 'kakao'
  const nativeAvailable = Platform.OS !== 'web' && mapRequested && nativeAppKey.length > 0
  const mapProvider = resolveMapProvider(process.env.EXPO_PUBLIC_MAP_MODE, Platform.OS !== 'web', nativeAppKey.length > 0)

  const [sdkState, setSdkState] = useState<'idle' | 'initializing' | 'ready' | 'error'>('idle')
  const [mapReady, setMapReady] = useState(false)
  const [mapError, setMapError] = useState<string | null>(null)
  const [locating, setLocating] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [statusMessage, setStatusMessage] = useState('지도를 움직이거나 탭해 핀을 정확한 영업 위치에 맞춰 주세요.')

  const initialCoordinate = {
    latitude: initialLatitude !== null && Number.isFinite(initialLatitude) ? initialLatitude : DEFAULT_CAMERA_CENTER.latitude,
    longitude: initialLongitude !== null && Number.isFinite(initialLongitude) ? initialLongitude : DEFAULT_CAMERA_CENTER.longitude,
  }

  useEffect(() => {
    if (!visible) return
    const subscription = BackHandler.addEventListener('hardwareBackPress', () => {
      onClose()
      return true
    })
    return () => subscription.remove()
  }, [visible, onClose])

  useEffect(() => {
    if (!visible) {
      setMapReady(false)
      lastCameraRef.current = null
      return
    }
    setMapReady(false)
    setMapError(null)
    lastCameraRef.current = initialCoordinate
    setStatusMessage('지도를 움직이거나 탭해 핀을 정확한 영업 위치에 맞춰 주세요.')
    if (!nativeAvailable) {
      setSdkState('idle')
      return
    }
    let active = true
    setSdkState('initializing')
    void initializeKakaoMapSDK(nativeAppKey)
      .then(() => {
        if (active) setSdkState('ready')
      })
      .catch((error: unknown) => {
        if (!active) return
        setSdkState('error')
        setMapError(error instanceof Error ? error.message.slice(0, 140) : '카카오맵을 초기화하지 못했어요.')
      })
    return () => { active = false }
  }, [visible, nativeAppKey, nativeAvailable])

  if (!visible) return null

  const moveToCurrentLocation = async () => {
    if (locating) return
    setLocating(true)
    setStatusMessage('현재 위치를 확인하고 있어요…')
    try {
      const enabled = await Location.hasServicesEnabledAsync()
      if (!enabled) {
        setStatusMessage('기기의 위치 서비스(GPS)를 켜면 현재 위치로 이동할 수 있어요.')
        return
      }
      const permission = await Location.requestForegroundPermissionsAsync()
      if (!permission.granted) {
        setStatusMessage('위치 권한이 허용되지 않았어요. 지도를 직접 움직여 선택해 주세요.')
        return
      }
      const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced })
      const coord = { latitude: pos.coords.latitude, longitude: pos.coords.longitude }
      if (mapReady && mapRef.current) {
        await mapRef.current.moveCamera({ ...coord, zoomLevel: 16, tilt: 0, rotation: 0 }, { duration: 400 })
        lastCameraRef.current = coord
      }
      setStatusMessage('현재 위치로 이동했어요. 핀 위치를 확인한 뒤 선택해 주세요.')
    } catch {
      setStatusMessage('현재 위치를 가져오지 못했어요. 지도를 직접 움직여 선택해 주세요.')
    } finally {
      setLocating(false)
    }
  }

  const readSelectedCoordinate = async (): Promise<{ latitude: number; longitude: number } | null> => {
    if (!mapReady || !mapRef.current) return null
    try {
      const camera = await mapRef.current.getCamera()
      if (Number.isFinite(camera.latitude) && Number.isFinite(camera.longitude)) {
        return { latitude: camera.latitude, longitude: camera.longitude }
      }
    } catch {
      // Fall through to viewport center projection.
    }
    try {
      const { viewport } = await mapRef.current.getMapInfo()
      const center = await mapRef.current.screenToCoordinate({
        x: viewport.x + viewport.width / 2,
        y: viewport.y + viewport.height / 2,
      })
      if (Number.isFinite(center.latitude) && Number.isFinite(center.longitude)) {
        return { latitude: center.latitude, longitude: center.longitude }
      }
    } catch {
      // Fall through to last camera idle coordinate.
    }
    const last = lastCameraRef.current
    if (last && Number.isFinite(last.latitude) && Number.isFinite(last.longitude)) {
      return last
    }
    return null
  }

  const handleConfirmLocation = async () => {
    if (confirming || !mapReady) return
    setConfirming(true)
    try {
      const pickedCoord = await readSelectedCoordinate()
      if (!pickedCoord) {
        setStatusMessage('지도에서 좌표를 읽지 못했어요. 지도를 살짝 움직인 뒤 다시 시도해 주세요.')
        return
      }
      let addressLabel = ''
      try {
        const results = await Location.reverseGeocodeAsync(pickedCoord)
        addressLabel = formatReverseGeocodedAddress(results[0])
      } catch {
        addressLabel = ''
      }
      onSelect({
        latitude: Number(pickedCoord.latitude.toFixed(6)),
        longitude: Number(pickedCoord.longitude.toFixed(6)),
        addressLabel: addressLabel || '지도에서 선택한 영업 위치',
        hasResolvedAddress: Boolean(addressLabel),
      })
    } catch {
      setStatusMessage('지도에서 위치를 읽지 못했어요. 잠시 후 다시 시도해 주세요.')
    } finally {
      setConfirming(false)
    }
  }

  const canUseNativeMap = mapProvider.renderMode === 'native-view' && sdkState === 'ready'

  // Render inside the main Activity window (not React Native <Modal> Dialog) so Android
  // KakaoMapView GLSurfaceView renders reliably with SafeAreaProvider and lifecycle events.
  return (
    <View style={styles.overlayRoot} accessibilityViewIsModal>
      <SafeAreaView style={styles.screen} edges={['top', 'bottom', 'left', 'right']}>
        <View style={styles.header}>
          <Text style={styles.headerTitle}>지도에서 영업 위치 선택</Text>
          <Pressable accessibilityRole="button" accessibilityLabel="닫기" onPress={onClose} style={styles.closeBtn}>
            <MaterialCommunityIcons name="close" size={22} color={colors.brown} />
          </Pressable>
        </View>

        <View style={styles.mapContainer}>
          {canUseNativeMap ? (
            <KakaoMapView
              ref={mapRef}
              style={StyleSheet.absoluteFill}
              initialCamera={{ ...initialCoordinate, zoomLevel: 16, tilt: 0, rotation: 0 }}
              options={{
                mapType: 'normal',
                gestures: { pan: true, zoom: true, rotate: false, tilt: false },
                compass: { visible: false },
              }}
              onMapReady={() => setMapReady(true)}
              onCameraIdle={(event) => {
                if (Number.isFinite(event.camera.latitude) && Number.isFinite(event.camera.longitude)) {
                  lastCameraRef.current = { latitude: event.camera.latitude, longitude: event.camera.longitude }
                }
              }}
              onMapClick={(event) => {
                if (!mapReady || !mapRef.current) return
                if (!Number.isFinite(event.latitude) || !Number.isFinite(event.longitude)) return
                lastCameraRef.current = { latitude: event.latitude, longitude: event.longitude }
                void mapRef.current.moveCamera(
                  { latitude: event.latitude, longitude: event.longitude, zoomLevel: 16, tilt: 0, rotation: 0 },
                  { duration: 250 },
                )
              }}
              onError={(error: KakaoMapError) => {
                setSdkState('error')
                setMapError(error.message.slice(0, 140))
              }}
            />
          ) : (
            <View style={styles.fallbackBox}>
              {sdkState === 'initializing' ? (
                <>
                  <ActivityIndicator color={colors.orange} />
                  <Text style={styles.fallbackTitle}>카카오맵을 불러오고 있어요…</Text>
                </>
              ) : (
                <>
                  <MaterialCommunityIcons name="map-marker-outline" size={34} color={colors.orange} />
                  <Text style={styles.fallbackTitle}>카카오맵을 표시할 수 없어요</Text>
                  <Text style={styles.fallbackDesc}>{mapError ?? mapProvider.capability.reason}</Text>
                </>
              )}
            </View>
          )}

          {canUseNativeMap ? (
            <View pointerEvents="none" style={styles.centerPinOverlay}>
              <View style={styles.pinBadge}>
                <MaterialCommunityIcons name="map-marker" size={34} color={colors.orange} />
              </View>
              <View style={styles.pinShadow} />
            </View>
          ) : null}

          {canUseNativeMap ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="현재 위치로 이동"
              disabled={locating}
              onPress={() => void moveToCurrentLocation()}
              style={styles.gpsButton}
            >
              <MaterialCommunityIcons name="crosshairs-gps" size={22} color={colors.brown} />
            </Pressable>
          ) : null}
        </View>

        <View style={styles.footer}>
          <Text style={styles.guideText}>{statusMessage}</Text>
          <AppButton
            label={confirming ? '위치 확인 중…' : !mapReady && canUseNativeMap ? '지도 준비 중…' : '이 위치로 선택'}
            loading={confirming}
            disabled={confirming || !canUseNativeMap || !mapReady}
            onPress={() => void handleConfirmLocation()}
          />
          <Pressable accessibilityRole="button" onPress={onClose} style={styles.cancelLink}>
            <Text style={styles.cancelLinkText}>취소</Text>
          </Pressable>
        </View>
      </SafeAreaView>
    </View>
  )
}

const styles = StyleSheet.create({
  overlayRoot: {
    ...StyleSheet.absoluteFill,
    zIndex: 50,
    elevation: 24,
    backgroundColor: colors.background,
  },
  screen: { flex: 1, backgroundColor: colors.background },
  header: {
    minHeight: 54,
    paddingHorizontal: spacing.lg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.surfaceStrong,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
  },
  headerTitle: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  closeBtn: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center' },
  mapContainer: { flex: 1, position: 'relative', backgroundColor: '#ECE9E1' },
  fallbackBox: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    padding: spacing.xl,
    gap: spacing.sm,
  },
  fallbackTitle: { color: colors.brown, fontSize: 15, fontWeight: '900', textAlign: 'center' },
  fallbackDesc: { color: colors.brownSoft, fontSize: 12, lineHeight: 18, textAlign: 'center' },
  centerPinOverlay: {
    ...StyleSheet.absoluteFill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pinBadge: { marginBottom: 18 },
  pinShadow: {
    width: 12,
    height: 4,
    borderRadius: 2,
    backgroundColor: 'rgba(28, 22, 18, 0.28)',
    marginTop: -18,
  },
  gpsButton: {
    position: 'absolute',
    right: spacing.lg,
    bottom: spacing.lg,
    width: 46,
    height: 46,
    borderRadius: 23,
    backgroundColor: colors.surfaceStrong,
    borderWidth: 1,
    borderColor: colors.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  footer: {
    backgroundColor: colors.surfaceStrong,
    borderTopWidth: 1,
    borderTopColor: colors.line,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
    gap: spacing.xs,
  },
  guideText: { color: colors.brownSoft, fontSize: 12, textAlign: 'center', marginBottom: 4 },
  cancelLink: { alignSelf: 'center', paddingVertical: 8, paddingHorizontal: 14 },
  cancelLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
})
