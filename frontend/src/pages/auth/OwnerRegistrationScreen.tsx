import * as ImagePicker from 'expo-image-picker'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerRegistration'>
type FieldErrors = Partial<Record<'representativeName' | 'businessNumber' | 'truckName' | 'operatingArea' | 'evidence', string>>

export function OwnerRegistrationScreen({ navigation }: Props) {
  const { account, ownerApplication, ownerApplicationStatus, submitOwnerApplication } = useAppState()
  const [step, setStep] = useState(0)
  const [representativeName, setRepresentativeName] = useState(ownerApplication?.representativeName ?? '')
  const [businessNumber, setBusinessNumber] = useState(ownerApplication?.businessNumber ?? '')
  const [truckName, setTruckName] = useState(ownerApplication?.truckName ?? '')
  const [category, setCategory] = useState(ownerApplication?.category ?? '분식')
  const [operatingArea, setOperatingArea] = useState(ownerApplication?.operatingArea ?? '')
  const [description, setDescription] = useState(ownerApplication?.description ?? '')
  const [evidenceImageUri, setEvidenceImageUri] = useState(ownerApplication?.evidenceImageUri ?? '')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [permissionMessage, setPermissionMessage] = useState('')

  if (!account) {
    return <AppScreen title="점주 등록 신청"><StatusView tone="locked" title="로그인이 필요합니다" description="카카오 또는 네이버 일반 계정으로 로그인한 뒤 점주 등록을 신청할 수 있습니다." actionLabel="소셜 로그인" onAction={() => navigation.replace('OwnerLogin', { intent: 'owner-application' })} /></AppScreen>
  }

  if (ownerApplicationStatus === 'approved') {
    return <AppScreen title="점주 등록 신청"><StatusView tone="success" title="이미 승인된 점주입니다" description="점주 대시보드에서 매장과 광고를 관리할 수 있습니다." actionLabel="점주 대시보드" onAction={() => navigation.replace('OwnerTabs')} /></AppScreen>
  }

  const pickEvidence = async () => {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (!permission.granted) {
      setPermissionMessage('증빙 이미지를 선택하려면 Android 설정에서 사진 접근 권한을 허용해 주세요.')
      return
    }
    setPermissionMessage('')
    const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.8 })
    if (!result.canceled) {
      setEvidenceImageUri(result.assets[0]?.uri ?? '')
      setErrors((current) => ({ ...current, evidence: undefined }))
    }
  }

  const validateBusiness = () => {
    const next: FieldErrors = {}
    if (!representativeName.trim()) next.representativeName = '대표자 이름을 입력해 주세요.'
    if (!/^\d{10}$/.test(businessNumber)) next.businessNumber = '사업자등록번호 숫자 10자리를 입력해 주세요.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const validateTruck = () => {
    const next: FieldErrors = {}
    if (!truckName.trim()) next.truckName = '푸드트럭 상호명을 입력해 주세요.'
    if (!operatingArea.trim()) next.operatingArea = '주요 영업 지역을 입력해 주세요.'
    if (!evidenceImageUri) next.evidence = '사업자등록 증빙 이미지를 선택해 주세요.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const goNext = () => {
    if (step === 0 && validateBusiness()) setStep(1)
    else if (step === 1 && validateTruck()) setStep(2)
  }

  const submit = () => {
    submitOwnerApplication({ representativeName: representativeName.trim(), businessNumber, truckName: truckName.trim(), category, operatingArea: operatingArea.trim(), description: description.trim(), evidenceImageUri })
    navigation.replace('OwnerApplicationStatus')
  }

  const stepLabels = ['사업자 정보', '푸드트럭·증빙', '입력 확인']

  return (
    <AppScreen eyebrow="OWNER APPLICATION" title="점주 등록 신청" subtitle="실제 검증 API는 연결되지 않았으며 입력 내용은 로컬 Mock 심사 흐름에만 사용됩니다.">
      <View style={styles.progress}>{stepLabels.map((label, index) => <View key={label} style={styles.progressItem}><View style={[styles.stepCircle, index <= step && styles.stepCircleActive]}><Text style={[styles.stepNumber, index <= step && styles.stepNumberActive]}>{index + 1}</Text></View><Text style={[styles.stepLabel, index === step && styles.stepLabelActive]}>{label}</Text></View>)}</View>
      {step === 0 ? <AppCard style={styles.form}><Text style={styles.sectionTitle}>사업자 기본 정보</Text><FormField label="대표자 이름" value={representativeName} onChangeText={setRepresentativeName} placeholder="예: 김쿼카" error={errors.representativeName} /><FormField label="사업자등록번호" keyboardType="number-pad" maxLength={10} value={businessNumber} onChangeText={(value) => setBusinessNumber(value.replace(/\D/g, ''))} placeholder="숫자 10자리" error={errors.businessNumber} helper="실서비스에서는 Backend가 진위와 사업 상태를 검증합니다." /><View style={styles.infoBox}><Text style={styles.infoTitle}>개인정보 안내</Text><Text style={styles.infoText}>대표자 정보와 사업자번호의 실제 저장·암호화·보관 정책은 Backend 계약 확정 후 적용합니다.</Text></View></AppCard> : null}
      {step === 1 ? <AppCard style={styles.form}><Text style={styles.sectionTitle}>푸드트럭 정보와 증빙</Text><FormField label="푸드트럭 상호명" value={truckName} onChangeText={setTruckName} placeholder="예: 행복 붕어빵 트럭" error={errors.truckName} /><View style={styles.group}><Text style={styles.label}>대표 카테고리</Text><View style={styles.chips}>{['한식', '분식', '디저트', '음료'].map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => setCategory(item)} />)}</View></View><FormField label="주요 영업 지역" value={operatingArea} onChangeText={setOperatingArea} placeholder="예: 서울숲·성수동 일대" error={errors.operatingArea} /><FormField label="푸드트럭 소개" optional multiline value={description} onChangeText={setDescription} placeholder="판매 메뉴와 트럭의 특징을 알려주세요." /><View style={styles.group}><Text style={styles.label}>사업자 증빙 자료</Text><Pressable accessibilityRole="button" style={[styles.upload, errors.evidence && styles.uploadError]} onPress={pickEvidence}>{evidenceImageUri ? <Image source={{ uri: evidenceImageUri }} style={styles.evidenceImage} /> : <><Text style={styles.uploadIcon}>＋</Text><Text style={styles.uploadTitle}>증빙 이미지 선택</Text><Text style={styles.uploadText}>실제 서버에는 업로드되지 않습니다.</Text></>}</Pressable>{errors.evidence ? <Text style={styles.error}>{errors.evidence}</Text> : null}{permissionMessage ? <Text style={styles.error}>{permissionMessage}</Text> : null}</View></AppCard> : null}
      {step === 2 ? <AppCard style={styles.review}><Text style={styles.sectionTitle}>신청 정보를 확인해 주세요</Text>{[['대표자', representativeName], ['사업자등록번호', businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')], ['상호명', truckName], ['카테고리', category], ['영업 지역', operatingArea]].map(([label, value]) => <View key={label} style={styles.reviewRow}><Text style={styles.reviewLabel}>{label}</Text><Text style={styles.reviewValue}>{value}</Text></View>)}<View style={styles.evidenceDone}><Text style={styles.evidenceDoneTitle}>✓ 증빙 이미지 선택 완료</Text><Text style={styles.evidenceDoneText}>Mock 화면에서는 파일명과 실제 검증 결과를 저장하지 않습니다.</Text></View><Text style={styles.reviewNotice}>신청 후에는 관리자 심사 대기 상태가 되며, 승인되기 전까지 점주 관리 화면을 사용할 수 없습니다.</Text></AppCard> : null}
      <View style={styles.actions}>{step > 0 ? <AppButton label="이전" variant="ghost" style={styles.action} onPress={() => setStep((current) => current - 1)} /> : null}<AppButton label={step === 2 ? '신청서 제출' : '다음'} style={styles.action} onPress={step === 2 ? submit : goNext} /></View>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  progress: { flexDirection: 'row', justifyContent: 'space-between' }, progressItem: { flex: 1, alignItems: 'center', gap: spacing.xs }, stepCircle: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center', borderRadius: 16, backgroundColor: colors.line }, stepCircleActive: { backgroundColor: colors.orange }, stepNumber: { color: colors.brownSoft, fontSize: 12, fontWeight: '900' }, stepNumberActive: { color: colors.white }, stepLabel: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' }, stepLabelActive: { color: colors.brown, fontWeight: '900' }, form: { gap: spacing.lg }, sectionTitle: { color: colors.brown, fontSize: 18, fontWeight: '900' }, group: { gap: spacing.sm }, label: { color: colors.brown, fontSize: 13, fontWeight: '900' }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, infoBox: { padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.greenSoft }, infoTitle: { color: colors.brown, fontSize: 12, fontWeight: '900' }, infoText: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 17 }, upload: { minHeight: 145, alignItems: 'center', justifyContent: 'center', overflow: 'hidden', borderWidth: 1, borderStyle: 'dashed', borderColor: colors.orange, borderRadius: radius.md, backgroundColor: colors.orangeSoft }, uploadError: { borderColor: colors.danger }, uploadIcon: { color: colors.orange, fontSize: 30, fontWeight: '900' }, uploadTitle: { color: colors.brown, fontWeight: '900' }, uploadText: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, evidenceImage: { width: '100%', height: 180, resizeMode: 'cover' }, error: { color: colors.danger, fontSize: 11, lineHeight: 16 }, review: { gap: spacing.md }, reviewRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md, paddingBottom: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line }, reviewLabel: { color: colors.brownSoft, fontSize: 12 }, reviewValue: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' }, evidenceDone: { padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.greenSoft }, evidenceDoneTitle: { color: colors.green, fontWeight: '900' }, evidenceDoneText: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, reviewNotice: { color: colors.brownSoft, fontSize: 12, lineHeight: 19 }, actions: { flexDirection: 'row', gap: spacing.sm }, action: { flex: 1 },
})
