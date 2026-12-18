import { useCallback, useEffect, useRef, useState } from 'react'
import { api, fmt } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { isStaticBrowserMode } from '../workerClient'

interface LQ {
  symbol: string; name: string; last: number; prev_close: number; open: number; high: number; low: number; time: string
  bids: { price: number; vol: number }[]; asks: { price: number; vol: number }[]; up: number; dn: number; pct: number
  in_session: boolean; age_sec: number
}
interface LiveState {
  enabled: boolean; note: string
  account: { cash: number; free_cash: number; market_value: number; equity: number; initial: number; total_pnl: number; trade_date: string | null
    positions: { symbol: string; name: string; qty: number; sellable: number; today_bought: number; cost: number; price: number; market_value: number; pnl: number }[] }
  orders: { oid: number; symbol: string; name: string; side: string; price: number; qty: number; filled: number; status: string; time: string; date: string }[]
  fills: { time: string; date: string; name: string; side: string; price: number; qty: number; amount: number; fee: number }[]
}

/** 网页版：用 <script> 加载腾讯实时行情（避开跨域），把原始文本交给模拟内核解析 */
function loadQt(syms: string[]): Promise<string> {
  return new Promise((resolve) => {
    const s = document.createElement('script')
    s.charset = 'gbk'
    s.src = `https://qt.gtimg.cn/q=${syms.join(',')}&_=${Date.now()}`
    const done = () => {
      const w = window as any
      const raw = syms.map((x) => (typeof w[`v_${x}`] === 'string' ? `v_${x}="${w[`v_${x}`]}";` : '')).join('')
      s.remove()
      resolve(raw)
    }
    s.onload = done
    s.onerror = () => { s.remove(); resolve('') }
    document.head.appendChild(s)
  })
}

const fmtT = (t: string) => (t && t.length >= 14 ? `${t.slice(8, 10)}:${t.slice(10, 12)}:${t.slice(12, 14)}` : '--')

/** 实盘交易：真实五档 + 本地扣减可用量撮合（纸面交易），独立的实盘模拟账户 */
export function LiveWin() {
  const { sym, toast, alert } = useSim()
  const [code, setCode] = useState(sym && !sym.startsWith('us') ? sym : 'sh600519')
  const [q, setQ] = useState<LQ | null>(null)
  const [st, setSt] = useState<LiveState | null>(null)
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('100')
  const [err, setErr] = useState('')
  const staticMode = isStaticBrowserMode()
  const busy = useRef(false)

  const refresh = useCallback(async () => {
    if (busy.current) return
    busy.current = true
    try {
      if (staticMode) {
        const held = (st?.account.positions ?? []).map((p) => p.symbol)
        const raw = await loadQt(Array.from(new Set([code, ...held])))
        if (raw) await api.x('live', { action: 'ingest', raw }, true)
      }
      const quote = await api.x<LQ | null>('live', { action: 'quote', symbol: code })
      setQ(quote)
      setErr(quote ? '' : '取不到实时行情（请检查网络或代码）')
      setSt(await api.x<LiveState>('live', { action: 'status' }))
    } catch (e: any) {
      setErr(String(e?.message ?? e))
    } finally {
      busy.current = false
    }
  }, [code, staticMode, st?.account.positions])

  useEffect(() => {
    refresh()
    const t = setInterval(refresh, 3000)
    return () => clearInterval(t)
  }, [code])                                     // eslint-disable-line react-hooks/exhaustive-deps

  const order = async (side: 'BUY' | 'SELL') => {
    const p = parseFloat(price || String(side === 'BUY' ? q?.asks[0]?.price ?? q?.last : q?.bids[0]?.price ?? q?.last))
    try {
      const r = await api.x<any>('live', { action: 'order', symbol: code, side, price: p, qty: parseInt(qty, 10) }, true)
      if (r && r.ok === false) throw new Error(r.err)
      toast('ok', side === 'BUY' ? '实盘买入委托已提交' : '实盘卖出委托已提交', `${r.order?.name ?? code} ${qty}股 @ ${p.toFixed(2)}，${r.order?.status ?? ''}`)
      refresh()
    } catch (e: any) {
      await alert(<><div>委托失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    }
  }
  const cancel = async (oid: number) => {
    try {
      const r = await api.x<any>('live', { action: 'cancel', oid }, true)
      if (r && r.ok === false) throw new Error(r.err)
      refresh()
    } catch (e: any) {
      await alert(<><div>撤单失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    }
  }

  const a = st?.account
  return (
    <div className="w-stack">
      <div className="rc-head">
        <b>实盘交易</b>
        <span className="tag red">真实行情</span>
        <span className="w-dim">{st?.note ?? '真实五档 + 本地扣减可用量撮合（纸面交易，不影响真实市场）'}</span>
      </div>
      <div className="w-cols">
        <div className="w-col">
          <Group title="真实五档" extra={q ? <span className="w-dim">{fmtT(q.time)} · {q.in_session ? '连续竞价中' : '非交易时段（委托挂单，开盘后按真实价格撮合）'}</span> : null}>
            <div className="live-hd">
              <input value={code} onChange={(e) => setCode(e.target.value.trim().toLowerCase())} placeholder="sh600519" style={{ width: 110 }} />
              {q && <b>{q.name}</b>}
              {q && <b className={`num ${q.last > q.prev_close ? 'up' : q.last < q.prev_close ? 'down' : ''}`}>{q.last.toFixed(2)} {fmt.pct(q.pct)}</b>}
              {q && <span className="w-dim num">涨停 {q.up.toFixed(2)} 跌停 {q.dn.toFixed(2)}</span>}
            </div>
            {err && <div className="st-bad">{err}</div>}
            {q && (
              <table className="dt num live-book">
                <tbody>
                  {[...q.asks].reverse().map((l, i) => (
                    <tr key={`a${i}`} className="open" onClick={() => setPrice(l.price.toFixed(2))}><td className="l">卖{q.asks.length - i}</td><td className={l.price > q.prev_close ? 'up' : 'down'}>{l.price.toFixed(2)}</td><td>{l.vol}</td></tr>
                  ))}
                  <tr><td colSpan={3} style={{ borderTop: '1px solid #ccc' }} /></tr>
                  {q.bids.map((l, i) => (
                    <tr key={`b${i}`} className="open" onClick={() => setPrice(l.price.toFixed(2))}><td className="l">买{i + 1}</td><td className={l.price > q.prev_close ? 'up' : 'down'}>{l.price.toFixed(2)}</td><td>{l.vol}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="live-form">
              <label>价格 <input value={price} onChange={(e) => setPrice(e.target.value)} placeholder={q ? q.last.toFixed(2) : ''} style={{ width: 80 }} /></label>
              <label>数量 <input value={qty} onChange={(e) => setQty(e.target.value)} style={{ width: 80 }} /></label>
              <button className="btn btn-buy" onClick={() => order('BUY')}>买入</button>
              <button className="btn btn-sell" onClick={() => order('SELL')}>卖出</button>
            </div>
          </Group>
        </div>
        <div className="w-col">
          <Group title="实盘模拟账户" extra={a?.trade_date ? <span className="w-dim">交易日 {a.trade_date}</span> : null}>
            {a && (
              <div className="kv num" style={{ gridTemplateColumns: 'repeat(4, minmax(0,1fr))' }}>
                <div className="kv-i"><span className="kv-k">总资产</span><span className="kv-v">{fmt.cash(a.equity)}</span></div>
                <div className="kv-i"><span className="kv-k">可用</span><span className="kv-v">{fmt.cash(a.free_cash)}</span></div>
                <div className="kv-i"><span className="kv-k">市值</span><span className="kv-v">{fmt.cash(a.market_value)}</span></div>
                <div className="kv-i"><span className="kv-k">盈亏</span><span className={`kv-v ${a.total_pnl > 0 ? 'up' : a.total_pnl < 0 ? 'down' : ''}`}>{fmt.cash(a.total_pnl)}</span></div>
              </div>
            )}
            <table className="dt num">
              <thead><tr><th className="l">股票</th><th>持仓</th><th>可卖</th><th>成本</th><th>现价</th><th>盈亏</th></tr></thead>
              <tbody>
                {(a?.positions ?? []).map((p) => (
                  <tr key={p.symbol} className="open" onClick={() => setCode(p.symbol)}>
                    <td className="l">{p.name}</td><td>{p.qty}</td><td>{p.sellable}</td><td>{p.cost.toFixed(3)}</td><td>{p.price.toFixed(2)}</td>
                    <td className={p.pnl > 0 ? 'up' : p.pnl < 0 ? 'down' : ''}>{fmt.cash(p.pnl)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Group>
          <Group title="委托">
            <table className="dt num">
              <thead><tr><th className="l">时间</th><th className="l">股票</th><th className="c">方向</th><th>价格</th><th>数量</th><th>成交</th><th className="l">状态</th><th /></tr></thead>
              <tbody>
                {(st?.orders ?? []).slice(0, 30).map((o) => (
                  <tr key={o.oid}>
                    <td className="l">{o.time}</td><td className="l">{o.name}</td>
                    <td className={`c ${o.side === '买入' ? 'up' : 'down'}`}>{o.side}</td>
                    <td>{o.price.toFixed(2)}</td><td>{o.qty}</td><td>{o.filled}</td><td className="l">{o.status}</td>
                    <td>{(o.status === '已报' || o.status === '部成') && <button className="btn" onClick={() => cancel(o.oid)}>撤单</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Group>
        </div>
      </div>
      <div className="w-dim">规则：T+1 按真实交易日；涨跌停取交易所价格；同一行情快照中已被你成交的数量本地扣减，不会重复成交；未成交部分在之后行情价格穿越时成交。</div>
    </div>
  )
}
