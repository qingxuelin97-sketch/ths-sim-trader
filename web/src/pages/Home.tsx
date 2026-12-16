import { useMemo, useState } from 'react'
import { cls, fmt, weekday } from '../api'
import { usePoll } from '../hooks'
import { api } from '../api'
import { useSim } from '../store'
import { SearchPill } from '../components/Chrome'
import { IconRight, Mark } from '../components/Icons'
import { phaseTone } from '../components/SimBar'
import { MetricCell, sortRows } from '../components/StockList'
import type { Metric, SortState } from '../components/StockList'
import type { Nav } from './nav'

const RANKS: { k: string; t: string; sort: SortState; m: Metric }[] = [
  { k: 'up', t: '涨幅榜', sort: { key: 'pct', dir: 'desc' }, m: 'pct' },
  { k: 'down', t: '跌幅榜', sort: { key: 'pct', dir: 'asc' }, m: 'pct' },
  { k: 'amt', t: '成交额', sort: { key: 'amount', dir: 'desc' }, m: 'amount' },
  { k: 'turn', t: '换手率', sort: { key: 'turnover', dir: 'desc' }, m: 'turnover' },
]

export function alertTone(kind: string) {
  return /拉升|封涨停|打开跌停/.test(kind) ? 'up' : /下跌|封跌停|打开涨停/.test(kind) ? 'down' : 'flat'
}

export function HomePage({ nav }: { nav: Nav }) {
  const { status, rows, reg } = useSim()
  const [rank, setRank] = useState('up')
  const news = usePoll(() => api.news(), [], 8000)
  const stat = useMemo(() => {
    let up = 0, down = 0, flat = 0, lu = 0, ld = 0, amt = 0, sum = 0, n = 0
    for (const r of rows) {
      if (r.suspended) { flat++; continue }
      if (r.pct > 0) up++; else if (r.pct < 0) down++; else flat++
      if (r.sealed_up) lu++
      if (r.sealed_dn) ld++
      amt += r.amount
      sum += r.pct; n++
    }
    return { up, down, flat, lu, ld, amt, avg: n ? sum / n : 0 }
  }, [rows])
  const R = RANKS.find((x) => x.k === rank)!
  const top = useMemo(() => sortRows(rows, R.sort).slice(0, 6), [rows, R])
  const tone = phaseTone(status?.phase, status?.paused)
  const tot = Math.max(1, stat.up + stat.down + stat.flat)

  return (
    <div className="page">
      <header className="phd home-hd">
        <div className="phd-bar">
          <div className="brand"><Mark size={22} /><b>模拟炒股</b></div>
          <SearchPill onOpen={() => nav.openSearch()} />
        </div>
      </header>
      <div className="page-body">
        <section className="card mk-card">
          <div className="mk-status">
            <div>
              <div className={`mk-state ${tone}`}><i />{status ? (tone === 'live' ? '交易中' : tone === 'closed' ? '已收盘' : status.paused ? '已暂停' : status.phase_cn) : '连接中'}</div>
              <div className="mk-date num">{status?.date} {status ? weekday(status.date) : ''}</div>
            </div>
            <div className="mk-amt">
              <b className="num">{fmt.big(stat.amt)}</b>
              <span>模拟股票池成交额</span>
            </div>
          </div>
          <div className="ix-row">
            {status?.indices.map((i) => {
              const c = cls(i.last, i.prev_close)
              return (
                <div key={i.symbol} className={`ix-card ${c}`}>
                  <div className="ix-n">{i.name}</div>
                  <div className={`ix-v num ${c}`}>{i.last.toFixed(2)}</div>
                  <div className={`ix-c num ${c}`}>{fmt.chg(i.change)}&nbsp;&nbsp;{fmt.pct(i.pct)}</div>
                </div>
              )
            })}
          </div>
          <div className="breadth">
            <div className="br-t num"><span className="down">跌 {stat.down}</span><span className="flat">平 {stat.flat}</span><span className="up">涨 {stat.up}</span></div>
            <div className="br-bar">
              <i className="d" style={{ flex: stat.down || 0.0001 }} />
              <i className="f" style={{ flex: stat.flat || 0.0001, minWidth: stat.flat ? 6 : 0 }} />
              <i className="u" style={{ flex: stat.up || 0.0001 }} />
            </div>
          </div>
          <div className="mk-stats">
            <div className="ms"><span>涨跌停对比</span><b className="num"><em className="up">{stat.lu}</em> : <em className="down">{stat.ld}</em></b></div>
            <div className="ms"><span>上涨占比</span><b className={`num ${stat.up >= stat.down ? 'up' : 'down'}`}>{((stat.up / tot) * 100).toFixed(0)}%</b></div>
            <div className="ms"><span>平均涨幅</span><b className={`num ${cls(stat.avg, 0)}`}>{fmt.pct(stat.avg)}</b></div>
          </div>
        </section>

        <section className="card">
          <div className="card-hd">
            <div className="seg-tabs">
              {RANKS.map((x) => <span key={x.k} className={rank === x.k ? 'on' : ''} onClick={() => setRank(x.k)}>{x.t}</span>)}
            </div>
            <button className="more" onClick={() => nav.tab('market')}>更多<IconRight size={13} /></button>
          </div>
          <div className="rank-list">
            {top.map((r, k) => (
              <div key={r.symbol} className="rk-row" onClick={() => nav.openStock(r.symbol)}>
                <span className={`rk-no n${k}`}>{k + 1}</span>
                <span className="rk-name"><b>{r.name}</b><i className="num">{r.code}</i></span>
                <span className={`rk-p num ${cls(r.price, r.prev_close)}`}>{fmt.p(r.price)}</span>
                <span className="rk-m num"><MetricCell r={r} m={R.m} /></span>
              </div>
            ))}
          </div>
        </section>

        <section className="card">
          <div className="card-hd"><h3>短线精灵</h3><button className="more" onClick={() => nav.tab('news', 'alerts')}>更多<IconRight size={13} /></button></div>
          <AlertList alerts={(reg?.alerts ?? []).slice(0, 8)} onOpen={nav.openStock} />
        </section>

        <section className="card">
          <div className="card-hd"><h3>要闻</h3><button className="more" onClick={() => nav.tab('news')}>更多<IconRight size={13} /></button></div>
          <NewsList items={(news ?? []).slice(0, 4)} onOpen={nav.openStock} />
        </section>
        <div className="foot-note">本页面为模拟交易环境，资金与成交均为虚拟，仅供练习。</div>
      </div>
    </div>
  )
}

export function AlertList({ alerts, onOpen }: { alerts: { time: string; symbol: string; name: string; kind: string; value: string }[]; onOpen: (s: string) => void }) {
  if (!alerts.length) return <div className="empty sm">暂无异动，开盘后这里会实时提示快速拉升、封板、开板等异动</div>
  return (
    <div className="alerts">
      {alerts.map((a, i) => {
        const t = alertTone(a.kind)
        return (
          <div key={`${a.time}-${a.symbol}-${i}`} className="al-row" onClick={() => onOpen(a.symbol)}>
            <span className="al-t num">{a.time.slice(0, 5)}</span>
            <span className="al-n">{a.name}</span>
            <span className={`al-k ${t}`}>{a.kind}</span>
            <span className={`al-v num ${t}`}>{a.value}</span>
          </div>
        )
      })}
    </div>
  )
}

export function ImpactTag({ impact }: { impact: string }) {
  const c = impact === '利好' ? 'good' : impact === '利空' ? 'bad' : 'note'
  return <i className={`imp ${c}`}>{impact}</i>
}

export function NewsList({ items, onOpen, showName = true }: { items: { symbol: string; name: string; time: string; title: string; impact: string; date: string }[]; onOpen?: (s: string) => void; showName?: boolean }) {
  if (!items.length) return <div className="empty sm">暂无资讯</div>
  return (
    <div className="news">
      {items.map((n, i) => (
        <div key={`${n.symbol}-${n.date}-${n.time}-${i}`} className="nw-row" onClick={() => onOpen?.(n.symbol)}>
          <div className="nw-title">{n.title}</div>
          <div className="nw-meta">
            <ImpactTag impact={n.impact} />
            {showName && <span className="nw-stock">{n.name}</span>}
            <span className="num">{n.date ? n.date.slice(5) : ''} {n.time}</span>
          </div>
        </div>
      ))}
    </div>
  )
}
