import { useEffect, useMemo, useRef, useState } from 'react'
import type { MutableRefObject, ReactNode } from 'react'
import { fmt, weekShort, type Period } from '../../api'
import type { Bar } from '../../types'
import { C, font, hline, relPos, tag, useCanvas, vline } from './canvas'
import { kdj, macd, sma } from './indicators'

export type SubInd = 'MACD' | 'KDJ'

interface Props {
  bars: Bar[]
  period: Period
  title: ReactNode
  sub: SubInd
  volDiv?: number            // A 股 100（股→手），美股 1
  keys?: MutableRefObject<((key: string) => boolean) | null>
  digits?: number
  empty?: string | null      // 「暂无数据」/「加载中…」
}

const MA_N = [5, 10, 20, 30, 60]
const LW = 64
const RW = 10
const AXH = 20
const TOP = 2
const LEG = 17                 // 各窗口顶部图例高度

const isMinute = (p: Period) => p.endsWith('m')

function dateParts(s: string): { d: string; t: string } {
  const m = /^(\d{4}-\d{2}-\d{2})[ T]?(\d{2}:\d{2})?/.exec(s)
  if (m) return { d: m[1], t: m[2] ?? '' }
  return { d: '', t: s }
}

export function KlineChart({ bars, period, title, sub, volDiv = 100, keys, digits = 2, empty }: Props) {
  const [mouse, setMouse] = useState<{ x: number; y: number } | null>(null)
  const [cursor, setCursor] = useState<number | null>(null)   // 键盘光标（全局 bar 下标）
  const [count, setCount] = useState(0)          // 可见根数（0 = 自动）
  const [offset, setOffset] = useState(0)        // 右侧隐藏根数
  const drag = useRef<{ x0: number; off0: number; moved: boolean } | null>(null)

  const closes = useMemo(() => bars.map((b) => b.close), [bars])
  const mas = useMemo(() => MA_N.map((n) => sma(closes, n)), [closes])
  const vols = useMemo(() => bars.map((b) => b.volume / volDiv), [bars, volDiv])
  const vmas = useMemo(() => [5, 10].map((n) => sma(vols, n)), [vols])
  const md = useMemo(() => macd(closes), [closes])
  const kd = useMemo(() => kdj(bars.map((b) => b.high), bars.map((b) => b.low), closes), [bars, closes])

  // 换周期/换股：复位缩放
  const sig = `${period}|${bars[0]?.date ?? ''}`
  useEffect(() => { setCount(0); setOffset(0); setCursor(null) }, [sig])

  const view = (w: number) => {
    const pw = Math.max(10, w - LW - RW)
    const auto = Math.max(20, Math.min(Math.floor(pw / 9), Math.max(bars.length, Math.floor(pw / 16))))
    const n = Math.max(10, count || auto)
    const off = Math.max(0, Math.min(offset, Math.max(0, bars.length - n)))
    const end = bars.length - off
    const start = Math.max(0, end - n)
    const step = pw / n
    return { pw, n, start, end, step, off }
  }

  const geom = (h: number) => {
    const inner = h - AXH - TOP
    const ph = Math.round(inner * 0.58)
    const vh = Math.round(inner * 0.2)
    const sh = inner - ph - vh
    const vy0 = TOP + ph
    const sy0 = vy0 + vh
    return { ph, vh, sh, vy0, sy0 }
  }

  /** 当前高亮的 bar（全局下标） */
  const focusIdx = (w: number): number | null => {
    if (!bars.length) return null
    if (cursor !== null) return Math.max(0, Math.min(bars.length - 1, cursor))
    if (!mouse) return null
    const { start, end, step } = view(w)
    const k = Math.floor((mouse.x - LW) / step)
    return Math.max(start, Math.min(end - 1, start + k))
  }

  const { ref, size } = useCanvas((ctx, w, h) => {
    const { ph, vh, sh, vy0, sy0 } = geom(h)
    const x0 = LW, x1 = w - RW
    ctx.strokeStyle = C.gridDark
    ctx.lineWidth = 1
    ctx.strokeRect(x0 + 0.5, TOP + 0.5, x1 - x0 - 1, ph)
    ctx.strokeRect(x0 + 0.5, vy0 + 0.5, x1 - x0 - 1, vh)
    ctx.strokeRect(x0 + 0.5, sy0 + 0.5, x1 - x0 - 1, sh - 1)
    if (!bars.length) return
    const { start, end, step } = view(w)
    const vis = bars.slice(start, end)
    const xc = (k: number) => x0 + k * step + step / 2
    let bw = Math.max(1, Math.min(step * 0.72, step - 2))
    bw = Math.max(1, Math.round(bw) % 2 === 0 ? Math.round(bw) - 1 : Math.round(bw))

    // ---- 主图坐标
    let hi = -Infinity, lo = Infinity, iHi = 0, iLo = 0
    vis.forEach((b, k) => {
      if (b.high > hi) { hi = b.high; iHi = k }
      if (b.low < lo) { lo = b.low; iLo = k }
    })
    const rawHi = hi, rawLo = lo
    for (const m of mas) for (let k = 0; k < vis.length; k++) {
      const v = m[start + k]; if (v !== null) { hi = Math.max(hi, v); lo = Math.min(lo, v) }
    }
    const pad = (hi - lo) * 0.06 || hi * 0.01 || 1
    const top = hi + pad, bot = Math.max(0, lo - pad)
    const my0 = TOP + LEG, my1 = TOP + ph - 4
    const y = (v: number) => my0 + ((top - v) / (top - bot || 1)) * (my1 - my0)

    // 网格
    for (let g = 1; g < 4; g++) hline(ctx, x0, x1, my0 + (g / 4) * (my1 - my0), C.grid, [1, 2])
    hline(ctx, x0, x1, vy0 + LEG + (vh - LEG) / 2, C.grid, [1, 2])

    // 真实/模拟分界
    const simK = vis.findIndex((b) => b.sim)
    if (simK > 0) {
      const xx = x0 + simK * step
      vline(ctx, xx, TOP + LEG, sy0 + sh - 1, '#B9C8E6', [3, 3])
      ctx.font = font(11)
      ctx.fillStyle = '#7C93C3'
      ctx.textBaseline = 'top'
      ctx.textAlign = xx + 34 > x1 ? 'right' : 'left'
      ctx.fillText('模拟', xx + (xx + 34 > x1 ? -3 : 3), TOP + LEG + 2)
    }

    // ---- 成交量坐标
    let vmax = 1
    for (let k = 0; k < vis.length; k++) vmax = Math.max(vmax, vols[start + k])
    const vb = vy0 + vh - 1, vt = vy0 + LEG
    const vy = (v: number) => vb - (v / vmax) * (vb - vt)

    // ---- K 线 + 量柱：阳线空心红，阴线实心绿
    vis.forEach((b, k) => {
      const gi = start + k
      const prevClose = gi > 0 ? bars[gi - 1].close : b.open
      const up = b.close > b.open || (b.close === b.open && b.close >= prevClose)
      const col = up ? C.up : C.down
      const hollow = b.close > b.open && C.bg === '#FFFFFF'
      const x = Math.round(xc(k)) + 0.5
      const yO = y(b.open), yC = y(b.close)
      const yTop = Math.round(Math.min(yO, yC)), yBot = Math.round(Math.max(yO, yC))
      const bx = Math.round(xc(k) - bw / 2)
      ctx.strokeStyle = col
      ctx.fillStyle = col
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x, Math.round(y(b.high)))
      ctx.lineTo(x, yTop)
      ctx.moveTo(x, yBot)
      ctx.lineTo(x, Math.round(y(b.low)))
      ctx.stroke()
      if (yBot - yTop < 1) {
        ctx.fillRect(bx, yTop, bw, 1)
      } else if (hollow && bw >= 3) {
        ctx.fillStyle = C.bg
        ctx.fillRect(bx, yTop, bw, yBot - yTop)
        ctx.strokeRect(bx + 0.5, yTop + 0.5, bw - 1, yBot - yTop)
      } else {
        ctx.fillRect(bx, yTop, bw, Math.max(1, yBot - yTop))
      }
      const vv = vols[gi]
      const vyy = Math.round(vy(vv))
      const vhh = Math.max(1, vb - vyy)
      if (hollow && bw >= 3) {
        ctx.strokeRect(bx + 0.5, vyy + 0.5, bw - 1, Math.max(1, vhh - 1))
      } else {
        ctx.fillStyle = col
        ctx.fillRect(bx, vyy, bw, vhh)
      }
    })

    // ---- 均线
    const drawLine = (vals: (number | null)[], color: string, yy: (v: number) => number, from = start, n = vis.length) => {
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      let on = false
      for (let k = 0; k < n; k++) {
        const v = vals[from + k]
        if (v === null || v === undefined) continue
        if (!on) { ctx.moveTo(xc(k), yy(v)); on = true } else ctx.lineTo(xc(k), yy(v))
      }
      ctx.stroke()
    }
    mas.forEach((m, i) => drawLine(m, C.ma[i], y))
    vmas.forEach((m, i) => drawLine(m, C.ma[i], vy))

    // ---- 副图 MACD / KDJ
    const st = sy0 + LEG, sb = sy0 + sh - 3
    if (sub === 'MACD') {
      let mm = 1e-9
      for (let k = 0; k < vis.length; k++) {
        const gi = start + k
        mm = Math.max(mm, Math.abs(md.dif[gi]), Math.abs(md.dea[gi]), Math.abs(md.bar[gi]))
      }
      const sy = (v: number) => st + ((mm - v) / (2 * mm)) * (sb - st)
      hline(ctx, x0, x1, sy(0), C.gridDark, [2, 2])
      const lw = Math.max(1, Math.min(3, Math.round(bw / 3)))
      for (let k = 0; k < vis.length; k++) {
        const v = md.bar[start + k]
        ctx.fillStyle = v >= 0 ? C.up : C.down
        const y0 = sy(0), y1 = sy(v)
        ctx.fillRect(Math.round(xc(k) - lw / 2), Math.round(Math.min(y0, y1)), lw, Math.max(1, Math.round(Math.abs(y1 - y0))))
      }
      drawLine(md.dif, C.ma[0], sy)
      drawLine(md.dea, C.ma[1], sy)
    } else {
      let mx = 100, mn = 0
      for (let k = 0; k < vis.length; k++) {
        const gi = start + k
        mx = Math.max(mx, kd.J[gi], kd.K[gi], kd.D[gi]); mn = Math.min(mn, kd.J[gi], kd.K[gi], kd.D[gi])
      }
      const sy = (v: number) => st + ((mx - v) / (mx - mn || 1)) * (sb - st)
      for (const lv of [20, 50, 80]) hline(ctx, x0, x1, sy(lv), C.grid, [1, 2])
      drawLine(kd.K, C.ma[0], sy)
      drawLine(kd.D, C.ma[1], sy)
      drawLine(kd.J, C.ma[2], sy)
    }

    // ---- 左侧坐标
    ctx.font = font(12)
    ctx.textAlign = 'right'
    for (let g = 0; g <= 4; g++) {
      const v = top - (g / 4) * (top - bot)
      const yy = my0 + (g / 4) * (my1 - my0)
      ctx.fillStyle = C.axis
      ctx.textBaseline = g === 0 ? 'top' : g === 4 ? 'bottom' : 'middle'
      ctx.fillText(v.toFixed(digits), x0 - 4, yy)
    }
    ctx.fillStyle = C.axis
    ctx.textBaseline = 'middle'
    ctx.fillText(fmt.big(vmax, 0), x0 - 4, vt + 4)
    ctx.fillText(fmt.big(vmax / 2, 0), x0 - 4, vt + (vb - vt) / 2)

    if (document.documentElement.dataset.layout === 'terminal' && end === bars.length && vis.length) {
      const last = vis[vis.length - 1]
      const color = last.close >= (bars[end - 2]?.close ?? last.open) ? C.up : C.down
      const yy = y(last.close)
      ctx.save()
      ctx.globalAlpha = 0.62
      hline(ctx, x0, x1, yy, color, [4, 4])
      ctx.globalAlpha = 1
      ctx.fillStyle = color
      ctx.fillRect(1, yy - 9, x0 - 1, 18)
      ctx.fillStyle = '#10141c'
      ctx.font = font(12, 700)
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(last.close.toFixed(digits), x0 / 2, yy, x0 - 6)
      ctx.restore()
    }
    // 最高 / 最低标注
    const marker = (k: number, v: number, yy: number) => {
      const x = xc(k)
      const right = x < x0 + (x1 - x0) * 0.6
      const txt = v.toFixed(digits)
      ctx.font = font(12)
      const tw = ctx.measureText(txt).width
      ctx.strokeStyle = C.axis
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x + (right ? 3 : -3), Math.round(yy) + 0.5)
      ctx.lineTo(x + (right ? 18 : -18), Math.round(yy) + 0.5)
      ctx.stroke()
      ctx.fillStyle = C.text
      ctx.textAlign = right ? 'left' : 'right'
      ctx.textBaseline = 'middle'
      ctx.fillText(txt, x + (right ? 21 : -21), yy)
      void tw
    }
    marker(iHi, rawHi, y(rawHi))
    marker(iLo, rawLo, y(rawLo))

    // ---- 时间轴
    ctx.font = font(12)
    ctx.textBaseline = 'middle'
    ctx.fillStyle = C.axis
    const ty = h - AXH / 2
    const nLab = Math.max(2, Math.min(8, Math.floor((x1 - x0) / 150)))
    let prevD = ''
    let lastRight = -1e9
    for (let i = 0; i < nLab; i++) {
      const k = Math.round((i / (nLab - 1)) * (vis.length - 1))
      const { d, t } = dateParts(vis[k].date)
      let txt: string
      if (isMinute(period)) txt = d && d !== prevD ? `${d.slice(5).replace('-', '/')} ${t}` : t
      else if (period === 'day' || period === 'week') txt = d ? (i === 0 || d.slice(0, 4) !== prevD.slice(0, 4) ? d.replace(/-/g, '/') : d.slice(5).replace('-', '/')) : t
      else txt = d ? d.slice(0, 7).replace('-', '/') : t
      prevD = d || prevD
      const tw = ctx.measureText(txt).width
      let x = xc(k)
      let align: CanvasTextAlign = 'center'
      if (x - tw / 2 < x0) { x = x0 + 2; align = 'left' } else if (x + tw / 2 > x1) { x = x1 - 2; align = 'right' }
      const left = align === 'left' ? x : align === 'right' ? x - tw : x - tw / 2
      if (left < lastRight + 8) continue
      lastRight = left + tw
      ctx.textAlign = align
      ctx.fillText(txt, x, ty)
    }

    // ---- 图例（光标处或最新一根）
    const fi = focusIdx(w)
    const gi = fi ?? bars.length - 1
    const legend = (yy: number, items: [string, string][]) => {
      ctx.font = font(12)
      ctx.textAlign = 'left'
      ctx.textBaseline = 'middle'
      let lx = x0 + 6
      for (const [t, c] of items) {
        const width = ctx.measureText(t).width
        if (lx + width > w - 3) break
        ctx.fillStyle = c
        ctx.fillText(t, lx, yy)
        lx += width + 14
      }
    }
    legend(TOP + LEG / 2 + 1, MA_N.slice(0, Math.max(1, Math.floor((w - x0) / 93))).map((n, i) => [`MA${n}:${mas[i][gi] === null ? '--' : (mas[i][gi] as number).toFixed(digits)}`, C.ma[i]]))
    legend(vy0 + LEG / 2 + 1, [
      [`VOL:${fmt.big(vols[gi], 2)}`, C.text],
      [`MA5:${vmas[0][gi] === null ? '--' : fmt.big(vmas[0][gi] as number, 2)}`, C.ma[0]],
      [`MA10:${vmas[1][gi] === null ? '--' : fmt.big(vmas[1][gi] as number, 2)}`, C.ma[1]],
    ])
    if (sub === 'MACD') {
      legend(sy0 + LEG / 2 + 1, [
        ['MACD(12,26,9)', C.text],
        [`DIF:${md.dif[gi].toFixed(3)}`, C.ma[0]],
        [`DEA:${md.dea[gi].toFixed(3)}`, C.ma[1]],
        [`MACD:${md.bar[gi].toFixed(3)}`, md.bar[gi] >= 0 ? C.up : C.down],
      ])
    } else {
      legend(sy0 + LEG / 2 + 1, [
        ['KDJ(9,3,3)', C.text],
        [`K:${kd.K[gi].toFixed(2)}`, C.ma[0]],
        [`D:${kd.D[gi].toFixed(2)}`, C.ma[1]],
        [`J:${kd.J[gi].toFixed(2)}`, C.ma[2]],
      ])
    }

    // ---- 十字光标
    if (fi !== null && fi >= start && fi < end) {
      const k = fi - start
      const x = xc(k)
      vline(ctx, x, TOP + LEG, sy0 + sh - 1, C.cross)
      const yy = cursor !== null ? y(bars[fi].close) : mouse?.y ?? y(bars[fi].close)
      if (yy >= TOP && yy <= sy0 + sh) {
        hline(ctx, x0, x1, yy, C.cross)
        let label = ''
        if (yy <= TOP + ph) label = (top - ((yy - my0) / (my1 - my0)) * (top - bot)).toFixed(digits)
        else if (yy <= vy0 + vh) label = fmt.big(Math.max(0, ((vb - yy) / (vb - vt)) * vmax), 0)
        if (label) tag(ctx, label, x0 - 1, yy, 'right', 0, x0)
      }
      const { d, t } = dateParts(bars[fi].date)
      tag(ctx, isMinute(period) ? `${d.slice(5)} ${t}`.trim() : (d || t), x, ty, 'center', x0, x1)
    }
  }, [bars, mas, vmas, md, kd, vols, mouse, cursor, count, offset, period, sub, digits])

  // 滚轮缩放
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      zoom(e.deltaY > 0 ? 1 : -1)
    }
    cv.addEventListener('wheel', onWheel, { passive: false })
    return () => cv.removeEventListener('wheel', onWheel)
  })

  const zoom = (dir: 1 | -1) => {
    const w = ref.current?.clientWidth ?? 800
    const { n } = view(w)
    const next = Math.round(dir > 0 ? n * 1.25 : n / 1.25)
    setCount(Math.max(15, Math.min(Math.max(30, bars.length), next)))
  }

  // 键盘：←/→ 光标，↑/↓ 缩放，Esc 取消光标
  const stateRef = useRef({ bars, cursor, offset, count })
  stateRef.current = { bars, cursor, offset, count }
  useEffect(() => {
    if (!keys) return
    const handler = (key: string): boolean => {
      const s = stateRef.current
      if (!s.bars.length) return false
      if (key === 'Escape') {
        if (s.cursor !== null) { setCursor(null); return true }
        return false
      }
      if (key === 'ArrowUp') { zoom(-1); return true }
      if (key === 'ArrowDown') { zoom(1); return true }
      if (key !== 'ArrowLeft' && key !== 'ArrowRight') return false
      setMouse(null)
      const w = ref.current?.clientWidth ?? 800
      const { start, end, off } = view(w)
      let c = s.cursor ?? end - 1
      if (s.cursor !== null) c += key === 'ArrowLeft' ? -1 : 1
      c = Math.max(0, Math.min(s.bars.length - 1, c))
      if (c < start) setOffset(off + (start - c))
      else if (c >= end) setOffset(Math.max(0, off - (c - end + 1)))
      setCursor(c)
      return true
    }
    keys.current = handler
    return () => { if (keys.current === handler) keys.current = null }
  })

  // 浮动「历史数据」信息框
  const fi = size.w ? focusIdx(size.w) : null
  const box = (() => {
    if (fi === null || !size.w) return null
    const b = bars[fi]
    const prev = fi > 0 ? bars[fi - 1].close : b.open
    const c = (v: number) => (v > prev + 1e-9 ? 'up' : v < prev - 1e-9 ? 'down' : 'flat')
    const { start, step } = view(size.w)
    const x = LW + (fi - start) * step + step / 2
    const onRight = x > LW + (size.w - LW - RW) / 2
    const { d, t } = dateParts(b.date)
    return (
      <div className="ch-box num" style={onRight ? { left: LW + 4, top: LEG + 4 } : { right: RW + 4, top: LEG + 4 }}>
        <div className="cb-d">{d || t}{isMinute(period) && d ? ` ${t}` : ''}</div>
        {d && !isMinute(period) && <div className="cb-d2">{weekShort(d)}</div>}
        <div className="cb-r"><span>开盘</span><b className={c(b.open)}>{b.open.toFixed(digits)}</b></div>
        <div className="cb-r"><span>最高</span><b className={c(b.high)}>{b.high.toFixed(digits)}</b></div>
        <div className="cb-r"><span>最低</span><b className={c(b.low)}>{b.low.toFixed(digits)}</b></div>
        <div className="cb-r"><span>收盘</span><b className={c(b.close)}>{b.close.toFixed(digits)}</b></div>
        <div className="cb-r"><span>涨跌</span><b className={c(b.close)}>{fmt.chg(b.close - prev, digits)}</b></div>
        <div className="cb-r"><span>涨幅</span><b className={c(b.close)}>{fmt.pct(prev ? ((b.close - prev) / prev) * 100 : 0)}</b></div>
        <div className="cb-r"><span>振幅</span><b>{fmt.pp(prev ? ((b.high - b.low) / prev) * 100 : 0)}</b></div>
        <div className="cb-r"><span>成交量</span><b>{fmt.big(b.volume / volDiv, 2)}</b></div>
        <div className="cb-r"><span>成交额</span><b>{fmt.big(b.amount, 2)}</b></div>
      </div>
    )
  })()

  return (
    <div className="chart">
      <div className="ch-hdr num">{title}</div>
      <div className="ch-cv">
        <canvas
          ref={ref}
          onPointerDown={(e) => {
            ;(e.currentTarget as HTMLCanvasElement).setPointerCapture?.(e.pointerId)
            drag.current = { x0: e.clientX, off0: offset, moved: false }
            setCursor(null)
          }}
          onPointerMove={(e) => {
            const d = drag.current
            if (d && e.buttons) {
              const dx = e.clientX - d.x0
              if (Math.abs(dx) > 4) d.moved = true
              if (d.moved && size.w) {
                const { step, n } = view(size.w)
                setOffset(Math.max(0, Math.min(Math.max(0, bars.length - n), d.off0 + Math.round(dx / step))))
              }
            }
            if (e.pointerType === 'mouse' || e.buttons) { setCursor(null); setMouse(relPos(e)) }
          }}
          onPointerUp={() => { drag.current = null }}
          onPointerLeave={(e) => { if (e.pointerType === 'mouse') { setMouse(null); drag.current = null } }}
        />
        {box}
        {(empty || !bars.length) && <div className="ch-overlay">{empty || '加载中…'}</div>}
      </div>
    </div>
  )
}
