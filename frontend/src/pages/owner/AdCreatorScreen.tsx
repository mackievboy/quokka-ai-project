import * as ImagePicker from 'expo-image-picker'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import type { AdvertisementDraft, ValidationIssue } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

const menus = ['붕어빵 (팥)', '붕어빵 (슈크림)', '직접 입력']
const tones = ['따뜻하고 맛있게', '귀엽고 발랄하게', '깔끔하고 믿음직하게']

export function AdCreatorScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const [selectedMenu, setSelectedMenu] = useState(menus[0]!)
  const [name, setName] = useState('붕어빵 (팥)')
  const [price, setPrice] = useState('2000')
  const [description, setDescription] = useState('겉은 바삭하고 속은 따뜻한 팥붕어빵')
  const [imageUri, setImageUri] = useState<string | null>(null)
  const [tone, setTone] = useState(tones[0]!)
  const [promotion, setPromotion] = useState('')
  const [issues, setIssues] = useState<ValidationIssue[]>([])
  const [permissionError, setPermissionError] = useState('')

  const chooseMenu = (value: string) => { setSelectedMenu(value); if (value !== '직접 입력') setName(value) }
  const issueFor = (field: string) => issues.find((issue) => issue.field === field)?.message
  const pickImage = async () => {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (!permission.granted) { setPermissionError('사진 권한이 거부되었습니다. 설정에서 권한을 허용하거나 사진 없이 흐름을 확인하세요.'); return }
    const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.8 })
    if (!result.canceled) { setImageUri(result.assets[0]?.uri ?? null); setPermissionError('') }
  }
  const next = () => {
    const nextIssues: ValidationIssue[] = []
    if (!name.trim()) nextIssues.push({ field: 'today.featured.name', code: 'required', message: '광고할 메뉴 이름을 입력해 주세요.' })
    if (price.trim() && !/^\d+$/.test(price)) nextIssues.push({ field: 'today.featured.price', code: 'invalid_integer', message: '가격은 0 이상의 정수로 입력해 주세요.' })
    if (!tone) nextIssues.push({ field: 'tone', code: 'required', message: '광고 분위기를 선택해 주세요.' })
    setIssues(nextIssues)
    if (nextIssues.length) return
    const draft: AdvertisementDraft = { featuredName: name.trim(), price: price.trim() ? Number(price) : null, description: description.trim(), imageUri, tone, promotion: promotion.trim() }
    navigation.navigate('OwnerAdReview', { draft })
  }

  return <AppScreen eyebrow="AI AD STUDIO · MOCK" title="오늘의 광고 만들기" subtitle="메뉴와 영업 정보를 입력하면 데모 광고 결과로 이어집니다.">
    <AppCard style={styles.form}>
      <Text style={styles.section}>1. 오늘 광고할 메뉴</Text>
      <View style={styles.chips}>{menus.map((item) => <Chip key={item} label={item} selected={selectedMenu === item} onPress={() => chooseMenu(item)} />)}</View>
      <FormField label="메뉴 이름" value={name} onChangeText={setName} error={issueFor('today.featured.name')} />
      <FormField label="가격" optional keyboardType="number-pad" value={price} onChangeText={(value) => setPrice(value.replace(/[^0-9]/g, ''))} error={issueFor('today.featured.price')} helper="비워 둘 수 있으며 0원도 허용합니다. LLM 내부 초안의 today.featured.price에 대응합니다." />
      <FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200 · Backend 공식 계약은 아직 미확정입니다.`} />
      <Pressable accessibilityRole="button" accessibilityLabel="메뉴 사진 선택" style={styles.upload} onPress={() => void pickImage()}>{imageUri ? <Image source={{ uri: imageUri }} style={styles.image} /> : <><Text style={styles.plus}>＋</Text><Text style={styles.uploadTitle}>메뉴 사진 선택</Text><Text style={styles.help}>선택한 사진은 이 기기에서만 미리 봅니다.</Text></>}</Pressable>
      {permissionError ? <Text accessibilityLiveRegion="polite" style={styles.error}>{permissionError}</Text> : null}
      <Text style={styles.section}>2. 광고 분위기</Text><View style={styles.chips}>{tones.map((item) => <Chip key={item} label={item} selected={tone === item} onPress={() => setTone(item)} />)}</View>
      <FormField label="프로모션" optional multiline value={promotion} onChangeText={setPromotion} placeholder="예: 오후 5시 이후 2개 구매 시 1개 추가" helper="혜택이 없다면 비워 두세요. 예약·결제 기능으로 연결되지 않습니다." />
    </AppCard>
    <AppButton label="광고 정보 최종 확인" onPress={next} />
    <Text style={styles.notice}>실제 OpenAI·ComfyUI·SNS API를 호출하지 않습니다.</Text>
  </AppScreen>
}

const styles = StyleSheet.create({ form: { gap: spacing.lg }, section: { color: colors.brown, fontSize: 17, fontWeight: '900' }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, upload: { minHeight: 150, alignItems: 'center', justifyContent: 'center', overflow: 'hidden', borderWidth: 1, borderStyle: 'dashed', borderColor: colors.orange, borderRadius: radius.md, backgroundColor: colors.orangeSoft }, image: { width: '100%', height: 190, resizeMode: 'cover' }, plus: { color: colors.orange, fontSize: 34, fontWeight: '900' }, uploadTitle: { color: colors.brown, fontWeight: '900' }, help: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, error: { color: colors.danger, fontSize: 11, lineHeight: 17 }, notice: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' } })
