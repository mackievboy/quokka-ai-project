import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import * as Crypto from 'expo-crypto'
import * as ImagePicker from 'expo-image-picker'
import { useEffect, useRef, useState } from 'react'
import { Image, Keyboard, Platform, Pressable, StyleSheet, Switch, Text, View } from 'react-native'

import type { MenuItem } from '../../api/models'
import {
  classifyOwnerManagementError,
  createOwnerManagedMenu,
  deleteOwnerManagedMenu,
  listOwnerManagedMenus,
  patchOwnerManagedMenu,
  type ManagedMenu,
  type OwnerManagementFailure,
  type OwnerSourceAssetImageSource,
} from '../../api/ownerManagement'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { describeMenuUnavailability } from '../../features/ownerApi/adFlow'
import {
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  createSourceAssetPreviewMapController,
  readAndNormalizePickedPhoto,
  type ManagedPreviewController,
  type ManagedPreviewMapController,
  type PreparedJpegUploadAttempt,
} from '../../features/ownerApi/sourceJpegPicker'
import type { PreparedSourceJpeg } from '../../features/ownerApi/sourceJpegNormalizer'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type LocalMenu = MenuItem & { imageUri?: string; description: string; soldOut: boolean; featured?: boolean }
const initialMenus: LocalMenu[] = [
  { id: 'redbean', name: '붕어빵 (팥)', price: 2000, emoji: '🐟', description: '달콤한 팥이 가득한 대표 메뉴', soldOut: false },
  { id: 'cream', name: '붕어빵 (슈크림)', price: 2000, emoji: '🥐', description: '부드러운 슈크림 붕어빵', soldOut: false },
  { id: 'mini', name: '미니 붕어빵 (5개)', price: 4000, emoji: '🧇', description: '나눠 먹기 좋은 미니 세트', soldOut: true },
]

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

function failureTitle(failure: OwnerManagementFailure): string {
  if (failure.kind === 'auth') return '로그인이 만료되었어요'
  if (failure.kind === 'forbidden') return '메뉴 관리 권한이 없어요'
  if (failure.kind === 'not-found') return '메뉴 정보를 찾을 수 없어요'
  if (failure.kind === 'conflict') return '메뉴 정보가 먼저 변경되었어요'
  if (failure.kind === 'unavailable') return '잠시 후 다시 시도해 주세요'
  return '메뉴 요청을 처리하지 못했어요'
}

async function pickAndNormalizeMenuJpeg(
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

function MenuToolButton({ color = colors.brown, disabled = false, icon, label, onPress }: { color?: string; disabled?: boolean; icon: keyof typeof MaterialCommunityIcons.glyphMap; label: string; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.toolButton, disabled && styles.toolButtonDisabled, pressed && !disabled && styles.toolButtonPressed]}
    >
      <MaterialCommunityIcons name={icon} size={20} color={color} />
    </Pressable>
  )
}

function BackendMenuManagementScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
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
  const storeId = selectedBackendStoreId || (backendOwnerStores[0]?.id ?? '')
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
  const [menuFilter, setMenuFilter] = useState<'all' | 'available' | 'sold-out'>('all')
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
  const [fieldErrors, setFieldErrors] = useState({ name: '', price: '' })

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
      if (isRevocationFailure(classified)) clearMenuSessionState()
      setFailure(classified)
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    clearMenuSessionState()
    setFailure(null)
    menuPhotoAttemptRef.current?.dispose()
    menuPhotoAttemptRef.current = null
    setCanRetryMenuPhoto(false)
    if (hasStoreAccess && storeId) void loadMenus(storeId)
    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
      menuListPreviewRef.current?.clear()
      editorPreviewRef.current?.clear()
      menuPhotoAttemptRef.current?.dispose()
      menuPhotoAttemptRef.current = null
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const openEditor = (target?: ManagedMenu) => {
    setFailure(null)
    setFeedback('')
    setFieldErrors({ name: '', price: '' })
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
      setName('')
      setPrice('')
      setDescription('')
      setIsSelling(true)
      setIsSoldOut(false)
      setIsPublic(true)
      setIsFeatured(false)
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
    setUploadingPhoto(true)
    setFailure(null)
    setFeedback('')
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
      setFeedback('메뉴 사진 업로드가 완료되었습니다. 저장 버튼을 눌러 메뉴에 반영해 주세요.')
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
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setUploadingPhoto(false)
      }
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
    const picked = await pickAndNormalizeMenuJpeg(convertController.signal)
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

  const toggleSoldOut = async (menu: ManagedMenu) => {
    if (!storeId || !hasStoreAccess || saving || uploadingPhoto) return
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
        clearMenuSessionState()
        setFailure({ kind: 'auth', httpStatus: 401, fields: [], message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const updated = await patchOwnerManagedMenu(
        storeId,
        menu.id,
        { isSoldOut: !menu.isSoldOut, expectedUpdatedAt: menu.updatedAt },
        token,
        undefined,
        controller.signal,
      )
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const nextMenus = menus.map(item => (item.id === updated.id ? updated : item))
      setMenus(nextMenus)
      if (editingMenu && editingMenu !== 'new' && editingMenu.id === updated.id) {
        setEditingMenu(updated)
      }
      await syncMenuListPreviews(storeId, nextMenus, token, controller, seq, capturedContext)
      setFeedback(updated.isSoldOut ? `"${updated.name}" 메뉴를 품절로 변경했습니다.` : `"${updated.name}" 메뉴 판매를 재개했습니다.`)
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 상태 변경')
      if (classified.kind !== 'cancelled') {
        if (isRevocationFailure(classified)) clearMenuSessionState()
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setSaving(false)
      }
    }
  }

  const saveMenu = async () => {
    Keyboard.dismiss()
    if (!storeId || !editingMenu || !hasStoreAccess || saving) return
    const trimmedName = name.trim()
    const trimmedPrice = price.trim()
    const parsedPrice = trimmedPrice === '' ? null : Number(trimmedPrice)
    const nextFieldErrors = {
      name: trimmedName ? '' : '메뉴명을 입력해 주세요.',
      price: parsedPrice !== null && (!Number.isInteger(parsedPrice) || parsedPrice < 0 || parsedPrice > 100_000_000)
        ? '가격은 0 이상 1억 이하의 정수로 입력해 주세요.'
        : '',
    }
    setFieldErrors(nextFieldErrors)
    if (nextFieldErrors.name || nextFieldErrors.price) return

    const parsedOrder = Number(displayOrder.trim() || '0')
    if (!Number.isInteger(parsedOrder) || parsedOrder < 0) {
      setFailure({ kind: 'validation', fields: ['display_order'], message: '표시 순서는 0 이상의 정수여야 합니다.' })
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
        setFeedback(created.replayed ? '동일 요청으로 이미 등록된 메뉴를 확인했습니다.' : '✓ 새 메뉴를 등록했습니다.')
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
        setFeedback('✓ 메뉴 정보를 저장하고 최신 상태를 확인했습니다.')
      }
    } catch (caught) {
      if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
      const classified = classifyOwnerManagementError(caught, '메뉴 저장')
      if (classified.kind !== 'cancelled') {
        setFeedback('')
        if (isRevocationFailure(classified)) clearMenuSessionState()
        setFailure(classified)
      }
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setSaving(false)
      }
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
    setSaving(true)
    setDeleteTarget(null)
    setFailure(null)
    setFeedback('')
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
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setSaving(false)
      }
    }
  }

  const visibleMenusAll = menusContext === contextKey ? menus : []
  const visibleMenusLoaded = menusContext === contextKey && loaded
  const visibleMenusNextAfter = menusContext === contextKey ? nextAfter : null
  const visibleMenuPreviews = menusContext === contextKey ? menuPreviews : {}
  const visibleEditorPhotoPreview = menusContext === contextKey ? editorPhotoPreview : null
  const filteredMenus = visibleMenusAll.filter((menu) => (
    menuFilter === 'all' ? true : menuFilter === 'sold-out' ? menu.isSoldOut : !menu.isSoldOut
  ))
  const hasUnsavedMenuPhotoChange = Boolean(
    editingMenu
    && (editingMenu === 'new' ? imageAssetId !== null : imageAssetId !== editingMenu.imageAssetId),
  )

  return (
    <AppScreen eyebrow="OWNER / MENU CURATION" title="메뉴 관리" subtitle="메뉴를 추가하고 판매 상태와 사진을 관리하세요.">
      {backendOwnerStores.length > 1 ? (
        <AppCard style={styles.selectorCard}>
          <View style={styles.rowBetween}>
            <Text style={styles.editorLabelInline}>관리 매장 선택</Text>
            <Pressable accessibilityRole="button" disabled={!storeId || loading} onPress={() => { if (storeId) void loadMenus(storeId) }}>
              <Text style={styles.refreshText}>새로고침</Text>
            </Pressable>
          </View>
          <View style={styles.chipsWrap}>
            {backendOwnerStores.map(item => (
              <Chip
                key={item.id}
                label={item.name}
                selected={storeId === item.id}
                onPress={() => setSelectedBackendStoreId(item.id)}
              />
            ))}
          </View>
        </AppCard>
      ) : null}

      <View style={styles.stateChips}>
        <Chip label={`전체 (${visibleMenusAll.length})`} selected={menuFilter === 'all'} onPress={() => setMenuFilter('all')} />
        <Chip label={`판매 중 (${visibleMenusAll.filter(item => !item.isSoldOut).length})`} selected={menuFilter === 'available'} onPress={() => setMenuFilter('available')} />
        <Chip label={`품절 (${visibleMenusAll.filter(item => item.isSoldOut).length})`} selected={menuFilter === 'sold-out'} onPress={() => setMenuFilter('sold-out')} />
      </View>

      {loading ? <StatusView tone="loading" title="메뉴 목록을 불러오는 중이에요" description="등록된 메뉴 정보를 확인하고 있습니다." /> : null}

      {failure ? (
        <StatusView
          tone={isRevocationFailure(failure) ? 'locked' : 'error'}
          title={failureTitle(failure)}
          description={failure.message}
          actionLabel={failure.kind === 'auth' ? '다시 로그인' : '목록 다시 조회'}
          onAction={failure.kind === 'auth' ? () => navigation.replace('OwnerLogin', { intent: 'profile' }) : () => { if (storeId) void loadMenus(storeId) }}
        />
      ) : null}

      {!loading && visibleMenusLoaded && !failure && filteredMenus.length === 0 ? (
        <StatusView
          tone="empty"
          title={visibleMenusAll.length ? '조건에 맞는 메뉴가 없어요' : '등록된 메뉴가 없어요'}
          description={visibleMenusAll.length ? '판매 상태 필터를 전체로 바꿔 확인해 보세요.' : '메뉴를 추가하면 매장 소개와 광고 제작에 사용할 수 있습니다.'}
          actionLabel={visibleMenusAll.length ? '전체 메뉴 보기' : '+ 첫 메뉴 추가'}
          onAction={() => visibleMenusAll.length ? setMenuFilter('all') : openEditor()}
        />
      ) : null}

      {filteredMenus.length > 0 ? (
        <View style={styles.list}>
          {filteredMenus.map((menu) => {
            const menuPreview = menu.imageAssetId ? (visibleMenuPreviews[menu.id] ?? null) : null
            const reason = describeMenuUnavailability(menu)
            return (
              <AppCard key={menu.id} style={styles.menu}>
                {menuPreview ? (
                  <Image
                    key={`${storeId}:${menu.id}:${menu.imageAssetId}:${previewRevision}`}
                    source={menuPreview}
                    style={styles.photo}
                  />
                ) : (
                  <View style={styles.emoji}>
                    <MaterialCommunityIcons name="food-outline" size={26} color={colors.orange} />
                  </View>
                )}
                <View style={styles.copy}>
                  <View style={styles.nameRow}>
                    <Text style={styles.name}>{menu.name}</Text>
                    {menu.isFeatured ? <Text style={styles.featuredTag}>대표</Text> : null}
                    {menu.isSoldOut ? <Text style={styles.soldOut}>품절</Text> : null}
                  </View>
                  <Text style={styles.description} numberOfLines={1}>
                    {menu.description || (!menu.isPublic ? '비공개 메뉴' : reason || '설명 없음')}
                  </Text>
                  <Text style={styles.price}>
                    {menu.price === null ? '가격 미입력' : menu.price === 0 ? '무료' : `${menu.price.toLocaleString('ko-KR')}원`}
                  </Text>
                  <View style={styles.quickActionRow}>
                    <Chip
                      label={menu.isSoldOut ? '판매 재개' : '즉시 품절'}
                      selected={menu.isSoldOut}
                      onPress={() => void toggleSoldOut(menu)}
                    />
                  </View>
                </View>
                <View style={styles.toolsCompact}>
                  <MenuToolButton label={`${menu.name} 수정`} icon="pencil-outline" disabled={saving || uploadingPhoto} onPress={() => openEditor(menu)} />
                  <MenuToolButton label={`${menu.name} 삭제`} icon="trash-can-outline" color={colors.danger} disabled={saving || uploadingPhoto} onPress={() => setDeleteTarget(menu)} />
                </View>
              </AppCard>
            )
          })}
        </View>
      ) : null}

      {visibleMenusNextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="메뉴 더 불러오기"
          loading={loadingMore}
          disabled={loading || loadingMore}
          onPress={() => { if (storeId && visibleMenusNextAfter) void loadMenus(storeId, visibleMenusNextAfter) }}
        />
      ) : null}

      {editingMenu ? (
        <View style={styles.editor}>
          <View style={styles.rowBetween}>
            <Text style={styles.editorTitle}>{editingMenu === 'new' ? '새 메뉴 추가' : '메뉴 수정'}</Text>
            {hasUnsavedMenuPhotoChange ? <StatusBadge tone="orange" label="사진 변경 미저장" /> : null}
          </View>

          <View style={styles.photoSection}>
            <Text style={styles.sectionSubLabel}>메뉴 사진</Text>
            {visibleEditorPhotoPreview && !editorPreviewError ? (
              <Image
                key={`${storeId}:editor:${imageAssetId ?? 'none'}:${previewRevision}`}
                source={visibleEditorPhotoPreview}
                style={styles.preview}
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
                <Text style={styles.photoPlaceholderTitle}>
                  {imageAssetId && editorPreviewError ? '미리보기를 불러오지 못했어요' : '메뉴 사진을 추가해 보세요'}
                </Text>
                <Text style={styles.photoPlaceholderDesc}>사진이 있으면 손님이 메뉴를 더 쉽게 고를 수 있어요.</Text>
              </Pressable>
            )}
            <View style={styles.photoControlsRow}>
              <AppButton
                style={styles.photoPrimaryBtn}
                variant="secondary"
                label={uploadingPhoto ? '사진 업로드 중…' : imageAssetId ? '사진 변경' : '사진 추가'}
                loading={uploadingPhoto}
                disabled={uploadingPhoto || saving}
                onPress={() => void uploadMenuPhoto()}
              />
              {canRetryMenuPhoto ? (
                <Pressable
                  accessibilityRole="button"
                  disabled={uploadingPhoto || saving}
                  onPress={() => void retryMenuPhotoUpload()}
                  style={styles.photoTextAction}
                >
                  <Text style={styles.photoRetryText}>다시 시도</Text>
                </Pressable>
              ) : null}
              {imageAssetId ? (
                <Pressable
                  accessibilityRole="button"
                  disabled={uploadingPhoto || saving}
                  onPress={() => {
                    menuPhotoAttemptRef.current?.dispose()
                    menuPhotoAttemptRef.current = null
                    setCanRetryMenuPhoto(false)
                    setImageAssetId(null)
                    editorPreviewRef.current?.clear()
                    setEditorPhotoPreview(null)
                    setEditorPreviewError(false)
                  }}
                  style={styles.photoTextAction}
                >
                  <Text style={styles.photoDeleteText}>사진 삭제</Text>
                </Pressable>
              ) : null}
            </View>
          </View>

          <View style={styles.hairline} />

          <FormField label="메뉴명" value={name} onChangeText={(v) => { setName(v); setFieldErrors(prev => ({ ...prev, name: '' })) }} maxLength={100} error={fieldErrors.name} />
          <FormField label="가격 (원)" optional keyboardType="number-pad" value={price} onChangeText={(v) => { setPrice(v.replace(/\D/g, '')); setFieldErrors(prev => ({ ...prev, price: '' })) }} error={fieldErrors.price} helper="가격을 입력해야 광고 제작에서 선택할 수 있어요." />
          <FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200자`} />
          <FormField label="표시 순서" keyboardType="number-pad" value={displayOrder} onChangeText={v => setDisplayOrder(v.replace(/\D/g, ''))} />

          <View style={styles.hairline} />

          <View style={styles.settingGroup}>
            <Text style={styles.sectionSubLabel}>판매 상태</Text>
            <View style={styles.segmentWrap}>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: isSelling && !isSoldOut }}
                onPress={() => { setIsSelling(true); setIsSoldOut(false) }}
                style={[styles.segmentBtn, isSelling && !isSoldOut && styles.segmentBtnActive]}
              >
                <Text style={[styles.segmentText, isSelling && !isSoldOut && styles.segmentTextActive]}>판매 중</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: isSelling && isSoldOut }}
                onPress={() => { setIsSelling(true); setIsSoldOut(true) }}
                style={[styles.segmentBtn, isSelling && isSoldOut && styles.segmentBtnActive]}
              >
                <Text style={[styles.segmentText, isSelling && isSoldOut && styles.segmentTextActive]}>품절</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: !isSelling }}
                onPress={() => { setIsSelling(false); setIsSoldOut(false) }}
                style={[styles.segmentBtn, !isSelling && styles.segmentBtnActive]}
              >
                <Text style={[styles.segmentText, !isSelling && styles.segmentTextActive]}>판매 중단</Text>
              </Pressable>
            </View>
          </View>

          <View style={styles.settingGroup}>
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

          <View style={styles.switchRow}>
            <View style={styles.switchCopy}>
              <Text style={styles.switchTitle}>대표 메뉴로 설정</Text>
              <Text style={styles.switchDesc}>매장 상단과 광고 제작에서 대표 메뉴로 강조돼요.</Text>
            </View>
            <Switch
              value={isFeatured}
              onValueChange={setIsFeatured}
              trackColor={{ false: '#E5DCD2', true: colors.orange }}
              thumbColor={colors.white}
            />
          </View>

          <View style={styles.editorFooter}>
            <AppButton loading={saving} disabled={saving || uploadingPhoto} label={saving ? '저장 중…' : '저장'} onPress={() => void saveMenu()} />
            <Pressable
              accessibilityRole="button"
              disabled={saving}
              onPress={() => { editorPreviewRef.current?.clear(); setEditorPhotoPreview(null); setEditingMenu(null) }}
              style={styles.cancelLink}
            >
              <Text style={styles.cancelLinkText}>취소</Text>
            </Pressable>
          </View>
        </View>
      ) : (
        <AppButton label="+ 메뉴 추가" disabled={!hasStoreAccess} onPress={() => openEditor()} />
      )}

      {feedback ? <Text accessibilityRole="alert" style={styles.saved}>{feedback}</Text> : null}

      <ConfirmModal
        visible={Boolean(deleteTarget)}
        danger
        title="메뉴를 삭제할까요?"
        description={deleteTarget ? `"${deleteTarget.name}" 메뉴를 삭제합니다. 삭제한 메뉴는 되돌릴 수 없습니다.` : ''}
        confirmLabel="삭제"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeMenu()}
      />
    </AppScreen>
  )
}

function MockMenuManagementScreen() {
  const premiumPhotography = useMockPhotography()
  const [menus, setMenus] = useState(initialMenus)
  const [menuFilter, setMenuFilter] = useState<'all' | 'available' | 'sold-out'>('all')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [price, setPrice] = useState('')
  const [description, setDescription] = useState('')
  const [soldOut, setSoldOut] = useState(false)
  const [imageUri, setImageUri] = useState<string | undefined>()
  const [featured, setFeatured] = useState(false)
  const [errors, setErrors] = useState({ name: '', price: '' })
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'failed'>('idle')
  const saveLockRef = useRef(false)
  const openForm = (menu?: LocalMenu) => { setEditingId(menu?.id ?? 'new'); setName(menu?.name ?? ''); setPrice(menu ? String(menu.price) : ''); setDescription(menu?.description ?? ''); setSoldOut(menu?.soldOut ?? false); setFeatured(menu?.featured ?? false); setImageUri(menu?.imageUri); setErrors({ name: '', price: '' }); setSaveState('idle') }
  const pickImage = async () => { const permission = await ImagePicker.requestMediaLibraryPermissionsAsync(); if (!permission.granted) { setSaveState('failed'); return }; const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'] }); if (!result.canceled) setImageUri(result.assets[0]?.uri) }
  const save = async () => { if (saveLockRef.current || saveState === 'saving') return; const next = { name: name.trim() ? '' : '메뉴명을 입력해 주세요.', price: /^\d+$/.test(price) && Number.isSafeInteger(Number(price)) ? '' : '가격은 0 이상의 안전한 정수로 입력해 주세요.' }; setErrors(next); if (next.name || next.price) return; saveLockRef.current = true; setSaveState('saving'); await new Promise((resolve) => setTimeout(resolve, 350)); const data = { name: name.trim(), price: Number(price), description: description.trim(), soldOut, featured, imageUri }; if (editingId === 'new') setMenus((current) => [...(featured ? current.map((menu) => ({ ...menu, featured: false })) : current), { id: `menu-${Date.now()}`, emoji: '🍽️', ...data }]); else setMenus((current) => current.map((menu) => menu.id === editingId ? { ...menu, ...data } : featured ? { ...menu, featured: false } : menu)); saveLockRef.current = false; setEditingId(null); setSaveState('saved') }
  const move = (index: number, direction: -1 | 1) => setMenus((current) => { const target = index + direction; if (target < 0 || target >= current.length) return current; const next = [...current]; [next[index], next[target]] = [next[target]!, next[index]!]; return next })
  const visibleMenus = menus.filter((menu) => menuFilter === 'all' ? true : menuFilter === 'sold-out' ? menu.soldOut : !menu.soldOut)
  return <AppScreen eyebrow="OWNER / MENU CURATION" title="메뉴 관리" subtitle="메뉴를 추가하고 수정하거나 순서를 변경하세요.">
    <Text style={styles.description}>개발용 메뉴 미리보기입니다. 실제 판매·품절 상태는 서버에 반영되지 않습니다.</Text>
    <View style={styles.stateChips}>
      <Chip label={`전체 (${menus.length})`} selected={menuFilter === 'all'} onPress={() => setMenuFilter('all')} />
      <Chip label={`판매 중 (${menus.filter((item) => !item.soldOut).length})`} selected={menuFilter === 'available'} onPress={() => setMenuFilter('available')} />
      <Chip label={`품절 (${menus.filter((item) => item.soldOut).length})`} selected={menuFilter === 'sold-out'} onPress={() => setMenuFilter('sold-out')} />
    </View>
    {visibleMenus.length ? <View style={styles.list}>{visibleMenus.map((menu) => {
      const index = menus.findIndex((item) => item.id === menu.id)
      return <AppCard key={menu.id} style={styles.menu}><Image source={menu.imageUri ? { uri: menu.imageUri } : premiumPhotography.menu(menu.id)} style={styles.photo} /><View style={styles.copy}><View style={styles.nameRow}><Text style={styles.name}>{menu.name}</Text>{menu.featured ? <Text style={styles.soldOut}>대표</Text> : null}{menu.soldOut ? <Text style={styles.soldOut}>품절</Text> : null}</View><Text style={styles.description} numberOfLines={1}>{menu.description || '설명 없음'}</Text><Text style={styles.price}>{menu.price === 0 ? '무료' : `${menu.price.toLocaleString()}원`}</Text><Chip label={menu.soldOut ? '판매 재개' : '즉시 품절'} selected={menu.soldOut} onPress={() => setMenus((current) => current.map((item) => item.id === menu.id ? { ...item, soldOut: !item.soldOut } : item))} /></View><View style={styles.tools}><MenuToolButton label="위로 이동" icon="chevron-up" onPress={() => move(index, -1)} /><MenuToolButton label="아래로 이동" icon="chevron-down" onPress={() => move(index, 1)} /><MenuToolButton label={`${menu.name} 수정`} icon="pencil-outline" onPress={() => openForm(menu)} /><MenuToolButton label={`${menu.name} 삭제`} icon="trash-can-outline" color={colors.danger} onPress={() => setDeleteId(menu.id)} /></View></AppCard>
    })}</View> : <StatusView tone="empty" title={menus.length ? '조건에 맞는 메뉴가 없어요' : '등록된 메뉴가 없어요'} description={menus.length ? '판매 상태 필터를 전체로 바꿔 확인해 보세요.' : '메뉴를 추가하면 소비자 상세와 광고 제작에 사용할 수 있습니다.'} actionLabel={menus.length ? '전체 메뉴 보기' : '첫 메뉴 추가'} onAction={() => menus.length ? setMenuFilter('all') : openForm()} />}
    {editingId ? <AppCard style={styles.editor}><Text style={styles.editorTitle}>{editingId === 'new' ? '새 메뉴 추가' : '메뉴 수정'}</Text><FormField label="메뉴명" value={name} onChangeText={setName} error={errors.name} /><FormField label="가격" keyboardType="number-pad" value={price} onChangeText={(value) => setPrice(value.replace(/\D/g, ''))} error={errors.price} /><FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200자`} /><View><Text style={styles.editorLabel}>판매 상태</Text><View style={styles.stateChips}><Chip label="판매 중" selected={!soldOut} onPress={() => setSoldOut(false)} /><Chip label="품절" selected={soldOut} onPress={() => setSoldOut(true)} /></View></View><Chip label="대표 메뉴로 표시" selected={featured} onPress={() => setFeatured((value) => !value)} /><AppButton variant="secondary" label={imageUri ? '메뉴 사진 다시 선택' : '메뉴 사진 선택'} onPress={() => void pickImage()} />{imageUri ? <Image source={{ uri: imageUri }} style={styles.preview} /> : null}<View style={styles.actions}><AppButton disabled={saveState === 'saving'} style={styles.button} variant="ghost" label="취소" onPress={() => setEditingId(null)} /><AppButton loading={saveState === 'saving'} disabled={saveState === 'saving'} style={styles.button} label="저장" onPress={() => void save()} /></View></AppCard> : <AppButton label="+ 메뉴 추가" onPress={() => openForm()} />}
    {saveState === 'saved' ? <Text style={styles.saved}>✓ 메뉴 미리보기에 반영했습니다.</Text> : null}{saveState === 'failed' ? <Text style={styles.error}>사진 권한이 없어 이미지를 선택하지 못했습니다. 메뉴 정보는 계속 수정할 수 있습니다.</Text> : null}
    <ConfirmModal visible={Boolean(deleteId)} danger title="메뉴를 삭제할까요?" description="삭제한 메뉴는 되돌릴 수 없습니다." confirmLabel="삭제" onCancel={() => setDeleteId(null)} onConfirm={() => { setMenus((current) => current.filter((item) => item.id !== deleteId)); setDeleteId(null) }} />
  </AppScreen>
}

export function MenuManagementScreen() {
  const { ownerApiMode } = useAppState()
  return ownerApiMode === 'backend' ? <BackendMenuManagementScreen /> : <MockMenuManagementScreen />
}

const styles = StyleSheet.create({
  selectorCard: { gap: spacing.sm },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  editorLabelInline: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  refreshText: { color: colors.orange, fontSize: 12, fontWeight: '800' },
  chipsWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  list: { gap: spacing.sm },
  menu: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, padding: spacing.md },
  emoji: { width: 62, height: 62, alignItems: 'center', justifyContent: 'center', borderRadius: 17, backgroundColor: colors.orangeSoft },
  emojiText: { fontSize: 27 },
  photo: { width: 62, height: 62, borderRadius: 17 },
  copy: { flex: 1, minWidth: 0 },
  nameRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: spacing.xs },
  name: { flexShrink: 1, color: colors.brown, fontSize: 14, fontWeight: '900' },
  featuredTag: { paddingHorizontal: 7, paddingVertical: 3, color: colors.orangeDark, backgroundColor: colors.orangeSoft, borderRadius: radius.pill, fontSize: 9, fontWeight: '900' },
  soldOut: { paddingHorizontal: 7, paddingVertical: 3, color: colors.danger, backgroundColor: '#FCE8E5', borderRadius: radius.pill, fontSize: 9, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: 3, fontSize: 10 },
  price: { color: colors.brownSoft, marginTop: 4, fontSize: 12 },
  quickActionRow: { marginTop: spacing.xs, alignItems: 'flex-start' },
  tools: { width: 92, flexShrink: 0, flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 4 },
  toolsCompact: { flexShrink: 0, flexDirection: 'column', gap: 6 },
  toolButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, borderRadius: 22, backgroundColor: colors.surfaceStrong },
  toolButtonDisabled: { opacity: 0.45 },
  toolButtonPressed: { opacity: 0.72, transform: [{ scale: 0.96 }] },
  editor: { gap: spacing.md, padding: 18, borderRadius: 22, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 },
  editorTitle: { color: colors.brown, fontSize: 17, fontWeight: '900', letterSpacing: -0.3 },
  editorLabel: { color: colors.brown, marginBottom: spacing.sm, fontSize: 13, fontWeight: '900' },
  sectionSubLabel: { color: colors.brownSoft, fontSize: 12, fontWeight: '800' },
  hairline: { height: 1, backgroundColor: '#F3E9DF' },
  photoSection: { gap: spacing.sm },
  photoPlaceholder: { minHeight: 136, borderRadius: 16, borderWidth: 1, borderStyle: 'dashed', borderColor: '#E8D5C3', backgroundColor: '#FFFBF7', alignItems: 'center', justifyContent: 'center', padding: spacing.md, gap: 4 },
  photoPlaceholderTitle: { color: colors.brown, fontSize: 13, fontWeight: '800', marginTop: 2 },
  photoPlaceholderDesc: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' },
  photoControlsRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  photoPrimaryBtn: { flex: 1 },
  photoTextAction: { paddingHorizontal: 10, paddingVertical: 10 },
  photoRetryText: { color: colors.orangeDark, fontSize: 12, fontWeight: '800' },
  photoDeleteText: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  settingGroup: { gap: spacing.xs },
  segmentWrap: { flexDirection: 'row', padding: 4, borderRadius: 14, backgroundColor: '#F5EDE4', gap: 4 },
  segmentBtn: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 10, borderRadius: 11 },
  segmentBtnActive: { backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.08, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  segmentText: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },
  segmentTextActive: { color: colors.brown, fontWeight: '900' },
  switchRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm, paddingVertical: 6 },
  switchCopy: { flex: 1, gap: 2 },
  switchTitle: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  switchDesc: { color: colors.brownSoft, fontSize: 11, lineHeight: 16 },
  editorFooter: { gap: spacing.xs, paddingTop: spacing.xs },
  cancelLink: { alignItems: 'center', paddingVertical: 10 },
  cancelLinkText: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  stateChips: { flexDirection: 'row', gap: spacing.sm },
  preview: { width: '100%', height: 176, borderRadius: 16, resizeMode: 'cover' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  button: { flex: 1 },
  saved: { color: colors.green, fontSize: 12, fontWeight: '900', textAlign: 'center' },
  error: { color: colors.danger, fontSize: 11, lineHeight: 17, textAlign: 'center' },
})
