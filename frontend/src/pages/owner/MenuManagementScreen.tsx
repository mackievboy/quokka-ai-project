import { MaterialCommunityIcons } from '@expo/vector-icons'
import * as ImagePicker from 'expo-image-picker'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import type { MenuItem } from '../../api/models'
import { AppButton } from '../../components/AppButton'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import { Chip } from '../../components/Chip'
import { colors, radius, spacing } from '../../styles/theme'

type LocalMenu = MenuItem & { imageUri?: string; description: string; soldOut: boolean }
const initialMenus: LocalMenu[] = [{ id: 'redbean', name: '붕어빵 (팥)', price: 2000, emoji: '🐟', description: '달콤한 팥이 가득한 대표 메뉴', soldOut: false }, { id: 'cream', name: '붕어빵 (슈크림)', price: 2000, emoji: '🥐', description: '부드러운 슈크림 붕어빵', soldOut: false }, { id: 'mini', name: '미니 붕어빵 (5개)', price: 4000, emoji: '🧇', description: '나눠 먹기 좋은 미니 세트', soldOut: true }]
function MenuToolButton({ color = colors.brown, icon, label, onPress }: { color?: string; icon: keyof typeof MaterialCommunityIcons.glyphMap; label: string; onPress: () => void }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({ pressed }) => [styles.toolButton, pressed && styles.toolButtonPressed]}><MaterialCommunityIcons name={icon} size={20} color={color} /></Pressable>
}
export function MenuManagementScreen() {
  const [menus, setMenus] = useState(initialMenus)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [price, setPrice] = useState('')
  const [description, setDescription] = useState('')
  const [soldOut, setSoldOut] = useState(false)
  const [imageUri, setImageUri] = useState<string | undefined>()
  const [errors, setErrors] = useState({ name: '', price: '' })
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'failed'>('idle')
  const openForm = (menu?: LocalMenu) => { setEditingId(menu?.id ?? 'new'); setName(menu?.name ?? ''); setPrice(menu ? String(menu.price) : ''); setDescription(menu?.description ?? ''); setSoldOut(menu?.soldOut ?? false); setImageUri(menu?.imageUri); setErrors({ name: '', price: '' }); setSaveState('idle') }
  const pickImage = async () => { const permission = await ImagePicker.requestMediaLibraryPermissionsAsync(); if (!permission.granted) { setSaveState('failed'); return }; const result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'] }); if (!result.canceled) setImageUri(result.assets[0]?.uri) }
  const save = async () => { if (saveState === 'saving') return; const next = { name: name.trim() ? '' : '메뉴명을 입력해 주세요.', price: /^\d+$/.test(price) ? '' : '가격은 0 이상의 정수로 입력해 주세요.' }; setErrors(next); if (next.name || next.price) return; setSaveState('saving'); await new Promise((resolve) => setTimeout(resolve, 350)); const data = { name: name.trim(), price: Number(price), description: description.trim(), soldOut, imageUri }; if (editingId === 'new') setMenus((current) => [...current, { id: `menu-${Date.now()}`, emoji: '🍽️', ...data }]); else setMenus((current) => current.map((menu) => menu.id === editingId ? { ...menu, ...data } : menu)); setEditingId(null); setSaveState('saved') }
  const move = (index: number, direction: -1 | 1) => setMenus((current) => { const target = index + direction; if (target < 0 || target >= current.length) return current; const next = [...current]; [next[index], next[target]] = [next[target]!, next[index]!]; return next })
  return <AppScreen title="메뉴 관리" subtitle="추가·수정·삭제·정렬은 로컬 상태로 연결됩니다.">
    <BrandHero eyebrow="MENU COLLECTION" title={'오늘의 맛을\\n정성스럽게 소개해요.'} description="메뉴 사진과 가격을 관리해요." variant="sage" />
    {menus.length ? <View style={styles.list}>{menus.map((menu, index) => <AppCard key={menu.id} style={styles.menu}><Image source={menu.imageUri ? { uri: menu.imageUri } : premiumPhotography.menu(menu.id)} style={styles.photo} /><View style={styles.copy}><View style={styles.nameRow}><Text style={styles.name}>{menu.name}</Text>{menu.soldOut ? <Text style={styles.soldOut}>품절</Text> : null}</View><Text style={styles.description} numberOfLines={1}>{menu.description || '설명 없음'}</Text><Text style={styles.price}>{menu.price === 0 ? '무료' : `${menu.price.toLocaleString()}원`}</Text></View><View style={styles.tools}><MenuToolButton label="위로 이동" icon="chevron-up" onPress={() => move(index, -1)} /><MenuToolButton label="아래로 이동" icon="chevron-down" onPress={() => move(index, 1)} /><MenuToolButton label={`${menu.name} 수정`} icon="pencil-outline" onPress={() => openForm(menu)} /><MenuToolButton label={`${menu.name} 삭제`} icon="trash-can-outline" color={colors.danger} onPress={() => setDeleteId(menu.id)} /></View></AppCard>)}</View> : <StatusView tone="empty" title="등록된 메뉴가 없어요" description="메뉴를 추가하면 소비자 상세와 광고 제작에 사용할 수 있습니다." actionLabel="첫 메뉴 추가" onAction={() => openForm()} />}
    {editingId ? <AppCard style={styles.editor}><Text style={styles.editorTitle}>{editingId === 'new' ? '새 메뉴 추가' : '메뉴 수정'}</Text><FormField label="메뉴명" value={name} onChangeText={setName} error={errors.name} /><FormField label="가격" keyboardType="number-pad" value={price} onChangeText={(value) => setPrice(value.replace(/\D/g, ''))} error={errors.price} helper="0원도 허용합니다." /><FormField label="메뉴 설명" optional multiline maxLength={200} value={description} onChangeText={setDescription} helper={`${description.length}/200자 · 일반 메뉴 설명 정책`} /><View><Text style={styles.editorLabel}>판매 상태</Text><View style={styles.stateChips}><Chip label="판매 중" selected={!soldOut} onPress={() => setSoldOut(false)} /><Chip label="품절" selected={soldOut} onPress={() => setSoldOut(true)} /></View></View><AppButton variant="secondary" label={imageUri ? '메뉴 사진 다시 선택' : '메뉴 사진 선택'} onPress={() => void pickImage()} />{imageUri ? <Image source={{ uri: imageUri }} style={styles.preview} /> : null}<View style={styles.actions}><AppButton disabled={saveState === 'saving'} style={styles.button} variant="ghost" label="취소" onPress={() => setEditingId(null)} /><AppButton loading={saveState === 'saving'} disabled={saveState === 'saving'} style={styles.button} label="저장" onPress={() => void save()} /></View></AppCard> : <AppButton label="+ 메뉴 추가" onPress={() => openForm()} />}
    {saveState === 'saved' ? <Text style={styles.saved}>✓ 로컬 Mock 메뉴에 저장했습니다.</Text> : null}{saveState === 'failed' ? <Text style={styles.error}>사진 권한이 없어 이미지를 선택하지 못했습니다. 메뉴 정보는 계속 저장할 수 있습니다.</Text> : null}
    <ConfirmModal visible={Boolean(deleteId)} danger title="메뉴를 삭제할까요?" description="로컬 목록에서 삭제되며 이 작업은 되돌릴 수 없습니다." confirmLabel="삭제" onCancel={() => setDeleteId(null)} onConfirm={() => { setMenus((current) => current.filter((item) => item.id !== deleteId)); setDeleteId(null) }} />
  </AppScreen>
}
const styles = StyleSheet.create({ list: { gap: spacing.sm }, menu: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, padding: spacing.md }, emoji: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center', borderRadius: radius.md, backgroundColor: colors.orangeSoft }, emojiText: { fontSize: 27 }, photo: { width: 52, height: 52, borderRadius: radius.md }, copy: { flex: 1, minWidth: 0 }, nameRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm }, name: { flexShrink: 1, color: colors.brown, fontSize: 14, fontWeight: '900' }, soldOut: { paddingHorizontal: 7, paddingVertical: 3, color: colors.danger, backgroundColor: '#FCE8E5', borderRadius: radius.pill, fontSize: 9, fontWeight: '900' }, description: { color: colors.brownSoft, marginTop: 3, fontSize: 10 }, price: { color: colors.brownSoft, marginTop: 4, fontSize: 12 }, tools: { width: 92, flexShrink: 0, flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 4 }, toolButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, borderRadius: 22, backgroundColor: colors.surfaceStrong }, toolButtonPressed: { opacity: 0.72, transform: [{ scale: 0.96 }] }, editor: { gap: spacing.md, backgroundColor: colors.orangeSoft }, editorTitle: { color: colors.brown, fontSize: 17, fontWeight: '900' }, editorLabel: { color: colors.brown, marginBottom: spacing.sm, fontSize: 13, fontWeight: '900' }, stateChips: { flexDirection: 'row', gap: spacing.sm }, preview: { width: '100%', height: 160, borderRadius: radius.md, resizeMode: 'cover' }, actions: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 }, saved: { color: colors.green, fontSize: 12, fontWeight: '900', textAlign: 'center' }, error: { color: colors.danger, fontSize: 11, lineHeight: 17, textAlign: 'center' } })
