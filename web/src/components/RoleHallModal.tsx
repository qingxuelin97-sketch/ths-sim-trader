import { useEffect, useState } from 'react'
import { api, boardTag, fmt, searchStocks, sgn } from '../api'
import { useSim } from '../store'

export function RoleHallModal() {
  const { roleHallOpen, setRoleHallOpen, workbench, refreshTrading, setRightTab, toast } = useSim()
  const [quickDeploy, setQuickDeploy] = useState(true)
  const [busy, setBusy] = useState(false)

  if (!roleHallOpen || !workbench) return null

  const choose = async (role_id: string, tier: number, roleName: string, tierLabel: string) => {
    setBusy(true)
    try {
      await api.roleSelect({ role_id, tier, quick_deploy: quickDeploy })
      toast('ok', `已入职：${roleName}`, `资金档位 ${tierLabel}，专属合规红线与工具已生效`)
      refreshTrading()
      setRoleHallOpen(false)
      setRightTab('role')
    } catch (e: any) {
      toast('error', '切换身份失败', e?.message ?? String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-bg" onClick={() => setRoleHallOpen(false)}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-hdr">
          <div>
            <h2>主控身份与资金体量大厅（6 大身份 × 3 档资金 × 阶梯工具解锁）</h2>
            <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
              选择你的市场角色与管理规模——不同资金体量解锁不同放大/降波工具，并面对截然不同的合规红线、LP 申赎或配资利息压力
            </div>
          </div>
          <button className="tbtn" onClick={() => setRoleHallOpen(false)}>✕ 关闭</button>
        </div>

        <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, padding: '8px 12px', background: 'var(--bg-elevated)', borderRadius: 8, border: '1px solid var(--border)', cursor: 'pointer' }}>
            <input type="checkbox" checked={quickDeploy} onChange={(e) => setQuickDeploy(e.target.checked)} />
            <span>
              <b>公募 / ETF 合规快速建仓开局</b>
              <span className="muted">（勾选后选择公募或 ETF 将自动按基准配置合规底仓，避免开局即触发 80% 仓位或现金拖累红线）</span>
            </span>
          </label>

          <div className="role-grid">
            {workbench.roles_catalog.map((r) => {
              const isCur = workbench.role.id === r.id
              return (
                <div key={r.id} className={`role-card ${isCur ? 'current' : ''}`} style={{ borderTopColor: r.accent }}>
                  <div className="role-card-top">
                    <div>
                      <h3>{r.name}</h3>
                      <span className="badge info" style={{ marginTop: 3 }}>{r.badge}</span>
                    </div>
                    {isCur && <span className="badge ok">当前身份</span>}
                  </div>
                  <p>{r.tagline}</p>
                  <ul className="role-redlines">
                    {r.redlines.map((line, i) => <li key={i}>{line}</li>)}
                  </ul>
                  <div className="tier-btns">
                    {r.tiers.map((t) => {
                      const active = isCur && workbench.role.tier === t.tier
                      return (
                        <button
                          key={t.tier}
                          className={`tier-btn ${active ? 'active' : ''}`}
                          disabled={busy}
                          onClick={() => choose(r.id, t.tier, r.name, t.label)}
                          title={`解锁 ${t.tools.length} 项工具`}
                        >
                          <span className="tn">{t.name}</span>
                          <span className="tc num">{t.label}</span>
                          <span className="tn">{t.tools.length}项工具</span>
                        </button>
                      )
                    })}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}

export function SearchModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { rows, setSym } = useSim()
  const [kw, setKw] = useState('')

  useEffect(() => {
    if (open) setKw('')
  }, [open])

  if (!open) return null
  const hits = searchStocks(rows, kw, 12)

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" style={{ width: 'min(520px, 94vw)' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-hdr">
          <div className="search-box" style={{ flex: 1 }}>
            <span className="muted">⌕</span>
            <input
              autoFocus
              value={kw}
              onChange={(e) => setKw(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && hits[0]) { setSym(hits[0].symbol); onClose() }
                if (e.key === 'Escape') onClose()
              }}
              placeholder="输入股票代码、中文简称或拼音首字母（支持沪深 / 北证 / 美股如 NVDA）"
            />
          </div>
        </div>
        <div className="modal-body" style={{ padding: 8 }}>
          {hits.map((r) => {
            const tag = boardTag(r.board_cn, r.name, r.board)
            return (
              <div
                key={r.symbol}
                className="srow"
                style={{ gridTemplateColumns: 'minmax(0,1fr) 80px 70px' }}
                onClick={() => { setSym(r.symbol); onClose() }}
              >
                <div className="srow-main">
                  <div className="srow-top">
                    <span className="srow-name">{r.name}</span>
                    {tag && <span className={`btag ${tag}`}>{tag}</span>}
                    {r.t0 && <span className="btag t0">T+0</span>}
                  </div>
                  <div className="srow-sub num">{r.code} · {r.board_cn} · {r.sector}</div>
                </div>
                <div className={`srow-px num ${sgn(r.pct)}`}>{r.currency === 'USD' ? '$' : ''}{fmt.p(r.price)}</div>
                <div className={`srow-pct num ${sgn(r.pct)}`}>{fmt.pct(r.pct)}</div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

export function ToastOverlay() {
  const { toasts, dismiss } = useSim()
  if (!toasts.length) return null
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`} onClick={() => dismiss(t.id)}>
          <div className="toast-t">{t.title}</div>
          {t.text && <div className="toast-b">{t.text}</div>}
        </div>
      ))}
    </div>
  )
}
