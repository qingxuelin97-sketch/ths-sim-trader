import { useState } from 'react'
import { fmt } from '../api'
import type { Quote, Tick } from '../types'

const CN = ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩']

export function QuotePanel({ q, ticks, l2, onPick }: {
  q: Quote | null; ticks: Tick[]; l2: boolean; onPick: (price: number, side: 'BUY' | 'SELL') => void
}) {
  const [tickMode, setTickMode] = useState<'tick' | 'big'>('tick')
  if (!q) return <div className="right" />
  const pc = q.prev_close
  const n = l2 ? 10 : 5
  const asks = [...q.asks.slice(0, n)]
  while (asks.length < n) asks.push({ price: NaN, vol: 0, n: 0 })
  const bids = [...q.bids.slice(0, n)]
  while (bids.length < n) bids.push({ price: NaN, vol: 0, n: 0 })
  const c = (v: number | null) => (v === null || Number.isNaN(v) ? 'flat' : fmt.cls(v, pc))
  const shownTicks = tickMode === 'big' ? ticks.filter((t) => t.amt >= 1e6) : ticks
  return (
    <div className="right">
      <div className="rp-head">
        <div>
          <span className="nm">{q.name}</span><span className="cd num">{q.code}</span>
          {q.board !== 'MAIN' && <span className="tag">{q.board_cn}</span>}
          {q.suspended && <span className="tag">停牌</span>}
        </div>
        <span className={`num ${c(q.price)}`} style={{ fontSize: 16 }}>{fmt.p(q.price)}</span>
      </div>
      <div className="rp-weibi">
        <span><span className="label">委比 </span><span className={`num ${q.weibi >= 0 ? 'up' : 'down'}`}>{q.weibi.toFixed(2)}%</span></span>
        <span><span className="label">委差 </span><span className={`num ${q.weicha >= 0 ? 'up' : 'down'}`}>{q.weicha}</span></span>
        <span className="dim">{q.phase_cn}</span>
      </div>
      <div className="rp-sec">
        {asks.slice().reverse().map((a, k) => {
          const lv = n - k
          return (
            <div className="rp-row" key={`a${lv}`} onClick={() => !Number.isNaN(a.price) && onPick(a.price, 'BUY')} style={{ cursor: 'pointer' }}>
              <span className="lv">卖{CN[lv - 1]}</span>
              <span className={`pr num ${c(a.price)}`}>{fmt.p(Number.isNaN(a.price) ? null : a.price)}</span>
              <span className="vo num">{a.vol || ''}</span>
            </div>
          )
        })}
      </div>
      {q.auction && (
        <div className="rp-weibi" style={{ color: '#ffb000' }}>
          <span>竞价 {fmt.p(q.auction.price)}</span><span>匹配 {q.auction.vol}手</span><span>未匹配 {q.auction.imbalance}</span>
        </div>
      )}
      <div className="rp-sec">
        {bids.map((b, k) => (
          <div className="rp-row" key={`b${k}`} onClick={() => !Number.isNaN(b.price) && onPick(b.price, 'SELL')} style={{ cursor: 'pointer' }}>
            <span className="lv">买{CN[k]}</span>
            <span className={`pr num ${c(b.price)}`}>{fmt.p(Number.isNaN(b.price) ? null : b.price)}</span>
            <span className="vo num">{b.vol || ''}</span>
          </div>
        ))}
      </div>
      {l2 && q.bid_queue && (
        <div className="rp-sec">
          <div className="ticks-hd"><span>买一委托队列（前50笔，手）</span></div>
          <div className="queue num">{q.bid_queue.map((x, i) => <span key={i} className={x.mine ? 'mine' : ''}>{x.vol}</span>)}</div>
        </div>
      )}
      <div className="rp-sec stats num">
        <div><span className="k">现价</span><span className={c(q.price)}>{fmt.p(q.price)}</span></div>
        <div><span className="k">今开</span><span className={c(q.open)}>{fmt.p(q.open)}</span></div>
        <div><span className="k">涨跌</span><span className={c(q.price)}>{q.change.toFixed(2)}</span></div>
        <div><span className="k">最高</span><span className={c(q.high)}>{fmt.p(q.high)}</span></div>
        <div><span className="k">涨幅</span><span className={c(q.price)}>{fmt.pct(q.pct)}</span></div>
        <div><span className="k">最低</span><span className={c(q.low)}>{fmt.p(q.low)}</span></div>
        <div><span className="k">总手</span><span className="yellow">{fmt.vol(q.volume)}</span></div>
        <div><span className="k">金额</span><span className="yellow">{fmt.amt(q.amount)}</span></div>
        <div><span className="k">换手</span><span className="flat">{q.turnover.toFixed(2)}%</span></div>
        <div><span className="k">量比</span><span className="flat">{q.vol_ratio.toFixed(2)}</span></div>
        <div><span className="k">均价</span><span className={c(q.avg_price)}>{q.avg_price.toFixed(2)}</span></div>
        <div><span className="k">振幅</span><span className="flat">{q.amplitude.toFixed(2)}%</span></div>
        <div><span className="k">涨停</span><span className="up">{fmt.p(q.up_limit)}</span></div>
        <div><span className="k">跌停</span><span className="down">{fmt.p(q.dn_limit)}</span></div>
        <div><span className="k">外盘</span><span className="up">{fmt.vol(q.outer)}</span></div>
        <div><span className="k">内盘</span><span className="down">{fmt.vol(q.inner)}</span></div>
        <div><span className="k">流通值</span><span className="flat">{fmt.amt(q.float_cap)}</span></div>
        <div><span className="k">昨收</span><span className="flat">{fmt.p(q.prev_close)}</span></div>
      </div>
      <div className="ticks-hd">
        <span className={tickMode === 'tick' ? 'on' : ''} onClick={() => setTickMode('tick')}>逐笔成交</span>
        <span className={tickMode === 'big' ? 'on' : ''} onClick={() => setTickMode('big')}>大单(≥100万)</span>
      </div>
      <div className="ticks num">
        {shownTicks.map((t, i) => (
          <div className="tr" key={i}>
            <span className="label">{t.time}</span>
            <span className={c(t.price)}>{t.price.toFixed(2)}</span>
            <span className={t.amt >= 1e6 ? (t.dir === 'B' ? 'up' : 'down') : 'vb'}>{t.vol}</span>
            <span className={t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}>{t.dir}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
