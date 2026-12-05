const KEY = 'circle_init'

export type Player = {
  id: string
  name: string
  photo?: string | null
  weight: number
  share: number
  subscribed: boolean
  odds_mult: number
  refs: number
  banned?: boolean
  me: boolean
  color: string
}

export type Channel = { chat: string; url: string; title: string }

export type Raffle = {
  id: number
  title: string
  status: 'draft' | 'live' | 'spinning' | 'done'
  channels: Channel[]
  nft: { name: string; image: string; collection: string; number: number }
  nft_url?: string
  seed_hash: string
  seed: string | null
  winner: { id: string; name: string; photo?: string | null } | null
  spin_at: string | null
  ends_at: string | null
  closed: boolean
  spin_ms: number
  players: Player[]
  total_weight: number
  me: {
    joined: boolean
    subscribed: boolean
    weight: number
    share: number
    odds_mult: number
    refs_counted: number
    refs_pending: number
    refs_rejected: number
    invite: string
  }
}

export type Me = {
  id: number
  name: string
  username?: string | null
  photo?: string | null
  admin: boolean
  owner: boolean
  gate_ok: boolean
  bot_username: string
}

export type TrafficRow = {
  user_id: number
  name: string
  username?: string | null
  banned: boolean
  subscribed: boolean
  odds_mult: number
  weight: number
  share: number
  refs: number
  counted: number
}

function initData() {
  return sessionStorage.getItem(KEY) || ''
}

export function setInitData(v: string) {
  sessionStorage.setItem(KEY, v)
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  headers.set('Authorization', `tma ${initData()}`)
  if (init?.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const res = await fetch(path, { ...init, headers })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail = (data as { detail?: string }).detail
    if (res.status === 401) throw new Error('Откройте розыгрыш в Telegram')
    throw new Error(typeof detail === 'string' ? detail : 'Ошибка запроса')
  }
  return data as T
}

export async function ensureAuth() {
  const tgInit = window.Telegram?.WebApp?.initData || ''
  if (tgInit && tgInit.includes('hash=')) {
    setInitData(tgInit)
    return
  }
  const start = new URLSearchParams(location.search).get('startapp')
  const res = await fetch('/api/auth/demo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ face: 'admin', start_param: start }),
  })
  const data = (await res.json()) as { init_data?: string; detail?: string }
  if (!res.ok || !data.init_data) throw new Error(res.status === 404 ? 'Откройте розыгрыш в Telegram' : data.detail || 'Нет initData')
  setInitData(data.init_data)
}

export const api = {
  me: () => req<Me>('/api/me'),
  raffles: () =>
    req<{ items: { id: number; title: string; status: string; nft_name: string; nft_image: string; players: number }[] }>(
      '/api/raffles',
    ),
  raffle: (id: number) => req<Raffle>(`/api/raffles/${id}`),
  join: (id: number) => req<Raffle>(`/api/raffles/${id}/join`, { method: 'POST' }),
  checkSub: (id: number) => req<Raffle>(`/api/raffles/${id}/check-sub`, { method: 'POST' }),
  prizes: () => req<{ items: { id: number; name: string; image: string; collection: string; number: number }[] }>('/api/prizes'),
  traffic: (id: number) => req<{ items: TrafficRow[]; raffle: Raffle }>(`/api/admin/raffles/${id}/traffic`),
  preview: (url: string) =>
    req<{ name: string; image: string; number: number }>('/api/admin/nft/preview', {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),
  create: (body: Record<string, unknown>) => req<Raffle>('/api/admin/raffles', { method: 'POST', body: JSON.stringify(body) }),
  live: (id: number) => req<Raffle>(`/api/admin/raffles/${id}/live`, { method: 'POST' }),
  ends: (id: number, ends_at: string | null) =>
    req<Raffle>(`/api/admin/raffles/${id}/ends`, { method: 'PATCH', body: JSON.stringify({ ends_at }) }),
  spin: (id: number) => req<Raffle>(`/api/admin/raffles/${id}/spin`, { method: 'POST' }),
  odds: (raffleId: number, userId: number, odds_mult: number) =>
    req(`/api/admin/raffles/${raffleId}/entries/${userId}`, { method: 'PATCH', body: JSON.stringify({ odds_mult }) }),
  refs: (raffleId: number, userId: number, bonus_refs: number) =>
    req(`/api/admin/raffles/${raffleId}/entries/${userId}/refs`, { method: 'PATCH', body: JSON.stringify({ bonus_refs }) }),
  ban: (userId: number, banned: boolean) =>
    req(`/api/admin/users/${userId}/ban`, { method: 'POST', body: JSON.stringify({ banned }) }),
  staff: () => req<{ owner: number; items: { user_id: number; owner: boolean }[] }>('/api/admin/staff'),
  addStaff: (user_id: number) => req('/api/admin/staff', { method: 'POST', body: JSON.stringify({ user_id }) }),
  dropStaff: (userId: number) => req(`/api/admin/staff/${userId}`, { method: 'DELETE' }),
  broadcast: (text: string) =>
    req<{ sent: number; failed: number; total: number }>('/api/admin/broadcast', {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
}
