import { MaterialCommunityIcons } from '@expo/vector-icons'
import * as Crypto from 'expo-crypto'
import * as ImagePicker from 'expo-image-picker'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Platform, Pressable, StyleSheet, Switch, Text, View } from 'react-native'

import {
  classifyOwnerManagementError,
  createOwnerManagedMenu,
  createOwnerManagedSession,
  deleteOwnerManagedMenu,
  deleteOwnerManagedSession,
  deleteOwnerManagedStore,
  getOwnerManagedStore,
  listOwnerManagedMenus,
  listOwnerManagedSessions,
  patchOwnerManagedMenu,
  patchOwnerManagedSession,
  patchOwnerManagedStore,
  type ManagedMenu,
  type ManagedSession,
  type ManagedSessionStatus,
  type ManagedStore,
  type OwnerManagementFailure,
  type OwnerSourceAsset,
  type OwnerSourceAssetImageSource,
  type PublicCategoryItem,
  type PublicRegionItem,
} from '../../api/ownerManagement'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import {
  CalendarDatePickerModal,
  formatKoreanDateLabel,
  WheelTimePickerModal,
} from '../../components/owner/DateTimePickerModals'
import { RegionCascadePicker } from '../../components/owner/RegionCascadePicker'
import { ScheduleLocationPickerModal } from '../../components/owner/ScheduleLocationPickerModal'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import {
  fetchAllPublicCategories,
  fetchAllPublicRegions,
  filterRealCategories,
  resolveRegionSelection,
} from '../../features/ownerApi/catalogHelpers'
import { countGraphemes, LLM_AD_LIMITS } from '../../features/advertising/validation'
import {
  describeMenuUnavailability,
  describeSessionUnavailability,
  formatKstDateTime,
  formatKstSessionRange,
} from '../../features/ownerApi/adFlow'
import {
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  createSourceAssetPreviewMapController,
  readAndNormalizePickedPhoto,
  registerAndPersistStorePhoto,
  saveStoreAndReloadDetail,
  type ManagedPreviewController,
  type ManagedPreviewMapController,
  type PreparedJpegUploadAttempt,
} from '../../features/ownerApi/sourceJpegPicker'
import type { PreparedSourceJpeg } from '../../features/ownerApi/sourceJpegNormalizer'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type StoreProps = NativeStackScreenProps<RootStackParamList, 'BackendStoreManagement'>
type MenuProps = NativeStackScreenProps<RootStackParamList, 'BackendMenuManagement'>
type ScheduleProps = NativeStackScreenProps<RootStackParamList, 'BackendScheduleManagement'>

const PAGE_LIMIT = 20

function isRevocationFailure(failure: OwnerManagementFailure | null): boolean {
  return Boolean(failure && (failure.kind === 'auth' || failure.kind === 'forbidden' || failure.kind === 'not-found'))
}

function mergeById<T extends { id: string }>(prev: readonly T[], incoming: readonly T[]): T[] {
  const seen = new Set(prev.map(item => item.id))
  const next = [...prev]
  for (const item of incoming) {
    if (!seen.has(item.id)) {
      seen.add(item.id)
      next.push(item)
    }
  }
  return next
}

function buildKstIso(dateStr: string, timeStr: string): string | null {
  const dateTrimmed = dateStr.trim()
  const timeTrimmed = timeStr.trim()
  if (!/^\d{4}-\d{2}-\d{2}$/u.test(dateTrimmed) || !/^([01]\d|2[0-3]):[0-5]\d$/u.test(timeTrimmed)) {
    return null
  }
  const iso = `${dateTrimmed}T${timeTrimmed}:00+09:00`
  const parsed = Date.parse(iso)
  if (!Number.isFinite(parsed)) return null
  const [y, m, d] = dateTrimmed.split('-').map(Number)
  const check = new Date(Date.UTC(y!, m! - 1, d!))
  if (check.getUTCFullYear() !== y || check.getUTCMonth() + 1 !== m || check.getUTCDate() !== d) return null
  return iso
}

function extractKstDateAndTime(iso: string): { date: string; time: string } {
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return { date: '', time: '' }
  const shifted = new Date(ms + 9 * 60 * 60 * 1000)
  const y = shifted.getUTCFullYear()
  const m = String(shifted.getUTCMonth() + 1).padStart(2, '0')
  const d = String(shifted.getUTCDate()).padStart(2, '0')
  const hh = String(shifted.getUTCHours()).padStart(2, '0')
  const mm = String(shifted.getUTCMinutes()).padStart(2, '0')
  return { date: `${y}-${m}-${d}`, time: `${hh}:${mm}` }
}

function failureTitle(failure: OwnerManagementFailure, resourceLabel: string): string {
  if (failure.kind === 'auth') return '로그인이 만료되었어요 (401)'
  if (failure.kind === 'forbidden') return `${resourceLabel} 접근 권한이 없어요 (403)`
  if (failure.kind === 'not-found') return `${resourceLabel}을(를) 찾을 수 없어요 (404)`
  if (failure.kind === 'conflict') return `${resourceLabel} 충돌이 발생했어요 (409)`
  if (failure.kind === 'unavailable') return `${resourceLabel} 서비스 일시 불가 (503)`
  return `${resourceLabel} 요청에 실패했어요`
}

async function pickAndNormalizeJpeg(
  signal?: AbortSignal,
): Promise<{ prepared: PreparedSourceJpeg } | { cancelled: true } | { error: string; httpStatus?: number } | null> {
  const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
  if (!permission.granted) {
    return { error: '사진 라이브러리 권한이 필요합니다.' }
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

export function BackendStoreManagementScreen({ navigation, route }: StoreProps) {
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
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (selectedBackendStoreId && backendOwnerStores.some(s => s.id === selectedBackendStoreId)
        ? selectedBackendStoreId
        : (backendOwnerStores[0]?.id ?? '')),
  )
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

  useEffect(() => {
    if (backendOwnerStores.length === 0) {
      setStoreId('')
      return
    }
    if (!storeId || !backendOwnerStores.some(s => s.id === storeId)) {
      setStoreId(backendOwnerStores[0]?.id ?? '')
    }
  }, [backendOwnerStores, storeId])

  const loadStore = async (targetStoreId: string) => {
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setLoading(true)
    setRegionsLoading(true)
    setRegionsError(null)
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
      const [detail, catItems, regionOutcome] = await Promise.all([
        getOwnerManagedStore(targetStoreId, token, undefined, controller.signal),
        fetchAllPublicCategories(controller.signal).catch(() => []),
        fetchAllPublicRegions(controller.signal).then(
          items => ({ ok: true as const, items }),
          error => ({ ok: false as const, error }),
        ),
      ])
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setStore(detail)
      setStoreContext(capturedContext)
      setCategories(catItems)
      if (regionOutcome.ok) {
        setRegions(regionOutcome.items)
        setRegionsError(null)
      } else {
        setRegions([])
        const classifiedRegionError = classifyOwnerManagementError(regionOutcome.error, '행정구역 목록')
        setRegionsError(classifiedRegionError.message)
      }
      setName(detail.name)
      setDescription(detail.description ?? '')
      setCategoryCode(detail.categoryCode)
      setBaseRegionCode(detail.baseRegionCode ?? '')
      setIsPublic(detail.isPublic)
      setPhotoAssetId(detail.photoAssetId)
      setUploadedPhotoAsset(null)
      setPendingPhotoUnsaved(false)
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
        setRegionsLoading(false)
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
        setFeedback(`대표 사진을 저장하고 최신 매장 정보를 확인했습니다 (${registration.uploadedAsset.width}×${registration.uploadedAsset.height}).`)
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
          message: `사진 업로드는 완료되었으나 매장 대표 사진 저장에 실패하여 아직 반영되지 않았습니다. ${classified.message}`,
        })
        await reloadPhotoPreview(storeId, registration.uploadedAsset.id, token, controller, seq, capturedContext)
        return
      }

      if (registration.status === 'detail-reload-failed') {
        const classified = classifyOwnerManagementError(registration.error, '매장 상세 재조회')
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
          message: `매장 대표 사진 저장은 완료되었으나 최신 매장 정보를 다시 불러오지 못했습니다. 새로고침으로 확인해 주세요. ${classified.message}`,
        })
        return
      }

      // store-save-mismatch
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
        message: '사진 업로드는 완료되었으나 다시 불러온 매장 정보에 반영되지 않았습니다. 최신 정보를 확인한 뒤 다시 저장해 주세요.',
      })
      await reloadPhotoPreview(storeId, reloaded.photoAssetId, token, controller, seq, capturedContext)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 원본 사진')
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
    if (!storeId || !hasStoreAccess || uploadingPhoto) return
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
      setFailure({ kind: 'validation', fields: ['name'], message: '상호명을 입력해 주세요.' })
      return
    }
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
        const classified = classifyOwnerManagementError(saved.error, '매장 상세 재조회')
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
          message: `매장 정보는 저장되었으나 최신 상세 재조회에 실패했습니다. 새로고침해 확인해 주세요. ${classified.message}`,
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
      setFeedback('매장 정보를 저장했습니다.')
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
  const hasUnsavedPhotoChange = Boolean(visibleStore && (pendingPhotoUnsaved || photoAssetId !== visibleStore.photoAssetId))
  const photoBadgeTone: 'green' | 'orange' | 'gray' = hasUnsavedPhotoChange
    ? 'orange'
    : visibleStore?.photoAssetId
      ? 'green'
      : 'gray'
  const photoBadgeLabel = hasUnsavedPhotoChange
    ? (photoAssetId ? '저장 미완료' : '해제 미저장')
    : visibleStore?.photoAssetId
      ? '등록됨'
      : '미등록'

  return (
    <AppScreen eyebrow="OWNER · STORE" title="매장 관리" subtitle="매장 정보와 공개 여부, 대표 사진을 관리합니다.">
      <AppCard style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>관리할 매장 선택</Text>
          <AppButton variant="ghost" label="새로고침" style={styles.smallBtn} disabled={!storeId || loading} onPress={() => { if (storeId) void loadStore(storeId) }} />
        </View>
        {backendOwnerStores.map(item => (
          <Pressable
            key={item.id}
            accessibilityRole="button"
            accessibilityState={{ selected: storeId === item.id }}
            onPress={() => {
              setStoreId(item.id)
              setSelectedBackendStoreId(item.id)
            }}
            style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}
          >
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="매장 상세 불러오는 중" description="매장 정보를 불러오고 있습니다." /> : null}

      {failure ? (
        <StatusView
          tone={isRevocationFailure(failure) ? 'locked' : 'error'}
          title={failureTitle(failure, '매장 정보')}
          description={failure.message}
          actionLabel={failure.kind === 'auth' ? '다시 로그인' : '최신 정보 다시 조회'}
          onAction={failure.kind === 'auth' ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => { if (storeId) void loadStore(storeId) }}
        />
      ) : null}

      {visibleStore ? (
        <>
          <AppCard style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.heading}>매장 대표 사진</Text>
              <StatusBadge tone={photoBadgeTone} label={photoBadgeLabel} />
            </View>
            {visiblePhotoPreview && !previewError ? (
              <Image
                key={`${storeId}:${photoAssetId ?? 'none'}:${previewRevision}`}
                source={visiblePhotoPreview}
                style={styles.previewImage}
                onError={() => {
                  previewRef.current?.clear()
                  setPhotoPreview(null)
                  setPreviewError(true)
                }}
              />
            ) : photoAssetId && previewError ? (
              <Text style={styles.small}>대표 사진을 불러오지 못했습니다. 새로고침해 다시 확인해 주세요.</Text>
            ) : null}
            {uploadedPhotoAsset ? (
              <Text style={styles.small}>
                {hasUnsavedPhotoChange ? '업로드됨 (저장 필요)' : '저장 완료'} · {uploadedPhotoAsset.width}×{uploadedPhotoAsset.height} · {(uploadedPhotoAsset.byteLength / 1024).toFixed(1)}KB
              </Text>
            ) : null}
            <View style={styles.rowActions}>
              <AppButton style={styles.halfBtn} variant="secondary" label={uploadingPhoto ? '사진 저장 중…' : '대표 사진 선택 및 저장'} loading={uploadingPhoto} disabled={uploadingPhoto || saving} onPress={() => void uploadStorePhoto()} />
              {canRetryPhotoUpload ? <AppButton style={styles.halfBtn} variant="ghost" label="다시 시도" disabled={uploadingPhoto || saving} onPress={() => void retryStorePhotoUpload()} /> : null}
              {photoAssetId ? <AppButton style={styles.halfBtn} variant="ghost" label="사진 해제" disabled={uploadingPhoto || saving} onPress={() => { photoUploadAttemptRef.current?.dispose(); photoUploadAttemptRef.current = null; setCanRetryPhotoUpload(false); setPhotoAssetId(null); setUploadedPhotoAsset(null); setPendingPhotoUnsaved(true); setFeedback(''); previewRef.current?.clear(); setPhotoPreview(null); setPreviewError(false); setPreviewRevision(prev => prev + 1) }} /> : null}
            </View>
            <Text style={styles.small}>선택한 사진은 자동으로 방향과 크기를 맞춰 대표 사진으로 저장됩니다.</Text>
          </AppCard>

          <AppCard style={styles.card}>
            <FormField label="상호명" value={name} onChangeText={setName} maxLength={100} />
            <FormField
              label="매장 소개"
              optional
              multiline
              value={description}
              onChangeText={setDescription}
              maxLength={2000}
              helper={`${countGraphemes(description)}자 · 최대 2000자 (광고 요약 권장 ${LLM_AD_LIMITS.storeIntro}자 이내)`}
            />
            <View style={styles.chipBlock}>
              <Text style={styles.subHeading}>대표 카테고리</Text>
              {filterRealCategories(categories).length > 0 ? (
                <View style={styles.chips}>
                  {filterRealCategories(categories).map(cat => (
                    <Chip key={cat.code} label={cat.name} selected={categoryCode === cat.code} onPress={() => setCategoryCode(cat.code)} />
                  ))}
                </View>
              ) : (
                <Text style={styles.small}>등록 가능한 카테고리 목록이 준비되면 여기에서 변경할 수 있어요.</Text>
              )}
            </View>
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
            <View style={styles.chipBlock}>
              <Text style={styles.subHeading}>공개 설정</Text>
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
              <Text style={styles.small}>
                공개 가능 상태: {visibleStore.isPublicEligible ? '공개 가능' : '공개 승인 대기 (운영 검증 필요)'} · 최종 수정 {formatKstDateTime(visibleStore.updatedAt)}
              </Text>
              {!visibleStore.isPublicEligible ? (
                <Text style={styles.small}>
                  매장 기본 정보·대표 영업 지역 저장과 공개 설정 후 운영 공개 승인(is_public_eligible)이 완료되면 소비자 지도에 노출돼요.
                </Text>
              ) : null}
            </View>
          </AppCard>

          {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

          <AppButton label={saving ? '저장 중…' : '매장 정보 저장'} loading={saving} disabled={saving || deleting} onPress={() => void saveStore()} />
          <AppButton variant="ghost" label="매장 삭제" disabled={saving || deleting} onPress={() => setConfirmDeleteOpen(true)} />
        </>
      ) : null}

      <ConfirmModal
        visible={confirmDeleteOpen}
        danger
        title="매장을 삭제할까요?"
        description="삭제한 매장 정보는 되돌릴 수 없습니다. 삭제 전 신중하게 확인해 주세요."
        confirmLabel="매장 삭제"
        onCancel={() => setConfirmDeleteOpen(false)}
        onConfirm={() => void removeStore()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
  )
}

export function BackendMenuManagementScreen({ navigation, route }: MenuProps) {
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (selectedBackendStoreId && backendOwnerStores.some(s => s.id === selectedBackendStoreId)
        ? selectedBackendStoreId
        : (backendOwnerStores[0]?.id ?? '')),
  )
  const selectedSummary = backendOwnerStores.find(s => s.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedSummary)
  const contextKey = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)
  const menuPhotoAttemptRef = useRef<PreparedJpegUploadAttempt | null>(null)
  const menuListPreviewRef = useRef<ManagedPreviewMapController | null>(null)
  const editorPreviewRef = useRef<ManagedPreviewController | null>(null)
  const [canRetryMenuPhoto, setCanRetryMenuPhoto] = useState(false)

  const [menus, setMenus] = useState<ManagedMenu[]>([])
  const [menusContext, setMenusContext] = useState('')
  const [menuPreviews, setMenuPreviews] = useState<Record<string, OwnerSourceAssetImageSource>>({})
  const [editorPhotoPreview, setEditorPhotoPreview] = useState<OwnerSourceAssetImageSource | null>(null)
  const [editorPreviewError, setEditorPreviewError] = useState(false)
  const [previewRevision, setPreviewRevision] = useState(0)
  const [nextAfter, setNextAfter] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [saving, setSaving] = useState(false)
  const [uploadingPhoto, setUploadingPhoto] = useState(false)
  const [failure, setFailure] = useState<OwnerManagementFailure | null>(null)
  const [feedback, setFeedback] = useState('')

  const [editingMenu, setEditingMenu] = useState<ManagedMenu | 'new' | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ManagedMenu | null>(null)
  const [name, setName] = useState('')
  const [price, setPrice] = useState('')
  const [description, setDescription] = useState('')
  const [isSelling, setIsSelling] = useState(true)
  const [isSoldOut, setIsSoldOut] = useState(false)
  const [isPublic, setIsPublic] = useState(true)
  const [isFeatured, setIsFeatured] = useState(false)
  const [displayOrder, setDisplayOrder] = useState('0')
  const [imageAssetId, setImageAssetId] = useState<string | null>(null)
  const [createIdempotencyKey, setCreateIdempotencyKey] = useState('')

  const clearMenuSessionState = () => {
    menuListPreviewRef.current?.clear()
    editorPreviewRef.current?.clear()
    setMenuPreviews({})
    setEditorPhotoPreview(null)
    setEditorPreviewError(false)
    setPreviewRevision(prev => prev + 1)
    setMenus([])
    setMenusContext('')
    setNextAfter(null)
    setLoaded(false)
    setEditingMenu(null)
    setDeleteTarget(null)
    setImageAssetId(null)
    setFeedback('')
  }

  const syncMenuListPreviews = async (
    targetStoreId: string,
    targetMenus: readonly ManagedMenu[],
    token: string,
    controller: AbortController,
    seq: number,
    capturedContext: string,
    forceReload = false,
  ) => {
    if (!menuListPreviewRef.current) menuListPreviewRef.current = createSourceAssetPreviewMapController(Platform.OS === 'web')
    const nextSources = await menuListPreviewRef.current.sync(
      targetStoreId,
      targetMenus.map(item => ({ key: item.id, assetId: item.imageAssetId })),
      token,
      { forceReload },
    )
    if (!controller.signal.aborted && seq === seqRef.current && contextRef.current === capturedContext) {
      setMenuPreviews(nextSources)
      setPreviewRevision(prev => prev + 1)
    }
  }

  const loadEditorPreview = async (
    targetStoreId: string,
    targetAssetId: string | null,
    token: string,
    capturedContext: string,
  ) => {
    editorPreviewRef.current?.clear()
    setEditorPhotoPreview(null)
    setEditorPreviewError(false)
    setPreviewRevision(prev => prev + 1)
    if (!targetAssetId) return
    if (!editorPreviewRef.current) editorPreviewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
    const preview = await editorPreviewRef.current.load(targetStoreId, targetAssetId, token)
    if (contextRef.current === capturedContext) {
      setEditorPhotoPreview(preview)
      setEditorPreviewError(preview === null)
      setPreviewRevision(prev => prev + 1)
    }
  }

  useEffect(() => {
    if (backendOwnerStores.length === 0) { setStoreId(''); return }
    if (!storeId || !backendOwnerStores.some(s => s.id === storeId)) setStoreId(backendOwnerStores[0]?.id ?? '')
  }, [backendOwnerStores, storeId])

  const loadMenus = async (targetStoreId: string, after?: string) => {
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    const isAppend = after !== undefined
    if (isAppend) setLoadingMore(true)
    else { setLoading(true); setFailure(null) }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearMenuSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const page = await listOwnerManagedMenus(targetStoreId, token, { limit: PAGE_LIMIT, after, signal: controller.signal })
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setFailure(null)
      setLoaded(true)
      setMenusContext(capturedContext)
      setNextAfter(page.nextAfter)
      const nextMenus = isAppend ? mergeById(menus, page.items) : [...page.items]
      setMenus(nextMenus)
      await syncMenuListPreviews(targetStoreId, nextMenus, token, controller, seq, capturedContext, !isAppend)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 목록')
      if (classified.kind === 'cancelled') return
      if (isRevocationFailure(classified)) { clearMenuSessionState() }
      setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false); setLoadingMore(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort(); abortRef.current = null
    seqRef.current += 1
    clearMenuSessionState()
    setFailure(null)
    menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null; setCanRetryMenuPhoto(false)
    if (hasStoreAccess && storeId) void loadMenus(storeId)
    return () => {
      abortRef.current?.abort(); abortRef.current = null; seqRef.current += 1
      menuListPreviewRef.current?.clear()
      editorPreviewRef.current?.clear()
      menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const openEditor = (target?: ManagedMenu) => {
    setFailure(null)
    setFeedback('')
    editorPreviewRef.current?.clear()
    setEditorPhotoPreview(null)
    setEditorPreviewError(false)
    if (target) {
      setEditingMenu(target)
      setName(target.name)
      setPrice(target.price === null ? '' : String(target.price))
      setDescription(target.description ?? '')
      setIsSelling(target.isSelling)
      setIsSoldOut(target.isSoldOut)
      setIsPublic(target.isPublic)
      setIsFeatured(target.isFeatured)
      setDisplayOrder(String(target.displayOrder))
      setImageAssetId(target.imageAssetId)
      setCreateIdempotencyKey('')
      if (target.imageAssetId && storeId) {
        const capturedContext = contextRef.current
        void getAccessToken().then((token) => {
          if (!token || contextRef.current !== capturedContext) return
          void loadEditorPreview(storeId, target.imageAssetId, token, capturedContext)
        })
      }
    } else {
      setEditingMenu('new')
      setName(''); setPrice(''); setDescription('')
      setIsSelling(true); setIsSoldOut(false); setIsPublic(true); setIsFeatured(false)
      setDisplayOrder(String(menus.length))
      setImageAssetId(null)
      setCreateIdempotencyKey(`menu-create:${Crypto.randomUUID()}`)
    }
  }

  const executeMenuPhotoAttempt = async (attempt: PreparedJpegUploadAttempt) => {
    if (!storeId || !hasStoreAccess || uploadingPhoto) return
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setUploadingPhoto(true); setFailure(null); setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearMenuSessionState()
        setCanRetryMenuPhoto(attempt.hasPreservedBytes)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const uploaded = await attempt.upload(token, { signal: controller.signal })
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setImageAssetId(uploaded.item.id)
      setCanRetryMenuPhoto(false)
      menuPhotoAttemptRef.current = null
      await loadEditorPreview(storeId, uploaded.item.id, token, capturedContext)
      setFeedback(`메뉴 사진 업로드 완료 (${uploaded.item.width}×${uploaded.item.height}). [저장]을 눌러 메뉴에 반영하세요.`)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 사진 업로드')
      if (classified.kind !== 'cancelled') {
        setFeedback('')
        if (classified.backendCode === 'SOURCE_UPLOAD_EXPIRED' && attempt.hasPreservedBytes) {
          attempt.rotateKeyForExpiredReservation(`menu-photo:${Crypto.randomUUID()}`)
        }
        if (isRevocationFailure(classified)) {
          clearMenuSessionState()
          if (classified.kind === 'forbidden' || classified.kind === 'not-found') {
            attempt.dispose()
            if (menuPhotoAttemptRef.current === attempt) menuPhotoAttemptRef.current = null
          }
        }
        setCanRetryMenuPhoto(attempt.hasPreservedBytes)
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setUploadingPhoto(false) }
    }
  }

  const uploadMenuPhoto = async () => {
    if (!storeId || !hasStoreAccess || uploadingPhoto) return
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
    if ('error' in picked) {
      setFailure({ kind: 'validation', httpStatus: picked.httpStatus ?? 422, fields: ['file'], message: picked.error })
      return
    }
    menuPhotoAttemptRef.current?.dispose()
    const attempt = createPreparedJpegUploadAttempt(storeId, picked.prepared, `menu-photo:${Crypto.randomUUID()}`)
    menuPhotoAttemptRef.current = attempt
    setCanRetryMenuPhoto(true)
    await executeMenuPhotoAttempt(attempt)
  }

  const retryMenuPhotoUpload = async () => {
    const existing = menuPhotoAttemptRef.current
    if (!existing || !existing.hasPreservedBytes) {
      await uploadMenuPhoto()
      return
    }
    await executeMenuPhotoAttempt(existing)
  }

  const saveMenu = async () => {
    Keyboard.dismiss()
    if (!storeId || !editingMenu || !hasStoreAccess || saving) return
    const trimmedName = name.trim()
    if (!trimmedName) { setFailure({ kind: 'validation', fields: ['name'], message: '메뉴명을 입력해 주세요.' }); return }
    const trimmedPrice = price.trim()
    const parsedPrice = trimmedPrice === '' ? null : Number(trimmedPrice)
    if (parsedPrice !== null && (!Number.isInteger(parsedPrice) || parsedPrice < 0 || parsedPrice > 100_000_000)) {
      setFailure({ kind: 'validation', fields: ['price'], message: '가격은 0 이상 1억 이하의 정수로 입력해 주세요.' }); return
    }
    const parsedOrder = Number(displayOrder.trim() || '0')
    if (!Number.isInteger(parsedOrder) || parsedOrder < 0) {
      setFailure({ kind: 'validation', fields: ['display_order'], message: '정렬 순서는 0 이상의 정수여야 합니다.' }); return
    }
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setSaving(true); setFailure(null); setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearMenuSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      if (editingMenu === 'new') {
        const created = await createOwnerManagedMenu(
          storeId,
          {
            name: trimmedName,
            price: parsedPrice,
            description: description.trim() || null,
            isSelling,
            isSoldOut,
            isPublic,
            isFeatured,
            displayOrder: parsedOrder,
            imageAssetId,
          },
          createIdempotencyKey || `menu-create:${Crypto.randomUUID()}`,
          token,
          undefined,
          controller.signal,
        )
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        const nextMenus = mergeById([created.item], menus)
        setMenus(nextMenus)
        setLoaded(true)
        setEditingMenu(null)
        editorPreviewRef.current?.clear()
        setEditorPhotoPreview(null)
        await syncMenuListPreviews(storeId, nextMenus, token, controller, seq, capturedContext)
        setFeedback(created.replayed ? '이미 등록된 메뉴 정보를 확인했습니다.' : '새 메뉴를 등록했습니다.')
      } else {
        const updated = await patchOwnerManagedMenu(
          storeId,
          editingMenu.id,
          {
            name: trimmedName,
            price: parsedPrice,
            description: description.trim() || null,
            isSelling,
            isSoldOut,
            isPublic,
            isFeatured,
            displayOrder: parsedOrder,
            imageAssetId,
            expectedUpdatedAt: editingMenu.updatedAt,
          },
          token,
          undefined,
          controller.signal,
        )
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        let verifiedMenus = menus.map(item => (item.id === updated.id ? updated : item))
        let verifiedMenu = updated
        try {
          const reloadedPage = await listOwnerManagedMenus(
            storeId,
            token,
            { limit: Math.min(100, Math.max(PAGE_LIMIT, menus.length)), signal: controller.signal },
          )
          if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
          verifiedMenus = [...reloadedPage.items]
          setNextAfter(reloadedPage.nextAfter)
          const found = reloadedPage.items.find(item => item.id === updated.id)
          if (found) verifiedMenu = found
        } catch {
          // Re-fetch failed after PATCH; still verify against PATCH response and force-refresh previews.
        }
        setMenus(verifiedMenus)
        await syncMenuListPreviews(storeId, verifiedMenus, token, controller, seq, capturedContext, true)
        if (verifiedMenu.imageAssetId !== imageAssetId) {
          setEditingMenu(verifiedMenu)
          setFailure({
            kind: 'conflict',
            fields: ['image_asset_id'],
            message: '메뉴 사진 변경이 서버에 반영되지 않았습니다. 최신 메뉴 정보를 확인한 뒤 다시 저장해 주세요.',
          })
          return
        }
        setEditingMenu(null)
        editorPreviewRef.current?.clear()
        setEditorPhotoPreview(null)
        setFeedback('메뉴 변경사항을 저장하고 최신 상태를 확인했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 저장')
      if (classified.kind !== 'cancelled') {
        setFeedback('')
        if (isRevocationFailure(classified)) { clearMenuSessionState() }
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setSaving(false) }
    }
  }

  const removeMenu = async () => {
    if (!storeId || !deleteTarget || !hasStoreAccess || saving) return
    const target = deleteTarget
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setSaving(true); setDeleteTarget(null); setFailure(null); setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        clearMenuSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      await deleteOwnerManagedMenu(storeId, target.id, token, undefined, controller.signal)
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const nextMenus = menus.filter(item => item.id !== target.id)
      setMenus(nextMenus)
      await syncMenuListPreviews(storeId, nextMenus, token, controller, seq, capturedContext)
      setFeedback('메뉴를 삭제했습니다.')
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 삭제')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) clearMenuSessionState()
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setSaving(false) }
    }
  }

  const visibleMenus = menusContext === contextKey ? menus : []
  const visibleMenusLoaded = menusContext === contextKey && loaded
  const visibleMenusNextAfter = menusContext === contextKey ? nextAfter : null
  const visibleMenuPreviews = menusContext === contextKey ? menuPreviews : {}
  const visibleEditorPhotoPreview = menusContext === contextKey ? editorPhotoPreview : null
  const hasUnsavedMenuPhotoChange = Boolean(
    editingMenu
    && (editingMenu === 'new' ? imageAssetId !== null : imageAssetId !== editingMenu.imageAssetId),
  )

  return (
    <AppScreen eyebrow="OWNER · MENUS" title="메뉴 관리" subtitle="매장 메뉴와 가격, 판매 상태, 사진을 관리합니다.">
      <AppCard style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>관리할 매장 선택</Text>
          <AppButton variant="ghost" label="새로고침" style={styles.smallBtn} disabled={!storeId || loading} onPress={() => { if (storeId) void loadMenus(storeId) }} />
        </View>
        {backendOwnerStores.map(item => (
          <Pressable
            key={item.id}
            accessibilityRole="button"
            accessibilityState={{ selected: storeId === item.id }}
            onPress={() => {
              setStoreId(item.id)
              setSelectedBackendStoreId(item.id)
            }}
            style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}
          >
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="메뉴 목록 불러오는 중" description="매장 메뉴 정보를 불러오고 있습니다." /> : null}

      {failure ? (
        <StatusView
          tone={isRevocationFailure(failure) ? 'locked' : 'error'}
          title={failureTitle(failure, '메뉴 관리')}
          description={failure.message}
          actionLabel={failure.kind === 'auth' ? '다시 로그인' : '목록 다시 조회'}
          onAction={failure.kind === 'auth' ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => { if (storeId) void loadMenus(storeId) }}
        />
      ) : null}

      {!loading && visibleMenusLoaded && !failure && visibleMenus.length === 0 ? (
        <StatusView tone="empty" title="등록된 메뉴가 없어요" description="새 메뉴를 등록해 광고 제작과 매장 화면에 연결해 보세요." actionLabel="+ 새 메뉴 등록" onAction={() => openEditor()} />
      ) : null}

      {visibleMenus.map((menu) => {
        const reason = describeMenuUnavailability(menu)
        const menuPreview = menu.imageAssetId ? (visibleMenuPreviews[menu.id] ?? null) : null
        return (
          <AppCard key={menu.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.subHeading}>{menu.name}{menu.isFeatured ? ' · 대표' : ''}</Text>
              <StatusBadge tone={menu.adSelectable ? 'green' : 'gray'} label={menu.adSelectable ? '광고 선택 가능' : (reason ?? '선택 불가')} />
            </View>
            {menuPreview ? (
              <Image
                key={`${storeId}:${menu.id}:${menu.imageAssetId}:${previewRevision}`}
                source={menuPreview}
                style={styles.previewImage}
              />
            ) : null}
            <Text style={styles.small}>
              {menu.price !== null ? `${menu.price.toLocaleString('ko-KR')}원` : '가격 미입력'} · 순서 {menu.displayOrder} · {menu.isPublic ? '공개' : '비공개'}
            </Text>
            {menu.description ? <Text style={styles.text}>{menu.description}</Text> : null}
            {menu.imageAssetId ? <Text style={styles.small}>메뉴 사진 등록됨</Text> : null}
            <View style={styles.rowActions}>
              <AppButton style={styles.halfBtn} variant="secondary" label="수정" onPress={() => openEditor(menu)} />
              <AppButton style={styles.halfBtn} variant="ghost" label="삭제" onPress={() => setDeleteTarget(menu)} />
            </View>
          </AppCard>
        )
      })}

      {visibleMenusNextAfter !== null ? (
        <AppButton variant="secondary" label="메뉴 더 불러오기" loading={loadingMore} disabled={loading || loadingMore} onPress={() => { if (storeId && visibleMenusNextAfter) void loadMenus(storeId, visibleMenusNextAfter) }} />
      ) : null}

      {editingMenu ? (
        <View style={styles.editorCard}>
          <View style={styles.rowBetween}>
            <Text style={styles.heading}>{editingMenu === 'new' ? '새 메뉴 등록' : '메뉴 수정'}</Text>
            {hasUnsavedMenuPhotoChange ? <StatusBadge tone="orange" label="사진 변경 미저장" /> : null}
          </View>
          <View style={styles.chipBlock}>
            <Text style={styles.sectionSubLabel}>메뉴 사진</Text>
            {visibleEditorPhotoPreview && !editorPreviewError ? (
              <Image
                key={`${storeId}:editor:${imageAssetId ?? 'none'}:${previewRevision}`}
                source={visibleEditorPhotoPreview}
                style={styles.previewImage}
                onError={() => {
                  editorPreviewRef.current?.clear()
                  setEditorPhotoPreview(null)
                  setEditorPreviewError(true)
                }}
              />
            ) : (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="메뉴 사진 추가"
                disabled={uploadingPhoto || saving}
                onPress={() => void uploadMenuPhoto()}
                style={styles.photoPlaceholder}
              >
                <MaterialCommunityIcons name="image-plus" size={26} color={colors.orange} />
                <Text style={styles.photoPlaceholderTitle}>메뉴 사진을 추가해 보세요</Text>
              </Pressable>
            )}
            <View style={styles.photoControlsRow}>
              <AppButton style={styles.halfBtn} variant="secondary" label={uploadingPhoto ? '사진 업로드 중…' : imageAssetId ? '사진 변경' : '사진 추가'} loading={uploadingPhoto} disabled={uploadingPhoto || saving} onPress={() => void uploadMenuPhoto()} />
              {canRetryMenuPhoto ? (
                <Pressable accessibilityRole="button" disabled={uploadingPhoto || saving} onPress={() => void retryMenuPhotoUpload()} style={styles.photoTextAction}>
                  <Text style={styles.photoRetryText}>다시 시도</Text>
                </Pressable>
              ) : null}
              {imageAssetId ? (
                <Pressable accessibilityRole="button" disabled={uploadingPhoto || saving} onPress={() => { menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null; setCanRetryMenuPhoto(false); setImageAssetId(null); editorPreviewRef.current?.clear(); setEditorPhotoPreview(null); setEditorPreviewError(false) }} style={styles.photoTextAction}>
                  <Text style={styles.photoDeleteText}>사진 삭제</Text>
                </Pressable>
              ) : null}
            </View>
          </View>
          <View style={styles.hairline} />
          <FormField label="메뉴명" value={name} onChangeText={setName} maxLength={100} />
          <FormField label="가격 (원)" optional keyboardType="number-pad" value={price} onChangeText={v => setPrice(v.replace(/\D/g, ''))} helper="가격을 입력해야 광고 제작에서 선택할 수 있어요." />
          <FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200자`} />
          <FormField label="표시 순서" keyboardType="number-pad" value={displayOrder} onChangeText={v => setDisplayOrder(v.replace(/\D/g, ''))} />
          <View style={styles.hairline} />
          <View style={styles.chipBlock}>
            <Text style={styles.sectionSubLabel}>판매 상태</Text>
            <View style={styles.segmentWrap}>
              <Pressable accessibilityRole="button" accessibilityState={{ selected: isSelling && !isSoldOut }} onPress={() => { setIsSelling(true); setIsSoldOut(false) }} style={[styles.segmentBtn, isSelling && !isSoldOut && styles.segmentBtnActive]}>
                <Text style={[styles.segmentText, isSelling && !isSoldOut && styles.segmentTextActive]}>판매 중</Text>
              </Pressable>
              <Pressable accessibilityRole="button" accessibilityState={{ selected: isSelling && isSoldOut }} onPress={() => { setIsSelling(true); setIsSoldOut(true) }} style={[styles.segmentBtn, isSelling && isSoldOut && styles.segmentBtnActive]}>
                <Text style={[styles.segmentText, isSelling && isSoldOut && styles.segmentTextActive]}>품절</Text>
              </Pressable>
              <Pressable accessibilityRole="button" accessibilityState={{ selected: !isSelling }} onPress={() => { setIsSelling(false); setIsSoldOut(false) }} style={[styles.segmentBtn, !isSelling && styles.segmentBtnActive]}>
                <Text style={[styles.segmentText, !isSelling && styles.segmentTextActive]}>판매 중단</Text>
              </Pressable>
            </View>
          </View>
          <View style={styles.chipBlock}>
            <Text style={styles.sectionSubLabel}>공개 여부</Text>
            <View style={styles.segmentWrap}>
              <Pressable accessibilityRole="button" accessibilityState={{ selected: isPublic }} onPress={() => setIsPublic(true)} style={[styles.segmentBtn, isPublic && styles.segmentBtnActive]}>
                <Text style={[styles.segmentText, isPublic && styles.segmentTextActive]}>공개</Text>
              </Pressable>
              <Pressable accessibilityRole="button" accessibilityState={{ selected: !isPublic }} onPress={() => setIsPublic(false)} style={[styles.segmentBtn, !isPublic && styles.segmentBtnActive]}>
                <Text style={[styles.segmentText, !isPublic && styles.segmentTextActive]}>비공개</Text>
              </Pressable>
            </View>
          </View>
          <View style={styles.switchRow}>
            <View style={styles.switchCopy}>
              <Text style={styles.switchTitle}>대표 메뉴로 설정</Text>
              <Text style={styles.small}>매장 상단과 광고 제작에서 대표 메뉴로 강조돼요.</Text>
            </View>
            <Switch value={isFeatured} onValueChange={setIsFeatured} trackColor={{ false: '#E5DCD2', true: colors.orange }} thumbColor={colors.white} />
          </View>
          <View style={styles.editorFooter}>
            <AppButton label={saving ? '저장 중…' : '저장'} loading={saving} disabled={saving || uploadingPhoto} onPress={() => void saveMenu()} />
            <Pressable accessibilityRole="button" disabled={saving} onPress={() => { editorPreviewRef.current?.clear(); setEditorPhotoPreview(null); setEditingMenu(null) }} style={styles.cancelLink}>
              <Text style={styles.cancelLinkText}>취소</Text>
            </Pressable>
          </View>
        </View>
      ) : (
        <AppButton label="+ 새 메뉴 등록" disabled={!hasStoreAccess} onPress={() => openEditor()} />
      )}

      {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

      <ConfirmModal
        visible={Boolean(deleteTarget)}
        danger
        title="메뉴를 삭제할까요?"
        description={deleteTarget ? `"${deleteTarget.name}" 메뉴를 삭제합니다.` : ''}
        confirmLabel="메뉴 삭제"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeMenu()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
  )
}

export function BackendScheduleManagementScreen({ navigation, route }: ScheduleProps) {
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (selectedBackendStoreId && backendOwnerStores.some(s => s.id === selectedBackendStoreId)
        ? selectedBackendStoreId
        : (backendOwnerStores[0]?.id ?? '')),
  )
  const selectedSummary = backendOwnerStores.find(s => s.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedSummary)
  const contextKey = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)

  const [sessions, setSessions] = useState<ManagedSession[]>([])
  const [sessionsContext, setSessionsContext] = useState('')
  const [regions, setRegions] = useState<PublicRegionItem[]>([])
  const [regionsLoading, setRegionsLoading] = useState(false)
  const [regionsError, setRegionsError] = useState<string | null>(null)
  const [nextAfter, setNextAfter] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<OwnerManagementFailure | null>(null)
  const [feedback, setFeedback] = useState('')

  const [editingSession, setEditingSession] = useState<ManagedSession | 'new' | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ManagedSession | null>(null)
  const [startDate, setStartDate] = useState('')
  const [startTime, setStartTime] = useState('11:00')
  const [endDate, setEndDate] = useState('')
  const [endTime, setEndTime] = useState('18:00')
  const [earlyEndTime, setEarlyEndTime] = useState('')
  const [status, setStatus] = useState<ManagedSessionStatus>('confirmed')
  const [isClosedAll, setIsClosedAll] = useState(false)
  const [isPublic, setIsPublic] = useState(true)
  const [regionCode, setRegionCode] = useState('')
  const [placeName, setPlaceName] = useState('')
  const [latitude, setLatitude] = useState('')
  const [longitude, setLongitude] = useState('')
  const [pickedAddressLabel, setPickedAddressLabel] = useState('')
  const [datePickerTarget, setDatePickerTarget] = useState<'start' | 'end' | null>(null)
  const [timePickerTarget, setTimePickerTarget] = useState<'start' | 'end' | 'early' | null>(null)
  const [locationPickerOpen, setLocationPickerOpen] = useState(false)
  const [createIdempotencyKey, setCreateIdempotencyKey] = useState('')

  useEffect(() => {
    if (backendOwnerStores.length === 0) { setStoreId(''); return }
    if (!storeId || !backendOwnerStores.some(s => s.id === storeId)) setStoreId(backendOwnerStores[0]?.id ?? '')
  }, [backendOwnerStores, storeId])

  const loadSessions = async (targetStoreId: string, after?: string) => {
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    const isAppend = after !== undefined
    if (isAppend) setLoadingMore(true)
    else { setLoading(true); setRegionsLoading(true); setRegionsError(null); setFailure(null) }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setSessions([]); setNextAfter(null); setLoaded(false)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const [page, regionOutcome] = await Promise.all([
        listOwnerManagedSessions(targetStoreId, token, { limit: PAGE_LIMIT, after, signal: controller.signal }),
        isAppend
          ? Promise.resolve(null)
          : fetchAllPublicRegions(controller.signal).then(
            items => ({ ok: true as const, items }),
            error => ({ ok: false as const, error }),
          ),
      ])
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setFailure(null)
      setLoaded(true)
      setSessionsContext(capturedContext)
      setNextAfter(page.nextAfter)
      if (regionOutcome) {
        if (regionOutcome.ok) {
          setRegions(regionOutcome.items)
          setRegionsError(null)
        } else {
          setRegions([])
          const classifiedRegionError = classifyOwnerManagementError(regionOutcome.error, '행정구역 목록')
          setRegionsError(classifiedRegionError.message)
        }
      }
      setSessions(prev => (isAppend ? mergeById(prev, page.items) : [...page.items]))
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '영업 회차 목록')
      if (classified.kind === 'cancelled') return
      if (isRevocationFailure(classified)) { setSessions([]); setNextAfter(null); setLoaded(false) }
      setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false); setLoadingMore(false); setRegionsLoading(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort(); abortRef.current = null
    seqRef.current += 1
    setSessions([]); setSessionsContext(''); setNextAfter(null); setLoaded(false); setFailure(null); setFeedback('')
    setEditingSession(null); setDeleteTarget(null)
    if (hasStoreAccess && storeId) void loadSessions(storeId)
    return () => { abortRef.current?.abort(); abortRef.current = null; seqRef.current += 1 }
  }, [accountId, storeId, hasStoreAccess, focused])

  const openEditor = (target?: ManagedSession) => {
    setFailure(null); setFeedback('')
    setDatePickerTarget(null)
    setTimePickerTarget(null)
    setLocationPickerOpen(false)
    if (target) {
      const s = extractKstDateAndTime(target.startAt)
      const e = extractKstDateAndTime(target.endAt)
      const early = target.earlyEndAt ? extractKstDateAndTime(target.earlyEndAt) : null
      setEditingSession(target)
      setStartDate(s.date); setStartTime(s.time)
      setEndDate(e.date); setEndTime(e.time)
      setEarlyEndTime(early?.time ?? '')
      setStatus(target.status)
      setIsClosedAll(target.isClosedAll)
      setIsPublic(target.isPublic)
      setRegionCode(target.regionCode ?? '')
      setPlaceName(target.placeName ?? '')
      setLatitude(target.latitude === null ? '' : String(target.latitude))
      setLongitude(target.longitude === null ? '' : String(target.longitude))
      setPickedAddressLabel(target.latitude !== null && target.longitude !== null ? (target.placeName ?? '지도에서 선택한 영업 위치') : '')
      setCreateIdempotencyKey('')
    } else {
      const today = extractKstDateAndTime(new Date().toISOString()).date
      setEditingSession('new')
      setStartDate(today); setStartTime('11:00')
      setEndDate(today); setEndTime('18:00')
      setEarlyEndTime('')
      setStatus('confirmed')
      setIsClosedAll(false)
      setIsPublic(true)
      setRegionCode('')
      setPlaceName('')
      setLatitude(''); setLongitude('')
      setPickedAddressLabel('')
      setCreateIdempotencyKey(`session-create:${Crypto.randomUUID()}`)
    }
  }

  const saveSession = async () => {
    Keyboard.dismiss()
    if (!storeId || !editingSession || !hasStoreAccess || saving) return
    const startIso = buildKstIso(startDate, startTime)
    const endIso = buildKstIso(endDate, endTime)
    if (!startIso || !endIso || Date.parse(endIso) <= Date.parse(startIso)) {
      setFailure({ kind: 'validation', fields: ['start_at', 'end_at'], message: '날짜(YYYY-MM-DD)와 시간(HH:MM)을 올바르게 입력해 주세요. 종료는 시작보다 늦어야 합니다.' })
      return
    }
    let earlyEndIso: string | null = null
    if (earlyEndTime.trim()) {
      earlyEndIso = buildKstIso(endDate, earlyEndTime.trim())
      if (!earlyEndIso || Date.parse(earlyEndIso) <= Date.parse(startIso) || Date.parse(earlyEndIso) > Date.parse(endIso)) {
        setFailure({ kind: 'validation', fields: ['early_end_at'], message: '조기 종료 시간은 시작과 종료 시간 사이여야 합니다.' })
        return
      }
    }
    const latTrim = latitude.trim()
    const lngTrim = longitude.trim()
    if ((latTrim === '') !== (lngTrim === '')) {
      setFailure({ kind: 'validation', fields: ['latitude', 'longitude'], message: '위도와 경도는 함께 입력하거나 모두 비워 주세요.' })
      return
    }
    const parsedLat = latTrim === '' ? null : Number(latTrim)
    const parsedLng = lngTrim === '' ? null : Number(lngTrim)
    if (parsedLat !== null && (!Number.isFinite(parsedLat) || parsedLat < -90 || parsedLat > 90)) {
      setFailure({ kind: 'validation', fields: ['latitude'], message: '위도는 -90 ~ 90 범위여야 합니다.' }); return
    }
    if (parsedLng !== null && (!Number.isFinite(parsedLng) || parsedLng < -180 || parsedLng > 180)) {
      setFailure({ kind: 'validation', fields: ['longitude'], message: '경도는 -180 ~ 180 범위여야 합니다.' }); return
    }

    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setSaving(true); setFailure(null); setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token) { setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }); return }
      if (editingSession === 'new') {
        const created = await createOwnerManagedSession(
          storeId,
          {
            startAt: startIso,
            endAt: endIso,
            earlyEndAt: earlyEndIso,
            status,
            isClosedAll,
            isPublic,
            regionCode: regionCode.trim() || null,
            placeName: placeName.trim() || null,
            latitude: parsedLat,
            longitude: parsedLng,
          },
          createIdempotencyKey || `session-create:${Crypto.randomUUID()}`,
          token,
          undefined,
          controller.signal,
        )
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        setSessions(prev => mergeById([created.item], prev))
        setLoaded(true)
        setEditingSession(null)
        setFeedback(created.replayed ? '이미 등록된 영업 일정을 확인했습니다.' : '새 영업 일정을 등록했습니다.')
      } else {
        const updated = await patchOwnerManagedSession(
          storeId,
          editingSession.id,
          {
            startAt: startIso,
            endAt: endIso,
            earlyEndAt: earlyEndIso,
            status,
            isClosedAll,
            isPublic,
            regionCode: regionCode.trim() || null,
            placeName: placeName.trim() || null,
            latitude: parsedLat,
            longitude: parsedLng,
            expectedUpdatedAt: editingSession.updatedAt,
          },
          token,
          undefined,
          controller.signal,
        )
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        setSessions(prev => prev.map(item => (item.id === updated.id ? updated : item)))
        setEditingSession(null)
        setFeedback('영업 일정 변경사항을 저장했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '영업 일정 저장')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) { setSessions([]); setNextAfter(null); setLoaded(false) }
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setSaving(false) }
    }
  }

  const removeSession = async () => {
    if (!storeId || !deleteTarget || !hasStoreAccess || saving) return
    const target = deleteTarget
    const capturedContext = contextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    setSaving(true); setDeleteTarget(null); setFailure(null); setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token) { setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }); return }
      await deleteOwnerManagedSession(storeId, target.id, token, undefined, controller.signal)
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setSessions(prev => prev.filter(item => item.id !== target.id))
      setFeedback('영업 일정을 삭제했습니다.')
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '영업 일정 삭제')
      if (classified.kind !== 'cancelled') setFailure(classified)
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setSaving(false) }
    }
  }

  const visibleSessions = sessionsContext === contextKey ? sessions : []
  const visibleSessionsLoaded = sessionsContext === contextKey && loaded
  const visibleSessionsNextAfter = sessionsContext === contextKey ? nextAfter : null

  const statusLabelMap: Record<ManagedSessionStatus, string> = {
    confirmed: '확정',
    draft: '초안',
    cancelled: '취소',
  }

  return (
    <View style={styles.screenRoot}>
    <AppScreen eyebrow="OWNER · SCHEDULE" title="영업 일정 관리" subtitle="매장의 영업 날짜와 시간, 장소를 등록하고 관리합니다.">
      <AppCard style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>관리할 매장 선택</Text>
          <AppButton variant="ghost" label="새로고침" style={styles.smallBtn} disabled={!storeId || loading} onPress={() => { if (storeId) void loadSessions(storeId) }} />
        </View>
        {backendOwnerStores.map(item => (
          <Pressable
            key={item.id}
            accessibilityRole="button"
            accessibilityState={{ selected: storeId === item.id }}
            onPress={() => {
              setStoreId(item.id)
              setSelectedBackendStoreId(item.id)
            }}
            style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}
          >
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="영업 일정 불러오는 중" description="매장의 영업 일정을 불러오고 있습니다." /> : null}

      {failure ? (
        <StatusView
          tone={isRevocationFailure(failure) ? 'locked' : 'error'}
          title={failureTitle(failure, '영업 일정')}
          description={failure.message}
          actionLabel={failure.kind === 'auth' ? '다시 로그인' : '목록 다시 조회'}
          onAction={failure.kind === 'auth' ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => { if (storeId) void loadSessions(storeId) }}
        />
      ) : null}

      {!loading && visibleSessionsLoaded && !failure && visibleSessions.length === 0 ? (
        <StatusView tone="empty" title="등록된 영업 일정이 없어요" description="새 영업 일정을 등록해 광고 제작과 매장 운영 정보에 연결해 보세요." actionLabel="+ 새 영업 일정 등록" onAction={() => openEditor()} />
      ) : null}

      {visibleSessions.map((session) => {
        const reason = describeSessionUnavailability(session)
        const regionLabel = resolveRegionSelection(regions, session.regionCode).displayLabel
        return (
          <AppCard key={session.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.subHeading}>{session.placeName ?? '장소 미지정'}</Text>
              <StatusBadge tone={session.adSelectable ? 'green' : 'gray'} label={session.adSelectable ? '광고 선택 가능' : (reason ?? '선택 불가')} />
            </View>
            <Text style={styles.small}>{formatKstSessionRange(session.startAt, session.endAt, session.earlyEndAt)}</Text>
            <Text style={styles.small}>
              {statusLabelMap[session.status]} · {session.isClosedAll ? '임시 휴무' : '정상 영업'} · {session.isPublic ? '공개' : '비공개'}{regionLabel ? ` · ${regionLabel}` : ''}
            </Text>
            <View style={styles.rowActions}>
              <AppButton style={styles.halfBtn} variant="secondary" label="수정" onPress={() => openEditor(session)} />
              <AppButton style={styles.halfBtn} variant="ghost" label="삭제" onPress={() => setDeleteTarget(session)} />
            </View>
          </AppCard>
        )
      })}

      {visibleSessionsNextAfter !== null ? (
        <AppButton variant="secondary" label="영업 일정 더 불러오기" loading={loadingMore} disabled={loading || loadingMore} onPress={() => { if (storeId && visibleSessionsNextAfter) void loadSessions(storeId, visibleSessionsNextAfter) }} />
      ) : null}

      {editingSession ? (
        <View style={styles.editorCard}>
          <Text style={styles.heading}>{editingSession === 'new' ? '새 영업 일정 등록' : '영업 일정 수정'}</Text>

          <View style={styles.sectionBlock}>
            <Text style={styles.sectionSubLabel}>영업 날짜 · 시간</Text>
            <View style={styles.pickerRow}>
              <View style={styles.pickerCol}>
                <Text style={styles.pickerCaption}>시작 날짜</Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="시작 날짜 선택"
                  onPress={() => setDatePickerTarget('start')}
                  style={styles.pickerTrigger}
                >
                  <MaterialCommunityIcons name="calendar-outline" size={18} color={colors.orange} />
                  <Text numberOfLines={1} style={styles.pickerValue}>
                    {formatKoreanDateLabel(startDate) || '날짜 선택'}
                  </Text>
                </Pressable>
              </View>
              <View style={styles.pickerColCompact}>
                <Text style={styles.pickerCaption}>시작 시간</Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="시작 시간 선택"
                  onPress={() => setTimePickerTarget('start')}
                  style={styles.pickerTrigger}
                >
                  <MaterialCommunityIcons name="clock-outline" size={18} color={colors.orange} />
                  <Text style={styles.pickerValue}>{startTime || '11:00'}</Text>
                </Pressable>
              </View>
            </View>

            <View style={styles.pickerRow}>
              <View style={styles.pickerCol}>
                <Text style={styles.pickerCaption}>종료 날짜</Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="종료 날짜 선택"
                  onPress={() => setDatePickerTarget('end')}
                  style={styles.pickerTrigger}
                >
                  <MaterialCommunityIcons name="calendar-outline" size={18} color={colors.orange} />
                  <Text numberOfLines={1} style={styles.pickerValue}>
                    {formatKoreanDateLabel(endDate) || '날짜 선택'}
                  </Text>
                </Pressable>
              </View>
              <View style={styles.pickerColCompact}>
                <Text style={styles.pickerCaption}>종료 시간</Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="종료 시간 선택"
                  onPress={() => setTimePickerTarget('end')}
                  style={styles.pickerTrigger}
                >
                  <MaterialCommunityIcons name="clock-outline" size={18} color={colors.orange} />
                  <Text style={styles.pickerValue}>{endTime || '18:00'}</Text>
                </Pressable>
              </View>
            </View>

            <View style={styles.chipBlock}>
              <Text style={styles.pickerCaption}>조기 종료 시간 (선택)</Text>
              <View style={styles.earlyEndRow}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="조기 종료 시간 선택"
                  onPress={() => setTimePickerTarget('early')}
                  style={[styles.pickerTrigger, styles.earlyEndTrigger]}
                >
                  <MaterialCommunityIcons name="clock-outline" size={18} color={earlyEndTime ? colors.orange : colors.brownSoft} />
                  <Text style={[styles.pickerValue, !earlyEndTime && styles.pickerPlaceholder]}>
                    {earlyEndTime ? earlyEndTime : '예) 16:30'}
                  </Text>
                </Pressable>
                {earlyEndTime ? (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel="조기 종료 시간 해제"
                    onPress={() => setEarlyEndTime('')}
                    style={styles.clearTimeBtn}
                  >
                    <MaterialCommunityIcons name="close" size={18} color={colors.brownSoft} />
                  </Pressable>
                ) : null}
              </View>
              <Text style={styles.small}>설정하지 않으면 예정된 종료 시간까지 영업해요.</Text>
            </View>
          </View>

          <View style={styles.hairline} />

          <View style={styles.sectionBlock}>
            <Text style={styles.sectionSubLabel}>영업 장소</Text>
            <RegionCascadePicker
              regions={regions}
              value={regionCode}
              onChange={setRegionCode}
              label="행정구역"
              helper="시/도와 시/군/구를 순서대로 선택해 주세요."
              disabled={saving}
              loading={regionsLoading}
              error={regionsError}
              onRetry={() => { if (storeId) void loadSessions(storeId) }}
            />

            <View style={styles.chipBlock}>
              <Text style={styles.pickerCaption}>지도 위치</Text>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="지도에서 정확한 위치 선택"
                disabled={saving}
                onPress={() => setLocationPickerOpen(true)}
                style={({ pressed }) => [styles.mapPickerCard, pressed && styles.mapPickerCardPressed]}
              >
                <View style={styles.mapPickerIcon}>
                  <MaterialCommunityIcons name="map-marker-outline" size={22} color={colors.orange} />
                </View>
                <View style={styles.mapPickerCopy}>
                  <Text style={styles.mapPickerTitle}>지도에서 정확한 위치 선택</Text>
                  <Text numberOfLines={2} style={styles.mapPickerSub}>
                    {latitude && longitude
                      ? (pickedAddressLabel || placeName.trim() || '지도에서 선택한 영업 위치')
                      : '지도를 움직여 정확한 영업 위치를 지정할 수 있어요.'}
                  </Text>
                </View>
                <MaterialCommunityIcons name="chevron-right" size={20} color={colors.brownSoft} />
              </Pressable>
              {latitude && longitude ? (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => { setLatitude(''); setLongitude(''); setPickedAddressLabel('') }}
                  style={styles.clearLocationLink}
                >
                  <Text style={styles.clearLocationText}>지도 위치 선택 해제</Text>
                </Pressable>
              ) : null}
            </View>

            <FormField
              label="영업 장소명"
              optional
              value={placeName}
              onChangeText={setPlaceName}
              placeholder="예) 서울광장 북측 입구"
              maxLength={200}
            />
          </View>

          <View style={styles.hairline} />

          <View style={styles.sectionBlock}>
            <View style={styles.chipBlock}>
              <Text style={styles.sectionSubLabel}>일정 상태</Text>
              <View style={styles.segmentWrap}>
                {(['confirmed', 'draft', 'cancelled'] as const).map(item => (
                  <Pressable
                    key={item}
                    accessibilityRole="button"
                    accessibilityState={{ selected: status === item }}
                    onPress={() => setStatus(item)}
                    style={[styles.segmentBtn, status === item && styles.segmentBtnActive]}
                  >
                    <Text style={[styles.segmentText, status === item && styles.segmentTextActive]}>
                      {item === 'confirmed' ? '확정' : item === 'draft' ? '초안' : '취소'}
                    </Text>
                  </Pressable>
                ))}
              </View>
            </View>

            <View style={styles.chipBlock}>
              <Text style={styles.sectionSubLabel}>영업 여부</Text>
              <View style={styles.segmentWrap}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ selected: !isClosedAll }}
                  onPress={() => setIsClosedAll(false)}
                  style={[styles.segmentBtn, !isClosedAll && styles.segmentBtnActive]}
                >
                  <Text style={[styles.segmentText, !isClosedAll && styles.segmentTextActive]}>정상 영업</Text>
                </Pressable>
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ selected: isClosedAll }}
                  onPress={() => setIsClosedAll(true)}
                  style={[styles.segmentBtn, isClosedAll && styles.segmentBtnActive]}
                >
                  <Text style={[styles.segmentText, isClosedAll && styles.segmentTextActive]}>임시 휴무</Text>
                </Pressable>
              </View>
            </View>

            <View style={styles.chipBlock}>
              <Text style={styles.sectionSubLabel}>공개 여부</Text>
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
            </View>
          </View>

          <View style={styles.editorFooter}>
            <AppButton label={saving ? '저장 중…' : '저장'} loading={saving} disabled={saving} onPress={() => void saveSession()} />
            <Pressable accessibilityRole="button" disabled={saving} onPress={() => setEditingSession(null)} style={styles.cancelLink}>
              <Text style={styles.cancelLinkText}>취소</Text>
            </Pressable>
          </View>
        </View>
      ) : (
        <AppButton label="+ 새 영업 일정 등록" disabled={!hasStoreAccess} onPress={() => openEditor()} />
      )}

      <CalendarDatePickerModal
        visible={datePickerTarget !== null}
        title={datePickerTarget === 'start' ? '시작 날짜 선택' : '종료 날짜 선택'}
        value={datePickerTarget === 'start' ? startDate : endDate}
        onClose={() => setDatePickerTarget(null)}
        onConfirm={(picked) => {
          if (datePickerTarget === 'start') {
            setStartDate(picked)
            if (!endDate || endDate < picked) setEndDate(picked)
          } else if (datePickerTarget === 'end') {
            setEndDate(picked)
          }
          setDatePickerTarget(null)
        }}
      />

      <WheelTimePickerModal
        visible={timePickerTarget !== null}
        title={timePickerTarget === 'start' ? '시작 시간 선택' : timePickerTarget === 'end' ? '종료 시간 선택' : '조기 종료 시간 선택'}
        value={timePickerTarget === 'start' ? startTime : timePickerTarget === 'end' ? endTime : earlyEndTime}
        defaultHour={timePickerTarget === 'start' ? 11 : timePickerTarget === 'end' ? 18 : 16}
        defaultMinute={timePickerTarget === 'early' ? 30 : 0}
        allowClear={timePickerTarget === 'early'}
        onClose={() => setTimePickerTarget(null)}
        onClear={() => {
          setEarlyEndTime('')
          setTimePickerTarget(null)
        }}
        onConfirm={(picked) => {
          if (timePickerTarget === 'start') setStartTime(picked)
          else if (timePickerTarget === 'end') setEndTime(picked)
          else if (timePickerTarget === 'early') setEarlyEndTime(picked)
          setTimePickerTarget(null)
        }}
      />

      {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

      <ConfirmModal
        visible={Boolean(deleteTarget)}
        danger
        title="영업 일정을 삭제할까요?"
        description="선택한 영업 일정을 삭제합니다."
        confirmLabel="일정 삭제"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeSession()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
    <ScheduleLocationPickerModal
      visible={locationPickerOpen}
      initialLatitude={latitude ? Number(latitude) : null}
      initialLongitude={longitude ? Number(longitude) : null}
      onClose={() => setLocationPickerOpen(false)}
      onSelect={(picked) => {
        setLatitude(String(picked.latitude))
        setLongitude(String(picked.longitude))
        setPickedAddressLabel(picked.addressLabel)
        if (!placeName.trim() && picked.hasResolvedAddress) setPlaceName(picked.addressLabel)
        setLocationPickerOpen(false)
      }}
    />
    </View>
  )
}

const styles = StyleSheet.create({
  screenRoot: { flex: 1 },
  modeBanner: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: spacing.xs, padding: spacing.sm, borderRadius: radius.md, backgroundColor: colors.greenSoft },
  card: { gap: spacing.sm },
  editorCard: { gap: spacing.md, padding: 18, borderRadius: 22, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 },
  sectionBlock: { gap: spacing.sm },
  sectionSubLabel: { color: colors.brownSoft, fontSize: 12, fontWeight: '800' },
  hairline: { height: 1, backgroundColor: '#F3E9DF' },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  rowActions: { flexDirection: 'row', gap: spacing.sm },
  halfBtn: { flex: 1 },
  smallBtn: { minHeight: 34, paddingHorizontal: 10, paddingVertical: 6 },
  heading: { color: colors.brown, fontSize: 17, fontWeight: '900', letterSpacing: -0.3 },
  subHeading: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  text: { color: colors.brown, fontSize: 13, lineHeight: 20 },
  small: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  storeRow: { padding: spacing.md, borderRadius: 14, backgroundColor: colors.orangeSoft, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  storeRowSelected: { borderWidth: 1, borderColor: colors.orange },
  chipBlock: { gap: spacing.xs },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  previewImage: { width: '100%', height: 176, borderRadius: 16, resizeMode: 'cover' },
  photoPlaceholder: { minHeight: 128, borderRadius: 16, borderWidth: 1, borderStyle: 'dashed', borderColor: '#E8D5C3', backgroundColor: '#FFFBF7', alignItems: 'center', justifyContent: 'center', padding: spacing.md, gap: 4 },
  photoPlaceholderTitle: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  photoControlsRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  photoTextAction: { paddingHorizontal: 10, paddingVertical: 10 },
  photoRetryText: { color: colors.orangeDark, fontSize: 12, fontWeight: '800' },
  photoDeleteText: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  segmentWrap: { flexDirection: 'row', padding: 4, borderRadius: 14, backgroundColor: '#F5EDE4', gap: 4 },
  segmentBtn: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 10, borderRadius: 11 },
  segmentBtnActive: { backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.08, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  segmentText: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },
  segmentTextActive: { color: colors.brown, fontWeight: '900' },
  switchRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm, paddingVertical: 6 },
  switchCopy: { flex: 1, gap: 2 },
  switchTitle: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  editorFooter: { gap: spacing.xs, paddingTop: spacing.xs },
  cancelLink: { alignItems: 'center', paddingVertical: 10 },
  cancelLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  pickerRow: { flexDirection: 'row', gap: spacing.sm },
  pickerCol: { flex: 1.35, minWidth: 0, gap: 4 },
  pickerColCompact: { flex: 1, minWidth: 0, gap: 4 },
  pickerCaption: { color: colors.brownSoft, fontSize: 11, fontWeight: '700' },
  pickerTrigger: { minHeight: 46, paddingHorizontal: 12, borderRadius: radius.md, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surfaceStrong, flexDirection: 'row', alignItems: 'center', gap: 8 },
  pickerValue: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800' },
  pickerPlaceholder: { color: colors.brownSoft, fontWeight: '500' },
  earlyEndRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  earlyEndTrigger: { flex: 1 },
  clearTimeBtn: { width: 42, height: 46, borderRadius: radius.md, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.background, alignItems: 'center', justifyContent: 'center' },
  mapPickerCard: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, padding: 14, borderRadius: 16, borderWidth: 1, borderColor: '#F0D5BC', backgroundColor: '#FFFBF7' },
  mapPickerCardPressed: { opacity: 0.88 },
  mapPickerIcon: { width: 40, height: 40, borderRadius: 12, backgroundColor: colors.orangeSoft, alignItems: 'center', justifyContent: 'center' },
  mapPickerCopy: { flex: 1, minWidth: 0, gap: 2 },
  mapPickerTitle: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  mapPickerSub: { color: colors.brownSoft, fontSize: 11, lineHeight: 16 },
  clearLocationLink: { alignSelf: 'flex-end', paddingVertical: 2 },
  clearLocationText: { color: colors.brownSoft, fontSize: 11, fontWeight: '700' },
})
