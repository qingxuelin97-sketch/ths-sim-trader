import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { fmt } from '../../api'
import type { MinuteDay, MinutePoint } from '../../types'
import { C, colorOf, font, hline, minuteClock, relPos, tag, useCanvas, vline } from './canvas'

interface Props {
  days: MinuteDay[]               // one day = 分时, several = 五日
  hi?: number | null              // today's high / low (keeps the scale stable)
  lo?: number | null
  height: number
  compact?: boolean               // small chart on the trade page
  overlay?: ReactNode             // centred message (集合竞价 / 停牌 …)
  legendRight?: ReactNode
}

interface Hit { d: number; p: MinutePoint; base: number }

const AX = 16

export function IntradayChart({ days, hi, lo, height, compact, overlay, legendRight }: Props) {
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null)
  const touchTimer = useRef(0)
  const N = Math.max(1, days.length)
  const SLOTS = N * 241
  const base = days[0]?.prev_close ?? 0
  const today = days[days.length - 1]

  // scale
  const scale = useMemo(() => {
    let mx = -Infinity, mn = Infinity
    for (const d of days) for (const p of d.points) {
      mx = Math.max(mx, p.price, p.avg); mn = Math.min(mn, p.price, p.avg)
    }
    if (N === 1) {
      if (hi) mx = Math.max(mx, hi)
      if (lo) mn = Math.min(mn, lo)
      let dev = Math.max(base * 0.003, Number.isFinite(mx) ? Math.abs(mx - base) : 0, Number.isFinite(mn) ? Math.abs(base - mn) : 0)
      if (!(dev > 0)) dev = Math.max(0.01, base * 0.01)
      return { top: base + dev, bot: base - dev }
    }
    if (!Number.isFinite(mx)) { mx = base * 1.01; mn = base * 0.99 }
    const pad = Math.max((mx - mn) * 0.08, base * 0.002)
    return { top: mx + pad, bot: mn - pad }
  }, [days, hi, lo, base, N])

  const geom = (w: number, h: number) => {
    const T = 1
    const volH = Math.round((h - AX) * (compact ? 0.22 : 0.27))
    const ph = h - AX - volH - T - 1
    const vy0 = T + ph + AX
    const cw = w - 1
    const x = (d: number, i: number) => 0.5 + ((d * 241 + i) / Math.max(1, SLOTS - 1)) * (cw - 1)
    const y = (v: number) => T + 4 + ((scale.top - v) / (scale.top - scale.bot || 1)) * (ph - 8)
    return { T, ph, vy0, volH, cw, x, y }
  }

  const hitAt = (w: number, h: number, px: number): Hit | null => {
    const g = geom(w, h)
    const slot = Math.max(0, Math.min(SLOTS - 1, Math.round(((px - 0.5) / Math.max(1, g.cw - 1)) * (SLOTS - 1))))
    const d = Math.min(N - 1, Math.floor(slot / 241))
    const i = slot - d * 241
    const pts = days[d]?.points ?? []
    if (!pts.length) return null
    let p = pts[0]
    for (const q of pts) { if (q.i <= i) p = q; else break }
    return { d, p, base: N === 1 ? base : days[d].prev_close }
  }

  const { ref, size } = useCanvas((ctx, w, h) => {
    const g = geom(w, h)
    const { T, ph, vy0, volH, cw, x, y } = g
    // grid
    for (let k = 0; k <= 4; k++) {
      const yy = T + (k / 4) * ph
      if (k === 2 && N === 1) hline(ctx, 0, w, yy, C.gridMid, [3, 3])
      else hline(ctx, 0, w, k === 4 ? yy - 1 : yy, C.grid)
    }
    if (N > 1 && base >= scale.bot && base <= scale.top) hline(ctx, 0, w, y(base), C.gridMid, [3, 3])
    hline(ctx, 0, w, vy0, C.grid)
    hline(ctx, 0, w, vy0 + volH - 1, C.grid)
    if (N === 1) {
      for (const i of [60, 120, 180]) {
        vline(ctx, x(0, i), T, T + ph, C.grid)
        vline(ctx, x(0, i), vy0, vy0 + volH, C.grid)
      }
    } else {
      for (let d = 1; d < N; d++) {
        const xx = (x(d - 1, 240) + x(d, 0)) / 2
        vline(ctx, xx, T, T + ph, '#e6e6e6')
        vline(ctx, xx, vy0, vy0 + volH, '#e6e6e6')
      }
    }
    vline(ctx, 0, T, T + ph, C.grid)
    vline(ctx, w - 1, T, T + ph, C.grid)

    // volume
    let vmax = 1
    for (const d of days) for (const p of d.points) vmax = Math.max(vmax, p.vol)
    const bw = Math.max(1, Math.min(4, cw / SLOTS - 0.6))
    days.forEach((day, d) => {
      let prev = day.prev_close
      for (const p of day.points) {
        const hh = Math.max(p.vol > 0 ? 1 : 0, (p.vol / vmax) * (volH - 3))
        ctx.fillStyle = colorOf(p.price, prev)
        ctx.fillRect(Math.round(x(d, p.i) - bw / 2), vy0 + volH - 1 - hh, bw, hh)
        prev = p.price
      }
    })

    // price + average lines
    days.forEach((day, d) => {
      const pts = day.points
      if (!pts.length) return
      const grad = ctx.createLinearGradient(0, T, 0, T + ph)
      grad.addColorStop(0, C.fillTop)
      grad.addColorStop(1, C.fillBot)
      ctx.beginPath()
      pts.forEach((p, k) => (k ? ctx.lineTo(x(d, p.i), y(p.price)) : ctx.moveTo(x(d, p.i), y(p.price))))
      ctx.lineTo(x(d, pts[pts.length - 1].i), T + ph)
      ctx.lineTo(x(d, pts[0].i), T + ph)
      ctx.closePath()
      ctx.fillStyle = grad
      ctx.fill()
      ctx.lineJoin = 'round'
      ctx.strokeStyle = C.avg
      ctx.lineWidth = 1
      ctx.beginPath()
      pts.forEach((p, k) => (k ? ctx.lineTo(x(d, p.i), y(p.avg)) : ctx.moveTo(x(d, p.i), y(p.avg))))
      ctx.stroke()
      ctx.strokeStyle = C.line
      ctx.lineWidth = 1.3
      ctx.beginPath()
      pts.forEach((p, k) => (k ? ctx.lineTo(x(d, p.i), y(p.price)) : ctx.moveTo(x(d, p.i), y(p.price))))
      ctx.stroke()
    })
    // live dot
    const lastDay = days[N - 1]
    const lp = lastDay?.points[lastDay.points.length - 1]
    if (lp && !hover) {
      ctx.fillStyle = C.line
      ctx.beginPath()
      ctx.arc(x(N - 1, lp.i), y(lp.price), 2.4, 0, Math.PI * 2)
      ctx.fill()
    }

    // labels
    ctx.font = font(compact ? 10 : 11)
    ctx.textBaseline = 'alphabetic'
    const lab = (text: string, xx: number, yy: number, align: CanvasTextAlign, color: string) => {
      ctx.textAlign = align
      ctx.lineWidth = 3
      ctx.strokeStyle = 'rgba(255,255,255,0.85)'
      ctx.strokeText(text, xx, yy)
      ctx.fillStyle = color
      ctx.fillText(text, xx, yy)
    }
    const pctOf = (v: number) => (base ? ((v - base) / base) * 100 : 0)
    lab(scale.top.toFixed(2), 3, T + 12, 'left', colorOf(scale.top, base))
    lab(scale.bot.toFixed(2), 3, T + ph - 4, 'left', colorOf(scale.bot, base))
    lab(fmt.pct(pctOf(scale.top)).replace('+', ''), w - 3, T + 12, 'right', colorOf(scale.top, base))
    lab(fmt.pct(pctOf(scale.bot)), w - 3, T + ph - 4, 'right', colorOf(scale.bot, base))
    if (N === 1 && !compact) lab(base.toFixed(2), 3, T + ph / 2 - 3, 'left', C.axis)
    ctx.fillStyle = C.axis
    ctx.textBaseline = 'middle'
    const ty = T + ph + AX / 2 + 0.5
    if (N === 1) {
      ctx.textAlign = 'left'; ctx.fillText('09:30', 2, ty)
      if (!compact) { ctx.textAlign = 'center'; ctx.fillText('11:30/13:00', x(0, 120), ty) }
      ctx.textAlign = 'right'; ctx.fillText('15:00', w - 2, ty)
    } else {
      ctx.textAlign = 'center'
      days.forEach((d, k) => ctx.fillText(d.date.slice(5), x(k, 120), ty))
    }
    if (!compact) {
      ctx.textBaseline = 'top'
      lab(fmt.big(vmax, 1), 3, vy0 + 2, 'left', C.axis)
    }

    // crosshair
    if (hover) {
      const hit = hitAt(w, h, hover.x)
      if (hit) {
        const xx = x(hit.d, hit.p.i), yy = y(hit.p.price)
        vline(ctx, xx, T, T + ph, C.cross)
        vline(ctx, xx, vy0, vy0 + volH, C.cross)
        hline(ctx, 0, w, yy, C.cross)
        ctx.fillStyle = '#fff'
        ctx.strokeStyle = C.line
        ctx.lineWidth = 1.5
        ctx.beginPath(); ctx.arc(xx, yy, 3, 0, Math.PI * 2); ctx.fill(); ctx.stroke()
        tag(ctx, hit.p.price.toFixed(2), 0, yy, 'left')
        tag(ctx, fmt.pct(pctOf(hit.p.price)), w, yy, 'right')
        tag(ctx, N === 1 ? minuteClock(hit.p.i) : `${days[hit.d].date.slice(5)} ${minuteClock(hit.p.i)}`, xx, T + ph + AX / 2, 'center')
      }
    }
  }, [days, scale, hover, compact])

  useEffect(() => () => clearTimeout(touchTimer.current), [])

  const hit = hover && size.w ? hitAt(size.w, size.h, hover.x) : null
  const lastP = today?.points[today.points.length - 1]
  const legend = (() => {
    if (compact) return null
    if (hit) {
      const b = hit.base
      return (
        <>
          <span className="lg-k">{N === 1 ? minuteClock(hit.p.i) : `${days[hit.d].date.slice(5)} ${minuteClock(hit.p.i)}`}</span>
          <span>价 <b className={clsOf(hit.p.price, b)}>{hit.p.price.toFixed(2)}</b></span>
          <span className={clsOf(hit.p.price, b)}>{fmt.pct(((hit.p.price - b) / b) * 100)}</span>
          <span className="avg">均 {hit.p.avg.toFixed(2)}</span>
          <span>量 {fmt.big(hit.p.vol, 1)}手</span>
        </>
      )
    }
    if (!lastP) return <span className="lg-k">{N === 1 ? '分时走势' : '五日分时'}</span>
    const b = today.prev_close
    return (
      <>
        <span className="avg">均价:{lastP.avg.toFixed(2)}</span>
        <span>最新:<b className={clsOf(lastP.price, b)}>{lastP.price.toFixed(2)}</b></span>
        <span className={clsOf(lastP.price, b)}>{fmt.chg(lastP.price - b)}</span>
        <span className={clsOf(lastP.price, b)}>{fmt.pct(((lastP.price - b) / b) * 100)}</span>
      </>
    )
  })()

  return (
    <div className={`ichart${compact ? ' compact' : ''}`} style={{ height }}>
      {!compact && <div className="chart-legend num">{legend}<span className="grow" />{!hit && legendRight}</div>}
      <div className="cv-wrap" style={{ height: compact ? height : height - 22 }}>
        <canvas ref={ref}
          onPointerMove={(e) => { if (e.pointerType === 'mouse' || e.buttons) setHover(relPos(e)) }}
          onPointerDown={(e) => { clearTimeout(touchTimer.current); setHover(relPos(e)) }}
          onPointerUp={(e) => { if (e.pointerType !== 'mouse') { clearTimeout(touchTimer.current); touchTimer.current = window.setTimeout(() => setHover(null), 1800) } }}
          onPointerLeave={(e) => { if (e.pointerType === 'mouse') setHover(null) }} />
        {overlay && <div className="chart-overlay">{overlay}</div>}
      </div>
    </div>
  )
}

const clsOf = (v: number, ref: number) => (v > ref + 1e-9 ? 'up' : v < ref - 1e-9 ? 'down' : 'flat')
