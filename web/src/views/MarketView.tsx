import { useMemo, useState } from 'react'
import { boardTag, fmt, searchStocks, sgn } from '../api'
import { IconSearch } from '../components/NavIcons'
import { useSim } from '../store'

type MarketCat = 'ALL' | 'WATCH' | 'MAIN' | 'GROWTH' | 'BSE' | 'ST' | 'US'
type SortKey = 'default' | 'pct_desc' | 'pct_asc' | 'amt_desc' | 'turn_desc'

const CATS: { id: MarketCat; label: string }[] = [
  { id: 'ALL', label: '全部市场' },
  { id: 'WATCH', label: '我的自选' },
  { id: 'MAIN', label: '沪深主板' },
  { id: 'GROWTH', label: '创业·科创' },
  { id: 'BSE', label: '北交所 30cm' },
  { id: 'ST', label: 'ST 风险警示' },
  { id: 'US', label: '美股 T+0' },
]

export function MarketView() {
  const { status, rows, watch, toggleWatch, account, openTradeFor } = useSim()
  const [cat, setCat] = useState<MarketCat>('ALL')
  const [kw, setKw] = useState('')
  const [sort, setSort] = useState<SortKey>('default')

  const watchSet = useMemo(() => new Set(watch), [watch])
  const posMap = useMemo(() => new Map((account?.positions || []).filter((p) => p.total > 0).map((p) => [p.symbol, p])), [account])

  const keyIdx = useMemo(() => {
    const pick = ['sh000001', 'sz399006', 'bj899050', 'usNDX']
    return (status?.indices || []).filter((i) => pick.includes(i.symbol))
  }, [status])

  const list = useMemo(() => {
    let arr = rows
    if (cat === 'WATCH') arr = arr.filter((r) => watchSet.has(r.symbol))
    else if (cat === 'MAIN') arr = arr.filter((r) => r.board === 'MAIN')
    else if (cat === 'GROWTH') arr = arr.filter((r) => r.board === 'CHINEXT' || r.board === 'STAR')
    else if (cat === 'BSE') arr = arr.filter((r) => r.board === 'BSE')
    else if (cat === 'ST') arr = arr.filter((r) => r.board === 'ST')
    else if (cat === 'US') arr = arr.filter((r) => r.board === 'US')

    if (kw.trim()) arr = searchStocks(arr, kw, 50)
    else arr = [...arr]

    if (sort === 'pct_desc') arr.sort((a, b) => b.pct - a.pct)
    else if (sort === 'pct_asc') arr.sort((a, b) => a.pct - b.pct)
    else if (sort === 'amt_desc') arr.sort((a, b) => b.amount - a.amount)
    else if (sort === 'turn_desc') arr.sort((a, b) => b.turnover - a.turnover)
    return arr
  }, [rows, cat, watchSet, kw, sort])

  return (
    <div className="page-wrap">
      <div className="page-top">
        <div>
          <h1 className="page-title">全市场行情</h1>
          <p className="page-sub">覆盖沪深主板、创业板、科创板、北交所 30cm、ST 及美股 T+0 实盘历史标的 · 点击任意股票立即进入专注交易台</p>
        </div>
        <div className="subnav">
          {CATS.map((c) => (
            <button key={c.id} className={`subtab ${cat === c.id ? 'on' : ''}`} onClick={() => setCat(c.id)}>
              {c.label}
            </button>
          ))}
        </div>
      </div>

      {/* 4 Clean Index Cards */}
      <div className="idx-cards">
        {keyIdx.map((idx) => (
          <div key={idx.symbol} className="idx-card">
            <div className="idx-card-top">
              <b>{idx.name}</b>
              <span className="badge muted">{idx.market === 'US' ? '美股指数' : 'A股指数'}</span>
            </div>
            <div className={`idx-card-px num ${sgn(idx.pct)}`}>{fmt.p(idx.last)}</div>
            <div className={`num ${sgn(idx.pct)}`} style={{ fontSize: 12.5, fontWeight: 600 }}>
              {fmt.chg(idx.change)} &nbsp; {fmt.pct(idx.pct)}
            </div>
          </div>
        ))}
      </div>

      {/* Spacious Screener Table Card */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="card-hdr" style={{ padding: '14px 20px', borderBottom: '1px solid var(--border)' }}>
          <div className="hdr-search" style={{ width: 320 }}>
            <IconSearch />
            <input
              value={kw}
              onChange={(e) => setKw(e.target.value)}
              placeholder="筛选代码、名称或拼音首字母 (如 NVDA, GZMT)"
              style={{ border: 'none', background: 'transparent', width: '100%', color: 'var(--text-primary)' }}
            />
            {kw && <button className="muted" onClick={() => setKw('')}>✕</button>}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="muted" style={{ fontSize: 12 }}>排序：</span>
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              style={{ height: 32, padding: '0 10px', borderRadius: 8, background: 'var(--bg-elevated)', border: '1px solid var(--border-strong)', fontSize: 12.5 }}
            >
              <option value="default">默认精选</option>
              <option value="pct_desc">涨幅由高到低</option>
              <option value="pct_asc">跌幅由深到浅</option>
              <option value="amt_desc">成交额最高</option>
              <option value="turn_desc">换手率最高</option>
            </select>
          </div>
        </div>

        <div className="tbl-wrap">
          <table className="data-tbl">
            <thead>
              <tr>
                <th style={{ width: 36 }}>自选</th>
                <th>股票名称 / 板块标签</th>
                <th className="r">最新价</th>
                <th className="r">涨跌幅</th>
                <th className="r">成交额</th>
                <th className="r">换手率</th>
                <th className="r">5分钟涨速</th>
                <th className="r">操作</th>
              </tr>
            </thead>
            <tbody>
              {list.map((r) => {
                const tag = boardTag(r.board_cn, r.name, r.board)
                const fav = watchSet.has(r.symbol)
                const held = posMap.get(r.symbol)
                const surv = r.surv_level ?? 0
                const ccy = r.currency === 'USD' ? '$' : '¥'
                return (
                  <tr key={r.symbol} style={{ cursor: 'pointer' }} onClick={() => openTradeFor(r.symbol, 'BUY')}>
                    <td onClick={(e) => { e.stopPropagation(); toggleWatch(r.symbol) }}>
                      <button style={{ fontSize: 16, color: fav ? 'var(--amber)' : 'var(--text-muted)' }}>
                        {fav ? '★' : '☆'}
                      </button>
                    </td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                        <b style={{ fontSize: 14 }}>{r.name}</b>
                        {tag && <span className={`btag ${tag}`}>{tag}</span>}
                        {r.t0 && <span className="btag t0">T+0</span>}
                        {surv >= 2 && <span className="btag surv">重点监控 Lv.{surv}</span>}
                        {held && <span className="badge info">已持 {fmt.int(held.total)}股</span>}
                      </div>
                      <div className="muted num" style={{ fontSize: 11.5 }}>{r.code} · {r.board_cn} · {r.sector}</div>
                    </td>
                    <td className={`r num ${sgn(r.pct)}`} style={{ fontSize: 15, fontWeight: 700 }}>
                      {ccy}{fmt.p(r.price)}
                    </td>
                    <td className="r">
                      <span className={`badge num ${r.pct > 0 ? 'danger' : r.pct < 0 ? 'ok' : 'muted'}`}
                        style={{
                          background: r.pct > 0 ? 'var(--up-soft)' : r.pct < 0 ? 'var(--down-soft)' : 'var(--bg-elevated)',
                          color: r.pct > 0 ? 'var(--up)' : r.pct < 0 ? 'var(--down)' : 'var(--text-secondary)',
                          fontSize: 12.5,
                        }}
                      >
                        {r.suspended ? '停牌核查' : fmt.pct(r.pct)}
                      </span>
                    </td>
                    <td className="r num">{fmt.big(r.amount)}</td>
                    <td className="r num">{fmt.pp(r.turnover)}</td>
                    <td className={`r num ${sgn(r.speed5)}`}>{fmt.pct(r.speed5)}</td>
                    <td className="r" onClick={(e) => e.stopPropagation()}>
                      <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                        <button className="btn-sm buy" onClick={() => openTradeFor(r.symbol, 'BUY', r.ask1 ?? r.price)}>买入</button>
                        {held && held.sellable > 0 && (
                          <button className="btn-sm sell" onClick={() => openTradeFor(r.symbol, 'SELL', r.bid1 ?? r.price, held.sellable)}>卖出</button>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
              {list.length === 0 && (
                <tr><td colSpan={8} className="muted" style={{ textAlign: 'center', padding: 36 }}>暂无符合条件的标的</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
