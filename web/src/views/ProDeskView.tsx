import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api, fmt, sgn } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { useAction } from '../windows/useAction'

export function KV({ items, cols = 4 }: { items: [string, ReactNode, string?][]; cols?: number }) {
  return (
    <div className="kv num" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {items.map(([k, v, c], i) => (
        <div key={i} className="kv-i"><span className="kv-k">{k}</span><span className={`kv-v ${c ?? ''}`}>{v}</span></div>
      ))}
    </div>
  )
}

export function Meter({ pct, level }: { pct: number; level: 'ok' | 'warn' | 'danger' }) {
  return <div className="meter"><i className={level} style={{ width: `${Math.min(100, Math.max(1, pct))}%` }} /></div>
}

const stCls = (s: string) => (s === 'ok' ? 'ok' : s === 'warn' ? 'warn' : 'bad')
const stCn = (s: string) => (s === 'ok' ? '达标' : s === 'warn' ? '预警' : '违约')

/** 身份中心 · 合规与控制台（当前身份、合规红线、身份专属操作） */
export function RoleConsole({ onHall }: { onHall: () => void }) {
  const { workbench, openWin } = useSim()
  const { run, busy } = useAction()
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const { role, compliance, derivatives, funding, quant, market_maker } = workbench
  return (
    <div className="w-cols">
      <div className="w-col">
        <Group title="当前身份" extra={<button className="btn btn-def" onClick={onHall}>切换身份 / 资金规模</button>}>
          <div className="rc-role">
            <i className="rc-dot" style={{ background: role.accent }} />
            <b>{role.name}</b>
            <span className="tag">{role.badge}</span>
            <span className="tag blue">{role.tier_info.name} · {role.tier_info.label}</span>
          </div>
          <div className="w-desc">{role.tagline}</div>
          <div className="w-sub">已解锁工具（{role.unlocked_tools.length}）</div>
          <div className="tool-list">
            {role.unlocked_tools.map((t) => (
              <span key={t} className="tag" title={workbench.tools_catalog[t]?.desc}>{workbench.tools_catalog[t]?.name ?? t}</span>
            ))}
          </div>
          <div className="w-sub">身份红线</div>
          <ul className="w-list">{role.redlines.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </Group>
        <Group title="实时合规红线" extra={<span className={`tag ${compliance.breach_count ? 'red' : 'green'}`}>{compliance.breach_count ? `${compliance.breach_count} 项预警/违约` : '全部达标'}</span>}>
          <table className="dt num">
            <thead><tr><th className="l">检查项</th><th>当前值</th><th className="c">状态</th><th className="l">说明</th></tr></thead>
            <tbody>
              {compliance.checks.map((c) => (
                <tr key={c.key}>
                  <td className="l">{c.label}</td>
                  <td>{c.value}</td>
                  <td className={`c st-${stCls(c.status)}`}>{stCn(c.status)}</td>
                  <td className="l dt-msg">{c.hint}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Group>
      </div>
      <div className="w-col">
        {role.id === 'public_fund' && (
          <Group title="公募合同风格与降波配置" extra={<span className="tag blue">{role.public_fund_style === 'equity' ? '纯股票型 ≥80%' : '固收+混合 ≥60%'}</span>}>
            <div className="btn-row">
              <button className={`btn ${role.public_fund_style === 'equity' ? 'btn-on' : ''}`} disabled={busy}
                onClick={() => run(() => api.derivAction({ action: 'fund_style', style: 'equity' }), '已切换为纯股票型（≥80%）')}>纯股票型（≥80%）</button>
              <button className={`btn ${role.public_fund_style === 'mixed' ? 'btn-on' : ''}`} disabled={busy}
                onClick={() => run(() => api.derivAction({ action: 'fund_style', style: 'mixed' }), '已切换为固收+混合（≥60%）')}>固收+混合型（≥60%）</button>
            </div>
            <KV cols={2} items={[
              ['当前股票仓位', `${compliance.stock_pct}%`],
              ['流动性（现金+逆回购）', `${compliance.liq_pct}%`],
              ['债券+可转债', fmt.big(derivatives.bond_balance + derivatives.cb_balance)],
              ['期指套保对冲率', `${derivatives.hedge_ratio_pct}%`],
            ]} />
            <div className="btn-row">
              <button className="btn" onClick={() => openWin('deriv', 'fut')}>股指期货对冲</button>
              <button className="btn" onClick={() => openWin('deriv', 'fixed')}>固收降波配置</button>
              <button className="btn" onClick={() => openWin('fund')}>基金申赎 / LP</button>
            </div>
          </Group>
        )}
        {role.id === 'etf_manager' && (
          <Group title="ETF 跟踪偏离与 PCF" extra={<span className={`tag ${derivatives.etf.alarm_level === 0 ? 'green' : 'red'}`}>{derivatives.etf.alarm_cn}</span>}>
            <KV cols={2} items={[
              ['跟踪篮子', derivatives.etf.name],
              ['日跟踪偏离', fmt.pct(derivatives.etf.daily_dev_pct, 3)],
              ['篮子覆盖', `${derivatives.etf.covered_pct}%`],
              ['现金拖累', `${derivatives.etf.cash_drag_pct}%`],
            ]} />
            <div className="btn-row"><button className="btn btn-def" onClick={() => openWin('fund')}>打开基金申赎（篮子 / PCF / 再平衡）</button></div>
          </Group>
        )}
        {role.id === 'market_maker' && (
          <Group title="做市商双边报价" extra={<span className={`tag ${market_maker.coverage_pct >= 80 ? 'green' : 'red'}`}>覆盖率 {market_maker.coverage_pct}%</span>}>
            <Meter pct={market_maker.coverage_pct} level={market_maker.coverage_pct >= 80 ? 'ok' : 'warn'} />
            <KV cols={3} items={[
              ['累计做市返佣', fmt.cash(market_maker.rebate_earned, 0), 'up'],
              ['半价差', `${market_maker.half_spread_bps} bps`],
              ['毒流警报', `${market_maker.toxicity_alerts} 次`],
            ]} />
            <div className="btn-row"><button className="btn btn-def" onClick={() => openWin('mm')}>打开做市台</button></div>
          </Group>
        )}
        {(role.id === 'quant_manager' || role.id === 'private_hedge' || role.id === 'main_force') && (
          <Group title="身份核心指标">
            <KV cols={2} items={[
              ['产品单位净值', funding.nav.toFixed(4)],
              ['组合净敞口', `${derivatives.net_exposure_pct}%`],
              ['累计 Carry / 返佣', fmt.big(funding.carry_earned), 'up'],
              ['高频日申报', `${quant.hft.day_orders} / ${quant.hft.day_limit}`],
            ]} />
            <div className="btn-row">
              {role.id === 'quant_manager' && <button className="btn btn-def" onClick={() => openWin('quant')}>量化策略</button>}
              {role.id === 'private_hedge' && <button className="btn btn-def" onClick={() => openWin('deriv', 'fut')}>衍生品与两融</button>}
              {role.id === 'main_force' && <button className="btn btn-def" onClick={() => openWin('funding')}>配资与过桥资金</button>}
              <button className="btn" onClick={() => openWin('deriv', 'fut')}>全部衍生工具</button>
            </div>
          </Group>
        )}
        <Group title="资金与工具入口">
          <div className="btn-grid">
            <button className="btn" onClick={() => openWin('deriv', 'fut')}>股指期货</button>
            <button className="btn" onClick={() => openWin('deriv', 'opt')}>期权</button>
            <button className="btn" onClick={() => openWin('deriv', 'margin')}>融资融券</button>
            <button className="btn" onClick={() => openWin('deriv', 'fixed')}>固收理财</button>
            <button className="btn" onClick={() => openWin('deriv', 'block')}>大宗交易</button>
            <button className="btn" onClick={() => openWin('fund')}>基金申赎</button>
            <button className="btn" onClick={() => openWin('mm')}>做市台</button>
            <button className="btn" onClick={() => openWin('quant')}>量化策略</button>
            <button className="btn" onClick={() => openWin('funding')}>配资 / 资金压力</button>
          </div>
        </Group>
      </div>
    </div>
  )
}

const QS_CN: Record<string, string> = { RUNNING: '运行中', PAUSED: '已暂停', THROTTLED: '降频', RETIRED: '已退役' }

interface SignalRow { sid: string; name: string; status: string; reason: string; score: number; threshold: number; qty: number; cap: number | null; owned: number }
interface Signals { symbol: string; time: string; factors: { book: number; flow: number; momentum: number; spoof: number; reversion: number }; rows: SignalRow[] }
const signed = (v: number, d = 3) => `${v > 0 ? '+' : ''}${v.toFixed(d)}`

/** 当前股信号诊断：各策略此刻的信号分、阈值和不入场原因（只读，不下单、不改计数） */
function SignalPanel({ sym, name }: { sym: string; name?: string }) {
  const [sig, setSig] = useState<Signals | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    let live = true
    const load = () => api.x<Signals>('signals', { symbol: sym })
      .then((r) => { if (live) { setSig(r); setErr('') } })
      .catch((e) => { if (live) { setSig(null); setErr(e?.message ?? String(e)) } })
    void load()
    const t = window.setInterval(load, 2000)
    return () => { live = false; window.clearInterval(t) }
  }, [sym])
  const f = sig?.factors
  return (
    <Group title={`当前股信号诊断：${name ?? sym}`} extra={<span className="w-dim">{sig ? `${sig.time} · 只读观察，不会下单` : ''}</span>}>
      {err ? <div className="dt-empty">{err}</div> : !sig || !f ? <div className="dt-empty">正在读取…</div> : (
        <>
          <KV cols={5} items={[
            ['盘口失衡（可信五档）', signed(f.book), sgn(f.book)],
            ['主动成交方向', signed(f.flow), sgn(f.flow)],
            ['5 分钟涨跌%', signed(f.momentum, 2), sgn(f.momentum)],
            ['低于均价%', signed(f.reversion, 2)],
            ['假墙压力', f.spoof.toFixed(2), f.spoof > 0.38 ? 'down' : ''],
          ]} />
          <div className="dt-wrap">
            <table className="dt num">
              <thead>
                <tr>
                  <th className="l">策略</th><th className="l">状态</th><th>信号分</th><th>入场阈值</th><th className="l">入场条件</th>
                  <th>可买(股)</th><th>限价</th><th>本策略持仓</th>
                </tr>
              </thead>
              <tbody>
                {sig.rows.map((r) => {
                  const met = !r.reason
                  const active = r.status === 'RUNNING' || r.status === 'THROTTLED'
                  return (
                    <tr key={r.sid}>
                      <td className="l">{r.sid} {r.name}</td>
                      <td className="l">{QS_CN[r.status] ?? r.status}</td>
                      <td className={r.score > r.threshold ? 'up' : ''}>{signed(r.score)}</td>
                      <td>{r.threshold}</td>
                      <td className={`l ${met ? (active ? 'up' : '') : 'dt-msg'}`}>
                        {met ? (active ? '满足，策略将按规则申报' : '满足，但策略未运行，不会下单') : r.reason}
                      </td>
                      <td>{met ? fmt.int(r.qty) : '--'}</td>
                      <td>{met && r.cap ? r.cap.toFixed(2) : '--'}</td>
                      <td>{r.owned ? fmt.int(r.owned) : '--'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {sig.rows.length === 0 && <div className="dt-empty">尚未加载策略，请从上方预设中添加</div>}
          </div>
        </>
      )}
    </Group>
  )
}

/** 量化策略：四段式生命周期 + 高频红线 + 锁股状态机 */
export function QuantDesk() {
  const { sym, quote, workbench } = useSim()
  const { run, busy } = useAction()
  const [lockMode, setLockMode] = useState<'MANUAL_BAN' | 'MANUAL_HOLD'>('MANUAL_BAN')
  const [lockDays, setLockDays] = useState('3')
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const { quant, role } = workbench
  const running = quant.strategies.filter((s) => s.status === 'RUNNING').length
  return (
    <div className="w-stack">
      {role.id !== 'quant_manager' && (
        <div className="note">当前身份为「{role.name}」。量化策略为「系统化量化管理员」的核心工具，其他身份执行时可能被后端拒绝。</div>
      )}
      <Group
        title={`高频程序化红线（运行中 ${running} 个策略）`}
        extra={<button className="btn btn-red" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'kill', flatten: true }), '已一键熔断全部策略并平仓')}>一键熔断离场</button>}
      >
        <KV cols={4} items={[
          ['今日申报', `${fmt.int(quant.hft.day_orders)} / ${fmt.int(quant.hft.day_limit)}`],
          ['每秒申报', `${quant.hft.rate_1s} / ${quant.hft.rate_1s_limit}`],
          ['日额度占用', `${quant.hft.pct_day}%`, quant.hft.pct_day > 75 ? 'down' : ''],
          ['监管口径', '≥300笔/秒 或 ≥2万笔/日 认定高频'],
        ]} />
        <Meter pct={quant.hft.pct_day} level={quant.hft.pct_day > 75 ? 'danger' : quant.hft.pct_day > 45 ? 'warn' : 'ok'} />
        <div className="w-sub">加载预设策略（加载后自动启动）</div>
        <div className="btn-row wrap">
          {quant.presets.map((p) => (
            <button key={p.key} className="btn" title={p.desc} disabled={busy}
              onClick={() => run(() => api.quantAction({ action: 'preset', key: p.key, auto_start: true }), `已加载并启动「${p.name}」`)}>+ {p.name}</button>
          ))}
        </div>
      </Group>
      <Group title={`策略列表（${quant.strategies.length}）`}>
        <div className="dt-wrap">
          <table className="dt num">
            <thead>
              <tr>
                <th className="l">编号</th><th className="l">策略</th><th className="l">状态</th><th>胜率</th><th>笔数</th><th>已实现盈亏</th><th>回撤</th>
                <th>今日申报</th><th>识破假墙</th><th className="l">参数</th><th className="l">操作</th>
              </tr>
            </thead>
            <tbody>
              {quant.strategies.map((s) => (
                <tr key={s.sid}>
                  <td className="l">{s.sid}</td>
                  <td className="l" title={s.desc}>{s.name}{s.retire_reason && <div className="dt-msg down">离场：{s.retire_reason}</div>}</td>
                  <td className={`l st-${s.status === 'RUNNING' ? 'ok' : s.status === 'THROTTLED' ? 'warn' : s.status === 'RETIRED' ? 'bad' : 'idle'}`}>
                    {QS_CN[s.status] ?? s.status}
                  </td>
                  <td>{s.win_rate_pct}%</td>
                  <td>{s.trades}</td>
                  <td className={sgn(s.realized_pnl)}>{fmt.money(s.realized_pnl, 1)}</td>
                  <td>{s.dd_pct}%</td>
                  <td>{s.orders_today}</td>
                  <td>{s.spoof_blocks}</td>
                  <td className="l dt-msg">止盈+{s.take_profit_pct}% 止损-{s.stop_loss_pct}% 回撤≥{s.max_dd_pct}%退场</td>
                  <td className="l">
                    <span className="btn-row tight">
                      <button className="btn sm" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'toggle', sid: s.sid }), `策略 ${s.sid} 状态已切换`)}>
                        {s.status === 'RUNNING' || s.status === 'THROTTLED' ? '暂停' : '启动'}
                      </button>
                      <button className="btn sm" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'update', sid: s.sid, params: { skip_midday_lull: !s.skip_midday_lull } }), '已更新午盘过滤')}>
                        午盘休眠:{s.skip_midday_lull ? '开' : '关'}
                      </button>
                      <button className="btn sm" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'update', sid: s.sid, params: { profit_lock_seal: !s.profit_lock_seal } }), '已更新涨停锁股')}>
                        涨停锁:{s.profit_lock_seal ? '开' : '关'}
                      </button>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {quant.strategies.length === 0 && <div className="dt-empty">尚未加载策略，请从上方预设中添加</div>}
        </div>
      </Group>
      <SignalPanel sym={sym} name={quote?.name} />
      <div className="w-cols">
        <Group title={`锁股状态机（${quant.locks.length}）`}>
          <div className="btn-row">
            <select className="ot-in" value={lockMode} onChange={(e) => setLockMode(e.target.value as any)}>
              <option value="MANUAL_BAN">风险黑名单（禁买）</option>
              <option value="MANUAL_HOLD">盈利锁仓（禁卖）</option>
            </select>
            <input className="ot-in num" style={{ width: 48 }} value={lockDays} onChange={(e) => setLockDays(e.target.value)} />
            <span className="w-dim">日</span>
            <button className="btn btn-def" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'lock_stock', symbol: sym, mode: lockMode, days: Number(lockDays) || 3 }), `已锁定 ${quote?.name ?? sym}`)}>
              锁定当前股 {quote?.name ?? sym}
            </button>
          </div>
          <table className="dt num">
            <thead><tr><th className="l">股票</th><th className="l">方式</th><th className="l">原因</th><th>截止</th><th /></tr></thead>
            <tbody>
              {quant.locks.map((lk) => (
                <tr key={lk.symbol}>
                  <td className="l">{lk.name}</td><td className="l">{lk.mode}</td><td className="l dt-msg">{lk.reason}</td>
                  <td>{lk.until_day ? `第${lk.until_day}日` : '--'}</td>
                  <td><button className="btn sm" disabled={busy} onClick={() => run(() => api.quantAction({ action: 'unlock_stock', symbol: lk.symbol }), `已解锁 ${lk.name}`)}>解锁</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          {quant.locks.length === 0 && <div className="dt-empty">当前无锁定股票</div>}
        </Group>
        <Group title="策略日志">
          <div className="dt-wrap" style={{ maxHeight: 220 }}>
            <table className="dt num">
              <thead><tr><th className="l">时间</th><th className="l">策略</th><th className="l">阶段</th><th className="l">内容</th></tr></thead>
              <tbody>
                {quant.log.slice(0, 80).map((l, i) => (
                  <tr key={i}><td className="l">{l.date.slice(5)} {l.time}</td><td className="l">{l.sid}</td><td className="l">{l.stage}</td><td className="l dt-msg">{l.msg}</td></tr>
                ))}
              </tbody>
            </table>
            {quant.log.length === 0 && <div className="dt-empty">暂无日志</div>}
          </div>
        </Group>
      </div>
    </div>
  )
}

/** 做市台 */
export function MarketMakerDesk() {
  const { workbench, openWin } = useSim()
  const { run, busy } = useAction()
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const mm = workbench.market_maker
  const isMM = workbench.role.id === 'market_maker'
  return (
    <div className="w-stack">
      {!isMM && (
        <div className="note">
          当前身份为「{workbench.role.name}」。双边做市义务与返佣仅对「持牌做市商交易台」生效。
          <button className="btn sm" onClick={() => openWin('role', 'hall')}>去身份中心切换</button>
        </div>
      )}
      <Group title="双边报价考核" extra={<span className={`tag ${mm.coverage_pct >= mm.target_coverage_pct ? 'green' : 'red'}`}>覆盖率 {mm.coverage_pct}%（目标 ≥{mm.target_coverage_pct}%）</span>}>
        <Meter pct={mm.coverage_pct} level={mm.coverage_pct >= mm.target_coverage_pct ? 'ok' : 'warn'} />
        <KV cols={4} items={[
          ['累计做市返佣', fmt.cash(mm.rebate_earned, 0), 'up'],
          ['半价差宽度', `${mm.half_spread_bps} bps`],
          ['毒流警报', `${mm.toxicity_alerts} 次`],
          ['净头寸', fmt.money(mm.net_pos_cny), sgn(mm.net_pos_cny)],
        ]} />
        <div className="btn-row">
          <button className={`btn ${mm.auto_quote ? 'btn-red' : 'btn-def'}`} disabled={busy}
            onClick={() => run(() => api.mmAction({ action: 'toggle_auto' }), mm.auto_quote ? '已停止自动做市' : '已开启自动双边报价')}>
            {mm.auto_quote ? '停止自动双边做市' : '启动自动双边做市'}
          </button>
          <button className="btn" disabled={busy} onClick={() => run(() => api.mmAction({ action: 'hedge_futures' }), '已用股指期货对冲净头寸')}>期货对冲净头寸</button>
        </div>
      </Group>
      <Group title="做市义务标的">
        <table className="dt num">
          <thead><tr><th className="l">标的</th><th>现价</th><th>持仓(股)</th><th>头寸(元)</th><th>盘口毒性</th></tr></thead>
          <tbody>
            {mm.symbols.map((s) => (
              <tr key={s.symbol}>
                <td className="l">{s.name}</td><td>{fmt.p(s.price)}</td><td>{fmt.int(s.pos_shares)}</td>
                <td className={sgn(s.pos_val)}>{fmt.big(s.pos_val, 1)}</td><td className={s.toxicity > 50 ? 'down' : ''}>{s.toxicity}%</td>
              </tr>
            ))}
          </tbody>
        </table>
        {mm.symbols.length === 0 && <div className="dt-empty">暂无做市标的</div>}
      </Group>
    </div>
  )
}

/** 基金申赎：ETF 篮子 / PCF / 再平衡 + LP 出资人申赎 */
export function FundDesk() {
  const { workbench } = useSim()
  const { run, busy } = useAction()
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const { derivatives, funding, role } = workbench
  const etf = derivatives.etf
  return (
    <div className="w-cols">
      <div className="w-col">
        <Group title="ETF 申购赎回 · 跟踪偏离" extra={<span className={`tag ${etf.alarm_level === 0 ? 'green' : etf.alarm_level === 1 ? 'orange' : 'red'}`}>{etf.alarm_cn}</span>}>
          {role.id !== 'etf_manager' && <div className="note">ETF 篮子与 PCF 现金替代为「ETF 指数基金管理员」专属，其他身份操作可能被拒绝。</div>}
          <label className="ot-row wide">
            <span className="ot-k">跟踪篮子</span>
            <select className="ot-in" value={etf.code} disabled={busy} onChange={(e) => run(() => api.derivAction({ action: 'etf_select', code: e.target.value }), '已切换 ETF 篮子')}>
              <option value="ETF_HS300">沪深300ETF（A股核心宽基）</option>
              <option value="ETF_TECH">硬科技AI芯片ETF（科创/北证）</option>
              <option value="ETF_US">纳指跨境科技ETF（美股 T+0）</option>
            </select>
          </label>
          <KV cols={2} items={[
            ['基准 IOPV 涨幅', fmt.pct(etf.iopv_ret_pct, 3), sgn(etf.iopv_ret_pct)],
            ['组合净值涨幅', fmt.pct(etf.port_ret_pct, 3), sgn(etf.port_ret_pct)],
            [`日跟踪偏离（红线 ±${etf.te_red}%）`, fmt.pct(etf.daily_dev_pct, 3)],
            [`年化跟踪误差（红线 ${etf.ann_te_red}%）`, `${etf.ann_te_pct}%`],
            ['篮子覆盖', `${etf.covered_pct}%`],
            ['现金拖累', `${etf.cash_drag_pct}%`],
          ]} />
          {etf.blocked.length > 0 && <div className="note">受阻成分股：{etf.blocked.map((b) => `${b.name}（${b.reason}）`).join('、')}</div>}
          <label className="chk">
            <input type="checkbox" checked={etf.pcf_cash_sub} disabled={busy}
              onChange={(e) => run(() => api.derivAction({ action: 'etf_pcf', enabled: e.target.checked }), '已更新 PCF 现金替代')} />
            启用 PCF 现金替代（涨停/停牌成分股用股指期货多头补齐敞口）
          </label>
          <div className="btn-row">
            <button className="btn btn-def" disabled={busy} onClick={() => run(() => api.derivAction({ action: 'etf_rebalance', code: etf.code, target_invest: 0.95 }), '篮子再平衡完成')}>一键篮子再平衡</button>
          </div>
          {Object.keys(etf.weights || {}).length > 0 && (
            <table className="dt num">
              <thead><tr><th className="l">成分股</th><th>权重</th></tr></thead>
              <tbody>
                {Object.entries(etf.weights).map(([s, w]) => <tr key={s}><td className="l">{s}</td><td>{(w * 100).toFixed(2)}%</td></tr>)}
              </tbody>
            </table>
          )}
        </Group>
      </div>
      <div className="w-col">
        <Group title="出资人（LP）申购 / 赎回" extra={<span className="w-dim num">累计管理费 {fmt.big(funding.mgmt_fee_earned)}</span>}>
          {funding.lps.length === 0 ? (
            <div className="dt-empty">当前身份没有外部出资人（{funding.mode === 'leverage' ? '主力自有劣后 + 配资模式' : '自营模式'}）</div>
          ) : (
            <table className="dt num">
              <thead><tr><th className="l">出资人</th><th>规模</th><th>锁定期</th><th>满意度</th><th>恐慌回撤</th><th>今日申赎</th></tr></thead>
              <tbody>
                {funding.lps.map((lp) => (
                  <tr key={lp.code} title={lp.note}>
                    <td className="l">{lp.name}</td><td>{fmt.big(lp.aum)}</td><td>{lp.lockup_days}日</td>
                    <td className={lp.mood < 45 ? 'down' : lp.mood < 65 ? 'warn-t' : 'up'}>{lp.mood.toFixed(0)}</td>
                    <td>{lp.panic_dd_pct}%</td>
                    <td className={sgn(lp.net_flow_today)}>{lp.net_flow_today === 0 ? '--' : `${lp.net_flow_today > 0 ? '净申购' : '净赎回'} ${fmt.big(Math.abs(lp.net_flow_today), 1)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <KV cols={3} items={[
            ['单位净值', funding.nav.toFixed(4)],
            ['最大回撤', `${funding.drawdown_pct.toFixed(2)}%`, funding.drawdown_pct > 5 ? 'down' : ''],
            ['同类排名', `前 ${funding.peer_rank_pct.toFixed(0)}%`],
          ]} />
        </Group>
      </div>
    </div>
  )
}
