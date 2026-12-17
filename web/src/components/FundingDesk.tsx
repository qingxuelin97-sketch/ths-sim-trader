import { useState } from 'react'
import { api, fmt, sgn } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV, Meter } from '../views/ProDeskView'
import { useAction } from '../windows/useAction'

/** 配资与资金压力：LP / 投委会施压、主力配资与过桥资金 */
export function FundingDesk() {
  const { workbench } = useSim()
  const { run, busy } = useAction()
  const [amt, setAmt] = useState('5000000')
  const [kind, setKind] = useState<'peizi' | 'bridge'>('peizi')
  const [days, setDays] = useState('15')
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const f = workbench.funding
  const lev = f.leverage
  const fund = (payload: Record<string, unknown>, ok: string) => run(() => api.fundingAction(payload), ok)
  const lvl = f.ic_pressure >= 65 ? 'danger' : f.ic_pressure >= 40 ? 'warn' : 'ok'

  return (
    <div className="w-cols">
      <div className="w-col">
        <Group
          title={f.mode === 'leverage' ? '资金方风控施压' : '上级 / 投委会业绩施压'}
          extra={<span className={`tag ${lvl === 'danger' ? 'red' : lvl === 'warn' ? 'orange' : 'green'}`}>压力值 {f.ic_pressure.toFixed(0)} / 100</span>}
        >
          <Meter pct={f.ic_pressure} level={lvl} />
          <KV cols={3} items={[
            ['单位净值', f.nav.toFixed(4)],
            ['最大回撤', `${f.drawdown_pct.toFixed(2)}%`, f.drawdown_pct > 5 ? 'down' : ''],
            ['同类排名', `前 ${f.peer_rank_pct.toFixed(0)}%`],
            ['高水位', f.high_water_mark.toFixed(4)],
            ['累计管理费', fmt.big(f.mgmt_fee_earned)],
            ['累计业绩报酬', fmt.big(f.carry_earned)],
          ]} />
          {f.ic_directives.map((d, i) => (
            <div key={i} className={`note ${d.severity === 'high' ? 'red' : ''}`}><b>[{d.date} 投委会指令]</b> {d.msg}</div>
          ))}
        </Group>

        {f.mode !== 'leverage' ? (
          <Group title="出资人（LP）结构与申赎" extra={<span className="w-dim num">累计管理费 {fmt.big(f.mgmt_fee_earned)}</span>}>
            <table className="dt num">
              <thead><tr><th className="l">出资人</th><th>规模</th><th>锁定期</th><th>满意度</th><th>恐慌回撤线</th><th>今日申赎</th></tr></thead>
              <tbody>
                {f.lps.map((lp) => (
                  <tr key={lp.code} title={lp.note}>
                    <td className="l">{lp.name}</td><td>{fmt.big(lp.aum)}</td><td>{lp.lockup_days}日</td>
                    <td className={lp.mood < 45 ? 'down' : lp.mood < 65 ? 'warn-t' : 'up'}>{lp.mood.toFixed(0)}</td>
                    <td>{lp.panic_dd_pct}%</td>
                    <td className={sgn(lp.net_flow_today)}>{lp.net_flow_today === 0 ? '--' : `${lp.net_flow_today > 0 ? '净申购' : '净赎回'} ${fmt.big(Math.abs(lp.net_flow_today), 1)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {f.lps.length === 0 && <div className="dt-empty">没有外部出资人</div>}
          </Group>
        ) : (
          <Group title="主力场外配资与过桥资金" extra={<span className={`tag ${lev.own_nav < lev.liq_ratio ? 'red' : lev.own_nav < lev.warn_ratio ? 'orange' : 'green'}`}>劣后净值 {lev.own_nav.toFixed(3)}</span>}>
            <KV cols={2} items={[
              ['自有劣后权益', fmt.cash(lev.own_equity)],
              [`优先配资（年化 ${lev.peizi_annual_rate_pct}%）`, fmt.cash(lev.peizi_principal)],
              ['每日利息（停牌照扣）', `-${fmt.cash(lev.daily_interest_est, 0)}`, 'down'],
              ['预警线 / 强平线', `${lev.warn_ratio} / ${lev.liq_ratio}`],
              ['累计资金成本', fmt.cash(lev.total_funding_cost, 0)],
            ]} />
            <div className="btn-row">
              <span className="ot-k">金额</span>
              <input className="ot-in num" style={{ width: 120 }} value={amt} onChange={(e) => setAmt(e.target.value)} />
              <select className="ot-in" value={kind} onChange={(e) => setKind(e.target.value as 'peizi' | 'bridge')}>
                <option value="peizi">优先配资</option>
                <option value="bridge">过桥资金</option>
              </select>
              <span className="ot-k">天数</span>
              <input className="ot-in num" style={{ width: 48 }} value={days} disabled={kind !== 'bridge'} onChange={(e) => setDays(e.target.value)} />
            </div>
            <div className="btn-row">
              <button className="btn btn-red" disabled={busy} onClick={() => fund({ action: 'borrow_peizi', amount: Number(amt), kind, days: Number(days) || 15 }, '融资放款到账')}>
                借入{kind === 'bridge' ? '过桥资金' : '优先配资'}
              </button>
              <button className="btn" disabled={busy} onClick={() => fund({ action: 'repay_debt', amount: Number(amt) }, '已归还配资')}>归还配资</button>
            </div>
          </Group>
        )}
      </div>
      <div className="w-col">
        {f.mode === 'leverage' && (
          <Group title={`过桥资金到期（${lev.bridges.length}）`}>
            <table className="dt num">
              <thead><tr><th className="l">编号</th><th>本金</th><th>应计利息</th><th>剩余天数</th><th>到期日</th><th className="l">状态</th><th /></tr></thead>
              <tbody>
                {lev.bridges.map((b) => (
                  <tr key={b.lid}>
                    <td className="l">#{b.lid}</td><td>{fmt.big(b.principal)}</td><td>{fmt.cash(b.accrued_interest, 0)}</td>
                    <td className={b.days_left <= 3 ? 'down' : ''}>{b.days_left}</td><td>第{b.due_day}日</td>
                    <td className={`l ${b.defaulted ? 'down' : ''}`}>{b.defaulted ? '已逾期（罚息30%）' : '正常'}</td>
                    <td><button className="btn sm" disabled={busy} onClick={() => fund({ action: 'repay_debt', amount: b.principal + b.accrued_interest + 1, lid: b.lid }, `已结清过桥 #${b.lid}`)}>立即结清</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {lev.bridges.length === 0 && <div className="dt-empty">没有过桥资金</div>}
          </Group>
        )}
        <Group title="资金与风控事件">
          <div className="dt-wrap" style={{ maxHeight: 420 }}>
            <table className="dt num">
              <thead><tr><th className="l">日期</th><th className="l">事件</th><th className="l">说明</th></tr></thead>
              <tbody>
                {f.events.slice(0, 40).map((ev, i) => (
                  <tr key={i}><td className="l">{ev.date}</td><td className={`l ${ev.level === 'danger' || ev.level === 'high' ? 'down' : ''}`}>{ev.title}</td><td className="l dt-msg">{ev.detail}</td></tr>
                ))}
              </tbody>
            </table>
            {f.events.length === 0 && <div className="dt-empty">暂无事件。推进交易日后记录 LP 申赎、投委会指令、配资利息与过桥到期。</div>}
          </div>
        </Group>
      </div>
    </div>
  )
}
