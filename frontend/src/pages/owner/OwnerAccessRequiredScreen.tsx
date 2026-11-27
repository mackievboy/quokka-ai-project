import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'

import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'

export function OwnerAccessRequiredScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { account, ownerApplicationStatus } = useAppState()
  const signedOut = !account
  const title = signedOut ? '점주 로그인이 필요합니다' : ownerApplicationStatus === 'pending' ? '점주 승인 심사 중입니다' : ownerApplicationStatus === 'rejected' ? '점주 신청이 반려되었습니다' : '승인된 점주만 사용할 수 있습니다'
  const description = signedOut ? '일반 계정으로 로그인하고 점주 등록 신청을 완료해 주세요.' : '화면에 저장된 상태만으로 권한을 부여하지 않습니다. 신청 상태를 확인해 주세요.'
  const handleAction = () => {
    if (signedOut) navigation.replace('OwnerLogin', { intent: 'owner-application' })
    else navigation.replace('OwnerApplicationStatus')
  }
  return <AppScreen title="점주 전용"><StatusView tone="locked" title={title} description={description} actionLabel={signedOut ? '카카오·네이버 로그인' : '점주 신청 상태 확인'} onAction={handleAction} secondaryActionLabel="소비자 화면으로" onSecondaryAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
}
