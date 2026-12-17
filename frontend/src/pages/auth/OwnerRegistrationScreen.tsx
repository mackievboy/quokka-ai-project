import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Keyboard, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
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
import { validateBusiness as validateBusinessWithBackend } from '../../api/businessVerification'
import { ApiClientError } from '../../api/client'
import { countStoreDescriptionCharacters, normalizeStoreDescription, STORE_DESCRIPTION_MAX_LENGTH, truncateStoreDescription, validateStoreDescription } from '../../features/ownerApplication/storeDescription'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerRegistration'>
type FieldErrors = Partial<Record<'representativeName' | 'businessNumber' | 'openingDate' | 'businessName' | 'truckName' | 'operatingArea' | 'description', string>>

const maskBusinessNumber = (value: string) => {
  const digits = value.replace(/\D/g, '')
  return /^\d{10}$/.test(digits) ? `${digits.slice(0, 3)}-**-${digits.slice(5)}` : '검증 입력값 · 일부 마스킹'
}

const mockScenarios: { id: OwnerApplicationScenario; label: string }[] = [
  { id: 'auto-approve', label: '정상 자동 승인' },
  { id: 'business-mismatch', label: '정보 불일치' },
  { id: 'service-unavailable', label: '검증 서비스 오류' },
  { id: 'needs-review', label: '추가 확인 필요' },
]

export function OwnerRegistrationScreen({ navigation }: Props) {
  const { account, ownerApplication, ownerApplicationStatus, ownerApiMode, authProviderKind, hasOwnerAccess, backendOwnerLoading, backendOwnerError, backendOwnerStores, refreshBackendOwnerStores, getAccessToken, submitOwnerApplication } = useAppState()
  const [step, setStep] = useState(0)
  const [representativeName, setRepresentativeName] = useState(ownerApiMode === 'backend' ? '' : '김쿼카')
  const [businessNumber, setBusinessNumber] = useState(ownerApiMode === 'backend' ? '' : ownerApplication?.businessNumber ?? MOCK_BUSINESS_NUMBER)
  const [openingDate, setOpeningDate] = useState('')
  const [businessName, setBusinessName] = useState(ownerApiMode === 'backend' ? '' : ownerApplication?.businessName ?? MOCK_BUSINESS_NAME)
  const [truckName, setTruckName] = useState(ownerApiMode === 'backend' ? '' : ownerApplication?.truckName ?? '행복 붕어빵 트럭')
  const [category, setCategory] = useState(ownerApplication?.category ?? '분식')
  const [operatingArea, setOperatingArea] = useState(ownerApiMode === 'backend' ? '' : ownerApplication?.operatingArea ?? '서울숲·성수동 일대')
  const [description, setDescription] = useState(ownerApplication?.description ?? '')
  const [scenario, setScenario] = useState<OwnerApplicationScenario>('auto-approve')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [submitting, setSubmitting] = useState(false)
  const [verificationMessage, setVerificationMessage] = useState<string | null>(null)
  const [verificationSuccess, setVerificationSuccess] = useState(false)
  const [verifiedBusinessKey, setVerifiedBusinessKey] = useState<string | null>(null)
  const submitLockRef = useRef(false)
  const verificationRef = useRef<AbortController | null>(null)
  useEffect(() => {
    setErrors({})
    if (ownerApiMode === 'backend') {
      setRepresentativeName(''); setBusinessNumber(''); setOpeningDate(''); setBusinessName(''); setTruckName(''); setOperatingArea(''); setDescription(''); setSubmitting(false); setVerificationMessage(null); setVerificationSuccess(false); setVerifiedBusinessKey(null); setStep(0)
    }
    return () => { verificationRef.current?.abort(); verificationRef.current = null }
  }, [account?.id, ownerApiMode])

  if (!account) {
    return <AppScreen eyebrow="OWNER ONBOARDING" title="점주 등록 신청"><StatusView tone="locked" title="카카오 로그인이 필요합니다" description="소비자 탐색은 로그인 없이 이용할 수 있고, 점주 등록은 로그인 후 진행합니다." actionLabel="카카오 로그인" onAction={() => navigation.replace('OwnerLogin', { intent: 'owner-application' })} /></AppScreen>
  }

  if (ownerApiMode === 'backend' && backendOwnerLoading) {
    return <AppScreen eyebrow="OWNER ONBOARDING" title="점주 권한 확인"><StatusView tone="loading" title="매장 관리 권한을 확인하고 있어요" description="이미 점주 권한이 있는 계정인지 서버에서 확인 중입니다." /></AppScreen>
  }

  if (ownerApiMode === 'backend' ? hasOwnerAccess : isOwnerApproved(ownerApplicationStatus)) {
    return <AppScreen eyebrow="OWNER ONBOARDING" title="점주 등록 신청"><StatusView tone="success" title={ownerApiMode === 'backend' ? '관리 권한을 확인했습니다' : '이미 승인된 점주입니다'} description={ownerApiMode === 'backend' ? '서버에서 확인한 관리 매장으로 바로 이동할 수 있습니다.' : '점주 대시보드에서 등록 사업자 정보와 매장·광고를 확인할 수 있습니다.'} actionLabel="점주 스튜디오 열기" onAction={() => navigation.replace('OwnerTabs')} /></AppScreen>
  }

  const validateBusinessFields = () => {
    const next: FieldErrors = {}
    if (!representativeName.trim()) next.representativeName = '검증용 대표자 이름을 입력해 주세요.'
    if (!/^\d{10}$/.test(businessNumber)) next.businessNumber = '사업자등록번호 숫자 10자리를 입력해 주세요.'
    if (ownerApiMode === 'backend' && !/^\d{8}$/.test(openingDate)) next.openingDate = '개업일자를 YYYYMMDD 8자리로 입력해 주세요.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const validateTruck = () => {
    const next: FieldErrors = {}
    if (!businessName.trim()) next.businessName = '상호명을 입력해 주세요.'
    if (!truckName.trim()) next.truckName = '푸드트럭 이름을 입력해 주세요.'
    if (!operatingArea.trim()) next.operatingArea = '주요 영업 지역을 입력해 주세요.'
    const descriptionError = validateStoreDescription(description)
    if (descriptionError) next.description = descriptionError
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const goNext = async () => {
    Keyboard.dismiss()
    if (step === 0 && validateBusinessFields()) {
      if (ownerApiMode === 'backend') {
        const businessKey = [representativeName.trim(), businessNumber, openingDate].join('|')
        if (verifiedBusinessKey === businessKey) {
          setVerificationSuccess(true)
          setVerificationMessage(null)
          return
        }
        if (verificationRef.current) return
        if (authProviderKind !== 'supabase') { setVerificationMessage('실제 인증이 필요합니다.'); return }
        const controller = new AbortController(); verificationRef.current = controller
        setSubmitting(true); setVerificationMessage(null); setVerificationSuccess(false)
        try {
          const token = await getAccessToken()
          if (controller.signal.aborted) return
          if (!token) { setVerificationMessage('로그인 세션이 필요합니다.'); return }
          const result = await validateBusinessWithBackend({ businessNumber, openingDate, representativeName }, token, undefined, controller.signal)
          if (controller.signal.aborted) return
          if (!result.matched) { setVerificationMessage('입력한 사업자 정보가 일치하지 않습니다.'); return }
          if (result.businessState !== 'active') { setVerificationMessage('계속사업자 상태만 다음 단계로 진행할 수 있습니다.'); return }
          setVerifiedBusinessKey(businessKey)
          setVerificationSuccess(true)
        } catch (error) {
          if (controller.signal.aborted) return
          setVerificationMessage(error instanceof ApiClientError && error.kind === 'timeout' ? '사업자 확인 요청 시간이 초과되었습니다.' : '사업자 정보를 확인하지 못했습니다. 다시 시도해 주세요.')
        } finally { if (verificationRef.current === controller) { verificationRef.current = null; setSubmitting(false) } }
      } else setStep(1)
    }
    else if (step === 1 && validateTruck()) setStep(2)
  }

  const submit = () => {
    Keyboard.dismiss()
    if (submitLockRef.current) return
    if (ownerApiMode === 'backend') { setVerificationMessage('현재 점주 등록 신청을 접수할 수 없습니다.'); return }
    submitLockRef.current = true
    setSubmitting(true)
    submitOwnerApplication({
      representativeName: representativeName.trim(),
      businessNumber,
      businessName: businessName.trim(),
      truckName: truckName.trim(),
      category,
      operatingArea: operatingArea.trim(),
      description: normalizeStoreDescription(description),
    }, scenario)
    navigation.replace('OwnerApplicationStatus')
  }

  const checkOwnerAccess = () => {
    if (hasOwnerAccess) navigation.replace('OwnerTabs')
    else refreshBackendOwnerStores()
  }

  const stepLabels = ['사업자 정보', '푸드트럭 정보', '입력 확인']

  return (
    <AppScreen eyebrow="OWNER APPLICATION" title="점주 등록 신청" subtitle={ownerApiMode === 'backend' ? '사업자 진위확인과 매장 관리 권한 부여는 별도 단계입니다.' : '사업자와 푸드트럭 정보를 입력해 주세요.'}>
      <View style={styles.progress}>{stepLabels.map((label, index) => <View key={label} style={styles.progressItem}><View style={[styles.stepCircle, index <= step && styles.stepCircleActive]}><Text style={[styles.stepNumber, index <= step && styles.stepNumberActive]}>{index + 1}</Text></View><Text style={[styles.stepLabel, index === step && styles.stepLabelActive]}>{label}</Text></View>)}</View>

      {ownerApiMode === 'backend' && verificationSuccess ? <AppCard style={styles.verificationSuccess}>
        <View style={styles.successIcon}><Text style={styles.successIconText}>✓</Text></View>
        <Text style={styles.successTitle}>사업자 진위확인이 완료되었어요</Text>
        <Text style={styles.successDescription}>입력한 정보가 외부 검증 결과와 일치합니다. 이 결과만으로 점주 권한이 자동 부여되지는 않아요.</Text>
        <View style={styles.permissionBox}>
          <Text style={styles.permissionTitle}>{backendOwnerLoading ? '매장 관리 권한 확인 중' : hasOwnerAccess ? '매장 관리 권한 확인 완료' : '매장 관리 권한이 아직 확인되지 않았어요'}</Text>
          <Text style={styles.permissionText}>{backendOwnerLoading ? '서버에 관리 가능한 매장을 다시 조회하고 있습니다.' : backendOwnerError ? '권한 조회에 실패했습니다. 네트워크와 Backend 설정을 확인해 주세요.' : hasOwnerAccess ? `${backendOwnerStores.length}개의 관리 매장을 사용할 수 있습니다.` : 'Backend에서 관리 매장 권한을 부여한 뒤 다시 조회해 주세요.'}</Text>
        </View>
        <AppButton loading={backendOwnerLoading} disabled={backendOwnerLoading} label={hasOwnerAccess ? '점주 대시보드로 이동' : '매장 관리 권한 다시 조회'} onPress={checkOwnerAccess} />
        {!hasOwnerAccess ? <AppButton variant="ghost" label="푸드트럭 정보 계속 입력" onPress={() => { setVerificationSuccess(false); setStep(1) }} /> : null}
      </AppCard> : null}

      {step === 0 && !verificationSuccess ? <AppCard style={styles.form}>
        <Text style={styles.sectionTitle}>사업자 기본 정보</Text>
        <FormField label="대표자 이름" value={representativeName} onChangeText={setRepresentativeName} placeholder="대표자 이름" error={errors.representativeName} helper={ownerApiMode === 'backend' ? '담당자가 승인한 검증용 정보만 입력해 주세요.' : '실제 개인정보가 아닌 예시 정보를 입력해 주세요.'} />
        <FormField label="사업자등록번호" keyboardType="number-pad" maxLength={10} value={businessNumber} onChangeText={(value) => setBusinessNumber(value.replace(/\D/g, ''))} placeholder="숫자 10자리" error={errors.businessNumber} helper={ownerApiMode === 'backend' ? '담당자가 승인한 검증용 번호만 입력해 주세요.' : `예시 번호 ${MOCK_BUSINESS_NUMBER}을 사용해 주세요. 실제 번호는 입력하지 마세요.`} />
        {ownerApiMode === 'backend' ? <FormField label="개업일자" keyboardType="number-pad" maxLength={8} value={openingDate} onChangeText={(value) => setOpeningDate(value.replace(/\D/g, ''))} placeholder="YYYYMMDD" error={errors.openingDate} helper="진위확인 요청에만 사용하며 화면 상태에 영구 저장하지 않습니다." /> : null}
      </AppCard> : null}

      {step === 1 ? <AppCard style={styles.form}>
        <Text style={styles.sectionTitle}>푸드트럭 정보</Text>
        <FormField label="상호명" value={businessName} onChangeText={setBusinessName} placeholder="예: 트루 푸드트럭" error={errors.businessName} helper={ownerApiMode === 'mock' ? `예시 상호 ${MOCK_BUSINESS_NAME}만 저장합니다.` : '관리할 매장의 상호명을 입력해 주세요.'} />
        <FormField label="푸드트럭 이름" value={truckName} onChangeText={setTruckName} placeholder="예: 행복 붕어빵 트럭" error={errors.truckName} />
        <View style={styles.group}><Text style={styles.label}>대표 카테고리</Text><View style={styles.chips}>{['한식', '분식', '디저트', '음료'].map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => setCategory(item)} />)}</View></View>
        <FormField label="주요 영업 지역" value={operatingArea} onChangeText={setOperatingArea} placeholder="예: 서울숲·성수동 일대" error={errors.operatingArea} />
        <FormField label="푸드트럭 한 줄 소개" optional value={description} onChangeText={(value) => setDescription(truncateStoreDescription(value))} error={errors.description} helper={`${countStoreDescriptionCharacters(description)}/${STORE_DESCRIPTION_MAX_LENGTH}자 · 광고 입력 한 줄 소개 기준`} placeholder="판매 메뉴와 트럭의 특징을 50자 이내로 알려주세요." />
        <View style={styles.policyBox}><Text style={styles.policyTitle}>사업자등록증 원본은 수집하지 않아요</Text><Text style={styles.policyText}>사업자등록증 사진을 제출할 필요가 없습니다.</Text></View>
      </AppCard> : null}

      {step === 2 ? <>
        <AppCard style={styles.review}>
          <Text style={styles.sectionTitle}>신청 정보를 확인해 주세요</Text>
          {[
            ['대표자', ownerApiMode === 'backend' ? '검증 완료 · 입력값 미보관' : '예시 정보 · Mock'],
            ['사업자등록번호', `${maskBusinessNumber(businessNumber)} · 검증 입력`],
            ['상호명', businessName],
            ['푸드트럭', truckName],
            ['카테고리', category],
            ['영업 지역', operatingArea],
          ].map(([label, value]) => <View key={label} style={styles.reviewRow}><Text style={styles.reviewLabel}>{label}</Text><Text style={styles.reviewValue}>{value}</Text></View>)}
          <Text style={styles.reviewNotice}>실제 점주 권한은 외부 검증과 운영 권한 확인 후 부여됩니다.</Text>
        </AppCard>
        {ownerApiMode === 'backend' ? <AppCard style={styles.unavailableBox}><Text style={styles.unavailableTitle}>점주 등록 신청 API가 아직 연결되지 않았어요</Text><Text style={styles.unavailableText}>사업자 진위확인 성공만으로 신청 완료나 점주 권한이 생성되지 않습니다. Backend 등록 신청 API가 제공되면 이 단계에서 접수할 수 있습니다.</Text></AppCard> : null}
        {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppCard style={styles.devBox}><Text style={styles.devTitle}>개발 모드 · 제출 결과 시나리오</Text><Text style={styles.devText}>실제 외부 API를 호출하지 않습니다.</Text><View style={styles.chips}>{mockScenarios.map((item) => <Chip key={item.id} label={item.label} selected={scenario === item.id} onPress={() => setScenario(item.id)} />)}</View></AppCard> : null}
      </> : null}

      {!verificationSuccess ? <View style={styles.actions}>{step > 0 ? <AppButton disabled={submitting} label="이전" variant="ghost" style={styles.action} onPress={() => setStep((current) => current - 1)} /> : null}<AppButton loading={submitting} disabled={submitting || (ownerApiMode === 'backend' && step === 2)} label={ownerApiMode === 'backend' && step === 0 ? '사업자 진위확인' : step === 2 ? '점주 등록 신청' : '다음'} style={styles.action} onPress={step === 2 ? submit : goNext} /></View> : null}
      {verificationMessage ? <Text accessibilityLiveRegion="polite" style={[styles.errorText, verificationSuccess && styles.successText]}>{verificationMessage}</Text> : null}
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
  errorText: { color: colors.danger, fontSize: 12, lineHeight: 18, textAlign: 'center' },
  successText: { color: colors.green, fontWeight: '800' },
  verificationSuccess: { gap: spacing.md, alignItems: 'center', backgroundColor: colors.greenSoft },
  successIcon: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderRadius: 24, backgroundColor: colors.green },
  successIconText: { color: colors.white, fontSize: 28, fontWeight: '900' },
  successTitle: { color: colors.brown, fontSize: 18, fontWeight: '900', textAlign: 'center' },
  successDescription: { color: colors.brownSoft, fontSize: 12, lineHeight: 18, textAlign: 'center' },
  permissionBox: { width: '100%', padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.white },
  permissionTitle: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  permissionText: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 17 },
  unavailableBox: { gap: spacing.xs, backgroundColor: colors.orangeSoft },
  unavailableTitle: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  unavailableText: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
})
