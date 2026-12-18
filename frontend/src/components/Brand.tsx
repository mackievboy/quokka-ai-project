import { Image, StyleSheet, Text, View } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'

interface BrandProps {
  compact?: boolean
  inverse?: boolean
}

export function Brand({ compact, inverse }: BrandProps) {
  return (
    <View style={styles.row}>
      <View style={[styles.mark, inverse && styles.inverseMark]}>
        <Image source={require('../assets/brand/trucksekwon-logo.png')} style={styles.image} />
      </View>
      <View>
        <Text style={[styles.name, inverse && styles.inverseText, compact && styles.compactName]}>트럭세권</Text>
        {!compact ? <Text style={[styles.subname, inverse && styles.inverseText]}>TRUCKSEKWON</Text> : null}
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  mark: { width: 44, height: 44, overflow: 'hidden', borderRadius: radius.pill, backgroundColor: colors.orangeSoft },
  inverseMark: { borderWidth: 2, borderColor: colors.white },
  image: { width: '100%', height: '100%', resizeMode: 'cover' },
  name: { color: colors.brown, fontSize: 21, lineHeight: 22, fontWeight: '900' },
  compactName: { fontSize: 18 },
  subname: { color: colors.orange, fontSize: 14, fontWeight: '900' },
  inverseText: { color: colors.white },
})
