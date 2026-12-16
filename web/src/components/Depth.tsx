import { useState } from 'react'
import { cls, fmt } from '../api'
import type { Level, Quote, Tick } from '../types'

const pad5 = (lv: Level[]) => {
  const out = lv.slice(0, 5)
  while (out.length < 5) out.push({ price: NaN, vol: 0, n: 0 })
  return out
}

function Row({ label, lv, pc, onPick, side }: { label: string; lv: Level; pc: number; onPick?: (p: number, s: 'BUY' | 'SELL') => void; side: 'BUY' | 'SELL' }) {
  const ok = Number.isFinite(lv.price)
  return (
    <div className={`dp-row${ok && onPick ? ' tap' : ''}`} onClick={() => ok && onPick?.(lv.price, side)}>
      <span className="dp-l">{label}</span>
      <span className={`dp-p ${ok ? cls(lv.price, pc) : 'flat'}`}>{ok ? lv.price.toFixed(2) : '--'}</span>
      <span className="dp-v">{ok ? (lv.vol >= 100000 ? fmt.big(lv.vol, 1) : lv.vol) : ''}</span>
    </div>
  )
}

/** 五档盘口 (卖五…卖一 / 买一…买五). Tapping a level hands its price to the ticket. */
export function FiveLevels({ q, onPick, auction = true }: { q: Quote | null; onPick?: (p: number, s: 'BUY' | 'SELL') => void; auction?: boolean }) {
  const pc = q?.prev_close ?? 0
  const asks = pad5(q?.asks ?? [])
  const bids = pad5(q?.bids ?? [])
  return (
    <div className="five num">
      {asks.slice().reverse().map((a, k) => <Row key={`a${k}`} label={`卖${5 - k}`} lv={a} pc={pc} onPick={onPick} side="BUY" />)}
      <div className="dp-mid">
        {auction && q?.auction ? (
          <span className="dp-auc">匹配 {fmt.p(q.auction.price)} · {q.auction.vol}手</span>
        ) : null}
      </div>
      {bids.map((b, k) => <Row key={`b${k}`} label={`买${k + 1}`} lv={b} pc={pc} onPick={onPick} side="SELL" />)}
    </div>
  )
}

export function TickList({ ticks, pc, max = 60 }: { ticks: Tick[]; pc: number; max?: number }) {
  if (!ticks.length) return <div className="dp-empty">暂无成交</div>
  return (
    <div className="ticks num">
      {ticks.slice(0, max).map((t, i) => (
        <div className="tk-row" key={i}>
          <span className="tk-t">{t.time.slice(0, 5)}</span>
          <span className={`tk-p ${cls(t.price, pc)}`}>{t.price.toFixed(2)}</span>
          <span className={`tk-v ${t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}`}>{t.vol}</span>
          <span className={`tk-d ${t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}`}>{t.dir}</span>
        </div>
      ))}
    </div>
  )
}

/** Side panel next to the 分时 chart: 五档 / 明细 */
export function DepthPanel({ q, ticks, height, onPick }: { q: Quote | null; ticks: Tick[]; height: number; onPick?: (p: number, s: 'BUY' | 'SELL') => void }) {
  const [mode, setMode] = useState<'five' | 'detail'>('five')
  return (
    <div className="depth" style={{ height }}>
      <div className="dp-tabs">
        <span className={mode === 'five' ? 'on' : ''} onClick={() => setMode('five')}>五档</span>
        <span className={mode === 'detail' ? 'on' : ''} onClick={() => setMode('detail')}>明细</span>
      </div>
      <div className="dp-body">
        {mode === 'five' ? (
          <>
            <FiveLevels q={q} onPick={onPick} />
            {q && (
              <div className="dp-foot num">
                <span>委比 <b className={cls(q.weibi, 0)}>{fmt.pct(q.weibi)}</b></span>
              </div>
            )}
          </>
        ) : (
          <TickList ticks={ticks} pc={q?.prev_close ?? 0} />
        )}
      </div>
    </div>
  )
}
