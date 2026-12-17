import { useState } from 'react'
import { api } from '../api'
import { useSim } from '../store'

export function GuidanceDesk() {
  const { workbench, refreshWorkbench, setRoleHallOpen } = useSim()
  const [kw, setKw] = useState('')

  if (!workbench) return <div className="muted" style={{ padding: 20 }}>正在加载新手引导体系…</div>

  const g = workbench.guidance
  const doneCnt = g.quests.filter((q) => q.done).length
  const pct = g.quests.length ? Math.round((doneCnt / g.quests.length) * 100) : 0
  const filteredGlossary = g.glossary.filter((x) =>
    !kw.trim() || x.term.includes(kw.trim()) || x.explain.includes(kw.trim()) || x.cat.includes(kw.trim()),
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Layer 1: Live Virtual Assistant */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">第一层 · 虚拟风控副手实时研判</span>
          <button
            className="btn-sm"
            onClick={() => api.guideAction({ action: 'toggle' }).then(refreshWorkbench)}
          >
            {g.enabled ? '暂停提示' : '开启提示'}
          </button>
        </div>
        {g.tips.map((t) => (
          <div key={t.id} className={`alert-box ${t.level === 'danger' ? 'danger' : t.level === 'warn' ? 'warn' : 'info'}`}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
              <b>{t.title}</b>
              <button className="muted" onClick={() => api.guideAction({ action: 'dismiss_tip', id: t.id }).then(refreshWorkbench)}>✕</button>
            </div>
            <div>{t.body}</div>
          </div>
        ))}
        {g.tips.length === 0 && <div className="muted">当前盘面无高优提醒，操作一切稳健。</div>}
      </div>

      {/* Layer 2: Interactive 3-Stage Onboarding Quests */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">第二层 · 三阶段成长通关路线</span>
          <span className="badge ok num">{doneCnt} / {g.quests.length} ({pct}%)</span>
        </div>
        <div className="meter">
          <div className="meter-fill ok" style={{ width: `${pct}%` }} />
        </div>
        {g.quests.map((q) => (
          <div key={q.id} className={`chk-item ${q.done ? 'ok' : ''}`} style={{ borderLeftColor: q.done ? 'var(--ok)' : 'var(--border-strong)' }}>
            <div className="chk-top">
              <span style={{ textDecoration: q.done ? 'line-through' : 'none', opacity: q.done ? 0.72 : 1 }}>
                {q.done ? '✓ ' : '○ '}{q.title}
              </span>
              <span className="muted" style={{ fontSize: 10 }}>{q.stage.split('·')[0]}</span>
            </div>
          </div>
        ))}
        <button className="btn-primary" onClick={() => setRoleHallOpen(true)}>
          打开「身份大厅」体验不同资金体量与工具
        </button>
      </div>

      {/* Layer 3: Plain-Chinese Glossary */}
      <div className="card">
        <div className="card-hdr">
          <span className="card-title">第三层 · 实战机制白话词典</span>
          <span className="muted">{filteredGlossary.length} 条</span>
        </div>
        <div className="search-box">
          <span className="muted">⌕</span>
          <input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="搜索术语（如：假墙、双十、PCF、北交所、过桥）" />
        </div>
        {filteredGlossary.map((item, i) => (
          <div key={i} style={{ padding: '7px 0', borderBottom: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
              <b style={{ fontSize: 12.5 }}>{item.term}</b>
              <span className="badge info">{item.cat}</span>
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', lineHeight: 1.55 }}>{item.explain}</div>
          </div>
        ))}
      </div>
    </div>
  )
}
