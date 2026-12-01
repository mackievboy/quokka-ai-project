import { StyleSheet, View } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'

export function SkeletonCard() {
  return (
    <View style={styles.card} accessibilityLabel="콘텐츠 불러오는 중">
      <View style={styles.image} />
      <View style={styles.copy}>
        <View style={[styles.line, styles.long]} />
        <View style={[styles.line, styles.medium]} />
        <View style={[styles.line, styles.short]} />
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  card: { overflow: 'hidden', borderWidth: 1, borderColor: colors.line, borderRadius: radius.lg, backgroundColor: colors.white },
  image: { height: 130, backgroundColor: colors.orangeSoft },
  copy: { gap: spacing.sm, padding: spacing.lg },
  line: { height: 12, borderRadius: radius.pill, backgroundColor: colors.line },
  long: { width: '78%' },
  medium: { width: '56%' },
  short: { width: '36%' },
})
