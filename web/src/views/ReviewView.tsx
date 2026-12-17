import { useState } from 'react'
import { api } from '../api'
import { Group, Tabs } from '../shell/Dialogs'
import { useSim } from '../store'
import { Meter } from './ProDeskView'

type RTab = 'debrief' | 'guide' | 'glossary' | 'rules'

/** 智能助手：每日复盘 / 新手引导 / 白话词典 / 交易规则 */
export function ReviewView({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const { workbench, reg, refreshWorkbench, openWin, ctl, confirm } = useSim()
  const [kw, setKw] = useState('')
  const t = (['debrief', 'guide', 'glossary', 'rules'].includes(tab ?? '') ? tab : 'debrief') as RTab
  if (!workbench) return <div className="w-empty">正在加载…</div>
  const g = workbench.guidance
  const done = g.quests.filter((q) => q.done).length
  const pct = g.quests.length ? Math.round((done / g.quests.length) * 100) : 0
  const k = kw.trim()
  const gloss = g.glossary.filter((x) => !k || x.term.includes(k) || x.explain.includes(k) || x.cat.includes(k))

  return (
    <div className="w-stack">
      <Tabs<RTab> value={t} onChange={onTab} tabs={[['debrief', '每日复盘'], ['guide', '新手引导'], ['glossary', '白话词典'], ['rules', '交易规则']]} />

      {t === 'debrief' && (
        <div className="w-cols">
          <div className="w-col">
            <Group
              title="盘后体检报告"
              extra={<button className="btn sm" onClick={async () => { if (await confirm('推进到今日 15:00 收盘并生成复盘？', { title: '跑到收盘' })) ctl('run_to_close') }}>跑到收盘生成</button>}
            >
              {g.debriefs.map((d, i) => (
                <div key={i} className="db-card">
                  <div className="db-hd num">
                    <b>第 {d.day} 日（{d.date}）· {d.role_name}</b>
                    <span className={`tag ${d.grade === 'S' || d.grade === 'A' ? 'green' : d.grade === 'B' ? 'blue' : 'red'}`}>{d.score} 分 · {d.grade} 级</span>
                  </div>
                  <div className="db-kv num">净值 {d.nav.toFixed(4)}　回撤 {d.dd_pct}%　违约 {d.breach_count} 次　当日成交 {d.fills_today} 笔</div>
                  <ul className="w-list">{d.lines.map((ln, j) => <li key={j}>{ln}</li>)}</ul>
                </div>
              ))}
              {g.debriefs.length === 0 && <div className="dt-empty">暂无复盘。推进到 15:00 收盘后自动生成：合规零违约率、交易节律与工具损益。</div>}
            </Group>
          </div>
          <div className="w-col">
            <Group title="账户监管档案" extra={<span className={`tag ${(reg?.user.level ?? -1) >= 0 ? 'red' : 'green'}`}>{reg?.user.measure || '零违规'}</span>}>
              <table className="dt num">
                <thead><tr><th className="l">日期</th><th className="l">股票</th><th className="l">类型</th><th className="l">明细</th><th className="l">措施</th></tr></thead>
                <tbody>
                  {(reg?.user.cases ?? []).map((c, i) => (
                    <tr key={i}><td className="l">{c.date} {c.time}</td><td className="l">{c.name}</td><td className="l down">{c.kind}</td><td className="l dt-msg">{c.detail}</td><td className="l">{c.measure}</td></tr>
                  ))}
                </tbody>
              </table>
              {(reg?.user.cases ?? []).length === 0 && <div className="dt-empty">未触发虚假申报、拉抬打压、维持涨跌停或高频异常交易。</div>}
              {(reg?.user.restricted ?? []).length > 0 && (
                <div className="note red">限制交易：{reg!.user.restricted.map((r) => `${r.name}（至第${r.until_day}日）`).join('、')}</div>
              )}
            </Group>
            <Group title="交易所公告">
              <div className="dt-wrap" style={{ maxHeight: 260 }}>
                <table className="dt num">
                  <thead><tr><th className="l">日期</th><th className="l">股票</th><th className="l">类型</th><th className="l">内容</th></tr></thead>
                  <tbody>
                    {(reg?.announcements ?? []).slice(0, 40).map((a, i) => (
                      <tr key={i}><td className="l">{a.date}</td><td className="l">{a.name}</td><td className={`l ${a.suspend ? 'down' : ''}`}>{a.kind}</td><td className="l dt-msg">{a.detail}</td></tr>
                    ))}
                  </tbody>
                </table>
                {(reg?.announcements ?? []).length === 0 && <div className="dt-empty">暂无公告</div>}
              </div>
            </Group>
          </div>
        </div>
      )}

      {t === 'guide' && (
        <div className="w-cols">
          <div className="w-col">
            <Group title="风控副手提示" extra={<button className="btn sm" onClick={() => api.guideAction({ action: 'toggle' }).then(refreshWorkbench)}>{g.enabled ? '暂停提示' : '开启提示'}</button>}>
              {g.tips.map((tp) => (
                <div key={tp.id} className={`note ${tp.level === 'danger' ? 'red' : tp.level === 'warn' ? '' : 'blue'}`}>
                  <div className="note-hd"><b>{tp.title}</b><button className="win-x" onClick={() => api.guideAction({ action: 'dismiss_tip', id: tp.id }).then(refreshWorkbench)} title="忽略">×</button></div>
                  <div>{tp.body}</div>
                </div>
              ))}
              {g.tips.length === 0 && <div className="dt-empty">当前盘面稳健，暂无提示。</div>}
            </Group>
          </div>
          <div className="w-col">
            <Group title="三阶段成长任务" extra={<span className="tag green num">{done} / {g.quests.length}（{pct}%）</span>}>
              <Meter pct={pct} level="ok" />
              <table className="dt">
                <thead><tr><th className="l">阶段</th><th className="l">任务</th><th className="c">状态</th></tr></thead>
                <tbody>
                  {g.quests.map((q) => (
                    <tr key={q.id}><td className="l">{q.stage}</td><td className="l">{q.title}</td><td className={`c ${q.done ? 'st-ok' : 'st-idle'}`}>{q.done ? '✓ 完成' : '未完成'}</td></tr>
                  ))}
                </tbody>
              </table>
              <div className="btn-row"><button className="btn btn-def" onClick={() => openWin('role', 'hall')}>打开身份中心</button></div>
            </Group>
          </div>
        </div>
      )}

      {t === 'glossary' && (
        <Group title="白话金融与交易机制词典" extra={<input className="ot-in" style={{ width: 260 }} value={kw} onChange={(e) => setKw(e.target.value)} placeholder="搜索术语：假墙、双十、PCF、过桥…" />}>
          <table className="dt">
            <thead><tr><th className="l" style={{ width: 150 }}>术语</th><th className="l" style={{ width: 90 }}>分类</th><th className="l">白话解释</th></tr></thead>
            <tbody>{gloss.map((x, i) => <tr key={i}><td className="l"><b>{x.term}</b></td><td className="l">{x.cat}</td><td className="l dt-msg wrap">{x.explain}</td></tr>)}</tbody>
          </table>
          {gloss.length === 0 && <div className="dt-empty">没有匹配的术语</div>}
        </Group>
      )}

      {t === 'rules' && (
        <Group title="交易所异常交易认定与监管措施">
          <table className="dt">
            <thead><tr><th className="l" style={{ width: 160 }}>规则</th><th className="l">认定标准 / 措施</th></tr></thead>
            <tbody>{(reg?.rules ?? []).map((r, i) => <tr key={i}><td className="l"><b>{r.name}</b></td><td className="l dt-msg wrap">{r.rule}</td></tr>)}</tbody>
          </table>
          <table className="dt" style={{ marginTop: 8 }}>
            <thead><tr><th className="l" style={{ width: 160 }}>板块</th><th className="l">涨跌幅 / 申报规则</th></tr></thead>
            <tbody>
              <tr><td className="l">沪深主板</td><td className="l wrap">涨跌幅 ±10%；买入 100 股整数倍；限价单笔 ≤100 万股；T+1；连续竞价有效申报价格范围 ±2%（价格笼子）</td></tr>
              <tr><td className="l">创业板</td><td className="l wrap">涨跌幅 ±20%；买入 100 股整数倍；限价单笔 ≤30 万股，市价 ≤15 万股；T+1</td></tr>
              <tr><td className="l">科创板</td><td className="l wrap">涨跌幅 ±20%；单笔买入 ≥200 股，超出部分按 1 股递增；限价单笔 ≤10 万股；T+1</td></tr>
              <tr><td className="l">北交所</td><td className="l wrap">涨跌幅 ±30%；单笔 ≥100 股，超出按 1 股递增；有效申报价格范围 ±5%；T+1</td></tr>
              <tr><td className="l">风险警示（ST）</td><td className="l wrap">涨跌幅 ±10%；仅对 ST 股：单账户当日累计买入不超过 50 万股</td></tr>
              <tr><td className="l">美股</td><td className="l wrap">T+0；1 股起；无固定涨跌停（LULD 波动保护）；USD 报价，账户按汇率折算人民币</td></tr>
            </tbody>
          </table>
        </Group>
      )}
    </div>
  )
}
