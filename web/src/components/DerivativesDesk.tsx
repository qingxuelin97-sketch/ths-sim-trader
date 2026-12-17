import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { useSim } from '../store'

export function DerivativesDesk() {
  const { sym, quote, workbench, setRoleHallOpen, refreshTrading, toast } = useSim()
  const [futQty, setFutQty] = useState('1')
  const [optUnd, setOptUnd] = useState('sh000300')
  const [optKind, setOptKind] = useState<'PUT' | 'CALL'>('PUT')
  const [optRatio, setOptRatio] = useState('0.95')
  const [optQty, setOptQty] = useState('2')
  const [marginAmt, setMarginAmt] = useState('1000000')
  const [shortQty, setShortQty] = useState('100')
  const [sleeveAmt, setSleeveAmt] = useState('5000000')
  const [blockQty, setBlockQty] = useState('20000')

  if (!workbench) return <div className="muted" style={{ padding: 20 }}>正在加载衍生品工具箱…</div>

  const { derivatives: d, role } = workbench
  const has = (t: string) => role.unlocked_tools.includes(t)

  const exec = async (payload: Record<string, unknown>, okTitle: string) => {
    try {
      const r = await api.derivAction(payload)
      toast('ok', okTitle, r?.msg || '')
      refreshTrading()
    } catch (e: any) {
      toast('error', '操作受限', e?.message ?? String(e))
    }
  }

  const LockTag = ({ tool }: { tool: string }) =>
    has(tool)
      ? <span className="badge ok">已解锁</span>
      : <button className="badge warn" onClick={() => setRoleHallOpen(true)}>🔒 升级资金/角色解锁</button>

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Portfolio Risk & Exposure Summary */}
      <div className="kpi-grid cols-3">
        <div className="kpi"><span className="k">净敞口</span><span className="v num">{d.net_exposure_pct}%</span></div>
        <div className="kpi"><span className="k">对冲比例</span><span className="v num">{d.hedge_ratio_pct}%</span></div>
        <div className="kpi">
          <span className="k">工具息费净额</span>
          <span className={`v num ${sgn(d.yield_earned - d.interest_paid)}`}>
            {fmt.money(d.yield_earned - d.interest_paid, 1)}
          </span>
        </div>
      </div>

      {/* 1. Index Futures (IF / IC / IM / ES) */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">股指期货 (IF / IC / IM / ES)</span>
          <LockTag tool="index_futures" />
        </div>
        <div className="field-lbl">
          <span>做空对冲大盘下跌，或做多贴水替代现货补仓</span>
          <span className="num">手数 <input value={futQty} onChange={(e) => setFutQty(e.target.value)} style={{ width: 42, textAlign: 'center', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 4 }} /></span>
        </div>
        <table className="tbl">
          <thead><tr><th>合约</th><th className="r">现价/基差</th><th className="r">持仓/浮盈</th><th className="r">交易</th></tr></thead>
          <tbody>
            {d.futures.map((f) => (
              <tr key={f.code}>
                <td>
                  <b>{f.code}</b>
                  <div className="muted" style={{ fontSize: 10 }}>
                    {({ IF: '沪深300', IC: '中盘深证', IM: '双创成长', ES: '标普500' } as Record<string, string>)[f.code] || f.name}
                  </div>
                </td>
                <td className="r num">
                  <div>{fmt.p(f.price)}</div>
                  <div className={`muted ${sgn(f.basis_pct)}`} style={{ fontSize: 10 }}>{fmt.pct(f.basis_pct)}</div>
                </td>
                <td className="r num">
                  <div>{f.qty > 0 ? `多${f.qty}` : f.qty < 0 ? `空${Math.abs(f.qty)}` : '0'}</div>
                  <div className={sgn(f.unrealized_pnl)} style={{ fontSize: 10 }}>{fmt.money(f.unrealized_pnl, 1)}</div>
                </td>
                <td className="r">
                  <div style={{ display: 'flex', gap: 3, justifyContent: 'flex-end' }}>
                    <button
                      className="btn-sm up"
                      disabled={!has('index_futures')}
                      onClick={() => exec({ action: 'future', code: f.code, side: 'BUY', qty: Number(futQty) || 1 }, `做多 ${f.code} ${futQty}手`)}
                    >
                      多
                    </button>
                    <button
                      className="btn-sm down"
                      disabled={!has('index_futures')}
                      onClick={() => exec({ action: 'future', code: f.code, side: 'SELL', qty: Number(futQty) || 1 }, `做空 ${f.code} ${futQty}手`)}
                    >
                      空
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 2. Black-Scholes Options */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">黑天鹅期权 (Black-Scholes 实时定价)</span>
          <LockTag tool="options" />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 82px 72px 58px', gap: 5 }}>
          <select value={optUnd} onChange={(e) => setOptUnd(e.target.value)} style={{ height: 28, background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5, padding: '0 6px', fontSize: 11.5 }}>
            <option value="sh000300">沪深300</option>
            <option value="usSPX">标普500</option>
            <option value={sym}>{quote?.name || sym}</option>
          </select>
          <select value={optKind} onChange={(e) => setOptKind(e.target.value as any)} style={{ height: 28, background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5, padding: '0 4px', fontSize: 11.5 }}>
            <option value="PUT">PUT 看跌</option>
            <option value="CALL">CALL 看涨</option>
          </select>
          <select value={optRatio} onChange={(e) => setOptRatio(e.target.value)} style={{ height: 28, background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5, padding: '0 4px', fontSize: 11.5 }}>
            <option value="0.90">90% 虚值</option>
            <option value="0.95">95% 保护</option>
            <option value="1.00">100% 平值</option>
            <option value="1.05">105% 虚值</option>
          </select>
          <input value={optQty} onChange={(e) => setOptQty(e.target.value)} className="num" style={{ height: 28, textAlign: 'center', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }} title="张数" />
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            className="btn-sm up" style={{ flex: 1 }} disabled={!has('options')}
            onClick={() => exec({ action: 'option', underlying: optUnd, kind: optKind, strike_ratio: Number(optRatio), qty: Math.abs(Number(optQty) || 1), days: 20 }, `买入 ${optKind} 保险期权`)}
          >
            买入权利仓 (+{optQty}张)
          </button>
          <button
            className="btn-sm down" style={{ flex: 1 }} disabled={!has('options')}
            onClick={() => exec({ action: 'option', underlying: optUnd, kind: optKind, strike_ratio: Number(optRatio), qty: -Math.abs(Number(optQty) || 1), days: 20 }, `卖出备兑/权利金期权`)}
          >
            卖出收权利金 (-{optQty}张)
          </button>
        </div>
        {d.options.length > 0 && (
          <table className="tbl">
            <thead><tr><th>合约</th><th className="r">行权/Delta</th><th className="r">张/余日</th><th className="r">浮盈</th></tr></thead>
            <tbody>
              {d.options.map((o) => (
                <tr key={o.oid}>
                  <td><b>{o.underlying}</b> <span className="badge info">{o.kind}</span></td>
                  <td className="r num">{o.strike} / {o.delta}</td>
                  <td className="r num">{o.qty} / {o.rem_days}d</td>
                  <td className={`r num ${sgn(o.pnl)}`}>{fmt.money(o.pnl, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* 3. Margin & Short Selling */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">融资融券两融 (年化6.8% / 130%强平)</span>
          <LockTag tool="margin_short" />
        </div>
        <div className="kpi-grid">
          <div className="kpi"><span className="k">当前融资负债</span><span className="v num">¥{fmt.big(d.margin_loan)}</span></div>
          <div className="kpi"><span className="k">维持担保比例</span><span className="v num">{d.maintenance_ratio ? `${d.maintenance_ratio}%` : '无负债'}</span></div>
        </div>
        <div style={{ display: 'flex', gap: 5 }}>
          <input value={marginAmt} onChange={(e) => setMarginAmt(e.target.value)} className="num" style={{ flex: 1, height: 28, padding: '0 8px', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }} />
          <button className="btn-sm up" disabled={!has('margin_short')} onClick={() => exec({ action: 'margin_borrow', amount: Number(marginAmt) }, '融资借入成功')}>融资融入</button>
          <button className="btn-sm" onClick={() => exec({ action: 'margin_repay', amount: Number(marginAmt) }, '融资归还成功')}>归还</button>
        </div>
        <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
          <span className="muted" style={{ fontSize: 11, whiteSpace: 'nowrap' }}>融券做空 {quote?.name || sym}:</span>
          <input value={shortQty} onChange={(e) => setShortQty(e.target.value)} className="num" style={{ width: 70, height: 28, textAlign: 'center', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }} />
          <button className="btn-sm down" disabled={!has('margin_short')} onClick={() => exec({ action: 'short_sell', symbol: sym, qty: Number(shortQty) }, `融券做空 ${quote?.name}`)}>融券卖空</button>
          <button className="btn-sm" onClick={() => exec({ action: 'cover_short', symbol: sym, qty: Number(shortQty) }, `买券还券平仓`)}>还券</button>
        </div>
        {d.shorts.length > 0 && (
          <table className="tbl">
            <thead><tr><th>空头标的</th><th className="r">股数</th><th className="r">均价/现价</th><th className="r">盈亏</th></tr></thead>
            <tbody>
              {d.shorts.map((sp) => (
                <tr key={sp.symbol}>
                  <td><b>{sp.name}</b></td>
                  <td className="r num">{fmt.int(sp.qty)}</td>
                  <td className="r num">{fmt.p(sp.avg_price)} / {fmt.p(sp.cur_price)}</td>
                  <td className={`r num ${sgn(sp.pnl)}`}>{fmt.money(sp.pnl, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* 4. Volatility-Reducing Sleeves (Repo / Bond / Convertible Bond) */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">降波固定收益 & 可转债配置</span>
          <LockTag tool="repo_bond" />
        </div>
        <div className="kpi-grid cols-3">
          <div className="kpi"><span className="k">逆回购(2.4%)</span><span className="v num">¥{fmt.big(d.repo_balance)}</span></div>
          <div className="kpi"><span className="k">高评级债(3.8%)</span><span className="v num">¥{fmt.big(d.bond_balance)}</span></div>
          <div className="kpi"><span className="k">可转债(攻守)</span><span className="v num">¥{fmt.big(d.cb_balance)}</span></div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <input value={sleeveAmt} onChange={(e) => setSleeveAmt(e.target.value)} className="num" style={{ height: 28, padding: '0 8px', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }} placeholder="配置金额 (CNY)" />
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 5 }}>
            {([['repo', '逆回购'], ['bond', '债券'], ['cb', '转债']] as const).map(([sl, lbl]) => (
              <div key={sl} style={{ display: 'flex', gap: 2 }}>
                <button className="btn-sm accent" style={{ flex: 1 }} onClick={() => exec({ action: 'sleeve', sleeve: sl, amount: Number(sleeveAmt) }, `申购${lbl}`)}>+{lbl}</button>
                <button className="btn-sm" onClick={() => exec({ action: 'sleeve', sleeve: sl, amount: -Number(sleeveAmt) }, `赎回${lbl}`)}>−</button>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* 5. Block Trade & Securities Lending */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">大宗交易折价通道 (≥200万零冲击)</span>
          <LockTag tool="block_trade" />
        </div>
        <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
          <span className="muted" style={{ fontSize: 11 }}>{quote?.name || sym}</span>
          <input value={blockQty} onChange={(e) => setBlockQty(e.target.value)} className="num" style={{ flex: 1, height: 28, padding: '0 8px', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }} />
          <button className="btn-sm up" disabled={!has('block_trade')} onClick={() => exec({ action: 'block_trade', symbol: sym, side: 'BUY', qty: Number(blockQty) }, '大宗折价买入成交')}>折价买</button>
          <button className="btn-sm down" disabled={!has('block_trade')} onClick={() => exec({ action: 'block_trade', symbol: sym, side: 'SELL', qty: Number(blockQty) }, '大宗折价减持成交')}>折价卖</button>
        </div>
      </div>
    </div>
  )
}
