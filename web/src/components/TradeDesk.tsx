import { useEffect, useState } from 'react'
import { api, fmt, ORDER_TYPE_CN, sgn, type OrderType } from '../api'
import { isOpenOrder, useSim } from '../store'

type SubTab = 'pos' | 'orders' | 'fills' | 'reg'

export function TradeDesk() {
  const { sym, quote, account, orders, fills, reg, workbench, draftPrice, draftSide, setSym, refreshTrading, toast } = useSim()
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [otype, setOtype] = useState<OrderType>('LIMIT')
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('')
  const [busy, setBusy] = useState(false)
  const [sub, setSub] = useState<SubTab>('pos')

  useEffect(() => {
    setSide(draftSide)
  }, [draftSide])

  useEffect(() => {
    if (draftPrice !== null) setPrice(draftPrice.toFixed(2))
  }, [draftPrice])

  useEffect(() => {
    if (quote && price === '') {
      const defP = side === 'BUY' ? (quote.asks?.[0]?.price ?? quote.price) : (quote.bids?.[0]?.price ?? quote.price)
      if (defP) setPrice(defP.toFixed(2))
    }
  }, [quote?.symbol])

  // Reset price when switching symbol
  useEffect(() => {
    if (quote?.price) setPrice(quote.price.toFixed(2))
    setOtype('LIMIT')
    setQty('')
  }, [sym])

  const isUS = quote?.currency === 'USD'
  const fx = quote?.fx_rate ?? 1.0
  const lot = quote?.lot ?? 100
  const pos = account?.positions.find((p) => p.symbol === sym)
  const numPrice = Number(price) || quote?.price || 0
  const maxBuy = numPrice > 0 && account ? Math.floor((account.available * 0.998) / (numPrice * fx) / (isUS ? 1 : 100)) * (isUS ? 1 : 100) : 0
  const maxSell = pos?.sellable ?? 0
  const maxQ = side === 'BUY' ? maxBuy : maxSell
  const numQty = Math.max(0, Math.floor(Number(qty) || 0))
  const estCNY = numPrice * numQty * fx

  const applyFrac = (f: number) => {
    if (maxQ <= 0) return setQty('0')
    let q = isUS ? Math.floor(maxQ * f) : Math.floor((maxQ * f) / 100) * 100
    if (side === 'BUY' && quote?.board === 'STAR' && q > 0 && q < 200) q = Math.min(maxQ, 200)
    if (side === 'SELL' && f === 1) q = maxSell
    setQty(String(Math.max(0, q)))
  }

  const stepPrice = (d: number) => {
    const p = Math.max(0.01, (Number(price) || quote?.price || 1) + d)
    setPrice(p.toFixed(2))
  }

  // Pre-trade compliance nudge (e.g. Public fund selling below 80% floor or >10% single stock)
  let preWarn: string | null = null
  if (workbench && quote && numQty > 0) {
    const eq = Math.max(1, workbench.derivatives.net_equity)
    if (workbench.role.id === 'public_fund') {
      const floor = workbench.role.public_fund_style === 'mixed' ? 60 : 80
      const curPct = workbench.compliance.stock_pct
      if (side === 'SELL' && curPct - (estCNY / eq) * 100 < floor) {
        preWarn = `公募合规提醒：此笔卖出后股票仓位将跌破 ${floor}% 法规底线，建议改用「工具箱」股指期货做空对冲！`
      } else if (side === 'BUY' && ((pos?.value ?? 0) + estCNY) / eq * 100 > 10) {
        preWarn = `双十红线提醒：买入后 ${quote.name} 占比将超基金净值 10% 上限。`
      }
    }
    if (quote.surveillance && quote.surveillance.level >= 2 && side === 'BUY') {
      preWarn = `监管警示：${quote.name} 处于 Lv.${quote.surveillance.level} 重点监控，随时可能触发停牌核查。`
    }
  }

  const submit = async () => {
    if (!quote || numQty <= 0) return toast('warn', '请输入委托数量')
    setBusy(true)
    try {
      const r = await api.order({
        symbol: sym,
        side,
        type: otype,
        price: otype === 'LIMIT' ? Number(price) : null,
        qty: numQty,
      })
      toast(side === 'BUY' ? 'buy' : 'sell', `${side === 'BUY' ? '买入' : '卖出'}委托已提交`, r.order?.msg || `${quote.name} ${numQty}股`)
      setQty('')
      refreshTrading()
    } catch (e: any) {
      toast('error', '下单被拒', e?.message ?? String(e))
    } finally {
      setBusy(false)
    }
  }

  const openOrders = orders.filter(isOpenOrder)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Clean Order Ticket */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">
            {quote?.name || sym}
            <span className="muted num" style={{ fontWeight: 500 }}>{quote?.code}</span>
          </span>
          <span className={`badge ${isUS ? 'ok' : 'info'}`}>
            {isUS ? '美股 T+0 · 1股起' : `${quote?.board_cn || 'A股'} · T+1 · ${lot}股起`}
          </span>
        </div>

        <div className="seg-2">
          <button className={`buy ${side === 'BUY' ? 'on' : ''}`} onClick={() => setSide('BUY')}>买入 BUY</button>
          <button className={`sell ${side === 'SELL' ? 'on' : ''}`} onClick={() => setSide('SELL')}>卖出 SELL</button>
        </div>

        <div className="field-row">
          <div className="field-lbl">
            <span>委托方式</span>
            <span className="muted">{quote?.exchange || 'SH'} 规则</span>
          </div>
          <div className="input-grp">
            <select value={otype} onChange={(e) => setOtype(e.target.value as OrderType)}>
              {(quote?.order_types || ['LIMIT']).map((t) => (
                <option key={t} value={t}>{ORDER_TYPE_CN[t] || t}</option>
              ))}
            </select>
          </div>
        </div>

        {otype === 'LIMIT' && (
          <div className="field-row">
            <div className="field-lbl">
              <span>委托价格 ({isUS ? 'USD $' : 'CNY ¥'})</span>
              <span className="num muted">
                <button className="down" onClick={() => quote && setPrice(quote.dn_limit.toFixed(2))}>跌停 {fmt.p(quote?.dn_limit)}</button>
                {' / '}
                <button className="up" onClick={() => quote && setPrice(quote.up_limit.toFixed(2))}>涨停 {fmt.p(quote?.up_limit)}</button>
              </span>
            </div>
            <div className="input-grp">
              <button className="step-btn" onClick={() => stepPrice(-0.01)}>−</button>
              <input className="num" value={price} onChange={(e) => setPrice(e.target.value)} inputMode="decimal" />
              <button className="step-btn" onClick={() => stepPrice(0.01)}>+</button>
            </div>
          </div>
        )}

        <div className="field-row">
          <div className="field-lbl">
            <span>委托数量 (股)</span>
            <span className="num muted">可{side === 'BUY' ? '买' : '卖'} <b>{fmt.int(maxQ)}</b> 股</span>
          </div>
          <div className="input-grp">
            <button className="step-btn" onClick={() => setQty(String(Math.max(0, numQty - lot)))}>−</button>
            <input className="num" value={qty} onChange={(e) => setQty(e.target.value)} placeholder={`最小 ${lot} 股`} inputMode="numeric" />
            <button className="step-btn" onClick={() => setQty(String(numQty + lot))}>+</button>
          </div>
          <div className="quick-fracs">
            {([['1/4', 0.25], ['1/2', 0.5], ['3/4', 0.75], ['全仓', 1]] as [string, number][]).map(([l, f]) => (
              <button key={l} className="qbtn" onClick={() => applyFrac(f)}>{l}</button>
            ))}
          </div>
        </div>

        <div className="field-lbl num" style={{ paddingTop: 2 }}>
          <span>预估折合人民币</span>
          <b>¥{fmt.cash(estCNY)}</b>
        </div>

        {preWarn && <div className="alert-box warn">{preWarn}</div>}

        <button className={`btn-primary ${side === 'BUY' ? 'buy' : 'sell'}`} disabled={busy || quote?.suspended} onClick={submit}>
          {quote?.suspended ? '停牌核查中不可交易' : `${side === 'BUY' ? '确认买入' : '确认卖出'} ${quote?.name || ''}`}
        </button>
      </div>

      {/* Positions / Orders / Fills / Regulation Tabs */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="deck-head" style={{ padding: '0 8px' }}>
          <div className="tab-row">
            <button className={`ctab ${sub === 'pos' ? 'on' : ''}`} onClick={() => setSub('pos')}>
              持仓 ({account?.positions.filter((p) => p.total > 0).length ?? 0})
            </button>
            <button className={`ctab ${sub === 'orders' ? 'on' : ''}`} onClick={() => setSub('orders')}>
              委托 ({openOrders.length})
            </button>
            <button className={`ctab ${sub === 'fills' ? 'on' : ''}`} onClick={() => setSub('fills')}>
              成交 ({fills.length})
            </button>
            <button className={`ctab ${sub === 'reg' ? 'on' : ''}`} onClick={() => setSub('reg')}>
              监管 {reg && reg.user.level >= 0 ? '!' : ''}
            </button>
          </div>
          {sub === 'orders' && openOrders.length > 0 && (
            <button
              className="btn-sm danger"
              onClick={() => api.cancelAll().then(() => { toast('info', '已撤回全部可撤委托'); refreshTrading() })}
            >
              全撤
            </button>
          )}
        </div>

        <div style={{ padding: '6px 8px', maxHeight: 340, overflowY: 'auto' }}>
          {sub === 'pos' && (
            <table className="tbl">
              <thead>
                <tr><th>标的</th><th className="r">持仓/可卖</th><th className="r">现价/成本</th><th className="r">浮动盈亏</th></tr>
              </thead>
              <tbody>
                {(account?.positions || []).filter((p) => p.total > 0).map((p) => (
                  <tr key={p.symbol} style={{ cursor: 'pointer' }} onClick={() => setSym(p.symbol)}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{p.name} {p.t0 && <span className="btag t0">T0</span>}</div>
                      <div className="muted num" style={{ fontSize: 10.5 }}>市值 ¥{fmt.big(p.value, 1)}</div>
                    </td>
                    <td className="r num">
                      <div>{fmt.int(p.total)}</div>
                      <div className="muted" style={{ fontSize: 10.5 }}>{fmt.int(p.sellable)}</div>
                    </td>
                    <td className="r num">
                      <div>{p.currency === 'USD' ? '$' : ''}{fmt.p(p.price)}</div>
                      <div className="muted" style={{ fontSize: 10.5 }}>{fmt.p(p.cost)}</div>
                    </td>
                    <td className={`r num ${sgn(p.pnl)}`}>
                      <div>{fmt.money(p.pnl, 1)}</div>
                      <div style={{ fontSize: 10.5 }}>{fmt.pct(p.pnl_pct)}</div>
                    </td>
                  </tr>
                ))}
                {!(account?.positions?.some((p) => p.total > 0)) && (
                  <tr><td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 18 }}>当前空仓</td></tr>
                )}
              </tbody>
            </table>
          )}

          {sub === 'orders' && (
            <table className="tbl">
              <thead>
                <tr><th>标的/方向</th><th className="r">价/量</th><th className="r">状态/排队</th><th className="r">操作</th></tr>
              </thead>
              <tbody>
                {orders.slice(0, 30).map((o) => (
                  <tr key={o.oid}>
                    <td>
                      <div style={{ fontWeight: 600 }}>
                        <span className={o.side === '买入' ? 'up' : 'down'}>{o.side}</span> {o.name}
                      </div>
                      <div className="muted num" style={{ fontSize: 10.5 }}>{o.time} · {o.otype_cn}</div>
                    </td>
                    <td className="r num">
                      <div>{o.price ? fmt.p(o.price) : '市价'}</div>
                      <div className="muted" style={{ fontSize: 10.5 }}>{o.filled}/{o.qty}</div>
                    </td>
                    <td className="r">
                      <span className={`badge ${o.status === '已成' ? 'ok' : o.status === '废单' ? 'danger' : 'info'}`}>{o.status}</span>
                      {o.queue_ahead !== null && (
                        <div className="muted num" style={{ fontSize: 10 }}>前排 {o.queue_ahead}</div>
                      )}
                    </td>
                    <td className="r">
                      {isOpenOrder(o) && (
                        <button
                          className="btn-sm danger"
                          onClick={() => api.cancel(o.oid).then(() => { toast('info', '撤单成功'); refreshTrading() }).catch((e) => toast('error', '撤单失败', e.message))}
                        >
                          撤
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {orders.length === 0 && (
                  <tr><td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 18 }}>今日暂无委托</td></tr>
                )}
              </tbody>
            </table>
          )}

          {sub === 'fills' && (
            <table className="tbl">
              <thead>
                <tr><th>时间/标的</th><th className="r">成交价</th><th className="r">数量</th><th className="r">费用</th></tr>
              </thead>
              <tbody>
                {fills.slice(0, 40).map((f, i) => (
                  <tr key={i}>
                    <td>
                      <div><span className={f.side === '买入' ? 'up' : 'down'}>{f.side}</span> <b>{f.name}</b></div>
                      <div className="muted num" style={{ fontSize: 10.5 }}>{f.time}</div>
                    </td>
                    <td className="r num">{fmt.p(f.price)}</td>
                    <td className="r num">{fmt.int(f.qty)}</td>
                    <td className="r num muted">{fmt.p(f.fee)}</td>
                  </tr>
                ))}
                {fills.length === 0 && (
                  <tr><td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 18 }}>暂无成交记录</td></tr>
                )}
              </tbody>
            </table>
          )}

          {sub === 'reg' && reg && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div className={`alert-box ${reg.user.level >= 1 ? 'danger' : reg.user.level === 0 ? 'warn' : 'info'}`}>
                当前账户监管措施：<b>{reg.user.measure || '无异常记录（合规良好）'}</b>
              </div>
              {reg.user.cases.map((c, i) => (
                <div key={i} className="chk-item breach">
                  <div className="chk-top"><b>{c.name} · {c.kind}</b><span className="num muted">{c.date} {c.time}</span></div>
                  <div className="chk-hint">{c.detail}（措施：{c.measure}）</div>
                </div>
              ))}
              {reg.user.cases.length === 0 && <div className="muted" style={{ textAlign: 'center', padding: 10 }}>无账户异常交易记录</div>}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
