import { useEffect, useMemo, useRef, useState } from 'react'
import { api, boardTag, cls, fmt } from '../api'
import type { Period } from '../api'
import { usePoll } from '../hooks'
import { useSim } from '../store'
import { IntradayChart } from '../components/charts/Intraday'
import { KlineChart } from '../components/charts/Kline'
import { DepthPanel } from '../components/Depth'
import { IconBack, IconSearch, IconStar, IconTriL, IconTriR } from '../components/Icons'
import { ChipsPanel, FlowPanel, ProfilePanel, StockNews } from '../components/StockPanels'
import type { MinuteDay, Quote } from '../types'
import type { Nav } from './nav'

type ChartTab = 'min' | '5d' | 'day' | 'week' | 'month'
type InfoTab = 'flow' | 'chips' | 'news' | 'profile'

const CHART_TABS: { k: ChartTab; t: string }[] = [
  { k: 'min', t: '分时' }, { k: '5d', t: '五日' }, { k: 'day', t: '日K' }, { k: 'week', t: '周K' }, { k: 'month', t: '月K' },
]
const INFO_TABS: { k: InfoTab; t: string }[] = [
  { k: 'flow', t: '资金' }, { k: 'chips', t: '筹码' }, { k: 'news', t: '公告' }, { k: 'profile', t: '简况' },
]

export function StockPage({ nav, chartReq }: { nav: Nav; chartReq?: { tab: string; n: number } | null }) {
  const { sym, quote, ticks, minute, rowMap, rows, watch, toggleWatch, navOrder, setSym, status } = useSim()
  const row = rowMap.get(sym)
  const [chart, setChart] = useState<ChartTab>('min')
  const [info, setInfo] = useState<InfoTab>('flow')
  const [scrolled, setScrolled] = useState(false)
  const bodyRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!chartReq) return
    if (chartReq.tab === 'toggle') setChart((c) => (c === 'min' ? 'day' : 'min'))
    else if (chartReq.tab === 'flow') { setInfo('flow'); bodyRef.current?.querySelector('.info-tabs')?.scrollIntoView({ block: 'start', behavior: 'smooth' }) }
    else setChart(chartReq.tab as ChartTab)
  }, [chartReq?.n])

  const period: Period | null = chart === 'day' || chart === 'week' || chart === 'month' ? chart : null
  const on = (cond: boolean) => !!sym && cond
  const bars = usePoll(on(!!period) ? () => api.kline(sym, period!, 300) : null, [sym, period], 5000)
  const five = usePoll(on(chart === '5d') ? () => api.minute5(sym) : null, [sym, chart === '5d'], 10000)
  const flow = usePoll(on(info === 'flow') ? () => api.flow(sym) : null, [sym, info === 'flow'], 3000)
  const chips = usePoll(on(info === 'chips') ? () => api.chips(sym) : null, [sym, info === 'chips'], 15000)
  const snews = usePoll(on(true) ? () => api.news(sym) : null, [sym], 10000)
  const profile = usePoll(on(info === 'profile') ? () => api.profile(sym) : null, [sym, info === 'profile'], 0)

  const q: Quote | null = quote
  const name = q?.name ?? row?.name ?? ''
  const code = q?.code ?? row?.code ?? sym.slice(2)
  const pc = q?.prev_close ?? row?.prev_close ?? 0
  const price = q?.price ?? row?.price ?? null
  const c = cls(price, pc)
  const watched = watch.includes(sym)
  const badge = boardTag(q?.board_cn ?? row?.board_cn, name)
  const market = sym.startsWith('sh') ? '沪' : sym.startsWith('sz') ? '深' : '北'

  // prev / next stock in the list the user came from
  const order = navOrder.current.includes(sym) ? navOrder.current : rows.map((r) => r.symbol)
  const step = (d: number) => {
    const i = order.indexOf(sym)
    if (i < 0 || !order.length) return
    setSym(order[(i + d + order.length) % order.length])
  }

  const today: MinuteDay[] = useMemo(() => (minute ? [{ date: status?.date ?? '', prev_close: minute.prev_close, points: minute.points }] : []), [minute, status?.date])
  const fiveDays: MinuteDay[] = useMemo(() => {
    if (!five || five.symbol !== sym) return []
    const days = five.days.slice()
    const last = days[days.length - 1]
    if (minute && last && last.date === status?.date) days[days.length - 1] = { ...last, points: minute.points }
    return days
  }, [five, minute, sym, status?.date])

  const latest = snews?.[0]
  const chartH = nav.wide ? 372 : 300
  const depthW = nav.wide ? 172 : 128

  const pickLevel = (p: number, side: 'BUY' | 'SELL') => nav.openTrade(side === 'BUY' ? 'buy' : 'sell', sym, p)

  let overlay: React.ReactNode = null
  if (chart === 'min' && q) {
    if (q.suspended) overlay = <div className="ov-box">停牌中</div>
    else if (!minute?.points.length && q.auction) {
      overlay = (
        <div className="ov-box auction num">
          <b>{q.phase_cn}</b>
          <span>匹配价 <em className={cls(q.auction.price, pc)}>{fmt.p(q.auction.price)}</em></span>
          <span>匹配量 {fmt.big(q.auction.vol)}手　未匹配 {fmt.big(q.auction.imbalance)}手</span>
        </div>
      )
    } else if (!minute?.points.length) overlay = <div className="ov-box">等待开盘</div>
  }

  return (
    <div className="page stock-page">
      <header className="phd stock-hd">
        <div className="phd-bar">
          <div className="phd-l">{!nav.wide && <button className="phd-ic" onClick={nav.back} aria-label="返回"><IconBack size={24} /></button>}</div>
          <div className="phd-c st-title">
            <button className="tri" onClick={() => step(-1)} aria-label="上一只"><IconTriL size={16} /></button>
            <div className="st-name">
              <div className="st-n">{name}</div>
              {scrolled && q ? (
                <div className="st-sub num">{fmt.p(q.price)}　{fmt.pct(q.pct)}</div>
              ) : (
                <div className="st-sub num">{code}<i className="mk">{market}</i>{badge && <i className="mk">{badge}</i>}{(q?.board_cn ?? row?.board_cn) === '主板' && <i className="mk">主板</i>}</div>
              )}
            </div>
            <button className="tri" onClick={() => step(1)} aria-label="下一只"><IconTriR size={16} /></button>
          </div>
          <div className="phd-r">
            <button className="phd-ic" onClick={() => nav.openSearch()} aria-label="搜索"><IconSearch size={22} /></button>
          </div>
        </div>
      </header>

      <div className="page-body st-body" ref={bodyRef} onScroll={(e) => setScrolled((e.target as HTMLElement).scrollTop > 96)}>
        <section className="pblock">
          <div className="pb-main">
            <div className={`pb-price num ${c}`}>{fmt.p(price)}</div>
            <div className={`pb-chg num ${c}`}><span>{fmt.chg(q?.change ?? row?.change)}</span><span>{fmt.pct(q?.pct ?? row?.pct)}</span></div>
          </div>
          <div className="pb-grid num">
            <Cell k="高" v={fmt.p(q?.high)} c={cls(q?.high, pc)} />
            <Cell k="量" v={q ? `${fmt.big(q.volume)}手` : '--'} />
            <Cell k="量比" v={q ? q.vol_ratio.toFixed(2) : '--'} />
            <Cell k="低" v={fmt.p(q?.low)} c={cls(q?.low, pc)} />
            <Cell k="额" v={q ? fmt.big(q.amount) : '--'} />
            <Cell k="换" v={q ? fmt.pp(q.turnover) : '--'} />
            <Cell k="开" v={fmt.p(q?.open)} c={cls(q?.open, pc)} />
            <Cell k="流通" v={q ? fmt.big(q.float_cap, 1) : '--'} />
            <Cell k="振幅" v={q ? fmt.pp(q.amplitude) : '--'} />
            <Cell k="涨停" v={fmt.p(q?.up_limit)} c="up" />
            <Cell k="跌停" v={fmt.p(q?.dn_limit)} c="down" />
            <Cell k="昨收" v={fmt.p(pc)} />
          </div>
        </section>

        <StatusChips q={q} time={q?.time} />

        {latest && (
          <button className="st-news" onClick={() => { setInfo('news'); bodyRef.current?.querySelector('.info-tabs')?.scrollIntoView({ block: 'start', behavior: 'smooth' }) }}>
            <i className={`imp ${latest.impact === '利好' ? 'good' : latest.impact === '利空' ? 'bad' : 'note'}`}>{latest.impact}</i>
            <span className="t">{latest.title}</span>
            <span className="tm num">{latest.time}</span>
          </button>
        )}

        <section className="chart-card">
          <div className="ctabs">
            {CHART_TABS.map((t) => <span key={t.k} className={chart === t.k ? 'on' : ''} onClick={() => setChart(t.k)}>{t.t}</span>)}
          </div>
          {(chart === 'min' || chart === '5d') && (
            <div className="min-wrap">
              <div className="min-chart">
                {chart === 'min'
                  ? <IntradayChart key={`m-${sym}`} days={today} hi={q?.high} lo={q?.low} height={chartH} overlay={overlay}
                      legendRight={q ? <span className="lg-k">{q.phase === 'CONTINUOUS' ? '' : q.phase_cn}</span> : null} />
                  : <IntradayChart key={`5-${sym}`} days={fiveDays} height={chartH}
                      overlay={!five ? <div className="ov-box">加载中…</div> : null} />}
              </div>
              <div style={{ width: depthW, flex: `0 0 ${depthW}px` }}>
                <DepthPanel q={q} ticks={ticks} height={chartH} onPick={pickLevel} />
              </div>
            </div>
          )}
          {period && (
            <KlineChart key={`k-${sym}-${period}`} bars={bars ?? []} period={period} height={chartH + 24} />
          )}
        </section>

        <section className="info-card">
          <div className="ctabs info-tabs">
            {INFO_TABS.map((t) => <span key={t.k} className={info === t.k ? 'on' : ''} onClick={() => setInfo(t.k)}>{t.t}</span>)}
          </div>
          <div className="info-body">
            {info === 'flow' && <FlowPanel flow={flow && flow.symbol === sym ? flow : null} today={status?.phase === 'CLOSED' || (q && q.volume > 0) ? status?.date ?? '' : ''} />}
            {info === 'chips' && <ChipsPanel chips={chips && chips.symbol === sym ? chips : null} />}
            {info === 'news' && <StockNews items={snews} />}
            {info === 'profile' && <ProfilePanel p={profile && profile.symbol === sym ? profile : null} price={price} />}
          </div>
        </section>
        <div className="foot-note">行情为模拟撮合生成，盘口仅显示价位与数量，不显示任何交易者信息。</div>
      </div>

      <footer className="st-foot">
        <button className={`sf-ic ${watched ? 'on' : ''}`} onClick={() => toggleWatch(sym)}>
          <IconStar size={20} filled={watched} /><span>{watched ? '已自选' : '+自选'}</span>
        </button>
        <button className="sf-btn buy" onClick={() => nav.openTrade('buy', sym)}>买入</button>
        <button className="sf-btn sell" onClick={() => nav.openTrade('sell', sym)}>卖出</button>
      </footer>
    </div>
  )
}

function Cell({ k, v, c }: { k: string; v: string; c?: string }) {
  return <div className="pb-cell"><span className="k">{k}</span><span className={`v ${c ?? ''}`}>{v}</span></div>
}

export function StatusChips({ q, time }: { q: Quote | null; time?: string }) {
  if (!q) return null
  const chips: { t: string; c: string }[] = []
  if (q.suspended) chips.push({ t: '停牌', c: 'grey' })
  if (q.phase === 'OPEN_AUCTION' || q.phase === 'OPEN_AUCTION_NC' || q.phase === 'CLOSE_AUCTION') chips.push({ t: q.phase_cn, c: 'orange' })
  else if (q.phase === 'PRE_OPEN') chips.push({ t: '竞价结束待开盘', c: 'orange' })
  else if (q.phase === 'CLOSED') chips.push({ t: '已收盘', c: 'grey' })
  else chips.push({ t: '交易中', c: 'blue' })
  if (q.sealed_up) chips.push({ t: '涨停', c: 'red' })
  if (q.sealed_dn) chips.push({ t: '跌停', c: 'green' })
  if (q.opened_board > 0) chips.push({ t: `炸板${q.opened_board}次`, c: 'grey' })
  return (
    <div className="st-chips">
      {chips.map((x) => <span key={x.t} className={`schip ${x.c}`}>{x.t}</span>)}
      {q.auction && <span className="schip-t num">匹配 {fmt.p(q.auction.price)} · {fmt.big(q.auction.vol)}手 · 未匹配 {fmt.big(q.auction.imbalance)}手</span>}
      <span className="grow" />
      <span className="schip-t num">{q.board_cn} · {q.sector}　{time}</span>
    </div>
  )
}
