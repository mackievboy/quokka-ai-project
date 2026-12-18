import { christmasFoodGallery } from '../../assets/christmas/food'
import type { ImageSourcePropType } from 'react-native'
import { Image, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { christmasBackgrounds, christmasMockVehicles } from '../../assets/christmas'
import { ChristmasCorner, ChristmasLights, ChristmasSnowEdge } from '../../components/ChristmasDecor'
import { christmasColors, premiumRadius, premiumSpacing } from '../../styles/theme'

const backgrounds = Object.entries(christmasBackgrounds) as [string, ImageSourcePropType][]
const vehicles = Object.entries(christmasMockVehicles) as [string, ImageSourcePropType][]

export function ChristmasAssetGalleryScreen() {
  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          <ChristmasLights style={styles.lights} />
          <ChristmasCorner style={styles.corner} />
          <Text style={styles.eyebrow}>CHRISTMAS PREMIUM · DEV ASSET REVIEW</Text>
          <Text accessibilityRole="header" style={styles.title}>시즌 에셋 미리보기</Text>
          <Text style={styles.description}>기존 트쿠 36종은 변경하지 않았습니다. 아래 이미지는 로컬 Mock UI에만 사용하며 API 이미지와 점주 원본을 대체하지 않습니다.</Text>
        </View>

        <View style={styles.palette}>
          {Object.entries(christmasColors).slice(0, 6).map(([name, color]) => (
            <View key={name} style={styles.swatchItem}>
              <View style={[styles.swatch, { backgroundColor: color }]} />
              <Text style={styles.swatchLabel}>{name}</Text>
            </View>
          ))}
        </View>

        <View style={styles.sectionHeader}>
          <Text style={styles.sectionTitle}>핵심 배경</Text>
          <Text style={styles.count}>{backgrounds.length} PNG + WebP</Text>
        </View>
        <View style={styles.backgroundGrid}>
          {backgrounds.map(([name, source]) => (
            <View key={name} style={styles.backgroundCard}>
              <Image source={source} resizeMode="cover" style={styles.backgroundImage} />
              <View style={styles.caption}><Text style={styles.assetName}>{name}</Text><Text style={styles.assetMeta}>MOCK / SEASONAL</Text></View>
            </View>
          ))}
        </View>

        <View style={styles.sectionHeader}>
          <Text style={styles.sectionTitle}>푸드트럭·마켓</Text>
          <Text style={styles.count}>{vehicles.length} transparent PNG + WebP</Text>
        </View>
        <View style={styles.vehicleGrid}>
          {vehicles.map(([name, source]) => (
            <View key={name} style={styles.vehicleCard}>
              <View style={styles.checker}>
                <Image source={source} resizeMode="contain" style={styles.vehicleImage} />
              </View>
              <Text style={styles.assetName}>{name}</Text>
              <Text style={styles.assetMeta}>CONCEPT · MOCK</Text>
            </View>
          ))}
        </View>

        <View style={styles.sectionHeader}><Text style={styles.sectionTitle}>승인된 겨울 음식</Text><Text style={styles.count}>17 · MOCK</Text></View>
        <View style={styles.vehicleGrid}>{christmasFoodGallery.map((food) => <View key={food.key} style={styles.vehicleCard}><Image source={food.source} resizeMode="cover" style={styles.backgroundImage} /><Text style={styles.assetName}>{food.label}</Text><Text style={styles.assetMeta}>SEASONAL / MOCK</Text></View>)}</View>
        <View style={styles.decorCard}>
          <ChristmasCorner side="left" />
          <View style={styles.decorCopy}><Text style={styles.sectionTitle}>공통 장식 시스템</Text><Text style={styles.description}>솔가지·전구·눈 경계·눈꽃은 React Native 요소와 원본 SVG로 재사용합니다. 반복 이미지 생성 없이 크기와 배치만 화면별로 조정합니다.</Text></View>
          <ChristmasCorner />
        </View>
        <ChristmasSnowEdge />
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: christmasColors.canvas },
  content: { padding: premiumSpacing.lg, paddingBottom: premiumSpacing.xxl, gap: premiumSpacing.lg },
  header: { position: 'relative', overflow: 'hidden', padding: premiumSpacing.lg, paddingTop: 48, borderWidth: 1, borderColor: christmasColors.border, borderRadius: premiumRadius.sheet, backgroundColor: christmasColors.deepGreen },
  lights: { position: 'absolute', top: 4, left: 20, right: 20 },
  corner: { position: 'absolute', top: 4, right: -10 },
  eyebrow: { color: christmasColors.gold, fontSize: 9, fontWeight: '900', letterSpacing: 1.2 },
  title: { color: christmasColors.snow, marginTop: 8, fontSize: 27, lineHeight: 34, fontWeight: '900', letterSpacing: -0.8 },
  description: { color: christmasColors.muted, marginTop: 8, fontSize: 12, lineHeight: 19 },
  palette: { flexDirection: 'row', gap: 8, flexWrap: 'wrap' },
  swatchItem: { alignItems: 'center', gap: 4 },
  swatch: { width: 45, height: 38, borderWidth: 1, borderColor: christmasColors.border, borderRadius: 12 },
  swatchLabel: { color: christmasColors.muted, fontSize: 8, fontWeight: '700' },
  sectionHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: 12 },
  sectionTitle: { flex: 1, color: christmasColors.ink, fontSize: 20, lineHeight: 26, fontWeight: '900', letterSpacing: -0.5 },
  count: { color: christmasColors.orange, fontSize: 10, fontWeight: '900' },
  backgroundGrid: { gap: 12 },
  backgroundCard: { overflow: 'hidden', borderWidth: 1, borderColor: christmasColors.border, borderRadius: 18, backgroundColor: christmasColors.paper },
  backgroundImage: { width: '100%', aspectRatio: 1.5 },
  caption: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, padding: 12 },
  assetName: { flexShrink: 1, color: christmasColors.ink, fontSize: 11, fontWeight: '900' },
  assetMeta: { color: christmasColors.orange, fontSize: 7, fontWeight: '900', letterSpacing: 0.8 },
  vehicleGrid: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', rowGap: 12 },
  vehicleCard: { width: '48.5%', padding: 9, gap: 5, borderWidth: 1, borderColor: christmasColors.border, borderRadius: 16, backgroundColor: christmasColors.paper },
  checker: { height: 128, alignItems: 'center', justifyContent: 'center', overflow: 'hidden', borderRadius: 12, backgroundColor: '#EDE9E2' },
  vehicleImage: { width: '100%', height: '100%' },
  decorCard: { flexDirection: 'row', alignItems: 'center', gap: 8, padding: 14, borderWidth: 1, borderColor: christmasColors.border, borderRadius: 18, backgroundColor: '#FFF4E5' },
  decorCopy: { flex: 1 },
})
