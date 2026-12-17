import { useEffect, useMemo, useRef, useState } from 'react'
import { api, cls, fmt, sgn, type Period } from '../api'
import { ChipsChart } from '../components/charts/ChipsChart'
import { IntradayChart } from '../components/charts/Intraday'
import { KlineChart, type SubInd } from '../components/charts/Kline'
import { useSim, type ChartMode, type InfoTab } from '../store'
import type { Bar, Chips, Flow, Level, Minute5, MinuteDay, NewsItem, Profile, Quote, Tick } from '../types'

const MODES: [ChartMode, string][] = [
  ['min', '分时'], ['min5', '五日'], ['1m', '1分'], ['5m', '5分'], ['15m', '15分'], ['30m', '30分'], ['60m', '60分'],
  ['day', '日K'], ['week', '周K'], ['month', '月K'], ['quarter', '季K'], ['year', '年K'],
]
const MODE_TITLE: Record<ChartMode, string> = {
  min: '分时走势', min5: '五日分时', '1m': '1分钟K线', '5m': '5分钟K线', '15m': '15分钟K线', '30m': '30分钟K线', '60m': '60分钟K线',
  day: '日K线(前复权)', week: '周K线(前复权)', month: '月K线(前复权)', quarter: '季K线(前复权)', year: '年K线(前复权)',
}
const K_LIMIT: Partial<Record<Period, number>> = { day: 500, week: 300, month: 200, quarter: 120, year: 60 }

/** 上一个工作日（周末跳过；节假日无法得知，仅用于五日分时补位） */
function prevTradingDay(date: string): string {
  const d = new Date(`${date}T00:00:00`)
  if (Number.isNaN(d.getTime())) return ''
  do { d.setDate(d.getDate() - 1) } while (d.getDay() === 0 || d.getDay() === 6)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** 个股页：中间图表 + 右侧信息栏 */
export function StockPage() {
  return (
    <div className="sp">
      <ChartArea />
      <InfoPanel />
    </div>
  )
}

function ChartArea() {
  const { sym, quote, minute, status, chartMode, setChartMode, chartKeys } = useSim()
  const [sub, setSub] = useState<SubInd>(() => (localStorage.getItem('sim.subind') === 'KDJ' ? 'KDJ' : 'MACD'))
  const [bars, setBars] = useState<{ key: string; bars: Bar[]; err: string | null } | null>(null)
  const [m5, setM5] = useState<Minute5 | null>(null)
  const isK = chartMode !== 'min' && chartMode !== 'min5'
  const period = chartMode as Period
  const kkey = `${sym}|${chartMode}`

  useEffect(() => { localStorage.setItem('sim.subind', sub) }, [sub])

  // K 线数据：切换时加载，之后每 10 秒刷新
  useEffect(() => {
    if (!isK || !sym) return
    let alive = true
    const load = () => api.kline(sym, period, K_LIMIT[period] ?? 400)
      .then((b) => { if (alive) setBars({ key: kkey, bars: Array.isArray(b) ? b : [], err: null }) })
      .catch((e) => { if (alive) setBars((cur) => (cur && cur.key === kkey && cur.bars.length ? cur : { key: kkey, bars: [], err: String(e?.message ?? e) })) })
    load()
    const id = window.setInterval(load, 10000)
    return () => { alive = false; clearInterval(id) }
  }, [kkey, isK])

  // 五日分时
  useEffect(() => {
    if (chartMode !== 'min5' || !sym) return
    let alive = true
    const load = () => api.minute5(sym).then((d) => { if (alive && d.symbol === sym) setM5(d) }).catch(() => {})
    load()
    const id = window.setInterval(load, 20000)
    return () => { alive = false; clearInterval(id) }
  }, [sym, chartMode])

  // 日K 最后一根用实时行情更新
  const liveBars = useMemo(() => {
    if (!bars || bars.key !== kkey) return null
    const b = bars.bars
    if (period !== 'day' || !b.length || !quote || quote.symbol !== sym || !quote.open) return b
    const last = b[b.length - 1]
    if (!last.live || last.date !== status?.date) return b
    const div = quote.currency === 'USD' ? 1 : 100
    const upd: Bar = {
      ...last, close: quote.price, high: Math.max(last.high, quote.high ?? quote.price), low: Math.min(last.low, quote.low ?? quote.price),
      volume: quote.volume * div, amount: quote.amount,
    }
    return [...b.slice(0, -1), upd]
  }, [bars, kkey, period, quote, sym, status?.date])

  const today: MinuteDay | null = minute ? { date: status?.date ?? '', prev_close: minute.prev_close, points: minute.points } : null
  const days5 = useMemo(() => {
    let d: MinuteDay[] = !m5 || m5.symbol !== sym ? (today ? [today] : []) : m5.days.slice(-5)
    if (today && d.length && m5 && m5.symbol === sym) d[d.length - 1] = { ...today, date: d[d.length - 1].date || today.date }
    // 不足五日时在前面补空白交易日，保持同花顺五日分时的五段布局
    if (d.length && d.length < 5) {
      const pad: MinuteDay[] = []
      let cur = d[0].date || status?.date || ''
      for (let i = d.length; i < 5; i++) {
        cur = prevTradingDay(cur)
        pad.unshift({ date: cur, prev_close: d[0].prev_close, points: [] })
      }
      d = [...pad, ...d]
    }
    return d
  }, [m5, sym, today, status?.date])

  const title = (
    <>
      <b className="ch-name">{quote?.name ?? '—'}</b>
      <span className="ch-code">{quote?.code ?? sym}</span>
      <span className="ch-title">{MODE_TITLE[chartMode]}</span>
      {quote && (
        <span className={`ch-px ${sgn(quote.pct)}`}>
          {fmt.p(quote.price)} {fmt.chg(quote.change)} {fmt.pct(quote.pct)}
        </span>
      )}
    </>
  )

  const overlay = (() => {
    if (!quote) return undefined
    if (quote.suspended) return <span>该股停牌</span>
    if (chartMode === 'min' && !(minute?.points.length)) {
      if (quote.auction) {
        return (
          <span className="num">
            集合竞价　匹配价 <b className={cls(quote.auction.price, quote.prev_close)}>{fmt.p(quote.auction.price)}</b>
            　匹配量 <b>{fmt.int(quote.auction.vol)}</b>{quote.currency === 'USD' ? '股' : '手'}
          </span>
        )
      }
      if (quote.phase === 'PRE_OPEN') return <span>集合竞价结束，等待 09:30 开盘</span>
    }
    return undefined
  })()

  const kErr = bars && bars.key === kkey && bars.err ? '暂无数据' : null
  const kEmpty = bars && bars.key === kkey && !bars.err && bars.bars.length === 0 ? '暂无数据' : null

  return (
    <div className="sp-main">
      <div className="sp-chart">
        {chartMode === 'min' && (
          <IntradayChart days={today ? [today] : []} hi={quote?.high} lo={quote?.low} title={title} overlay={overlay} keys={chartKeys} />
        )}
        {chartMode === 'min5' && <IntradayChart days={days5} title={title} keys={chartKeys} />}
        {isK && (
          <KlineChart
            bars={liveBars ?? []}
            period={period}
            title={title}
            sub={sub}
            volDiv={quote?.currency === 'USD' ? 1 : 100}
            keys={chartKeys}
            empty={kErr ?? kEmpty ?? (liveBars ? null : '加载中…')}
          />
        )}
      </div>
      <div className="sp-tabs">
        {MODES.map(([m, l]) => (
          <button key={m} className={`sp-tab ${chartMode === m ? 'on' : ''}`} onClick={() => setChartMode(m)}>{l}</button>
        ))}
        {isK && (
          <span className="sp-sub">
            <span className="sp-sub-l">副图</span>
            {(['MACD', 'KDJ'] as SubInd[]).map((v) => (
              <button key={v} className={`sp-tab ${sub === v ? 'on' : ''}`} onClick={() => setSub(v)}>{v}</button>
            ))}
          </span>
        )}
        <span className="sp-hint">←→ 光标　{isK ? '↑↓ 缩放　PgUp/PgDn 换股' : '↑↓/PgUp/PgDn 换股'}　Esc 返回</span>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ 右侧信息栏

const SELL_LBL = ['卖⑤', '卖④', '卖③', '卖②', '卖①']
const BUY_LBL = ['买①', '买②', '买③', '买④', '买⑤']
const INFO_TABS: [InfoTab, string, string][] = [
  ['bi', '笔', '分时成交'], ['jia', '价', '分价表'], ['zi', '资', '资金流向'], ['chou', '筹', '筹码分布'], ['zhi', '值', '个股资料 F10'], ['gong', '公', '公告资讯'],
]

function InfoPanel() {
  const { sym, quote, ticks, watch, toggleWatch, fillPrice, infoTab, setInfoTab, table } = useSim()
  const [profile, setProfile] = useState<Profile | null>(null)
  useEffect(() => {
    setProfile(null)
    if (!sym) return
    let alive = true
    api.profile(sym).then((p) => { if (alive) setProfile(p) }).catch(() => {})
    return () => { alive = false }
  }, [sym])

  const q = quote
  const pc = q?.prev_close
  const unit = q?.currency === 'USD' ? '股' : '手'
  const inWatch = watch.includes(sym)
  const surv = q?.surveillance
  const auction = q?.auction ?? null

  const sells: (Level | null)[] = [null, null, null, null, null]
  const buys: (Level | null)[] = [null, null, null, null, null]
  if (q) {
    for (let i = 0; i < 5; i++) {
      sells[4 - i] = q.asks[i] ?? null
      buys[i] = q.bids[i] ?? null
    }
  }

  const bookRow = (lbl: string, lv: Level | null, side: 'BUY' | 'SELL', key: string) => (
    <tr
      key={key}
      className={lv ? 'click' : ''}
      onClick={() => { if (lv) fillPrice(lv.price, side) }}
      title={lv ? `点击把 ${lv.price.toFixed(2)} 填入${side === 'BUY' ? '买入' : '卖出'}价格` : undefined}
    >
      <td className="bk-l">{lbl}</td>
      <td className={`bk-p ${lv ? cls(lv.price, pc) : ''}`}>{lv ? lv.price.toFixed(2) : ''}</td>
      <td className="bk-v">{lv ? fmt.int(lv.vol) : ''}</td>
    </tr>
  )

  // 总市值：F10 总股本 × 现价；没有 F10 资料时用报价表行里的 total_cap（按现价折算）
  const tRow = table.row(table.indexOf(sym))
  const totalCap = q?.total_cap ? q.total_cap
    : profile?.total_shares && q ? profile.total_shares * q.price
    : tRow && q && tRow.total_cap > 0 && tRow.price > 0 ? (tRow.total_cap * q.price) / tRow.price : null

  const g = (k: string, v: string, c?: string) => [
    <td key={`${k}-k`} className="g-k">{k}</td>,
    <td key={`${k}-v`} className={`g-v ${c ?? ''}`}>{v}</td>,
  ]

  return (
    <aside className="ip">
      <div className="ip-title">
        <b>{q?.name ?? '—'}</b>
        <span className="num">{q?.code ?? sym}</span>
        {q?.t0 && <span className="ip-tag">T+0</span>}
        {surv && surv.level > 0 && <span className={`ip-tag lv${surv.level}`} title={surv.reason || surv.cn}>监管Lv{surv.level}</span>}
        <button className="ip-watch" onClick={() => toggleWatch(sym)} title={inWatch ? '删除自选股 (Del)' : '加入自选股 (Ins)'}>{inWatch ? '-自选' : '+自选'}</button>
      </div>
      {auction ? (
        <div className="ip-wb num">
          <span>匹配价 <b className={cls(auction.price, pc)}>{fmt.p(auction.price)}</b></span>
          <span>匹配量 <b>{fmt.int(auction.vol)}</b></span>
          <span>未匹配 <b className={sgn(auction.imbalance)}>{auction.imbalance === 0 ? '0' : `${auction.imbalance > 0 ? '买' : '卖'}${fmt.int(Math.abs(auction.imbalance))}`}</b></span>
        </div>
      ) : (
        <div className="ip-wb num">
          <span>委比 <b className={sgn(q?.weibi)}>{q ? `${q.weibi.toFixed(2)}%` : '--'}</b></span>
          <span>委差 <b className={sgn(q?.weicha)}>{q ? fmt.int(q.weicha) : '--'}</b></span>
        </div>
      )}
      <table className="ip-book num">
        <tbody>{sells.map((lv, i) => bookRow(SELL_LBL[i], lv, 'BUY', `s${i}`))}</tbody>
      </table>
      <div className="ip-mid" />
      <table className="ip-book num">
        <tbody>{buys.map((lv, i) => bookRow(BUY_LBL[i], lv, 'SELL', `b${i}`))}</tbody>
      </table>
      <table className="ip-grid num">
        <tbody>
          <tr>{g('现价', fmt.p(q?.price), cls(q?.price, pc))}{g('今开', fmt.p(q?.open), cls(q?.open, pc))}</tr>
          <tr>{g('涨跌', fmt.chg(q?.change), sgn(q?.change))}{g('最高', fmt.p(q?.high), cls(q?.high, pc))}</tr>
          <tr>{g('涨幅', fmt.pct(q?.pct), sgn(q?.pct))}{g('最低', fmt.p(q?.low), cls(q?.low, pc))}</tr>
          <tr>{g('总量', q ? fmt.big(q.volume, 2) : '--')}{g('量比', q?.vol_ratio ? fmt.p(q.vol_ratio) : '--')}</tr>
          <tr>{g('外盘', q ? fmt.big(q.outer, 2) : '--', 'up')}{g('内盘', q ? fmt.big(q.inner, 2) : '--', 'down')}</tr>
          <tr>{g('换手', fmt.pp(q?.turnover))}{g('振幅', fmt.pp(q?.amplitude))}</tr>
          <tr>{g('金额', q ? fmt.big(q.amount, 2) : '--')}{g('均价', fmt.p(q?.avg_price), cls(q?.avg_price, pc))}</tr>
          <tr>{g('涨停', q && q.board !== 'US' ? fmt.p(q.up_limit) : '--', 'up')}{g('跌停', q && q.board !== 'US' ? fmt.p(q.dn_limit) : '--', 'down')}</tr>
          <tr>{g('流通市值', q ? fmt.big(q.float_cap, 2) : '--')}{g('总市值', totalCap ? fmt.big(totalCap, 2) : '--')}</tr>
        </tbody>
      </table>
      <div className="ip-body">
        {infoTab === 'bi' && <TickList ticks={ticks} pc={pc} unit={unit} />}
        {infoTab === 'jia' && <PriceTable sym={sym} pc={pc} />}
        {infoTab === 'zi' && <FlowPane sym={sym} />}
        {infoTab === 'chou' && <ChipsPane sym={sym} />}
        {infoTab === 'zhi' && <ProfilePane profile={profile} q={q} />}
        {infoTab === 'gong' && <NewsPane sym={sym} />}
      </div>
      <div className="ip-tabs">
        {INFO_TABS.map(([k, l, t]) => (
          <button key={k} className={`ip-tab ${infoTab === k ? 'on' : ''}`} onClick={() => setInfoTab(k)} title={t}>{l}</button>
        ))}
      </div>
    </aside>
  )
}

/** 笔：分时成交（最新在下） */
function TickList({ ticks, pc, unit }: { ticks: Tick[]; pc?: number; unit: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const list = useMemo(() => ticks.slice(0, 120).reverse(), [ticks])
  const stick = useRef(true)
  useEffect(() => {
    const el = ref.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [list])
  return (
    <div
      className="ip-scroll"
      ref={ref}
      onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 4 }}
    >
      <table className="ip-ticks num">
        <tbody>
          {list.map((t, i) => (
            <tr key={`${t.time}-${i}`}>
              <td className="tk-t">{t.time.slice(0, 5)}</td>
              <td className={`tk-p ${cls(t.price, pc)}`}>{t.price.toFixed(2)}</td>
              <td className={`tk-v ${t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'} ${t.amt >= 1e6 ? 'tk-big' : ''}`}>{t.vol}</td>
              <td className={`tk-d ${t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}`}>{t.dir}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {list.length === 0 && <div className="ip-empty">暂无成交（{unit}）</div>}
    </div>
  )
}

function usePoll<T>(fn: () => Promise<T>, deps: unknown[], ms: number): T | null {
  const [v, setV] = useState<T | null>(null)
  useEffect(() => {
    let alive = true
    setV(null)
    const run = () => fn().then((d) => { if (alive) setV(d) }).catch(() => {})
    run()
    const id = window.setInterval(run, ms)
    return () => { alive = false; clearInterval(id) }
  }, deps)
  return v
}

/** 价：分价表（由逐笔成交汇总） */
function PriceTable({ sym, pc }: { sym: string; pc?: number }) {
  const ticks = usePoll(() => api.ticks(sym, 1000), [sym], 5000)
  const rows = useMemo(() => {
    const m = new Map<number, { v: number; b: number; s: number }>()
    for (const t of ticks ?? []) {
      const r = m.get(t.price) ?? { v: 0, b: 0, s: 0 }
      r.v += t.vol
      if (t.dir === 'B') r.b += t.vol
      else if (t.dir === 'S') r.s += t.vol
      m.set(t.price, r)
    }
    const arr = [...m.entries()].sort((a, b) => b[0] - a[0])
    const tot = arr.reduce((s, [, r]) => s + r.v, 0) || 1
    const mx = Math.max(1, ...arr.map(([, r]) => r.v))
    return arr.map(([p, r]) => ({ p, ...r, pct: (r.v / tot) * 100, w: (r.v / mx) * 100 }))
  }, [ticks])
  return (
    <div className="ip-scroll">
      <table className="ip-ticks pt num">
        <thead><tr><th>价格</th><th>成交</th><th>比例</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.p}>
              <td className={`tk-p ${cls(r.p, pc)}`}>{r.p.toFixed(2)}</td>
              <td className="tk-v">{r.v}</td>
              <td className="tk-v">{r.pct.toFixed(1)}%</td>
              <td className="pt-bar"><i style={{ width: `${Math.max(2, r.w)}%`, background: r.b >= r.s ? 'var(--up)' : 'var(--down)' }} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {ticks && rows.length === 0 && <div className="ip-empty">暂无成交</div>}
    </div>
  )
}

/** 资：资金流向（按单笔成交金额分档，不含任何账户身份） */
function FlowPane({ sym }: { sym: string }) {
  const flow = usePoll<Flow>(() => api.flow(sym), [sym], 4000)
  if (!flow) return <div className="ip-empty">加载中…</div>
  const hist = flow.history.slice(-5)
  const hmax = Math.max(1, ...hist.map((h) => Math.abs(h.main_net)))
  const total5 = hist.reduce((s, h) => s + h.main_net, 0)
  return (
    <div className="ip-scroll ip-pad">
      <table className="ip-flow num">
        <thead><tr><th /><th>流入</th><th>流出</th><th>净额</th></tr></thead>
        <tbody>
          {flow.buckets.map((b) => (
            <tr key={b.key}>
              <td className="g-k">{b.name}</td>
              <td className="up">{fmt.big(b.buy, 1)}</td>
              <td className="down">{fmt.big(b.sell, 1)}</td>
              <td className={sgn(b.net)}>{fmt.money(b.net, 1)}</td>
            </tr>
          ))}
          <tr className="fl-main">
            <td className="g-k">主力</td>
            <td colSpan={2} className="g-k">超大单+大单净额</td>
            <td className={sgn(flow.main_net)}><b>{fmt.money(flow.main_net, 1)}</b></td>
          </tr>
        </tbody>
      </table>
      <div className="fl-h">近5日主力净流入 <b className={`num ${sgn(total5)}`}>{fmt.money(total5, 1)}</b></div>
      <div className="fl-bars">
        {hist.map((h) => (
          <div key={h.date} className="fl-bar" title={`${h.date} ${fmt.money(h.main_net, 2)}`}>
            <div className="fl-col">
              <i className={h.main_net >= 0 ? 'pos' : 'neg'} style={{ height: `${(Math.abs(h.main_net) / hmax) * 100}%` }} />
            </div>
            <span className="num">{h.date.slice(5)}</span>
          </div>
        ))}
        {hist.length === 0 && <div className="ip-empty">模拟交易日收盘后生成</div>}
      </div>
    </div>
  )
}

/** 筹：筹码分布 */
function ChipsPane({ sym }: { sym: string }) {
  const chips = usePoll<Chips>(() => api.chips(sym), [sym], 10000)
  if (!chips) return <div className="ip-empty">加载中…</div>
  return (
    <div className="ip-chips">
      <div className="ch-cv ip-chips-cv"><ChipsChart chips={chips} /></div>
      <table className="ip-grid num">
        <tbody>
          <tr><td className="g-k">获利比例</td><td className={`g-v ${chips.profit_ratio >= 50 ? 'up' : 'down'}`}>{fmt.pp(chips.profit_ratio, 2)}</td>
            <td className="g-k">平均成本</td><td className="g-v">{fmt.p(chips.avg_cost)}</td></tr>
          <tr><td className="g-k">90%成本</td><td className="g-v" colSpan={3}>{fmt.p(chips.cost_90[0])}-{fmt.p(chips.cost_90[1])}　集中度 {fmt.pp(chips.conc_90, 2)}</td></tr>
          <tr><td className="g-k">70%成本</td><td className="g-v" colSpan={3}>{fmt.p(chips.cost_70[0])}-{fmt.p(chips.cost_70[1])}　集中度 {fmt.pp(chips.conc_70, 2)}</td></tr>
        </tbody>
      </table>
    </div>
  )
}

/** 值：个股资料 F10 简况 */
function ProfilePane({ profile, q }: { profile: Profile | null; q: Quote | null }) {
  if (!profile) return <div className="ip-empty">加载中…</div>
  const r = q?.radar
  const surv = q?.surveillance
  const rows: [string, string][] = [
    ['所属行业', profile.sector || '--'],
    ['板块', `${profile.board_cn} · ${profile.exchange}`],
    ['上市日期', profile.listing_date ?? '--'],
    ['发行价', profile.ipo_price ? fmt.p(profile.ipo_price) : '--'],
    ['总股本', profile.total_shares ? `${fmt.big(profile.total_shares)}股` : '--'],
    ['流通股本', `${fmt.big(profile.float_shares)}股`],
    ['每股收益', profile.eps !== null && profile.eps !== undefined ? String(profile.eps) : '--'],
    ['每股净资产', profile.bps !== null && profile.bps !== undefined ? String(profile.bps) : '--'],
    ['实际控制人', profile.controller ?? '--'],
    ['股东户数', profile.holders_count ? `${fmt.big(profile.holders_count, 2)}${profile.holders_count_date ? `（${profile.holders_count_date}）` : ''}` : '--'],
  ]
  return (
    <div className="ip-scroll ip-pad">
      <table className="ip-kv">
        <tbody>{rows.map(([k, v]) => <tr key={k}><td className="g-k">{k}</td><td>{v}</td></tr>)}</tbody>
      </table>
      {surv && (
        <>
          <div className="fl-h">异动监管</div>
          <table className="ip-kv num">
            <tbody>
              <tr><td className="g-k">监管等级</td><td className={surv.level >= 2 ? 'up' : ''}>Lv.{surv.level} {surv.cn}</td></tr>
              {surv.reason && <tr><td className="g-k">原因</td><td>{surv.reason}</td></tr>}
              {r && r.board !== 'US' && <tr><td className="g-k">3日偏离</td><td>{fmt.pp(r.c3)}（阈值 {fmt.pp(r.thr3)}，余量 {fmt.pp(r.headroom_3d)}）</td></tr>}
              {r && r.board !== 'US' && <tr><td className="g-k">10日偏离</td><td>{fmt.pp(r.c10)}（余量 {fmt.pp(r.headroom_10d)}）</td></tr>}
              {surv.daily_buy_cap && <tr><td className="g-k">单户限买</td><td>{fmt.int(surv.daily_buy_cap)} 股/日</td></tr>}
            </tbody>
          </table>
        </>
      )}
      {profile.top_float_holders.length > 0 && (
        <>
          <div className="fl-h">十大流通股东{profile.source ? `（${profile.source}）` : ''}</div>
          <table className="ip-kv num">
            <tbody>
              {profile.top_float_holders.slice(0, 10).map((h, i) => (
                <tr key={i}><td className="hd-n" title={h.name}>{h.name}</td><td className="r">{h.pct.toFixed(2)}%</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {profile.plans.length > 0 && (
        <>
          <div className="fl-h">减持 / 解禁</div>
          {profile.plans.slice(0, 6).map((p, i) => <div key={i} className="nw-i"><span className="nw-tag">{p.kind}</span>{p.detail}<span className="nw-t">{p.date}</span></div>)}
        </>
      )}
    </div>
  )
}

/** 公：公告与资讯 */
function NewsPane({ sym }: { sym: string }) {
  const news = usePoll<NewsItem[]>(() => api.news(sym), [sym], 10000)
  if (!news) return <div className="ip-empty">加载中…</div>
  return (
    <div className="ip-scroll ip-pad">
      {news.map((n, i) => (
        <div key={i} className="nw-i">
          <span className={`nw-tag ${n.impact === '利好' ? 'up' : n.impact === '利空' ? 'down' : ''}`}>{n.impact}</span>
          {n.title}
          <span className="nw-t num">{n.date ? `${n.date.slice(5)} ` : ''}{n.time}</span>
        </div>
      ))}
      {news.length === 0 && <div className="ip-empty">暂无该股公告或资讯</div>}
    </div>
  )
}
