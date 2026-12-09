import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { NavigationContainer } from '@react-navigation/native'
import { Text, View } from 'react-native'
import { SafeAreaProvider } from 'react-native-safe-area-context'

import { AppStateProvider } from '../hooks/useAppState'
import { CustomerSearchScreen } from '../pages/customer/CustomerSearchScreen'
import { CustomerFavoritesScreen } from '../pages/customer/CustomerFavoritesScreen'
import { TruckDetailScreen } from '../pages/customer/TruckDetailScreen'
import type { RootStackParamList } from '../navigation/types'

// Browser-only visual test harness; *never* committed to production design branch.
const Stack = createNativeStackNavigator<RootStackParamList & { CustomerFavorites: undefined }>()
const initialRoute = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('screen') === 'favorites' ? 'CustomerFavorites' : 'CustomerSearch'

function Placeholder() { return <View><Text>Visual test route placeholder</Text></View> }

export default function ConsumerDiscoveryVisualApp() {
  return <SafeAreaProvider><AppStateProvider><NavigationContainer>
    <Stack.Navigator initialRouteName={initialRoute} screenOptions={{ headerShown: false }}>
      <Stack.Screen name="CustomerSearch" component={CustomerSearchScreen} />
      <Stack.Screen name="CustomerFavorites" component={CustomerFavoritesScreen} />
      <Stack.Screen name="TruckDetail" component={TruckDetailScreen} />
      <Stack.Screen name="CustomerTabs" component={Placeholder} />
      <Stack.Screen name="PublicLanding" component={Placeholder} />
    </Stack.Navigator>
  </NavigationContainer></AppStateProvider></SafeAreaProvider>
}
