import 'vuetify/styles'
import { createVuetify } from 'vuetify'
import { AliceTheme } from '@/theme/light'
import { AliceThemeDark } from '@/theme/dark'

export default createVuetify({
  theme: {
    defaultTheme: 'AliceTheme',
    themes: {
      AliceTheme,
      AliceThemeDark,
    },
  },
  defaults: {
    VBtn: {},
    VBtnGroup: { rounded: 'lg' },
    VBtnToggle: { rounded: 'lg' },
    VCard: { rounded: 'xl' },
    VSnackbar: { elevation: 6, rounded: 'lg' },
    VTextField: {
      variant: 'outlined',
      density: 'comfortable',
      color: 'primary',
      autocomplete: 'off',
    },
    VTextarea: {
      variant: 'outlined',
      density: 'comfortable',
      color: 'primary',
      autocomplete: 'off',
    },
    VSelect: {
      variant: 'outlined',
      density: 'comfortable',
      color: 'primary',
      autocomplete: 'off',
    },
    VCombobox: {
      variant: 'outlined',
      density: 'comfortable',
      color: 'primary',
      autocomplete: 'off',
    },
    VAutocomplete: {
      variant: 'outlined',
      density: 'comfortable',
      color: 'primary',
      autocomplete: 'off',
    },
    VSwitch: { color: 'primary', inset: true, hideDetails: 'auto' },
    VTooltip: { location: 'top' },
  },
})
