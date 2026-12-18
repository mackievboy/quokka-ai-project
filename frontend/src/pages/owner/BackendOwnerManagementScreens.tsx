import * as Crypto from 'expo-crypto'
import * as ImagePicker from 'expo-image-picker'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Platform, Pressable, StyleSheet, Text, View } from 'react-native'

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
  listPublicCategories,
  listPublicRegions,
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
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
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
  readAndNormalizePickedPhoto,
  type ManagedPreviewController,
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
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess, refreshBackendOwnerStores } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (backendOwnerStores[0]?.id ?? ''),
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
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [uploadingPhoto, setUploadingPhoto] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const [failure, setFailure] = useState<OwnerManagementFailure | null>(null)
  const [feedback, setFeedback] = useState('')
  const [photoPreviewSource, setPhotoPreviewSource] = useState<OwnerSourceAssetImageSource | null>(null)
  const [uploadedPhotoAsset, setUploadedPhotoAsset] = useState<OwnerSourceAsset | null>(null)

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [categoryCode, setCategoryCode] = useState('')
  const [baseRegionCode, setBaseRegionCode] = useState('')
  const [isPublic, setIsPublic] = useState(false)
  const [photoAssetId, setPhotoAssetId] = useState<string | null>(null)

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
    setFailure(null)
    setFeedback('')
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setStore(null)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const [detail, catPage, regPage] = await Promise.all([
        getOwnerManagedStore(targetStoreId, token, undefined, controller.signal),
        listPublicCategories({ limit: 50, signal: controller.signal }).catch(() => ({ items: [], nextAfter: null })),
        listPublicRegions({ limit: 50, signal: controller.signal }).catch(() => ({ items: [], nextAfter: null })),
      ])
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setStore(detail)
      setStoreContext(capturedContext)
      setCategories(catPage.items)
      setRegions(regPage.items)
      setName(detail.name)
      setDescription(detail.description ?? '')
      setCategoryCode(detail.categoryCode)
      setBaseRegionCode(detail.baseRegionCode ?? '')
      setIsPublic(detail.isPublic)
      setPhotoAssetId(detail.photoAssetId)
      setUploadedPhotoAsset(null)
      previewRef.current?.clear()
      setPhotoPreviewSource(null)
      if (detail.photoAssetId) {
        if (!previewRef.current) previewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
        const preview = await previewRef.current.load(targetStoreId, detail.photoAssetId, token)
        if (!controller.signal.aborted && seq === seqRef.current && contextRef.current === capturedContext) {
          setPhotoPreviewSource(preview)
        }
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 정보')
      if (classified.kind === 'cancelled') return
      if (isRevocationFailure(classified)) {
        setStore(null)
        previewRef.current?.clear()
        setPhotoPreviewSource(null)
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
    previewRef.current?.clear()
    photoUploadAttemptRef.current?.dispose()
    photoUploadAttemptRef.current = null
    setCanRetryPhotoUpload(false)
    setStore(null)
    setStoreContext('')
    setPhotoPreviewSource(null)
    setUploadedPhotoAsset(null)
    setFailure(null)
    setFeedback('')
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
    if (!storeId || !hasStoreAccess || uploadingPhoto) return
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
      if (!token) {
        setCanRetryPhotoUpload(attempt.hasPreservedBytes)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const created = await attempt.upload(token, { signal: controller.signal })
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setUploadedPhotoAsset(created.item)
      setPhotoAssetId(created.item.id)
      setCanRetryPhotoUpload(false)
      photoUploadAttemptRef.current = null
      setFeedback(`실제 Backend에 원본 JPEG 업로드 완료 (${created.item.width}×${created.item.height} · 서버 계산 SHA-256 ${created.item.sha256.slice(0, 12)}…). [매장 변경 저장]을 눌러 반영하세요.`)
      if (!previewRef.current) previewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
      const preview = await previewRef.current.load(storeId, created.item.id, token)
      if (!controller.signal.aborted && seq === seqRef.current && contextRef.current === capturedContext) {
        setPhotoPreviewSource(preview)
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 원본 사진')
      if (classified.kind !== 'cancelled') {
        if (classified.backendCode === 'SOURCE_UPLOAD_EXPIRED' && attempt.hasPreservedBytes) {
          attempt.rotateKeyForExpiredReservation(`store-photo:${Crypto.randomUUID()}`)
        }
        if (classified.kind === 'forbidden' || classified.kind === 'not-found') {
          attempt.dispose()
          if (photoUploadAttemptRef.current === attempt) photoUploadAttemptRef.current = null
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
    if (!storeId || !store || !hasStoreAccess || saving) return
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
      if (!token) {
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const updated = await patchOwnerManagedStore(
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
        undefined,
        controller.signal,
      )
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setStore(updated)
      setStoreContext(capturedContext)
      setName(updated.name)
      setDescription(updated.description ?? '')
      setCategoryCode(updated.categoryCode)
      setBaseRegionCode(updated.baseRegionCode ?? '')
      setIsPublic(updated.isPublic)
      setPhotoAssetId(updated.photoAssetId)
      setFeedback('실제 Backend API에 매장 정보를 저장했습니다.')
      refreshBackendOwnerStores()
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 정보 저장')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) setStore(null)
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
      if (!token) {
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      await deleteOwnerManagedStore(storeId, token, undefined, controller.signal)
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      previewRef.current?.clear()
      setPhotoPreviewSource(null)
      setStore(null)
      setFeedback('실제 Backend API에서 매장을 삭제했습니다.')
      refreshBackendOwnerStores()
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '매장 삭제')
      if (classified.kind !== 'cancelled') setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setDeleting(false)
      }
    }
  }

  const visibleStore = storeContext === contextKey ? store : null
  const visiblePhotoPreviewSource = storeContext === contextKey ? photoPreviewSource : null

  return (
    <AppScreen eyebrow="OWNER · BACKEND STORE" title="매장 관리 (실제 API)" subtitle="PR #115 점주 관리 API로 매장 정보·공개 여부·원본 JPEG 대표 사진을 실제 서버에 저장합니다.">
      <View style={styles.modeBanner}>
        <StatusBadge tone="green" label="실제 Backend API 연동" />
        <Text style={styles.small}>Mock 미리보기가 아니며 저장·삭제는 실제 서버 DB에 반영됩니다.</Text>
      </View>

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
            onPress={() => setStoreId(item.id)}
            style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}
          >
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="매장 상세 불러오는 중" description="실제 Backend에서 매장 정보를 조회하고 있습니다." /> : null}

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
              <Text style={styles.heading}>대표 원본 사진 (raw JPEG)</Text>
              <StatusBadge tone={photoAssetId ? 'green' : 'gray'} label={photoAssetId ? 'JPEG 연결됨' : '미등록'} />
            </View>
            {visiblePhotoPreviewSource ? <Image source={visiblePhotoPreviewSource} style={styles.previewImage} /> : null}
            {uploadedPhotoAsset ? (
              <Text style={styles.small}>
                업로드 완료 · {uploadedPhotoAsset.width}×{uploadedPhotoAsset.height} · {(uploadedPhotoAsset.byteLength / 1024).toFixed(1)}KB · 서버 계산 SHA-256 {uploadedPhotoAsset.sha256.slice(0, 12)}…
              </Text>
            ) : null}
            <View style={styles.rowActions}>
              <AppButton style={styles.halfBtn} variant="secondary" label={uploadingPhoto ? 'JPEG 업로드 중…' : '사진 선택·JPEG 업로드'} loading={uploadingPhoto} disabled={uploadingPhoto || saving} onPress={() => void uploadStorePhoto()} />
              {canRetryPhotoUpload ? <AppButton style={styles.halfBtn} variant="ghost" label="보존 JPEG 재시도" disabled={uploadingPhoto || saving} onPress={() => void retryStorePhotoUpload()} /> : null}
              {photoAssetId ? <AppButton style={styles.halfBtn} variant="ghost" label="사진 연결 해제" disabled={uploadingPhoto || saving} onPress={() => { photoUploadAttemptRef.current?.dispose(); photoUploadAttemptRef.current = null; setCanRetryPhotoUpload(false); setPhotoAssetId(null); setUploadedPhotoAsset(null); previewRef.current?.clear(); setPhotoPreviewSource(null) }} /> : null}
            </View>
            <Text style={styles.small}>EXIF 방향 반영·비율 유지·업스케일 금지·최대 변 4096px·12MP·JPEG 10MiB 이하로 변환하며 업로드 완료까지 동일 바이트를 보존합니다.</Text>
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
              helper={`${countGraphemes(description)}자 · 공개 설명 DB 최대 2000자 (LLM 한 줄 요약 권장 ${LLM_AD_LIMITS.storeIntro}자 이내)`}
            />
            {categories.length > 0 ? (
              <View style={styles.chipBlock}>
                <Text style={styles.subHeading}>카테고리 선택 (GET /categories)</Text>
                <View style={styles.chips}>
                  {categories.map(cat => (
                    <Chip key={cat.code} label={cat.name} selected={categoryCode === cat.code} onPress={() => setCategoryCode(cat.code)} />
                  ))}
                </View>
              </View>
            ) : (
              <FormField label="카테고리 코드" value={categoryCode} onChangeText={setCategoryCode} autoCapitalize="none" />
            )}
            {regions.length > 0 ? (
              <View style={styles.chipBlock}>
                <Text style={styles.subHeading}>대표 지역 선택 (GET /regions)</Text>
                <View style={styles.chips}>
                  <Chip label="미지정" selected={!baseRegionCode} onPress={() => setBaseRegionCode('')} />
                  {regions.map(reg => (
                    <Chip key={reg.code} label={reg.name} selected={baseRegionCode === reg.code} onPress={() => setBaseRegionCode(reg.code)} />
                  ))}
                </View>
              </View>
            ) : (
              <FormField label="대표 지역 코드" optional value={baseRegionCode} onChangeText={setBaseRegionCode} autoCapitalize="none" />
            )}
            <View style={styles.chipBlock}>
              <Text style={styles.subHeading}>공개 설정</Text>
              <View style={styles.chips}>
                <Chip label="공개" selected={isPublic} onPress={() => setIsPublic(true)} />
                <Chip label="비공개" selected={!isPublic} onPress={() => setIsPublic(false)} />
              </View>
              <Text style={styles.small}>
                서버 공개 자격(is_public_eligible): {visibleStore.isPublicEligible ? '충족' : '미충족'} · 최종 갱신 {formatKstDateTime(visibleStore.updatedAt)}
              </Text>
            </View>
          </AppCard>

          {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

          <AppButton label={saving ? '실제 서버에 저장 중…' : '매장 변경 저장 (PATCH)'} loading={saving} disabled={saving || deleting} onPress={() => void saveStore()} />
          <AppButton variant="ghost" label="매장 삭제 (DELETE)" disabled={saving || deleting} onPress={() => setConfirmDeleteOpen(true)} />
        </>
      ) : null}

      <ConfirmModal
        visible={confirmDeleteOpen}
        danger
        title="실제 매장을 삭제할까요?"
        description="실제 Backend 서버에서 매장을 삭제 처리합니다. 삭제 전 신중하게 확인해 주세요."
        confirmLabel="매장 삭제"
        onCancel={() => setConfirmDeleteOpen(false)}
        onConfirm={() => void removeStore()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
  )
}

export function BackendMenuManagementScreen({ navigation, route }: MenuProps) {
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (backendOwnerStores[0]?.id ?? ''),
  )
  const selectedSummary = backendOwnerStores.find(s => s.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedSummary)
  const contextKey = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)
  const menuPhotoAttemptRef = useRef<PreparedJpegUploadAttempt | null>(null)
  const [canRetryMenuPhoto, setCanRetryMenuPhoto] = useState(false)

  const [menus, setMenus] = useState<ManagedMenu[]>([])
  const [menusContext, setMenusContext] = useState('')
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
        setMenus([]); setNextAfter(null); setLoaded(false)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const page = await listOwnerManagedMenus(targetStoreId, token, { limit: PAGE_LIMIT, after, signal: controller.signal })
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setFailure(null)
      setLoaded(true)
      setMenusContext(capturedContext)
      setNextAfter(page.nextAfter)
      setMenus(prev => (isAppend ? mergeById(prev, page.items) : [...page.items]))
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 목록')
      if (classified.kind === 'cancelled') return
      if (isRevocationFailure(classified)) { setMenus([]); setNextAfter(null); setLoaded(false) }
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
    setMenus([]); setMenusContext(''); setNextAfter(null); setLoaded(false); setFailure(null); setFeedback('')
    setEditingMenu(null); setDeleteTarget(null)
    menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null; setCanRetryMenuPhoto(false)
    if (hasStoreAccess && storeId) void loadMenus(storeId)
    return () => {
      abortRef.current?.abort(); abortRef.current = null; seqRef.current += 1
      menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const openEditor = (target?: ManagedMenu) => {
    setFailure(null)
    setFeedback('')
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
    setUploadingPhoto(true); setFailure(null)
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token) {
        setCanRetryMenuPhoto(attempt.hasPreservedBytes)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const uploaded = await attempt.upload(token, { signal: controller.signal })
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setImageAssetId(uploaded.item.id)
      setCanRetryMenuPhoto(false)
      menuPhotoAttemptRef.current = null
      setFeedback(`메뉴 원본 JPEG 업로드 완료 (${uploaded.item.width}×${uploaded.item.height} · 서버 계산 SHA-256 ${uploaded.item.sha256.slice(0, 12)}…).`)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 사진 업로드')
      if (classified.kind !== 'cancelled') {
        if (classified.backendCode === 'SOURCE_UPLOAD_EXPIRED' && attempt.hasPreservedBytes) {
          attempt.rotateKeyForExpiredReservation(`menu-photo:${Crypto.randomUUID()}`)
        }
        if (classified.kind === 'forbidden' || classified.kind === 'not-found') {
          attempt.dispose()
          if (menuPhotoAttemptRef.current === attempt) menuPhotoAttemptRef.current = null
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
      if (!token) { setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }); return }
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
        setMenus(prev => mergeById([created.item], prev))
        setLoaded(true)
        setEditingMenu(null)
        setFeedback(created.replayed ? '동일 요청 키로 기존 메뉴 등록 결과를 확인했습니다.' : '실제 Backend API에 새 메뉴를 등록했습니다.')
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
        setMenus(prev => prev.map(item => (item.id === updated.id ? updated : item)))
        setEditingMenu(null)
        setFeedback('실제 Backend API에 메뉴 변경사항을 저장했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 저장')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) { setMenus([]); setNextAfter(null); setLoaded(false) }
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
      if (!token) { setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }); return }
      await deleteOwnerManagedMenu(storeId, target.id, token, undefined, controller.signal)
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setMenus(prev => prev.filter(item => item.id !== target.id))
      setFeedback('실제 Backend API에서 메뉴를 삭제했습니다.')
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 삭제')
      if (classified.kind !== 'cancelled') setFailure(classified)
    } finally {
      if (seq === seqRef.current) { if (abortRef.current === controller) abortRef.current = null; setSaving(false) }
    }
  }

  const visibleMenus = menusContext === contextKey ? menus : []
  const visibleMenusLoaded = menusContext === contextKey && loaded
  const visibleMenusNextAfter = menusContext === contextKey ? nextAfter : null

  return (
    <AppScreen eyebrow="OWNER · BACKEND MENUS" title="메뉴 관리 (실제 API)" subtitle="PR #115 관리 목록(view=management)과 등록·수정·삭제 API를 실제 서버에 연결합니다.">
      <View style={styles.modeBanner}>
        <StatusBadge tone="green" label="실제 Backend API 연동" />
        <Text style={styles.small}>등록·수정·삭제는 실제 서버 DB와 광고 선택 목록에 즉시 반영됩니다.</Text>
      </View>

      <AppCard style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>관리할 매장 선택</Text>
          <AppButton variant="ghost" label="새로고침" style={styles.smallBtn} disabled={!storeId || loading} onPress={() => { if (storeId) void loadMenus(storeId) }} />
        </View>
        {backendOwnerStores.map(item => (
          <Pressable key={item.id} accessibilityRole="button" accessibilityState={{ selected: storeId === item.id }} onPress={() => setStoreId(item.id)} style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}>
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="메뉴 관리 목록 불러오는 중" description="view=management로 상세 메뉴 정보를 조회하고 있습니다." /> : null}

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
        <StatusView tone="empty" title="등록된 메뉴가 없어요" description="정상 빈 상태입니다. 새 메뉴를 등록해 광고 제작과 소비자 화면에 연결해 보세요." actionLabel="+ 새 메뉴 등록" onAction={() => openEditor()} />
      ) : null}

      {visibleMenus.map((menu) => {
        const reason = describeMenuUnavailability(menu)
        return (
          <AppCard key={menu.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.subHeading}>{menu.name}{menu.isFeatured ? ' · 대표' : ''}</Text>
              <StatusBadge tone={menu.adSelectable ? 'green' : 'gray'} label={menu.adSelectable ? '광고 선택 가능' : (reason ?? '선택 불가')} />
            </View>
            <Text style={styles.small}>
              {menu.price !== null ? `${menu.price.toLocaleString('ko-KR')}원` : '가격 미입력'} · 순서 {menu.displayOrder} · {menu.isPublic ? '공개' : '비공개'}
            </Text>
            {menu.description ? <Text style={styles.text}>{menu.description}</Text> : null}
            {menu.imageAssetId ? <Text style={styles.small}>메뉴 JPEG 자산 연결됨 ({menu.imageAssetId.slice(0, 8)}…)</Text> : null}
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
        <AppCard style={styles.editorCard}>
          <Text style={styles.heading}>{editingMenu === 'new' ? '새 메뉴 등록 (POST)' : '메뉴 수정 (PATCH · 충돌 감지)'}</Text>
          <FormField label="메뉴명" value={name} onChangeText={setName} maxLength={100} />
          <FormField label="가격 (원)" optional keyboardType="number-pad" value={price} onChangeText={v => setPrice(v.replace(/\D/g, ''))} helper="비워두면 가격 미입력(광고 선택 불가)" />
          <FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200자`} />
          <FormField label="표시 순서" keyboardType="number-pad" value={displayOrder} onChangeText={v => setDisplayOrder(v.replace(/\D/g, ''))} />
          <View style={styles.chips}>
            <Chip label={isSelling ? '판매 중' : '판매 중단'} selected={isSelling} onPress={() => setIsSelling(v => !v)} />
            <Chip label={isSoldOut ? '품절됨' : '재고 있음'} selected={isSoldOut} onPress={() => setIsSoldOut(v => !v)} />
            <Chip label={isPublic ? '공개' : '비공개'} selected={isPublic} onPress={() => setIsPublic(v => !v)} />
            <Chip label="대표 메뉴" selected={isFeatured} onPress={() => setIsFeatured(v => !v)} />
          </View>
          <View style={styles.rowActions}>
            <AppButton style={styles.halfBtn} variant="secondary" label={uploadingPhoto ? 'JPEG 업로드 중…' : imageAssetId ? '메뉴 사진 변경' : '메뉴 사진·JPEG 업로드'} loading={uploadingPhoto} disabled={uploadingPhoto || saving} onPress={() => void uploadMenuPhoto()} />
            {canRetryMenuPhoto ? <AppButton style={styles.halfBtn} variant="ghost" label="보존 JPEG 재시도" disabled={uploadingPhoto || saving} onPress={() => void retryMenuPhotoUpload()} /> : null}
            {imageAssetId ? <AppButton style={styles.halfBtn} variant="ghost" label="사진 해제" onPress={() => { menuPhotoAttemptRef.current?.dispose(); menuPhotoAttemptRef.current = null; setCanRetryMenuPhoto(false); setImageAssetId(null) }} /> : null}
          </View>
          <View style={styles.rowActions}>
            <AppButton style={styles.halfBtn} variant="ghost" label="취소" disabled={saving} onPress={() => setEditingMenu(null)} />
            <AppButton style={styles.halfBtn} label={saving ? '저장 중…' : '서버 저장'} loading={saving} disabled={saving || uploadingPhoto} onPress={() => void saveMenu()} />
          </View>
        </AppCard>
      ) : (
        <AppButton label="+ 새 메뉴 등록" disabled={!hasStoreAccess} onPress={() => openEditor()} />
      )}

      {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

      <ConfirmModal
        visible={Boolean(deleteTarget)}
        danger
        title="실제 메뉴를 삭제할까요?"
        description={deleteTarget ? `"${deleteTarget.name}" 메뉴를 실제 Backend에서 삭제합니다.` : ''}
        confirmLabel="메뉴 삭제"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeMenu()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
  )
}

export function BackendScheduleManagementScreen({ navigation, route }: ScheduleProps) {
  const { account, authPhase, getAccessToken, backendOwnerStores, hasOwnerAccess } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const requestedStoreId = route.params?.initialStoreId
  const [storeId, setStoreId] = useState(
    requestedStoreId && backendOwnerStores.some(s => s.id === requestedStoreId)
      ? requestedStoreId
      : (backendOwnerStores[0]?.id ?? ''),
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
    else { setLoading(true); setFailure(null) }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setSessions([]); setNextAfter(null); setLoaded(false)
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const [page, regPage] = await Promise.all([
        listOwnerManagedSessions(targetStoreId, token, { limit: PAGE_LIMIT, after, signal: controller.signal }),
        isAppend ? Promise.resolve(null) : listPublicRegions({ limit: 50, signal: controller.signal }).catch(() => ({ items: [], nextAfter: null })),
      ])
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      setFailure(null)
      setLoaded(true)
      setSessionsContext(capturedContext)
      setNextAfter(page.nextAfter)
      if (regPage) setRegions(regPage.items)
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
        setLoading(false); setLoadingMore(false)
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
        setFeedback(created.replayed ? '동일 요청 키로 기존 영업 일정 결과를 확인했습니다.' : '실제 Backend API에 새 영업 일정을 등록했습니다.')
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
        setFeedback('실제 Backend API에 영업 일정 변경사항을 저장했습니다.')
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
      setFeedback('실제 Backend API에서 영업 일정을 삭제했습니다.')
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

  return (
    <AppScreen eyebrow="OWNER · BACKEND SCHEDULE" title="영업 일정 관리 (실제 API)" subtitle="PR #115 영업 회차 관리(view=management)로 실제 일정을 등록·수정·조기 종료·삭제합니다.">
      <View style={styles.modeBanner}>
        <StatusBadge tone="green" label="실제 Backend API 연동" />
        <Text style={styles.small}>겹치는 확정 일정(409 SESSION_OVERLAP)과 동시 수정(409 VERSION_CONFLICT)을 서버에서 검증합니다.</Text>
      </View>

      <AppCard style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.heading}>관리할 매장 선택</Text>
          <AppButton variant="ghost" label="새로고침" style={styles.smallBtn} disabled={!storeId || loading} onPress={() => { if (storeId) void loadSessions(storeId) }} />
        </View>
        {backendOwnerStores.map(item => (
          <Pressable key={item.id} accessibilityRole="button" accessibilityState={{ selected: storeId === item.id }} onPress={() => setStoreId(item.id)} style={[styles.storeRow, storeId === item.id && styles.storeRowSelected]}>
            <Text style={styles.text}>{item.name}</Text>
            <Text style={styles.small}>{storeId === item.id ? '선택됨' : '선택'}</Text>
          </Pressable>
        ))}
      </AppCard>

      {loading ? <StatusView tone="loading" title="영업 일정 불러오는 중" description="view=management로 관리용 영업 회차를 조회하고 있습니다." /> : null}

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
        <StatusView tone="empty" title="등록된 영업 일정이 없어요" description="정상 빈 상태입니다. 새 영업 일정을 등록해 광고 작업과 공개 영업 정보에 연결하세요." actionLabel="+ 새 영업 일정 등록" onAction={() => openEditor()} />
      ) : null}

      {visibleSessions.map((session) => {
        const reason = describeSessionUnavailability(session)
        return (
          <AppCard key={session.id} style={styles.card}>
            <View style={styles.rowBetween}>
              <Text style={styles.subHeading}>{session.placeName ?? '장소 미지정'}</Text>
              <StatusBadge tone={session.adSelectable ? 'green' : 'gray'} label={session.adSelectable ? '광고 선택 가능' : (reason ?? '선택 불가')} />
            </View>
            <Text style={styles.small}>{formatKstSessionRange(session.startAt, session.endAt, session.earlyEndAt)}</Text>
            <Text style={styles.small}>상태: {session.status} · {session.isPublic ? '공개' : '비공개'}{session.regionCode ? ` · 지역 ${session.regionCode}` : ''}</Text>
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
        <AppCard style={styles.editorCard}>
          <Text style={styles.heading}>{editingSession === 'new' ? '새 영업 일정 등록 (POST)' : '영업 일정 수정 (PATCH · 충돌 감지)'}</Text>
          <View style={styles.rowActions}>
            <FormField style={styles.halfBtn} label="시작 날짜 (KST)" value={startDate} onChangeText={setStartDate} placeholder="2026-12-18" />
            <FormField style={styles.halfBtn} label="시작 시간" value={startTime} onChangeText={setStartTime} placeholder="11:00" />
          </View>
          <View style={styles.rowActions}>
            <FormField style={styles.halfBtn} label="종료 날짜 (KST)" value={endDate} onChangeText={setEndDate} placeholder="2026-12-18" />
            <FormField style={styles.halfBtn} label="종료 시간" value={endTime} onChangeText={setEndTime} placeholder="18:00" />
          </View>
          <FormField label="조기 종료 시간 (KST)" optional value={earlyEndTime} onChangeText={setEarlyEndTime} placeholder="16:30" helper="비워두면 조기 종료 해제" />
          <FormField label="영업 장소명" optional value={placeName} onChangeText={setPlaceName} maxLength={200} />
          {regions.length > 0 ? (
            <View style={styles.chipBlock}>
              <Text style={styles.subHeading}>지역 선택</Text>
              <View style={styles.chips}>
                <Chip label="미지정" selected={!regionCode} onPress={() => setRegionCode('')} />
                {regions.map(reg => (
                  <Chip key={reg.code} label={reg.name} selected={regionCode === reg.code} onPress={() => setRegionCode(reg.code)} />
                ))}
              </View>
            </View>
          ) : (
            <FormField label="지역 코드" optional value={regionCode} onChangeText={setRegionCode} autoCapitalize="none" />
          )}
          <View style={styles.rowActions}>
            <FormField style={styles.halfBtn} label="위도" optional value={latitude} onChangeText={setLatitude} placeholder="37.5665" />
            <FormField style={styles.halfBtn} label="경도" optional value={longitude} onChangeText={setLongitude} placeholder="126.9780" />
          </View>
          <View style={styles.chips}>
            {(['confirmed', 'draft', 'cancelled'] as const).map(item => (
              <Chip key={item} label={item === 'confirmed' ? '확정' : item === 'draft' ? '초안' : '취소'} selected={status === item} onPress={() => setStatus(item)} />
            ))}
            <Chip label="임시 휴무" selected={isClosedAll} onPress={() => setIsClosedAll(v => !v)} />
            <Chip label={isPublic ? '공개' : '비공개'} selected={isPublic} onPress={() => setIsPublic(v => !v)} />
          </View>
          <View style={styles.rowActions}>
            <AppButton style={styles.halfBtn} variant="ghost" label="취소" disabled={saving} onPress={() => setEditingSession(null)} />
            <AppButton style={styles.halfBtn} label={saving ? '저장 중…' : '서버 저장'} loading={saving} disabled={saving} onPress={() => void saveSession()} />
          </View>
        </AppCard>
      ) : (
        <AppButton label="+ 새 영업 일정 등록" disabled={!hasStoreAccess} onPress={() => openEditor()} />
      )}

      {feedback ? <Text accessibilityRole="alert" style={styles.feedback}>{feedback}</Text> : null}

      <ConfirmModal
        visible={Boolean(deleteTarget)}
        danger
        title="실제 영업 일정을 삭제할까요?"
        description="실제 Backend에서 해당 영업 회차를 삭제합니다."
        confirmLabel="일정 삭제"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeSession()}
      />
      <AppButton variant="ghost" label="관리 매장으로 돌아가기" onPress={() => navigation.goBack()} />
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  modeBanner: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: spacing.xs, padding: spacing.sm, borderRadius: radius.md, backgroundColor: colors.greenSoft },
  card: { gap: spacing.sm },
  editorCard: { gap: spacing.sm, backgroundColor: colors.orangeSoft },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  rowActions: { flexDirection: 'row', gap: spacing.sm },
  halfBtn: { flex: 1 },
  smallBtn: { minHeight: 34, paddingHorizontal: 10, paddingVertical: 6 },
  heading: { color: colors.brown, fontSize: 16, fontWeight: '900' },
  subHeading: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  text: { color: colors.brown, fontSize: 13, lineHeight: 20 },
  small: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  storeRow: { padding: spacing.md, borderRadius: 14, backgroundColor: colors.orangeSoft, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  storeRowSelected: { borderWidth: 1, borderColor: colors.orange },
  chipBlock: { gap: spacing.xs },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  previewImage: { width: '100%', height: 180, borderRadius: radius.md, resizeMode: 'cover' },
})
