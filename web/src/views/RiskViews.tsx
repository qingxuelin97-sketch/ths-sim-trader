import { useEffect, useState } from 'react'
import { api, fmt, sgn } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { useAction } from '../windows/useAction'
import { KV } from './ProDeskView'

/* 账户风控：熔断（日亏损 / 回撤 / 下单频率）、紧急停止，以及压力测试。 */

interface Guard {
  enabled: boolean; daily_loss_pct: number; drawdown_pct: number; max_orders_per_min: number; after: 'reduce_only' | 'halt'
  kill: boolean; tripped: null | { kind: string; reason: string; until: string; date: string; time: string; orders: number; algos: number; strategies: number }
  history: { kind: string; reason: string; until: string; date: string; time: string; orders: number; algos: number; strategies: number }[]
  metrics: { equity: number; day_start: number; day_loss_pct: number; peak: number; drawdown_pct: number; orders_last_min: number }
  note: string
}

export function RiskTab() {
  const { account, confirm } = useSim()
  const role = account?.role
  const { run, busy } = useAction()
  const [g, setG] = useState<Guard | null>(null)
  const [form, setForm] = useState<{ dl: string; dd: string; rate: string; after: string; enabled: boolean } | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let live = true
    const load = () => api.x<Guard>('risk', { role }).then((r) => {
      if (!live) return
      setG(r)
      setForm((f) => f ?? { dl: String(r.daily_loss_pct), dd: String(r.drawdown_pct), rate: String(r.max_orders_per_min), after: r.after, enabled: r.enabled })
    }).catch(() => {})
    void load()
    const h = window.setInterval(load, 3000)
    return () => { live = false; window.clearInterval(h) }
  }, [role, tick])
  const reload = () => setTick((n) => n + 1)
  if (!g || !form) return <div className="w-empty">正在读取风控状态…</div>
  const m = g.metrics
  const state = g.kill ? '紧急停止' : g.tripped ? `熔断中：${g.tripped.kind}` : g.enabled ? '正常监控' : '自动熔断已关闭'
  const stop = async () => {
    if (!(await confirm('紧急停止会立刻撤销本账户全部委托、停止条件单/算法单和量化策略，之后只允许减仓。确定？', { title: '紧急停止', icon: 'warn' }))) return
    await run(() => api.x('risk', { role, action: 'stop' }, true), '已紧急停止')
    reload()
  }
  return (
    <>
      <div className={`note ${g.kill || g.tripped ? 'red' : ''}`}>
        <b>风控状态：{state}</b>
        {g.tripped && <>　{g.tripped.date} {g.tripped.time} {g.tripped.reason}；{g.tripped.until === 'next_day' ? '下一交易日自动解除' : '需手动解除'}</>}
        {(g.kill || g.tripped) && <button className="btn sm" style={{ marginLeft: 10 }} disabled={busy}
          onClick={() => run(() => api.x('risk', { role, action: 'reset' }, true), '已解除').then(reload)}>手动解除</button>}
      </div>
      <KV cols={6} items={[
        ['当前权益', fmt.cash(m.equity)], ['日初权益', fmt.cash(m.day_start)],
        ['当日亏损', `${m.day_loss_pct.toFixed(2)}% / ${g.daily_loss_pct}%`, m.day_loss_pct >= g.daily_loss_pct * 0.8 ? 'down' : ''],
        ['从高点回撤', `${m.drawdown_pct.toFixed(2)}% / ${g.drawdown_pct}%`, m.drawdown_pct >= g.drawdown_pct * 0.8 ? 'down' : ''],
        ['近 1 分钟申报+撤单', `${m.orders_last_min} / ${g.max_orders_per_min} 笔`], ['权益高点（不含出入金）', fmt.cash(m.peak)],
      ]} />
      <Group title="熔断设置" extra={<button className="btn btn-red sm" disabled={busy} onClick={() => void stop()}>紧急停止</button>}>
        <div className="btn-row wrap">
          <label className="w-dim"><input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} /> 自动熔断</label>
          <span className="w-dim">当日亏损达到</span>
          <input className="ot-in num" style={{ width: 54 }} value={form.dl} onChange={(e) => setForm({ ...form, dl: e.target.value })} /><span className="w-dim">%</span>
          <span className="w-dim">从高点回撤达到</span>
          <input className="ot-in num" style={{ width: 54 }} value={form.dd} onChange={(e) => setForm({ ...form, dd: e.target.value })} /><span className="w-dim">%</span>
          <span className="w-dim">每分钟申报+撤单不超过</span>
          <input className="ot-in num" style={{ width: 60 }} value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} /><span className="w-dim">笔</span>
          <span className="w-dim">触发后</span>
          <select className="ot-in" style={{ width: 120 }} value={form.after} onChange={(e) => setForm({ ...form, after: e.target.value })}>
            <option value="reduce_only">只允许减仓</option><option value="halt">禁止一切委托</option>
          </select>
          <button className="btn btn-def sm" disabled={busy} onClick={() => run(() => api.x('risk', {
            role, action: 'config', daily_loss_pct: form.dl, drawdown_pct: form.dd, max_orders_per_min: form.rate, after: form.after, enabled: form.enabled ? 1 : 0,
          }, true), '风控设置已保存').then(reload)}>保存</button>
        </div>
        <div className="stmt-note">
          触发时：撤销本账户全部委托，停止条件单/算法单和正在运行的量化策略。日亏损熔断到下一交易日自动解除；回撤熔断和紧急停止要手动解除，
          解除后回撤从当时的权益重新起算。{g.note}
        </div>
      </Group>
      <Group title={`触发记录（${g.history.length}）`}>
        <table className="dt num">
          <thead><tr><th className="l">时间</th><th className="l">类型</th><th className="l">原因</th><th>撤单</th><th>停止算法单</th><th>停止策略</th><th className="l">解除方式</th></tr></thead>
          <tbody>{g.history.map((h, i) => (
            <tr key={i}><td className="l">{h.date} {h.time}</td><td className="l">{h.kind}</td><td className="l dt-msg">{h.reason}</td><td>{h.orders}</td><td>{h.algos}</td><td>{h.strategies}</td>
              <td className="l">{h.until === 'next_day' ? '次日自动' : '手动'}</td></tr>
          ))}</tbody>
        </table>
        {g.history.length === 0 && <div className="dt-empty">没有触发过</div>}
      </Group>
    </>
  )
}

interface Pos {
  symbol: string; name: string; board: string; industry: string; qty: number; price: number; value: number; weight_pct: number
  beta: number | null; vol_daily_pct: number | null; adv: number | null; days_to_exit: number | null; limit_pct: number | null
  book_fill_pct: number | null; book_slip_bps: number | null; sqrt_impact_bps: number | null
}
interface Scen { name: string; pnl: number; pnl_pct: number; equity_after: number; maintenance_after?: number; peizi_nav_after?: number; peizi_status?: string; nav_after?: number; nav_status?: string; breaker?: string }
interface Stress {
  equity: number; long: number; short: number; net_exposure_pct: number; gross_exposure_pct: number; beta: number
  var: Record<string, { hist: number; hist_pct: number; cvar: number; param: number; param_pct: number }>; sample_days: number
  hhi: number; effective_n: number | null; top1_pct: number | null; top3_pct: number | null
  industries: { industry: string; weight_pct: number }[]; positions: Pos[]; scenarios: Scen[]; notes: string[]
}

const n = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '--' : v.toFixed(d))

export function StressTab() {
  const { account, alert } = useSim()
  const role = account?.role
  const [shocks, setShocks] = useState('-3,-5,-8,-10')
  const [d, setD] = useState<Stress | null>(null)
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true)
    try { setD(await api.x<Stress>('stress', { role, shocks })) } catch (e: any) { await alert(`压力测试失败：${e?.message ?? e}`, { icon: 'error' }) } finally { setBusy(false) }
  }
  useEffect(() => { void go() }, [role])
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">沪深300 单日冲击（%，逗号分隔）</span>
        <input className="ot-in num" style={{ width: 150 }} value={shocks} onChange={(e) => setShocks(e.target.value)} />
        <button className="btn btn-def" disabled={busy} onClick={() => void go()}>{busy ? '计算中…' : '重新计算'}</button>
        <span className="w-dim">按当前持仓和盘口计算，只读，不影响账户</span>
      </div>
      {!d ? <div className="w-empty">{busy ? '正在计算…' : ''}</div> : d.positions.length === 0 ? <div className="w-empty">当前没有持仓</div> : (
        <>
          <KV cols={6} items={[
            ['净资产', fmt.cash(d.equity)], ['多头市值', fmt.cash(d.long)], ['融券市值', fmt.cash(d.short)],
            ['净敞口', `${n(d.net_exposure_pct)}%`], ['总敞口', `${n(d.gross_exposure_pct)}%`], ['组合贝塔（对沪深300）', n(d.beta, 3)],
            ['1 日风险价值 95%', d.var['95'] ? `${fmt.cash(d.var['95'].hist)}（${n(d.var['95'].hist_pct)}%）` : '样本不足'],
            ['尾部平均损失 95%', d.var['95'] ? fmt.cash(d.var['95'].cvar) : '--'],
            ['1 日风险价值 99%', d.var['99'] ? `${fmt.cash(d.var['99'].hist)}（${n(d.var['99'].hist_pct)}%）` : '样本不足'],
            ['参数法 95% / 99%', d.var['95'] ? `${fmt.cash(d.var['95'].param)} / ${fmt.cash(d.var['99']?.param)}` : '--'],
            ['集中度（有效持股数）', `${n(d.hhi, 3)}（${n(d.effective_n, 1)} 只）`], ['最大单票 / 前三', `${n(d.top1_pct)}% / ${n(d.top3_pct)}%`],
          ]} />
          <Group title="情景冲击">
            <table className="dt num">
              <thead><tr><th className="l">情景</th><th>盈亏</th><th>占净资产</th><th>冲击后净资产</th><th className="l">两融维持担保比例</th><th className="l">配资 / 产品净值</th><th className="l">账户熔断</th></tr></thead>
              <tbody>{d.scenarios.map((s) => (
                <tr key={s.name}><td className="l">{s.name}</td><td className={sgn(s.pnl)}>{fmt.cash(s.pnl)}</td><td className={sgn(s.pnl_pct)}>{fmt.pct(s.pnl_pct)}</td>
                  <td>{fmt.cash(s.equity_after)}</td><td className="l">{s.maintenance_after !== undefined ? `${n(s.maintenance_after, 1)}%` : '--'}</td>
                  <td className="l">{s.peizi_nav_after !== undefined ? `配资劣后净值 ${n(s.peizi_nav_after, 3)}（${s.peizi_status}）` : s.nav_after !== undefined ? `产品净值 ${n(s.nav_after, 4)}（${s.nav_status}）` : '--'}</td>
                  <td className="l">{s.breaker ?? '--'}</td></tr>
              ))}</tbody>
            </table>
          </Group>
          <Group title="持仓风险与变现能力">
            <div className="dt-wrap" style={{ maxHeight: 230 }}>
              <table className="dt num">
                <thead><tr><th className="l">证券</th><th>数量</th><th>市值</th><th>占净资产</th><th>贝塔</th><th>日波动</th><th>20日均量(股)</th><th>变现天数</th>
                  <th>十档可成交</th><th>盘口滑点(基点)</th><th>冲击估计(基点)</th><th>涨跌幅限制</th></tr></thead>
                <tbody>{d.positions.map((p) => (
                  <tr key={p.symbol + p.qty}><td className="l">{p.name}{p.qty < 0 ? '（融券）' : ''}</td><td>{fmt.int(p.qty)}</td><td>{fmt.cash(p.value)}</td><td>{n(p.weight_pct)}%</td>
                    <td>{n(p.beta)}</td><td>{p.vol_daily_pct === null ? '--' : `${n(p.vol_daily_pct)}%`}</td><td>{fmt.big(p.adv)}</td><td>{n(p.days_to_exit)}</td>
                    <td>{p.book_fill_pct === null ? '--' : `${n(p.book_fill_pct, 0)}%`}</td><td>{n(p.book_slip_bps, 1)}</td><td>{n(p.sqrt_impact_bps, 1)}</td>
                    <td>{p.limit_pct === null ? '--' : `±${p.limit_pct}%`}</td></tr>
                ))}</tbody>
              </table>
            </div>
            <div className="stmt-note">行业分布：{d.industries.map((x) => `${x.industry} ${x.weight_pct.toFixed(1)}%`).join('，')}</div>
          </Group>
          <div className="stmt-note">{d.notes.join(' ')} 样本 {d.sample_days} 个交易日。</div>
        </>
      )}
    </>
  )
}
