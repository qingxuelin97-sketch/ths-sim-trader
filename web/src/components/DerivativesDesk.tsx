import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { Group, Tabs } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV } from '../views/ProDeskView'
import { useAction } from '../windows/useAction'

type DTab = 'fut' | 'opt' | 'margin' | 'fixed' | 'block'
const FUT_CN: Record<string, string> = { IF: '沪深300', IC: '中证500', IM: '中证1000', ES: '标普500' }

/** 衍生品 · 融资融券 · 固收 · 大宗交易（多身份工具箱） */
export function DerivativesDesk({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const { sym, quote, workbench, openWin } = useSim()
  const { run, busy } = useAction()
  const [futQty, setFutQty] = useState('1')
  const [optUnd, setOptUnd] = useState('sh000300')
  const [optKind, setOptKind] = useState<'PUT' | 'CALL'>('PUT')
  const [optRatio, setOptRatio] = useState('0.95')
  const [optQty, setOptQty] = useState('2')
  const [marginAmt, setMarginAmt] = useState('1000000')
  const [shortQty, setShortQty] = useState('100')
  const [sleeveAmt, setSleeveAmt] = useState('5000000')
  const [blockQty, setBlockQty] = useState('20000')
  const t = (['fut', 'opt', 'margin', 'fixed', 'block'].includes(tab ?? '') ? tab : 'fut') as DTab

  if (!workbench) return <div className="w-empty">正在加载…</div>
  const { derivatives: d, role } = workbench
  const has = (tool: string) => role.unlocked_tools.includes(tool)
  const exec = (payload: Record<string, unknown>, ok: string) => run(() => api.derivAction(payload), ok, '操作受限')
  const name = quote?.name ?? sym

  const Lock = ({ tool }: { tool: string }) => (has(tool)
    ? <span className="tag green">已解锁</span>
    : <button className="btn sm" onClick={() => openWin('role', 'hall')}>当前身份/资金规模未解锁，去身份中心</button>)

  return (
    <div className="w-stack">
      <KV cols={6} items={[
        ['组合净值', fmt.cash(d.net_equity)],
        ['股票仓位', `${d.stock_ratio_pct}%`],
        ['组合净敞口', `${d.net_exposure_pct}%`],
        ['对冲比例', `${d.hedge_ratio_pct}%`],
        ['累计息费收益', `+${fmt.big(d.yield_earned)}`, 'up'],
        ['累计融资/融券利息', `-${fmt.big(d.interest_paid)}`, 'down'],
      ]} />
      <Tabs<DTab>
        value={t}
        onChange={onTab}
        tabs={[['fut', '股指期货'], ['opt', '期权'], ['margin', '融资融券'], ['fixed', '固收理财'], ['block', '大宗交易']]}
      />

      {t === 'fut' && (
        <Group title="股指期货（IF / IC / IM / ES）" extra={<Lock tool="index_futures" />}>
          <div className="btn-row">
            <span className="w-dim">做空对冲大盘下跌，或做多贴水替代现货。下单手数</span>
            <input className="ot-in num" style={{ width: 56 }} value={futQty} onChange={(e) => setFutQty(e.target.value)} />
          </div>
          <table className="dt num">
            <thead><tr><th className="l">合约</th><th className="l">标的</th><th>现价</th><th>基差</th><th>乘数</th><th>保证金率</th><th>持仓</th><th>均价</th><th>浮动盈亏</th><th>名义价值</th><th className="l">操作</th></tr></thead>
            <tbody>
              {d.futures.map((f) => (
                <tr key={f.code}>
                  <td className="l">{f.code}</td><td className="l">{FUT_CN[f.code] ?? f.name}</td>
                  <td>{fmt.p(f.price)}</td><td className={sgn(f.basis_pct)}>{fmt.pct(f.basis_pct)}</td>
                  <td>{f.mult}</td><td>{(f.margin_rate * 100).toFixed(0)}%</td>
                  <td className={f.qty > 0 ? 'up' : f.qty < 0 ? 'down' : ''}>{f.qty > 0 ? `多 ${f.qty}` : f.qty < 0 ? `空 ${-f.qty}` : '0'}</td>
                  <td>{f.qty ? fmt.p(f.avg_price) : '--'}</td>
                  <td className={sgn(f.unrealized_pnl)}>{fmt.money(f.unrealized_pnl, 1)}</td>
                  <td>{fmt.big(f.notional)}</td>
                  <td className="l">
                    <span className="btn-row tight">
                      <button className="btn sm btn-red" disabled={busy || !has('index_futures')} onClick={() => exec({ action: 'future', code: f.code, side: 'BUY', qty: Number(futQty) || 1 }, `做多 ${f.code}`)}>买开/平空</button>
                      <button className="btn sm btn-blue" disabled={busy || !has('index_futures')} onClick={() => exec({ action: 'future', code: f.code, side: 'SELL', qty: Number(futQty) || 1 }, `做空 ${f.code}`)}>卖开/平多</button>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Group>
      )}

      {t === 'opt' && (
        <Group title="期权（Black-Scholes 实时定价）" extra={<Lock tool="options" />}>
          <div className="btn-row wrap">
            <span className="ot-k">标的</span>
            <select className="ot-in" value={optUnd} onChange={(e) => setOptUnd(e.target.value)}>
              <option value="sh000300">沪深300</option>
              <option value="usSPX">标普500</option>
              <option value={sym}>{name}</option>
            </select>
            <span className="ot-k">类型</span>
            <select className="ot-in" value={optKind} onChange={(e) => setOptKind(e.target.value as 'PUT' | 'CALL')}>
              <option value="PUT">认沽 PUT</option>
              <option value="CALL">认购 CALL</option>
            </select>
            <span className="ot-k">行权价</span>
            <select className="ot-in" value={optRatio} onChange={(e) => setOptRatio(e.target.value)}>
              <option value="0.90">90%（虚值）</option>
              <option value="0.95">95%（保护）</option>
              <option value="1.00">100%（平值）</option>
              <option value="1.05">105%（虚值）</option>
            </select>
            <span className="ot-k">张数</span>
            <input className="ot-in num" style={{ width: 56 }} value={optQty} onChange={(e) => setOptQty(e.target.value)} />
          </div>
          <div className="btn-row">
            <button className="btn btn-red" disabled={busy || !has('options')}
              onClick={() => exec({ action: 'option', underlying: optUnd, kind: optKind, strike_ratio: Number(optRatio), qty: Math.abs(Number(optQty) || 1), days: 20 }, `买入 ${optKind}`)}>买入开仓（权利方）</button>
            <button className="btn btn-blue" disabled={busy || !has('options')}
              onClick={() => exec({ action: 'option', underlying: optUnd, kind: optKind, strike_ratio: Number(optRatio), qty: -Math.abs(Number(optQty) || 1), days: 20 }, `卖出 ${optKind}`)}>卖出开仓（收权利金）</button>
          </div>
          <table className="dt num">
            <thead><tr><th className="l">标的</th><th className="l">类型</th><th>行权价</th><th>张数</th><th>开仓价</th><th>现价</th><th>Delta</th><th>剩余天数</th><th>浮动盈亏</th></tr></thead>
            <tbody>
              {d.options.map((o) => (
                <tr key={o.oid}>
                  <td className="l">{o.underlying}</td><td className="l">{o.kind === 'CALL' ? '认购' : '认沽'}</td><td>{o.strike}</td>
                  <td className={o.qty > 0 ? 'up' : 'down'}>{o.qty}</td><td>{fmt.p(o.entry_px, 3)}</td><td>{fmt.p(o.cur_px, 3)}</td>
                  <td>{o.delta}</td><td>{o.rem_days}</td><td className={sgn(o.pnl)}>{fmt.money(o.pnl, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.options.length === 0 && <div className="dt-empty">没有期权持仓</div>}
        </Group>
      )}

      {t === 'margin' && (
        <Group title="融资融券（融资年化 6.8%，维持担保比例 130% 强平）" extra={<Lock tool="margin_short" />}>
          <KV cols={4} items={[
            ['融资负债', fmt.cash(d.margin_loan)],
            ['维持担保比例', d.maintenance_ratio ? `${d.maintenance_ratio}%` : '无负债', d.maintenance_ratio && d.maintenance_ratio < 150 ? 'down' : ''],
            ['融券空头', `${d.shorts.length} 只`],
            ['出借股份', `${Object.keys(d.lent_shares || {}).length} 只`],
          ]} />
          <div className="btn-row">
            <span className="ot-k">融资金额</span>
            <input className="ot-in num" style={{ width: 120 }} value={marginAmt} onChange={(e) => setMarginAmt(e.target.value)} />
            <button className="btn btn-red" disabled={busy || !has('margin_short')} onClick={() => exec({ action: 'margin_borrow', amount: Number(marginAmt) }, '融资借入成功')}>融资借入</button>
            <button className="btn" disabled={busy} onClick={() => exec({ action: 'margin_repay', amount: Number(marginAmt) }, '融资归还成功')}>直接还款</button>
          </div>
          <div className="btn-row">
            <span className="ot-k">融券 {name}</span>
            <input className="ot-in num" style={{ width: 90 }} value={shortQty} onChange={(e) => setShortQty(e.target.value)} />
            <span className="w-dim">股</span>
            <button className="btn btn-blue" disabled={busy || !has('margin_short')} onClick={() => exec({ action: 'short_sell', symbol: sym, qty: Number(shortQty) }, `融券卖出 ${name}`)}>融券卖出</button>
            <button className="btn" disabled={busy} onClick={() => exec({ action: 'cover_short', symbol: sym, qty: Number(shortQty) }, '买券还券完成')}>买券还券</button>
          </div>
          <table className="dt num">
            <thead><tr><th className="l">融券标的</th><th>数量</th><th>卖出均价</th><th>现价</th><th>浮动盈亏</th><th>保证金</th></tr></thead>
            <tbody>
              {d.shorts.map((s) => (
                <tr key={s.symbol}><td className="l">{s.name}</td><td>{fmt.int(s.qty)}</td><td>{fmt.p(s.avg_price)}</td><td>{fmt.p(s.cur_price)}</td><td className={sgn(s.pnl)}>{fmt.money(s.pnl)}</td><td>{fmt.big(s.margin)}</td></tr>
              ))}
            </tbody>
          </table>
          {d.shorts.length === 0 && <div className="dt-empty">没有融券负债</div>}
        </Group>
      )}

      {t === 'fixed' && (
        <Group title="固收理财（逆回购 2.4% / 高评级债 3.8% / 可转债）" extra={<Lock tool="repo_bond" />}>
          <KV cols={3} items={[
            ['逆回购', fmt.cash(d.repo_balance)],
            ['高评级债', fmt.cash(d.bond_balance)],
            ['可转债', fmt.cash(d.cb_balance)],
          ]} />
          <div className="btn-row">
            <span className="ot-k">金额</span>
            <input className="ot-in num" style={{ width: 130 }} value={sleeveAmt} onChange={(e) => setSleeveAmt(e.target.value)} />
            {([['repo', '逆回购'], ['bond', '债券'], ['cb', '可转债']] as const).map(([sl, lbl]) => (
              <span key={sl} className="btn-row tight">
                <button className="btn btn-def" disabled={busy} onClick={() => exec({ action: 'sleeve', sleeve: sl, amount: Number(sleeveAmt) }, `申购${lbl}`)}>申购{lbl}</button>
                <button className="btn" disabled={busy} onClick={() => exec({ action: 'sleeve', sleeve: sl, amount: -Number(sleeveAmt) }, `赎回${lbl}`)}>赎回</button>
              </span>
            ))}
          </div>
        </Group>
      )}

      {t === 'block' && (
        <Group title="大宗交易（折价成交，不影响二级市场盘口）" extra={<Lock tool="block_trade" />}>
          <div className="btn-row">
            <span className="ot-k">证券</span><b>{name}</b>
            <span className="ot-k">数量</span>
            <input className="ot-in num" style={{ width: 110 }} value={blockQty} onChange={(e) => setBlockQty(e.target.value)} />
            <span className="w-dim">股</span>
            <button className="btn btn-red" disabled={busy || !has('block_trade')} onClick={() => exec({ action: 'block_trade', symbol: sym, side: 'BUY', qty: Number(blockQty) }, '大宗折价买入成交')}>大宗买入</button>
            <button className="btn btn-blue" disabled={busy || !has('block_trade')} onClick={() => exec({ action: 'block_trade', symbol: sym, side: 'SELL', qty: Number(blockQty) }, '大宗折价卖出成交')}>大宗卖出</button>
          </div>
          <div className="w-dim">在报价表或个股页切换当前股票后，这里的证券随之变化。</div>
        </Group>
      )}

      <Group title="衍生品流水">
        <div className="dt-wrap" style={{ maxHeight: 180 }}>
          <table className="dt num">
            <thead><tr><th className="l">日期</th><th className="l">时间</th><th className="l">类别</th><th className="l">明细</th></tr></thead>
            <tbody>{d.log.slice(0, 60).map((l, i) => <tr key={i}><td className="l">{l.date}</td><td className="l">{l.time}</td><td className="l">{l.kind}</td><td className="l dt-msg">{l.detail}</td></tr>)}</tbody>
          </table>
          {d.log.length === 0 && <div className="dt-empty">暂无流水</div>}
        </div>
      </Group>
    </div>
  )
}
