import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import vuetify from './plugins/vuetify'
import '@fontsource/outfit/400.css'
import '@fontsource/outfit/500.css'
import '@fontsource/outfit/600.css'
import '@fontsource/outfit/700.css'
import '@mdi/font/css/materialdesignicons.css'
import './styles/main.scss'

function disableBrowserAutofill(root: ParentNode = document) {
  root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(
    'input, textarea, select',
  ).forEach((el) => {
    const type = (el.getAttribute('type') || '').toLowerCase()
    if (type === 'file' || type === 'hidden' || type === 'checkbox' || type === 'radio') return
    el.setAttribute('autocomplete', 'off')
    el.setAttribute('autocorrect', 'off')
    el.setAttribute('autocapitalize', 'off')
    el.setAttribute('spellcheck', 'false')
  })
}

function installAutofillDisabler() {
  disableBrowserAutofill()
  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      for (const node of Array.from(mutation.addedNodes)) {
        if (!(node instanceof HTMLElement)) continue
        if (node.matches('input, textarea, select')) {
          disableBrowserAutofill(node.parentElement || document)
        } else if (node.querySelector('input, textarea, select')) {
          disableBrowserAutofill(node)
        }
      }
    }
  })
  observer.observe(document.body || document.documentElement, {
    childList: true,
    subtree: true,
  })
}

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(vuetify)
app.mount('#app')
installAutofillDisabler()
