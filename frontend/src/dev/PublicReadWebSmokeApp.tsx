import { SafeAreaProvider } from 'react-native-safe-area-context'
import { PublicReadPreviewScreen } from '../pages/customer/PublicReadPreviewScreen'

// GitHub Actions visual smoke harness only: NOT part of PR #53 or production App.
export default function PublicReadWebSmokeApp() {
  return <SafeAreaProvider><PublicReadPreviewScreen /></SafeAreaProvider>
}
