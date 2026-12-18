import { useEffect, useRef, useState } from 'react'
import { ChevronRight, CircleHelp, Minus, Plus, RefreshCcw, SlidersHorizontal } from 'lucide-react'
import { api, fmt, ORDER_TYPE_CN, sgn, type OrderType } from '../api'
import { useSim } from '../store'
import type { Quote, OrderRec } from '../types'
import { cue } from './audio'
import { useFeed, usePulse } from './hooks'

interface Estimate {
  symbol: string; role: string; qty: number; side: string; price: number; available: number; levels: number
  avg: number | null; fees: number; note: string; slippage: number | null; reserve: number; notional: number
}

function Ladder({ q, pick }: { q: Quote | null; pick: (px: number) => void }) {
  const bids = q?.bids.slice(0, 5) ?? [], asks = q?.asks.slice(0, 5) ?? []
  const max = Math.max(1, ...bids.concat(asks).map(x => x.vol))
  const totalBid = bids.reduce((v,r) => v + r.vol, 0)
  const totalAsk = asks.reduce((v,r) => v + r.vol, 0)
  const bidPct = totalBid + totalAsk ? totalBid * 100 / (totalBid + totalAsk) : 50
  const pulse = usePulse(q?.price)
  const row = (bid: boolean, i: number) => {
    const level = (bid ? bids : asks)[i]
    return <button className={'tr-level ' + (bid ? 'bid' : 'ask')} key={(bid ? 'b' : 'a')+i} disabled={!level}
      onClick={() => level && pick(level.price)} title={level ? '以 ' + fmt.p(level.price) + ' 填入限价' : '暂无挂单'}>
      <i style={{ transform: 'scaleX(' + (level?.vol ?? 0) / max + ')' }}/>
      <span>{bid ? '买' : '卖'}{i+1}</span>
      <b className={sgn((level?.price ?? 0) - (q?.prev_close ?? 0))}>{level ? fmt.p(level.price) : '—'}</b>
      <span>{level ? fmt.int(level.vol) : '—'}</span>
    </button>
  }
  return <section className="tr-book tr-paper">
    <div className="tr-row tr-book-top"><b className="tr-title">五档盘口<span className="tr-current"> · {q?.name}</span></b><small>数量（{q?.t0 ? '股' : '手'}）</small></div>
    {q?.auction ? <div className="tr-auction"><span>集合竞价 · 虚拟撮合</span><strong>{fmt.p(q.auction.price)}</strong>
      <span>匹配量 {fmt.int(q.auction.vol)}　未匹配 {fmt.int(q.auction.imbalance)}</span></div> : <>
      {[4,3,2,1,0].map(i => row(false,i))}
      <div className="tr-row tr-mid"><span ref={pulse} className={sgn(q?.pct)}>{fmt.p(q?.price)}</span>
        <small>价差　{asks.length && bids.length ? fmt.p(asks[0].price - bids[0].price) : '—'}</small></div>
      {[0,1,2,3,4].map(i => row(true,i))}
      <div className="tr-row tr-pressure" title="买卖各五档挂单量占比">
        <b className="up">买 {totalBid+totalAsk ? Math.round(bidPct)+'%' : '—'}</b>
        <div><i style={{width: bidPct+'%'}}/></div>
        <b className="down">{totalBid+totalAsk ? (100-Math.round(bidPct))+'%' : '—'} 卖</b>
      </div>
    </>}
  </section>
}

export function Ticket({onOrders}: {onOrders:()=>void}) {
  const s = useSim()
  return <OrderForm key={s.sym + s.account?.role} onOrders={onOrders}/>
}

function OrderForm({onOrders}: {onOrders:()=>void}) {
  const s = useSim()
  const { sym, account, draft } = s
  const q = s.quote?.symbol === sym ? s.quote : null
  const [side, change] = useState(draft.side)
  const [kind, orderType] = useState<OrderType>('LIMIT')
  const [price, priceTo] = useState('')
  const [qty, quantity] = useState('')
  const [busy, setBusy] = useState(false)
  const [receipt, setResult] = useState<OrderRec | null>(null)
  const result = receipt && (s.orders.find(o => o.oid === receipt.oid && o.date === receipt.date) ?? receipt)
  useEffect(() => {setResult(null)}, [s.status?.date])
  const buy = side === 'BUY'
  const isLimit = kind === 'LIMIT'
  const unit = q?.board === 'STAR' ? 200 : q?.t0 ? 1 : 100
  const step = q?.t0 || q?.board === 'BSE' || q?.board === 'STAR' ? 1 : 100
  const held = account?.positions.find(p => p.symbol === sym)
  const best = (buy ? q?.asks[0] : q?.bids[0])?.price ?? q?.price
  const init = useRef(-1)
  useEffect(() => {
    if (!q || init.current === draft.nonce) return
    init.current = draft.nonce
    setResult(null)
    change(draft.side)
    orderType('LIMIT')
    priceTo(fmt.p(draft.price ?? q.price))
    quantity(String(draft.qty ?? unit))
  }, [draft, q, unit])
  const px = isLimit ? Number(price) || 0 : best ?? 0
  const n = Number(qty) || 0
  const max = buy ? Math.max(0, Math.floor(((account?.available ?? 0) - (q?.t0 ? q.fx_rate : 5)) /
    Math.max(0.01, px * (q?.fx_rate ?? 1) * 1.0005) / step) * step) : held?.sellable ?? 0
  const body = { symbol: sym, type: kind, side, qty: n, price: isLimit ? px : null }
  const { value, error } = useFeed<Estimate>('order_preview', { ...body, role: account?.role },
    1300, !!q && n > 0 && (!isLimit || px > 0), 105)
  const estimate = value?.role === account?.role ? value : undefined
  const pick = (p: number) => { orderType('LIMIT'); priceTo(p.toFixed(2)); setResult(null); s.setTradeOpen(true) }
  const select = (buy: boolean) => {
    change(buy ? 'BUY' : 'SELL');setResult(null)
    if (q) priceTo(fmt.p(q.price))
    quantity(String(!buy && maxSell() > 0 ? Math.min(unit,maxSell()) : unit))
  }
  const maxSell = () => held?.sellable ?? 0
  const submit = async () => {
    if (!estimate || busy || !q || !account) return
    setBusy(true)
    const label = buy ? '买入' : '卖出'
    try {
      if (s.confirmOrders && !await s.confirm(<div className="tr-confirm">
        <strong>{q.name} · {q.code}</strong>
        <div>{label} {fmt.int(n)} 股　{isLimit ? fmt.p(px) + ' ' + q.currency : ORDER_TYPE_CN[kind]}</div>
        <div>预计即时成交 {fmt.int(estimate.available)} 股　费用约 ¥{fmt.cash(estimate.fees)}</div>
        <small>仅使用模拟资金。盘口随时变化，以实际成交为准。</small>
      </div>,{ title: '确认模拟委托', yes: '确认' + label, no: '返回修改' })) return
      const r = await api.order({ ...body, role: account.role })
      if (!r.ok) throw new Error('委托未受理')
      const o = r.order
      const cancelled = o.status.includes('撤')
      if (!o.filled) cue(cancelled ? 'cancel' : 'sent')
      setResult(o)
      if (!o.filled || cancelled) s.toast(cancelled ? 'warn' : 'info', label + '委托 · ' + o.status, o.msg || q.name + '　' + fmt.int(n) + ' 股')
      s.refreshTrading(); s.refreshWorkbench()
    } catch (e: any) {
      cue('reject'); s.toast('error','委托未受理', e.message)
    } finally { setBusy(false) }
  }
  const issue = !q ? '等待最新盘口' : !n ? '请输入委托数量' : !px && isLimit ? '请输入委托价' : error
  return <aside className="tr-ticket">
    <Ladder q={q} pick={pick}/>
    <section className="tr-order tr-paper">
      <div className="tr-row"><button className="tr-title" onClick={() => s.setTradeOpen(!s.tradeOpen)}>模拟下单<span className="tr-current"> · {q?.name}</span></button>
        <button className="tr-link" onClick={() => s.openWin('algo')}><SlidersHorizontal size={13}/> 条件单</button></div>
      {!s.tradeOpen ? <button className="tr-submit" onClick={() => s.setTradeOpen(true)}>展开下单面板</button> :
        <>
          <div className={'tr-side ' + (buy ? 'buy' : 'sell')}><i/><button aria-pressed={buy} onClick={() => select(true)}>买入</button>
            <button aria-pressed={!buy} onClick={() => select(false)}>卖出</button></div>
          <div className="tr-row tr-money"><small>{buy ? '可用资金' : '可卖数量'}</small><b>{buy ? '¥' + fmt.cash(account?.available) : fmt.int(maxSell()) + ' 股'}</b></div>
          <label className="tr-field"><span>方式</span><select aria-label="报价方式" value={kind} onChange={e => {orderType(e.target.value as OrderType); setResult(null)}}>
            {(q?.order_types ?? ['LIMIT']).map(k => <option key={k} value={k}>{ORDER_TYPE_CN[k] ?? k}</option>)}
          </select></label>
          <div className="tr-field"><label htmlFor="sim-price">价格</label>
            <input id="sim-price" disabled={!isLimit} inputMode="decimal" value={isLimit ? price : '自动定价'} onChange={e => {
              if (/^\d{0,8}(\.\d{0,2})?$/.test(e.target.value)) {priceTo(e.target.value); setResult(null)}
            }}/>
            <button title="跟随最新价" aria-label="填入最新价" onClick={() => q && pick(q.price)}><RefreshCcw size={13}/></button>
            <button title="降一分" aria-label="降一分" disabled={!isLimit} onClick={() => pick(Math.max(0.01,px-0.01))}><Minus size={14}/></button>
            <button title="加一分" aria-label="加一分" disabled={!isLimit} onClick={() => pick(px+0.01)}><Plus size={14}/></button>
          </div>
          <div className="tr-field"><label htmlFor="sim-qty">数量</label>
            <input inputMode="numeric" id="sim-qty" value={qty} onChange={e => {quantity(e.target.value.replace(/\D/g,'').slice(0,9));setResult(null)}}/>
            <small>股</small>
            <button aria-label="减少数量" onClick={() => {quantity(String(Math.max(0,n-unit))); setResult(null)}}><Minus size={14}/></button>
            <button aria-label="增加数量" onClick={() => {quantity(String(n + unit)); setResult(null)}}><Plus size={14}/></button>
          </div>
          <div className="tr-fractions">{[25,50,75,100].map(p => <button key={p} disabled={!max || !px} onClick={() => {
            const v = p === 100 ? max : Math.floor(max * p / 100 / step) * step
            quantity(String(buy && v < unit ? 0 : v));setResult(null)
          }}>{p}%</button>)}</div>
          <div className="tr-estimate" title="按当前可见盘口逐档预估，滑点相对对手最优价，实际成交可能变化">
            <div className="tr-row"><small>预计成交 <CircleHelp size={12}/></small><span>{estimate ? fmt.int(estimate.available) + ' 股' + (estimate.avg ? ' × ' + fmt.p(estimate.avg,3) : '') : '—'}</span></div>
            <div className="tr-row"><small>滑点 / 费用</small><span>{estimate ? (estimate.slippage == null ? '—' : fmt.p(estimate.slippage,1) + ' bp') + ' / ¥' + fmt.cash(estimate.fees) : '—'}</span></div>
            {issue || estimate?.note ? <div className="tr-issue" role="status">{issue ?? estimate?.note}</div> : null}
          </div>
          <button className={'tr-submit ' + (buy ? 'buy' : 'sell')} disabled={!estimate || !!issue || !s.conn || busy || !account} onClick={submit}>
            {busy ? '处理中…' : '模拟' + (buy ? '买入' : '卖出') + '　' + (q?.name ?? '')}
          </button>
          {result && <button className="tr-link tr-receipt" onClick={onOrders}>{result.status} · {fmt.int(result.filled)} / {fmt.int(result.qty)} 股 <ChevronRight size={13}/></button>}
        </>}
    </section>
  </aside>
}
