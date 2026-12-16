import { useEffect, useMemo, useState } from 'react'
import { api, fmt } from '../api'
import type { Account, FillRec, OrderRec, Quote, Regulation } from '../types'

const OT: Record<string, string> = {
  LIMIT: '限价委托', CP_BEST: '对手方最优', OWN_BEST: '本方最优', IOC: '即成剩撤',
  B5_IOC: '最优五档即成剩撤', B5_TL: '最优五档剩余转限', FOK: '全额成交或撤销',
}

export function TradePanel(props: {
  q: Quote | null; account: Account | null; orders: OrderRec[]; fills: FillRec[]; reg: Regulation | null
  side: 'BUY' | 'SELL'; setSide: (s: 'BUY' | 'SELL') => void; tab: string; setTab: (t: string) => void
  pickPrice: { price: number; n: number } | null; onDone: () => void; collapsed: boolean; setCollapsed: (b: boolean) => void
  onPickSymbol: (s: string) => void
}) {
  const { q, account, side, tab } = props
  const [otype, setOtype] = useState('LIMIT')
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { if (q) setPrice(q.price.toFixed(2)); setQty(''); setMsg(null); setOtype('LIMIT') }, [q?.symbol])
  useEffect(() => { if (props.pickPrice) setPrice(props.pickPrice.price.toFixed(2)) }, [props.pickPrice])

  const pos = account?.positions.find((p) => p.symbol === q?.symbol)
  const lot = q?.lot ?? 100
  const px = parseFloat(price)
  const maxBuy = useMemo(() => {
    if (!account || !q) return 0
    const p = otype === 'LIMIT' ? px : q.up_limit
    if (!(p > 0)) return 0
    const raw = Math.floor(account.available / (p * 1.0004) - 5 / p)
    if (q.board === 'STAR') return raw >= 200 ? raw : 0
    if (q.board === 'BSE') return raw >= 100 ? raw : 0
    return Math.floor(raw / 100) * 100
  }, [account, q, px, otype])
  const maxSell = pos?.sellable ?? 0

  const setFrac = (f: number) => {
    const m = side === 'BUY' ? maxBuy : maxSell
    let v = Math.floor(m * f)
    if (side === 'BUY' && q && q.board !== 'STAR' && q.board !== 'BSE') v = Math.floor(v / 100) * 100
    if (side === 'SELL' && f === 1) v = maxSell
    else if (side === 'SELL' && q && q.board !== 'STAR' && q.board !== 'BSE') v = Math.floor(v / 100) * 100
    setQty(String(v))
  }

  const submit = async () => {
    if (!q) return
    const n = parseInt(qty, 10)
    if (!(n > 0)) { setMsg({ ok: false, text: '请输入委托数量' }); return }
    setBusy(true)
    try {
      const r = await api.order({ symbol: q.symbol, side, type: otype, price: otype === 'LIMIT' ? px : null, qty: n })
      const o = r.order
      setMsg({ ok: true, text: `委托已提交：${o.side} ${o.name} ${o.qty}股 @ ${o.price ?? '市价'}（${o.status}）${o.msg ? '，' + o.msg : ''}` })
      props.onDone()
    } catch (e: any) {
      setMsg({ ok: false, text: `委托失败：${e.message}` })
    } finally { setBusy(false) }
  }

  const step = (d: number) => { const v = (parseFloat(price) || q?.price || 0) + d; setPrice(v.toFixed(2)) }

  const cancel = async (oid: number) => {
    try { await api.cancel(oid); props.onDone() } catch (e: any) { setMsg({ ok: false, text: `撤单失败：${e.message}` }) }
  }

  const open = props.orders.filter((o) => ['已报', '部成', '暂存'].includes(o.status))
  const reg = props.reg

  if (props.collapsed) {
    return (
      <div className="bottom collapsed">
        <div className="tabs"><div className="tabbar">
          <div onClick={() => props.setCollapsed(false)}>▲ 展开交易面板 (F12)</div><div className="grow" />
          {account && <div className="label">总资产 <span className="yellow num">{fmt.p(account.equity)}</span>　盈亏 <span className={`num ${account.total_pnl >= 0 ? 'up' : 'down'}`}>{fmt.p(account.total_pnl)}</span></div>}
        </div></div>
      </div>
    )
  }

  return (
    <div className="bottom">
      <div className="ticket">
        <div className="row" style={{ gap: 0 }}>
          <button className="go buy" style={{ flex: 1, height: 22, fontSize: 12, opacity: side === 'BUY' ? 1 : 0.45 }} onClick={() => props.setSide('BUY')}>买入 F1</button>
          <button className="go sell" style={{ flex: 1, height: 22, fontSize: 12, opacity: side === 'SELL' ? 1 : 0.45 }} onClick={() => props.setSide('SELL')}>卖出 F2</button>
        </div>
        <div className="row"><label>证券</label><span className="yellow">{q?.code} {q?.name}</span><span className="dim">{q?.board_cn}</span></div>
        <div className="row"><label>报价方式</label>
          <select value={otype} onChange={(e) => setOtype(e.target.value)}>
            {(q?.order_types ?? ['LIMIT']).map((t) => <option key={t} value={t}>{OT[t] ?? t}</option>)}
          </select>
        </div>
        <div className="row"><label>{side === 'BUY' ? '买入价格' : '卖出价格'}</label>
          <input className="num" value={otype === 'LIMIT' ? price : '市价'} disabled={otype !== 'LIMIT'} onChange={(e) => setPrice(e.target.value)} />
          <button onClick={() => step(-0.01)} style={{ width: 22 }}>-</button><button onClick={() => step(0.01)} style={{ width: 22 }}>+</button>
        </div>
        <div className="row"><label>{side === 'BUY' ? '可买(股)' : '可卖(股)'}</label>
          <span className="num yellow">{side === 'BUY' ? maxBuy : maxSell}</span>
          {side === 'SELL' && pos && pos.locked > 0 && <span className="dim">今买 {pos.locked} 股 T+1 锁定</span>}
        </div>
        <div className="row"><label>{side === 'BUY' ? '买入数量' : '卖出数量'}</label>
          <input className="num" value={qty} onChange={(e) => setQty(e.target.value.replace(/[^0-9]/g, ''))} onKeyDown={(e) => e.key === 'Enter' && submit()} />
        </div>
        <div className="qbtns">
          {[['全部', 1], ['1/2', 0.5], ['1/3', 1 / 3], ['1/4', 0.25]].map(([t, f]) => <button key={t as string} onClick={() => setFrac(f as number)}>{t}</button>)}
        </div>
        <button className={`go ${side === 'BUY' ? 'buy' : 'sell'}`} disabled={busy} onClick={submit}>{side === 'BUY' ? '买 入' : '卖 出'}</button>
        <div className={`hint ${msg && !msg.ok ? 'err' : ''}`}>{msg ? msg.text : `每手 ${lot} 股，限价须在涨跌停与价格笼子内`}</div>
      </div>
      <div className="tabs">
        <div className="tabbar">
          {[['pos', '持仓'], ['open', `撤单 F3 (${open.length})`], ['orders', '当日委托'], ['fills', '当日成交'], ['funds', '资金'], ['reg', `监管${reg && reg.user.level >= 0 ? ' ⚠' : ''}`]].map(([k, t]) => (
            <div key={k} className={tab === k ? 'on' : ''} onClick={() => props.setTab(k)}>{t}</div>
          ))}
          <div className="grow" />
          {tab === 'open' && open.length > 0 && <div onClick={async () => { await api.cancelAll(); props.onDone() }}>全撤</div>}
          <div onClick={() => props.setCollapsed(true)}>▼ 收起</div>
        </div>
        <div className="body num">
          {tab === 'pos' && (
            <table className="grid">
              <thead><tr><th className="l">证券代码</th><th className="l">证券名称</th><th>股票余额</th><th>可用余额</th><th>今买锁定</th><th>冻结</th><th>成本价</th><th>市价</th><th>市值</th><th>浮动盈亏</th><th>盈亏比例</th><th>当日盈亏</th></tr></thead>
              <tbody>
                {(account?.positions ?? []).map((p) => (
                  <tr key={p.symbol} onDoubleClick={() => props.onPickSymbol(p.symbol)}>
                    <td className="l">{p.symbol.slice(2)}</td><td className="l">{p.name}</td><td>{p.total}</td><td>{p.sellable}</td>
                    <td className="dim">{p.locked}</td><td>{p.frozen}</td><td>{p.cost.toFixed(3)}</td><td>{p.price.toFixed(2)}</td>
                    <td>{fmt.p(p.value)}</td><td className={p.pnl >= 0 ? 'up' : 'down'}>{fmt.p(p.pnl)}</td>
                    <td className={p.pnl_pct >= 0 ? 'up' : 'down'}>{p.pnl_pct.toFixed(2)}%</td><td className={p.today_pnl >= 0 ? 'up' : 'down'}>{fmt.p(p.today_pnl)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {(tab === 'open' || tab === 'orders') && (
            <table className="grid">
              <thead><tr><th className="l">委托时间</th><th className="l">证券名称</th><th className="l">操作</th><th className="l">报价方式</th><th>委托价格</th><th>委托数量</th><th>成交数量</th><th>成交均价</th><th>排队前方(手)</th><th className="l">状态</th><th /></tr></thead>
              <tbody>
                {(tab === 'open' ? open : props.orders).map((o) => (
                  <tr key={o.oid}>
                    <td className="l">{o.time}</td><td className="l">{o.name}</td>
                    <td className={`l ${o.side === '买入' ? 'up' : 'down'}`}>{o.side}</td><td className="l dim">{o.otype_cn}</td>
                    <td>{o.price === null ? '--' : o.price.toFixed(2)}</td><td>{o.qty}</td><td>{o.filled}</td>
                    <td>{o.avg_price ? o.avg_price.toFixed(3) : '--'}</td><td className="dim">{o.queue_ahead ?? '--'}</td>
                    <td className="l">{o.status}{o.msg ? <span className="dim">（{o.msg}）</span> : null}</td>
                    <td>{['已报', '部成', '暂存'].includes(o.status) && <button onClick={() => cancel(o.oid)}>撤单</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {tab === 'fills' && (
            <table className="grid">
              <thead><tr><th className="l">成交时间</th><th className="l">证券名称</th><th className="l">操作</th><th>成交价格</th><th>成交数量</th><th>成交金额</th><th>费用</th></tr></thead>
              <tbody>
                {props.fills.map((f, i) => (
                  <tr key={i}><td className="l">{f.date.slice(5)} {f.time}</td><td className="l">{f.name}</td><td className={`l ${f.side === '买入' ? 'up' : 'down'}`}>{f.side}</td>
                    <td>{f.price.toFixed(2)}</td><td>{f.qty}</td><td>{fmt.p(f.amount)}</td><td>{fmt.p(f.fee)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {tab === 'funds' && account && (
            <div className="acct-sum" style={{ flexWrap: 'wrap', lineHeight: '22px' }}>
              <span>总资产<b>{fmt.p(account.equity)}</b></span><span>可用资金<b>{fmt.p(account.available)}</b></span>
              <span>冻结资金<b>{fmt.p(account.frozen)}</b></span><span>股票市值<b>{fmt.p(account.market_value)}</b></span>
              <span>累计盈亏<b className={account.total_pnl >= 0 ? 'up' : 'down'}>{fmt.p(account.total_pnl)}</b></span>
              <span>累计费用<b>{fmt.p(account.fees)}</b></span><span>初始资金<b>{fmt.p(account.initial)}</b></span>
              <span className="dim">费率：佣金万2.5(最低5元)、卖出印花税0.05%、过户费0.001%</span>
            </div>
          )}
          {tab === 'reg' && reg && (
            <div style={{ padding: '4px 10px', lineHeight: '20px' }}>
              <div>本账户监管状态：{reg.user.level < 0 ? <span className="up" style={{ color: '#4caf50' }}>正常</span> : <span className={`badge l${reg.user.level}`}>{reg.user.measure}</span>}
                {reg.user.restricted.map((r) => <span key={r.symbol} className="badge l3">{r.name} 限制交易至第{r.until_day}日</span>)}</div>
              {reg.user.cases.length === 0 && <div className="dim">暂无异常交易记录。监控标准见“监管中心”。</div>}
              {reg.user.cases.slice().reverse().map((c) => (
                <div key={c.id}><span className="dim">{c.date} {c.time}</span> {c.name} <span className="yellow">{c.kind}</span> — {c.detail} <span className={`badge l${Math.max(0, c.level)}`}>{c.measure}</span> <span className="dim">{c.basis}</span></div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
