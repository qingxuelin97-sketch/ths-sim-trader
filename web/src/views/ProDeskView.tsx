import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { DerivativesDesk } from '../components/DerivativesDesk'
import { FundingDesk } from '../components/FundingDesk'
import { useSim, type ProSub } from '../store'

export function ProDeskView() {
  const { sym, workbench, proSub, setProSub, setRoleHallOpen, refreshTrading, toast } = useSim()
  const [busy, setBusy] = useState(false)
  const [lockMode, setLockMode] = useState<'MANUAL_BAN' | 'MANUAL_HOLD'>('MANUAL_BAN')
  const [lockDays, setLockDays] = useState('3')

  if (!workbench) return <div className="muted" style={{ padding: 32 }}>正在加载专业工作台…</div>

  const { role, compliance, derivatives, funding, quant, market_maker } = workbench
  const etf = derivatives.etf

  const runAction = async (fn: () => Promise<any>, okMsg: string) => {
    setBusy(true)
    try {
      const r = await fn()
      toast('ok', okMsg, r?.msg || '')
      refreshTrading()
    } catch (e: any) {
      toast('error', '执行失败', e?.message ?? String(e))
    } finally {
      setBusy(false)
    }
  }

  const SUBS: { id: ProSub; label: string; badge?: string }[] = [
    { id: 'role', label: '身份与合规台', badge: compliance.breach_count > 0 ? `${compliance.breach_count}预警` : undefined },
    { id: 'quant', label: '四段式量化引擎', badge: `${quant.strategies.filter((s) => s.status === 'RUNNING').length}运行` },
    { id: 'deriv', label: '衍生品与降波工具' },
    { id: 'funding', label: 'LP 与资金压力', badge: funding.ic_pressure >= 65 ? '高压' : undefined },
  ]

  return (
    <div className="page-wrap">
      <div className="page-top">
        <div>
          <h1 className="page-title">专业工作台</h1>
          <p className="page-sub">主控角色合规红线、四段式量化策略生命周期、多资产放大/降波工具箱及 LP / 配资资金博弈</p>
        </div>
        <div className="subnav">
          {SUBS.map((s) => (
            <button key={s.id} className={`subtab ${proSub === s.id ? 'on' : ''}`} onClick={() => setProSub(s.id)}>
              {s.label}
              {s.badge && <span className="cnt">{s.badge}</span>}
            </button>
          ))}
        </div>
      </div>

      {/* ================= SUB 1: ROLE & COMPLIANCE ================= */}
      {proSub === 'role' && (
        <div className="grid-2">
          {/* Active Role + Compliance Checklist */}
          <div className="card" style={{ borderTop: `3px solid ${role.accent}` }}>
            <div className="card-hdr">
              <div>
                <div className="card-title">
                  {role.name}
                  <span className="badge info">{role.tier_info.name} · {role.tier_info.label}</span>
                </div>
                <div className="card-desc" style={{ marginTop: 4 }}>{role.tagline}</div>
              </div>
              <button className="btn primary" onClick={() => setRoleHallOpen(true)}>切换身份 / 资金体量</button>
            </div>

            <div className="card-hdr" style={{ marginTop: 4 }}>
              <span style={{ fontWeight: 700, fontSize: 13.5 }}>实时合规红线监控</span>
              <span className={`badge ${compliance.breach_count === 0 ? 'ok' : 'danger'}`}>
                {compliance.breach_count === 0 ? '全部达标' : `${compliance.breach_count} 项预警/违约`}
              </span>
            </div>
            {compliance.checks.map((c) => (
              <div key={c.key} className={`chk-item ${c.status}`}>
                <div className="chk-top"><span>{c.label}</span><b className="num">{c.value}</b></div>
                <div className="chk-hint">{c.hint}</div>
              </div>
            ))}
          </div>

          {/* Role-Specific Control Console */}
          <div className="card">
            {role.id === 'public_fund' && (
              <>
                <div className="card-hdr">
                  <span className="card-title">公募合同风格与降波配置</span>
                  <span className="badge info">{role.public_fund_style === 'equity' ? '纯股票型 ≥80%' : '固收+混合 ≥60%'}</span>
                </div>
                <div className="seg-2">
                  <button className={`neutral ${role.public_fund_style === 'equity' ? 'on' : ''}`}
                    onClick={() => runAction(() => api.derivAction({ action: 'fund_style', style: 'equity' }), '已切换纯股票型 (≥80%)')}>
                    纯股票型 (≥80%)
                  </button>
                  <button className={`neutral ${role.public_fund_style === 'mixed' ? 'on' : ''}`}
                    onClick={() => runAction(() => api.derivAction({ action: 'fund_style', style: 'mixed' }), '已切换固收+混合 (≥60%)')}>
                    固收+混合型 (≥60%)
                  </button>
                </div>
                <div className="kpi-grid">
                  <div className="kpi"><span className="k">当前股票仓位</span><span className="v num">{compliance.stock_pct}%</span></div>
                  <div className="kpi"><span className="k">流动性(现金+逆回购)</span><span className="v num">{compliance.liq_pct}%</span></div>
                  <div className="kpi"><span className="k">债券+可转债降波仓</span><span className="v num">¥{fmt.big(derivatives.bond_balance + derivatives.cb_balance)}</span></div>
                  <div className="kpi"><span className="k">期指套保对冲率</span><span className="v num">{derivatives.hedge_ratio_pct}%</span></div>
                </div>
                <button className="btn primary" onClick={() => setProSub('deriv')}>前往「衍生品与降波工具」配置对冲</button>
              </>
            )}

            {role.id === 'etf_manager' && (
              <>
                <div className="card-hdr">
                  <span className="card-title">ETF 跟踪偏离与 PCF 控制台</span>
                  <span className={`badge ${etf.alarm_level === 0 ? 'ok' : etf.alarm_level === 1 ? 'warn' : 'danger'}`}>{etf.alarm_cn}</span>
                </div>
                <div className="field-row">
                  <span className="field-lbl">跟踪基准篮子</span>
                  <div className="input-grp">
                    <select value={etf.code} onChange={(e) => runAction(() => api.derivAction({ action: 'etf_select', code: e.target.value }), '已切换 ETF 篮子')}>
                      <option value="ETF_HS300">沪深300ETF (A股核心宽基 · 10只权重)</option>
                      <option value="ETF_TECH">硬科技AI芯片ETF (科创/北证 · 8只权重)</option>
                      <option value="ETF_US">纳指跨境科技ETF (美股 T+0 · 5只权重)</option>
                    </select>
                  </div>
                </div>
                <div className="kpi-grid">
                  <div className="kpi"><span className="k">基准 IOPV 涨幅</span><span className={`v num ${sgn(etf.iopv_ret_pct)}`}>{fmt.pct(etf.iopv_ret_pct, 3)}</span></div>
                  <div className="kpi"><span className="k">组合净值涨幅</span><span className={`v num ${sgn(etf.port_ret_pct)}`}>{fmt.pct(etf.port_ret_pct, 3)}</span></div>
                  <div className="kpi"><span className="k">日跟踪偏离 (红线±{etf.te_red}%)</span><span className="v num">{fmt.pct(etf.daily_dev_pct, 3)}</span></div>
                  <div className="kpi"><span className="k">篮子覆盖 / 现金拖累</span><span className="v num">{etf.covered_pct}% / {etf.cash_drag_pct}%</span></div>
                </div>
                {etf.blocked.length > 0 && (
                  <div className="alert-box warn">受阻成分股：{etf.blocked.map((b) => `${b.name}(${b.reason})`).join('、')}</div>
                )}
                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
                  <input type="checkbox" checked={etf.pcf_cash_sub} onChange={(e) => runAction(() => api.derivAction({ action: 'etf_pcf', enabled: e.target.checked }), '已更新 PCF 现金替代开关')} />
                  启用 PCF 现金替代（涨停/停牌股自动用股指期货多头补齐敞口）
                </label>
                <button className="btn primary" disabled={busy} onClick={() => runAction(() => api.derivAction({ action: 'etf_rebalance', code: etf.code, target_invest: 0.95 }), '一键篮子再平衡完成')}>
                  一键篮子再平衡（消除现金拖累）
                </button>
              </>
            )}

            {role.id === 'market_maker' && (
              <>
                <div className="card-hdr">
                  <span className="card-title">做市商双边报价台</span>
                  <span className={`badge ${market_maker.coverage_pct >= 80 ? 'ok' : 'warn'}`}>覆盖率 {market_maker.coverage_pct}% (目标≥80%)</span>
                </div>
                <div className="meter"><div className={`meter-fill ${market_maker.coverage_pct >= 80 ? 'ok' : 'warn'}`} style={{ width: `${Math.min(100, market_maker.coverage_pct)}%` }} /></div>
                <div className="kpi-grid cols-3">
                  <div className="kpi"><span className="k">累计做市返佣</span><span className="v num up">¥{fmt.cash(market_maker.rebate_earned, 0)}</span></div>
                  <div className="kpi"><span className="k">半价差宽度</span><span className="v num">{market_maker.half_spread_bps} bps</span></div>
                  <div className="kpi"><span className="k">毒流警报</span><span className="v num">{market_maker.toxicity_alerts} 次</span></div>
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button className={`btn ${market_maker.auto_quote ? 'danger' : 'primary'}`} style={{ flex: 1 }}
                    onClick={() => runAction(() => api.mmAction({ action: 'toggle_auto' }), market_maker.auto_quote ? '已停止自动做市' : '已开启自动双边报价')}>
                    {market_maker.auto_quote ? '停止自动双边做市' : '启动自动双边做市'}
                  </button>
                  <button className="btn" onClick={() => runAction(() => api.mmAction({ action: 'hedge_futures' }), '已执行期指对冲')}>期货对冲净头寸</button>
                </div>
                <table className="data-tbl">
                  <thead><tr><th>义务标的</th><th className="r">现价</th><th className="r">头寸(CNY)</th><th className="r">盘口毒性</th></tr></thead>
                  <tbody>
                    {market_maker.symbols.map((ms) => (
                      <tr key={ms.symbol}><td><b>{ms.name}</b></td><td className="r num">{fmt.p(ms.price)}</td><td className="r num">¥{fmt.big(ms.pos_val, 1)}</td><td className="r num">{ms.toxicity}%</td></tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}

            {(role.id === 'quant_manager' || role.id === 'private_hedge' || role.id === 'main_force') && (
              <>
                <div className="card-hdr">
                  <span className="card-title">当前身份核心指标与快捷入口</span>
                  <span className="badge info">解锁 {role.unlocked_tools.length} 项工具</span>
                </div>
                <div className="kpi-grid">
                  <div className="kpi"><span className="k">产品单位净值</span><span className="v num">{funding.nav.toFixed(4)}</span></div>
                  <div className="kpi"><span className="k">组合净敞口</span><span className="v num">{derivatives.net_exposure_pct}%</span></div>
                  <div className="kpi"><span className="k">累计 Carry / 返佣</span><span className="v num up">¥{fmt.big(funding.carry_earned)}</span></div>
                  <div className="kpi"><span className="k">高频日申报数</span><span className="v num">{quant.hft.day_orders} / {quant.hft.day_limit}</span></div>
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {role.id === 'quant_manager' && <button className="btn primary" onClick={() => setProSub('quant')}>进入「四段式量化引擎」</button>}
                  {role.id === 'private_hedge' && <button className="btn primary" onClick={() => setProSub('deriv')}>进入「衍生品与两融工具箱」</button>}
                  {role.id === 'main_force' && <button className="btn primary" onClick={() => setProSub('funding')}>管理「配资利息与过桥到期」</button>}
                  <button className="btn" onClick={() => setProSub('deriv')}>查看全部已解锁工具</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* ================= SUB 2: 4-STAGE QUANT ENGINE ================= */}
      {proSub === 'quant' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="card">
            <div className="card-hdr">
              <div>
                <div className="card-title">高频程序化红线与预设模板</div>
                <div className="card-desc">严格遵守每秒 &lt;300 笔、单日 &lt;20,000 笔监管红线；接近上限自动降频，策略衰减自动离场</div>
              </div>
              <button className="btn danger" onClick={() => runAction(() => api.quantAction({ action: 'kill', flatten: true }), '已一键熔断全部策略并平仓')}>
                第四段 · 一键熔断离场
              </button>
            </div>
            <div className="meter">
              <div className={`meter-fill ${quant.hft.pct_day > 75 ? 'danger' : quant.hft.pct_day > 45 ? 'warn' : 'ok'}`} style={{ width: `${Math.min(100, Math.max(2, quant.hft.pct_day))}%` }} />
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {quant.presets.map((p) => (
                <button key={p.key} className="btn-sm" onClick={() => runAction(() => api.quantAction({ action: 'preset', key: p.key, auto_start: true }), `已添加并启动「${p.name}」`)} title={p.desc}>
                  + 加载「{p.name}」
                </button>
              ))}
            </div>
          </div>

          <div className="grid-2">
            {quant.strategies.map((s) => (
              <div key={s.sid} className="card">
                <div className="card-hdr">
                  <div>
                    <div className="card-title">
                      [{s.sid}] {s.name}
                      <span className={`badge ${s.status === 'RUNNING' ? 'ok' : s.status === 'THROTTLED' ? 'warn' : s.status === 'RETIRED' ? 'danger' : 'muted'}`}>{s.status}</span>
                    </div>
                    <div className="card-desc">{s.desc}</div>
                  </div>
                  <button className={`btn-sm ${s.status === 'RUNNING' ? 'danger' : 'primary'}`}
                    onClick={() => runAction(() => api.quantAction({ action: 'toggle', sid: s.sid }), `策略 ${s.sid} 状态已切换`)}>
                    {s.status === 'RUNNING' || s.status === 'THROTTLED' ? '暂停' : '启动'}
                  </button>
                </div>
                {s.retire_reason && <div className="alert-box danger">自动离场原因：{s.retire_reason}</div>}
                <div className="kpi-grid cols-3">
                  <div className="kpi"><span className="k">胜率 / 笔数</span><span className="v num">{s.win_rate_pct}% ({s.trades})</span></div>
                  <div className="kpi"><span className="k">策略盈亏</span><span className={`v num ${sgn(s.realized_pnl)}`}>{fmt.money(s.realized_pnl, 1)}</span></div>
                  <div className="kpi"><span className="k">识破假墙</span><span className="v num">{s.spoof_blocks} 次</span></div>
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button className="btn-sm" onClick={() => runAction(() => api.quantAction({ action: 'update', sid: s.sid, params: { skip_midday_lull: !s.skip_midday_lull } }), '已更新午盘过滤')}>
                    ① 午盘休眠: {s.skip_midday_lull ? '开' : '关'}
                  </button>
                  <button className="btn-sm" onClick={() => runAction(() => api.quantAction({ action: 'update', sid: s.sid, params: { profit_lock_seal: !s.profit_lock_seal } }), '已更新涨停锁股')}>
                    ③ 涨停盈利锁: {s.profit_lock_seal ? '开' : '关'}
                  </button>
                  <span className="badge muted num">止盈+{s.take_profit_pct}% / 止损-{s.stop_loss_pct}% / 回撤≥{s.max_dd_pct}%退场</span>
                </div>
              </div>
            ))}
          </div>

          <div className="card">
            <div className="card-hdr">
              <div>
                <div className="card-title">第三段 · 股票锁定状态机 ({quant.locks.length})</div>
                <div className="card-desc">涨停强势封板自动盈利锁仓防卖飞；连续止损或触发重点监控自动拉黑冷却防接飞刀</div>
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <select value={lockMode} onChange={(e) => setLockMode(e.target.value as any)}
                  style={{ height: 30, padding: '0 8px', borderRadius: 7, background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', fontSize: 12 }}>
                  <option value="MANUAL_BAN">风险黑名单锁（禁买 {sym}）</option>
                  <option value="MANUAL_HOLD">盈利锁仓（禁卖 {sym}）</option>
                </select>
                <input value={lockDays} onChange={(e) => setLockDays(e.target.value)} className="num"
                  style={{ width: 46, height: 30, textAlign: 'center', borderRadius: 7, background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)' }} />
                <button className="btn-sm primary" onClick={() => runAction(() => api.quantAction({ action: 'lock_stock', symbol: sym, mode: lockMode, days: Number(lockDays) || 3 }), `已锁定 ${sym}`)}>
                  锁定当前股
                </button>
              </div>
            </div>
            {quant.locks.length > 0 ? (
              <div className="grid-3">
                {quant.locks.map((lk) => (
                  <div key={lk.symbol} className="chk-item warn">
                    <div className="chk-top">
                      <span><b>{lk.name}</b> <span className="badge info">{lk.mode}</span></span>
                      <button className="btn-sm" onClick={() => runAction(() => api.quantAction({ action: 'unlock_stock', symbol: lk.symbol }), `已解锁 ${lk.name}`)}>解锁</button>
                    </div>
                    <div className="chk-hint">{lk.reason}{lk.until_day ? ` · 至第${lk.until_day}日` : ''}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted">当前无锁定标的</div>
            )}
          </div>
        </div>
      )}

      {/* ================= SUB 3: DERIVATIVES & TOOLS ================= */}
      {proSub === 'deriv' && <DerivativesDesk />}

      {/* ================= SUB 4: LP & FUNDING PRESSURE ================= */}
      {proSub === 'funding' && <FundingDesk />}
    </div>
  )
}
