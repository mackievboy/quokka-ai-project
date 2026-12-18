import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import * as ImagePicker from 'expo-image-picker'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useRef, useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { LLM_AD_LIMITS, countInputGraphemesWithinRawLimit, validateAdGenerationInput } from '../../features/advertising/validation'
import type { AdvertisementDraft, ValidationIssue } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

const tones = ['따뜻하고 맛있게', '귀엽고 발랄하게', '깔끔하고 믿음직하게']
const descriptionGuidance = '음식의 맛, 향, 식감, 재료, 조리 방법을 자세히 설명할수록 AI가 더욱 매력적인 광고를 만들 수 있어요!'
const inputCountLabel = (value: string, visibleLimit: number) => {
  const count = countInputGraphemesWithinRawLimit(value, visibleLimit)
  return count === null
    ? `입력 원문 제한 초과 (입력 내용을 줄여 주세요)`
    : `${count}/${visibleLimit}자`
}

export function AdCreatorScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const [name, setName] = useState('')
  const [price, setPrice] = useState('')
  const [description, setDescription] = useState('')
  const [imageUri, setImageUri] = useState<string | null>(null)
  const [tone, setTone] = useState(tones[0]!)
  const [promotion, setPromotion] = useState('')
  const [attempted, setAttempted] = useState(false)
  const [permissionError, setPermissionError] = useState('')
  const photoSelectionVersion = useRef(0)
  const inputIssues = validateAdGenerationInput({ featuredName: name, description, tone, promotion })

  const issueFor = (field: string) => {
    const issue = inputIssues.find((item) => item.field === field)
    if (issue && (attempted || issue.code !== 'required')) return issue.message
    if (field === 'today.featured.price' && attempted && price.trim() && !/^\d+$/.test(price)) return '가격은 0 이상의 정수로 입력해 주세요.'
    return undefined
  }
  const pickImage = async () => {
    const version = ++photoSelectionVersion.current
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (version !== photoSelectionVersion.current) return
    if (!permission.granted) { setPermissionError('사진 권한이 거부되었습니다. 설정에서 권한을 허용하거나 사진 없이 흐름을 확인하세요.'); return }
    const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.8 })
    if (version !== photoSelectionVersion.current) return
    if (!result.canceled) { setImageUri(result.assets[0]?.uri ?? null); setPermissionError('') }
  }
  const next = () => {
    const nextIssues: ValidationIssue[] = [...inputIssues]
    if (price.trim() && !/^\d+$/.test(price)) nextIssues.push({ field: 'today.featured.price', code: 'invalid_integer', message: '가격은 0 이상의 정수로 입력해 주세요.' })
    setAttempted(true)
    if (nextIssues.length) return
    const draft: AdvertisementDraft = { featuredName: name.trim(), price: price.trim() ? Number(price) : null, description: description.trim(), imageUri, tone, promotion: promotion.trim() }
    navigation.navigate('OwnerAdReview', { draft })
  }

  return <AppScreen eyebrow="OWNER · AI AD STUDIO" title="오늘의 광고 만들기" subtitle="우리 푸드트럭의 오늘을 소개할 광고를 준비해 봐요. ">
    <View style={styles.studioHero}><ChristmasBackdrop scene="ownerWorkspace" style={{opacity: 0.25}} /><ChristmasHeroTrim />
      <View style={styles.studioCopy}>
        <Text style={styles.studioEyebrow}>MAKE YOUR FOOD SHINE</Text>
        <Text style={styles.studioTitle}>맛있는 사진 한 장,{'\n'}특별한 이야기로.</Text>
        <Text style={styles.studioDescription}>메뉴 입력부터 문구 확인까지{'\n'}트쿠와 차근차근 시작해요.</Text>
      </View>
      <TrukuIllustration
        christmasPose="announcement"
        mood="fullbody"
        size={188}
        style={styles.studioMascot}
        imageStyle={styles.studioMascotImage}
      />
    </View>
    <View style={styles.steps}>
      <View style={styles.activeStep}><Text style={styles.activeStepText}>01 메뉴·사진</Text></View>
      <View style={styles.step}><Text style={styles.stepText}>02 최종 확인</Text></View>
      <View style={styles.step}><Text style={styles.stepText}>03 결과 확인</Text></View>
    </View>
    <AppCard style={styles.form}>
      <FormField label="메뉴 이름" placeholder="메뉴 이름을 입력해 주세요" value={name} onChangeText={setName} error={issueFor('today.featured.name')} helper={`${inputCountLabel(name, LLM_AD_LIMITS.menuName)} · 이모지는 사용할 수 없습니다.`} />
      <FormField label="가격" placeholder="가격을 입력해 주세요" optional keyboardType="number-pad" value={price} onChangeText={(value) => setPrice(value.replace(/[^0-9]/g, ''))} error={issueFor('today.featured.price')} />
      <FormField
        label="광고용 메뉴 설명"
        placeholder="겉은 노릇하고 바삭하며, 속은 달콤한 팥으로 가득 찬 따뜻한 붕어빵"
        multiline
        value={description}
        onChangeText={setDescription}
        error={issueFor('today.featured.description')}
        helper={`${inputCountLabel(description, LLM_AD_LIMITS.menuDescription)}\n${descriptionGuidance}`}
      />
      <Pressable accessibilityRole="button" accessibilityLabel="메뉴 사진 선택" style={styles.upload} onPress={() => void pickImage()}>{imageUri ? <Image source={{ uri: imageUri }} style={styles.image} /> : <><Text style={styles.plus}>＋</Text><Text style={styles.uploadTitle}>메뉴 사진 선택</Text><Text style={styles.help}>선택한 사진은 이 기기에서만 미리 봅니다.</Text></>}</Pressable>
      {permissionError ? <Text accessibilityLiveRegion="polite" style={styles.error}>{permissionError}</Text> : null}
      <Text style={styles.section}>광고 분위기</Text><View style={styles.chips}>{tones.map((item) => <Chip key={item} label={item} selected={tone === item} onPress={() => setTone(item)} />)}</View>
      {issueFor('today.mood') ? <Text accessibilityLiveRegion="polite" style={styles.error}>{issueFor('today.mood')}</Text> : <Text style={styles.help}>선택한 분위기 {inputCountLabel(tone, LLM_AD_LIMITS.mood)}</Text>}
      <FormField label="프로모션" optional multiline value={promotion} onChangeText={setPromotion} error={issueFor('today.promotion')} placeholder="예: 오후 5시 이후 2개 구매 시 1개 추가" helper={`${inputCountLabel(promotion, LLM_AD_LIMITS.promotion)} · 혜택이 없다면 비워 두세요.`} />
    </AppCard>
    <AppButton label="광고 정보 최종 확인" onPress={next} />
  </AppScreen>
}

const styles = StyleSheet.create({
  studioHero: { minHeight:185,flexDirection:'row',position:'relative',overflow:'hidden',borderRadius:24,backgroundColor:'#FFE2BD' },
  studioCopy: { flex:1,zIndex:2,paddingTop:21,paddingLeft:19,paddingBottom:21 },
  studioEyebrow: { color:'#B55C1B',fontSize:9,fontWeight:'900',letterSpacing:1.1 },
  studioTitle: { color:'#35241B',marginTop:10,fontSize:21,lineHeight:27,fontWeight:'900',letterSpacing:-0.8 },
  studioDescription: { color:'#6A4D38',marginTop:11,fontSize:11,lineHeight:17,fontWeight:'700' },
  studioMascot: { position:'absolute',right:-15,bottom:-18 },
  studioMascotImage: { width:152,height:188 },
  steps: { flexDirection:'row',gap:7,justifyContent:'space-between' },
  activeStep: {flex:1,minHeight:39,justifyContent:'center',alignItems:'center',borderRadius:12,backgroundColor:'#FF7300'},
  activeStepText: {color:'#FFFFFF',fontSize:10,fontWeight:'900'},
  step: {flex:1,minHeight:39,justifyContent:'center',alignItems:'center',borderRadius:12,backgroundColor:'#FFF0E1'},
  stepText: {color:'#856A56',fontSize:10,fontWeight:'800'},
  form: { gap: spacing.lg,backgroundColor:'#FFFCF8',borderRadius:22 }, section: { color: '#35241B',fontSize:18,fontWeight:'900',letterSpacing:-0.5 }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, upload: { minHeight:180,alignItems:'center',justifyContent:'center',overflow:'hidden',borderWidth:1.5,borderStyle:'dashed',borderColor:'#FFB980',borderRadius:19,backgroundColor:'#FFF1DE' }, image: { width:'100%',height:205,resizeMode:'cover' }, plus: { color: colors.orange, fontSize: 34, fontWeight: '900' }, uploadTitle: { color:'#35241B',fontWeight:'900',fontSize:14 }, help: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, error: { color: colors.danger, fontSize: 11, lineHeight: 17 }, notice: { color:'#846A56',fontSize:10,textAlign:'center',lineHeight:15 } })
