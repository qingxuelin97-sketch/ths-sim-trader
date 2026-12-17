import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { useSim } from '../store'

export function FundingDesk() {
  const { workbench, refreshTrading, toast } = useSim()
  const [amt, setAmt] = useState('5000000')
  const [kind, setKind] = useState<'peizi' | 'bridge'>('peizi')
  const [days, setDays] = useState('15')

  if (!workbench) return <div className="muted" style={{ padding: 20 }}>正在加载资金压力面板…</div>

  const f = workbench.funding
  const lev = f.leverage

  const runFund = async (payload: Record<string, unknown>, okTitle: string) => {
    try {
      await api.fundingAction(payload)
      toast('ok', okTitle)
      refreshTrading()
    } catch (e: any) {
      toast('error', '操作失败', e?.message ?? String(e))
    }
  }

  return (
    <div className="grid-2">
      {/* Left: Pressure Gauge & LP/Leverage Details */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div className="card">
          <div className="card-hdr">
            <span className="card-title">
              {f.mode === 'leverage' ? '资金方风控施压指数' : '上级 / 投委会业绩施压仪表'}
            </span>
            <span className={`badge ${f.ic_pressure >= 65 ? 'danger' : f.ic_pressure >= 40 ? 'warn' : 'ok'}`}>
              压力值 {f.ic_pressure.toFixed(0)} / 100
            </span>
          </div>
          <div className="meter">
            <div className={`meter-fill ${f.ic_pressure >= 65 ? 'danger' : f.ic_pressure >= 40 ? 'warn' : 'ok'}`} style={{ width: `${Math.min(100, Math.max(4, f.ic_pressure))}%` }} />
          </div>
          <div className="kpi-grid cols-3">
            <div className="kpi"><span className="k">当前单位净值</span><span className="v num">{f.nav.toFixed(4)}</span></div>
            <div className="kpi"><span className="k">最大回撤</span><span className={`v num ${f.drawdown_pct > 5 ? 'danger' : ''}`}>{f.drawdown_pct.toFixed(2)}%</span></div>
            <div className="kpi"><span className="k">同类排名</span><span className="v num">前 {f.peer_rank_pct.toFixed(0)}%</span></div>
          </div>
          {f.ic_directives.map((d, i) => (
            <div key={i} className={`alert-box ${d.severity === 'high' ? 'danger' : 'warn'}`}>
              <b>[{d.date} 投委会指令]</b> {d.msg}
            </div>
          ))}
        </div>

        {f.mode !== 'leverage' ? (
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">出资人 LP 结构穿透与申赎博弈</span>
              <span className="muted num" style={{ fontSize: 12 }}>累计管理费 ¥{fmt.big(f.mgmt_fee_earned)}</span>
            </div>
            {f.lps.map((lp) => (
              <div key={lp.code} className="chk-item" style={{ borderLeftColor: lp.mood < 45 ? 'var(--danger)' : lp.mood < 65 ? 'var(--amber)' : 'var(--ok)' }}>
                <div className="chk-top">
                  <b>{lp.name}</b>
                  <span className="num"><b>¥{fmt.big(lp.aum)}</b> · 满意度 <b>{lp.mood.toFixed(0)}</b></span>
                </div>
                <div className="meter" style={{ height: 5 }}>
                  <div className={`meter-fill ${lp.mood < 45 ? 'danger' : lp.mood < 65 ? 'warn' : 'ok'}`} style={{ width: `${lp.mood}%` }} />
                </div>
                <div className="chk-hint">
                  锁定期 {lp.lockup_days}日 · 赎回触发回撤 {lp.panic_dd_pct}%
                  {lp.net_flow_today !== 0 && (
                    <b className={`num ${sgn(lp.net_flow_today)}`} style={{ marginLeft: 8 }}>
                      今日{lp.net_flow_today > 0 ? '净申购' : '净赎回'} {fmt.money(lp.net_flow_today, 1)}
                    </b>
                  )}
                </div>
                <div className="chk-hint">{lp.note}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">主力场外配资与过桥资金</span>
              <span className={`badge ${lev.own_nav < lev.liq_ratio ? 'danger' : lev.own_nav < lev.warn_ratio ? 'warn' : 'ok'}`}>
                劣后净值 {lev.own_nav.toFixed(3)}
              </span>
            </div>
            <div className="kpi-grid">
              <div className="kpi"><span className="k">自有劣后权益</span><span className="v num">¥{fmt.big(lev.own_equity)}</span></div>
              <div className="kpi"><span className="k">优先配资 ({lev.peizi_annual_rate_pct}%)</span><span className="v num">¥{fmt.big(lev.peizi_principal)}</span></div>
              <div className="kpi"><span className="k">每日流血利息 (停牌照扣)</span><span className="v num danger">-¥{fmt.cash(lev.daily_interest_est, 0)}</span></div>
              <div className="kpi"><span className="k">预警线 / 强平线</span><span className="v num">{lev.warn_ratio} / {lev.liq_ratio}</span></div>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 100px 60px', gap: 6 }}>
              <input value={amt} onChange={(e) => setAmt(e.target.value)} className="num" style={{ height: 34, padding: '0 10px', background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', borderRadius: 8 }} />
              <select value={kind} onChange={(e) => setKind(e.target.value as any)} style={{ height: 34, background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', borderRadius: 8 }}>
                <option value="peizi">优先配资</option>
                <option value="bridge">过桥资金</option>
              </select>
              <input value={days} onChange={(e) => setDays(e.target.value)} className="num" disabled={kind !== 'bridge'} style={{ height: 34, textAlign: 'center', background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', borderRadius: 8 }} />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn-sm buy" style={{ flex: 1, height: 34 }} onClick={() => runFund({ action: 'borrow_peizi', amount: Number(amt), kind, days: Number(days) || 15 }, '融资放款到账')}>
                借入{kind === 'bridge' ? '过桥资金' : '优先配资'}
              </button>
              <button className="btn-sm" style={{ flex: 1, height: 34 }} onClick={() => runFund({ action: 'repay_debt', amount: Number(amt) }, '已归还配资')}>
                归还配资
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Right: Bridge Loans & Funding Event Timeline */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {f.mode === 'leverage' && lev.bridges.length > 0 && (
          <div className="card">
            <div className="card-hdr"><span className="card-title">过桥资金到期倒计时 ({lev.bridges.length})</span></div>
            {lev.bridges.map((b) => (
              <div key={b.lid} className={`chk-item ${b.defaulted ? 'breach' : b.days_left <= 3 ? 'warn' : 'ok'}`}>
                <div className="chk-top">
                  <span><b>过桥 #{b.lid}</b> · 本金 ¥{fmt.big(b.principal)}</span>
                  <span className={`badge ${b.defaulted ? 'danger' : b.days_left <= 3 ? 'warn' : 'info'}`}>
                    {b.defaulted ? '已逾期(罚息30%!)' : `剩余 ${b.days_left} 日`}
                  </span>
                </div>
                <div className="chk-top" style={{ marginTop: 4 }}>
                  <span className="chk-hint">应计利息 ¥{fmt.cash(b.accrued_interest, 0)} · 第 {b.due_day} 日到期</span>
                  <button className="btn-sm primary" onClick={() => runFund({ action: 'repay_debt', amount: b.principal + b.accrued_interest + 1, lid: b.lid }, `已结清过桥 #${b.lid}`)}>
                    立即结清
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="card">
          <div className="card-hdr"><span className="card-title">资金与风控事件流</span></div>
          {f.events.length > 0 ? (
            f.events.slice(0, 14).map((ev, i) => (
              <div key={i} style={{ padding: '8px 0', borderBottom: '1px solid var(--border)', fontSize: 12.5 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <b>{ev.title}</b>
                  <span className="muted num">{ev.date}</span>
                </div>
                <div className="muted" style={{ marginTop: 2 }}>{ev.detail}</div>
              </div>
            ))
          ) : (
            <div className="empty-state" style={{ padding: '24px 10px' }}>
              <div className="empty-title">暂无资金风控事件</div>
              <div className="empty-desc">推进交易日后将实时记录 LP 申赎潮、投委会施压指令、每日配资利息与过桥到期扣款。</div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
