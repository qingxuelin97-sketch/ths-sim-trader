import { useMemo } from 'react'
import { cls, fmt } from '../api'
import type { Chips, Flow, NewsItem, Profile } from '../types'
import { C, font, hline, useCanvas } from './charts/canvas'

// ------------------------------------------------------------------ 资金
export function FlowPanel({ flow, today }: { flow: Flow | null; today: string }) {
  if (!flow) return <div className="empty sm">加载中…</div>
  const b = Object.fromEntries(flow.buckets.map((x) => [x.key, x])) as Record<string, Flow['buckets'][number]>
  const mainIn = (b.super?.buy ?? 0) + (b.large?.buy ?? 0)
  const mainOut = (b.super?.sell ?? 0) + (b.large?.sell ?? 0)
  const net = flow.main_net
  const maxNet = Math.max(1, ...flow.buckets.map((x) => Math.abs(x.net)))
  // one unit for the bar labels, like 「大单流向（亿元）」
  const yi = Math.max(maxNet, mainIn, mainOut) >= 1e8
  const unit = yi ? '亿元' : '万元'
  const u = (v: number) => (yi ? (v / 1e8).toFixed(2) : (v / 1e4).toFixed(v !== 0 && Math.abs(v) < 1e5 ? 1 : 0))
  const hist = flow.history.filter((h) => h.date !== today).concat(today ? [{ date: today, main_net: net }] : [])
  const sumN = (n: number) => hist.slice(-n).reduce((s, h) => s + h.main_net, 0)
  const hmax = Math.max(1, ...hist.map((h) => Math.abs(h.main_net)))
  const hasNeg = hist.some((h) => h.main_net < 0), hasPos = hist.some((h) => h.main_net > 0)
  const zeroAt = hasNeg && hasPos ? 0.5 : hasNeg ? 0 : 1    // fraction of height above the zero line
  return (
    <div className="flow">
      <div className="fl-head">
        <h4>主力资金<small>（{unit}）</small></h4>
        <span className={`fl-chip ${cls(net, 0)}`}>今日主力净{net >= 0 ? '流入' : '流出'} {fmt.big(Math.abs(net))}</span>
      </div>
      <div className="fl-cards">
        <div className="fl-card kv">
          <div><span>主力流入</span><b className="num up">{u(mainIn)}</b></div>
          <div><span>主力流出</span><b className="num down">{u(mainOut)}</b></div>
          <div><span>主力净额</span><b className={`num ${cls(net, 0)}`}>{net > 0 ? '+' : ''}{u(net)}</b></div>
        </div>
        <div className="fl-card bars">
          {flow.buckets.map((x) => {
            const hpx = Math.max(2, (Math.abs(x.net) / maxNet) * 44)
            return (
              <div key={x.key} className="fb">
                <div className="fb-up">{x.net > 0 && <><em className="num up">{u(x.net)}</em><i className="up" style={{ height: hpx }} /></>}</div>
                <div className="fb-dn">{x.net < 0 && <><i className="down" style={{ height: hpx }} /><em className="num down">{u(x.net)}</em></>}</div>
                <span className="fb-n">{x.name}</span>
              </div>
            )
          })}
        </div>
      </div>
      <table className="fl-table num">
        <thead><tr><th>今日</th><th>流入</th><th>流出</th><th>净额</th></tr></thead>
        <tbody>
          {flow.buckets.map((x) => (
            <tr key={x.key}><td>{x.name}</td><td className="up">{fmt.big(x.buy)}</td><td className="down">{fmt.big(x.sell)}</td><td className={cls(x.net, 0)}>{fmt.money(x.net)}</td></tr>
          ))}
        </tbody>
      </table>
      <div className="fl-head mt"><h4>近{hist.length}日主力净流入</h4></div>
      {hist.length === 0 ? <div className="empty sm">暂无历史数据，完成一个模拟交易日后显示</div> : (
        <>
          <div className="fl-hist">
            <div className="fh-zero" style={{ top: `${zeroAt * 100}%` }} />
            {hist.map((h) => {
              const f = (Math.abs(h.main_net) / hmax) * (hasNeg && hasPos ? 0.5 : 1)
              return (
                <div key={h.date} className="fh-col" title={`${h.date} ${fmt.money(h.main_net)}`}>
                  <i className={h.main_net >= 0 ? 'up' : 'down'}
                    style={h.main_net >= 0 ? { bottom: `${(1 - zeroAt) * 100}%`, height: `${f * 100}%` } : { top: `${zeroAt * 100}%`, height: `${f * 100}%` }} />
                </div>
              )
            })}
          </div>
          <div className="fh-dates num"><span>{hist[0].date.slice(5)}</span><span>{hist[hist.length - 1].date.slice(5)}</span></div>
          <div className="fl-sum">
            {[3, 5, 10, 20].filter((n, i) => i === 0 || hist.length >= n - 2).map((n) => {
              const v = sumN(n)
              return <div key={n}><span>{n}日净流入</span><b className={`num ${cls(v, 0)}`}>{fmt.money(v)}</b></div>
            })}
          </div>
        </>
      )}
      <div className="foot-note">按单笔成交金额划分：超大单≥100万，大单20–100万，中单4–20万，小单&lt;4万；主力=超大单+大单。</div>
    </div>
  )
}

// ------------------------------------------------------------------ 筹码
function ChipCanvas({ d, height }: { d: Chips; height: number }) {
  const bins = useMemo(() => {
    const mx = Math.max(...d.bins.map((b) => b.pct), 0)
    const keep = d.bins.filter((b) => b.pct > mx * 0.004)
    if (!keep.length) return d.bins
    const lo = keep[0].price, hi = keep[keep.length - 1].price
    return d.bins.filter((b) => b.price >= lo && b.price <= hi)
  }, [d])
  const { ref } = useCanvas((ctx, w, h) => {
    if (!bins.length) return
    const R = 56
    const top = 6, bot = h - 6
    const pMax = Math.max(bins[bins.length - 1].price, d.price, d.avg_cost)
    const pMin = Math.min(bins[0].price, d.price, d.avg_cost)
    const span = pMax - pMin || 1
    const y = (p: number) => top + ((pMax - p) / span) * (bot - top)
    const mx = Math.max(...bins.map((b) => b.pct)) || 1
    const bh = Math.max(1, (bot - top) / bins.length - 0.6)
    const cw = w - R - 4
    // 90% band
    ctx.fillStyle = 'rgba(244,165,43,0.08)'
    ctx.fillRect(0, y(d.cost_90[1]), cw, y(d.cost_90[0]) - y(d.cost_90[1]))
    for (const b of bins) {
      const len = (b.pct / mx) * cw
      ctx.fillStyle = b.price <= d.price ? '#f05a50' : '#4f8bf0'
      ctx.fillRect(0, Math.round(y(b.price) - bh / 2), Math.max(0.5, len), bh)
    }
    const mark = (p: number, color: string, text: string) => {
      const yy = y(p)
      hline(ctx, 0, cw, yy, color, [4, 3])
      ctx.font = font(11)
      ctx.fillStyle = color
      ctx.textAlign = 'left'
      ctx.textBaseline = 'middle'
      ctx.fillText(text, cw + 4, yy)
    }
    // price axis
    ctx.font = font(11)
    ctx.fillStyle = C.axis
    ctx.textAlign = 'left'
    for (let k = 0; k <= 4; k++) {
      const p = pMax - (k / 4) * span
      const yy = top + (k / 4) * (bot - top)
      ctx.textBaseline = k === 0 ? 'top' : k === 4 ? 'bottom' : 'middle'
      if (Math.abs(yy - y(d.price)) > 12 && Math.abs(yy - y(d.avg_cost)) > 12) ctx.fillText(p.toFixed(2), cw + 4, yy)
    }
    mark(d.avg_cost, C.avg, `均${d.avg_cost.toFixed(2)}`)
    mark(d.price, '#333333', `现${d.price.toFixed(2)}`)
  }, [bins, d])
  return <div className="cv-wrap" style={{ height }}><canvas ref={ref} /></div>
}

export function ChipsPanel({ chips }: { chips: Chips | null }) {
  if (!chips) return <div className="empty sm">加载中…</div>
  return (
    <div className="chips">
      <div className="fl-head">
        <h4>筹码分布</h4><span className="hint num">{chips.date}</span>
        <span className="grow" />
        <span className="lg"><i className="sw red" />获利盘<i className="sw blue" />套牢盘</span>
      </div>
      <ChipCanvas d={chips} height={220} />
      <div className="ch-stats num">
        <div className="ch-profit">
          <span>获利比例</span>
          <div className="ch-bar"><i style={{ width: `${Math.min(100, Math.max(0, chips.profit_ratio))}%` }} /></div>
          <b className="up">{chips.profit_ratio.toFixed(2)}%</b>
        </div>
        <div className="kv2"><span>平均成本</span><b>{chips.avg_cost.toFixed(2)}</b><span>现价</span><b className="dark">{chips.price.toFixed(2)}</b></div>
        <div className="kv2"><span>90%成本</span><b>{chips.cost_90[0].toFixed(2)}-{chips.cost_90[1].toFixed(2)}</b><span>集中度</span><b>{chips.conc_90.toFixed(2)}%</b></div>
        <div className="kv2"><span>70%成本</span><b>{chips.cost_70[0].toFixed(2)}-{chips.cost_70[1].toFixed(2)}</b><span>集中度</span><b>{chips.conc_70.toFixed(2)}%</b></div>
      </div>
      <div className="foot-note">筹码分布由日K的价格、成交量和流通股本按换手衰减估算，与行情软件同口径，仅供参考。</div>
    </div>
  )
}

// ------------------------------------------------------------------ 公告
export function StockNews({ items }: { items: NewsItem[] | null }) {
  if (!items) return <div className="empty sm">加载中…</div>
  if (!items.length) return <div className="empty sm">该股今日暂无公告与资讯</div>
  return (
    <div className="news">
      {items.map((n, i) => (
        <div key={i} className="nw-row static">
          <div className="nw-title">{n.title}</div>
          <div className="nw-meta">
            <i className={`imp ${n.impact === '利好' ? 'good' : n.impact === '利空' ? 'bad' : 'note'}`}>{n.impact}</i>
            <span className="num">{n.date ? n.date.slice(5) : ''} {n.time}</span>
          </div>
        </div>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ 简况
const dash = (v: unknown) => (v === null || v === undefined || v === '' ? '--' : String(v))
const shares = (v: number | null | undefined) => (v === null || v === undefined ? '--' : `${fmt.big(v)}股`)

export function ProfilePanel({ p, price }: { p: Profile | null; price: number | null }) {
  if (!p) return <div className="empty sm">加载中…</div>
  const exch = p.exchange === 'SH' ? '上海证券交易所' : p.exchange === 'SZ' ? '深圳证券交易所' : p.exchange === 'BJ' ? '北京证券交易所' : p.exchange
  const total = p.total_shares && price ? p.total_shares * price : null
  const rows: [string, string][] = [
    ['股票简称', `${p.name}（${p.code}）`],
    ['所属市场', `${exch} · ${p.board_cn}`],
    ['所属行业', dash(p.sector)],
    ['上市日期', dash(p.listing_date)],
    ['发行价格', p.ipo_price === null ? '--' : `${p.ipo_price.toFixed(2)}元`],
    ['实际控制人', dash(p.controller)],
  ]
  const cap: [string, string][] = [
    ['总股本', shares(p.total_shares)],
    ['流通股本', shares(p.float_shares)],
    ['总市值', total === null ? '--' : `${fmt.big(total)}元`],
    ['流通市值', price ? `${fmt.big(p.float_shares * price)}元` : '--'],
    ['每股净资产', p.bps === null ? '--' : `${p.bps.toFixed(2)}元`],
    ['每股收益', p.eps === null ? '--' : `${p.eps.toFixed(3)}元`],
    ['市净率', p.bps && price ? (price / p.bps).toFixed(2) : '--'],
    ['股东户数', p.holders_count === null ? '--' : `${fmt.big(p.holders_count)}户${p.holders_count_date ? `（${p.holders_count_date}）` : ''}`],
  ]
  return (
    <div className="profile">
      <h4>公司概况</h4>
      <div className="pf-grid">{rows.map(([k, v]) => <div key={k}><span>{k}</span><b>{v}</b></div>)}</div>
      <h4>股本与估值</h4>
      <div className="pf-grid two">{cap.map(([k, v]) => <div key={k}><span>{k}</span><b className="num">{v}</b></div>)}</div>
      <h4>十大流通股东</h4>
      {p.top_float_holders.length === 0 ? <div className="empty sm">--</div> : (
        <table className="pf-table num">
          <thead><tr><th>股东名称</th><th>持股数</th><th>占流通股</th></tr></thead>
          <tbody>
            {p.top_float_holders.map((h, i) => <tr key={i}><td>{h.name}</td><td>{fmt.big(h.shares)}</td><td>{fmt.pp(h.pct)}</td></tr>)}
          </tbody>
        </table>
      )}
      <h4>减持 / 解禁计划</h4>
      {p.plans.length === 0 ? <div className="empty sm">--</div> : (
        <div className="news">
          {p.plans.map((x, i) => (
            <div key={i} className="nw-row static">
              <div className="nw-title">{x.kind}</div>
              <div className="nw-sub">{x.detail}</div>
              <div className="nw-meta"><span className="num">{x.date}</span></div>
            </div>
          ))}
        </div>
      )}
      <div className="foot-note">资料来源：{dash(p.source)}</div>
    </div>
  )
}
