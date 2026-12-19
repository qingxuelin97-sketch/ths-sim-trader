import { useMemo, useState } from 'react'
import { api, fmt, sgn } from '../api'
import { Group, Tabs } from '../shell/Dialogs'
import { isOpenOrder, useSim } from '../store'
import { KV } from './ProDeskView'
import { StatementView } from './StatementView'
import { AuditTab, ComplianceTab, ExportBar, JournalTab, TcaTab } from './AccountReports'
import { RiskTab, StressTab } from './RiskViews'

type PTab = 'holdings' | 'orders' | 'fills' | 'nonspot' | 'ledger' | 'performance' | 'journal' | 'tca' | 'compliance' | 'audit' | 'risk' | 'stress'
const PTABS = ['holdings', 'orders', 'fills', 'nonspot', 'ledger', 'performance', 'journal', 'tca', 'compliance', 'audit', 'risk', 'stress']

/** 账户总览（组合）：资产结构、股票持仓可卖状态、委托、成交、衍生品与固收 */
export function PortfolioView({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const {
    account, workbench, rowMap, orders, fills, openTrade, openStock, openWin, toast, alert, confirm, refreshTrading,
  } = useSim()
  const [filter, setFilter] = useState<'all' | 'sellable' | 'locked'>('all')
  const t = (PTABS.includes(tab ?? '') ? tab : 'holdings') as PTab
  const positions = useMemo(() => (account?.positions ?? []).filter((p) => p.total > 0), [account])
  const shown = positions.filter((p) => (filter === 'sellable' ? p.sellable > 0 : filter === 'locked' ? p.locked > 0 || p.sellable === 0 : true))
  const open = orders.filter(isOpenOrder)
  const d = workbench?.derivatives
  const net = account?.equity ?? d?.net_equity ?? 0
  const pnl = account?.total_pnl ?? 0
  const today = account?.today_pnl ?? 0
  const mv = account?.market_value ?? 0
  const cash = Math.max(0, account?.available ?? 0)
  const fi = (d?.repo_balance ?? 0) + (d?.bond_balance ?? 0) + (d?.cb_balance ?? 0)
  const denom = Math.max(1, mv + cash + fi)

  const cancel = async (oid: number, name: string) => {
    if (!(await confirm(`确定撤销委托 ${oid}（${name}）？`, { title: '撤单确认' }))) return
    try { await api.cancel(oid); toast('info', '撤单成功'); refreshTrading() } catch (e: any) { await alert(`撤单失败：${e?.message ?? e}`, { icon: 'error' }) }
  }

  return (
    <div className="w-stack portfolio">
      <KV cols={7} items={[
        ['净资产（元）', fmt.cash(net)],
        ['总盈亏（元）', fmt.cash(pnl), sgn(pnl)],
        ['可用资金', fmt.cash(account?.available)],
        ['股票市值', fmt.cash(mv)],
        ['当日盈亏', fmt.cash(today), sgn(today)],
        ['固收仓位', fmt.cash(fi)],
        ['冻结资金', fmt.cash(account?.frozen)],
      ]} />
      <div className="alloc">
        <i style={{ width: `${(mv / denom) * 100}%`, background: '#3C78D8' }} title={`股票 ${((mv / denom) * 100).toFixed(1)}%`} />
        <i style={{ width: `${(fi / denom) * 100}%`, background: '#2CA02C' }} title={`固收 ${((fi / denom) * 100).toFixed(1)}%`} />
        <i style={{ width: `${(cash / denom) * 100}%`, background: '#C8C8C8' }} title={`现金 ${((cash / denom) * 100).toFixed(1)}%`} />
      </div>
      <div className="alloc-lg num">
        <span><i style={{ background: '#3C78D8' }} />股票 {((mv / denom) * 100).toFixed(1)}%</span>
        <span><i style={{ background: '#2CA02C' }} />逆回购/债券/转债 {((fi / denom) * 100).toFixed(1)}%</span>
        <span><i style={{ background: '#C8C8C8' }} />现金 {((cash / denom) * 100).toFixed(1)}%</span>
      </div>
      <Tabs<PTab> value={t} onChange={onTab} tabs={[
        ['holdings', `股票持仓（${positions.length}）`], ['orders', `委托（可撤 ${open.length}）`], ['fills', `成交（${fills.length}）`], ['nonspot', '衍生品与固收'],
        ['ledger', '资金流水'], ['performance', '盈亏分析'], ['journal', '交易日志'], ['tca', '成本分析'], ['compliance', '合规报告'], ['audit', '审计日志'], ['risk', '风控熔断'], ['stress', '压力测试'],
      ]} />
      <ExportBar />
      {t === 'journal' && <JournalTab />}
      {t === 'tca' && <TcaTab />}
      {t === 'compliance' && <ComplianceTab />}
      {t === 'audit' && <AuditTab />}
      {t === 'risk' && <RiskTab />}
      {t === 'stress' && <StressTab />}
      {(t === 'ledger' || t === 'performance') && account &&
        <StatementView key={account.role + t} section={t} account={account} />}

      {t === 'holdings' && (
        <Group title="股票持仓（A股/北证 T+1：今日买入次日可卖；美股 T+0）" extra={
          <span className="btn-row tight">
            {([['all', `全部 ${positions.length}`], ['sellable', `可卖 ${positions.filter((p) => p.sellable > 0).length}`], ['locked', `T+1锁定 ${positions.filter((p) => p.locked > 0).length}`]] as const).map(([k, l]) => (
              <button key={k} className={`btn sm ${filter === k ? 'btn-on' : ''}`} onClick={() => setFilter(k)}>{l}</button>
            ))}
          </span>
        }>
          <div className="dt-wrap">
            <table className="dt num">
              <thead>
                <tr><th className="l">证券</th><th>股票余额</th><th>可卖</th><th>T+1锁定</th><th>冻结</th><th>成本价</th><th>现价</th><th>市值(元)</th><th>浮动盈亏</th><th>盈亏比例</th><th>当日盈亏</th><th className="l">可卖状态</th><th className="l">操作</th></tr>
              </thead>
              <tbody>
                {shown.map((p) => {
                  const halted = rowMap.get(p.symbol)?.suspended ?? false
                  return (
                    <tr key={p.symbol}>
                      <td className="l"><button className="ot-link" onClick={() => openStock(p.symbol)}>{p.name}</button> <span className="w-dim">{p.symbol.replace(/^(sh|sz|bj|us)/, '')}</span></td>
                      <td>{fmt.int(p.total)}</td>
                      <td className={p.sellable > 0 ? 'up' : ''}>{fmt.int(p.sellable)}</td>
                      <td>{fmt.int(p.locked)}</td>
                      <td>{fmt.int(p.frozen)}</td>
                      <td>{fmt.p(p.cost, 3)}</td>
                      <td>{fmt.p(p.price)}</td>
                      <td>{fmt.cash(p.value)}</td>
                      <td className={sgn(p.pnl)}>{fmt.money(p.pnl)}</td>
                      <td className={sgn(p.pnl_pct)}>{fmt.pct(p.pnl_pct)}</td>
                      <td className={sgn(p.today_pnl)}>{fmt.money(p.today_pnl)}</td>
                      <td className="l dt-msg">
                        {halted ? '停牌，不可卖' : p.t0 ? `美股 T+0，可卖 ${fmt.int(p.sellable)}` : p.locked > 0 ? `今日买入 ${fmt.int(p.locked)} 股，T+1 次日可卖` : p.sellable > 0 ? '可卖' : p.frozen > 0 ? '卖单冻结中' : '--'}
                      </td>
                      <td className="l">
                        <span className="btn-row tight">
                          <button className="btn sm btn-blue" disabled={halted || p.sellable <= 0} onClick={() => openTrade('sell', { symbol: p.symbol, qty: p.sellable })}>卖出</button>
                          <button className="btn sm btn-red" disabled={halted} onClick={() => openTrade('buy', { symbol: p.symbol })}>买入</button>
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {shown.length === 0 && <div className="dt-empty">{positions.length ? '当前筛选下没有持仓' : '当前空仓。可在报价表选股买入，或在身份中心选择公募/ETF 并勾选快速建仓。'}</div>}
          </div>
        </Group>
      )}

      {t === 'orders' && (
        <Group title={`当日委托（${orders.length}）`} extra={open.length > 0 && (
          <button className="btn sm" onClick={async () => { if (await confirm(`撤销全部 ${open.length} 笔未成交委托？`, { title: '全撤' })) { await api.cancelAll(); toast('info', '已全部撤单'); refreshTrading() } }}>全撤（{open.length}）</button>
        )}>
          <div className="dt-wrap">
            <table className="dt num">
              <thead><tr><th className="l">时间</th><th className="l">证券</th><th className="l">操作</th><th className="l">方式</th><th>委托价</th><th>已成/委托</th><th className="l">状态</th><th className="l">排队/备注</th><th /></tr></thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.oid} onDoubleClick={() => { if (isOpenOrder(o)) void cancel(o.oid, o.name) }}>
                    <td className="l">{o.time}</td><td className="l">{o.name}</td>
                    <td className={`l ${o.side === '买入' ? 'up' : 'blue'}`}>{o.side}</td><td className="l">{o.otype_cn}</td>
                    <td>{o.price ? fmt.p(o.price) : '市价'}</td><td>{fmt.int(o.filled)} / {fmt.int(o.qty)}</td>
                    <td className="l">{o.status}</td>
                    <td className="l dt-msg">{o.queue_ahead !== null ? `前方排队 ${fmt.int(o.queue_ahead)} ` : ''}{o.msg}</td>
                    <td>{isOpenOrder(o) && <button className="btn sm" onClick={() => cancel(o.oid, o.name)}>撤单</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {orders.length === 0 && <div className="dt-empty">今日没有委托</div>}
          </div>
        </Group>
      )}

      {t === 'fills' && (
        <Group title={`成交明细（${fills.length}）`}>
          <div className="dt-wrap">
            <table className="dt num">
              <thead><tr><th className="l">日期</th><th className="l">时间</th><th className="l">证券</th><th className="l">操作</th><th>成交价</th><th>数量</th><th>金额</th><th>费用</th></tr></thead>
              <tbody>
                {fills.slice(0, 200).map((f, i) => (
                  <tr key={i}><td className="l">{f.date}</td><td className="l">{f.time}</td><td className="l">{f.name}</td><td className={`l ${f.side === '买入' ? 'up' : 'blue'}`}>{f.side}</td>
                    <td>{fmt.p(f.price)}</td><td>{fmt.int(f.qty)}</td><td>{fmt.cash(f.amount)}</td><td>{fmt.cash(f.fee)}</td></tr>
                ))}
              </tbody>
            </table>
            {fills.length === 0 && <div className="dt-empty">没有成交记录</div>}
          </div>
        </Group>
      )}

      {t === 'nonspot' && d && (
        <div className="w-cols">
          <Group title="股指期货 / 融券空头" extra={<button className="btn sm" onClick={() => openWin('deriv', 'fut')}>去衍生品窗口操作</button>}>
            <table className="dt num">
              <thead><tr><th className="l">合约/证券</th><th>持仓</th><th>均价</th><th>现价</th><th>浮动盈亏</th></tr></thead>
              <tbody>
                {d.futures.filter((x) => x.qty !== 0).map((f) => (
                  <tr key={f.code}><td className="l">{f.code} {f.name}</td><td className={f.qty > 0 ? 'up' : 'down'}>{f.qty > 0 ? `多 ${f.qty} 手` : `空 ${-f.qty} 手`}</td><td>{fmt.p(f.avg_price)}</td><td>{fmt.p(f.price)}</td><td className={sgn(f.unrealized_pnl)}>{fmt.money(f.unrealized_pnl)}</td></tr>
                ))}
                {d.shorts.map((s) => (
                  <tr key={s.symbol}><td className="l">{s.name}（融券）</td><td className="down">{fmt.int(s.qty)} 股</td><td>{fmt.p(s.avg_price)}</td><td>{fmt.p(s.cur_price)}</td><td className={sgn(s.pnl)}>{fmt.money(s.pnl)}</td></tr>
                ))}
              </tbody>
            </table>
            {d.futures.every((x) => x.qty === 0) && d.shorts.length === 0 && <div className="dt-empty">没有期货或融券持仓</div>}
          </Group>
          <Group title="固收 / 期权" extra={<button className="btn sm" onClick={() => openWin('deriv', 'fixed')}>调整固收配置</button>}>
            <KV cols={4} items={[['逆回购', fmt.cash(d.repo_balance)], ['债券', fmt.cash(d.bond_balance)], ['可转债', fmt.cash(d.cb_balance)], ['融资负债', fmt.cash(d.margin_loan)]]} />
            <table className="dt num">
              <thead><tr><th className="l">期权</th><th>张数</th><th>剩余天数</th><th>Delta</th><th>浮动盈亏</th></tr></thead>
              <tbody>
                {d.options.map((o) => (
                  <tr key={o.oid}><td className="l">{o.underlying} {o.kind === 'CALL' ? '认购' : '认沽'} @{o.strike}</td><td>{o.qty}</td><td>{o.rem_days}</td><td>{o.delta}</td><td className={sgn(o.pnl)}>{fmt.money(o.pnl)}</td></tr>
                ))}
              </tbody>
            </table>
            {d.options.length === 0 && <div className="dt-empty">没有期权持仓</div>}
          </Group>
        </div>
      )}
    </div>
  )
}
