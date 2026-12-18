import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'

import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'

export function OwnerAccessRequiredScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { account, ownerApplicationStatus, ownerApiMode, backendOwnerLoading, backendOwnerError, hasOwnerAccess, refreshBackendOwnerStores } = useAppState()
  const signedOut = !account
  const title = signedOut ? '점주 로그인이 필요합니다' : ownerApiMode === 'backend' ? backendOwnerLoading ? '점주 권한을 확인하고 있습니다' : hasOwnerAccess ? '이 기능은 실제 연동 준비 중입니다' : '관리할 수 있는 매장이 없습니다' : ownerStatusPresentation[ownerApplicationStatus].title
  const description = signedOut ? '카카오 일반 계정으로 로그인하고 점주 등록 신청을 완료해 주세요.' : ownerApiMode === 'backend' ? backendOwnerError ? '점주 권한을 확인하지 못했습니다. 다시 시도해 주세요.' : '사업자 확인 후 매장 관리 권한이 부여되어야 합니다.' : '점주 등록을 먼저 완료해 주세요.'
  const handleAction = () => {
    if (signedOut || (ownerApiMode === 'backend' && backendOwnerError === 'authentication')) navigation.replace('OwnerLogin', { intent: 'owner-application' })
    else if (ownerApiMode === 'backend' && backendOwnerError) refreshBackendOwnerStores()
    else if (ownerApiMode === 'backend') navigation.replace(hasOwnerAccess ? 'OwnerTabs' : 'OwnerRegistration')
    else navigation.replace('OwnerApplicationStatus')
  }
  return <AppScreen eyebrow="OWNER / ACCESS" title="점주 전용"><StatusView tone="locked" title={title} description={description} actionLabel={signedOut ? '카카오 로그인' : ownerApiMode === 'backend' ? backendOwnerError === 'authentication' ? '다시 로그인' : backendOwnerError ? '권한 다시 확인' : hasOwnerAccess ? '관리 매장 보기' : '사업자 확인' : '점주 신청 상태 확인'} onAction={handleAction} secondaryActionLabel="소비자 화면으로" onSecondaryAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
}
