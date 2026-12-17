import type { Chips } from '../../types'
import { C, font, hline, useCanvas } from './canvas'

/** 筹码分布：横向柱，低于现价为获利盘（红），高于现价为套牢盘（蓝） */
export function ChipsChart({ chips }: { chips: Chips }) {
  const { ref } = useCanvas((ctx, w, h) => {
    const bins = chips.bins.filter((b) => b.pct > 0)
    if (!bins.length) return
    const prices = bins.map((b) => b.price)
    let hi = Math.max(...prices, chips.price), lo = Math.min(...prices, chips.price)
    const pad = (hi - lo) * 0.04 || hi * 0.01
    hi += pad; lo -= pad
    const L = 50, R = 4, T = 4, B = 4
    const y = (p: number) => T + ((hi - p) / (hi - lo || 1)) * (h - T - B)
    const pmax = Math.max(...bins.map((b) => b.pct))
    const step = bins.length > 1 ? Math.abs(y(bins[0].price) - y(bins[1].price)) : 3
    const bh = Math.max(1, Math.min(4, step - 0.5))
    for (const b of bins) {
      const len = (b.pct / pmax) * (w - L - R)
      ctx.fillStyle = b.price <= chips.price ? C.up : '#3C78D8'
      ctx.globalAlpha = 0.85
      ctx.fillRect(L, Math.round(y(b.price) - bh / 2), Math.max(1, len), bh)
    }
    ctx.globalAlpha = 1
    hline(ctx, L, w - R, y(chips.price), C.line)
    hline(ctx, L, w - R, y(chips.avg_cost), C.avg, [3, 2])
    ctx.font = font(11)
    ctx.textAlign = 'right'
    ctx.textBaseline = 'middle'
    for (let g = 0; g <= 4; g++) {
      const p = hi - (g / 4) * (hi - lo)
      ctx.fillStyle = C.axis
      ctx.fillText(p.toFixed(2), L - 4, Math.min(h - 6, Math.max(6, y(p))))
    }
  }, [chips])
  return <canvas ref={ref} />
}
