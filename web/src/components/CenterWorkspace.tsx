import { useEffect, useRef, useState } from 'react'
import { api, boardTag, cls, fmt, sgn, type Period } from '../api'
import { useSim } from '../store'
import type { Bar, Chips, Flow, Minute5, NewsItem, Profile } from '../types'
import { IntradayChart } from './charts/Intraday'
import { KlineChart } from './charts/Kline'

type ChartMode = 'min' | 'min5' | 'day' | 'week' | 'month'
type L2Mode = 'book10' | 'queue' | 'ticks'
type DeckTab = 'flow' | 'chips' | 'profile' | 'news' | 'debrief'

export function CenterWorkspace() {
  const { sym, quote, minute, ticks, watch, toggleWatch, setDraftOrder, workbench, reg, setRightTab, refreshWorkbench } = useSim()
  const [chartMode, setChartMode] = useState<ChartMode>('min')
  const [l2Mode, setL2Mode] = useState<L2Mode>('book10')
  const [deckTab, setDeckTab] = useState<DeckTab>('flow')
  const [min5, setMin5] = useState<Minute5 | null>(null)
  const [bars, setBars] = useState<Bar[]>([])
  const [flow, setFlow] = useState<Flow | null>(null)
  const [chips, setChips] = useState<Chips | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [news, setNews] = useState<NewsItem[]>([])
  const chartBoxRef = useRef<HTMLDivElement>(null)
  const [chartH, setChartH] = useState(310)

  useEffect(() => {
    const el = chartBoxRef.current
    if (!el) return
    const upd = () => setChartH(Math.max(200, el.clientHeight))
    const ro = new ResizeObserver(upd)
    ro.observe(el)
    upd()
    return () => ro.disconnect()
  }, [])

  // Load chart series on mode/sym change
  useEffect(() => {
    if (!sym) return
    if (chartMode === 'min5') {
      api.minute5(sym).then(setMin5).catch(() => {})
    } else if (chartMode === 'day' || chartMode === 'week' || chartMode === 'month') {
      api.kline(sym, chartMode as Period, 260).then(setBars).catch(() => {})
    }
  }, [sym, chartMode])

  // Load bottom deep-dive data lazily & refresh periodically
  useEffect(() => {
    if (!sym) return
    const load = () => {
      if (deckTab === 'flow') api.flow(sym).then(setFlow).catch(() => {})
      else if (deckTab === 'chips') api.chips(sym).then(setChips).catch(() => {})
      else if (deckTab === 'profile') api.profile(sym).then(setProfile).catch(() => {})
      else if (deckTab === 'news') api.news(sym).then(setNews).catch(() => {})
    }
    load()
    const id = window.setInterval(load, 4000)
    return () => clearInterval(id)
  }, [sym, deckTab])

  const isFav = watch.includes(sym)
  const isUS = quote?.currency === 'USD'
  const ccy = isUS ? '$' : '¥'
  const unitLbl = isUS ? '股' : '手'
  const tag = quote ? boardTag(quote.board_cn, quote.name, quote.board) : null

  const asks10 = (quote?.asks || []).slice(0, 10).reverse()
  const bids10 = (quote?.bids || []).slice(0, 10)
  const maxVol = Math.max(1, ...asks10.map((x) => x.vol), ...bids10.map((x) => x.vol))

  const radar = quote?.radar
  const surv = quote?.surveillance || radar?.tier
  const tips = workbench?.guidance.tips || []
  const topTip = tips[0]

  const minDays = minute ? [{ date: '', prev_close: minute.prev_close, points: minute.points }] : []
  const overlay = quote?.suspended
    ? '该股当前处于强制停牌核查状态'
    : quote?.phase === 'OPEN_AUCTION' || quote?.phase === 'OPEN_AUCTION_NC'
      ? `集合竞价中${quote.auction?.price ? ` · 虚拟参考价 ${fmt.p(quote.auction.price)}` : ''}`
      : quote?.phase === 'PRE_OPEN'
        ? '09:25-09:30 等待开盘（委托已暂存）'
        : undefined

  return (
    <section className="col">
      {/* Stock Header + Surveillance & Deviation Radar */}
      <div className="quote-hdr">
        <div className="quote-hdr-top">
          <div className="quote-id">
            <button
              className={`srow-star ${isFav ? 'on' : ''}`}
              style={{ fontSize: 16 }}
              onClick={() => toggleWatch(sym)}
              title={isFav ? '取消自选' : '加入自选'}
            >
              {isFav ? '★' : '☆'}
            </button>
            <span className="quote-title">{quote?.name || sym}</span>
            <span className="quote-code num">{quote?.code}</span>
            {tag && <span className={`btag ${tag}`}>{tag}</span>}
            {quote?.t0 && <span className="btag t0">美股 T+0 · 1股起</span>}
            {quote && <span className="badge muted">{quote.sector}</span>}
          </div>

          <div className="quote-price-blk">
            <span className={`quote-big num ${sgn(quote?.pct)}`}>
              {ccy}{fmt.p(quote?.price)}
            </span>
            <div className={`quote-chg num ${sgn(quote?.pct)}`}>
              <span>{fmt.chg(quote?.change)}</span>
              <span>{fmt.pct(quote?.pct)}</span>
            </div>
          </div>
        </div>

        <div className="quote-stats num">
          <span>今开<b className={cls(quote?.open, quote?.prev_close)}>{fmt.p(quote?.open)}</b></span>
          <span>最高<b className={cls(quote?.high, quote?.prev_close)}>{fmt.p(quote?.high)}</b></span>
          <span>最低<b className={cls(quote?.low, quote?.prev_close)}>{fmt.p(quote?.low)}</b></span>
          <span>昨收<b>{fmt.p(quote?.prev_close)}</b></span>
          <span>均价<b>{fmt.p(quote?.avg_price)}</b></span>
          <span>换手<b>{fmt.pp(quote?.turnover)}</b></span>
          <span>量比<b>{fmt.p(quote?.vol_ratio)}</b></span>
          <span>成交额<b>{fmt.big(quote?.amount)}</b></span>
          <span>涨停<b className="up">{fmt.p(quote?.up_limit)}</b></span>
          <span>跌停<b className="down">{fmt.p(quote?.dn_limit)}</b></span>
        </div>

        <div className="radar-bar">
          <span className={`radar-badge lv${surv?.level ?? 0}`}>
            监管 Lv.{surv?.level ?? 0} · {surv?.cn || '正常监管'}
          </span>
          {radar && radar.board !== 'US' ? (
            <>
              <span className="muted">
                控异动雷达：3日累计偏离 <b className="num">{fmt.pct(radar.c3)}</b>
                （距 ±{radar.thr3}% 红线余量 <b className={`num ${(radar.headroom_3d ?? 99) < 5 ? 'up' : ''}`}>{fmt.pp(radar.headroom_3d)}</b>）
              </span>
              <span className="muted">
                10日偏离 <b className="num">{fmt.pct(radar.c10)}</b>（余量 <b className="num">{fmt.pp(radar.headroom_10d)}</b>）
              </span>
              {radar.streak > 0 && <span className="badge warn">{radar.streak}连板</span>}
            </>
          ) : (
            <span className="muted">
              美股规则：无固定涨跌停（±25% LULD 熔断带）· USD 报价，按实时汇率 <b className="num">1 USD = {fmt.p(quote?.fx_rate ?? 7.25)} CNY</b> 统一结算净值
            </span>
          )}
          {surv?.margin_banned && <span className="badge danger">暂停融资买入</span>}
          {surv?.daily_buy_cap && <span className="badge danger">单户限买 {fmt.big(surv.daily_buy_cap)}股</span>}
        </div>
      </div>

      {/* Primary Chart + Unified L2 Orderbook */}
      <div className="canvas-split">
        <div className="chart-pane">
          <div className="chart-tabs">
            <div className="tab-row">
              {([
                ['min', '分时'],
                ['min5', '五日'],
                ['day', '日K'],
                ['week', '周K'],
                ['month', '月K'],
              ] as [ChartMode, string][]).map(([m, lbl]) => (
                <button key={m} className={`ctab ${chartMode === m ? 'on' : ''}`} onClick={() => setChartMode(m)}>
                  {lbl}
                </button>
              ))}
            </div>
            <span className="muted" style={{ fontSize: 11 }}>
              点击右侧盘口价格可一键填入下单价
            </span>
          </div>

          <div className="chart-box" ref={chartBoxRef}>
            {chartMode === 'min' && (
              <IntradayChart
                days={minDays}
                hi={quote?.high}
                lo={quote?.low}
                height={chartH}
                overlay={overlay}
              />
            )}
            {chartMode === 'min5' && (
              <IntradayChart days={min5?.days || minDays} height={chartH} />
            )}
            {(chartMode === 'day' || chartMode === 'week' || chartMode === 'month') && (
              <KlineChart bars={bars} period={chartMode} height={chartH} />
            )}
          </div>
        </div>

        {/* ONE Unified L2 Orderbook */}
        <div className="l2-pane">
          <div className="l2-head">
            <div className="tab-row">
              <button className={`ctab ${l2Mode === 'book10' ? 'on' : ''}`} onClick={() => setL2Mode('book10')}>十档</button>
              <button className={`ctab ${l2Mode === 'queue' ? 'on' : ''}`} onClick={() => setL2Mode('queue')}>队列</button>
              <button className={`ctab ${l2Mode === 'ticks' ? 'on' : ''}`} onClick={() => setL2Mode('ticks')}>逐笔</button>
            </div>
            <span className="muted num" style={{ fontSize: 10.5 }}>
              委比 <b className={sgn(quote?.weibi)}>{fmt.pct(quote?.weibi, 1)}</b>
            </span>
          </div>

          <div className="l2-body">
            {l2Mode === 'book10' && (
              <>
                {asks10.map((lvl, idx) => {
                  const rank = asks10.length - idx
                  return (
                    <div
                      key={`a-${rank}`}
                      className="l2-row"
                      onClick={() => setDraftOrder(lvl.price, 'BUY')}
                      title="点击以该卖价快速填入买入价"
                    >
                      <div className="l2-bar ask" style={{ width: `${Math.min(100, (lvl.vol / maxVol) * 100)}%` }} />
                      <span className="l2-lbl">卖{rank}</span>
                      <span className={`l2-px num ${cls(lvl.price, quote?.prev_close)}`}>{fmt.p(lvl.price)}</span>
                      <span className="l2-vol num">{fmt.int(lvl.vol)}</span>
                    </div>
                  )
                })}
                <div className="l2-mid num">
                  <span className={`quote-chg ${sgn(quote?.pct)}`}>
                    现价 {fmt.p(quote?.price)}
                  </span>
                  <span className="muted">
                    外<b className="up">{fmt.big(quote?.outer, 1)}</b> / 内<b className="down">{fmt.big(quote?.inner, 1)}</b>
                  </span>
                </div>
                {bids10.map((lvl, idx) => {
                  const rank = idx + 1
                  return (
                    <div
                      key={`b-${rank}`}
                      className="l2-row"
                      onClick={() => setDraftOrder(lvl.price, 'SELL')}
                      title="点击以该买价快速填入卖出价"
                    >
                      <div className="l2-bar bid" style={{ width: `${Math.min(100, (lvl.vol / maxVol) * 100)}%` }} />
                      <span className="l2-lbl">买{rank}</span>
                      <span className={`l2-px num ${cls(lvl.price, quote?.prev_close)}`}>{fmt.p(lvl.price)}</span>
                      <span className="l2-vol num">{fmt.int(lvl.vol)}</span>
                    </div>
                  )
                })}
              </>
            )}

            {l2Mode === 'queue' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '4px 2px' }}>
                <div>
                  <div className="card-hdr">
                    <span className="down" style={{ fontWeight: 700 }}>卖一委托队列 ({fmt.p(quote?.asks?.[0]?.price)})</span>
                    <span className="muted num">前50笔({unitLbl})</span>
                  </div>
                  <div className="queue-grid">
                    {(quote?.ask_queue || []).map((q, i) => (
                      <span key={i} className={`q-chip num ${q.mine ? 'mine' : ''}`}>{q.vol}</span>
                    ))}
                    {!(quote?.ask_queue?.length) && <span className="muted">暂无挂单</span>}
                  </div>
                </div>
                <div>
                  <div className="card-hdr">
                    <span className="up" style={{ fontWeight: 700 }}>买一委托队列 ({fmt.p(quote?.bids?.[0]?.price)})</span>
                    <span className="muted num">高亮=我的单</span>
                  </div>
                  <div className="queue-grid">
                    {(quote?.bid_queue || []).map((q, i) => (
                      <span key={i} className={`q-chip num ${q.mine ? 'mine' : ''}`}>{q.vol}</span>
                    ))}
                    {!(quote?.bid_queue?.length) && <span className="muted">暂无挂单</span>}
                  </div>
                </div>
              </div>
            )}

            {l2Mode === 'ticks' && (
              <div>
                {ticks.slice(0, 60).map((t, i) => (
                  <div key={i} className="tick-row num">
                    <span className="muted">{t.time}</span>
                    <span className={cls(t.price, quote?.prev_close)}>{fmt.p(t.price)}</span>
                    <span style={{ textAlign: 'right' }}>{t.vol}</span>
                    <span style={{ textAlign: 'right', fontWeight: 700 }} className={t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}>
                      {t.dir}
                    </span>
                  </div>
                ))}
                {ticks.length === 0 && <div className="muted" style={{ padding: 16, textAlign: 'center' }}>暂无逐笔成交</div>}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Deep-Dive Analysis Deck */}
      <div className="bottom-deck">
        <div className="deck-head">
          <div className="tab-row">
            {([
              ['flow', '资金流向'],
              ['chips', '筹码分布'],
              ['profile', 'F10 简况与股东'],
              ['news', '公告与异动精灵'],
              ['debrief', `每日复盘 (${workbench?.guidance.debriefs.length ?? 0})`],
            ] as [DeckTab, string][]).map(([id, lbl]) => (
              <button key={id} className={`ctab ${deckTab === id ? 'on' : ''}`} onClick={() => setDeckTab(id)}>
                {lbl}
              </button>
            ))}
          </div>
        </div>

        <div className="deck-body">
          {deckTab === 'flow' && flow && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div className="card-hdr">
                <span className="muted">主动成交分档统计（严格遵循行情口径）</span>
                <span className="num">
                  主力净流入：<b className={sgn(flow.main_net)}>{fmt.money(flow.main_net)}</b>
                </span>
              </div>
              <div className="flow-grid">
                {flow.buckets.map((b) => (
                  <div key={b.key} className="kpi">
                    <span className="k">{b.name}净额</span>
                    <span className={`v num ${sgn(b.net)}`}>{fmt.money(b.net)}</span>
                    <span className="muted num" style={{ fontSize: 10.5 }}>
                      买 {fmt.big(b.buy, 1)} / 卖 {fmt.big(b.sell, 1)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {deckTab === 'chips' && chips && (
            <div style={{ display: 'grid', gridTemplateColumns: '210px 1fr', gap: 14 }}>
              <div className="kpi-grid">
                <div className="kpi">
                  <span className="k">获利比例</span>
                  <span className={`v num ${chips.profit_ratio > 50 ? 'up' : 'down'}`}>{fmt.pp(chips.profit_ratio, 1)}</span>
                </div>
                <div className="kpi">
                  <span className="k">平均成本</span>
                  <span className="v num">{fmt.p(chips.avg_cost)}</span>
                </div>
                <div className="kpi">
                  <span className="k">90% 成本区间</span>
                  <span className="v num" style={{ fontSize: 11.5 }}>{fmt.p(chips.cost_90[0])}–{fmt.p(chips.cost_90[1])}</span>
                </div>
                <div className="kpi">
                  <span className="k">90% 集中度</span>
                  <span className="v num">{fmt.pp(chips.conc_90, 1)}</span>
                </div>
              </div>
              <div className="chip-bars">
                {(() => {
                  const mx = Math.max(0.01, ...chips.bins.map((b) => b.pct))
                  return [...chips.bins].reverse().slice(0, 24).map((b, i) => (
                    <div key={i} className="chip-row num">
                      <span className={b.price <= chips.price ? 'up' : 'muted'}>{fmt.p(b.price)}</span>
                      <div className="chip-track">
                        <div className={`chip-fill ${b.price <= chips.price ? 'win' : 'lose'}`} style={{ width: `${(b.pct / mx) * 100}%` }} />
                      </div>
                      <span className="muted" style={{ textAlign: 'right' }}>{b.pct.toFixed(1)}%</span>
                    </div>
                  ))
                })()}
              </div>
            </div>
          )}

          {deckTab === 'profile' && profile && (
            <div style={{ display: 'grid', gridTemplateColumns: '260px 1fr', gap: 14 }}>
              <div className="kpi-grid">
                <div className="kpi"><span className="k">板块 / 行业</span><span className="v" style={{ fontSize: 12 }}>{profile.board_cn} · {profile.sector}</span></div>
                <div className="kpi"><span className="k">流通股本</span><span className="v num">{fmt.big(profile.float_shares)}股</span></div>
                <div className="kpi"><span className="k">EPS / BPS</span><span className="v num">{profile.eps ?? '--'} / {profile.bps ?? '--'}</span></div>
                <div className="kpi"><span className="k">股东户数</span><span className="v num">{profile.holders_count ? fmt.big(profile.holders_count, 1) : '--'}</span></div>
              </div>
              <div>
                <div className="card-hdr" style={{ marginBottom: 4 }}>
                  <span style={{ fontWeight: 700, fontSize: 12 }}>前十大流通股东 ({profile.source || '公开F10'})</span>
                  {profile.controller && <span className="muted" style={{ fontSize: 11 }}>实控人：{profile.controller}</span>}
                </div>
                <table className="tbl">
                  <thead><tr><th>股东名称</th><th className="r">持股数</th><th className="r">占流通比</th></tr></thead>
                  <tbody>
                    {(profile.top_float_holders || []).slice(0, 6).map((h, i) => (
                      <tr key={i}>
                        <td>{h.name}</td>
                        <td className="r num">{fmt.big(h.shares)}</td>
                        <td className="r num">{h.pct.toFixed(2)}%</td>
                      </tr>
                    ))}
                    {!(profile.top_float_holders?.length) && (
                      <tr><td colSpan={3} className="muted">美股 / 指数标的暂以市场公开财报结构为主</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {deckTab === 'news' && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
              <div>
                <div style={{ fontWeight: 700, marginBottom: 5, fontSize: 12 }}>个股资讯与监管公告</div>
                {news.slice(0, 8).map((n, i) => (
                  <div key={i} style={{ display: 'flex', gap: 8, padding: '4px 0', borderBottom: '1px solid var(--border)', fontSize: 11.5 }}>
                    <span className={`badge ${n.impact === '利好' ? 'ok' : n.impact === '利空' ? 'danger' : 'warn'}`}>{n.impact}</span>
                    <span style={{ flex: 1 }}>{n.title}</span>
                    <span className="muted num">{n.time}</span>
                  </div>
                ))}
                {news.length === 0 && <div className="muted">今日暂无该股公告或消息</div>}
              </div>
              <div>
                <div style={{ fontWeight: 700, marginBottom: 5, fontSize: 12 }}>全市场短线精灵异动</div>
                {(reg?.alerts || []).slice(0, 8).map((a, i) => (
                  <div key={i} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid var(--border)', fontSize: 11.5 }}>
                    <span><b>{a.name}</b> <span className="muted">{a.kind}</span></span>
                    <span className="num"><b className={a.kind.includes('跌') ? 'down' : 'up'}>{a.value}</b> <span className="muted">{a.time}</span></span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {deckTab === 'debrief' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(workbench?.guidance.debriefs || []).map((d, i) => (
                <div key={i} className="card" style={{ padding: '8px 10px' }}>
                  <div className="card-hdr">
                    <span><b>第 {d.day} 日 ({d.date})</b> · {d.role_name}</span>
                    <span className={`badge ${d.grade === 'S' || d.grade === 'A' ? 'ok' : d.grade === 'B' ? 'info' : 'danger'}`}>
                      评分 {d.score} ({d.grade}级)
                    </span>
                  </div>
                  {d.lines.map((ln, k) => (
                    <div key={k} style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>• {ln}</div>
                  ))}
                </div>
              ))}
              {!(workbench?.guidance.debriefs?.length) && (
                <div className="muted">点击顶部「到收盘」或等待 15:00 收盘后，系统将自动生成每日策略与合规复盘体检报告。</div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Subtle 1-line Contextual Assistant Strip */}
      {topTip && (
        <div className="assist-strip">
          <span className={`assist-tag ${topTip.level}`}>副手研判</span>
          <div className="assist-text" title={topTip.body}>
            <strong>{topTip.title}</strong>
            {topTip.body}
          </div>
          <button className="btn-sm" onClick={() => setRightTab('guide')}>详情</button>
          <button
            className="muted"
            onClick={() => api.guideAction({ action: 'dismiss_tip', id: topTip.id }).then(refreshWorkbench)}
            title="忽略该提示"
          >
            ✕
          </button>
        </div>
      )}
    </section>
  )
}
