import { useEffect, useMemo, useRef, useState } from 'react'
import { fmt } from '../../api'
import type { Bar } from '../../types'
import { C, font, hline, relPos, sma, tag, useCanvas, vline } from './canvas'

interface Props { bars: Bar[]; period: 'day' | 'week' | 'month'; height: number }

const MA_N = [5, 10, 20, 30]
const AX = 16

export function KlineChart({ bars, period, height }: Props) {
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null)
  const [count, setCount] = useState(0)          // visible bars (0 = auto)
  const [offset, setOffset] = useState(0)        // bars hidden on the right
  const drag = useRef<{ x0: number; off0: number; moved: boolean; touch: boolean } | null>(null)
  const touchTimer = useRef(0)

  const closes = useMemo(() => bars.map((b) => b.close), [bars])
  const mas = useMemo(() => MA_N.map((n) => sma(closes, n)), [closes])
  const vmas = useMemo(() => [5, 10].map((n) => sma(bars.map((b) => b.volume), n)), [bars])

  const view = (w: number) => {
    const cw = w - 1
    // default ≈8px per bar; with few bars (月K) keep candles at most ~14px wide, left aligned
    const auto = Math.max(20, Math.min(Math.floor(cw / 8), Math.max(bars.length, Math.floor(cw / 14))))
    const n = Math.max(10, count || auto)
    const off = Math.max(0, Math.min(offset, Math.max(0, bars.length - n)))
    const end = bars.length - off
    const start = Math.max(0, end - n)
    const step = cw / n
    return { cw, n, start, end, step }
  }

  const geom = (w: number, h: number) => {
    const T = 2
    const volH = Math.round((h - AX) * 0.25)
    const ph = h - AX - volH - T
    const vy0 = T + ph + AX
    return { T, ph, vy0, volH }
  }

  const { ref, size } = useCanvas((ctx, w, h) => {
    if (!bars.length) return
    const { cw, start, end, step } = view(w)
    const { T, ph, vy0, volH } = geom(w, h)
    const vis = bars.slice(start, end)
    let hi = -Infinity, lo = Infinity, vmax = 1, iHi = 0, iLo = 0
    vis.forEach((b, k) => {
      if (b.high > hi) { hi = b.high; iHi = k }
      if (b.low < lo) { lo = b.low; iLo = k }
      vmax = Math.max(vmax, b.volume)
      for (const m of mas) { const v = m[start + k]; if (v !== null) { hi = Math.max(hi, v); lo = Math.min(lo, v) } }
    })
    const rawHi = vis[iHi].high, rawLo = vis[iLo].low
    const pad = (hi - lo) * 0.07 || hi * 0.01
    const top = hi + pad, bot = lo - pad
    const y = (v: number) => T + ((top - v) / (top - bot)) * ph
    const xc = (k: number) => 0.5 + k * step + step / 2
    const bw = Math.max(1, Math.min(step * 0.72, step - 1))
    const vbase = vy0 + volH - 1
    const vtop = vy0 + 14
    const vy = (v: number) => vbase - (v / vmax) * (vbase - vtop)

    // grid
    ctx.font = font(11)
    for (let g = 0; g <= 4; g++) {
      const yy = T + (g / 4) * ph
      hline(ctx, 0, w, g === 4 ? yy - 1 : yy, C.grid)
    }
    for (let g = 1; g < 4; g++) vline(ctx, (g / 4) * cw, T, T + ph, C.grid)
    hline(ctx, 0, w, vy0, C.grid)
    hline(ctx, 0, w, vbase, C.grid)
    for (let g = 1; g < 4; g++) vline(ctx, (g / 4) * cw, vy0, vbase, C.grid)

    // real / simulated boundary
    const simK = vis.findIndex((b) => b.sim)
    if (simK > 0) {
      const xx = simK * step
      vline(ctx, xx, T, vbase, '#c9d6f2', [3, 3])
      ctx.fillStyle = '#8aa4d8'
      const nearRight = xx + 34 > w
      ctx.textAlign = nearRight ? 'right' : 'left'
      ctx.textBaseline = 'top'
      ctx.fillText('模拟', nearRight ? xx - 3 : xx + 3, T + 3)
    }

    // candles + volume
    vis.forEach((b, k) => {
      const prevClose = start + k > 0 ? bars[start + k - 1].close : b.open
      const col = b.close > b.open ? C.up : b.close < b.open ? C.down : b.close >= prevClose ? C.up : C.down
      const hollow = b.close > b.open
      const x = Math.round(xc(k)) + 0.5
      ctx.strokeStyle = col
      ctx.fillStyle = col
      ctx.lineWidth = 1
      const yTop = y(Math.max(b.open, b.close)), yBot = y(Math.min(b.open, b.close))
      ctx.beginPath()
      ctx.moveTo(x, Math.round(y(b.high)))
      ctx.lineTo(x, Math.round(hollow ? yTop : yTop))
      ctx.moveTo(x, Math.round(yBot))
      ctx.lineTo(x, Math.round(y(b.low)))
      ctx.stroke()
      const bx = Math.round(xc(k) - bw / 2)
      const bh = Math.max(1, Math.round(yBot - yTop))
      if (hollow && bw >= 3) ctx.strokeRect(bx + 0.5, Math.round(yTop) + 0.5, Math.round(bw) - 1, Math.max(1, bh - 1))
      else ctx.fillRect(bx, Math.round(yTop), Math.round(bw), bh)
      const vh = Math.max(1, vbase - vy(b.volume))
      if (hollow && bw >= 3) ctx.strokeRect(bx + 0.5, Math.round(vbase - vh) + 0.5, Math.round(bw) - 1, Math.max(1, Math.round(vh) - 1))
      else ctx.fillRect(bx, Math.round(vbase - vh), Math.round(bw), Math.round(vh))
    })

    // moving averages
    const drawLine = (vals: (number | null)[], color: string, yy: (v: number) => number) => {
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      let on = false
      for (let k = 0; k < vis.length; k++) {
        const v = vals[start + k]
        if (v === null) continue
        if (!on) { ctx.moveTo(xc(k), yy(v)); on = true } else ctx.lineTo(xc(k), yy(v))
      }
      ctx.stroke()
    }
    mas.forEach((m, i) => drawLine(m, C.ma[i], y))
    vmas.forEach((m, i) => drawLine(m, C.ma[i + 1], vy))

    // axis labels (inside, left)
    ctx.textAlign = 'left'
    for (let g = 0; g <= 4; g++) {
      const v = top - (g / 4) * (top - bot)
      const yy = T + (g / 4) * ph
      ctx.textBaseline = g === 0 ? 'top' : 'bottom'
      ctx.fillStyle = C.axis
      ctx.fillText(v.toFixed(2), 3, g === 0 ? yy + 2 : yy - 2)
    }
    // highest / lowest markers (drawn over the axis labels on a white plate)
    const marker = (k: number, v: number, yy: number) => {
      const x = xc(k)
      const right = x < w * 0.6
      const txt = v.toFixed(2)
      ctx.font = font(11)
      const tw = ctx.measureText(txt).width
      const tx = x + (right ? 16 : -16 - tw)
      ctx.fillStyle = 'rgba(255,255,255,0.9)'
      ctx.fillRect(tx - 2, yy - 7, tw + 4, 14)
      ctx.strokeStyle = '#666'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x + (right ? 2 : -2), Math.round(yy) + 0.5)
      ctx.lineTo(x + (right ? 14 : -14), Math.round(yy) + 0.5)
      ctx.stroke()
      ctx.fillStyle = '#444'
      ctx.textAlign = 'left'
      ctx.textBaseline = 'middle'
      ctx.fillText(txt, tx, yy)
    }
    marker(iHi, rawHi, Math.max(T + 8, y(rawHi)))
    marker(iLo, rawLo, Math.min(T + ph - 8, y(rawLo)))
    // dates
    ctx.textBaseline = 'middle'
    const ty = T + ph + AX / 2 + 0.5
    const marks = [0, Math.floor((vis.length - 1) / 2), vis.length - 1].filter((k, i, a) => a.indexOf(k) === i)
    let prevYear = ''
    marks.forEach((k, i) => {
      const d = vis[k].date
      const yr = d.slice(0, 4)
      const txt = period === 'day' ? (i === 0 || yr !== prevYear ? d : d.slice(5)) : d.slice(0, 7)
      prevYear = yr
      const tw = ctx.measureText(txt).width
      let x = xc(k), align: CanvasTextAlign = 'center'
      if (i === 0 || x - tw / 2 < 2) { x = Math.max(2, i === 0 ? 2 : x); align = 'left' }
      else if (x + tw / 2 > w - 2) { x = w - 2; align = 'right' }
      ctx.textAlign = align
      ctx.fillStyle = C.axis
      ctx.fillText(txt, x, ty)
    })
    // volume legend
    const hk = hover ? Math.max(0, Math.min(vis.length - 1, Math.floor(hover.x / step))) : vis.length - 1
    const hb = vis[hk]
    ctx.textAlign = 'left'
    ctx.textBaseline = 'top'
    let lx = 3
    const seg = (t: string, c: string) => { ctx.fillStyle = c; ctx.fillText(t, lx, vy0 + 2); lx += ctx.measureText(t).width + 8 }
    seg(`VOL:${fmt.big(hb.volume / 100, 2)}手`, C.text)
    const v5 = vmas[0][start + hk], v10 = vmas[1][start + hk]
    seg(`MA5:${v5 === null ? '--' : fmt.big(v5 / 100, 2)}`, C.ma[1])
    seg(`MA10:${v10 === null ? '--' : fmt.big(v10 / 100, 2)}`, C.ma[2])

    // crosshair
    if (hover) {
      const x = xc(hk)
      vline(ctx, x, T, T + ph, C.cross)
      vline(ctx, x, vy0, vbase, C.cross)
      if (hover.y > T && hover.y < T + ph) {
        hline(ctx, 0, w, hover.y, C.cross)
        tag(ctx, (top - ((hover.y - T) / ph) * (top - bot)).toFixed(2), 0, hover.y, 'left')
      }
      tag(ctx, period === 'day' ? hb.date : hb.date.slice(0, 7), x, ty, 'center')
    }
  }, [bars, mas, vmas, hover, count, offset, period])

  // wheel zoom (non-passive so the page does not scroll)
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const { n } = view(cv.clientWidth)
      const next = Math.round(e.deltaY > 0 ? n * 1.15 : n / 1.15)
      setCount(Math.max(20, Math.min(Math.max(20, Math.min(300, bars.length)), next)))
    }
    cv.addEventListener('wheel', onWheel, { passive: false })
    return () => cv.removeEventListener('wheel', onWheel)
  }, [bars.length, count, offset])
  useEffect(() => () => clearTimeout(touchTimer.current), [])

  // legend (MA values or the hovered bar)
  const legend = (() => {
    if (!bars.length || !size.w) return null
    const { start, end, step } = view(size.w)
    const vis = bars.slice(start, end)
    if (!vis.length) return null
    const k = hover ? Math.max(0, Math.min(vis.length - 1, Math.floor(hover.x / step))) : vis.length - 1
    const gi = start + k
    const b = bars[gi]
    if (hover) {
      const prev = gi > 0 ? bars[gi - 1].close : b.open
      const c = (v: number) => (v > prev ? 'up' : v < prev ? 'down' : 'flat')
      return (
        <>
          <span className="lg-k">{period === 'day' ? b.date.slice(2) : b.date.slice(0, 7)}</span>
          <span>开<b className={c(b.open)}>{b.open.toFixed(2)}</b></span>
          <span>高<b className={c(b.high)}>{b.high.toFixed(2)}</b></span>
          <span>低<b className={c(b.low)}>{b.low.toFixed(2)}</b></span>
          <span>收<b className={c(b.close)}>{b.close.toFixed(2)}</b></span>
          <span className={c(b.close)}>{fmt.pct(((b.close - prev) / prev) * 100)}</span>
        </>
      )
    }
    return (
      <>
        <span className="lg-k">均线</span>
        {MA_N.map((n, i) => {
          const v = mas[i][gi]
          return <span key={n} style={{ color: C.ma[i] }}>MA{n}:{v === null ? '--' : v.toFixed(2)}</span>
        })}
      </>
    )
  })()

  return (
    <div className="kchart" style={{ height }}>
      <div className="chart-legend num">{legend}</div>
      <div className="cv-wrap" style={{ height: height - 22 }}>
        <canvas ref={ref}
          onPointerDown={(e) => {
            ;(e.currentTarget as HTMLCanvasElement).setPointerCapture?.(e.pointerId)
            drag.current = { x0: e.clientX, off0: offset, moved: false, touch: e.pointerType !== 'mouse' }
            if (e.pointerType !== 'mouse') clearTimeout(touchTimer.current)
          }}
          onPointerMove={(e) => {
            const d = drag.current
            if (d && (e.buttons || d.touch)) {
              const dx = e.clientX - d.x0
              if (Math.abs(dx) > 4) d.moved = true
              if (d.moved && size.w) {
                const { step, n } = view(size.w)
                const next = Math.max(0, Math.min(Math.max(0, bars.length - n), d.off0 + Math.round(dx / step)))
                setOffset(next)
                if (d.touch) setHover(null)
              }
              if (!d.touch) setHover(relPos(e))
              return
            }
            if (e.pointerType === 'mouse') setHover(relPos(e))
          }}
          onPointerUp={(e) => {
            const d = drag.current
            drag.current = null
            if (d && d.touch && !d.moved) {
              setHover(relPos(e))
              touchTimer.current = window.setTimeout(() => setHover(null), 2000)
            }
          }}
          onPointerLeave={(e) => { if (e.pointerType === 'mouse') { setHover(null); drag.current = null } }} />
        {!bars.length && <div className="chart-overlay">加载中…</div>}
      </div>
    </div>
  )
}
