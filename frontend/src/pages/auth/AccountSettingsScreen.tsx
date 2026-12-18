import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Keyboard, StyleSheet, Text } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AccountSettings'>

export function AccountSettingsScreen({ navigation }: Props) {
  const { account, signOut, expireSession, profileAlias, setProfileAlias } = useAppState()
  const [modal, setModal] = useState<'logout' | 'switch' | null>(null)
  const [alias, setAlias] = useState(profileAlias ?? '')
  const [saving, setSaving] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [feedback, setFeedback] = useState('')
  const saveLockRef = useRef(false)
  const switchLockRef = useRef(false)
  useEffect(() => { setAlias(profileAlias ?? '') }, [profileAlias])
  if (!account) return <AppScreen eyebrow="ACCOUNT & SECURITY" title="계정 설정"><AppCard><Text style={styles.title}>로그인된 계정이 없습니다.</Text><AppButton label="소셜 로그인" onPress={() => navigation.replace('OwnerLogin', { intent: 'profile' })} /></AppCard></AppScreen>

  const signInLabel = account.provider === 'email' ? '테스트 점주 이메일 계정' : `${account.provider === 'kakao' ? '카카오' : '네이버'} 계정`
  const complete = async (switchAccount: boolean) => {
    Keyboard.dismiss()
    if (switchLockRef.current || switching) return
    switchLockRef.current = true
    setSwitching(true)
    try {
      await signOut()
      setModal(null)
      if (switchAccount) navigation.replace('OwnerLogin', { intent: 'profile' })
      else navigation.replace('CustomerTabs', { screen: 'CustomerProfile' })
    } finally {
      switchLockRef.current = false
      setSwitching(false)
    }
  }
  const saveAlias = async () => {
    Keyboard.dismiss()
    if (saveLockRef.current || saving) return
    saveLockRef.current = true
    setSaving(true)
    try {
      const ok = await setProfileAlias(alias)
      setFeedback(ok ? '이 기기의 프로필 표시 이름을 저장했습니다.' : '저장하지 못했습니다. 30자 이내로 입력하고 다시 시도해 주세요.')
    } finally {
      saveLockRef.current = false
      setSaving(false)
    }
  }
  return <AppScreen eyebrow="ACCOUNT & SECURITY" title="계정 설정" subtitle="계정 정보를 확인하고 관리하세요."><AppCard><Text style={styles.label}>로그인 계정</Text><Text style={styles.title}>{profileAlias || account.displayName.replace('테스트 사용자', '예시 사용자')}</Text><Text style={styles.text}>{signInLabel}</Text></AppCard><AppCard><FormField label="이 기기의 프로필 표시 이름" value={alias} onChangeText={setAlias} maxLength={30} helper="서버 계정 정보는 변경되지 않습니다." /><AppButton label="표시 이름 저장" loading={saving} disabled={saving} onPress={() => void saveAlias()} />{feedback ? <Text accessibilityRole="alert" style={styles.text}>{feedback}</Text> : null}</AppCard><AppButton label="로그아웃" variant="ghost" disabled={switching} onPress={() => setModal('logout')} /><AppButton label="다른 계정으로 로그인" variant="ghost" disabled={switching} onPress={() => setModal('switch')} /><AppCard style={styles.notice}><Text style={styles.title}>회원 탈퇴</Text><Text style={styles.text}>탈퇴 API와 본인 확인 계약이 확정되지 않아 앱에서 탈퇴를 실행할 수 없습니다. 로그아웃은 아래에서 가능합니다.</Text><AppButton disabled label="회원 탈퇴 · API 연동 준비 중" variant="ghost" onPress={() => undefined} /></AppCard>{(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppCard style={styles.notice}><Text style={styles.title}>세션 만료 상태</Text><Text style={styles.text}>실서비스에서는 만료된 세션을 정리하고 보호 화면 접근을 차단한 뒤 다시 로그인을 안내합니다.</Text><AppButton label="세션 만료 상태 확인" variant="secondary" onPress={() => { void expireSession(); navigation.replace('OwnerLogin', { intent: 'profile' }) }} /></AppCard> : null}<ConfirmModal visible={modal === 'logout'} title="로그아웃할까요?" description="현재 기기의 계정 세션을 종료합니다. 소비자 탐색은 계속 이용할 수 있습니다." confirmLabel="로그아웃" onCancel={() => setModal(null)} onConfirm={() => { void complete(false) }} /><ConfirmModal visible={modal === 'switch'} title="계정을 전환할까요?" description="현재 계정에서 로그아웃한 뒤 로그인 화면으로 이동합니다." confirmLabel="계정 전환" onCancel={() => setModal(null)} onConfirm={() => { void complete(true) }} /></AppScreen>
}

const styles = StyleSheet.create({ label: { color: colors.brownSoft, fontSize: 11 }, title: { color: colors.brown, marginTop: spacing.xs, fontSize: 16, fontWeight: '900' }, text: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12, lineHeight: 18 }, notice: { gap: spacing.sm, backgroundColor: colors.orangeSoft } })
