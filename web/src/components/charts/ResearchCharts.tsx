import { useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { fmt } from '../../api'
import { C } from './canvas'

/* 研究窗口用的小图：收益曲线 / 价差标准分（折线）、相对轮动（散点 + 尾迹）。
   线 2px、网格细实线、参考线 1.5px 虚线并标名称和数值；悬停十字线 + 提示框，左右方向键也能移动。 */

export const INK = '#191919'
export const INK2 = '#666666'
const GRID = '#EBEBEB'
const BASE = '#C2C2C2'
export const HOLD = '#9A9A9A'      // 对照线（持有不动）用灰色，策略线用同花顺蓝

export interface LineSeries { key: string; name: string; color: string; values: (number | null)[]; width?: number }
export interface LineMark { i: number; kind: 'B' | 'S' }
export interface RefLine { y: number; label: string }

function niceTicks(lo: number, hi: number, n = 4): number[] {
  if (!(hi > lo)) return [lo]
  const raw = (hi - lo) / n
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toFixed(10)))
  return out
}

const PADT = 10
const AXB = 22

/** 折线图：一个纵轴，序列按日期对齐；marks 画在第一条序列上（B 买入 / S 卖出） */
export function LineChart({ labels, series, marks = [], refs = [], fmtY = (v) => fmt.cash(v, 0), height = 220, label, width = 1000 }: {
  labels: string[]; series: LineSeries[]; marks?: LineMark[]; refs?: RefLine[]
  fmtY?: (v: number) => string; height?: number; label: string
  width?: number              // viewBox 宽度：窄面板里传小值，字号才不会被缩小
}) {
  const [hover, setHover] = useState<number | null>(null)
  const W = width
  const small = W < 500
  const PADL = small ? 62 : 78
  const PADR = refs.length ? 86 : small ? 10 : 18
  const n = labels.length
  if (!n) return <div className="dt-empty">没有数据</div>
  const vals: number[] = []
  for (const s of series) for (const v of s.values) if (v !== null && Number.isFinite(v)) vals.push(v)
  for (const r of refs) vals.push(r.y)
  let lo = Math.min(...vals)
  let hi = Math.max(...vals)
  if (!(hi > lo)) { hi = lo + 1; lo -= 1 }
  const pad = (hi - lo) * 0.06
  lo -= pad
  hi += pad
  const plotB = height - AXB
  const x = (i: number) => PADL + ((W - PADL - PADR) * i) / Math.max(1, n - 1)
  const y = (v: number) => PADT + ((plotB - PADT) * (hi - v)) / (hi - lo)
  const path = (vs: (number | null)[]) => {
    let d = ''
    let pen = false
    vs.forEach((v, i) => {
      if (v === null || !Number.isFinite(v)) { pen = false; return }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
      pen = true
    })
    return d
  }
  const ticks = niceTicks(lo, hi, 4)
  const xl = n <= 1 ? [0] : small ? [0, n - 1] : [0, Math.round((n - 1) / 3), Math.round((2 * (n - 1)) / 3), n - 1]
  const markAt = new Map(marks.map((m) => [m.i, m.kind]))
  const pick = (e: PointerEvent<SVGSVGElement>) => {
    const b = e.currentTarget.getBoundingClientRect()
    const fx = (((e.clientX - b.left) * W) / b.width - PADL) / (W - PADL - PADR)
    setHover(Math.round(Math.max(0, Math.min(1, fx)) * (n - 1)))
  }
  const key = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    e.preventDefault()
    const cur = hover ?? n - 1
    setHover(Math.max(0, Math.min(n - 1, cur + (e.key === 'ArrowLeft' ? -1 : 1))))
  }
  const hi_ = hover
  const tipLeft = hi_ === null ? 0 : (x(hi_) / W) * 100
  return (
    <div className="rx-chart">
      <div className="rx-legend">
        {series.map((s) => (
          <span key={s.key} className="rx-lg"><i style={{ background: s.color, height: s.width && s.width < 2 ? 1.5 : 2 }} />{s.name}</span>
        ))}
        {marks.length > 0 && <span className="rx-lg"><b className="rx-bs up-bg">B</b>买入<b className="rx-bs down-bg">S</b>卖出</span>}
      </div>
      <div className="rx-plot">
        <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={label} tabIndex={0}
          onPointerMove={pick} onPointerLeave={() => setHover(null)} onKeyDown={key} onBlur={() => setHover(null)}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={PADL} x2={W - PADR} y1={y(v)} y2={y(v)} stroke={GRID} strokeWidth={1} />
              <text x={PADL - 6} y={y(v) + 4} textAnchor="end" className="rx-tick">{fmtY(v)}</text>
            </g>
          ))}
          <line x1={PADL} x2={W - PADR} y1={plotB} y2={plotB} stroke={BASE} strokeWidth={1} />
          {xl.map((i, k) => (
            <text key={k} x={x(i)} y={height - 6} textAnchor={k === 0 ? 'start' : k === xl.length - 1 ? 'end' : 'middle'} className="rx-tick">{labels[i]}</text>
          ))}
          {refs.map((r) => (
            <g key={r.label}>
              <line x1={PADL} x2={W - PADR} y1={y(r.y)} y2={y(r.y)} stroke={INK2} strokeWidth={1.5} strokeDasharray="6 4" />
              <text x={W - PADR + 6} y={y(r.y) + 4} className="rx-tick">{r.label}</text>
            </g>
          ))}
          {series.map((s) => (
            <path key={s.key} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={s.width ?? 2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {series[0] && [...markAt.entries()].map(([i, kind]) => {
            const v = series[0].values[i]
            if (v === null || v === undefined) return null
            return (
              <g key={`m${i}`}>
                <circle cx={x(i)} cy={y(v)} r={7} fill={kind === 'B' ? C.up : C.down} stroke="#fff" strokeWidth={2} />
                <text x={x(i)} y={y(v) + 3.5} textAnchor="middle" className="rx-bs-t">{kind}</text>
              </g>
            )
          })}
          {hi_ !== null && (
            <g>
              <line x1={x(hi_)} x2={x(hi_)} y1={PADT} y2={plotB} stroke={INK2} strokeWidth={1} />
              {series.map((s) => {
                const v = s.values[hi_]
                return v === null || v === undefined ? null : <circle key={s.key} cx={x(hi_)} cy={y(v)} r={4} fill={s.color} stroke="#fff" strokeWidth={2} />
              })}
            </g>
          )}
        </svg>
        {hi_ !== null && (
          <div className={`rx-tip num ${tipLeft > 60 ? 'left' : ''}`} style={tipLeft > 60 ? { right: `${100 - tipLeft + 1}%` } : { left: `${tipLeft + 1}%` }}>
            <div className="rx-tip-d">{labels[hi_]}</div>
            {series.map((s) => (
              <div key={s.key} className="rx-tip-r"><i style={{ background: s.color }} /><b>{s.values[hi_] === null ? '--' : fmtY(s.values[hi_] as number)}</b><span>{s.name}</span></div>
            ))}
            {markAt.has(hi_) && <div className="rx-tip-r"><span>{markAt.get(hi_) === 'B' ? '当日开盘买入' : '当日开盘卖出'}</span></div>}
          </div>
        )}
      </div>
    </div>
  )
}

export interface RrgPoint { date: string; rs_ratio: number; rs_momentum: number }
export interface RrgItem { symbol: string; name: string; quadrant: string; quadrant_cn: string; as_of: string; tail: RrgPoint[] }

const RW = 760
const RH = 440
const RP = 34

/** 相对轮动图：横轴相对强度、纵轴相对动量，100 为基准；尾迹从旧到新，圆点是最新位置 */
export function RrgChart({ items, active, onActive }: { items: RrgItem[]; active: string | null; onActive: (s: string | null) => void }) {
  const pts = items.flatMap((it) => it.tail)
  if (!pts.length) return <div className="dt-empty">没有数据</div>
  const d = Math.max(1, ...pts.map((p) => Math.abs(p.rs_ratio - 100)), ...pts.map((p) => Math.abs(p.rs_momentum - 100))) * 1.18
  const x = (v: number) => RP + ((RW - 2 * RP) * (v - (100 - d))) / (2 * d)
  const y = (v: number) => RP / 2 + ((RH - RP * 1.5) * (100 + d - v)) / (2 * d)
  const cur = items.find((it) => it.symbol === active)
  const tip = cur?.tail[cur.tail.length - 1]
  return (
    <div className="rx-plot">
      <svg viewBox={`0 0 ${RW} ${RH}`} role="img" aria-label="相对轮动图：横轴相对强度，纵轴相对动量" onPointerLeave={() => onActive(null)}>
        <line x1={x(100)} x2={x(100)} y1={y(100 + d)} y2={y(100 - d)} stroke={BASE} strokeWidth={1} />
        <line x1={x(100 - d)} x2={x(100 + d)} y1={y(100)} y2={y(100)} stroke={BASE} strokeWidth={1} />
        <text x={x(100 - d) + 4} y={y(100 + d) + 14} className="rx-q">改善（强度弱、动量升）</text>
        <text x={x(100 + d) - 4} y={y(100 + d) + 14} className="rx-q" textAnchor="end">领涨（强度强、动量升）</text>
        <text x={x(100 - d) + 4} y={y(100 - d) - 6} className="rx-q">滞后（强度弱、动量降）</text>
        <text x={x(100 + d) - 4} y={y(100 - d) - 6} className="rx-q" textAnchor="end">转弱（强度强、动量降）</text>
        <text x={x(100 + d)} y={y(100) - 5} className="rx-tick" textAnchor="end">相对强度 →</text>
        <text x={x(100) + 5} y={y(100 + d) + 28} className="rx-tick">↑ 相对动量</text>
        {[...items.filter((it) => it.symbol !== active), ...items.filter((it) => it.symbol === active)].map((it) => {
          const on = !active || active === it.symbol
          const color = on ? C.blue : '#C8C8C8'
          const head = it.tail[it.tail.length - 1]
          const line = it.tail.map((p) => `${x(p.rs_ratio).toFixed(1)},${y(p.rs_momentum).toFixed(1)}`).join(' ')
          return (
            <g key={it.symbol} onPointerEnter={() => onActive(it.symbol)} style={{ cursor: 'default' }}>
              <polyline points={line} fill="none" stroke="transparent" strokeWidth={12} />
              <polyline points={line} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              {it.tail.slice(0, -1).map((p, i) => <circle key={i} cx={x(p.rs_ratio)} cy={y(p.rs_momentum)} r={2.5} fill={color} />)}
              <circle cx={x(head.rs_ratio)} cy={y(head.rs_momentum)} r={12} fill="transparent" />
              <circle cx={x(head.rs_ratio)} cy={y(head.rs_momentum)} r={4.5} fill={color} stroke="#fff" strokeWidth={2} />
              <text x={x(head.rs_ratio) + 8} y={y(head.rs_momentum) - 6} className={`rx-name ${on ? '' : 'dim'}`}>{it.name}</text>
            </g>
          )
        })}
      </svg>
      {cur && tip && (
        <div className="rx-tip num" style={{ left: `${(x(tip.rs_ratio) / RW) * 100 + 2}%`, top: `${(y(tip.rs_momentum) / RH) * 100}%` }}>
          <div className="rx-tip-d">{cur.name} · {tip.date}</div>
          <div className="rx-tip-r"><b>{tip.rs_ratio.toFixed(2)}</b><span>相对强度</span></div>
          <div className="rx-tip-r"><b>{tip.rs_momentum.toFixed(2)}</b><span>相对动量</span></div>
          <div className="rx-tip-r"><span>{cur.quadrant_cn}</span></div>
        </div>
      )}
    </div>
  )
}

/** 相关系数单元格底色：正相关红、负相关蓝，0 为白（中性），越接近 ±1 越深 */
export function corrStyle(v: number | null): { background: string; color: string } {
  if (v === null || !Number.isFinite(v)) return { background: '#F5F5F5', color: INK2 }
  const a = Math.min(1, Math.abs(v)) * 0.78
  const rgb = v >= 0 ? '228,57,60' : '30,91,198'
  return { background: `rgba(${rgb},${a.toFixed(3)})`, color: Math.abs(v) > 0.62 ? '#fff' : INK }
}
