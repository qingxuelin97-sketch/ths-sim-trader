import { useState } from 'react'
import { api } from '../api'
import { useSim } from '../store'

/** 身份选择：6 种身份 × 3 档资金规模（可选公募/ETF 合规快速建仓） */
export function RoleHall({ onChosen }: { onChosen?: () => void }) {
  const { workbench, refreshTrading, refreshWorkbench, toast, alert, confirm, table } = useSim()
  const [quickDeploy, setQuickDeploy] = useState(true)
  const [busy, setBusy] = useState(false)
  if (!workbench) return <div className="w-empty">正在加载…</div>

  const choose = async (role_id: string, tier: number, roleName: string, tierLabel: string) => {
    const cur = workbench.role
    if (cur.id === role_id && cur.tier === tier) return
    const ok = await confirm(
      <div>确认切换为「{roleName}」，资金规模 {tierLabel}？<br /><span className="w-dim">切换后账户按新身份的资金与规则重新开局。</span></div>,
      { title: '切换身份' },
    )
    if (!ok) return
    setBusy(true)
    try {
      await api.roleSelect({ role_id, tier, quick_deploy: quickDeploy })
      toast('ok', `已切换为：${roleName}`, `资金规模 ${tierLabel}，专属红线与工具已生效`)
      refreshTrading()
      refreshWorkbench()
      table.invalidate()
      onChosen?.()
    } catch (e: any) {
      await alert(<><div>切换身份失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="w-stack">
      <label className="chk">
        <input type="checkbox" checked={quickDeploy} onChange={(e) => setQuickDeploy(e.target.checked)} />
        公募 / ETF 合规快速建仓开局（自动配齐合规底仓）
      </label>
      <div className="rh-grid">
        {workbench.roles_catalog.map((r) => {
          const isCur = workbench.role.id === r.id
          return (
            <section key={r.id} className={`rh-card ${isCur ? 'cur' : ''}`}>
              <div className="rh-hd" style={{ borderLeftColor: r.accent }}>
                <b>{r.name}</b>
                <span className="tag">{r.badge}</span>
                {isCur && <span className="tag red">当前身份</span>}
              </div>
              <div className="rh-tag">{r.tagline}</div>
              <ul className="w-list">{r.redlines.map((l, i) => <li key={i}>{l}</li>)}</ul>
              <div className="rh-tiers">
                {r.tiers.map((t) => {
                  const active = isCur && workbench.role.tier === t.tier
                  return (
                    <button
                      key={t.tier}
                      className={`rh-tier ${active ? 'on' : ''}`}
                      disabled={busy}
                      onClick={() => choose(r.id, t.tier, r.name, t.label)}
                      title={t.tools.map((x) => workbench.tools_catalog[x]?.name ?? x).join('、')}
                    >
                      <span className="rh-tn">{t.name}</span>
                      <b className="num">{t.label}</b>
                      <span className="rh-tn">{t.tools.length} 项工具</span>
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
