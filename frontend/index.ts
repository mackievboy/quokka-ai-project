import { registerRootComponent } from 'expo'

import App from './App'
import { configureWebViewport } from './src/features/seasonal/configureWebViewport'

configureWebViewport()

registerRootComponent(App)
