import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import * as Crypto from 'expo-crypto'
import * as ImagePicker from 'expo-image-picker'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Linking, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'

import {
  classifyOwnerManagementError,
  deleteOwnerManagedStore,
  getOwnerManagedStore,
  type ManagedStore,
  type OwnerManagementFailure,
  type OwnerSourceAsset,
  type OwnerSourceAssetImageSource,
  type PublicCategoryItem,
  type PublicRegionItem,
} from '../../api/ownerManagement'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { RegionCascadePicker } from '../../components/owner/RegionCascadePicker'
import {
  fetchAllPublicCategories,
  fetchAllPublicRegions,
  filterRealCategories,
} from '../../features/ownerApi/catalogHelpers'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { countGraphemes, LLM_AD_LIMITS } from '../../features/advertising/validation'
import { formatKstDateTime } from '../../features/ownerApi/adFlow'
import {
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  readAndNormalizePickedPhoto,
  registerAndPersistStorePhoto,
  saveStoreAndReloadDetail,
  type ManagedPreviewController,
  type PreparedJpegUploadAttempt,
} from '../../features/ownerApi/sourceJpegPicker'
import type { PreparedSourceJpeg } from '../../features/ownerApi/sourceJpegNormalizer'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

function isRevocationFailure(failure: OwnerManagementFailure | null): boolean {
  return Boolean(failure && (failure.kind === 'auth' || failure.kind === 'forbidden' || failure.kind === 'not-found'))
}

function failureTitle(failure: OwnerManagementFailure): string {
  if (failure.kind === 'auth') return '로그인이 만료되었어요'
  if (failure.kind === 'forbidden') return '매장 정보 접근 권한이 없어요'
  if (failure.kind === 'not-found') return '매장 정보를 찾을 수 없어요'
  if (failure.kind === 'conflict') return '매장 정보가 먼저 변경되었어요'
  if (failure.kind === 'unavailable') return '잠시 후 다시 시도해 주세요'
  return '매장 정보를 처리하지 못했어요'
}

async function pickAndNormalizeJpeg(
  signal?: AbortSignal,
): Promise<{ prepared: PreparedSourceJpeg } | { cancelled: true } | { permissionDenied: true } | { error: string; httpStatus?: number } | null> {
  const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
  if (!permission.granted) {
    return { permissionDenied: true }
  }
  const picked = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    allowsEditing: false,
    quality: 1,
    exif: true,
  })
  if (picked.canceled || !picked.assets[0]?.uri) return null
  if (signal?.aborted) return { cancelled: true }
  const asset = picked.assets[0]
  const exifOrientation = typeof asset.exif?.Orientation === 'number' ? asset.exif.Orientation : null
  const normalized = await readAndNormalizePickedPhoto(asset.uri, {
    mimeHint: asset.mimeType ?? null,
    exifHintOrientation: exifOrientation,
    signal,
  })
  if (!normalized.ok) {
    if (normalized.code === 'CANCELLED') return { cancelled: true }
    return {
      error: normalized.message,
      httpStatus: normalized.code === 'TOO_LARGE_AFTER_CONVERSION' ? 413 : 422,
    }
  }
  if (signal?.aborted) {
    void normalized.prepared.cleanupTempFile?.()
    return { cancelled: true }
  }
  return { prepared: normalized.prepared }
}

function BackendTruckManagementScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
    refreshBackendOwnerStores,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const storeId = selectedBackendStoreId || (backendOwnerStores[0]?.id ?? '')
  const selectedSummary = backendOwnerStores.find(s => s.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedSummary)
  const contextKey = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)
  const previewRef = useRef<ManagedPreviewController | null>(null)
  const photoUploadAttemptRef = useRef<PreparedJpegUploadAttempt | null>(null)
  const [canRetryPhotoUpload, setCanRetryPhotoUpload] = useState(false)

  const [store, setStore] = useState<ManagedStore | null>(null)
  const [storeContext, setStoreContext] = useState('')
  const [categories, setCategories] = useState<PublicCategoryItem[]>([])
  const [regions, setRegions] = useState<PublicRegionItem[]>([])
  const [regionsLoading, setRegionsLoading] = useState(false)
  const [regionsError, setRegionsError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [uploadingPhoto, setUploadingPhoto] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const [permissionError, setPermissionError] = useState(false)
  const [failure, setFailure] = useState<OwnerManagementFailure | null>(null)
  const [feedback, setFeedback] = useState('')
  const [photoPreview, setPhotoPreview] = useState<OwnerSourceAssetImageSource | null>(null)
  const [previewRevision, setPreviewRevision] = useState(0)
  const [previewError, setPreviewError] = useState(false)
  const [uploadedPhotoAsset, setUploadedPhotoAsset] = useState<OwnerSourceAsset | null>(null)
  const [pendingPhotoUnsaved, setPendingPhotoUnsaved] = useState(false)

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [categoryCode, setCategoryCode] = useState('')
  const [baseRegionCode, setBaseRegionCode] = useState('')
  const [isPublic, setIsPublic] = useState(false)
  const [photoAssetId, setPhotoAssetId] = useState<string | null>(null)
  const [nameError, setNameError] = useState('')

  const clearStoreSessionState = () => {
    previewRef.current?.clear()
    setPhotoPreview(null)
    setPreviewError(false)
    setPreviewRevision(prev => prev + 1)
    setStore(null)
    setStoreContext('')
    setPhotoAssetId(null)
    setUploadedPhotoAsset(null)
    setPendingPhotoUnsaved(false)
    setFeedback('')
  }

  const reloadPhotoPreview = async (
    targetStoreId: string,
    targetAssetId: string | null,
    token: string,
    controller: AbortController,
    seq: number,
    capturedContext: string,
  ) => {
    previewRef.current?.clear()
    setPhotoPreview(null)
    setPreviewError(false)
    setPreviewRevision(prev => prev + 1)
    if (!targetAssetId) return
    if (!previewRef.current) previewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
    const preview = await previewRef.current.load(targetStoreId, targetAssetId, token)
    if (!controller.signal.aborted && seq === seqRef.current && contextRef.current === capturedContext) {
      setPhotoPreview(preview)
      setPreviewError(preview === null)
      setPreviewRevision(prev => prev + 1)
    }
  }

  const loadStore = async (targetStoreId: string) => {
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setLoading(true)
    setFailure(null)
    setFeedback('')
    setPermissionError(false)
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearStoreSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      setRegionsLoading(true)
      setRegionsError(null)
      const [detail, catItems, regionOutcome] = await Promise.all([
        getOwnerManagedStore(targetStoreId, token, undefined, controller.signal),
        fetchAllPublicCategories(controller.signal).catch(() => []),
        fetchAllPublicRegions(controller.signal)
          .then(items => ({ ok: true as const, items }))
          .catch(err => ({ ok: false as const, error: err })),
      ])
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setStore(detail)
      setStoreContext(capturedContext)
      setCategories(catItems)
      if (regionOutcome.ok) {
        setRegions(regionOutcome.items)
        setRegionsError(null)
      } else {
        const regFailure = classifyOwnerManagementError(regionOutcome.error, '행정구역 목록')
        setRegions([])
        setRegionsError(regFailure.kind === 'cancelled' ? null : regFailure.message)
      }
      setRegionsLoading(false)
      setName(detail.name)
      setDescription(detail.description ?? '')
      setCategoryCode(detail.categoryCode)
      setBaseRegionCode(detail.baseRegionCode ?? '')
      setIsPublic(detail.isPublic)
      setPhotoAssetId(detail.photoAssetId)
      setUploadedPhotoAsset(null)
      setPendingPhotoUnsaved(false)
      setNameError('')
      await reloadPhotoPreview(targetStoreId, detail.photoAssetId, token, controller, seq, capturedContext)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 정보')
      if (classified.kind === 'cancelled') return
      if (isRevocationFailure(classified)) {
        clearStoreSessionState()
      }
      setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    photoUploadAttemptRef.current?.dispose()
    photoUploadAttemptRef.current = null
    setCanRetryPhotoUpload(false)
    clearStoreSessionState()
    setFailure(null)
    setConfirmDeleteOpen(false)
    setPermissionError(false)

    if (hasStoreAccess && storeId) {
      void loadStore(storeId)
    }
    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
      previewRef.current?.clear()
      photoUploadAttemptRef.current?.dispose()
      photoUploadAttemptRef.current = null
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const executeStorePhotoAttempt = async (attempt: PreparedJpegUploadAttempt) => {
    if (!storeId || !store || !hasStoreAccess || uploadingPhoto || saving) return
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setUploadingPhoto(true)
    setFailure(null)
    setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearStoreSessionState()
        setCanRetryPhotoUpload(attempt.hasPreservedBytes)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const registration = await registerAndPersistStorePhoto(
        storeId,
        attempt,
        store.updatedAt,
        token,
        { signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setCanRetryPhotoUpload(false)
      photoUploadAttemptRef.current = null

      if (registration.status === 'completed') {
        const detail = registration.reloadedStore
        setStore(detail)
        setStoreContext(capturedContext)
        setName(detail.name)
        setDescription(detail.description ?? '')
        setCategoryCode(detail.categoryCode)
        setBaseRegionCode(detail.baseRegionCode ?? '')
        setIsPublic(detail.isPublic)
        setPhotoAssetId(detail.photoAssetId)
        setUploadedPhotoAsset(registration.uploadedAsset)
        setPendingPhotoUnsaved(false)
        setFeedback('대표 사진을 저장하고 최신 매장 정보를 확인했습니다.')
        await reloadPhotoPreview(storeId, detail.photoAssetId, token, controller, seq, capturedContext)
        refreshBackendOwnerStores()
        return
      }

      if (registration.status === 'store-save-failed') {
        const classified = classifyOwnerManagementError(registration.error, '매장 정보 저장')
        if (classified.kind === 'cancelled') return
        setFeedback('')
        if (isRevocationFailure(classified)) {
          clearStoreSessionState()
          setFailure(classified)
          return
        }
        setUploadedPhotoAsset(registration.uploadedAsset)
        setPhotoAssetId(registration.uploadedAsset.id)
        setPendingPhotoUnsaved(true)
        setFailure({
          ...classified,
          message: `사진 업로드는 완료되었으나 대표 사진 저장에 실패해 아직 반영되지 않았습니다. ${classified.message}`,
        })
        await reloadPhotoPreview(storeId, registration.uploadedAsset.id, token, controller, seq, capturedContext)
        return
      }

      if (registration.status === 'detail-reload-failed') {
        const classified = classifyOwnerManagementError(registration.error, '매장 상세 조회')
        if (classified.kind === 'cancelled') return
        setFeedback('')
        if (isRevocationFailure(classified)) {
          clearStoreSessionState()
          setFailure(classified)
          return
        }
        const saved = registration.savedStore
        setStore(saved)
        setStoreContext(capturedContext)
        setPhotoAssetId(saved.photoAssetId)
        setUploadedPhotoAsset(registration.uploadedAsset)
        setPendingPhotoUnsaved(false)
        setFailure({
          ...classified,
          message: `대표 사진은 저장되었으나 최신 정보를 다시 불러오지 못했습니다. 새로고침해 확인해 주세요. ${classified.message}`,
        })
        return
      }

      const reloaded = registration.reloadedStore
      setStore(reloaded)
      setStoreContext(capturedContext)
      setPhotoAssetId(reloaded.photoAssetId)
      setUploadedPhotoAsset(registration.uploadedAsset)
      setPendingPhotoUnsaved(true)
      setFeedback('')
      setFailure({
        kind: 'conflict',
        fields: ['photo_asset_id'],
        message: '사진 업로드는 완료되었으나 저장된 대표 사진이 일치하지 않습니다. 최신 정보를 확인한 뒤 다시 저장해 주세요.',
      })
      await reloadPhotoPreview(storeId, reloaded.photoAssetId, token, controller, seq, capturedContext)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 대표 사진')
      if (classified.kind !== 'cancelled') {
        setFeedback('')
        if (classified.backendCode === 'SOURCE_UPLOAD_EXPIRED' && attempt.hasPreservedBytes) {
          attempt.rotateKeyForExpiredReservation(`store-photo:${Crypto.randomUUID()}`)
        }
        if (isRevocationFailure(classified)) {
          clearStoreSessionState()
          if (classified.kind === 'forbidden' || classified.kind === 'not-found') {
            attempt.dispose()
            if (photoUploadAttemptRef.current === attempt) photoUploadAttemptRef.current = null
          }
        }
        setCanRetryPhotoUpload(attempt.hasPreservedBytes)
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setUploadingPhoto(false)
      }
    }
  }

  const uploadStorePhoto = async () => {
    if (!storeId || !hasStoreAccess || uploadingPhoto || saving) return
    setPermissionError(false)
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const convertController = new AbortController()
    abortRef.current = convertController
    const convertSeq = ++seqRef.current
    setUploadingPhoto(true)
    const picked = await pickAndNormalizeJpeg(convertController.signal)
    if (convertController.signal.aborted || convertSeq !== seqRef.current || contextRef.current !== capturedContext) {
      if (picked && 'prepared' in picked) void picked.prepared.cleanupTempFile?.()
      if (convertSeq === seqRef.current) {
        if (abortRef.current === convertController) abortRef.current = null
        setUploadingPhoto(false)
      }
      return
    }
    if (abortRef.current === convertController) abortRef.current = null
    setUploadingPhoto(false)
    if (!picked || 'cancelled' in picked) return
    if ('permissionDenied' in picked) {
      setPermissionError(true)
      return
    }
    if ('error' in picked) {
      setFailure({ kind: 'validation', httpStatus: picked.httpStatus ?? 422, fields: ['file'], message: picked.error })
      return
    }
    photoUploadAttemptRef.current?.dispose()
    const attempt = createPreparedJpegUploadAttempt(storeId, picked.prepared, `store-photo:${Crypto.randomUUID()}`)
    photoUploadAttemptRef.current = attempt
    setCanRetryPhotoUpload(true)
    await executeStorePhotoAttempt(attempt)
  }

  const retryStorePhotoUpload = async () => {
    const existing = photoUploadAttemptRef.current
    if (!existing || !existing.hasPreservedBytes) {
      await uploadStorePhoto()
      return
    }
    await executeStorePhotoAttempt(existing)
  }

  const saveStore = async () => {
    Keyboard.dismiss()
    if (!storeId || !store || !hasStoreAccess || saving || uploadingPhoto) return
    const trimmedName = name.trim()
    if (!trimmedName) {
      setNameError('상호명을 입력해 주세요.')
      return
    }
    setNameError('')
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setSaving(true)
    setFailure(null)
    setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearStoreSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const saved = await saveStoreAndReloadDetail(
        storeId,
        {
          name: trimmedName,
          description: description.trim() ? description.trim() : null,
          categoryCode: categoryCode.trim() || store.categoryCode,
          baseRegionCode: baseRegionCode.trim() ? baseRegionCode.trim() : null,
          photoAssetId,
          isPublic,
          expectedUpdatedAt: store.updatedAt,
        },
        token,
        { signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (saved.status === 'detail-reload-failed') {
        const classified = classifyOwnerManagementError(saved.error, '매장 상세 조회')
        if (classified.kind === 'cancelled') return
        setFeedback('')
        if (isRevocationFailure(classified)) {
          clearStoreSessionState()
          setFailure(classified)
          return
        }
        const patched = saved.savedStore
        setStore(patched)
        setStoreContext(capturedContext)
        setName(patched.name)
        setDescription(patched.description ?? '')
        setCategoryCode(patched.categoryCode)
        setBaseRegionCode(patched.baseRegionCode ?? '')
        setIsPublic(patched.isPublic)
        setPhotoAssetId(patched.photoAssetId)
        setPendingPhotoUnsaved(false)
        setFailure({
          ...classified,
          message: `매장 정보는 저장되었으나 최신 정보를 다시 불러오지 못했습니다. 새로고침해 확인해 주세요. ${classified.message}`,
        })
        return
      }
      const detail = saved.reloadedStore
      setStore(detail)
      setStoreContext(capturedContext)
      setName(detail.name)
      setDescription(detail.description ?? '')
      setCategoryCode(detail.categoryCode)
      setBaseRegionCode(detail.baseRegionCode ?? '')
      setIsPublic(detail.isPublic)
      setPhotoAssetId(detail.photoAssetId)
      setUploadedPhotoAsset(null)
      setPendingPhotoUnsaved(false)
      await reloadPhotoPreview(storeId, detail.photoAssetId, token, controller, seq, capturedContext)
      setFeedback('✓ 매장 정보를 저장했습니다.')
      refreshBackendOwnerStores()
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 정보 저장')
      if (classified.kind !== 'cancelled') {
        setFeedback('')
        if (isRevocationFailure(classified)) clearStoreSessionState()
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setSaving(false)
      }
    }
  }

  const removeStore = async () => {
    if (!storeId || !hasStoreAccess || deleting) return
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setDeleting(true)
    setConfirmDeleteOpen(false)
    setFailure(null)
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearStoreSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      await deleteOwnerManagedStore(storeId, token, undefined, controller.signal)
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      clearStoreSessionState()
      setFeedback('매장을 삭제했습니다.')
      refreshBackendOwnerStores()
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 삭제')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) clearStoreSessionState()
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setDeleting(false)
      }
    }
  }

  const visibleStore = storeContext === contextKey ? store : null
  const visiblePhotoPreview = storeContext === contextKey ? photoPreview : null
  const realCategories = filterRealCategories(categories)
  const hasUnsavedPhotoChange = Boolean(visibleStore && (pendingPhotoUnsaved || photoAssetId !== visibleStore.photoAssetId))
  const photoBadgeTone: 'green' | 'orange' | 'gray' = hasUnsavedPhotoChange
    ? 'orange'
    : visibleStore?.photoAssetId
      ? 'green'
      : 'gray'
  const photoBadgeLabel = hasUnsavedPhotoChange
    ? (photoAssetId ? '저장 필요' : '해제 미저장')
    : visibleStore?.photoAssetId
      ? '대표 사진 등록됨'
      : '미등록'

  return (
    <AppScreen eyebrow="MY TRUCK" title="매장 관리" subtitle="대표 사진과 매장 기본 정보를 최신 상태로 유지해 보세요.">
      {backendOwnerStores.length > 1 ? (
        <View style={styles.switcherWrap}>
          <View style={styles.rowBetween}>
            <Text style={styles.sectionLabel}>내 매장 ({backendOwnerStores.length})</Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="매장 정보 새로고침"
              disabled={!storeId || loading}
              onPress={() => { if (storeId) void loadStore(storeId) }}
              style={styles.refreshPill}
            >
              <MaterialCommunityIcons name="refresh" size={14} color={colors.orangeDark} />
              <Text style={styles.refreshText}>새로고침</Text>
            </Pressable>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.switcherTrack}>
            {backendOwnerStores.map((item) => {
              const selected = storeId === item.id
              return (
                <Pressable
                  key={item.id}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  onPress={() => setSelectedBackendStoreId(item.id)}
                  style={[styles.storePill, selected && styles.storePillActive]}
                >
                  <View style={[styles.storeDot, selected ? styles.storeDotActive : styles.storeDotIdle]} />
                  <Text numberOfLines={1} style={[styles.storePillText, selected && styles.storePillTextActive]}>{item.name}</Text>
                </Pressable>
              )
            })}
          </ScrollView>
        </View>
      ) : null}

      {loading ? <StatusView tone="loading" title="매장 정보를 불러오는 중이에요" description="등록된 매장 정보를 확인하고 있습니다." /> : null}

      {failure ? (
        <StatusView
          tone={isRevocationFailure(failure) ? 'locked' : 'error'}
          title={failureTitle(failure)}
          description={failure.message}
          actionLabel={failure.kind === 'auth' ? '다시 로그인' : '최신 정보 다시 조회'}
          onAction={failure.kind === 'auth' ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => { if (storeId) void loadStore(storeId) }}
        />
      ) : null}

      {visibleStore ? (
        <>
          <View style={styles.heroCard}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="매장 대표 사진 변경"
              disabled={uploadingPhoto || saving}
              style={styles.imageBox}
              onPress={() => void uploadStorePhoto()}
            >
              {visiblePhotoPreview && !previewError ? (
                <Image
                  key={`${storeId}:${photoAssetId ?? 'none'}:${previewRevision}`}
                  source={visiblePhotoPreview}
                  style={styles.image}
                  onError={() => {
                    previewRef.current?.clear()
                    setPhotoPreview(null)
                    setPreviewError(true)
                  }}
                />
              ) : (
                <Image source={require('../../assets/christmas/approved-pack/trucks/red_truck.png')} style={styles.image} />
              )}
              <View style={styles.heroScrim} />
              <View style={styles.heroTopRow}>
                <StatusBadge tone={photoBadgeTone} label={photoBadgeLabel} />
                <View style={styles.editBadge}>
                  <MaterialCommunityIcons name="camera-outline" size={16} color={colors.white} />
                  <Text style={styles.editText}>{uploadingPhoto ? '사진 저장 중…' : '사진 변경'}</Text>
                </View>
              </View>
              <View style={styles.heroBottomCopy}>
                <Text numberOfLines={1} style={styles.heroStoreName}>{name.trim() || visibleStore.name}</Text>
                <View style={styles.heroStatusRow}>
                  <View style={[styles.liveDot, isPublic && visibleStore.isPublicEligible ? styles.liveDotPublic : styles.liveDotPrivate]} />
                  <Text style={styles.heroStatusText}>
                    {isPublic
                      ? (visibleStore.isPublicEligible ? '소비자 화면에 공개 중' : '공개 설정됨 · 공개 승인 대기')
                      : '비공개 상태'} · 최근 수정 {formatKstDateTime(visibleStore.updatedAt)}
                  </Text>
                </View>
              </View>
            </Pressable>

            {photoAssetId && previewError ? (
              <Text style={styles.photoNotice}>대표 사진을 불러오지 못했습니다. 새로고침해 다시 확인해 주세요.</Text>
            ) : null}
            {uploadedPhotoAsset ? (
              <Text style={styles.photoNotice}>
                {hasUnsavedPhotoChange ? '업로드 완료 · 아래 저장 버튼을 눌러 반영해 주세요.' : `대표 사진 반영 완료 (${uploadedPhotoAsset.width}×${uploadedPhotoAsset.height})`}
              </Text>
            ) : null}
            {canRetryPhotoUpload || photoAssetId ? (
              <View style={styles.photoSubActions}>
                {canRetryPhotoUpload ? (
                  <Pressable
                    accessibilityRole="button"
                    disabled={uploadingPhoto || saving}
                    onPress={() => void retryStorePhotoUpload()}
                    style={styles.photoSubActionBtn}
                  >
                    <MaterialCommunityIcons name="refresh" size={15} color={colors.orangeDark} />
                    <Text style={styles.photoSubActionPrimary}>사진 업로드 다시 시도</Text>
                  </Pressable>
                ) : null}
                {photoAssetId ? (
                  <Pressable
                    accessibilityRole="button"
                    disabled={uploadingPhoto || saving}
                    onPress={() => {
                      photoUploadAttemptRef.current?.dispose()
                      photoUploadAttemptRef.current = null
                      setCanRetryPhotoUpload(false)
                      setPhotoAssetId(null)
                      setUploadedPhotoAsset(null)
                      setPendingPhotoUnsaved(true)
                      setFeedback('')
                      previewRef.current?.clear()
                      setPhotoPreview(null)
                      setPreviewError(false)
                      setPreviewRevision(prev => prev + 1)
                    }}
                    style={styles.photoSubActionBtn}
                  >
                    <MaterialCommunityIcons name="image-off-outline" size={15} color={colors.brownSoft} />
                    <Text style={styles.photoSubActionMuted}>대표 사진 해제</Text>
                  </Pressable>
                ) : null}
              </View>
            ) : null}
          </View>

          {permissionError ? (
            <View style={styles.permission}>
              <Text style={styles.error}>사진 라이브러리 권한이 거부되었습니다.</Text>
              <AppButton label="앱 설정 열기" variant="ghost" onPress={() => void Linking.openSettings()} />
            </View>
          ) : null}

          <View style={styles.sectionCard}>
            <Text style={styles.cardSectionTitle}>기본 정보</Text>
            <FormField label="상호명" value={name} onChangeText={(v) => { setName(v); setNameError('') }} maxLength={100} error={nameError} />
            <FormField
              label="매장 소개"
              optional
              multiline
              value={description}
              onChangeText={setDescription}
              maxLength={2000}
              helper={`${countGraphemes(description)}자 · 한 줄 요약은 ${LLM_AD_LIMITS.storeIntro}자 이내를 권장합니다.`}
            />
          </View>

          <View style={styles.sectionCard}>
            <Text style={styles.cardSectionTitle}>카테고리 · 영업 지역</Text>
            <View style={styles.fieldGroup}>
              <Text style={styles.fieldLabel}>대표 카테고리</Text>
              {realCategories.length > 0 ? (
                <View style={styles.chips}>
                  {realCategories.map(cat => (
                    <Chip key={cat.code} label={cat.name} selected={categoryCode === cat.code} onPress={() => setCategoryCode(cat.code)} />
                  ))}
                </View>
              ) : (
                <Text style={styles.metaHint}>등록 가능한 카테고리 목록이 준비되면 여기에서 변경할 수 있어요.</Text>
              )}
            </View>
            <View style={styles.hairline} />
            <RegionCascadePicker
              regions={regions}
              value={baseRegionCode}
              onChange={setBaseRegionCode}
              label="대표 영업 지역"
              helper="시/도와 시/군/구를 순서대로 선택해 주세요."
              disabled={saving || uploadingPhoto}
              loading={regionsLoading}
              error={regionsError}
              onRetry={() => { if (storeId) void loadStore(storeId) }}
            />
          </View>

          <View style={styles.sectionCard}>
            <View style={styles.rowBetween}>
              <Text style={styles.cardSectionTitle}>매장 공개 설정</Text>
              <StatusBadge tone={visibleStore.isPublicEligible ? 'green' : 'gray'} label={visibleStore.isPublicEligible ? '공개 조건 충족' : '공개 조건 미충족'} />
            </View>
            <View style={styles.segmentWrap}>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: isPublic }}
                onPress={() => setIsPublic(true)}
                style={[styles.segmentBtn, isPublic && styles.segmentBtnActive]}
              >
                <Text style={[styles.segmentText, isPublic && styles.segmentTextActive]}>공개</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: !isPublic }}
                onPress={() => setIsPublic(false)}
                style={[styles.segmentBtn, !isPublic && styles.segmentBtnActive]}
              >
                <Text style={[styles.segmentText, !isPublic && styles.segmentTextActive]}>비공개</Text>
              </Pressable>
            </View>
            <Text style={styles.metaHint}>
              {!isPublic
                ? '비공개 상태에서는 점주 화면에서만 매장을 확인할 수 있어요.'
                : visibleStore.isPublicEligible
                  ? '공개 상태에서는 소비자 지도와 검색 결과에 매장이 노출돼요.'
                  : '공개로 설정되어 있지만 시스템 공개 승인(is_public_eligible)이 아직 완료되지 않았어요. 매장 기본 정보와 대표 영업 지역을 저장한 뒤 운영 공개 승인이 완료되면 소비자 지도에 노출돼요.'}
            </Text>
          </View>

          {feedback ? (
            <View style={styles.feedbackBanner}>
              <MaterialCommunityIcons name="check-circle" size={16} color={colors.green} />
              <Text accessibilityRole="alert" style={styles.saved}>{feedback}</Text>
            </View>
          ) : null}

          <View style={styles.bottomActions}>
            <AppButton loading={saving} disabled={saving || deleting || uploadingPhoto} label={saving ? '저장 중…' : '변경 내용 저장'} onPress={() => void saveStore()} />
            <Pressable
              accessibilityRole="button"
              disabled={saving || deleting || uploadingPhoto}
              onPress={() => setConfirmDeleteOpen(true)}
              style={styles.deleteLink}
            >
              <Text style={styles.deleteLinkText}>매장 삭제</Text>
            </Pressable>
          </View>
        </>
      ) : null}

      <ConfirmModal
        visible={confirmDeleteOpen}
        danger
        title="매장을 삭제할까요?"
        description="삭제된 매장 정보는 되돌릴 수 없습니다. 삭제 전 다시 한 번 확인해 주세요."
        confirmLabel="매장 삭제"
        onCancel={() => setConfirmDeleteOpen(false)}
        onConfirm={() => void removeStore()}
      />
    </AppScreen>
  )
}

function MockTruckManagementScreen() {
  const [imageUri, setImageUri] = useState<string | null>(null)
  const [deleted, setDeleted] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [name, setName] = useState('행복 붕어빵 트럭')
  const [description, setDescription] = useState('겉은 바삭하고 속은 촉촉한 붕어빵을 만나요!')
  const [category, setCategory] = useState('분식')
  const [area, setArea] = useState('서울 성동구')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved'>('idle')
  const saveLockRef = useRef(false)
  const [saveFailed, setSaveFailed] = useState(false)
  const [uploadState, setUploadState] = useState<'idle' | 'uploading' | 'failed'>('idle')
  const [permissionError, setPermissionError] = useState(false)
  const [errors, setErrors] = useState({ name: '', description: '', area: '' })

  const pickImage = async () => {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (!permission.granted) { setPermissionError(true); return }
    setUploadState('uploading')
    const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], allowsEditing: true, aspect: [4, 3], quality: 0.8 })
    if (!result.canceled) setImageUri(result.assets[0]?.uri ?? null)
    setUploadState('idle')
  }

  const save = async () => {
    Keyboard.dismiss()
    if (saveLockRef.current || saveState === 'saving') return
    const trimmedDescription = description.trim()
    const next = {
      name: name.trim() ? '' : '상호명을 입력해 주세요.',
      description: !trimmedDescription
        ? '한 줄 소개를 입력해 주세요.'
        : countGraphemes(trimmedDescription) > LLM_AD_LIMITS.storeIntro
          ? `한 줄 소개는 최대 ${LLM_AD_LIMITS.storeIntro}자 이내로 입력해 주세요.`
          : '',
      area: area.trim() ? '' : '대표 영업 지역을 입력해 주세요.',
    }
    setErrors(next)
    if (next.name || next.description || next.area) return
    saveLockRef.current = true
    setSaveFailed(false)
    setSaveState('saving')
    await new Promise((resolve) => setTimeout(resolve, 450))
    saveLockRef.current = false
    setSaveState('saved')
  }

  return (
    <AppScreen eyebrow="OWNER / MY TRUCK" title="매장·푸드트럭 관리" subtitle="매장 대표 정보를 미리 편집해 보세요.">
      <Text style={styles.info}>개발용 매장 미리보기입니다. 실제 매장 등록·변경·삭제와 공개 정보에 반영되지 않습니다.</Text>
      {deleted ? <AppCard><Text style={styles.info}>이 화면의 매장 미리보기를 삭제했습니다.</Text><AppButton label="미리보기 다시 만들기" onPress={() => setDeleted(false)} /></AppCard> : <>
      <Pressable style={styles.imageBox} onPress={pickImage}>
        <Image source={imageUri ? { uri: imageUri } : require('../../assets/christmas/approved-pack/trucks/red_truck.png')} style={styles.image} />
        <View style={styles.editBadge}><MaterialCommunityIcons name="camera" size={20} color={colors.white} /><Text style={styles.editText}>사진 변경</Text></View>
      </Pressable>
      {uploadState === 'uploading' ? <Text style={styles.info}>이미지 준비 중…</Text> : null}{uploadState === 'failed' ? <Text style={styles.error}>이미지 업로드에 실패했습니다. 다시 선택해 주세요.</Text> : null}{permissionError ? <View style={styles.permission}><Text style={styles.error}>사진 권한이 거부되었습니다.</Text><AppButton label="앱 설정 열기" variant="ghost" onPress={() => void Linking.openSettings()} /></View> : null}
      <AppCard style={styles.form}>
        <FormField label="상호명" value={name} onChangeText={setName} error={errors.name} />
        <View><Text style={styles.fieldLabel}>대표 카테고리</Text><View style={styles.chips}>{['한식', '분식', '디저트', '음료'].map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => { setCategory(item); setSaveState('idle') }} />)}</View></View>
        <FormField label="한 줄 소개" value={description} onChangeText={setDescription} multiline maxLength={LLM_AD_LIMITS.storeIntro} helper={`${countGraphemes(description)}/${LLM_AD_LIMITS.storeIntro}자 · LLM 한 줄 소개 50자 계약 기준 (공개 설명 DB 최대 2000자)`} error={errors.description} />
        <FormField label="대표 영업 지역" value={area} onChangeText={setArea} error={errors.area} helper="영업 지역을 직접 입력해 주세요." />
      </AppCard>
      {saveState === 'saved' ? <Text style={styles.saved}>✓ 이 화면의 미리보기에 반영했습니다.</Text> : null}{saveFailed ? <Text style={styles.error}>저장에 실패했습니다. 입력 내용은 유지됩니다.</Text> : null}
      <AppButton loading={saveState === 'saving'} disabled={saveState === 'saving'} label="변경 내용 저장" onPress={() => void save()} />
      <AppButton variant="ghost" label="매장 미리보기 삭제" onPress={() => setConfirmDelete(true)} />
      <ConfirmModal visible={confirmDelete} danger title="매장 미리보기를 삭제할까요?" description="실제 매장 데이터는 삭제되지 않습니다." confirmLabel="삭제" onCancel={() => setConfirmDelete(false)} onConfirm={() => { setDeleted(true); setConfirmDelete(false) }} />
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <View style={styles.dev}><AppButton style={styles.devButton} label="업로드 실패" variant="ghost" onPress={() => setUploadState('failed')} /><AppButton style={styles.devButton} label="저장 실패" variant="ghost" onPress={() => { setSaveState('idle'); setSaveFailed(true) }} /></View> : null}
      </>}
    </AppScreen>
  )
}

export function TruckManagementScreen() {
  const { ownerApiMode } = useAppState()
  return ownerApiMode === 'backend' ? <BackendTruckManagementScreen /> : <MockTruckManagementScreen />
}

const styles = StyleSheet.create({
  switcherWrap: { gap: spacing.sm },
  sectionLabel: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.xs },
  refreshPill: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 5, borderRadius: radius.pill, backgroundColor: '#FFF0E2' },
  refreshText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },
  switcherTrack: { gap: 8, paddingVertical: 2 },
  storePill: { flexDirection: 'row', alignItems: 'center', gap: 7, maxWidth: 210, paddingHorizontal: 14, paddingVertical: 10, borderRadius: radius.pill, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 8, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  storePillActive: { backgroundColor: colors.brown },
  storeDot: { width: 7, height: 7, borderRadius: 4 },
  storeDotIdle: { backgroundColor: '#D8C7B8' },
  storeDotActive: { backgroundColor: colors.orange },
  storePillText: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  storePillTextActive: { color: colors.white },

  heroCard: { overflow: 'hidden', borderRadius: 24, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.08, shadowRadius: 16, shadowOffset: { width: 0, height: 6 }, elevation: 3 },
  imageBox: { height: 224, overflow: 'hidden', backgroundColor: '#FFE6CB', justifyContent: 'space-between' },
  image: { ...StyleSheet.absoluteFill, width: '100%', height: '100%', resizeMode: 'cover' },
  heroScrim: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(28, 18, 12, 0.34)' },
  heroTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', padding: 14 },
  editBadge: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 12, paddingVertical: 7, borderRadius: radius.pill, backgroundColor: 'rgba(38, 25, 18, 0.76)' },
  editText: { color: colors.white, fontSize: 11, fontWeight: '800' },
  heroBottomCopy: { paddingHorizontal: 16, paddingBottom: 15, gap: 4 },
  heroStoreName: { color: '#FFFFFF', fontSize: 20, fontWeight: '900', letterSpacing: -0.4, textShadowColor: 'rgba(0,0,0,0.35)', textShadowOffset: { width: 0, height: 1 }, textShadowRadius: 4 },
  heroStatusRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  liveDot: { width: 7, height: 7, borderRadius: 4 },
  liveDotPublic: { backgroundColor: '#98D964' },
  liveDotPrivate: { backgroundColor: '#E0C7B5' },
  heroStatusText: { color: 'rgba(255,255,255,0.9)', fontSize: 11, fontWeight: '700' },
  photoNotice: { color: colors.brownSoft, paddingHorizontal: 16, paddingTop: 10, paddingBottom: 6, fontSize: 11, lineHeight: 16 },
  photoSubActions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 14, paddingVertical: 11, borderTopWidth: 1, borderTopColor: '#F3E9DF' },
  photoSubActionBtn: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 4, paddingHorizontal: 4 },
  photoSubActionPrimary: { color: colors.orangeDark, fontSize: 12, fontWeight: '800' },
  photoSubActionMuted: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },

  sectionCard: { gap: spacing.md, padding: 18, borderRadius: 22, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 },
  cardSectionTitle: { color: colors.brown, fontSize: 15, fontWeight: '900', letterSpacing: -0.3 },
  fieldGroup: { gap: spacing.sm },
  hairline: { height: 1, backgroundColor: '#F3E9DF' },
  form: { gap: spacing.lg },
  fieldLabel: { color: colors.brownSoft, fontSize: 12, fontWeight: '800' },
  segmentWrap: { flexDirection: 'row', padding: 4, borderRadius: 14, backgroundColor: '#F5EDE4', gap: 4 },
  segmentBtn: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 10, borderRadius: 11 },
  segmentBtnActive: { backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.08, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  segmentText: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },
  segmentTextActive: { color: colors.brown, fontWeight: '900' },
  metaHint: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  feedbackBanner: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, paddingVertical: 10, paddingHorizontal: 14, borderRadius: 14, backgroundColor: '#EEF7E7' },
  saved: { color: colors.green, fontSize: 12, fontWeight: '800' },
  bottomActions: { gap: spacing.sm },
  deleteLink: { alignItems: 'center', paddingVertical: 12 },
  deleteLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  error: { color: colors.danger, fontSize: 11, lineHeight: 17, textAlign: 'center' },
  info: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' },
  permission: { gap: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: '#FFF1EF' },
  dev: { flexDirection: 'row', gap: spacing.sm },
  devButton: { flex: 1 },
})
