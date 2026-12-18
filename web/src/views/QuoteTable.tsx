import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { apiCaps, cls, fmt, isNum, type Board, type SortKey } from '../api'
import { ContextMenu, type CtxItem } from '../shell/Dialogs'
import { BOARD_CN, useSim } from '../store'
import type { MarketRow } from '../types'

type ColKey =
  | 'idx' | 'code' | 'name' | 'pct' | 'price' | 'change' | 'bid1' | 'ask1' | 'volume' | 'last_qty' | 'turnover' | 'vol_ratio'
  | 'amplitude' | 'high' | 'low' | 'open' | 'prev_close' | 'amount' | 'float_cap' | 'industry' | 'speed' | 'total_cap' | 'board'

interface Col { k: ColKey; t: string; w: number; sort?: SortKey; left?: boolean; sticky?: number }

const COLS: Col[] = [
  { k: 'idx', t: '序', w: 42, sticky: 0 },
  { k: 'code', t: '代码', w: 66, sort: 'code', left: true, sticky: 1 },
  { k: 'name', t: '名称', w: 88, left: true, sticky: 2 },
  { k: 'pct', t: '涨幅%', w: 68, sort: 'pct' },
  { k: 'price', t: '现价', w: 68, sort: 'price' },
  { k: 'change', t: '涨跌', w: 62, sort: 'change' },
  { k: 'bid1', t: '买价', w: 68 },
  { k: 'ask1', t: '卖价', w: 68 },
  { k: 'volume', t: '总手', w: 84, sort: 'volume' },
  { k: 'last_qty', t: '现手', w: 58 },
  { k: 'turnover', t: '换手%', w: 62, sort: 'turnover' },
  { k: 'vol_ratio', t: '量比', w: 54, sort: 'vol_ratio' },
  { k: 'amplitude', t: '振幅%', w: 62, sort: 'amplitude' },
  { k: 'high', t: '最高', w: 68 },
  { k: 'low', t: '最低', w: 68 },
  { k: 'open', t: '今开', w: 68 },
  { k: 'prev_close', t: '昨收', w: 68 },
  { k: 'amount', t: '总金额', w: 86, sort: 'amount' },
  { k: 'float_cap', t: '流通市值', w: 90, sort: 'float_cap' },
  { k: 'industry', t: '行业', w: 96, left: true },
  { k: 'speed', t: '涨速%', w: 62, sort: 'speed' },
  { k: 'total_cap', t: '总市值', w: 90, sort: 'total_cap' },
  { k: 'board', t: '市场', w: 66, left: true },
]
const BASE_W = COLS.reduce((s, c) => s + c.w, 0)

const BOARDS: Board[] = ['watch', 'all', 'sh', 'sz', 'cyb', 'kcb', 'bj', 'st', 'hold', 'us']

export const rowHeight = () => (window.innerHeight >= 1000 ? 24 : 22)

function cell(r: MarketRow, k: ColKey, idx: number): [string, string] {
  const pc = r.prev_close
  const halted = r.suspended
  switch (k) {
    case 'idx': return [String(idx + 1), 'q-idx']
    case 'code': return [r.code, 'q-code']
    case 'name': return [r.name, 'q-name']
    case 'pct': return halted ? ['--', 'flat'] : [fmt.chg(r.pct), cls(r.pct, 0)]
    case 'price': return halted ? ['--', 'flat'] : [fmt.p(r.price), cls(r.price, pc)]
    case 'change': return halted ? ['--', 'flat'] : [fmt.chg(r.change), cls(r.change, 0)]
    case 'bid1': return [halted ? '--' : fmt.p(r.bid1), cls(r.bid1, pc)]
    case 'ask1': return [halted ? '--' : fmt.p(r.ask1), cls(r.ask1, pc)]
    case 'volume': return [r.volume ? fmt.big(r.volume, 2) : '0', 'q-vol']
    case 'last_qty': return [isNum(r.last_qty) ? fmt.big(r.last_qty, 0) : '--', 'q-vol']
    case 'turnover': return [fmt.p(r.turnover), '']
    case 'vol_ratio': return [r.vol_ratio ? fmt.p(r.vol_ratio) : '--', '']
    case 'amplitude': return [fmt.p(r.amplitude), '']
    case 'high': return [halted ? '--' : fmt.p(r.high), cls(r.high, pc)]
    case 'low': return [halted ? '--' : fmt.p(r.low), cls(r.low, pc)]
    case 'open': return [halted ? '--' : fmt.p(r.open), cls(r.open, pc)]
    case 'prev_close': return [fmt.p(pc), '']
    case 'amount': return [r.amount ? fmt.big(r.amount, 2) : '0', '']
    case 'float_cap': return [fmt.big(r.float_cap, 2), '']
    case 'industry': return [r.industry || r.sector || '--', 'q-ind']
    case 'speed': return halted ? ['--', 'flat'] : [fmt.chg(r.speed5), cls(r.speed5, 0)]
    case 'total_cap': return [fmt.big(r.total_cap, 2), '']
    case 'board': return [r.board_cn, 'q-ind']
  }
}

const Row = memo(function Row({ r, idx, sel, widths, lefts, held }: {
  r: MarketRow | undefined; idx: number; sel: boolean; widths: number[]; lefts: number[]; held: boolean
}) {
  return (
    <tr className={`q-row ${sel ? 'sel' : ''}`} data-idx={idx}>
      {COLS.map((c, i) => {
        const style = c.sticky !== undefined ? { left: lefts[i] } : undefined
        const stick = c.sticky !== undefined ? ` stk${c.sticky === 2 ? ' stk-last' : ''}` : ''
        if (!r) return <td key={c.k} className={`${c.left ? 'l' : ''}${stick}`} style={style}>{c.k === 'idx' ? idx + 1 : ''}</td>
        const [txt, k] = cell(r, c.k, idx)
        return (
          <td key={c.k} className={`${c.left ? 'l ' : ''}${k}${stick}`} style={style}>
            {txt}
            {c.k === 'name' && (r.surv_level ?? 0) >= 2 && <i className="nm-tag" title={(r.surv_level ?? 0) >= 3 ? '停牌核查' : '严重异常波动 · 重点监控'}>监</i>}
            {c.k === 'name' && held && <i className="nm-tag hold" title="持仓">持</i>}
            {c.k === 'name' && r.suspended && <i className="nm-tag halt">停</i>}
          </td>
        )
      })}
      <td className="q-fill" />
    </tr>
  )
}, (a, b) => a.r === b.r && a.sel === b.sel && a.idx === b.idx && a.widths === b.widths && a.held === b.held)

/** 行情报价表（同花顺：冻结表头、服务端排序、虚拟滚动、底部板块标签） */
export function QuoteTable() {
  const {
    table, board, sort, desc, selIndex, account, watch,
    setBoard, setSort, setSelIndex, openStock, openTrade, addWatch, removeWatch, setInfoTab, setSym, openWin,
  } = useSim()
  const ver = useSyncExternalStore(useCallback((cb) => table.subscribe(cb), [table]), () => table.version)
  const wrapRef = useRef<HTMLDivElement>(null)
  const [vp, setVp] = useState({ top: 0, h: 600, w: 1400 })
  const [menu, setMenu] = useState<{ x: number; y: number; idx: number } | null>(null)
  const ROW_H = rowHeight()
  const HEAD_H = ROW_H + 2

  // 列宽：宽屏时适度放大，余下留白（同花顺式）
  const widths = useMemo(() => {
    const avail = vp.w - 2
    const k = Math.max(1, Math.min(1.16, avail / BASE_W))
    return COLS.map((c) => Math.round(c.w * k))
  }, [vp.w])
  const lefts = useMemo(() => {
    const out: number[] = []
    let acc = 0
    COLS.forEach((c, i) => { out.push(acc); acc += widths[i] })
    return out
  }, [widths])

  useLayoutEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const measure = () => setVp((v) => ({ ...v, h: el.clientHeight, w: el.clientWidth }))
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    measure()
    return () => ro.disconnect()
  }, [])

  const total = Math.max(0, table.total)
  const visRows = Math.max(1, Math.floor((vp.h - HEAD_H) / ROW_H))
  const from = Math.max(0, Math.floor(vp.top / ROW_H) - 6)
  const to = Math.min(Math.max(total, 1), Math.ceil((vp.top + vp.h) / ROW_H) + 6)

  // 换板块/排序 → 回到顶部
  const key = table.key
  useEffect(() => {
    if (wrapRef.current) wrapRef.current.scrollTop = 0
    setVp((v) => ({ ...v, top: 0 }))
  }, [key])

  // 拉取可见区间 + 每 2 秒刷新
  useEffect(() => { void table.view(from, to + 20) }, [table, from, to, key])
  useEffect(() => {
    const id = window.setInterval(() => { void table.view(from, to + 20, 1500) }, 2000)
    return () => clearInterval(id)
  }, [table, from, to, key])

  // 选中行保持可见
  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const y = selIndex * ROW_H
    if (y < el.scrollTop) el.scrollTop = y
    else if (y + ROW_H > el.scrollTop + el.clientHeight - HEAD_H) el.scrollTop = y + ROW_H - (el.clientHeight - HEAD_H)
  }, [selIndex, ROW_H, HEAD_H])

  const onScroll = () => {
    const el = wrapRef.current
    if (!el) return
    const t = el.scrollTop
    window.requestAnimationFrame(() => setVp((v) => (v.top === t ? v : { ...v, top: t })))
  }

  const held = useMemo(() => new Set((account?.positions ?? []).filter((p) => p.total > 0).map((p) => p.symbol)), [account])

  const clickHead = (c: Col) => {
    if (c.k === 'idx') { setSort('', true); return }
    if (!c.sort) return
    if (sort !== c.sort) setSort(c.sort, c.k !== 'code')
    else if (c.k === 'code') setSort(desc ? '' : 'code', true)
    else if (desc) setSort(c.sort, false)
    else setSort('', true)
  }

  const rowFromEvent = (e: React.MouseEvent) => {
    const tr = (e.target as HTMLElement).closest('tr[data-idx]') as HTMLElement | null
    return tr ? Number(tr.dataset.idx) : -1
  }

  const ctxItems = (idx: number): CtxItem[] => {
    const r = table.row(idx)
    if (!r) return []
    const inW = watch.includes(r.symbol)
    return [
      { label: '分时走势', key: 'Enter', run: () => openStock(r.symbol, 'min') },
      { label: '日K线', run: () => openStock(r.symbol, 'day') },
      { label: '个股资料', key: 'F10', run: () => { openStock(r.symbol); setInfoTab('zhi') } },
      { label: '', sep: true },
      { label: '买入', key: 'F1', run: () => openTrade('buy', { symbol: r.symbol }) },
      { label: '卖出', key: 'F2', run: () => openTrade('sell', { symbol: r.symbol }) },
      { label: '', sep: true },
      inW ? { label: '删除自选股', key: 'Del', run: () => removeWatch(r.symbol) } : { label: '加入自选股', key: 'Ins', run: () => addWatch(r.symbol) },
      { label: '', sep: true },
      { label: '设置预警…', run: () => { setSym(r.symbol); openWin('alerts') } },
      { label: '策略回测…', run: () => { setSym(r.symbol); openWin('research', 'backtest') } },
    ]
  }

  const rows: JSX.Element[] = []
  for (let i = from; i < Math.min(to, total); i++) {
    rows.push(<Row key={i} r={table.row(i)} idx={i} sel={i === selIndex} widths={widths} lefts={lefts} held={held.has(table.row(i)?.symbol ?? '')} />)
  }
  const tableW = widths.reduce((a, b) => a + b, 0)
  void ver

  return (
    <div className="qt">
      <div className="qt-wrap" ref={wrapRef} onScroll={onScroll}>
        <table className="qt-tbl num" style={{ minWidth: tableW }}>
          <colgroup>
            {widths.map((w, i) => <col key={COLS[i].k} style={{ width: w }} />)}
            <col />
          </colgroup>
          <thead>
            <tr style={{ height: HEAD_H }}>
              {COLS.map((c, i) => (
                <th
                  key={c.k}
                  className={`${c.left ? 'l' : ''}${c.sort ? ' sortable' : ''}${sort && c.sort === sort ? ' sorted' : ''}${c.sticky !== undefined ? ` stk${c.sticky === 2 ? ' stk-last' : ''}` : ''}`}
                  style={c.sticky !== undefined ? { left: lefts[i] } : undefined}
                  onClick={() => clickHead(c)}
                  title={c.sort ? '点击排序（全市场）' : undefined}
                >
                  {c.t}{sort && c.sort === sort && <span className="sort-ar">{desc ? '↓' : '↑'}</span>}
                </th>
              ))}
              <th className="q-fill" />
            </tr>
          </thead>
          <tbody
            onMouseDown={(e) => { if (e.button === 0 || e.button === 2) { const i = rowFromEvent(e); if (i >= 0) setSelIndex(i) } }}
            onDoubleClick={(e) => { const i = rowFromEvent(e); const r = table.row(i); if (r) openStock(r.symbol) }}
            onContextMenu={(e) => { e.preventDefault(); const i = rowFromEvent(e); if (i >= 0 && table.row(i)) setMenu({ x: e.clientX, y: e.clientY, idx: i }) }}
          >
            {from > 0 && <tr style={{ height: from * ROW_H }} className="q-pad"><td colSpan={COLS.length + 1} /></tr>}
            {rows}
            {total > to && <tr style={{ height: (total - to) * ROW_H }} className="q-pad"><td colSpan={COLS.length + 1} /></tr>}
          </tbody>
        </table>
        {table.total === 0 && (
          <div className="qt-empty">
            {board === 'watch' ? '自选股为空：在行情列表中选中股票，右键「加入自选股」或按 Insert 键添加。'
              : board === 'hold' ? '当前没有持仓股票。'
                : table.error ? `行情加载失败：${table.error}` : '没有符合条件的股票'}
          </div>
        )}
        {table.total < 0 && <div className="qt-empty">正在加载行情…</div>}
      </div>
      <div className="qt-tabs">
        {BOARDS.map((b) => (
          <button key={b} className={`qt-tab ${board === b ? 'on' : ''}`} onClick={() => setBoard(b)}>{BOARD_CN[b]}</button>
        ))}
        <span className="qt-info num">
          {total > 0 ? `共 ${total.toLocaleString()} 只` : ''}
          {sort ? ` · 按${COLS.find((c) => c.sort === sort)?.t ?? sort}${desc ? '降序' : '升序'}` : ''}
          {apiCaps.tableMissing() ? ' · 本地排序' : ''}
          {total > visRows ? ` · ${Math.min(total, Math.floor(vp.top / ROW_H) + 1)}-${Math.min(total, Math.floor(vp.top / ROW_H) + visRows)}` : ''}
        </span>
      </div>
      {menu && <ContextMenu x={menu.x} y={menu.y} items={ctxItems(menu.idx)} onClose={() => setMenu(null)} />}
    </div>
  )
}
