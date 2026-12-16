import { fmt } from '../api'
import type { Flow, NewsItem, Regulation } from '../types'

const CLS_COLOR: Record<string, string> = { R: '#ffb000', Q: '#33ffff', I: '#ff3bff', H: '#ff3b3b', U: '#ffffff' }

export function FlowPanel({ flow }: { flow: Flow | null }) {
  if (!flow) return <div className="panel-full dim">加载中…</div>
  const maxB = Math.max(1, ...flow.buckets.map((b) => Math.max(b.buy, b.sell)))
  const net = flow.buckets.reduce((s, b) => s + b.net, 0)
  return (
    <div className="panel-full num">
      <h3>资金流向（按单笔主动成交金额：超大单≥100万、大单20-100万、中单4-20万、小单&lt;4万）</h3>
      <div className="label" style={{ marginBottom: 6 }}>主力净额(超大+大)：<span className={flow.buckets[0].net + flow.buckets[1].net >= 0 ? 'up' : 'down'}>{fmt.amt(flow.buckets[0].net + flow.buckets[1].net)}</span>　全部净额：<span className={net >= 0 ? 'up' : 'down'}>{fmt.amt(net)}</span></div>
      <div className="bars">
        {flow.buckets.map((b) => (
          <div key={b.key}>
            <div className="bar-row"><span className="label">{b.name}流入</span><div className="track"><div className="fill" style={{ width: `${(b.buy / maxB) * 100}%`, background: '#c42222' }} /></div><span className="up">{fmt.amt(b.buy)}</span></div>
            <div className="bar-row"><span className="label">{b.name}流出</span><div className="track"><div className="fill" style={{ width: `${(b.sell / maxB) * 100}%`, background: '#16a816' }} /></div><span className="down">{fmt.amt(b.sell)}</span></div>
          </div>
        ))}
      </div>
      <h3>今日成交参与者结构（成交额占比；目标值来自上交所年鉴与量化占比估算）</h3>
      <div className="bars">
        {flow.participants.filter((p) => p.cls !== 'U' || p.share > 0).map((p) => (
          <div className="bar-row" key={p.cls}><span style={{ color: CLS_COLOR[p.cls] }}>{p.name}</span>
            <div className="track"><div className="fill" style={{ width: `${p.share}%`, background: CLS_COLOR[p.cls], opacity: 0.75 }} /></div>
            <span>{p.share.toFixed(1)}%{flow.targets[p.cls] !== undefined && <span className="dim"> (目标{flow.targets[p.cls]}%)</span>}</span></div>
        ))}
      </div>
    </div>
  )
}

export function CounterpartyPanel({ flow }: { flow: Flow | null }) {
  if (!flow) return <div className="panel-full dim">加载中…</div>
  return (
    <div className="panel-full num">
      <h3>对手盘透视 —— 每个对手方的资金与持仓都是有限的（T+1 锁定今日买入，卖出只能用底仓/昨日持仓）</h3>
      <div className="cards">
        {flow.counterparties.map((c: any) => (
          <div className="card" key={c.id}>
            <div className="h" style={{ color: CLS_COLOR[c.cls] }}>{c.id}{c.role ? ` · ${c.role}` : ''}
              {c.level >= 0 && <span className={`badge l${c.level}`}>{['口头警示', '书面警示', '重点监控', '限制交易'][c.level]}</span>}
              {c.restricted && <span className="badge l3">限制交易</span>}</div>
            {c.cls === 'R' && <>
              <div>账户数 {c.accounts}，持股账户 {c.holders_pct}%</div>
              <div>可用资金合计 {fmt.amt(c.cash)}</div>
              <div className="dim">{c.note}</div>
              <div className="dim">今日决策：基础 {c.activity.base} · 跟风 {c.activity.herd} · 做T {c.activity.T} · 涨跌停磁吸 {c.activity.magnet}</div>
            </>}
            {c.cls === 'Q' && <>
              <div>库存/底仓 <span className={c.inventory_pct > 150 || c.inventory_pct < 50 ? 'up' : 'flat'}>{c.inventory_pct}%</span>　可用资金 {fmt.amt(c.cash)}</div>
              <div className="dim">{c.note}</div>
            </>}
            {c.cls === 'I' && <>
              <div>持股 {fmt.vol(c.holding / 100)} 手　可用资金 {fmt.amt(c.cash)}</div>
              <div>{c.parent ? <>母单：<span className={c.parent.side === '买' ? 'up' : 'down'}>{c.parent.side} {c.parent.qty} 手</span>（已完成 {c.parent.done} 手，{c.parent.reason}）</> : <span className="dim">今日无母单（仅价值挂单）</span>}</div>
            </>}
            {c.cls === 'H' && <>
              <div>状态 <span className="yellow">{({ IDLE: '观望', IGNITE: '拉升', CHASE: '打板', SEAL: '封板' } as any)[c.state] ?? c.state}</span>　资金使用 {c.used_pct}%</div>
              <div>总资金 {fmt.amt(c.capital)}　持股 {fmt.vol(c.holding / 100)} 手</div>
              {c.caution < 1 && <div className="dim">受监管措施影响，操作力度降至 {Math.round(c.caution * 100)}%</div>}
            </>}
          </div>
        ))}
      </div>
    </div>
  )
}

export function RegulationPanel({ reg }: { reg: Regulation | null }) {
  if (!reg) return <div className="panel-full dim">加载中…</div>
  return (
    <div className="panel-full">
      <h3>本账户</h3>
      <div>{reg.user.level < 0 ? <span style={{ color: '#4caf50' }}>正常，无异常交易记录</span> : <span className={`badge l${reg.user.level}`}>{reg.user.measure}</span>}</div>
      {reg.user.cases.slice().reverse().map((c) => <div key={c.id} className="num"><span className="dim">{c.date} {c.time}</span> {c.name} <span className="yellow">{c.kind}</span> {c.detail} <span className={`badge l${Math.max(0, c.level)}`}>{c.measure}</span></div>)}
      <h3>个股公告（异常波动 / 严重异常波动）</h3>
      {reg.announcements.length === 0 && <div className="dim">暂无</div>}
      {reg.announcements.map((a, i) => <div key={i}><span className="dim">{a.date}</span> {a.name} <span className="yellow">{a.kind}</span> {a.detail}</div>)}
      <h3>对手方监管案例（量化/游资/机构席位，同样受监控）</h3>
      {reg.market_cases.length === 0 && <div className="dim">暂无</div>}
      {reg.market_cases.slice(0, 30).map((c) => <div key={`${c.id}-${c.owner}`} className="num"><span className="dim">{c.date} {c.time}</span> {c.name} {c.owner} <span className="yellow">{c.kind}</span> {c.detail} <span className={`badge l${Math.max(0, c.level)}`}>{c.measure}</span></div>)}
      <h3>监控标准（依据沪深交易所异常交易实时监控细则、程序化交易管理实施细则）</h3>
      {reg.rules.map((r) => <div key={r.name}><span className="yellow">{r.name}</span>：<span className="label">{r.rule}</span></div>)}
    </div>
  )
}

export function NewsPanel({ news, alerts, onPick }: { news: NewsItem[]; alerts: Regulation['alerts']; onPick: (s: string) => void }) {
  return (
    <div className="panel-full" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
      <div>
        <h3>短线精灵</h3>
        {alerts.map((a, i) => <div key={i} className="num" style={{ cursor: 'pointer' }} onClick={() => onPick(a.symbol)}>
          <span className="dim">{a.time}</span> {a.name} <span className={/拉升|封涨停|打开跌停/.test(a.kind) ? 'up' : 'down'}>{a.kind}</span> {a.value}</div>)}
      </div>
      <div>
        <h3>资讯 / 公告</h3>
        {news.map((n, i) => <div key={i} style={{ cursor: 'pointer' }} onClick={() => onPick(n.symbol)}>
          <span className="dim">{n.date.slice(5)} {n.time}</span> {n.name} <span className={n.impact === '利好' ? 'up' : n.impact === '利空' ? 'down' : 'yellow'}>[{n.impact}]</span> {n.title}</div>)}
      </div>
    </div>
  )
}
