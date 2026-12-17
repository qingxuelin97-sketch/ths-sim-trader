import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { useSim } from '../store'

export function RoleDesk() {
  const { sym, workbench, setRoleHallOpen, setRightTab, refreshTrading, toast } = useSim()
  const [busy, setBusy] = useState(false)
  const [lockMode, setLockMode] = useState<'MANUAL_BAN' | 'MANUAL_HOLD'>('MANUAL_BAN')
  const [lockDays, setLockDays] = useState('3')

  if (!workbench) return <div className="muted" style={{ padding: 20 }}>正在加载角色工作台…</div>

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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Active Role Summary Banner */}
      <div className="card" style={{ borderTop: `3px solid ${role.accent}` }}>
        <div className="card-hdr">
          <div>
            <div className="card-title">
              {role.name}
              <span className="badge info">{role.tier_info.name} ({role.tier_info.label})</span>
            </div>
            <div className="card-sub" style={{ marginTop: 2 }}>{role.tagline}</div>
          </div>
          <button className="btn-sm accent" onClick={() => setRoleHallOpen(true)}>切换身份</button>
        </div>
      </div>

      {/* Live Compliance Redlines Checklist */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">实时合规红线监控</span>
          <span className={`badge ${compliance.breach_count === 0 ? 'ok' : 'danger'}`}>
            {compliance.breach_count === 0 ? '全部达标' : `${compliance.breach_count} 项预警/违约`}
          </span>
        </div>
        {compliance.checks.map((c) => (
          <div key={c.key} className={`chk-item ${c.status}`}>
            <div className="chk-top">
              <span>{c.label}</span>
              <b className="num">{c.value}</b>
            </div>
            <div className="chk-hint">{c.hint}</div>
          </div>
        ))}
      </div>

      {/* ================= ROLE 1: PUBLIC FUND ================= */}
      {role.id === 'public_fund' && (
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">公募合同风格与降波配置</span>
            <span className="badge info">{role.public_fund_style === 'equity' ? '股票型 ≥80%' : '固收+混合 ≥60%'}</span>
          </div>
          <div className="seg-2">
            <button
              className={`neutral ${role.public_fund_style === 'equity' ? 'on' : ''}`}
              onClick={() => runAction(() => api.derivAction({ action: 'fund_style', style: 'equity' }), '已切换为纯股票型基金 (下限80%)')}
            >
              纯股票型 (≥80%)
            </button>
            <button
              className={`neutral ${role.public_fund_style === 'mixed' ? 'on' : ''}`}
              onClick={() => runAction(() => api.derivAction({ action: 'fund_style', style: 'mixed' }), '已切换为固收+混合型 (下限60%)')}
            >
              固收+混合型 (≥60%)
            </button>
          </div>
          <div className="kpi-grid">
            <div className="kpi"><span className="k">当前股票仓位</span><span className="v num">{compliance.stock_pct}%</span></div>
            <div className="kpi"><span className="k">流动性(现金+逆回购)</span><span className="v num">{compliance.liq_pct}%</span></div>
            <div className="kpi"><span className="k">债券+可转债降波仓</span><span className="v num">¥{fmt.big(derivatives.bond_balance + derivatives.cb_balance)}</span></div>
            <div className="kpi"><span className="k">期指套保对冲率</span><span className="v num">{derivatives.hedge_ratio_pct}%</span></div>
          </div>
          <button className="btn-primary" onClick={() => setRightTab('deriv')}>
            前往「工具箱」配置逆回购 / 债券 / 股指对冲
          </button>
        </div>
      )}

      {/* ================= ROLE 2: ETF MANAGER ================= */}
      {role.id === 'etf_manager' && (
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">ETF 跟踪偏离红线控制台</span>
            <span className={`badge ${etf.alarm_level === 0 ? 'ok' : etf.alarm_level === 1 ? 'warn' : 'danger'}`}>
              {etf.alarm_cn}
            </span>
          </div>

          <div className="field-row">
            <span className="field-lbl">选择跟踪标的指数篮子</span>
            <div className="input-grp">
              <select
                value={etf.code}
                onChange={(e) => runAction(() => api.derivAction({ action: 'etf_select', code: e.target.value }), '已切换跟踪 ETF 篮子')}
              >
                <option value="ETF_HS300">沪深300ETF (A股核心宽基 · 10只权重)</option>
                <option value="ETF_TECH">硬科技AI芯片ETF (含科创/北证 · 8只权重)</option>
                <option value="ETF_US">纳指跨境科技ETF (美股 T+0 · 5只权重)</option>
              </select>
            </div>
          </div>

          <div className="kpi-grid">
            <div className="kpi">
              <span className="k">基准 IOPV 涨幅</span>
              <span className={`v num ${sgn(etf.iopv_ret_pct)}`}>{fmt.pct(etf.iopv_ret_pct, 3)}</span>
            </div>
            <div className="kpi">
              <span className="k">组合净值涨幅</span>
              <span className={`v num ${sgn(etf.port_ret_pct)}`}>{fmt.pct(etf.port_ret_pct, 3)}</span>
            </div>
            <div className="kpi">
              <span className="k">日跟踪偏离 (红线±{etf.te_red}%)</span>
              <span className={`v num ${Math.abs(etf.daily_dev_pct) >= etf.te_red ? 'danger' : ''}`}>{fmt.pct(etf.daily_dev_pct, 3)}</span>
            </div>
            <div className="kpi">
              <span className="k">篮子覆盖 / 现金拖累</span>
              <span className="v num">{etf.covered_pct}% / {etf.cash_drag_pct}%</span>
            </div>
          </div>

          {etf.blocked.length > 0 && (
            <div className="alert-box warn">
              <b>受阻成分股 ({etf.blocked.length}只)：</b>
              {etf.blocked.map((b) => `${b.name}(${b.reason})`).join('、')}
            </div>
          )}

          <div className="card-hdr">
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={etf.pcf_cash_sub}
                onChange={(e) => runAction(() => api.derivAction({ action: 'etf_pcf', enabled: e.target.checked }), '已更新 PCF 现金替代开关')}
              />
              启用 PCF 现金替代（受阻股自动以股指期货多头补齐敞口）
            </label>
          </div>

          <button
            className="btn-primary"
            disabled={busy}
            onClick={() => runAction(() => api.derivAction({ action: 'etf_rebalance', code: etf.code, target_invest: 0.95 }), '一键篮子再平衡完成')}
          >
            ⚡ 一键篮子再平衡（消除现金拖累）
          </button>
        </div>
      )}

      {/* ================= ROLE 3: QUANT MANAGER (4-Stage Lifecycle!) ================= */}
      {role.id === 'quant_manager' && (
        <>
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">高频程序化红线实时仪表</span>
              <span className="num muted">日 {quant.hft.day_orders} / {quant.hft.day_limit}</span>
            </div>
            <div className="meter">
              <div
                className={`meter-fill ${quant.hft.pct_day > 75 ? 'danger' : quant.hft.pct_day > 45 ? 'warn' : 'ok'}`}
                style={{ width: `${Math.min(100, Math.max(2, quant.hft.pct_day))}%` }}
              />
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {quant.presets.map((p) => (
                <button
                  key={p.key}
                  className="btn-sm"
                  onClick={() => runAction(() => api.quantAction({ action: 'preset', key: p.key, auto_start: true }), `已新增并启动策略「${p.name}」`)}
                  title={p.desc}
                >
                  + {p.name}
                </button>
              ))}
              <button
                className="btn-sm danger"
                style={{ marginLeft: 'auto' }}
                onClick={() => runAction(() => api.quantAction({ action: 'kill', flatten: true }), '已触发第四段一键熔断停机并平仓')}
              >
                ⛔ 一键熔断离场
              </button>
            </div>
          </div>

          {/* Strategy Cards */}
          {quant.strategies.map((s) => (
            <div key={s.sid} className="card">
              <div className="card-hdr">
                <div>
                  <span className="card-title">
                    [{s.sid}] {s.name}
                    <span className={`badge ${s.status === 'RUNNING' ? 'ok' : s.status === 'THROTTLED' ? 'warn' : s.status === 'RETIRED' ? 'danger' : 'muted'}`}>
                      {s.status}
                    </span>
                  </span>
                  <div className="card-sub">{s.desc}</div>
                </div>
                <button
                  className={`btn-sm ${s.status === 'RUNNING' ? 'danger' : 'accent'}`}
                  onClick={() => runAction(() => api.quantAction({ action: 'toggle', sid: s.sid }), `策略 ${s.sid} 状态已切换`)}
                >
                  {s.status === 'RUNNING' || s.status === 'THROTTLED' ? '暂停' : '启动'}
                </button>
              </div>
              {s.retire_reason && <div className="alert-box danger">离场原因：{s.retire_reason}</div>}
              <div className="kpi-grid cols-3">
                <div className="kpi"><span className="k">胜率 / 笔数</span><span className="v num">{s.win_rate_pct}% ({s.trades})</span></div>
                <div className="kpi"><span className="k">已实现盈亏</span><span className={`v num ${sgn(s.realized_pnl)}`}>{fmt.money(s.realized_pnl, 1)}</span></div>
                <div className="kpi"><span className="k">拦截假墙次</span><span className="v num">{s.spoof_blocks} 次</span></div>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, fontSize: 11 }} className="muted">
                <span>①买: 池={s.universe} · {s.skip_midday_lull ? '避午盘' : '全天候'}</span>
                <span>②卖: 盈+{s.take_profit_pct}% / 损-{s.stop_loss_pct}% / 时{s.time_stop_min}m</span>
                <span>③锁: {s.profit_lock_seal ? '涨停盈利锁' : '关'} / 黑名单{s.risk_lock_days}日</span>
                <span>④退: 回撤≥{s.max_dd_pct}%熔断</span>
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  className="btn-sm"
                  onClick={() => runAction(() => api.quantAction({ action: 'update', sid: s.sid, params: { skip_midday_lull: !s.skip_midday_lull } }), '已切换午盘时段过滤')}
                >
                  午盘过滤: {s.skip_midday_lull ? '开' : '关'}
                </button>
                <button
                  className="btn-sm"
                  onClick={() => runAction(() => api.quantAction({ action: 'update', sid: s.sid, params: { profit_lock_seal: !s.profit_lock_seal } }), '已切换涨停盈利锁股')}
                >
                  涨停锁股: {s.profit_lock_seal ? '开' : '关'}
                </button>
              </div>
            </div>
          ))}

          {/* Stage 3: Stock Lock Machine */}
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">第三段 · 股票锁定状态机 ({quant.locks.length})</span>
              <span className="muted" style={{ fontSize: 11 }}>盈利防卖飞 / 风险防接飞刀</span>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <select
                value={lockMode}
                onChange={(e) => setLockMode(e.target.value as any)}
                style={{ flex: 1, height: 28, background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5, padding: '0 6px', fontSize: 11.5 }}
              >
                <option value="MANUAL_BAN">风控黑名单锁（禁买 {sym}）</option>
                <option value="MANUAL_HOLD">盈利锁仓（禁卖 {sym}）</option>
              </select>
              <input
                value={lockDays}
                onChange={(e) => setLockDays(e.target.value)}
                style={{ width: 44, height: 28, textAlign: 'center', background: 'var(--bg-surface)', border: '1px solid var(--border-strong)', borderRadius: 5 }}
                title="冷却天数"
              />
              <button
                className="btn-sm accent"
                onClick={() => runAction(() => api.quantAction({ action: 'lock_stock', symbol: sym, mode: lockMode, days: Number(lockDays) || 3 }), `已锁定 ${sym}`)}
              >
                锁定当前股
              </button>
            </div>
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
        </>
      )}

      {/* ================= ROLE 4: PRIVATE HEDGE ================= */}
      {role.id === 'private_hedge' && (
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">私募生死线与高水位 Carry</span>
            <span className="num">NAV <b>{funding.nav.toFixed(4)}</b></span>
          </div>
          <div className="kpi-grid">
            <div className="kpi"><span className="k">预警线 / 清盘线</span><span className="v num">0.850 / 0.750</span></div>
            <div className="kpi"><span className="k">高水位 HWM</span><span className="v num">{funding.high_water_mark.toFixed(4)}</span></div>
            <div className="kpi"><span className="k">累计 20% Carry</span><span className="v num up">¥{fmt.big(funding.carry_earned)}</span></div>
            <div className="kpi"><span className="k">净敞口 / 对冲率</span><span className="v num">{derivatives.net_exposure_pct}% / {derivatives.hedge_ratio_pct}%</span></div>
          </div>
          <button className="btn-primary" onClick={() => setRightTab('deriv')}>
            前往「工具箱」操作两融 / 期指 / 黑天鹅期权
          </button>
        </div>
      )}

      {/* ================= ROLE 5: MAIN FORCE ================= */}
      {role.id === 'main_force' && (
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">主力操盘杠杆与控异动态势</span>
            <span className="badge warn">劣后净值 {funding.leverage.own_nav.toFixed(3)}</span>
          </div>
          <div className="kpi-grid">
            <div className="kpi"><span className="k">自有劣后权益</span><span className="v num">¥{fmt.big(funding.leverage.own_equity)}</span></div>
            <div className="kpi"><span className="k">优先配资负债</span><span className="v num">¥{fmt.big(funding.leverage.peizi_principal)}</span></div>
            <div className="kpi"><span className="k">每日预计利息</span><span className="v num danger">-¥{fmt.cash(funding.leverage.daily_interest_est, 0)}/日</span></div>
            <div className="kpi"><span className="k">过桥借款笔数</span><span className="v num">{funding.leverage.bridges.length} 笔</span></div>
          </div>
          <button className="btn-primary" onClick={() => setRightTab('funding')}>
            打开「资金压力」管理配资与过桥到期日
          </button>
        </div>
      )}

      {/* ================= ROLE 6: MARKET MAKER ================= */}
      {role.id === 'market_maker' && (
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">做市商双边报价交易台</span>
            <span className={`badge ${market_maker.coverage_pct >= 80 ? 'ok' : 'warn'}`}>
              覆盖率 {market_maker.coverage_pct}% (目标≥80%)
            </span>
          </div>
          <div className="meter">
            <div className={`meter-fill ${market_maker.coverage_pct >= 80 ? 'ok' : 'warn'}`} style={{ width: `${Math.min(100, market_maker.coverage_pct)}%` }} />
          </div>
          <div className="kpi-grid cols-3">
            <div className="kpi"><span className="k">做市返佣</span><span className="v num up">¥{fmt.cash(market_maker.rebate_earned, 0)}</span></div>
            <div className="kpi"><span className="k">半价差(bps)</span><span className="v num">{market_maker.half_spread_bps}</span></div>
            <div className="kpi"><span className="k">毒流警报</span><span className="v num">{market_maker.toxicity_alerts}次</span></div>
          </div>
          <div style={{ display: 'flex', gap: 6 }}>
            <button
              className={`btn-primary ${market_maker.auto_quote ? 'danger' : ''}`}
              style={{ flex: 1 }}
              onClick={() => runAction(() => api.mmAction({ action: 'toggle_auto' }), market_maker.auto_quote ? '已停止自动双边做市' : '已开启自动双边报价引擎')}
            >
              {market_maker.auto_quote ? '⏸ 停止自动双边做市' : '▶ 启动自动双边做市'}
            </button>
            <button
              className="btn-sm"
              onClick={() => runAction(() => api.mmAction({ action: 'hedge_futures' }), '已执行股指期货净头寸对冲')}
            >
              期货对冲头寸
            </button>
          </div>
          <div className="field-row">
            <div className="field-lbl"><span>目标半价差宽度 (遇毒流自动×1.8保护)</span><b className="num">{market_maker.half_spread_bps} bps</b></div>
            <input
              type="range" min={8} max={60} step={2}
              value={market_maker.half_spread_bps}
              onChange={(e) => api.mmAction({ action: 'set_spread', bps: Number(e.target.value) }).then(refreshTrading)}
            />
          </div>
          <table className="tbl">
            <thead><tr><th>义务标的</th><th className="r">现价</th><th className="r">头寸(CNY)</th><th className="r">盘口毒性</th></tr></thead>
            <tbody>
              {market_maker.symbols.map((ms) => (
                <tr key={ms.symbol}>
                  <td><b>{ms.name}</b></td>
                  <td className="r num">{fmt.p(ms.price)}</td>
                  <td className="r num">¥{fmt.big(ms.pos_val, 1)}</td>
                  <td className="r num"><span className={ms.toxicity > 30 ? 'danger' : 'muted'}>{ms.toxicity}%</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
