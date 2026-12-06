import { createApp } from 'vue'
import Page from './components/Page.vue'

if (typeof document !== 'undefined' && document.getElementById('app')) {
  createApp(Page).mount('#app')
}
