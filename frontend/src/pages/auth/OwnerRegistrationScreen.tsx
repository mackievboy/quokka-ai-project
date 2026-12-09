import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useRef, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import {
  isOwnerApproved,
  MOCK_BUSINESS_NAME,
  MOCK_BUSINESS_NUMBER,
  type OwnerApplicationScenario,
} from '../../features/ownerApplication/model'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerRegistration'>
type FieldErrors = Partial<Record<'representativeName' | 'businessNumber' | 'businessName' | 'truckName' | 'operatingArea', string>>

const mockScenarios: { id: OwnerApplicationScenario; label: string }[] = [
  { id: 'auto-approve', label: '정상 자동 승인' },
  { id: 'business-mismatch', label: '정보 불일치' },
  { id: 'service-unavailable', label: '검증 서비스 오류' },
  { id: 'needs-review', label: '추가 확인 필요' },
]

export function OwnerRegistrationScreen({ navigation }: Props) {
  const { account, ownerApplication, ownerApplicationStatus, submitOwnerApplication } = useAppState()
  const [step, setStep] = useState(0)
  const [representativeName, setRepresentativeName] = useState('김쿼카')
  const [businessNumber, setBusinessNumber] = useState(ownerApplication?.businessNumber ?? MOCK_BUSINESS_NUMBER)
  const [businessName, setBusinessName] = useState(ownerApplication?.businessName ?? MOCK_BUSINESS_NAME)
  const [truckName, setTruckName] = useState(ownerApplication?.truckName ?? '행복 붕어빵 트럭')
  const [category, setCategory] = useState(ownerApplication?.category ?? '분식')
  const [operatingArea, setOperatingArea] = useState(ownerApplication?.operatingArea ?? '서울숲·성수동 일대')
  const [description, setDescription] = useState(ownerApplication?.description ?? '')
  const [scenario, setScenario] = useState<OwnerApplicationScenario>('auto-approve')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [submitting, setSubmitting] = useState(false)
  const submitLockRef = useRef(false)

  if (!account) {
    return <AppScreen title="점주 등록 신청"><StatusView tone="locked" title="카카오 로그인이 필요합니다" description="소비자 탐색은 로그인 없이 이용할 수 있고, 점주 등록은 카카오 Mock 계정 로그인 후 진행합니다." actionLabel="카카오 로그인" onAction={() => navigation.replace('OwnerLogin', { intent: 'owner-application' })} /></AppScreen>
  }

  if (isOwnerApproved(ownerApplicationStatus)) {
    return <AppScreen title="점주 등록 신청"><StatusView tone="success" title="이미 승인된 점주입니다" description="점주 대시보드에서 등록 사업자 정보와 매장·광고를 확인할 수 있습니다." actionLabel="점주 대시보드" onAction={() => navigation.replace('OwnerTabs')} /></AppScreen>
  }

  const validateBusiness = () => {
    const next: FieldErrors = {}
    if (!representativeName.trim()) next.representativeName = '검증용 대표자 이름을 입력해 주세요.'
    if (!/^\d{10}$/.test(businessNumber)) next.businessNumber = '사업자등록번호 숫자 10자리를 입력해 주세요.'
    if (!businessName.trim()) next.businessName = '상호명을 입력해 주세요.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const validateTruck = () => {
    const next: FieldErrors = {}
    if (!truckName.trim()) next.truckName = '푸드트럭 이름을 입력해 주세요.'
    if (!operatingArea.trim()) next.operatingArea = '주요 영업 지역을 입력해 주세요.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const goNext = () => {
    if (step === 0 && validateBusiness()) setStep(1)
    else if (step === 1 && validateTruck()) setStep(2)
  }

  const submit = () => {
    if (submitLockRef.current) return
    submitLockRef.current = true
    setSubmitting(true)
    submitOwnerApplication({
      representativeName: representativeName.trim(),
      businessNumber,
      businessName: businessName.trim(),
      truckName: truckName.trim(),
      category,
      operatingArea: operatingArea.trim(),
      description: description.trim(),
    }, scenario)
    navigation.replace('OwnerApplicationStatus')
  }

  const stepLabels = ['사업자 정보', '푸드트럭 정보', '입력 확인']

  return (
    <AppScreen eyebrow="OWNER APPLICATION · MOCK" title="점주 등록 신청" subtitle="국세청·운영 권한 확인 과정을 화면으로 검증하는 개발용 흐름입니다.">
      <BrandHero eyebrow="BECOME A TRUCKSEKWON OWNER" title={"우리 동네에서\n맛있는 시작!"} description="가게 정보를 차근차근 준비해요. (Mock)" variant="peach" mood="excited" />
      <View style={styles.progress}>{stepLabels.map((label, index) => <View key={label} style={styles.progressItem}><View style={[styles.stepCircle, index <= step && styles.stepCircleActive]}><Text style={[styles.stepNumber, index <= step && styles.stepNumberActive]}>{index + 1}</Text></View><Text style={[styles.stepLabel, index === step && styles.stepLabelActive]}>{label}</Text></View>)}</View>

      {step === 0 ? <AppCard style={styles.form}>
        <Text style={styles.sectionTitle}>사업자 기본 정보</Text>
        <FormField label="대표자 이름" value={representativeName} onChangeText={setRepresentativeName} placeholder="가상 이름만 입력" error={errors.representativeName} helper="진위 확인에만 쓰는 검증 입력이며 Mock 영구 저장소에 보관하지 않습니다." />
        <FormField label="사업자등록번호" keyboardType="number-pad" maxLength={10} value={businessNumber} onChangeText={(value) => setBusinessNumber(value.replace(/\D/g, ''))} placeholder="숫자 10자리" error={errors.businessNumber} helper={`테스트용 가상 번호 ${MOCK_BUSINESS_NUMBER}을 사용하세요. 입력 원문은 Mock 영구 저장소에 보관하지 않습니다.`} />
        <FormField label="상호명" value={businessName} onChangeText={setBusinessName} placeholder="가상 상호명만 입력" error={errors.businessName} helper={`Mock 영구 저장소에는 입력 원문 대신 ${MOCK_BUSINESS_NAME}만 저장합니다.`} />
        <View style={styles.infoBox}><Text style={styles.infoTitle}>실서비스 저장 원칙</Text><Text style={styles.infoText}>사업자번호와 운영 정보는 Backend·PostgreSQL에서 암호화·권한 통제 후 저장합니다. 공개 소비자 API·로그·광고 생성 요청에는 포함하지 않습니다.</Text></View>
      </AppCard> : null}

      {step === 1 ? <AppCard style={styles.form}>
        <Text style={styles.sectionTitle}>푸드트럭 정보</Text>
        <FormField label="푸드트럭 이름" value={truckName} onChangeText={setTruckName} placeholder="예: 행복 붕어빵 트럭" error={errors.truckName} />
        <View style={styles.group}><Text style={styles.label}>대표 카테고리</Text><View style={styles.chips}>{['한식', '분식', '디저트', '음료'].map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => setCategory(item)} />)}</View></View>
        <FormField label="주요 영업 지역" value={operatingArea} onChangeText={setOperatingArea} placeholder="예: 서울숲·성수동 일대" error={errors.operatingArea} />
        <FormField label="푸드트럭 소개" optional multiline value={description} onChangeText={setDescription} placeholder="판매 메뉴와 트럭의 특징을 알려주세요." />
        <View style={styles.policyBox}><Text style={styles.policyTitle}>사업자등록증 원본은 수집하지 않아요</Text><Text style={styles.policyText}>현재 팀 정책에 따라 등록증 이미지 선택·보관 기능을 제공하지 않습니다. 예외 확인 방식은 Backend·보안 계약 후 정합니다.</Text></View>
      </AppCard> : null}

      {step === 2 ? <>
        <AppCard style={styles.review}>
          <Text style={styles.sectionTitle}>신청 정보를 확인해 주세요</Text>
          {[
            ['대표자', `${representativeName} · 검증 후 미보관`],
            ['사업자등록번호', `${businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')} · 검증 입력`],
            ['상호명', businessName],
            ['푸드트럭', truckName],
            ['카테고리', category],
            ['영업 지역', operatingArea],
          ].map(([label, value]) => <View key={label} style={styles.reviewRow}><Text style={styles.reviewLabel}>{label}</Text><Text style={styles.reviewValue}>{value}</Text></View>)}
          <Text style={styles.reviewNotice}>정상 Mock은 사업자 검증과 운영 권한 확인 후 관리자 대기 없이 자동 승인됩니다. 실제 권한은 Backend가 부여합니다.</Text>
        </AppCard>
        {__DEV__ ? <AppCard style={styles.devBox}><Text style={styles.devTitle}>개발 모드 · 제출 결과 시나리오</Text><Text style={styles.devText}>실제 외부 API를 호출하지 않습니다.</Text><View style={styles.chips}>{mockScenarios.map((item) => <Chip key={item.id} label={item.label} selected={scenario === item.id} onPress={() => setScenario(item.id)} />)}</View></AppCard> : null}
      </> : null}

      <View style={styles.actions}>{step > 0 ? <AppButton disabled={submitting} label="이전" variant="ghost" style={styles.action} onPress={() => setStep((current) => current - 1)} /> : null}<AppButton loading={submitting} disabled={submitting} label={step === 2 ? '검증 시작' : '다음'} style={styles.action} onPress={step === 2 ? submit : goNext} /></View>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  progress: { flexDirection: 'row', justifyContent: 'space-between' },
  progressItem: { flex: 1, alignItems: 'center', gap: spacing.xs },
  stepCircle: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center', borderRadius: 16, backgroundColor: colors.line },
  stepCircleActive: { backgroundColor: colors.orange },
  stepNumber: { color: colors.brownSoft, fontSize: 12, fontWeight: '900' },
  stepNumberActive: { color: colors.white },
  stepLabel: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' },
  stepLabelActive: { color: colors.brown, fontWeight: '900' },
  form: { gap: spacing.lg },
  sectionTitle: { color: colors.brown, fontSize: 18, fontWeight: '900' },
  group: { gap: spacing.sm },
  label: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  infoBox: { padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.greenSoft },
  infoTitle: { color: colors.brown, fontSize: 12, fontWeight: '900' },
  infoText: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 17 },
  policyBox: { padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.orangeSoft },
  policyTitle: { color: colors.brown, fontSize: 12, fontWeight: '900' },
  policyText: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 17 },
  review: { gap: spacing.md },
  reviewRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md, paddingBottom: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line },
  reviewLabel: { color: colors.brownSoft, fontSize: 12 },
  reviewValue: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' },
  reviewNotice: { color: colors.brownSoft, fontSize: 12, lineHeight: 19 },
  devBox: { gap: spacing.sm, backgroundColor: colors.blueSoft },
  devTitle: { color: colors.brown, fontWeight: '900' },
  devText: { color: colors.brownSoft, fontSize: 11 },
  actions: { flexDirection: 'row', gap: spacing.sm },
  action: { flex: 1 },
})
