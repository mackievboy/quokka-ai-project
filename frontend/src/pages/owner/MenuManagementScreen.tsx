import { MaterialCommunityIcons } from '@expo/vector-icons'
import * as ImagePicker from 'expo-image-picker'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import type { MenuItem } from '../../api/models'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import { colors, radius, spacing } from '../../styles/theme'

type LocalMenu = MenuItem & { imageUri?: string }
const initialMenus: LocalMenu[] = [{ id: 'redbean', name: '붕어빵 (팥)', price: 2000, emoji: '🐟' }, { id: 'cream', name: '붕어빵 (슈크림)', price: 2000, emoji: '🥐' }, { id: 'mini', name: '미니 붕어빵 (5개)', price: 4000, emoji: '🧇' }]
export function MenuManagementScreen() {
  const [menus, setMenus] = useState(initialMenus)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [price, setPrice] = useState('')
  const [imageUri, setImageUri] = useState<string | undefined>()
  const [errors, setErrors] = useState({ name: '', price: '' })
  const [saveState, setSaveState] = useState<'idle' | 'saved' | 'failed'>('idle')
  const openForm = (menu?: LocalMenu) => { setEditingId(menu?.id ?? 'new'); setName(menu?.name ?? ''); setPrice(menu ? String(menu.price) : ''); setImageUri(menu?.imageUri); setErrors({ name: '', price: '' }); setSaveState('idle') }
  const pickImage = async () => { const permission = await ImagePicker.requestMediaLibraryPermissionsAsync(); if (!permission.granted) { setSaveState('failed'); return }; const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'] }); if (!result.canceled) setImageUri(result.assets[0]?.uri) }
  const save = () => { const next = { name: name.trim() ? '' : '메뉴명을 입력해 주세요.', price: /^\d+$/.test(price) ? '' : '가격은 0 이상의 정수로 입력해 주세요.' }; setErrors(next); if (next.name || next.price) return; const data = { name: name.trim(), price: Number(price), imageUri }; if (editingId === 'new') setMenus((current) => [...current, { id: `menu-${Date.now()}`, emoji: '🍽️', ...data }]); else setMenus((current) => current.map((menu) => menu.id === editingId ? { ...menu, ...data } : menu)); setEditingId(null); setSaveState('saved') }
  const move = (index: number, direction: -1 | 1) => setMenus((current) => { const target = index + direction; if (target < 0 || target >= current.length) return current; const next = [...current]; [next[index], next[target]] = [next[target]!, next[index]!]; return next })
  return <AppScreen title="메뉴 관리" subtitle="추가·수정·삭제·정렬은 로컬 상태로 연결됩니다.">
    {menus.length ? <View style={styles.list}>{menus.map((menu, index) => <AppCard key={menu.id} style={styles.menu}>{menu.imageUri ? <Image source={{ uri: menu.imageUri }} style={styles.photo} /> : <View style={styles.emoji}><Text style={styles.emojiText}>{menu.emoji}</Text></View>}<View style={styles.copy}><Text style={styles.name}>{menu.name}</Text><Text style={styles.price}>{menu.price === 0 ? '무료' : `${menu.price.toLocaleString()}원`}</Text></View><View style={styles.tools}><Pressable accessibilityLabel="위로 이동" onPress={() => move(index, -1)}><MaterialCommunityIcons name="chevron-up" size={22} color={colors.brown} /></Pressable><Pressable accessibilityLabel="아래로 이동" onPress={() => move(index, 1)}><MaterialCommunityIcons name="chevron-down" size={22} color={colors.brown} /></Pressable><Pressable accessibilityLabel={`${menu.name} 수정`} onPress={() => openForm(menu)}><MaterialCommunityIcons name="pencil-outline" size={22} color={colors.brown} /></Pressable><Pressable accessibilityLabel={`${menu.name} 삭제`} onPress={() => setDeleteId(menu.id)}><MaterialCommunityIcons name="trash-can-outline" size={22} color={colors.danger} /></Pressable></View></AppCard>)}</View> : <StatusView tone="empty" title="등록된 메뉴가 없어요" description="메뉴를 추가하면 소비자 상세와 광고 제작에 사용할 수 있습니다." actionLabel="첫 메뉴 추가" onAction={() => openForm()} />}
    {editingId ? <AppCard style={styles.editor}><Text style={styles.editorTitle}>{editingId === 'new' ? '새 메뉴 추가' : '메뉴 수정'}</Text><FormField label="메뉴명" value={name} onChangeText={setName} error={errors.name} /><FormField label="가격" keyboardType="number-pad" value={price} onChangeText={(value) => setPrice(value.replace(/\D/g, ''))} error={errors.price} helper="0원도 허용합니다." /><AppButton variant="secondary" label={imageUri ? '메뉴 사진 다시 선택' : '메뉴 사진 선택'} onPress={() => void pickImage()} />{imageUri ? <Image source={{ uri: imageUri }} style={styles.preview} /> : null}<View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="취소" onPress={() => setEditingId(null)} /><AppButton style={styles.button} label="저장" onPress={save} /></View></AppCard> : <AppButton label="+ 메뉴 추가" onPress={() => openForm()} />}
    {saveState === 'saved' ? <Text style={styles.saved}>✓ 로컬 Mock 메뉴에 저장했습니다.</Text> : null}{saveState === 'failed' ? <Text style={styles.error}>사진 권한이 없어 이미지를 선택하지 못했습니다. 메뉴 정보는 계속 저장할 수 있습니다.</Text> : null}
    <ConfirmModal visible={Boolean(deleteId)} danger title="메뉴를 삭제할까요?" description="로컬 목록에서 삭제되며 이 작업은 되돌릴 수 없습니다." confirmLabel="삭제" onCancel={() => setDeleteId(null)} onConfirm={() => { setMenus((current) => current.filter((item) => item.id !== deleteId)); setDeleteId(null) }} />
  </AppScreen>
}
const styles = StyleSheet.create({ list: { gap: spacing.sm }, menu: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, padding: spacing.md }, emoji: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center', borderRadius: radius.md, backgroundColor: colors.orangeSoft }, emojiText: { fontSize: 27 }, photo: { width: 52, height: 52, borderRadius: radius.md }, copy: { flex: 1 }, name: { color: colors.brown, fontSize: 14, fontWeight: '900' }, price: { color: colors.brownSoft, marginTop: 4, fontSize: 12 }, tools: { flexDirection: 'row', gap: spacing.sm }, editor: { gap: spacing.md, backgroundColor: colors.orangeSoft }, editorTitle: { color: colors.brown, fontSize: 17, fontWeight: '900' }, preview: { width: '100%', height: 160, borderRadius: radius.md, resizeMode: 'cover' }, actions: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 }, saved: { color: colors.green, fontSize: 12, fontWeight: '900', textAlign: 'center' }, error: { color: colors.danger, fontSize: 11, lineHeight: 17, textAlign: 'center' } })
