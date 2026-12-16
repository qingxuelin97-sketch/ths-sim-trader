import { useEffect, useMemo, useRef, useState } from 'react'
import { api, cls, fmt, ORDER_TYPE_CN, searchStocks } from '../api'
import type { OrderType } from '../api'
import { usePoll } from '../hooks'
import { isOpenOrder, useSim } from '../store'
import { PageHead } from '../components/Chrome'
import { FiveLevels } from '../components/Depth'
import { IntradayChart } from '../components/charts/Intraday'
import { IconDown, IconMinus, IconPlus, IconRight, IconUp } from '../components/Icons'
import type { Account, OrderRec, Position, Quote } from '../types'
import type { Nav, TradeTab } from './nav'

const TABS: { k: TradeTab; t: string }[] = [
  { k: 'buy', t: '买入' }, { k: 'sell', t: '卖出' }, { k: 'cancel', t: '撤单' }, { k: 'pos', t: '持仓' }, { k: 'query', t: '查询' },
]

/** P&L colour in the trade module: red = profit, blue = loss (as in the reference app) */
const pl = (v: number | null | undefined) => (v === null || v === undefined || Math.abs(v) < 1e-9 ? 'pl-flat' : v > 0 ? 'pl-up' : 'pl-down')

export function TradePage({ nav, tab, setTab, prefill, pushed }: {
  nav: Nav; tab: TradeTab; setTab: (t: TradeTab) => void; prefill: { price?: number; n: number } | null; pushed: boolean
}) {
  const { account, reg, orders } = useSim()
  const open = orders.filter(isOpenOrder)
  const regOn = !!reg && (reg.user.level >= 0 || reg.user.restricted.length > 0)
  return (
    <div className="page trade-page">
      <PageHead title="模拟炒股" sub="A股 · 虚拟资金账户" onBack={pushed ? nav.back : undefined} />
      <div className="page-body tr-body">
        <AccountCard a={account} />
        {regOn && reg && (
          <button className={`reg-banner l${Math.max(0, reg.user.level)}`} onClick={() => setTab('query')}>
            <b>监管提示</b>
            <span>{reg.user.measure ?? '交易受限'}{reg.user.cases.length ? `，异常交易记录 ${reg.user.cases.length} 起` : ''}
              {reg.user.restricted.map((r) => `；${r.name}限制交易至第${r.until_day}个交易日`).join('')}</span>
            <IconRight size={14} />
          </button>
        )}
        <div className="tr-tabs">
          {TABS.map((t) => (
            <span key={t.k} className={`${tab === t.k ? 'on' : ''} ${t.k}`} onClick={() => setTab(t.k)}>
              {t.t}{t.k === 'cancel' && open.length > 0 && <i className="cnt">{open.length}</i>}{t.k === 'query' && regOn && <i className="rd" />}
            </span>
          ))}
        </div>
        {(tab === 'buy' || tab === 'sell') && <Ticket side={tab === 'buy' ? 'BUY' : 'SELL'} prefill={prefill} nav={nav} />}
        {tab === 'cancel' && <CancelList />}
        {tab === 'pos' && <Positions a={account} onSell={(s) => { nav.openTrade('sell', s) }} full />}
        {tab === 'query' && <Query />}
        {(tab === 'buy' || tab === 'sell') && (
          <Positions a={account} onSell={(s) => nav.openTrade('sell', s)} />
        )}
      </div>
    </div>
  )
}

function AccountCard({ a }: { a: Account | null }) {
  const pos = a?.positions ?? []
  const floating = pos.reduce((s, p) => s + p.pnl, 0)
  const today = pos.reduce((s, p) => s + p.today_pnl, 0)
  const ratio = a && a.equity > 0 ? (a.market_value / a.equity) * 100 : 0
  return (
    <section className="acct">
      <div className="ac-top">
        <div>
          <div className="ac-k">总资产(元)</div>
          <div className="ac-eq num">{fmt.cash(a?.equity)}</div>
        </div>
        <span className="ac-chip num">仓位 {ratio.toFixed(1)}%</span>
      </div>
      <div className="ac-grid num">
        <div><span>总市值</span><b>{fmt.cash(a?.market_value)}</b></div>
        <div><span>浮动盈亏</span><b className={pl(floating)}>{fmt.chg(floating)}</b></div>
        <div><span>当日盈亏</span><b className={pl(today)}>{fmt.chg(today)}</b></div>
        <div><span>可用资金</span><b>{fmt.cash(a?.available)}</b></div>
        <div><span>冻结资金</span><b>{fmt.cash(a?.frozen)}</b></div>
        <div><span>累计盈亏</span><b className={pl(a?.total_pnl)}>{fmt.chg(a?.total_pnl)}</b></div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ ticket
function boardMinBuy(q: Quote) {
  return q.board === 'STAR' ? 200 : 100
}

function maxBuyQty(q: Quote | null, avail: number, otype: OrderType, px: number): number {
  if (!q) return 0
  const ask1 = q.asks[0]?.price, bid1 = q.bids[0]?.price
  let ref = px
  if (otype === 'CP_BEST') ref = ask1 ?? q.up_limit
  else if (otype === 'OWN_BEST') ref = bid1 ?? q.price
  else if (otype !== 'LIMIT') ref = ask1 ? Math.min(q.up_limit, Math.max(ask1 * 1.02, ask1 + 0.1)) : q.up_limit
  if (!(ref > 0)) return 0
  const raw = Math.floor((avail - 5) / (ref * 1.0004))
  if (q.board === 'STAR' || q.board === 'BSE') return raw >= boardMinBuy(q) ? raw : 0
  return Math.max(0, Math.floor(raw / 100) * 100)
}

function fracQty(q: Quote, side: 'BUY' | 'SELL', max: number, f: number): number {
  if (max <= 0) return 0
  if (side === 'SELL' && f === 1) return max
  let v = Math.floor(max * f)
  if (q.board === 'STAR' || q.board === 'BSE') {
    const min = boardMinBuy(q)
    if (v < min) v = side === 'SELL' && max < min ? max : Math.min(max, min)
    return v
  }
  v = Math.floor(v / 100) * 100
  if (v === 0 && max >= 100) v = 100
  return v
}

function StockPicker({ side }: { side: 'BUY' | 'SELL' }) {
  const { sym, rowMap, rows, setSym, account } = useSim()
  const [kw, setKw] = useState<string | null>(null)
  const r = rowMap.get(sym)
  const held = new Set((account?.positions ?? []).filter((p) => p.total > 0).map((p) => p.symbol))
  const base = side === 'SELL' ? [...rows.filter((x) => held.has(x.symbol)), ...rows.filter((x) => !held.has(x.symbol))] : rows
  const list = kw === null ? [] : searchStocks(base, kw, 8)
  return (
    <div className="tk-pick">
      <input className="tk-box" value={kw ?? (r ? `${r.code}  ${r.name}` : '')} placeholder="股票代码/简拼"
        onFocus={() => setKw('')} onBlur={() => window.setTimeout(() => setKw(null), 150)}
        onChange={(e) => setKw(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && list[0]) { setSym(list[0].symbol); (e.target as HTMLInputElement).blur() } if (e.key === 'Escape') (e.target as HTMLInputElement).blur() }} />
      {kw !== null && (
        <div className="tk-drop">
          {list.map((x) => (
            <div key={x.symbol} className="tk-opt" onMouseDown={(e) => { e.preventDefault(); setSym(x.symbol); setKw(null); (document.activeElement as HTMLElement)?.blur() }}>
              <span className="num">{x.code}</span><span>{x.name}</span>{held.has(x.symbol) && <i className="held">持仓</i>}
              <span className={`num ${cls(x.price, x.prev_close)}`}>{fmt.p(x.price)}</span>
            </div>
          ))}
          {list.length === 0 && <div className="tk-opt dim">无匹配股票</div>}
        </div>
      )}
    </div>
  )
}

function Ticket({ side, prefill, nav }: { side: 'BUY' | 'SELL'; prefill: { price?: number; n: number } | null; nav: Nav }) {
  const { sym, quote: q, account, minute, status, refreshTrading, toast } = useSim()
  const [otype, setOtype] = useState<OrderType>('LIMIT')
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [showChart, setShowChart] = useState(true)
  const lastSym = useRef('')
  const usedPrefill = useRef(0)
  const buy = side === 'BUY'

  // default price when the stock / side changes, or a price is handed over
  useEffect(() => {
    if (!q) return
    // a price handed over from the 五档 / stock page is applied once, and only while fresh
    if (prefill && prefill.n !== usedPrefill.current && prefill.price && Date.now() - prefill.n < 5000) {
      usedPrefill.current = prefill.n
      setPrice(prefill.price.toFixed(2)); setOtype('LIMIT'); lastSym.current = q.symbol
      return
    }
    if (lastSym.current !== q.symbol) {
      lastSym.current = q.symbol
      setPrice(q.price.toFixed(2)); setQty(''); setMsg(null); setOtype('LIMIT')
    }
  }, [q?.symbol, prefill?.n, q])
  useEffect(() => { setQty(''); setMsg(null) }, [side])

  const pos: Position | undefined = account?.positions.find((p) => p.symbol === sym)
  const px = parseFloat(price)
  const maxBuy = useMemo(() => maxBuyQty(q, account?.available ?? 0, otype, px), [q, account?.available, otype, px])
  const maxSell = pos?.sellable ?? 0
  const lot = q?.lot ?? 100
  const types = (q?.order_types ?? ['LIMIT']) as OrderType[]
  const limit = otype === 'LIMIT'
  const n = parseInt(qty, 10) || 0
  const est = limit && px > 0 && n > 0 ? px * n : null

  const stepPrice = (d: number) => {
    const base = parseFloat(price) || q?.price || 0
    let v = Math.round((base + d) * 100) / 100
    if (q) v = Math.min(q.up_limit, Math.max(q.dn_limit, v))
    setPrice(v.toFixed(2))
  }
  const stepQty = (d: number) => {
    const v = Math.max(0, (parseInt(qty, 10) || 0) + d * lot)
    setQty(v ? String(v) : '')
  }

  const submit = async () => {
    if (!q || busy) return
    if (!(n > 0)) { setMsg({ ok: false, text: `请输入${buy ? '买入' : '卖出'}数量` }); return }
    if (limit && !(px > 0)) { setMsg({ ok: false, text: '请输入委托价格' }); return }
    setBusy(true)
    try {
      const r = await api.order({ symbol: q.symbol, side, type: otype, price: limit ? px : null, qty: n })
      const o = r.order
      const text = `${o.side} ${o.name} ${o.qty}股 @ ${o.price === null ? '市价' : o.price.toFixed(2)}，状态：${o.status}${o.msg ? `（${o.msg}）` : ''}`
      setMsg({ ok: true, text: `委托已提交：${text}` })
      toast('ok', '委托已提交', text)
      setQty('')
      refreshTrading()
    } catch (e: any) {
      const text = e?.message ?? String(e)
      setMsg({ ok: false, text: `委托失败：${text}` })
      toast('error', `${buy ? '买入' : '卖出'}委托失败`, text)
    } finally { setBusy(false) }
  }

  const c = q ? cls(q.price, q.prev_close) : 'flat'
  return (
    <section className={`ticket ${buy ? 'is-buy' : 'is-sell'}`}>
      <div className="tk-quote">
        <span className="k">最新价</span>
        <b className={`num ${c}`}>{fmt.p(q?.price)}</b>
        <span className={`num ${c}`}>{fmt.chg(q?.change)}</span>
        <span className={`num ${c}`}>{fmt.pct(q?.pct)}</span>
        <span className="grow" />
        <button className="tk-fold" onClick={() => setShowChart((v) => !v)}>{showChart ? '收起行情' : '展开行情'}{showChart ? <IconUp size={13} /> : <IconDown size={13} />}</button>
      </div>
      {showChart && (
        <div className="tk-mini" onClick={() => nav.openStock(sym)}>
          <IntradayChart key={sym} days={minute ? [{ date: status?.date ?? '', prev_close: minute.prev_close, points: minute.points }] : []}
            hi={q?.high} lo={q?.low} height={118} compact
            overlay={!minute?.points.length ? <div className="ov-box sm">{q?.auction ? `${q.phase_cn} · 匹配价 ${fmt.p(q.auction.price)}` : '暂无分时数据'}</div> : null} />
        </div>
      )}
      <div className="tk-main">
        <div className="tk-form">
          <StockPicker side={side} />
          <div className="tk-sel">
            <select value={otype} onChange={(e) => setOtype(e.target.value as OrderType)} aria-label="委托方式">
              {types.map((t) => <option key={t} value={t}>{ORDER_TYPE_CN[t] ?? t}</option>)}
            </select>
            <IconDown size={14} />
          </div>
          <div className="tk-step">
            <button onClick={() => stepPrice(-0.01)} disabled={!limit} aria-label="价格减"><IconMinus size={18} /></button>
            <input className="num" inputMode="decimal" value={limit ? price : '市价委托'} disabled={!limit} placeholder={buy ? '买入价' : '卖出价'}
              onChange={(e) => setPrice(e.target.value.replace(/[^0-9.]/g, ''))} />
            <button onClick={() => stepPrice(0.01)} disabled={!limit} aria-label="价格加"><IconPlus size={18} /></button>
          </div>
          <div className="tk-lim num">
            <span onClick={() => q && limit && setPrice(q.dn_limit.toFixed(2))}>跌停 <b className="down">{fmt.p(q?.dn_limit)}</b></span>
            <span onClick={() => q && limit && setPrice(q.up_limit.toFixed(2))}>涨停 <b className="up">{fmt.p(q?.up_limit)}</b></span>
          </div>
          <div className="tk-step">
            <button onClick={() => stepQty(-1)} aria-label="数量减"><IconMinus size={18} /></button>
            <input className="num" inputMode="numeric" value={qty} placeholder={buy ? '买入量' : '卖出量'}
              onChange={(e) => setQty(e.target.value.replace(/[^0-9]/g, ''))} onKeyDown={(e) => e.key === 'Enter' && submit()} />
            <button onClick={() => stepQty(1)} aria-label="数量加"><IconPlus size={18} /></button>
          </div>
          <div className="tk-can num">
            {buy ? <>可买 <b>{fmt.int(maxBuy)}</b> 股</> : <>可卖 <b>{fmt.int(maxSell)}</b> 股{pos && pos.locked > 0 && <em>（今买 {pos.locked} 股，T+1 次日可卖）</em>}</>}
          </div>
          <div className="tk-fr">
            {([['全仓', 1], ['半仓', 1 / 2], ['1/3仓', 1 / 3], ['1/4仓', 1 / 4]] as [string, number][]).map(([t, f]) => (
              <button key={t} onClick={() => q && setQty(String(fracQty(q, side, buy ? maxBuy : maxSell, f) || ''))}>{t}</button>
            ))}
          </div>
          <button className={`tk-go ${buy ? 'buy' : 'sell'}`} disabled={busy || !q} onClick={submit}>{busy ? '提交中…' : buy ? '买入' : '卖出'}</button>
          {est !== null && <div className="tk-est num">预估金额 {fmt.cash(est)} 元</div>}
          {msg && <div className={`tk-msg ${msg.ok ? 'ok' : 'err'}`} role="status">{msg.text}</div>}
        </div>
        <div className="tk-book">
          <FiveLevels q={q} onPick={(p) => { setOtype('LIMIT'); setPrice(p.toFixed(2)) }} />
        </div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ lists
function Positions({ a, onSell, full }: { a: Account | null; onSell: (s: string) => void; full?: boolean }) {
  const pos = (a?.positions ?? []).filter((p) => p.total > 0 || p.frozen > 0)
  return (
    <section className="poslist">
      <div className="pl-hd"><b>我的持仓</b><span className="num">（{pos.length}）</span><span className="grow" />{full && a && <span className="hint num">股票市值 {fmt.cash(a.market_value)}</span>}</div>
      <div className="pl-th"><span>名称/市值</span><span>盈亏/盈亏率</span><span>持仓/可用</span><span>成本/现价</span></div>
      {pos.length === 0 && <div className="empty sm">暂无持仓</div>}
      {pos.map((p) => {
        const k = pl(p.pnl)
        return (
          <div key={p.symbol} className={`pl-row ${k}`} onClick={() => onSell(p.symbol)}>
            <div><b className="nm">{p.name}</b><span className="num">{fmt.cash(p.value)}</span></div>
            <div className="num"><b>{fmt.chg(p.pnl)}</b><span>{fmt.pct(p.pnl_pct)}</span></div>
            <div className="num"><b>{p.total}</b><span className={p.sellable === 0 ? 'lock' : ''}>{p.sellable}{p.locked > 0 ? ` (T+1锁${p.locked})` : ''}</span></div>
            <div className="num"><b>{p.cost.toFixed(3)}</b><span>{p.price.toFixed(2)}</span></div>
          </div>
        )
      })}
    </section>
  )
}

function OrderRow({ o, onCancel }: { o: OrderRec; onCancel?: (o: OrderRec) => void }) {
  const buy = o.side === '买入'
  const open = isOpenOrder(o)
  return (
    <div className="od-row">
      <div className="od-l">
        <div className="od-n"><i className={`side ${buy ? 'b' : 's'}`}>{buy ? '买' : '卖'}</i><b>{o.name}</b><span className="num dim">{o.symbol.slice(2)}</span></div>
        <div className="od-d num">
          <span>{o.otype === 'LIMIT' ? '限价' : o.otype_cn} {o.price === null ? '市价' : o.price.toFixed(2)}</span>
          <span>委托 {o.qty}</span><span>成交 {o.filled}{o.filled ? ` @${o.avg_price.toFixed(2)}` : ''}</span>
          {open && o.queue_ahead !== null && <span className="q">排队前方 {fmt.int(o.queue_ahead)}手</span>}
        </div>
        {o.msg && <div className="od-m">{o.msg}</div>}
      </div>
      <div className="od-r">
        <span className="num dim">{o.date !== undefined && o.date ? `${o.date.slice(5)} ` : ''}{o.time}</span>
        <span className={`st ${open ? 'open' : /废单/.test(o.status) ? 'bad' : /已成/.test(o.status) ? 'done' : ''}`}>{o.status}</span>
        {onCancel && open && <button className="od-x" onClick={() => onCancel(o)}>撤单</button>}
      </div>
    </div>
  )
}

function CancelList() {
  const { orders, refreshTrading, toast } = useSim()
  const open = orders.filter(isOpenOrder)
  const cancel = async (o: OrderRec) => {
    try { await api.cancel(o.oid); toast('info', '撤单已提交', `${o.side} ${o.name} ${o.qty - o.filled}股`) } catch (e: any) { toast('error', '撤单失败', e?.message ?? String(e)) }
    refreshTrading()
  }
  const all = async () => {
    try { const r = await api.cancelAll(null); toast('info', '全部撤单', `已提交 ${r.cancelled} 笔撤单`) } catch (e: any) { toast('error', '撤单失败', e?.message ?? String(e)) }
    refreshTrading()
  }
  return (
    <section className="olist">
      <div className="pl-hd"><b>可撤委托</b><span className="num">（{open.length}）</span><span className="grow" />{open.length > 0 && <button className="btn-line" onClick={all}>全撤</button>}</div>
      {open.length === 0 && <div className="empty sm">暂无可撤委托</div>}
      {open.map((o) => <OrderRow key={o.oid} o={o} onCancel={cancel} />)}
    </section>
  )
}

type QTab = 'orders' | 'fills' | 'history' | 'reg'

function Query() {
  const { orders, fills, reg, status } = useSim()
  const [t, setT] = useState<QTab>('orders')
  const history = usePoll(t === 'history' ? () => api.orders(true) : null, [t], 5000)
  const todayFills = fills.filter((f) => f.date === status?.date)
  return (
    <section className="olist">
      <div className="q-tabs">
        {([['orders', '当日委托'], ['fills', '当日成交'], ['history', '历史委托'], ['reg', '监管记录']] as [QTab, string][]).map(([k, x]) => (
          <span key={k} className={t === k ? 'on' : ''} onClick={() => setT(k)}>{x}</span>
        ))}
      </div>
      {t === 'orders' && (orders.length === 0 ? <div className="empty sm">今日暂无委托</div> : orders.map((o) => <OrderRow key={o.oid} o={o} />))}
      {t === 'fills' && (todayFills.length === 0 ? <div className="empty sm">今日暂无成交</div> : todayFills.map((f, i) => (
        <div key={i} className="od-row">
          <div className="od-l">
            <div className="od-n"><i className={`side ${f.side === '买入' ? 'b' : 's'}`}>{f.side === '买入' ? '买' : '卖'}</i><b>{f.name}</b><span className="num dim">{f.symbol.slice(2)}</span></div>
            <div className="od-d num"><span>成交价 {f.price.toFixed(2)}</span><span>数量 {f.qty}</span><span>金额 {fmt.cash(f.amount)}</span><span>费用 {f.fee.toFixed(2)}</span></div>
          </div>
          <div className="od-r"><span className="num dim">{f.time}</span><span className="st done">已成交</span></div>
        </div>
      )))}
      {t === 'history' && (!history ? <div className="empty sm">加载中…</div> : history.length === 0 ? <div className="empty sm">暂无历史委托</div> : history.map((o) => <OrderRow key={o.oid} o={o} />))}
      {t === 'reg' && reg && (
        <div className="reg-q">
          <div className={`reg-state l${reg.user.level}`}>
            <span>本账户监管状态</span>
            <b>{reg.user.level < 0 ? '正常' : reg.user.measure}</b>
          </div>
          {reg.user.restricted.map((r) => <div key={r.symbol} className="reg-rs">{r.name} 限制交易至第 {r.until_day} 个交易日</div>)}
          {reg.user.cases.length === 0 && <div className="empty sm">暂无异常交易记录</div>}
          {reg.user.cases.slice().reverse().map((c) => (
            <div key={`${c.id}-${c.date}`} className="reg-case">
              <div className="rc-h"><b>{c.name} · {c.kind}</b><span className="num dim">{c.date} {c.time}</span></div>
              <div className="rc-d">{c.detail}</div>
              <div className="rc-m"><span className={`lv l${Math.max(0, c.level)}`}>{c.measure}</span></div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
