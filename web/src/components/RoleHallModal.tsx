import { useEffect, useState } from 'react'
import { api, fmt } from '../api'
import { useSim } from '../store'

interface Acct {
  role_id: string; name: string; short: string; owner: string; kind: string; kind_cn: string; tier: number
  tier_name: string; initial: number; equity: number; pnl: number; positions: number; live_orders: number; opened_date: string
}
interface Profiles {
  active: string; person_equity: number; accounts: Acct[]
  catalog: { role_id: string; name: string; short: string; badge: string; accent: string
    tiers: { tier: number; name: string; label: string; capital: number }[]; opened: Acct | null }[]
}

/** 身份账户：6 个身份各自独立账户（首次进入时开户，切换不清空；监管视为本人关联账户） */
export function RoleHall({ onChosen }: { onChosen?: () => void }) {
  const { workbench, refreshTrading, refreshWorkbench, toast, alert, confirm, table } = useSim()
  const [prof, setProf] = useState<Profiles | null>(null)
  const [quickDeploy, setQuickDeploy] = useState(true)
  const [busy, setBusy] = useState(false)
  const load = () => api.x<Profiles>('profiles').then(setProf).catch(() => {})
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t) }, [])
  if (!workbench || !prof) return <div className="w-empty">正在加载…</div>

  const act = async (role_id: string, tier: number | null, label: string, reset: boolean) => {
    setBusy(true)
    try {
      const r = await api.x<any>('role_switch', { role_id, tier, quick_deploy: reset && quickDeploy, reset }, true)
      toast('ok', r.reopened ? '已开户' : '已切换账户', r.msg || label)
      refreshTrading()
      refreshWorkbench()
      table.invalidate()
      load()
      onChosen?.()
    } catch (e: any) {
      await alert(<><div>操作失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const open = async (role_id: string, tier: number, roleName: string, tierLabel: string, opened: Acct | null) => {
    if (opened && opened.tier === tier) {
      if (prof.active !== role_id) await act(role_id, null, roleName, false)
      return
    }
    const msg = opened
      ? <div>按 {tierLabel} 重新开立「{roleName}」账户？<br /><span className="w-dim">只清空这个身份自己的持仓和委托，其他身份账户不受影响。</span></div>
      : <div>开立「{roleName}」账户，初始资金 {tierLabel}？<br /><span className="w-dim">每个身份是独立账户，之后切换身份不会清空。</span></div>
    if (!(await confirm(msg, { title: opened ? '重开身份账户' : '开立身份账户' }))) return
    await act(role_id, tier, `${roleName} · ${tierLabel}`, true)
  }

  return (
    <div className="w-stack">
      <div className="rh-person">
        <span>本人名下 <b className="num">{prof.accounts.length}</b> 个身份账户，合计资产 <b className="num">{fmt.cash(prof.person_equity)}</b></span>
        <span className="w-dim">监管把这些账户视为同一投资者的关联账户：异常交易、ST 买入上限、举牌持股合并计算</span>
      </div>
      <table className="dt num">
        <thead><tr><th className="l">身份账户</th><th className="l">账户性质</th><th className="l">资金档</th><th>总资产</th><th>盈亏</th><th>持仓</th><th>挂单</th><th className="c">操作</th></tr></thead>
        <tbody>
          {prof.accounts.map((a) => (
            <tr key={a.role_id} className={a.role_id === prof.active ? 'sel' : ''}>
              <td className="l"><b>{a.short}</b> <span className="w-dim">{a.owner}</span></td>
              <td className="l">{a.kind_cn}</td>
              <td className="l">{a.tier_name}</td>
              <td>{fmt.cash(a.equity)}</td>
              <td className={a.pnl > 0 ? 'up' : a.pnl < 0 ? 'down' : ''}>{a.pnl >= 0 ? '+' : ''}{fmt.cash(a.pnl)}</td>
              <td>{a.positions}</td>
              <td>{a.live_orders}</td>
              <td className="c">
                {a.role_id === prof.active
                  ? <span className="tag red">当前</span>
                  : <button className="btn btn-def" disabled={busy} onClick={() => act(a.role_id, null, a.short, false)}>切换</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <label className="chk">
        <input type="checkbox" checked={quickDeploy} onChange={(e) => setQuickDeploy(e.target.checked)} />
        开立公募 / ETF 账户时按指数权重一键建仓（满足股票仓位与现金比例）
      </label>
      <div className="rh-grid">
        {prof.catalog.map((r) => {
          const meta = workbench.roles_catalog.find((x) => x.id === r.role_id)
          const isCur = prof.active === r.role_id
          return (
            <section key={r.role_id} className={`rh-card ${isCur ? 'cur' : ''}`}>
              <div className="rh-hd" style={{ borderLeftColor: r.accent }}>
                <b>{r.name}</b>
                <span className="tag">{r.badge}</span>
                {r.opened ? <span className={`tag ${isCur ? 'red' : 'blue'}`}>{isCur ? '当前账户' : '已开户'}</span> : <span className="tag">未开户</span>}
              </div>
              {meta && <div className="rh-tag">{meta.tagline}</div>}
              {meta && <ul className="w-list">{meta.redlines.map((l, i) => <li key={i}>{l}</li>)}</ul>}
              <div className="rh-tiers">
                {r.tiers.map((t) => {
                  const on = r.opened && r.opened.tier === t.tier
                  const tools = meta?.tiers.find((x) => x.tier === t.tier)?.tools ?? []
                  return (
                    <button
                      key={t.tier}
                      className={`rh-tier ${on ? 'on' : ''}`}
                      disabled={busy}
                      onClick={() => open(r.role_id, t.tier, r.name, t.label, r.opened)}
                      title={(on ? '切换到该账户' : r.opened ? '按此资金档重开该身份账户' : '按此资金档开户') + '\n工具：' + tools.map((x) => workbench.tools_catalog[x]?.name ?? x).join('、')}
                    >
                      <span className="rh-tn">{t.name}</span>
                      <b className="num">{t.label}</b>
                      <span className="rh-tn">{on ? (isCur ? '当前' : '切换') : r.opened ? '重开' : '开户'}</span>
                    </button>
                  )
                })}
              </div>
            </section>
          )
        })}
      </div>
    </div>
  )
}
