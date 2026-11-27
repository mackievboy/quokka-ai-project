import { useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { SkeletonCard } from '../../components/SkeletonCard'
import { StatusView } from '../../components/StatusView'
import { colors, spacing } from '../../styles/theme'

const states = ['loading', 'network', 'server', 'empty', 'not-found', 'permission', 'saving', 'saved', 'failed'] as const
type DemoState = typeof states[number]

const copy: Record<Exclude<DemoState, 'loading'>, { title: string; description: string; tone: 'empty' | 'error' | 'success' | 'locked' | 'info' }> = {
  network: { title: '네트워크에 연결할 수 없어요', description: '인터넷 연결을 확인하고 다시 시도해 주세요.', tone: 'error' },
  server: { title: '서버 연결에 실패했어요', description: '기존 Mock UI는 계속 이용할 수 있습니다.', tone: 'error' },
  empty: { title: '표시할 데이터가 없어요', description: '새 항목을 등록하면 이곳에 표시됩니다.', tone: 'empty' },
  'not-found': { title: '페이지를 찾을 수 없어요', description: '잘못된 링크이거나 삭제된 항목입니다.', tone: 'error' },
  permission: { title: '접근 권한이 없어요', description: '승인된 계정만 이 기능을 이용할 수 있습니다.', tone: 'locked' },
  saving: { title: '저장하고 있어요', description: '화면을 닫지 말고 잠시 기다려 주세요.', tone: 'info' },
  saved: { title: '저장했습니다', description: '변경 내용이 로컬 Mock 상태에 반영되었습니다.', tone: 'success' },
  failed: { title: '저장하지 못했어요', description: '입력 내용을 유지했습니다. 다시 시도해 주세요.', tone: 'error' },
}

export function UIStateGalleryScreen() {
  const [state, setState] = useState<DemoState>('loading')
  return <AppScreen eyebrow="DEVELOPMENT ONLY" title="공통 상태 UI" subtitle="실제 오류를 발생시키지 않고 모든 세부 상태를 확인합니다.">
    <View style={styles.buttons}>{states.map((item) => <AppButton key={item} style={styles.button} variant={state === item ? 'primary' : 'ghost'} label={item} onPress={() => setState(item)} />)}</View>
    {state === 'loading' ? <AppCard><Text style={styles.label}>Skeleton loading</Text><SkeletonCard /><SkeletonCard /></AppCard> : <StatusView {...copy[state]} actionLabel={['network', 'server', 'failed'].includes(state) ? '다시 시도' : undefined} onAction={['network', 'server', 'failed'].includes(state) ? () => setState('loading') : undefined} />}
  </AppScreen>
}

const styles = StyleSheet.create({ buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, button: { minHeight: 42, paddingHorizontal: spacing.md }, label: { color: colors.brown, marginBottom: spacing.md, fontWeight: '900' } })
