import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'

import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'

export function OwnerAccessRequiredScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { account, ownerApplicationStatus } = useAppState()
  const signedOut = !account
  const title = signedOut ? '점주 로그인이 필요합니다' : ownerStatusPresentation[ownerApplicationStatus].title
  const description = signedOut ? '카카오 일반 계정으로 로그인하고 점주 등록 신청을 완료해 주세요.' : 'Mock 승인과 실제 권한은 다릅니다. 실서비스에서는 Backend가 승인된 점주 권한을 확인해야 합니다.'
  const handleAction = () => {
    if (signedOut) navigation.replace('OwnerLogin', { intent: 'owner-application' })
    else navigation.replace('OwnerApplicationStatus')
  }
  return <AppScreen eyebrow="OWNER / ACCESS" title="점주 전용"><StatusView tone="locked" title={title} description={description} actionLabel={signedOut ? '카카오 로그인' : '점주 신청 상태 확인'} onAction={handleAction} secondaryActionLabel="소비자 화면으로" onSecondaryAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
}
