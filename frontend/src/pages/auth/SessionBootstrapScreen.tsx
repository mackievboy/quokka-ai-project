import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef } from 'react'
import { useIsFocused } from '@react-navigation/native'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { SplashVisual } from '../customer/SplashScreen'

type Props = NativeStackScreenProps<RootStackParamList, 'SessionBootstrap'>

export function SessionBootstrapScreen({ navigation }: Props) {
  const focused = useIsFocused()
  const { startupReady, hasCompletedOnboarding } = useAppState()
  const enteredAt = useRef(Date.now())
  const routed = useRef(false)
  useEffect(() => {
    if (!startupReady || !focused || routed.current) return
    const timer = setTimeout(() => {
      if (!navigation.isFocused() || routed.current) return
      routed.current = true
      const force = __DEV__ && process.env.EXPO_PUBLIC_FORCE_ONBOARDING === '1'
      navigation.replace(hasCompletedOnboarding && !force ? 'CustomerTabs' : 'Onboarding')
    }, Math.max(0, 1100 - (Date.now() - enteredAt.current)))
    return () => clearTimeout(timer)
  }, [startupReady, focused, hasCompletedOnboarding, navigation])
  return <SplashVisual />
}
