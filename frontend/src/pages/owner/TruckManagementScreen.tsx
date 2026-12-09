import { MaterialCommunityIcons } from '@expo/vector-icons'
import * as ImagePicker from 'expo-image-picker'
import { useState } from 'react'
import { Image, Linking, Pressable, StyleSheet, Text, View } from 'react-native'

import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { FormField } from '../../components/FormField'
import { Chip } from '../../components/Chip'
import { colors, radius, spacing } from '../../styles/theme'

export function TruckManagementScreen() {
  const [imageUri, setImageUri] = useState<string | null>(null)
  const [name, setName] = useState('행복 붕어빵 트럭')
  const [description, setDescription] = useState('겉은 바삭하고 속은 촉촉한 붕어빵을 만나요!')
  const [category, setCategory] = useState('분식')
  const [area, setArea] = useState('서울 성동구')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved'>('idle')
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
    if (saveState === 'saving') return
    const next = { name: name.trim() ? '' : '상호명을 입력해 주세요.', description: description.trim() ? '' : '한 줄 소개를 입력해 주세요.', area: area.trim() ? '' : '대표 영업 지역을 입력해 주세요.' }
    setErrors(next)
    if (next.name || next.description || next.area) return
    setSaveFailed(false)
    setSaveState('saving')
    await new Promise((resolve) => setTimeout(resolve, 450))
    setSaveState('saved')
  }

  return (
    <AppScreen title="매장·푸드트럭 관리" subtitle="소비자에게 보일 대표 정보를 관리하세요.">
    <BrandHero eyebrow="YOUR STREET FOOD STORY" title={'우리 매장의\n첫인상을 예쁘게.'} description="사진 한 장으로 맛있는 기억을 남겨요." />
      <Pressable accessibilityRole="button" accessibilityLabel="매장 대표 사진 변경" style={styles.imageBox} onPress={pickImage}>
        <Image source={imageUri ? { uri: imageUri } : premiumPhotography.truck('happy-bungeo')} style={styles.image} />
        <View style={styles.editBadge}><MaterialCommunityIcons name="camera" size={20} color={colors.white} /><Text style={styles.editText}>사진 변경</Text></View>
      </Pressable>
      {uploadState === 'uploading' ? <Text style={styles.info}>이미지 업로드 진행 데모…</Text> : null}{uploadState === 'failed' ? <Text style={styles.error}>이미지 업로드에 실패했습니다. 다시 선택해 주세요.</Text> : null}{permissionError ? <View style={styles.permission}><Text style={styles.error}>사진 권한이 거부되었습니다.</Text><AppButton label="앱 설정 열기" variant="ghost" onPress={() => void Linking.openSettings()} /></View> : null}
      <AppCard style={styles.form}>
        <FormField label="상호명" value={name} onChangeText={setName} error={errors.name} />
        <View><Text style={styles.fieldLabel}>대표 카테고리</Text><View style={styles.chips}>{['한식', '분식', '디저트', '음료'].map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => { setCategory(item); setSaveState('idle') }} />)}</View></View>
        <FormField label="한 줄 소개" value={description} onChangeText={setDescription} multiline error={errors.description} />
        <FormField label="대표 영업 지역" value={area} onChangeText={setArea} error={errors.area} helper="공식 지역 catalog가 없어 현재는 자유 입력 Mock입니다." />
      </AppCard>
      {saveState === 'saved' ? <Text style={styles.saved}>✓ 앱 로컬 상태에 데모 저장되었습니다.</Text> : null}{saveFailed ? <Text style={styles.error}>저장에 실패했습니다. 입력 내용은 유지됩니다.</Text> : null}
      <AppButton loading={saveState === 'saving'} disabled={saveState === 'saving'} label="변경 내용 저장" onPress={() => void save()} />
      {__DEV__ ? <View style={styles.dev}><AppButton style={styles.devButton} label="업로드 실패" variant="ghost" onPress={() => setUploadState('failed')} /><AppButton style={styles.devButton} label="저장 실패" variant="ghost" onPress={() => { setSaveState('idle'); setSaveFailed(true) }} /></View> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  imageBox: { height: 236, overflow: 'hidden', borderRadius: 23, backgroundColor: '#F3DDBF' },
  image: { width: '100%', height: '100%', resizeMode: 'cover' },
  editBadge: { position: 'absolute', right: 13, bottom: 13, flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 13, paddingVertical: 9, borderRadius: radius.pill, backgroundColor: 'rgba(47,29,17,0.88)' },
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
