/// <reference types="vite/client" />

interface TelegramWebApp {
  ready: () => void
  expand: () => void
  initData: string
  initDataUnsafe?: { start_param?: string; user?: { id?: number; first_name?: string; photo_url?: string } }
  setHeaderColor?: (color: string) => void
  setBackgroundColor?: (color: string) => void
  HapticFeedback?: { impactOccurred: (style: string) => void }
  openTelegramLink?: (url: string) => void
}

interface Window {
  Telegram?: { WebApp?: TelegramWebApp }
}
