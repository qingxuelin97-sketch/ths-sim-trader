import { useState } from 'react'
import { api } from '../api'
import { useSim, type ReviewSub } from '../store'

export function ReviewView() {
  const { workbench, reg, reviewSub, setReviewSub, setRoleHallOpen, refreshWorkbench } = useSim()
  const [kw, setKw] = useState('')

  if (!workbench) return <div className="muted" style={{ padding: 32 }}>正在加载复盘与引导中心…</div>

  const g = workbench.guidance
  const doneCnt = g.quests.filter((q) => q.done).length
  const pct = g.quests.length ? Math.round((doneCnt / g.quests.length) * 100) : 0
  const filteredGlossary = g.glossary.filter((x) =>
    !kw.trim() || x.term.includes(kw.trim()) || x.explain.includes(kw.trim()) || x.cat.includes(kw.trim()),
  )

  const SUBS: { id: ReviewSub; label: string; count?: number }[] = [
    { id: 'debrief', label: '每日复盘与监管', count: g.debriefs.length },
    { id: 'guide', label: '副手研判与成长任务', count: g.tips.length },
    { id: 'glossary', label: '实战规则与白话词典', count: g.glossary.length },
  ]

  return (
    <div className="page-wrap">
      <div className="page-top">
        <div>
          <h1 className="page-title">复盘与成长引导</h1>
          <p className="page-sub">盘后绩效与合规打分、实时风控副手建议、三阶段通关路线与白话金融术语百科</p>
        </div>
        <div className="subnav">
          {SUBS.map((s) => (
            <button key={s.id} className={`subtab ${reviewSub === s.id ? 'on' : ''}`} onClick={() => setReviewSub(s.id)}>
              {s.label}
              {s.count !== undefined && s.count > 0 && <span className="cnt num">{s.count}</span>}
            </button>
          ))}
        </div>
      </div>

      {/* ================= SUB 1: DEBRIEF & REGULATION ================= */}
      {reviewSub === 'debrief' && (
        <div className="grid-2">
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">每日盘后体检报告</span>
              <span className="muted" style={{ fontSize: 12 }}>点击顶部「收盘」即可生成</span>
            </div>
            {g.debriefs.length > 0 ? (
              g.debriefs.map((d, i) => (
                <div key={i} className="chk-item ok">
                  <div className="chk-top">
                    <b>第 {d.day} 日 ({d.date}) · {d.role_name}</b>
                    <span className={`badge ${d.grade === 'S' || d.grade === 'A' ? 'ok' : d.grade === 'B' ? 'info' : 'danger'}`}>
                      {d.score}分 ({d.grade}级)
                    </span>
                  </div>
                  {d.lines.map((ln, k) => (
                    <div key={k} className="chk-hint">• {ln}</div>
                  ))}
                </div>
              ))
            ) : (
              <div className="empty-state" style={{ padding: '24px 10px' }}>
                <div className="empty-title">暂无盘后体检记录</div>
                <div className="empty-desc">推进至当日 15:00 收盘后，系统会自动评估你的合规零违约率、交易节律与工具损益。</div>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-hdr">
              <span className="card-title">账户异常交易监管档案</span>
              <span className={`badge ${(reg?.user.level ?? -1) >= 0 ? 'danger' : 'ok'}`}>
                {reg?.user.measure || '零违规 · 合规良好'}
              </span>
            </div>
            {(reg?.user.cases || []).length > 0 ? (
              reg!.user.cases.map((c, i) => (
                <div key={i} className="chk-item breach">
                  <div className="chk-top"><b>{c.name} · {c.kind}</b><span className="num muted">{c.date} {c.time}</span></div>
                  <div className="chk-hint">{c.detail}（措施：{c.measure}）</div>
                </div>
              ))
            ) : (
              <div className="empty-state" style={{ padding: '24px 10px' }}>
                <div className="empty-title">账户监管记录清白</div>
                <div className="empty-desc">未触发虚假申报、拉抬打压、维持涨跌停或高频异常交易警示。</div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================= SUB 2: ASSISTANT & QUESTS ================= */}
      {reviewSub === 'guide' && (
        <div className="grid-2">
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">实时风控副手研判</span>
              <button className="btn-sm" onClick={() => api.guideAction({ action: 'toggle' }).then(refreshWorkbench)}>
                {g.enabled ? '暂停提示' : '开启提示'}
              </button>
            </div>
            {g.tips.map((t) => (
              <div key={t.id} className={`alert-box ${t.level === 'danger' ? 'danger' : t.level === 'warn' ? 'warn' : 'info'}`}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <b>{t.title}</b>
                  <button className="muted" onClick={() => api.guideAction({ action: 'dismiss_tip', id: t.id }).then(refreshWorkbench)}>✕</button>
                </div>
                <div>{t.body}</div>
              </div>
            ))}
            {g.tips.length === 0 && <div className="muted">当前盘面一切稳健，暂无高优预警。</div>}
          </div>

          <div className="card">
            <div className="card-hdr">
              <span className="card-title">三阶段新手成长路线</span>
              <span className="badge ok num">{doneCnt} / {g.quests.length} ({pct}%)</span>
            </div>
            <div className="meter"><div className="meter-fill ok" style={{ width: `${pct}%` }} /></div>
            {g.quests.map((q) => (
              <div key={q.id} className="chk-item" style={{ borderLeftColor: q.done ? 'var(--ok)' : 'var(--border-strong)' }}>
                <div className="chk-top">
                  <span style={{ opacity: q.done ? 0.78 : 1 }}>
                    <b style={{ color: q.done ? 'var(--ok)' : 'var(--text-muted)', marginRight: 6 }}>{q.done ? '✓' : '○'}</b>
                    {q.title}
                  </span>
                  <span className={`badge ${q.done ? 'ok' : 'muted'}`}>{q.done ? '已完成' : q.stage.split('·')[0]}</span>
                </div>
              </div>
            ))}
            <button className="btn primary" onClick={() => setRoleHallOpen(true)}>打开身份大厅体验全部 6 大角色</button>
          </div>
        </div>
      )}

      {/* ================= SUB 3: GLOSSARY & RULES ================= */}
      {reviewSub === 'glossary' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">白话金融与实战机制词典</span>
              <input
                value={kw}
                onChange={(e) => setKw(e.target.value)}
                placeholder="搜索术语（如：假墙、双十、PCF、北交所、过桥）"
                style={{ width: 320, height: 34, padding: '0 12px', borderRadius: 9, background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)' }}
              />
            </div>
            <div className="grid-3">
              {filteredGlossary.map((item, i) => (
                <div key={i} className="kpi" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <b style={{ fontSize: 13.5 }}>{item.term}</b>
                    <span className="badge info">{item.cat}</span>
                  </div>
                  <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.55 }}>{item.explain}</div>
                </div>
              ))}
            </div>
          </div>

          {reg && (
            <div className="card">
              <div className="card-hdr"><span className="card-title">交易所异常交易与五级监管规则清单</span></div>
              <div className="grid-3">
                {reg.rules.map((r, i) => (
                  <div key={i} className="kpi">
                    <b style={{ fontSize: 13, display: 'block', marginBottom: 4 }}>{r.name}</b>
                    <span style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.5 }}>{r.rule}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
