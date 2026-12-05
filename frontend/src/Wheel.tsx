import { useEffect, useRef } from 'react'
import type { Slice } from './slices'

const PLACEHOLDER = ['rgba(255, 255, 255, 0.08)', 'rgba(255, 255, 255, 0.16)'] as const

type Props = {
  slices: Slice[]
  rotation: number
  spinning: boolean
  spinMs: number
  winnerId: string | null
}

export default function Wheel({ slices, rotation, spinning, spinMs, winnerId }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)

  const paint = () => {
    const el = wrap.current
    const c = canvas.current
    if (!el || !c) return
    const ctx = c.getContext('2d')
    if (!ctx) return
    const css = el.clientWidth
    if (css < 8) return
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    const z = Math.round(css * dpr)
    if (c.width !== z || c.height !== z) {
      c.width = z
      c.height = z
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, z, z)

    const cx = z / 2
    const cy = z / 2
    const outer = z / 2 - 2 * dpr
    const hole = Math.round(css * 0.29 * dpr)

    const sectors =
      slices.length > 0
        ? slices.map((s) => ({
            startA: (s.start * Math.PI) / 180,
            endA: ((s.start + s.sweep) * Math.PI) / 180,
            mid: (s.mid * Math.PI) / 180,
            color: s.color,
            name: s.name,
            me: s.me,
            id: s.id,
            share: s.share,
            placeholder: false,
          }))
        : Array.from({ length: 8 }, (_, i) => {
            const sweep = (Math.PI * 2) / 8
            const startA = -Math.PI / 2 + i * sweep
            return {
              startA,
              endA: startA + sweep,
              mid: startA + sweep / 2,
              color: PLACEHOLDER[i % 2],
              name: '',
              me: false,
              id: `ph-${i}`,
              share: 1 / 8,
              placeholder: true,
            }
          })

    for (const s of sectors) {
      ctx.beginPath()
      ctx.moveTo(cx, cy)
      ctx.arc(cx, cy, outer, s.startA, s.endA)
      ctx.closePath()
      ctx.fillStyle = s.color
      ctx.fill()
    }

    ctx.beginPath()
    ctx.arc(cx, cy, outer, 0, Math.PI * 2)
    ctx.strokeStyle = 'rgba(0,0,0,0.3)'
    ctx.lineWidth = 2 * dpr
    ctx.stroke()

    ctx.globalCompositeOperation = 'destination-out'
    ctx.beginPath()
    ctx.arc(cx, cy, hole, 0, Math.PI * 2)
    ctx.fill()
    ctx.globalCompositeOperation = 'source-over'

    ctx.beginPath()
    ctx.arc(cx, cy, hole + 1 * dpr, 0, Math.PI * 2)
    ctx.strokeStyle = 'rgba(255,255,255,0.08)'
    ctx.lineWidth = 2 * dpr
    ctx.stroke()

    const rim = outer - 36 * dpr
    for (const s of sectors) {
      if (s.placeholder || s.share < 0.05) continue
      const x = cx + Math.cos(s.mid) * rim
      const y = cy + Math.sin(s.mid) * rim
      ctx.fillStyle = '#fff'
      ctx.font = `700 ${Math.round(12 * dpr)}px "Avenir Next", "Segoe UI", sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(`${+(s.share * 100).toFixed(1)}%`, x, y)
      if (winnerId && s.id === winnerId) {
        ctx.beginPath()
        ctx.arc(cx + Math.cos(s.mid) * (outer - 8 * dpr), cy + Math.sin(s.mid) * (outer - 8 * dpr), 5 * dpr, 0, Math.PI * 2)
        ctx.fillStyle = '#7dffa2'
        ctx.fill()
      }
    }
  }

  useEffect(() => {
    paint()
  }, [slices, winnerId])

  useEffect(() => {
    const el = wrap.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => paint())
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  return (
    <div ref={wrap} className={`wheel${slices.length === 0 ? ' is-idle' : ''}`}>
      <canvas
        ref={canvas}
        className={spinning ? 'is-spin' : ''}
        style={{
          transform: `rotate(${rotation}deg)`,
          transitionDuration: spinning ? `${spinMs}ms` : '0ms',
        }}
      />
    </div>
  )
}
