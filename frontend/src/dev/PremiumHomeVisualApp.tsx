import { createNativeStackNavigator } from '@react-navigation/native-stack'
import { NavigationContainer } from '@react-navigation/native'
import { Text, View } from 'react-native'
import { SafeAreaProvider } from 'react-native-safe-area-context'

import { AppStateProvider } from '../hooks/useAppState'
import { CustomerHomeScreen } from '../pages/customer/CustomerHomeScreen'

// Isolated screenshot harness only. Original app routes and production entry stay unchanged.
const Stack = createNativeStackNavigator()
function Placeholder() { return <View><Text>Visual-only route placeholder</Text></View> }
export default function PremiumHomeVisualApp() {
  return <SafeAreaProvider><AppStateProvider><NavigationContainer>
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      <Stack.Screen name="CustomerHome" component={CustomerHomeScreen} />
      <Stack.Screen name="CustomerSearch" component={Placeholder} />
      <Stack.Screen name="CustomerTabs" component={Placeholder} />
      <Stack.Screen name="CustomerInfo" component={Placeholder} />
      <Stack.Screen name="TruckDetail" component={Placeholder} />
    </Stack.Navigator>
  </NavigationContainer></AppStateProvider></SafeAreaProvider>
}
