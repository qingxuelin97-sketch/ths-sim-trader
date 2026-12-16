import { useEffect, useRef, useState } from 'react'
import type { Bar, Minute } from '../types'

const C = {
  bg: '#000000', grid: '#5a1212', gridStrong: '#8a1a1a', up: '#ff3b3b', down: '#00e600', flat: '#e6e6e6',
  price: '#ffffff', avg: '#ffff00', label: '#b4b4b4', cross: '#cfcfcf',
  ma: ['#ffffff', '#ffff00', '#ff3bff', '#00e600'],
}

function useCanvas(draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void, deps: unknown[]) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = ref.current?.parentElement
    if (!el) return
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    setSize({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [])
  useEffect(() => {
    const cv = ref.current
    if (!cv || size.w === 0) return
    const dpr = window.devicePixelRatio || 1
    cv.width = Math.round(size.w * dpr)
    cv.height = Math.round(size.h * dpr)
    const ctx = cv.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    ctx.fillStyle = C.bg
    ctx.fillRect(0, 0, size.w, size.h)
    draw(ctx, size.w, size.h)
  }, [size, ...deps])
  return ref
}

function dashed(ctx: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number, color: string, dash = [2, 3]) {
  ctx.save()
  ctx.strokeStyle = color
  ctx.setLineDash(dash)
  ctx.beginPath()
  ctx.moveTo(Math.round(x1) + 0.5, Math.round(y1) + 0.5)
  ctx.lineTo(Math.round(x2) + 0.5, Math.round(y2) + 0.5)
  ctx.stroke()
  ctx.restore()
}

const TIME_LABELS: [number, string][] = [[0, '09:30'], [60, '10:30'], [120, '11:30/13:00'], [180, '14:00'], [240, '15:00']]

function minuteToClock(i: number): string {
  if (i <= 0) return '09:30'
  let m = i <= 120 ? 9 * 60 + 30 + i : 13 * 60 + (i - 120)
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

/** 分时走势：白色价格线、黄色均价线、昨收居中对称坐标、红绿量柱 */
export function IntradayChart({ data, auction }: { data: Minute | null; auction?: string | null }) {
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null)
  const L = 58, Rr = 58, T = 6, B = 18
  const ref = useCanvas((ctx, w, h) => {
    if (!data) return
    const pc = data.prev_close
    const pts = data.points
    const cw = w - L - Rr
    const ph = Math.floor((h - T - B) * 0.70)
    const vh = (h - T - B) - ph - 14
    const vy0 = T + ph + 14
    let dev = pc * 0.01
    for (const p of pts) dev = Math.max(dev, Math.abs(p.price - pc), Math.abs(p.avg - pc))
    dev *= 1.08
    const y = (v: number) => T + ph / 2 - ((v - pc) / dev) * (ph / 2)
    const x = (i: number) => L + (i / 240) * cw
    ctx.font = '12px Arial'
    // grid
    for (let k = -3; k <= 3; k++) {
      const yy = T + ph / 2 - (k / 3) * (ph / 2)
      if (k === 0) dashed(ctx, L, yy, L + cw, yy, C.gridStrong, [])
      else dashed(ctx, L, yy, L + cw, yy, C.grid)
      const v = pc + (k / 3) * dev
      ctx.fillStyle = k > 0 ? C.up : k < 0 ? C.down : C.flat
      ctx.textAlign = 'right'
      ctx.fillText(v.toFixed(2), L - 4, yy + 4)
      ctx.textAlign = 'left'
      ctx.fillText(`${(((v - pc) / pc) * 100).toFixed(2)}%`, L + cw + 4, yy + 4)
    }
    for (const [i, lab] of TIME_LABELS) {
      const xx = x(i)
      dashed(ctx, xx, T, xx, T + ph, i === 120 ? C.gridStrong : C.grid, i === 120 || i === 0 || i === 240 ? [] : [2, 3])
      dashed(ctx, xx, vy0, xx, vy0 + vh, i === 120 ? C.gridStrong : C.grid, i === 120 || i === 0 || i === 240 ? [] : [2, 3])
      ctx.fillStyle = C.label
      ctx.textAlign = i === 0 ? 'left' : i === 240 ? 'right' : 'center'
      ctx.fillText(lab, xx, h - 4)
    }
    ctx.strokeStyle = C.gridStrong
    ctx.strokeRect(L + 0.5, T + 0.5, cw, ph)
    ctx.strokeRect(L + 0.5, vy0 + 0.5, cw, vh)
    // volume
    let vmax = 1
    for (const p of pts) vmax = Math.max(vmax, p.vol)
    const bw = Math.max(1, cw / 241 - 0.6)
    let prev = pc
    for (const p of pts) {
      const hh = (p.vol / vmax) * (vh - 2)
      ctx.fillStyle = p.price >= prev ? C.up : C.down
      ctx.fillRect(x(p.i) - bw / 2, vy0 + vh - hh, bw, hh)
      prev = p.price
    }
    ctx.fillStyle = C.label
    ctx.textAlign = 'right'
    ctx.fillText(`${Math.round(vmax)}`, L - 4, vy0 + 10)
    // lines
    const line = (key: 'price' | 'avg', color: string) => {
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      pts.forEach((p, k) => (k === 0 ? ctx.moveTo(x(p.i), y(p[key])) : ctx.lineTo(x(p.i), y(p[key]))))
      ctx.stroke()
    }
    if (pts.length) {
      line('avg', C.avg)
      line('price', C.price)
    }
    if (auction) {
      ctx.fillStyle = '#ffb000'
      ctx.textAlign = 'center'
      ctx.fillText(auction, L + cw / 2, T + 16)
    }
    // crosshair
    if (hover && pts.length) {
      const i = Math.max(0, Math.min(240, Math.round(((hover.x - L) / cw) * 240)))
      let p = pts[0]
      for (const q of pts) if (q.i <= i) p = q
      const xx = x(p.i)
      dashed(ctx, xx, T, xx, vy0 + vh, C.cross, [])
      if (hover.y > T && hover.y < T + ph) dashed(ctx, L, hover.y, L + cw, hover.y, C.cross, [])
      const v = pc + ((T + ph / 2 - hover.y) / (ph / 2)) * dev
      ctx.fillStyle = '#1a1a4a'
      if (hover.y > T && hover.y < T + ph) {
        ctx.fillRect(0, hover.y - 8, L - 1, 16)
        ctx.fillStyle = '#fff'
        ctx.textAlign = 'right'
        ctx.fillText(v.toFixed(2), L - 4, hover.y + 4)
      }
      const bx = hover.x < w / 2 ? L + cw - 128 : L + 4
      ctx.fillStyle = 'rgba(10,10,40,0.92)'
      ctx.fillRect(bx, T + 4, 124, 92)
      ctx.strokeStyle = '#446'
      ctx.strokeRect(bx + 0.5, T + 4.5, 124, 92)
      const lines: [string, string, string][] = [
        ['时间', minuteToClock(p.i), '#fff'],
        ['价格', p.price.toFixed(2), p.price > pc ? C.up : p.price < pc ? C.down : C.flat],
        ['涨幅', `${(((p.price - pc) / pc) * 100).toFixed(2)}%`, p.price > pc ? C.up : p.price < pc ? C.down : C.flat],
        ['均价', p.avg.toFixed(2), C.avg],
        ['成交量', `${p.vol}手`, C.avg],
      ]
      lines.forEach(([k, val, col], n) => {
        ctx.fillStyle = C.label
        ctx.textAlign = 'left'
        ctx.fillText(k, bx + 6, T + 20 + n * 17)
        ctx.fillStyle = col
        ctx.textAlign = 'right'
        ctx.fillText(val, bx + 118, T + 20 + n * 17)
      })
    }
  }, [data, hover, auction])
  return (
    <canvas ref={ref}
      onMouseMove={(e) => { const r = (e.target as HTMLCanvasElement).getBoundingClientRect(); setHover({ x: e.clientX - r.left, y: e.clientY - r.top }) }}
      onMouseLeave={() => setHover(null)} />
  )
}

function sma(vals: number[], n: number): (number | null)[] {
  const out: (number | null)[] = []
  let s = 0
  for (let i = 0; i < vals.length; i++) {
    s += vals[i]
    if (i >= n) s -= vals[i - n]
    out.push(i >= n - 1 ? s / n : null)
  }
  return out
}

/** 日K线：红色空心阳线、绿色实心阴线、MA5/10/20/60、成交量 */
export function KlineChart({ bars }: { bars: Bar[] }) {
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null)
  const L = 6, Rr = 62, T = 20, B = 18
  const ref = useCanvas((ctx, w, h) => {
    if (!bars.length) return
    const cw = w - L - Rr
    const step = 9
    const n = Math.max(10, Math.floor(cw / step))
    const closes = bars.map((b) => b.close)
    const mas = [5, 10, 20, 60].map((k) => sma(closes, k))
    const vmas = [5, 10].map((k) => sma(bars.map((b) => b.volume), k))
    const start = Math.max(0, bars.length - n)
    const vis = bars.slice(start)
    const ph = Math.floor((h - T - B) * 0.72)
    const vy0 = T + ph + 16
    const vh = h - B - vy0
    let hi = -Infinity, lo = Infinity, vmax = 1
    vis.forEach((b, k) => {
      hi = Math.max(hi, b.high); lo = Math.min(lo, b.low); vmax = Math.max(vmax, b.volume)
      for (const m of mas) { const v = m[start + k]; if (v !== null) { hi = Math.max(hi, v); lo = Math.min(lo, v) } }
    })
    const pad = (hi - lo) * 0.06 || hi * 0.01
    hi += pad; lo -= pad
    const y = (v: number) => T + ((hi - v) / (hi - lo)) * ph
    const xc = (k: number) => L + k * step + step / 2
    ctx.font = '12px Arial'
    for (let g = 0; g <= 4; g++) {
      const yy = T + (g / 4) * ph
      dashed(ctx, L, yy, L + cw, yy, C.grid)
      ctx.fillStyle = C.label
      ctx.textAlign = 'left'
      ctx.fillText((hi - (g / 4) * (hi - lo)).toFixed(2), L + cw + 4, yy + 4)
    }
    ctx.strokeStyle = C.gridStrong
    ctx.strokeRect(L + 0.5, T + 0.5, cw, ph)
    ctx.strokeRect(L + 0.5, vy0 + 0.5, cw, vh)
    let simStart = -1
    vis.forEach((b, k) => {
      if (b.sim && simStart < 0) simStart = k
      const up = b.close >= b.open
      const col = b.close > b.open ? C.up : b.close < b.open ? C.down : C.flat
      const x = xc(k)
      ctx.strokeStyle = col
      ctx.fillStyle = col
      ctx.beginPath()
      ctx.moveTo(Math.round(x) + 0.5, y(b.high))
      ctx.lineTo(Math.round(x) + 0.5, y(Math.max(b.open, b.close)))
      ctx.moveTo(Math.round(x) + 0.5, y(Math.min(b.open, b.close)))
      ctx.lineTo(Math.round(x) + 0.5, y(b.low))
      ctx.stroke()
      const top = y(Math.max(b.open, b.close)), bot = y(Math.min(b.open, b.close))
      const bw = step - 2
      if (up) ctx.strokeRect(Math.round(x - bw / 2) + 0.5, Math.round(top) + 0.5, bw - 1, Math.max(1, bot - top))
      else ctx.fillRect(Math.round(x - bw / 2), Math.round(top), bw, Math.max(1, bot - top))
      const vhh = (b.volume / vmax) * (vh - 2)
      if (up) ctx.strokeRect(Math.round(x - bw / 2) + 0.5, vy0 + vh - vhh + 0.5, bw - 1, vhh)
      else ctx.fillRect(Math.round(x - bw / 2), vy0 + vh - vhh, bw, vhh)
    })
    mas.forEach((m, mi) => {
      ctx.strokeStyle = C.ma[mi]
      ctx.beginPath()
      let started = false
      vis.forEach((_, k) => {
        const v = m[start + k]
        if (v === null) return
        if (!started) { ctx.moveTo(xc(k), y(v)); started = true } else ctx.lineTo(xc(k), y(v))
      })
      ctx.stroke()
    })
    vmas.forEach((m, mi) => {
      ctx.strokeStyle = C.ma[mi]
      ctx.beginPath()
      let started = false
      vis.forEach((_, k) => {
        const v = m[start + k]
        if (v === null) return
        const yy = vy0 + vh - (v / vmax) * (vh - 2)
        if (!started) { ctx.moveTo(xc(k), yy); started = true } else ctx.lineTo(xc(k), yy)
      })
      ctx.stroke()
    })
    if (simStart > 0) {
      const xx = L + simStart * step
      dashed(ctx, xx, T, xx, vy0 + vh, '#2f6dff', [4, 3])
      ctx.fillStyle = '#6d9bff'
      ctx.textAlign = 'left'
      ctx.fillText('← 真实行情 | 模拟 →', xx + 4, T + ph - 6)
    }
    // legend
    let hk = vis.length - 1
    if (hover) hk = Math.max(0, Math.min(vis.length - 1, Math.floor((hover.x - L) / step)))
    const gi = start + hk
    let lx = L + 4
    ctx.textAlign = 'left'
    ;[5, 10, 20, 60].forEach((k, mi) => {
      const v = mas[mi][gi]
      const s = `MA${k}:${v === null ? '--' : v.toFixed(2)}`
      ctx.fillStyle = C.ma[mi]
      ctx.fillText(s, lx, 14)
      lx += ctx.measureText(s).width + 12
    })
    ctx.fillStyle = C.label
    ctx.fillText(`VOL:${Math.round(vis[hk].volume / 100)}手`, L + 4, vy0 - 4)
    if (hover) {
      const b = vis[hk]
      const x = xc(hk)
      dashed(ctx, x, T, x, vy0 + vh, C.cross, [])
      if (hover.y > T && hover.y < T + ph) dashed(ctx, L, hover.y, L + cw, hover.y, C.cross, [])
      const bx = hover.x < w / 2 ? L + cw - 136 : L + 6
      ctx.fillStyle = 'rgba(10,10,40,0.92)'
      ctx.fillRect(bx, T + 6, 130, 126)
      const prev = gi > 0 ? bars[gi - 1].close : b.open
      const rows: [string, string, string][] = [
        ['日期', b.date + (b.sim ? ' 模' : ''), '#fff'],
        ['开盘', b.open.toFixed(2), b.open >= prev ? C.up : C.down],
        ['最高', b.high.toFixed(2), b.high >= prev ? C.up : C.down],
        ['最低', b.low.toFixed(2), b.low >= prev ? C.up : C.down],
        ['收盘', b.close.toFixed(2), b.close >= prev ? C.up : C.down],
        ['涨幅', `${(((b.close - prev) / prev) * 100).toFixed(2)}%`, b.close >= prev ? C.up : C.down],
        ['成交量', `${(b.volume / 1e6).toFixed(2)}万手`, C.avg],
      ]
      rows.forEach(([k, v, c], n2) => {
        ctx.fillStyle = C.label; ctx.textAlign = 'left'; ctx.fillText(k, bx + 6, T + 22 + n2 * 16)
        ctx.fillStyle = c; ctx.textAlign = 'right'; ctx.fillText(v, bx + 124, T + 22 + n2 * 16)
      })
    }
  }, [bars, hover])
  return (
    <canvas ref={ref}
      onMouseMove={(e) => { const r = (e.target as HTMLCanvasElement).getBoundingClientRect(); setHover({ x: e.clientX - r.left, y: e.clientY - r.top }) }}
      onMouseLeave={() => setHover(null)} />
  )
}
