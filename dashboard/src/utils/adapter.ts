import wecomLogo from '@/assets/images/platform_logos/wecom.png'
import telegramLogo from '@/assets/images/platform_logos/telegram.svg'

const adapterLogos: Record<string, string> = {
  wecom: wecomLogo,
  wecom_ai_bot: wecomLogo,
  telegram: telegramLogo,
}

const adapterFallbackIcons: Record<string, string> = {
  mock: 'mdi-flask-outline',
  webchat: 'mdi-web',
}

export function adapterLogo(type?: string): string | undefined {
  return adapterLogos[String(type || '')]
}

export function adapterFallbackIcon(type?: string): string {
  return adapterFallbackIcons[String(type || '')] || 'mdi-robot-outline'
}
