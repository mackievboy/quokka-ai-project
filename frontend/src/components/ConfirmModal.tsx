import { Modal, Pressable, StyleSheet, Text, View } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'
import { AppButton } from './AppButton'

interface ConfirmModalProps {
  cancelLabel?: string
  confirmLabel?: string
  danger?: boolean
  description: string
  onCancel: () => void
  onConfirm: () => void
  title: string
  visible: boolean
}

export function ConfirmModal({ cancelLabel = '취소', confirmLabel = '확인', danger, description, onCancel, onConfirm, title, visible }: ConfirmModalProps) {
  return (
    <Modal animationType="fade" transparent visible={visible} onRequestClose={onCancel}>
      <View style={styles.modalRoot}>
        <Pressable accessibilityRole="button" accessibilityLabel="모달 닫기" style={styles.backdrop} onPress={onCancel} />
        <View accessibilityRole="alert" style={styles.dialog}>
          <View style={[styles.accent, danger && styles.dangerAccent]} />
          <Text style={styles.title}>{title}</Text>
          <Text style={styles.description}>{description}</Text>
          <View style={styles.actions}>
            <AppButton label={cancelLabel} variant="ghost" style={styles.button} onPress={onCancel} />
            <AppButton label={confirmLabel} style={[styles.button, danger && styles.dangerButton]} onPress={onConfirm} />
          </View>
        </View>
      </View>
    </Modal>
  )
}

const styles = StyleSheet.create({
  modalRoot: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: spacing.xl },
  backdrop: { ...StyleSheet.absoluteFill, backgroundColor: '#24170FA8' },
  dialog: {
    width: '100%',
    maxWidth: 420,
    overflow: 'hidden',
    padding: spacing.xl,
    borderRadius: radius.lg,
    backgroundColor: colors.white,
    shadowColor: colors.brown,
    shadowOffset: { width: 0, height: 12 },
    shadowOpacity: 0.22,
    shadowRadius: 24,
    elevation: 12,
    zIndex: 1,
  },
  accent: { position: 'absolute', top: 0, left: 0, right: 0, height: 6, backgroundColor: colors.orange },
  dangerAccent: { backgroundColor: colors.danger },
  title: { color: colors.brown, fontSize: 20, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20 },
  actions: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.xl },
  button: { flex: 1 },
  dangerButton: { backgroundColor: colors.danger },
})
