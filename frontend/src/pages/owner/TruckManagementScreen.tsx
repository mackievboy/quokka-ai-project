import { MaterialCommunityIcons } from '@expo/vector-icons'
import * as ImagePicker from 'expo-image-picker'
import { useRef, useState } from 'react'
import { Image, Keyboard, Linking, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { Chip } from '../../components/Chip'
import { countGraphemes, LLM_AD_LIMITS } from '../../features/advertising/validation'
import { colors, radius, spacing } from '../../styles/theme'

export function TruckManagementScreen() {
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

const styles = StyleSheet.create({
  imageBox: { height: 242, overflow: 'hidden', borderRadius: 24, borderWidth: 1, borderColor: '#F0D9C1', backgroundColor: '#FFE6CB' },
  image: { width: '100%', height: '100%', resizeMode: 'cover' },
  editBadge: { position: 'absolute', right: 12, bottom: 12, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 12, paddingVertical: 8, borderRadius: radius.pill, backgroundColor: colors.brown },
  editText: { color: colors.white, fontSize: 11, fontWeight: '800' },
  form: { gap: spacing.lg },
  fieldLabel: { color: colors.brown, marginBottom: spacing.sm, fontSize: 13, fontWeight: '900' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  saved: { color: colors.green, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  error: { color: colors.danger, fontSize: 11, lineHeight: 17, textAlign: 'center' },
  info: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' },
  permission: { gap: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: '#FFF1EF' },
  dev: { flexDirection: 'row', gap: spacing.sm },
  devButton: { flex: 1 },
})
