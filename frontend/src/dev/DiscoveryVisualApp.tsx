import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { NavigationContainer } from '@react-navigation/native'
import { Text, View } from 'react-native'
import { SafeAreaProvider } from 'react-native-safe-area-context'
import { AppStateProvider } from '../hooks/useAppState'
import type { RootStackParamList } from '../navigation/types'
import { CustomerSearchScreen } from '../pages/customer/CustomerSearchScreen'
import { TruckDetailScreen } from '../pages/customer/TruckDetailScreen'

// Temporary browser-only harness, NOT in production/PR code.
const Stack = createNativeStackNavigator<RootStackParamList>()
const Placeholder = () => <View><Text>Isolated test destination</Text></View>
export default function DiscoveryVisualApp() {
  return <SafeAreaProvider><AppStateProvider><NavigationContainer>
    <Stack.Navigator initialRouteName="CustomerSearch" screenOptions={{headerShown:false}}>
      <Stack.Screen name="CustomerSearch" component={CustomerSearchScreen} />
      <Stack.Screen name="TruckDetail" component={TruckDetailScreen} />
      <Stack.Screen name="CustomerTabs" component={Placeholder} />
      <Stack.Screen name="PublicLanding" component={Placeholder} />
    </Stack.Navigator>
  </NavigationContainer></AppStateProvider></SafeAreaProvider>
}
