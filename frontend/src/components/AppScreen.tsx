import type { PropsWithChildren, ReactNode } from 'react'
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View, type ScrollViewProps } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { colors, spacing } from '../styles/theme'

interface AppScreenProps extends PropsWithChildren {
  eyebrow?: string
  right?: ReactNode
  scroll?: boolean
  subtitle?: string
  title?: string
  contentContainerStyle?: ScrollViewProps['contentContainerStyle']
}

export function AppScreen({
  children,
  eyebrow,
  right,
  scroll = true,
  subtitle,
  title,
  contentContainerStyle,
}: AppScreenProps) {
  const content = (
    <>
      {(title || eyebrow || right) && (
        <View style={styles.header}>
          <View style={styles.heading}>
            {eyebrow ? <Text style={styles.eyebrow}>{eyebrow}</Text> : null}
            {title ? <Text style={styles.title}>{title}</Text> : null}
            {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
          </View>
          {right}
        </View>
      )}
      {children}
    </>
  )

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : 'height'} keyboardVerticalOffset={72}>
        {scroll ? (
          <ScrollView
            contentContainerStyle={[styles.content, contentContainerStyle]}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >
            {content}
          </ScrollView>
        ) : (
          <View style={[styles.content, styles.fill]}>{content}</View>
        )}
      </KeyboardAvoidingView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: colors.background },
  fill: { flex: 1 },
  content: { paddingHorizontal: 18, paddingTop: 14, paddingBottom: 48, gap: 18 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: spacing.md, marginBottom: 2 },
  heading: { flex: 1 },
  eyebrow: { color: '#CF5F17', fontSize: 9, fontWeight: '900', letterSpacing: 1.45, marginBottom: 5 },
  title: { color: '#35241B', fontSize: 26, lineHeight: 34, fontWeight: '900', letterSpacing: -1.1 },
  subtitle: { color: '#806352', fontSize: 12, lineHeight: 19, marginTop: 6 },
})
