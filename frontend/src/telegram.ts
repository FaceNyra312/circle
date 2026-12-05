export const tg = window.Telegram?.WebApp

export function bootTelegram() {
  tg?.ready()
  tg?.expand()
  tg?.setHeaderColor?.('#0a0c14')
  tg?.setBackgroundColor?.('#0a0c14')
}

export function startParam() {
  return tg?.initDataUnsafe?.start_param || new URLSearchParams(location.search).get('startapp') || ''
}

export function haptic() {
  tg?.HapticFeedback?.impactOccurred('light')
}
