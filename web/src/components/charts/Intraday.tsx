import { useEffect, useMemo, useRef, useState } from 'react'
import type { MutableRefObject, ReactNode } from 'react'
import { fmt } from '../../api'
import type { MinuteDay, MinutePoint } from '../../types'
import { C, colorOf, font, hline, minuteClock, relPos, tag, useCanvas, vline } from './canvas'

interface Props {
  days: MinuteDay[]               // 1 天 = 分时，多天 = 五日
  hi?: number | null              // 今日最高 / 最低（保持坐标稳定）
  lo?: number | null
  title: ReactNode                // 「名称 代码」+ 分时走势
  overlay?: ReactNode             // 集合竞价 / 停牌提示
  keys?: MutableRefObject<((key: string) => boolean) | null>
  digits?: number
}

const LW = 64          // 左侧价格坐标
const RW = 60          // 右侧涨幅坐标
const AXH = 20         // 底部时间轴
const TOP = 4

interface Hit { d: number; k: number; p: MinutePoint; base: number }

const clsOf = (v: number, ref: number) => (v > ref + 1e-9 ? 'up' : v < ref - 1e-9 ? 'down' : 'flat')

export function IntradayChart({ days, hi, lo, title, overlay, keys, digits = 2 }: Props) {
  const [mouse, setMouse] = useState<{ x: number; y: number } | null>(null)
  const [kbd, setKbd] = useState<{ d: number; k: number } | null>(null)   // 键盘 ←/→ 光标（第 d 天第 k 个点）
  const N = Math.max(1, days.length)
  const SLOTS = N * 241
  const base = days[0]?.prev_close ?? 0
  const today = days[days.length - 1]

  const scale = useMemo(() => {
    let mx = -Infinity, mn = Infinity
    for (const d of days) for (const p of d.points) {
      mx = Math.max(mx, p.price, p.avg); mn = Math.min(mn, p.price, p.avg)
    }
    if (N === 1) {
      if (hi) mx = Math.max(mx, hi)
      if (lo) mn = Math.min(mn, lo)
    }
    let dev = Math.max(Number.isFinite(mx) ? Math.abs(mx - base) : 0, Number.isFinite(mn) ? Math.abs(base - mn) : 0)
    dev = Math.max(dev * 1.02, base * 0.0025, 0.01)
    return { top: base + dev, bot: base - dev }
  }, [days, hi, lo, base, N])

  const geom = (w: number, h: number) => {
    const x0 = LW, x1 = w - RW
    const pw = Math.max(10, x1 - x0)
    const inner = h - AXH - TOP
    const ph = Math.round(inner * 0.72)
    const vy0 = TOP + ph
    const vh = inner - ph
    const xs = (d: number, i: number) => x0 + ((d * 241 + i) / Math.max(1, SLOTS - 1)) * pw
    const y = (v: number) => TOP + 2 + ((scale.top - v) / (scale.top - scale.bot || 1)) * (ph - 4)
    return { x0, x1, pw, ph, vy0, vh, xs, y }
  }

  const hitFromX = (w: number, h: number, px: number): Hit | null => {
    const g = geom(w, h)
    const slot = Math.max(0, Math.min(SLOTS - 1, Math.round(((px - g.x0) / g.pw) * (SLOTS - 1))))
    let d = Math.min(N - 1, Math.floor(slot / 241))
    let i = slot - d * 241
    // 光标落在尚无数据的位置 → 吸附到最后一个点
    while (d > 0 && !(days[d]?.points.length)) { d -= 1; i = 240 }
    const pts = days[d]?.points ?? []
    if (!pts.length) return null
    let k = 0
    for (let j = 0; j < pts.length; j++) { if (pts[j].i <= i) k = j; else break }
    return { d, k, p: pts[k], base: N === 1 ? base : days[d].prev_close }
  }

  const hitFromKbd = (): Hit | null => {
    if (!kbd) return null
    const p = days[kbd.d]?.points[kbd.k]
    return p ? { d: kbd.d, k: kbd.k, p, base: N === 1 ? base : days[kbd.d].prev_close } : null
  }

  const { ref, size } = useCanvas((ctx, w, h) => {
    const g = geom(w, h)
    const { x0, x1, pw, ph, vy0, vh, xs, y } = g
    const pctOf = (v: number) => (base ? ((v - base) / base) * 100 : 0)

    // ---- 网格：8 等分，中线 = 昨收（虚线）
    for (let k = 0; k <= 8; k++) {
      const yy = TOP + 2 + (k / 8) * (ph - 4)
      if (k === 4) hline(ctx, x0, x1, yy, '#9A9A9A', [4, 3])
      else if (k !== 0 && k !== 8) hline(ctx, x0, x1, yy, '#DADADA', [1, 2])
    }
    if (N === 1) {
      for (const i of [30, 60, 90, 150, 180, 210]) vline(ctx, xs(0, i), TOP, vy0 + vh, '#DADADA', [1, 2])
      vline(ctx, xs(0, 120), TOP, vy0 + vh, C.gridDark)
    } else {
      for (let d = 1; d < N; d++) vline(ctx, (xs(d - 1, 240) + xs(d, 0)) / 2, TOP, vy0 + vh, '#B4B4B4', [3, 3])
    }
    hline(ctx, x0, x1, vy0 + vh / 2, '#DADADA', [1, 2])
    // 外框
    ctx.strokeStyle = C.gridDark
    ctx.lineWidth = 1
    ctx.strokeRect(x0 + 0.5, TOP + 0.5, pw - 1, ph)
    ctx.strokeRect(x0 + 0.5, vy0 + 0.5, pw - 1, vh - 1)

    // ---- 成交量（红/绿按与上一分钟的价格比较）
    let vmax = 1
    for (const d of days) for (const p of d.points) vmax = Math.max(vmax, p.vol)
    const per = pw / SLOTS
    const bw = per > 4 ? 2 : 1
    days.forEach((day, d) => {
      let prev = day.prev_close
      let lastCol = C.up
      for (const p of day.points) {
        const hh = p.vol > 0 ? Math.max(1, (p.vol / vmax) * (vh - 6)) : 0
        const col = p.price > prev + 1e-9 ? C.up : p.price < prev - 1e-9 ? C.down : lastCol
        lastCol = col
        ctx.fillStyle = col
        if (hh > 0) ctx.fillRect(Math.round(xs(d, p.i) - bw / 2), Math.round(vy0 + vh - 1 - hh), bw, Math.round(hh))
        prev = p.price
      }
    })

    // ---- 均价线 + 价格线
    ctx.lineJoin = 'round'
    days.forEach((day, d) => {
      const pts = day.points
      if (!pts.length) return
      ctx.strokeStyle = C.avg
      ctx.lineWidth = 1
      ctx.beginPath()
      pts.forEach((p, k) => (k ? ctx.lineTo(xs(d, p.i), y(p.avg)) : ctx.moveTo(xs(d, p.i), y(p.avg))))
      ctx.stroke()
      ctx.strokeStyle = C.line
      ctx.lineWidth = 1.2
      ctx.beginPath()
      pts.forEach((p, k) => (k ? ctx.lineTo(xs(d, p.i), y(p.price)) : ctx.moveTo(xs(d, p.i), y(p.price))))
      ctx.stroke()
    })

    // ---- 左价格 / 右涨幅坐标
    ctx.font = font(12)
    for (let k = 0; k <= 8; k++) {
      const v = scale.top - (k / 8) * (scale.top - scale.bot)
      const yy = TOP + 2 + (k / 8) * (ph - 4)
      const col = k < 4 ? C.up : k > 4 ? C.down : C.flat
      ctx.fillStyle = col
      ctx.textBaseline = k === 0 ? 'top' : k === 8 ? 'bottom' : 'middle'
      ctx.textAlign = 'right'
      ctx.fillText(v.toFixed(digits), x0 - 4, k === 0 ? yy - 1 : k === 8 ? yy + 1 : yy)
      ctx.textAlign = 'left'
      ctx.fillText(`${pctOf(v).toFixed(2)}%`, x1 + 4, k === 0 ? yy - 1 : k === 8 ? yy + 1 : yy)
    }
    // 成交量坐标
    ctx.fillStyle = C.axis
    ctx.textAlign = 'right'
    ctx.textBaseline = 'top'
    ctx.fillText(fmt.big(vmax, 0), x0 - 4, vy0 + 2)
    ctx.textBaseline = 'middle'
    ctx.fillText(fmt.big(vmax / 2, 0), x0 - 4, vy0 + vh / 2)
    ctx.textAlign = 'left'
    ctx.textBaseline = 'top'
    ctx.fillStyle = C.text2
    ctx.fillText('成交量', x0 + 4, vy0 + 3)

    // ---- 时间轴
    ctx.fillStyle = C.axis
    ctx.textBaseline = 'middle'
    const ty = h - AXH / 2
    if (N === 1) {
      ctx.textAlign = 'left'; ctx.fillText('09:30', x0, ty)
      ctx.textAlign = 'center'; ctx.fillText('10:30', xs(0, 60), ty)
      ctx.fillText('11:30/13:00', xs(0, 120), ty)
      ctx.fillText('14:00', xs(0, 180), ty)
      ctx.textAlign = 'right'; ctx.fillText('15:00', x1, ty)
    } else {
      ctx.textAlign = 'center'
      days.forEach((d, k) => ctx.fillText(d.date ? d.date.slice(5) : '', xs(k, 120), ty))
    }

    // ---- 十字光标
    const hit = hitFromKbd() ?? (mouse ? hitFromX(w, h, mouse.x) : null)
    if (hit) {
      const xx = xs(hit.d, hit.p.i), yy = y(hit.p.price)
      vline(ctx, xx, TOP, vy0 + vh, C.cross)
      hline(ctx, x0, x1, yy, C.cross)
      ctx.fillStyle = C.line
      ctx.beginPath(); ctx.arc(xx, yy, 2.5, 0, Math.PI * 2); ctx.fill()
      tag(ctx, hit.p.price.toFixed(digits), x0 - 1, yy, 'right', 0, x0)
      tag(ctx, `${pctOf(hit.p.price).toFixed(2)}%`, x1 + 1, yy, 'left', x1, w)
      tag(ctx, N === 1 ? minuteClock(hit.p.i) : `${days[hit.d].date.slice(5)} ${minuteClock(hit.p.i)}`, xx, ty, 'center', x0, x1)
    }
  }, [days, scale, mouse, kbd, digits])

  // 键盘 ←/→ 移动光标，Esc 取消
  const daysRef = useRef(days)
  daysRef.current = days
  const kbdRef = useRef(kbd)
  kbdRef.current = kbd
  useEffect(() => {
    if (!keys) return
    const handler = (key: string): boolean => {
      const ds = daysRef.current
      if (key === 'Escape') {
        if (kbdRef.current) { setKbd(null); return true }
        return false
      }
      if (key !== 'ArrowLeft' && key !== 'ArrowRight') return false
      setMouse(null)
      setKbd((cur) => {
        let d = cur?.d ?? ds.length - 1
        while (d > 0 && !ds[d]?.points.length) d -= 1
        let k = cur?.k ?? (ds[d]?.points.length ?? 1) - 1
        if (cur) {
          k += key === 'ArrowLeft' ? -1 : 1
          if (k < 0) { if (d > 0 && ds[d - 1]?.points.length) { d -= 1; k = ds[d].points.length - 1 } else k = 0 }
          if (k >= (ds[d]?.points.length ?? 0)) {
            if (d < ds.length - 1 && ds[d + 1]?.points.length) { d += 1; k = 0 } else k = (ds[d]?.points.length ?? 1) - 1
          }
        }
        return ds[d]?.points.length ? { d, k: Math.max(0, k) } : null
      })
      return true
    }
    keys.current = handler
    return () => { if (keys.current === handler) keys.current = null }
  }, [keys])

  const hit = hitFromKbd() ?? (mouse && size.w ? hitFromX(size.w, size.h, mouse.x) : null)
  const lastP = today?.points[today.points.length - 1]
  const tb = today?.prev_close ?? base

  // 顶部图例：最新值 / 光标值
  const legend = (() => {
    const p = hit ? hit.p : lastP
    if (!p) return null
    const b = hit ? hit.base : tb
    return (
      <>
        <span className="lg-i">均价:<b style={{ color: C.avg }}>{p.avg.toFixed(digits)}</b></span>
        <span className="lg-i">{hit ? '价格' : '最新'}:<b className={clsOf(p.price, b)}>{p.price.toFixed(digits)}</b></span>
        <span className="lg-i">涨跌:<b className={clsOf(p.price, b)}>{fmt.chg(p.price - b, digits)}</b></span>
        <span className="lg-i">涨幅:<b className={clsOf(p.price, b)}>{fmt.pct(b ? ((p.price - b) / b) * 100 : 0)}</b></span>
      </>
    )
  })()

  // 浮动信息框（光标在右半边时放左边）
  const box = (() => {
    if (!hit || !size.w) return null
    const g = geom(size.w, size.h)
    const onRight = g.xs(hit.d, hit.p.i) > (g.x0 + g.x1) / 2
    const b = hit.base
    const c = clsOf(hit.p.price, b)
    return (
      <div className="ch-box num" style={onRight ? { left: LW + 4 } : { right: RW + 4 }}>
        <div className="cb-r"><span>时间</span><b>{N > 1 && days[hit.d]?.date ? `${days[hit.d].date.slice(5)} ` : ''}{minuteClock(hit.p.i)}</b></div>
        <div className="cb-r"><span>价格</span><b className={c}>{hit.p.price.toFixed(digits)}</b></div>
        <div className="cb-r"><span>均价</span><b style={{ color: C.avg }}>{hit.p.avg.toFixed(digits)}</b></div>
        <div className="cb-r"><span>涨跌</span><b className={c}>{fmt.chg(hit.p.price - b, digits)}</b></div>
        <div className="cb-r"><span>涨幅</span><b className={c}>{fmt.pct(b ? ((hit.p.price - b) / b) * 100 : 0)}</b></div>
        <div className="cb-r"><span>成交量</span><b>{fmt.big(hit.p.vol, 0)}</b></div>
        <div className="cb-r"><span>成交额</span><b>{fmt.big(hit.p.amt, 2)}</b></div>
      </div>
    )
  })()

  return (
    <div className="chart">
      <div className="ch-hdr num">{title}<span className="ch-sp" />{legend}</div>
      <div className="ch-cv">
        <canvas
          ref={ref}
          onPointerMove={(e) => { if (e.pointerType === 'mouse' || e.buttons) { setKbd(null); setMouse(relPos(e)) } }}
          onPointerDown={(e) => { setKbd(null); setMouse(relPos(e)) }}
          onPointerLeave={(e) => { if (e.pointerType === 'mouse') setMouse(null) }}
        />
        {box}
        {overlay && <div className="ch-overlay">{overlay}</div>}
      </div>
    </div>
  )
}
