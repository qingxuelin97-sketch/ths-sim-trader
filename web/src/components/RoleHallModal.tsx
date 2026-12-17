import { useEffect, useState } from 'react'
import { api, boardTag, fmt, searchStocks, sgn } from '../api'
import { IconSearch } from './NavIcons'
import { useSim } from '../store'

export function RoleHallModal() {
  const { roleHallOpen, setRoleHallOpen, workbench, refreshTrading, setNav, setProSub, toast } = useSim()
  const [quickDeploy, setQuickDeploy] = useState(true)
  const [busy, setBusy] = useState(false)

  if (!roleHallOpen || !workbench) return null

  const choose = async (role_id: string, tier: number, roleName: string, tierLabel: string) => {
    setBusy(true)
    try {
      await api.roleSelect({ role_id, tier, quick_deploy: quickDeploy })
      toast('ok', `已切换为：${roleName}`, `资金规模 ${tierLabel}，专属红线与工具已生效`)
      refreshTrading()
      setRoleHallOpen(false)
      if ((quickDeploy && (role_id === 'public_fund' || role_id === 'etf_manager')) || role_id === 'market_maker') {
        setNav('portfolio')
      } else {
        setProSub('role')
        setNav('pro')
      }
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
            <h2>主控身份与资金规模大厅</h2>
            <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>
              6 大市场角色 × 3 档管理规模 · 不同资金体量阶梯解锁衍生品与风控工具
            </div>
          </div>
          <button className="btn-sm" onClick={() => setRoleHallOpen(false)}>✕ 关闭</button>
        </div>

        <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <label style={{
            display: 'flex', alignItems: 'center', gap: 10, fontSize: 13,
            padding: '10px 14px', background: 'var(--bg-elevated)', borderRadius: 10,
            border: '1px solid var(--border)', cursor: 'pointer',
          }}>
            <input type="checkbox" checked={quickDeploy} onChange={(e) => setQuickDeploy(e.target.checked)} />
            <span>
              <b>公募 / ETF 合规快速建仓开局</b>
              <span className="muted">（勾选后自动配齐合规底仓，并直接跳转「资产与持仓」查看全部可卖持仓明细）</span>
            </span>
          </label>

          <div className="role-grid">
            {workbench.roles_catalog.map((r) => {
              const isCur = workbench.role.id === r.id
              return (
                <div key={r.id} className={`role-card ${isCur ? 'current' : ''}`} style={{ borderTopColor: r.accent }}>
                  <div className="card-hdr">
                    <div>
                      <h3>{r.name}</h3>
                      <span className="badge info" style={{ marginTop: 4 }}>{r.badge}</span>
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
  const { rows, openTradeFor } = useSim()
  const [kw, setKw] = useState('')

  useEffect(() => {
    if (open) setKw('')
  }, [open])

  if (!open) return null
  const hits = searchStocks(rows, kw, 12)

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" style={{ width: 'min(560px, 94vw)' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-hdr">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: 1 }}>
            <IconSearch size={16} />
            <input
              autoFocus
              value={kw}
              onChange={(e) => setKw(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && hits[0]) { openTradeFor(hits[0].symbol, 'BUY'); onClose() }
                if (e.key === 'Escape') onClose()
              }}
              placeholder="输入股票代码、中文简称或拼音首字母（支持沪深 / 北证 / 美股如 NVDA）"
              style={{ flex: 1, border: 'none', background: 'transparent', fontSize: 14, color: 'var(--text-primary)' }}
            />
          </div>
          <button className="btn-sm" onClick={onClose}>ESC</button>
        </div>
        <div className="modal-body" style={{ padding: 8 }}>
          <table className="data-tbl">
            <tbody>
              {hits.map((r) => {
                const tag = boardTag(r.board_cn, r.name, r.board)
                return (
                  <tr key={r.symbol} style={{ cursor: 'pointer' }} onClick={() => { openTradeFor(r.symbol, 'BUY'); onClose() }}>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <b>{r.name}</b>
                        {tag && <span className={`btag ${tag}`}>{tag}</span>}
                        {r.t0 && <span className="btag t0">T+0</span>}
                      </div>
                      <div className="muted num" style={{ fontSize: 11.5 }}>{r.code} · {r.board_cn} · {r.sector}</div>
                    </td>
                    <td className={`r num ${sgn(r.pct)}`} style={{ fontWeight: 700 }}>
                      {r.currency === 'USD' ? '$' : '¥'}{fmt.p(r.price)}
                    </td>
                    <td className={`r num ${sgn(r.pct)}`} style={{ fontWeight: 600 }}>
                      {fmt.pct(r.pct)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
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
