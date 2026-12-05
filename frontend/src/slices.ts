import type { Player } from './api'

export type Slice = Player & { start: number; sweep: number; mid: number }

export function buildSlices(players: Player[]): Slice[] {
  const live = players.filter((p) => p.weight > 0)
  const total = live.reduce((s, p) => s + p.weight, 0)
  if (!total) return []
  let a = -90
  return live.map((p) => {
    const share = p.weight / total
    const sweep = share * 360
    const start = a
    const mid = start + sweep / 2
    a += sweep
    return { ...p, share, start, sweep, mid }
  })
}

export function settleRotation(midDeg: number, spins = 7) {
  const target = ((-(midDeg + 90) % 360) + 360) % 360
  return spins * 360 + target
}
