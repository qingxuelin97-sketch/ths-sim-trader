import { useEffect, useState } from 'react'
import { api, boardTag, cls, fmt, ORDER_TYPE_CN, sgn, type OrderType, type Period } from '../api'
import { IntradayChart } from '../components/charts/Intraday'
import { KlineChart } from '../components/charts/Kline'
import { IconCheck, IconLock, IconSearch } from '../components/NavIcons'
import { isOpenOrder, useSim } from '../store'
import type { Bar, Chips, Flow, Minute5, NewsItem, Profile } from '../types'

type ChartMode = 'min' | 'min5' | 'day' | 'week' | 'month'
type InfoSub = 'book' | 'flow' | 'chips' | 'profile' | 'news'

export function TradeView({ onOpenSearch }: { onOpenSearch: () => void }) {
  const {
    sym, quote, minute, ticks, account, orders, watch, toggleWatch, workbench, reg,
    draftPrice, draftSide, draftQty, setSym, setDraftOrder, setNav, refreshTrading, toast,
  } = useSim()

  const [chartMode, setChartMode] = useState<ChartMode>('min')
  const [infoSub, setInfoSub] = useState<InfoSub>('book')
  const [min5, setMin5] = useState<Minute5 | null>(null)
  const [bars, setBars] = useState<Bar[]>([])
  const [flow, setFlow] = useState<Flow | null>(null)
  const [chips, setChips] = useState<Chips | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [news, setNews] = useState<NewsItem[]>([])

  // Order ticket state
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [otype, setOtype] = useState<OrderType>('LIMIT')
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { setSide(draftSide) }, [draftSide])
  useEffect(() => { if (draftPrice !== null) setPrice(draftPrice.toFixed(2)) }, [draftPrice])
  useEffect(() => { if (draftQty !== null) setQty(String(draftQty)) }, [draftQty])

  useEffect(() => {
    if (quote && quote.symbol === sym && quote.price) {
      if (draftPrice === null) setPrice(quote.price.toFixed(2))
    }
    setOtype('LIMIT')
    if (draftQty === null) setQty('')
  }, [sym, quote?.symbol])

  useEffect(() => {
    if (!sym) return
    if (chartMode === 'min5') api.minute5(sym).then(setMin5).catch(() => {})
    else if (chartMode === 'day' || chartMode === 'week' || chartMode === 'month') {
      api.kline(sym, chartMode as Period, 260).then(setBars).catch(() => {})
    }
  }, [sym, chartMode])

  useEffect(() => {
    if (!sym) return
    const load = () => {
      if (infoSub === 'flow') api.flow(sym).then(setFlow).catch(() => {})
      else if (infoSub === 'chips') api.chips(sym).then(setChips).catch(() => {})
      else if (infoSub === 'profile') api.profile(sym).then(setProfile).catch(() => {})
      else if (infoSub === 'news') api.news(sym).then(setNews).catch(() => {})
    }
    load()
    const id = window.setInterval(load, 4000)
    return () => clearInterval(id)
  }, [sym, infoSub])

  const heldPositions = (account?.positions || []).filter((p) => p.total > 0)
  const pos = heldPositions.find((p) => p.symbol === sym)
  const thisOpenOrders = orders.filter((o) => o.symbol === sym && isOpenOrder(o))

  const isFav = watch.includes(sym)
  const isUS = quote?.currency === 'USD'
  const ccy = isUS ? '$' : '¥'
  const fx = quote?.fx_rate ?? 1.0
  const lot = quote?.lot ?? 100
  const tag = quote ? boardTag(quote.board_cn, quote.name, quote.board) : null

  const numPrice = Number(price) || quote?.price || 0
  const maxBuy = numPrice > 0 && account ? Math.floor((account.available * 0.998) / (numPrice * fx) / (isUS ? 1 : 100)) * (isUS ? 1 : 100) : 0
  const maxSell = pos?.sellable ?? 0
  const maxQ = side === 'BUY' ? maxBuy : maxSell
  const numQty = Math.max(0, Math.floor(Number(qty) || 0))
  const estCNY = numPrice * numQty * fx

  const applyFrac = (f: number) => {
    if (maxQ <= 0) return setQty('0')
    let q = isUS ? Math.floor(maxQ * f) : Math.floor((maxQ * f) / 100) * 100
    if (side === 'BUY' && quote?.board === 'STAR' && q > 0 && q < 200) q = Math.min(maxQ, 200)
    if (side === 'SELL' && f === 1) q = maxSell
    setQty(String(Math.max(0, q)))
  }

  // Pre-trade compliance nudge
  let preWarn: string | null = null
  if (workbench && quote && numQty > 0) {
    const eq = Math.max(1, workbench.derivatives.net_equity)
    if (workbench.role.id === 'public_fund') {
      const floor = workbench.role.public_fund_style === 'mixed' ? 60 : 80
      if (side === 'SELL' && workbench.compliance.stock_pct - (estCNY / eq) * 100 < floor) {
        preWarn = `公募合规提醒：卖出后股票仓位将低于 ${floor}% 底线，建议去「专业台 → 衍生品工具」做空期指对冲。`
      } else if (side === 'BUY' && ((pos?.value ?? 0) + estCNY) / eq * 100 > 10) {
        preWarn = `双十限制提醒：买入后单票占比将超基金净值 10% 上限。`
      }
    }
    if (quote.surveillance && quote.surveillance.level >= 2 && side === 'BUY') {
      preWarn = `监管警示：${quote.name} 处于 Lv.${quote.surveillance.level} 重点监控，随时可能触发停牌核查。`
    }
  }

  const submit = async () => {
    if (!quote || numQty <= 0) return toast('warn', '请输入委托数量')
    setBusy(true)
    try {
      const r = await api.order({
        symbol: sym, side, type: otype,
        price: otype === 'LIMIT' ? Number(price) : null,
        qty: numQty,
      })
      toast(side === 'BUY' ? 'buy' : 'sell', `${side === 'BUY' ? '买入' : '卖出'}委托已提交`, r.order?.msg || `${quote.name} ${numQty}股`)
      setQty('')
      refreshTrading()
    } catch (e: any) {
      toast('error', '下单被拒', e?.message ?? String(e))
    } finally {
      setBusy(false)
    }
  }

  const asks10 = (quote?.asks || []).slice(0, 10)
  const bids10 = (quote?.bids || []).slice(0, 10)
  const maxVol = Math.max(1, ...asks10.map((x) => x.vol), ...bids10.map((x) => x.vol))
  const radar = quote?.radar
  const surv = quote?.surveillance || radar?.tier
  const minDays = minute ? [{ date: '', prev_close: minute.prev_close, points: minute.points }] : []
  const overlay = quote?.suspended
    ? '该股当前处于强制停牌核查状态'
    : quote?.phase === 'OPEN_AUCTION' || quote?.phase === 'OPEN_AUCTION_NC'
      ? `集合竞价中${quote.auction?.price ? ` · 虚拟参考价 ${fmt.p(quote.auction.price)}` : ''}`
      : quote?.phase === 'PRE_OPEN'
        ? '09:25-09:30 等待开盘（委托已暂存）'
        : undefined

  return (
    <div className="trade-layout">
      {/* LEFT: Calm, Spacious Chart + Sub-Tab Deep Dive */}
      <div className="trade-left">
        {/* Quick Held-Stocks Strip + Search Switcher */}
        <div className="held-quick-strip">
          <button className="held-chip" onClick={onOpenSearch}>
            <IconSearch size={13} /> 切换股票
          </button>
          <button className="held-chip" onClick={() => setNav('portfolio')}>
            全部持仓 ({heldPositions.length})
          </button>
          {heldPositions.map((p) => (
            <button
              key={p.symbol}
              className={`held-chip ${p.symbol === sym ? 'on' : ''}`}
              onClick={() => setSym(p.symbol)}
            >
              <span>{p.name}</span>
              <span className={`num ${sgn(p.pnl_pct)}`}>{fmt.pct(p.pnl_pct)}</span>
            </button>
          ))}
        </div>

        {/* Clean Stock Quote Header */}
        <div className="stock-bar">
          <div>
            <div className="stock-id-grp">
              <button
                style={{ fontSize: 18, color: isFav ? 'var(--amber)' : 'var(--text-muted)' }}
                onClick={() => toggleWatch(sym)}
                title={isFav ? '移出自选' : '加入自选'}
              >
                {isFav ? '★' : '☆'}
              </button>
              <span className="stock-name-lg">{quote?.name || sym}</span>
              <span className="muted num" style={{ fontSize: 13 }}>{quote?.code}</span>
              {tag && <span className={`btag ${tag}`}>{tag}</span>}
              {quote?.t0 && <span className="btag t0">美股 T+0 · 1股起</span>}
              <span className={`badge ${(surv?.level ?? 0) >= 2 ? 'danger' : (surv?.level ?? 0) === 1 ? 'warn' : 'ok'}`}>
                监管 Lv.{surv?.level ?? 0} · {surv?.cn || '正常'}
              </span>
            </div>
            <div className="muted num" style={{ fontSize: 12, marginTop: 4, display: 'flex', gap: 14, flexWrap: 'wrap' }}>
              <span>今开 <b className={cls(quote?.open, quote?.prev_close)}>{fmt.p(quote?.open)}</b></span>
              <span>最高 <b className={cls(quote?.high, quote?.prev_close)}>{fmt.p(quote?.high)}</b></span>
              <span>最低 <b className={cls(quote?.low, quote?.prev_close)}>{fmt.p(quote?.low)}</b></span>
              <span>换手 <b>{fmt.pp(quote?.turnover)}</b></span>
              <span>量比 <b>{fmt.p(quote?.vol_ratio)}</b></span>
              {radar && radar.board !== 'US' && (
                <span>3日异动余量 <b>{fmt.pp(radar.headroom_3d)}</b></span>
              )}
            </div>
          </div>

          <div style={{ textAlign: 'right' }}>
            <div className={`stock-px-lg num ${sgn(quote?.pct)}`}>{ccy}{fmt.p(quote?.price)}</div>
            <div className={`num ${sgn(quote?.pct)}`} style={{ fontSize: 13.5, fontWeight: 700 }}>
              {fmt.chg(quote?.change)} &nbsp; {fmt.pct(quote?.pct)}
            </div>
          </div>
        </div>

        {/* Spacious Full-Width Chart Card */}
        <div className="chart-card">
          <div className="chart-bar">
            <div style={{ display: 'flex', gap: 4 }}>
              {([['min', '分时'], ['min5', '五日'], ['day', '日K'], ['week', '周K'], ['month', '月K']] as [ChartMode, string][]).map(([m, l]) => (
                <button key={m} className={`btn-sm ${chartMode === m ? 'primary' : ''}`} onClick={() => setChartMode(m)}>{l}</button>
              ))}
            </div>
            <span className="muted num" style={{ fontSize: 12 }}>
              涨停 <b className="up">{fmt.p(quote?.up_limit)}</b> · 跌停 <b className="down">{fmt.p(quote?.dn_limit)}</b>
            </span>
          </div>
          <div style={{ height: 350, position: 'relative' }}>
            {chartMode === 'min' && <IntradayChart days={minDays} hi={quote?.high} lo={quote?.low} height={350} overlay={overlay} />}
            {chartMode === 'min5' && <IntradayChart days={min5?.days || minDays} height={350} />}
            {(chartMode === 'day' || chartMode === 'week' || chartMode === 'month') && <KlineChart bars={bars} period={chartMode} height={350} />}
          </div>
        </div>

        {/* Single Focused Sub-View Below Chart (ZERO Stacking!) */}
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="card-hdr" style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {([
                ['book', '十档盘口与逐笔'],
                ['flow', '资金流向'],
                ['chips', '筹码分布'],
                ['profile', 'F10 简况与股东'],
                ['news', '公告与异动'],
              ] as [InfoSub, string][]).map(([id, lbl]) => (
                <button key={id} className={`btn-sm ${infoSub === id ? 'primary' : ''}`} onClick={() => setInfoSub(id)}>
                  {lbl}
                </button>
              ))}
            </div>
            {infoSub === 'book' && <span className="muted" style={{ fontSize: 12 }}>点击任意价格直接填入右侧下单价</span>}
          </div>

          <div style={{ padding: '14px 16px' }}>
            {infoSub === 'book' && quote?.auction && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div className="alert-box info" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                  <span>
                    <b>集合竞价阶段（真实交易所口径）：</b>仅揭示虚拟参考价、预计匹配量与未匹配剩余量，不展示未撮合的交叉盘口。
                  </span>
                  <button className="btn-sm primary" onClick={() => api.control('jump_open').then(() => refreshTrading())}>
                    跳过竞价 → 09:30 开盘
                  </button>
                </div>
                <div className="kpi-grid cols-3">
                  <div className="kpi">
                    <span className="k">虚拟撮合参考价</span>
                    <span className={`v num ${cls(quote.auction.price, quote.prev_close)}`}>{ccy}{fmt.p(quote.auction.price ?? quote.price)}</span>
                  </div>
                  <div className="kpi">
                    <span className="k">预计匹配成交量</span>
                    <span className="v num">{fmt.int(quote.auction.vol)} {isUS ? '股' : '手'}</span>
                  </div>
                  <div className="kpi">
                    <span className="k">未匹配剩余量</span>
                    <span className={`v num ${sgn(quote.auction.imbalance)}`}>
                      {quote.auction.imbalance > 0 ? `买方余 ${fmt.int(quote.auction.imbalance)}` : quote.auction.imbalance < 0 ? `卖方余 ${fmt.int(-quote.auction.imbalance)}` : '买卖均衡'}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {infoSub === 'book' && !quote?.auction && (
              <div className="l2-split">
                <div>
                  <div className="field-lbl" style={{ marginBottom: 6 }}>
                    <b className="up">买盘十档 (BID)</b>
                    <span className="muted num">委比 {fmt.pct(quote?.weibi, 1)}</span>
                  </div>
                  {bids10.map((lvl, i) => (
                    <div key={i} className="l2-row" onClick={() => setDraftOrder(lvl.price, 'SELL')}>
                      <div className="l2-bar bid" style={{ width: `${Math.min(100, (lvl.vol / maxVol) * 100)}%` }} />
                      <span className="muted">买{i + 1}</span>
                      <span className={`num ${cls(lvl.price, quote?.prev_close)}`} style={{ fontWeight: 700 }}>{fmt.p(lvl.price)}</span>
                      <span className="num" style={{ textAlign: 'right' }}>{fmt.int(lvl.vol)}</span>
                    </div>
                  ))}
                </div>

                <div>
                  <div className="field-lbl" style={{ marginBottom: 6 }}>
                    <b className="down">卖盘十档 (ASK)</b>
                    <span className="muted num">外{fmt.big(quote?.outer, 1)} / 内{fmt.big(quote?.inner, 1)}</span>
                  </div>
                  {asks10.map((lvl, i) => (
                    <div key={i} className="l2-row" onClick={() => setDraftOrder(lvl.price, 'BUY')}>
                      <div className="l2-bar ask" style={{ width: `${Math.min(100, (lvl.vol / maxVol) * 100)}%` }} />
                      <span className="muted">卖{i + 1}</span>
                      <span className={`num ${cls(lvl.price, quote?.prev_close)}`} style={{ fontWeight: 700 }}>{fmt.p(lvl.price)}</span>
                      <span className="num" style={{ textAlign: 'right' }}>{fmt.int(lvl.vol)}</span>
                    </div>
                  ))}
                </div>

                <div style={{ borderLeft: '1px solid var(--border)', paddingLeft: 12 }}>
                  <div className="field-lbl" style={{ marginBottom: 6 }}><b>实时逐笔成交</b></div>
                  <div style={{ maxHeight: 240, overflowY: 'auto' }}>
                    {ticks.slice(0, 24).map((t, i) => (
                      <div key={i} style={{ display: 'grid', gridTemplateColumns: '62px 1fr 52px 14px', gap: 6, fontSize: 11.5, padding: '2px 0' }} className="num">
                        <span className="muted">{t.time}</span>
                        <span className={cls(t.price, quote?.prev_close)}>{fmt.p(t.price)}</span>
                        <span style={{ textAlign: 'right' }}>{fmt.big(t.vol, 1)}</span>
                        <span style={{ textAlign: 'right', fontWeight: 700 }} className={t.dir === 'B' ? 'up' : t.dir === 'S' ? 'down' : 'flat'}>{t.dir}</span>
                      </div>
                    ))}
                    {ticks.length === 0 && <div className="muted" style={{ padding: 12 }}>等待连续竞价成交…</div>}
                  </div>
                </div>
              </div>
            )}

            {infoSub === 'flow' && flow && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div className="field-lbl">
                  <span>主动成交金额分档统计</span>
                  <span className="num">主力净流入：<b className={sgn(flow.main_net)}>{fmt.money(flow.main_net)}</b></span>
                </div>
                <div className="kpi-grid cols-4">
                  {flow.buckets.map((b) => (
                    <div key={b.key} className="kpi">
                      <span className="k">{b.name}净额</span>
                      <span className={`v num ${sgn(b.net)}`}>{fmt.money(b.net)}</span>
                      <span className="muted num" style={{ fontSize: 11 }}>买 {fmt.big(b.buy, 1)} / 卖 {fmt.big(b.sell, 1)}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {infoSub === 'chips' && chips && (
              <div className="kpi-grid cols-4">
                <div className="kpi"><span className="k">获利比例</span><span className={`v num ${chips.profit_ratio > 50 ? 'up' : 'down'}`}>{fmt.pp(chips.profit_ratio, 1)}</span></div>
                <div className="kpi"><span className="k">筹码平均成本</span><span className="v num">{fmt.p(chips.avg_cost)}</span></div>
                <div className="kpi"><span className="k">90% 成本区间</span><span className="v num">{fmt.p(chips.cost_90[0])} – {fmt.p(chips.cost_90[1])}</span></div>
                <div className="kpi"><span className="k">90% 筹码集中度</span><span className="v num">{fmt.pp(chips.conc_90, 1)}</span></div>
              </div>
            )}

            {infoSub === 'profile' && profile && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div className="kpi-grid cols-4">
                  <div className="kpi"><span className="k">板块 / 行业</span><span className="v" style={{ fontSize: 13 }}>{profile.board_cn} · {profile.sector}</span></div>
                  <div className="kpi"><span className="k">流通股本</span><span className="v num">{fmt.big(profile.float_shares)}股</span></div>
                  <div className="kpi"><span className="k">EPS / BPS</span><span className="v num">{profile.eps ?? '--'} / {profile.bps ?? '--'}</span></div>
                  <div className="kpi"><span className="k">股东户数</span><span className="v num">{profile.holders_count ? fmt.big(profile.holders_count, 1) : '--'}</span></div>
                </div>
                {(profile.top_float_holders?.length ?? 0) > 0 && (
                  <table className="data-tbl">
                    <thead><tr><th>前十大流通股东 ({profile.source || '公开F10'})</th><th className="r">持股数</th><th className="r">占流通比</th></tr></thead>
                    <tbody>
                      {profile.top_float_holders.slice(0, 6).map((h, i) => (
                        <tr key={i}><td>{h.name}</td><td className="r num">{fmt.big(h.shares)}</td><td className="r num">{h.pct.toFixed(2)}%</td></tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}

            {infoSub === 'news' && (
              <div className="grid-2">
                <div>
                  <div style={{ fontWeight: 700, marginBottom: 8 }}>个股资讯与公告</div>
                  {news.slice(0, 6).map((n, i) => (
                    <div key={i} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)', fontSize: 12.5 }}>
                      <span className={`badge ${n.impact === '利好' ? 'ok' : n.impact === '利空' ? 'danger' : 'warn'}`} style={{ marginRight: 6 }}>{n.impact}</span>
                      {n.title} <span className="muted num" style={{ marginLeft: 6 }}>{n.time}</span>
                    </div>
                  ))}
                  {news.length === 0 && <div className="muted">今日暂无该股公告或资讯</div>}
                </div>
                <div>
                  <div style={{ fontWeight: 700, marginBottom: 8 }}>全市场短线精灵异动</div>
                  {(reg?.alerts || []).slice(0, 6).map((a, i) => (
                    <div key={i} style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid var(--border)', fontSize: 12.5 }}>
                      <span><b>{a.name}</b> <span className="muted">{a.kind}</span></span>
                      <span className="num"><b className={a.kind.includes('跌') ? 'down' : 'up'}>{a.value}</b> <span className="muted">{a.time}</span></span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* RIGHT: Focused Execution Column (Current Holding Clarity + Clean Order Ticket) */}
      <aside className="trade-right">
        {/* Crystal-Clear Holding Status for THIS Stock */}
        <div className="pos-callout">
          <div className="card-hdr">
            <span style={{ fontWeight: 700, fontSize: 13 }}>当前持仓状态 · {quote?.name || sym}</span>
            <button className="muted" style={{ fontSize: 12 }} onClick={() => setNav('portfolio')}>查看全部持仓 →</button>
          </div>
          {pos ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }} className="num">
                <span>总持仓 <b>{fmt.int(pos.total)} 股</b></span>
                <span className={sgn(pos.pnl)}>浮盈 <b>{fmt.money(pos.pnl)} ({fmt.pct(pos.pnl_pct)})</b></span>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {pos.sellable > 0 && (
                  <span className="sell-pill ready"><IconCheck />现可卖 {fmt.int(pos.sellable)} 股</span>
                )}
                {pos.locked > 0 && (
                  <span className="sell-pill locked"><IconLock />今日新买 · T+1 锁 {fmt.int(pos.locked)} 股</span>
                )}
                {pos.frozen > 0 && (
                  <span className="sell-pill frozen">挂单冻结 {fmt.int(pos.frozen)} 股</span>
                )}
              </div>
            </>
          ) : (
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5 }} className="muted">
              <span>当前未持有该股</span>
              <span className="num">可用现金 <b style={{ color: 'var(--text-primary)' }}>¥{fmt.big(account?.available)}</b></span>
            </div>
          )}
        </div>

        {/* Focused Order Ticket */}
        <div className="card">
          <div className="seg-2">
            <button className={`buy ${side === 'BUY' ? 'on' : ''}`} onClick={() => setSide('BUY')}>买入 BUY</button>
            <button className={`sell ${side === 'SELL' ? 'on' : ''}`} onClick={() => setSide('SELL')}>卖出 SELL</button>
          </div>

          <div className="field-row">
            <div className="field-lbl">
              <span>委托方式</span>
              <span className="muted">{isUS ? '美股 T+0 · 1股起' : `${quote?.board_cn || 'A股'} · ${lot}股起`}</span>
            </div>
            <div className="input-grp">
              <select value={otype} onChange={(e) => setOtype(e.target.value as OrderType)}>
                {(quote?.order_types || ['LIMIT']).map((t) => (
                  <option key={t} value={t}>{ORDER_TYPE_CN[t] || t}</option>
                ))}
              </select>
            </div>
          </div>

          {otype === 'LIMIT' && (
            <div className="field-row">
              <div className="field-lbl" style={{ gap: 8, whiteSpace: 'nowrap' }}>
                <span>委托价 ({isUS ? 'USD' : 'CNY'})</span>
                <span className="num muted" style={{ fontSize: 11.5 }}>
                  <button className="down" onClick={() => quote && setPrice(quote.dn_limit.toFixed(2))}>跌停 {fmt.p(quote?.dn_limit)}</button>
                  {' / '}
                  <button className="up" onClick={() => quote && setPrice(quote.up_limit.toFixed(2))}>涨停 {fmt.p(quote?.up_limit)}</button>
                </span>
              </div>
              <div className="input-grp">
                <button className="step-btn" onClick={() => setPrice(Math.max(0.01, (Number(price) || quote?.price || 1) - 0.01).toFixed(2))}>−</button>
                <input className="num" value={price} onChange={(e) => setPrice(e.target.value)} inputMode="decimal" />
                <button className="step-btn" onClick={() => setPrice(((Number(price) || quote?.price || 1) + 0.01).toFixed(2))}>+</button>
              </div>
            </div>
          )}

          <div className="field-row">
            <div className="field-lbl">
              <span>委托数量 (股)</span>
              <span className="num muted">最多可{side === 'BUY' ? '买' : '卖'} <b style={{ color: 'var(--text-primary)' }}>{fmt.int(maxQ)}</b> 股</span>
            </div>
            <div className="input-grp">
              <button className="step-btn" onClick={() => setQty(String(Math.max(0, numQty - lot)))}>−</button>
              <input className="num" value={qty} onChange={(e) => setQty(e.target.value)} placeholder={`最小 ${lot} 股`} inputMode="numeric" />
              <button className="step-btn" onClick={() => setQty(String(numQty + lot))}>+</button>
            </div>
            <div className="quick-fracs">
              {([['1/4', 0.25], ['1/2', 0.5], ['3/4', 0.75], ['全仓', 1]] as [string, number][]).map(([l, f]) => (
                <button key={l} className="qbtn" onClick={() => applyFrac(f)}>{l}</button>
              ))}
            </div>
          </div>

          <div className="field-lbl num">
            <span>预估成交金额 (折合 CNY)</span>
            <b style={{ color: 'var(--text-primary)', fontSize: 14 }}>¥{fmt.cash(estCNY)}</b>
          </div>

          {side === 'SELL' && maxSell === 0 && pos && pos.locked > 0 && (
            <div className="alert-box warn">
              该股 {fmt.int(pos.locked)} 股为今日新买，受 A股 T+1 规则限制须明日方可卖出。
            </div>
          )}
          {preWarn && <div className="alert-box warn">{preWarn}</div>}

          <button
            className={`btn ${side === 'BUY' ? 'buy' : 'sell'}`}
            style={{ height: 42, fontSize: 14.5 }}
            disabled={busy || quote?.suspended || (side === 'SELL' && maxSell === 0)}
            onClick={submit}
          >
            {quote?.suspended
              ? '停牌核查中不可交易'
              : side === 'SELL' && maxSell === 0
                ? '无可卖股份 (T+1锁定)'
                : `${side === 'BUY' ? '确认买入' : '确认卖出'} ${quote?.name || ''}`}
          </button>
        </div>

        {/* Open Orders for THIS stock only */}
        {thisOpenOrders.length > 0 && (
          <div className="card">
            <div className="card-hdr">
              <span className="card-title" style={{ fontSize: 13.5 }}>本股当前挂单 ({thisOpenOrders.length})</span>
            </div>
            {thisOpenOrders.map((o) => (
              <div key={o.oid} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 0', borderBottom: '1px solid var(--border)', fontSize: 12.5 }}>
                <div>
                  <span className={o.side === '买入' ? 'up' : 'down'} style={{ fontWeight: 700 }}>{o.side}</span>{' '}
                  <span className="num">{o.price ? fmt.p(o.price) : '市价'} × {o.qty}</span>
                  <div className="muted num" style={{ fontSize: 11 }}>{o.status}{o.queue_ahead !== null ? ` · 前排 ${o.queue_ahead}` : ''}</div>
                </div>
                <button
                  className="btn-sm danger"
                  onClick={() => api.cancel(o.oid).then(() => { toast('info', '撤单成功'); refreshTrading() })}
                >
                  撤单
                </button>
              </div>
            ))}
          </div>
        )}
      </aside>
    </div>
  )
}
