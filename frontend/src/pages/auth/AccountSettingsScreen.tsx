import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { StyleSheet, Text } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AccountSettings'>

export function AccountSettingsScreen({ navigation }: Props) {
  const { account, signOut, expireSession } = useAppState()
  const [modal, setModal] = useState<'logout' | 'withdraw' | null>(null)
  if (!account) return <AppScreen eyebrow="ACCOUNT & SECURITY" title="계정 설정"><AppCard><Text style={styles.title}>로그인된 계정이 없습니다.</Text><AppButton label="소셜 로그인" onPress={() => navigation.replace('OwnerLogin', { intent: 'profile' })} /></AppCard></AppScreen>

  const complete = () => { void signOut(); setModal(null); navigation.replace('CustomerTabs', { screen: 'CustomerProfile' }) }
  const signInLabel = account.provider === 'email' ? '테스트 점주 이메일 계정' : `${account.provider === 'kakao' ? '카카오' : '네이버'} 계정`
  return <AppScreen eyebrow="ACCOUNT & SECURITY" title="계정 설정" subtitle="계정 정보를 확인하고 관리하세요."><AppCard><Text style={styles.label}>로그인 계정</Text><Text style={styles.title}>{account.displayName.replace('테스트 사용자', '예시 사용자')}</Text><Text style={styles.text}>{signInLabel}</Text></AppCard><AppButton label="로그아웃" variant="ghost" onPress={() => setModal('logout')} /><AppButton label="계정 탈퇴 안내" variant="ghost" onPress={() => setModal('withdraw')} />{(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppCard style={styles.notice}><Text style={styles.title}>세션 만료 상태</Text><Text style={styles.text}>실서비스에서는 만료된 세션을 정리하고 보호 화면 접근을 차단한 뒤 다시 로그인을 안내합니다.</Text><AppButton label="세션 만료 상태 확인" variant="secondary" onPress={() => { void expireSession(); navigation.replace('OwnerLogin', { intent: 'profile' }) }} /></AppCard> : null}<ConfirmModal visible={modal === 'logout'} title="로그아웃할까요?" description="현재 기기의 계정 세션을 종료합니다. 소비자 탐색은 계속 이용할 수 있습니다." confirmLabel="로그아웃" onCancel={() => setModal(null)} onConfirm={complete} /><ConfirmModal visible={modal === 'withdraw'} danger title="계정 탈퇴 안내" description="현재 기기의 계정 상태만 제거합니다. 실제 계정 탈퇴 기능은 준비 중입니다." confirmLabel="계정 상태 제거" onCancel={() => setModal(null)} onConfirm={complete} /></AppScreen>
}

const styles = StyleSheet.create({ label: { color: colors.brownSoft, fontSize: 11 }, title: { color: colors.brown, marginTop: spacing.xs, fontSize: 16, fontWeight: '900' }, text: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12, lineHeight: 18 }, notice: { gap: spacing.sm, backgroundColor: colors.orangeSoft } })
