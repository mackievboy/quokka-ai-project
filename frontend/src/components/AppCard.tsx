import type { PropsWithChildren } from 'react'
import { StyleSheet, View, type ViewProps } from 'react-native'

import { colors, shadow } from '../styles/theme'

export function AppCard({ children, style, ...props }: PropsWithChildren<ViewProps>) {
  return (
    <View style={[styles.card, style]} {...props}>
      {children}
    </View>
  )
}

const styles = StyleSheet.create({
  card: {
    padding: 18,
    borderWidth: 1,
    borderColor: '#F0DFD0',
    borderRadius: 21,
    backgroundColor: '#FFFEFB',
    ...shadow,
  },
})
