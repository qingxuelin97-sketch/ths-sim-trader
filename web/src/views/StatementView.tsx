import { useEffect, useState } from 'react'
import { api, fmt, sgn } from '../api'
import { Group } from '../shell/Dialogs'
import type { Account } from '../types'
import { KV } from './ProDeskView'

type Entry = {
  id: number; date: string; time: string; kind: string; symbol: string; oid: number | null
  qty: number; net: number; fee: number; balance: number; realized: number
}
type Point = { date: string; time: string; equity: number; pnl: number }
type Stock = {
  symbol: string; name: string; bought: number; sold: number; held: number
  fees: number; realized: number; floating: number; pnl: number
}
type Report = { role: string; owner: string; date: string; migrated: boolean }
type Journal = Report & { entries: Entry[]; truncated: boolean }
type Performance = Report & {
  basis: number; net_flow: number; fees: number; drawdown_pct: number
  return_pct: number; points: Point[]; symbols: Stock[]
}

const headers = ['日期', '时间', '业务', '代码', '委托号', '股数', '费用', '发生额', '现金余额', '已实现盈亏']

function exportRows(rows: Entry[], owner: string, date: string) {
  const quote = (value: string | number | null) => {
    const v = typeof value === 'string' && /^[=+@\-\t\r]/.test(value) ? "'" + value : String(value ?? '')
    return '"' + v.replace(/"/g, '""') + '"'
  }
  const data = rows.map(r => [r.date, r.time, r.kind, r.symbol, r.oid, r.qty, r.fee, r.net, r.balance, r.realized].map(quote).join(','))
  const blob = new Blob(['\uFEFF', [headers.join(','), ...data].join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const link = document.createElement('a')
  link.download = owner + '-资金流水-' + date + '.csv'
  link.href = URL.createObjectURL(blob)
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

function Ledger({ report }: { report: Journal }) {
  const [kind, setKind] = useState('')
  const [date, setDate] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const entries = report.entries
  const kinds = Array.from(new Set(entries.map(r => r.kind)))
  const dates = Array.from(new Set(entries.map(r => r.date)))
  const term = query.trim().toLowerCase()
  const data = entries.filter(r => (!kind || kind === r.kind) && (!date || date === r.date) &&
    (!term || r.symbol.toLowerCase().includes(term) || String(r.oid ?? '').includes(term)))
  const pages = Math.max(1, Math.ceil(data.length / 50))
  const current = Math.min(page, pages - 1)
  const rows = data.slice(current * 50, current * 50 + 50)
  return <Group title={report.owner + '　资金流水（人民币元）'} extra={
    <button className="btn sm" disabled={!data.length} onClick={() => exportRows(data, report.owner, report.date)}>导出筛选结果 CSV</button>
  }>
    <div className="stmt-filter">
      <select aria-label="交易日期" value={date} onChange={e => { setDate(e.target.value); setPage(0) }}>
        <option value="">全部日期</option>{dates.map(d => <option key={d}>{d}</option>)}
      </select>
      <select aria-label="业务类型" value={kind} onChange={e => { setKind(e.target.value); setPage(0) }}>
        <option value="">全部业务</option>{kinds.map(k => <option key={k}>{k}</option>)}
      </select>
      <input aria-label="代码或委托号" placeholder="代码或委托号" value={query} onChange={e => { setQuery(e.target.value); setPage(0) }} />
      <button className="btn sm" onClick={() => { setDate(''); setKind(''); setQuery(''); setPage(0) }}>清除筛选</button>
      <span className="stmt-count num">{data.length} 笔　净发生额 {fmt.cash(data.reduce((sum, r) => sum + r.net, 0))} 元</span>
      <button className="btn sm" disabled={!current} onClick={() => setPage(current - 1)}>上一页</button>
      <span>{current + 1}/{pages}</span>
      <button className="btn sm" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button>
    </div>
    <div className="dt-wrap">
      <table className="dt num"><thead><tr>{headers.map((h, i) => <th className={i < 4 ? 'l' : ''} key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.id}>
          <td className="l">{r.date}</td><td className="l">{r.time}</td><td className="l">{r.kind}</td>
          <td className="l">{r.symbol || '—'}</td><td>{r.oid ?? '—'}</td><td>{r.qty ? fmt.int(r.qty) : '—'}</td>
          <td>{fmt.cash(r.fee)}</td><td className={sgn(r.net)}>{fmt.cash(r.net)}</td><td>{fmt.cash(r.balance)}</td>
          <td className={sgn(r.realized)}>{r.realized ? fmt.cash(r.realized) : '—'}</td>
        </tr>)}</tbody>
      </table>
      {!rows.length && <div className="dt-empty">{entries.length ? '没有符合筛选条件的流水' : '暂无资金变动。成交、利息和资金划转会在结算后显示。'}</div>}
    </div>
    <div className="stmt-note">{report.truncated && '仅保留最近 10,000 笔。'}发生额已扣除费用。买入股数为正，卖出为负。委托冻结不改变现金余额。</div>
  </Group>
}

function Curve({ points }: { points: Point[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const i = Math.min(hover ?? points.length - 1, points.length - 1)
  const point = points[i]
  const values = points.map(p => p.pnl)
  const hi = Math.max(1, ...values)
  const lo = Math.min(-1, ...values)
  const x = (index: number) => 105 + 840 * index / Math.max(1, points.length - 1)
  const y = (v: number) => 12 + 101 * (hi - v) / (hi - lo)
  return <div className="stmt-curve num">
    <div>{point.date}　{point.time}　　 净资产 {fmt.cash(point.equity)}　　累计盈亏 <b className={sgn(point.pnl)}>{fmt.cash(point.pnl)}</b> 元</div>
    <svg viewBox="0 0 980 140" role="img" aria-label="按采样顺序展示的累计盈亏曲线" onPointerLeave={() => setHover(null)}
      onPointerMove={e => {
        const bounds = e.currentTarget.getBoundingClientRect()
        const fraction = ((e.clientX - bounds.left) * 980 / bounds.width - 105) / 840
        setHover(Math.round(Math.max(0, Math.min(1, fraction)) * (points.length - 1)))
      }}>
      {[hi, (lo + hi) / 2, lo].map(v => <g key={v}>
        <line x1="105" x2="945" y1={y(v)} y2={y(v)} stroke="#d7e0ea" />
        <text textAnchor="end" x="98" y={y(v) + 4}>{fmt.cash(v)}</text>
      </g>)}
      <line x1="105" x2="945" y1={y(0)} y2={y(0)} stroke="#808b99" strokeDasharray="4 3" />
      <polyline points={values.map((v, j) => x(j) + ',' + y(v)).join(' ')} stroke="#215eaa" strokeWidth="1.8" fill="none" />
      <line x1={x(i)} x2={x(i)} y1="12" y2="113" stroke="#7097c2" strokeDasharray="3 3" />
      <circle cx={x(i)} cy={y(point.pnl)} r="3.5" fill="#215eaa" />
      <text x="105" y="132">{points[0].date} {points[0].time}</text>
      <text textAnchor="end" x="945" y="132">{points[points.length - 1].date} {points[points.length - 1].time}</text>
    </svg>
  </div>
}

function Analysis({ report: r }: { report: Performance }) {
  return <>
    <Group title={r.owner + '　累计盈亏（人民币元）'} extra="每 5 个模拟交易分钟采样，另含当前值">
      <KV cols={5} items={[
        ['期初净资产', fmt.cash(r.basis)], ['净申购额', fmt.cash(r.net_flow)],
        ['累计盈亏 / 期初净资产', fmt.pct(r.return_pct, 3), sgn(r.return_pct)],
        ['最大回撤（采样）', fmt.pp(r.drawdown_pct, 3)], ['累计费用', fmt.cash(r.fees)],
      ]} />
      <Curve points={r.points} />
      <div className="stmt-note">净资产已扣除融资、配资和过桥负债。累计盈亏和回撤剔除产品净申购额。</div>
    </Group>
    <Group title="个股盈亏（含已清仓股票）" extra="按人民币计价，已扣交易费用">
      <div className="dt-wrap">
        <table className="dt num"><thead><tr>
          <th className="l">证券</th><th>累计买入</th><th>累计卖出</th><th>持仓</th><th>费用</th>
          <th>已实现盈亏</th><th>浮动盈亏</th><th>合计盈亏</th>
        </tr></thead><tbody>{r.symbols.map(s => <tr key={s.symbol}>
          <td className="l">{s.name} <span className="w-dim">{s.symbol}</span></td>
          <td>{fmt.int(s.bought)}</td><td>{fmt.int(s.sold)}</td><td>{fmt.int(s.held)}</td><td>{fmt.cash(s.fees)}</td>
          <td className={sgn(s.realized)}>{fmt.cash(s.realized)}</td><td className={sgn(s.floating)}>{fmt.cash(s.floating)}</td>
          <td className={sgn(s.pnl)}>{fmt.cash(s.pnl)}</td>
        </tr>)}</tbody></table>
        {!r.symbols.length && <div className="dt-empty">暂无股票持仓或成交</div>}
      </div>
    </Group>
  </>
}

export function StatementView({ section, account }: { section: 'ledger' | 'performance'; account: Account }) {
  const [report, setReport] = useState<Journal | Performance>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const version = section === 'ledger' ? account.sequence : 0
  useEffect(() => {
    let live = true
    let timer: number
    const update = async () => {
      try {
        const data = await api.x<Journal | Performance>('statement', { section })
        if (!live || data.role !== account.role) return
        setReport(data)
        setError('')
      } catch (e) {
        if (live) setError(e instanceof Error ? e.message : '读取失败')
      } finally {
        if (live && section === 'performance') timer = window.setTimeout(update, 2500)
      }
    }
    void update()
    return () => { live = false; clearTimeout(timer) }
  }, [section, account.role, version, retry])
  if (error) return <div role="alert">账户查询失败，{error} <button className="btn sm" onClick={() => setRetry(n => n + 1)}>重试</button></div>
  if (!report) return <div className="dt-empty">正在读取账户…</div>
  return <>
    {report.migrated && <div className="stmt-note">此账户来自旧存档，流水、曲线与个股成交统计从迁移时开始记录。</div>}
    {'entries' in report ? <Ledger report={report} /> : <Analysis report={report} />}
  </>
}
