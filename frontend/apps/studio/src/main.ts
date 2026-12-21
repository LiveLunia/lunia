import { createApp } from 'vue'
import '@vue-flow/core/dist/style.css'
import '@lunia/theme/fonts.css'
import '@lunia/theme/tokens.css'
import '@lunia/theme/interactions.css'
import './styles/theme.css'
import './styles/standalone.css'
import './styles/base.css'
import '@lunia/theme/studio-bridge.css'
import App from './App.vue'
import { vFill } from './directives/fill'

createApp(App).directive('fill', vFill).mount('#app')
