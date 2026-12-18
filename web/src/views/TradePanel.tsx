import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api, cls, fmt, ORDER_TYPE_CN, sgn, type OrderType } from '../api'
import { isOpenOrder, useSim, type PriceMode, type TradeTab } from '../store'
import type { FillRec, Level, OrderRec, Position, SearchHit } from '../types'

/** 交易面板（同花顺「网上股票交易」下单风格，停靠在底部，F12 显示/隐藏） */
/** 各身份独立资金账号（与后端账户 id U.MF / U.PF … 对应） */
const ROLE_ACCT: Record<string, string> = {
  main_force: 'U.MF 个人', public_fund: 'U.PF 公募产品', etf_manager: 'U.ETF ETF产品',
  quant_manager: 'U.QT 量化产品', private_hedge: 'U.HF 私募产品', market_maker: 'U.MM 做市专户',
}

export function TradePanel() {
  const { tradeOpen, tradeTab, setTradeTab, setTradeOpen, workbench, refreshTrading, refreshWorkbench, openWin } = useSim()
  const [qOpen, setQOpen] = useState(true)
  if (!tradeOpen) return null
  const role = workbench?.role
  const T = ({ id, label, k, sub }: { id: TradeTab; label: string; k?: string; sub?: boolean }) => (
    <button className={`tp-node ${sub ? 'sub' : ''} ${tradeTab === id ? 'on' : ''}`} onClick={() => setTradeTab(id)}>
      <span>{label}</span>{k && <span className="tp-k">[{k}]</span>}
    </button>
  )
  return (
    <div className="tp">
      <div className="tp-tb">
        <span className="tp-name">网上股票交易（模拟）</span>
        <span className="tp-acc">资金账号：{role ? ROLE_ACCT[role.id] ?? 'SIM-880001' : 'SIM-880001'}</span>
        {role && <span className="tp-acc">身份账户：{role.short} · {role.tier_info.label}</span>}
        <button className="tp-tbb" onClick={() => openWin('role', 'hall')} title="切换身份账户（各身份独立，切换不清空）">切换账户</button>
        <button className="tp-tbb" onClick={() => openWin('role', 'card')} title="当前身份 × 当前股票适用的规则与用量">规则卡</button>
        <span className="tp-fill" />
        <button className="tp-tbb" onClick={() => { refreshTrading(); refreshWorkbench() }}>刷新</button>
        <button className="tp-tbb" onClick={() => setTradeOpen(false)} title="隐藏交易面板 (F12)">隐藏 ▾</button>
      </div>
      <div className="tp-body">
        <nav className="tp-tree">
          <T id="buy" label="买入" k="F1" />
          <T id="sell" label="卖出" k="F2" />
          <T id="cancel" label="撤单" k="F3" />
          <button className={`tp-node ${['funds', 'orders', 'fills', 'hist', 'other'].includes(tradeTab) ? 'grp-on' : ''}`} onClick={() => { setQOpen(!qOpen); setTradeTab('funds') }}>
            <span>{qOpen ? '▾' : '▸'} 查询</span><span className="tp-k">[F4]</span>
          </button>
          {qOpen && (
            <>
              <T id="funds" label="资金股份" sub />
              <T id="orders" label="当日委托" sub />
              <T id="fills" label="当日成交" sub />
              <T id="hist" label="历史成交" sub />
              <button className="tp-node sub" onClick={() => openWin('portfolio', 'ledger')}>资金流水</button>
              <button className="tp-node sub" onClick={() => openWin('portfolio', 'performance')}>盈亏分析</button>
              <T id="other" label="其他持仓" sub />
            </>
          )}
          <button className="tp-node" onClick={() => openWin('algo')}><span>条件单</span></button>
          <button className="tp-node" onClick={() => openWin('role', 'card')}><span>规则卡</span></button>
          <button className="tp-node" onClick={() => openWin('role', 'hall')}><span>身份账户</span></button>
          <button className="tp-node" onClick={() => openWin('live')}><span>实盘交易</span></button>
          <button className="tp-node" onClick={() => openWin('deriv', 'margin')}><span>融资融券</span></button>
          <button className="tp-node" onClick={() => openWin('deriv', 'fut')}><span>衍生品</span></button>
        </nav>
        <div className="tp-main">
          {(tradeTab === 'buy' || tradeTab === 'sell') && <OrderTab side={tradeTab === 'buy' ? 'BUY' : 'SELL'} />}
          {tradeTab === 'cancel' && <CancelTab />}
          {tradeTab === 'funds' && <FundsTab />}
          {tradeTab === 'orders' && <OrdersTable which="today" />}
          {tradeTab === 'fills' && <FillsTable which="today" />}
          {tradeTab === 'hist' && <FillsTable which="all" />}
          {tradeTab === 'other' && <OtherPositions />}
        </div>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ 买入 / 卖出

/** 下单前预估（后端按可见盘口逐档计算，不冻结资金、不下单） */
interface Preview {
  qty: number; available: number; avg: number | null; slippage: number | null; fees: number
  notional: number; reserve: number; note: string; levels: number; price: number
}
const PM_CN: Record<PriceMode, string> = { opp: '对手价', last: '最新价', own: '本方价' }
const PM_TIP: Record<PriceMode, string> = {
  opp: '买入取卖一、卖出取买一，通常立即成交', last: '最新成交价', own: '买入取买一、卖出取卖一，排队等待成交',
}

function OrderTab({ side }: { side: 'BUY' | 'SELL' }) {
  const {
    sym, quote, account, workbench, draft, confirmOrders, orderPrefs, status,
    setSym, refreshTrading, refreshWorkbench, alert, confirm, toast,
  } = useSim()
  const [code, setCode] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [otype, setOtype] = useState<OrderType>('LIMIT')
  const [price, setPrice] = useState('')
  const [qty, setQty] = useState('')
  const [busy, setBusy] = useState(false)
  const [rtab, setRtab] = useState<'pos' | 'orders' | 'fills'>('pos')
  // 价格跟随盘口：默认按「默认委托价」自动更新，手动改价或点选价位后停止跟随
  const [mode, setMode] = useState<PriceMode>(orderPrefs.priceMode)
  const [follow, setFollow] = useState(true)
  const [pv, setPv] = useState<Preview | null>(null)
  const [pvErr, setPvErr] = useState('')
  const qtyRef = useRef<HTMLInputElement>(null)

  const isBuy = side === 'BUY'
  const q = quote && quote.symbol === sym ? quote : null
  const isUS = q?.currency === 'USD'
  const fx = q?.fx_rate ?? 1
  const lot = q?.lot ?? 100
  const pos = (account?.positions ?? []).find((p) => p.symbol === sym && p.total > 0)

  // 股票切换：委托方式复位，价格重新跟随盘口（须在「外部填单」effect 之前）
  useEffect(() => {
    setHits([])
    setOtype('LIMIT')
    setPrice('')
    setMode(orderPrefs.priceMode)
    setFollow(true)
  }, [sym])
  useEffect(() => { setMode(orderPrefs.priceMode) }, [orderPrefs.priceMode])
  useEffect(() => {
    setCode(q?.code ?? sym.replace(/^(sh|sz|bj|us)/, ''))
  }, [sym, q?.code])

  // 外部填单（点击五档、持仓、右键买卖）：填了价格就不再跟随盘口；数量按「下单后保留数量」处理
  useEffect(() => {
    if (draft.price !== null) { setPrice(draft.price.toFixed(2)); setFollow(false) }
    if (draft.qty !== null) setQty(String(draft.qty))
    else if (!orderPrefs.keepQty) setQty('')
  }, [draft.nonce])

  const ask1 = q?.asks[0]?.price ?? null
  const bid1 = q?.bids[0]?.price ?? null
  const isLimit = otype === 'LIMIT'
  const pickPrice = (m: PriceMode): number | null => {
    if (!q) return null
    if (q.auction?.price) return q.auction.price
    if (m === 'last') return q.price || null
    const opp = isBuy ? ask1 : bid1
    const own = isBuy ? bid1 : ask1
    return (m === 'opp' ? opp ?? own : own ?? opp) ?? (q.price || null)
  }
  useEffect(() => {
    if (!follow || !isLimit) return
    const p = pickPrice(mode)
    if (p) setPrice(p.toFixed(2))
  }, [follow, mode, isLimit, ask1, bid1, q?.price, q?.auction?.price, q?.symbol, side])
  const pxNum = isLimit ? Number(price) || 0 : (isBuy ? ask1 ?? q?.up_limit : bid1 ?? q?.dn_limit) ?? 0
  const avail = account?.available ?? 0
  const step = isUS ? 1 : 100
  const maxBuy = pxNum > 0 ? Math.max(0, Math.floor((avail * 0.9985) / (pxNum * fx) / step) * step) : 0
  const maxSell = pos?.sellable ?? 0
  const maxQ = isBuy ? maxBuy : maxSell
  const nQty = Math.max(0, Math.floor(Number(qty) || 0))
  const est = pxNum * nQty

  // 下单前预估：可立即成交数量、均价、滑点、费用；不能下单时给出原因
  useEffect(() => {
    if (!q || nQty <= 0 || (isLimit && !(Number(price) > 0))) { setPv(null); setPvErr(''); return }
    let live = true
    const t = window.setTimeout(() => {
      api.x<Preview>('order_preview', { symbol: sym, side, type: otype, price: isLimit ? price : '', qty: nQty })
        .then((r) => { if (live) { setPv(r); setPvErr('') } })
        .catch((e) => { if (live) { setPv(null); setPvErr(e?.message ?? String(e)) } })
    }, 250)
    return () => { live = false; window.clearTimeout(t) }
  }, [sym, side, otype, price, nQty, ask1, bid1, q?.auction?.price, account?.available])

  let pvText = '--'
  let pvTitle = '输入价格和数量后显示'
  if (pvErr) { pvText = pvErr; pvTitle = pvErr }
  else if (pv) {
    const slip = pv.slippage === null ? '' : ` 滑${(pv.slippage / 100).toFixed(2)}%`
    const fee = pv.fees >= 100 ? pv.fees.toFixed(0) : pv.fees.toFixed(pv.fees >= 10 ? 1 : 2)
    pvText = pv.available > 0
      ? `${fmt.int(pv.available)}股 均${pv.avg?.toFixed(2) ?? '--'}${slip} 费${fee}${pv.available < pv.qty ? ' 余挂单' : ''}`
      : (pv.note || '暂无对手盘，挂单排队')
    pvTitle = [
      `立即可成交 ${fmt.int(pv.available)} / ${fmt.int(pv.qty)} 股`,
      pv.avg ? `成交均价 ${pv.avg}` : '',
      pv.slippage !== null ? `相对对手价滑点 ${(pv.slippage / 100).toFixed(3)}%` : '',
      `费用（佣金、印花税、过户费）${pv.fees.toFixed(2)} 元`,
      pv.note,
    ].filter(Boolean).join('\n')
  }

  const frac = (f: number) => {
    if (maxQ <= 0) { setQty('0'); return }
    let v = isUS ? Math.floor(maxQ * f) : Math.floor((maxQ * f) / 100) * 100
    if (!isBuy && f === 1) v = maxSell
    if (isBuy && q?.board === 'STAR' && v > 0 && v < 200) v = Math.min(maxQ, 200)
    setQty(String(Math.max(0, v)))
  }

  const lookup = (v: string) => {
    setCode(v)
    const k = v.trim()
    if (!k) { setHits([]); return }
    api.search(k, 8).then((r) => {
      setHits(r)
      if (/^\d{6}$/.test(k)) {
        const exact = r.find((h) => h.code === k)
        if (exact) { setSym(exact.symbol); setHits([]); qtyRef.current?.focus() }
      }
    }).catch(() => setHits([]))
  }

  // 合规/监管提示（下单前）
  let warn: string | null = null
  if (workbench && q && nQty > 0) {
    const eq = Math.max(1, workbench.derivatives.net_equity)
    const estCny = est * fx
    if (workbench.role.id === 'public_fund') {
      const floor = workbench.role.public_fund_style === 'mixed' ? 60 : 80
      if (!isBuy && workbench.compliance.stock_pct - (estCny / eq) * 100 < floor) warn = `公募合规：卖出后股票仓位将低于 ${floor}% 底线，可在「衍生品」中用期指对冲。`
      else if (isBuy && (((pos?.value ?? 0) + estCny) / eq) * 100 > 10) warn = '双十限制：买入后单票占基金净值将超过 10%。'
    }
    if (q.surveillance && q.surveillance.level >= 2 && isBuy) warn = `监管警示：${q.name} 处于${q.surveillance.cn}状态，可能收到关注函或被停牌核查。`
  }

  const submit = async (pxOverride?: number) => {
    const ot: OrderType = pxOverride !== undefined ? 'LIMIT' : otype
    const lim = ot === 'LIMIT'
    const px = pxOverride ?? Number(price)
    if (!q) { await alert('请先输入证券代码。', { icon: 'warn' }); return }
    if (lim && !(px > 0)) { await alert('请输入有效的委托价格。', { icon: 'warn' }); return }
    if (nQty <= 0) { await alert(`请输入${isBuy ? '买入' : '卖出'}数量。`, { icon: 'warn' }); return }
    if (confirmOrders) {
      const ok = await confirm(
        <table className="cf-tbl num">
          <tbody>
            <tr><td>操作类别：</td><td className={isBuy ? 'up' : 'blue'}><b>{isBuy ? '买入' : '卖出'}</b></td></tr>
            <tr><td>证券代码：</td><td>{q.code}</td></tr>
            <tr><td>证券名称：</td><td>{q.name}</td></tr>
            <tr><td>委托方式：</td><td>{ORDER_TYPE_CN[ot]}</td></tr>
            <tr><td>委托价格：</td><td>{lim ? px.toFixed(2) : '市价'}</td></tr>
            <tr><td>委托数量：</td><td>{nQty} 股</td></tr>
            <tr><td>预估金额：</td><td>{isUS ? '$' : '¥'}{fmt.cash(lim ? px * nQty : est)}</td></tr>
          </tbody>
          <tfoot><tr><td colSpan={2} className="cf-q">您是否确认以上{isBuy ? '买入' : '卖出'}委托？</td></tr></tfoot>
        </table>,
        { title: `${isBuy ? '买入' : '卖出'}委托确认` },
      )
      if (!ok) return
    }
    setBusy(true)
    try {
      const r = await api.order({ symbol: sym, side, type: ot, price: lim ? px : null, qty: nQty })
      const o = r.order
      const rest = o && typeof o.filled === 'number' && o.filled < nQty && (o.status === '已报' || o.status === '部成' || o.status === '暂存')
        ? (o.filled > 0 ? `，已成交 ${o.filled} 股，余量挂单` : '，未立即成交，挂单排队') : ''
      toast(isBuy ? 'buy' : 'sell', '委托已提交', `${o?.name ?? q.name} ${isBuy ? '买入' : '卖出'} ${nQty} 股${o?.oid ? `，合同编号 ${o.oid}` : ''}${rest}${o?.msg ? `（${o.msg}）` : ''}`)
      if (!orderPrefs.keepQty) setQty('')
      refreshTrading()
      refreshWorkbench()
      if (o?.status === '暂存' && status?.phase === 'PRE_OPEN') setRtab('orders')
    } catch (e: any) {
      await alert(<><div>{isBuy ? '买入' : '卖出'}委托失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { title: '提示', icon: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const blocked = q?.suspended
  return (
    <div className="ot">
      <form
        className={`ot-form ${isBuy ? 'buy' : 'sell'}`}
        onSubmit={(e) => { e.preventDefault(); if (!busy) void submit() }}
        autoComplete="off"
      >
        <div className="ot-title">{isBuy ? '买入股票' : '卖出股票'}</div>
        <label className="ot-row">
          <span className="ot-k">证券代码</span>
          <span className="ot-codebox">
            <input
              className="ot-in num"
              value={code}
              onChange={(e) => lookup(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && hits.length) { e.preventDefault(); setSym(hits[0].symbol); setHits([]); qtyRef.current?.focus() }
                if (e.key === 'Escape') setHits([])
              }}
              onBlur={() => window.setTimeout(() => setHits([]), 150)}
              spellCheck={false}
              aria-label="证券代码"
            />
            {hits.length > 0 && (
              <div className="ot-hits">
                {hits.map((h) => (
                  <div key={h.symbol} className="ks-row" onMouseDown={(e) => { e.preventDefault(); setSym(h.symbol); setHits([]); qtyRef.current?.focus() }}>
                    <span className="ks-code num">{h.code}</span><span className="ks-name">{h.name}</span><span className="ks-mk">{h.board_cn}</span>
                  </div>
                ))}
              </div>
            )}
          </span>
        </label>
        <div className="ot-row"><span className="ot-k">证券名称</span><span className="ot-v">{q?.name ?? '--'}{q?.t0 && <em className="ot-note">T+0 · 1股起</em>}</span></div>
        <label className="ot-row">
          <span className="ot-k">报价方式</span>
          <select className="ot-in" value={otype} onChange={(e) => setOtype(e.target.value as OrderType)} aria-label="报价方式">
            {(q?.order_types ?? ['LIMIT']).map((t) => <option key={t} value={t}>{ORDER_TYPE_CN[t] ?? t}</option>)}
          </select>
        </label>
        <label className="ot-row">
          <span className="ot-k">{isBuy ? '买入价格' : '卖出价格'}</span>
          <span className="ot-spin">
            <input
              className="ot-in num"
              value={isLimit ? price : '市价'}
              disabled={!isLimit}
              onChange={(e) => { setPrice(e.target.value.replace(/[^\d.]/g, '')); setFollow(false) }}
              inputMode="decimal"
              aria-label="委托价格"
            />
            <span className="ot-arr">
              <button type="button" tabIndex={-1} disabled={!isLimit} onClick={() => { setPrice(((Number(price) || q?.price || 0) + 0.01).toFixed(2)); setFollow(false) }}>▲</button>
              <button type="button" tabIndex={-1} disabled={!isLimit} onClick={() => { setPrice(Math.max(0.01, (Number(price) || q?.price || 0) - 0.01).toFixed(2)); setFollow(false) }}>▼</button>
            </span>
          </span>
        </label>
        <div className="ot-row ot-lim">
          <span className="ot-k" />
          <span className="ot-v ot-pm">
            {(['opp', 'last', 'own'] as PriceMode[]).map((m) => (
              <button type="button" key={m} tabIndex={-1} disabled={!isLimit} title={PM_TIP[m]}
                className={`ot-link ${follow && isLimit && mode === m ? 'on' : ''}`}
                onClick={() => { setMode(m); setFollow(true) }}>{PM_CN[m]}</button>
            ))}
            <span className={`ot-follow ${follow && isLimit ? 'on' : ''}`}
              title={follow ? '价格随盘口自动更新；手动改价或点选价位后停止跟随' : '已手动定价；点左侧任一价格恢复跟随盘口'}>
              {follow && isLimit ? '跟价' : '手动'}
            </span>
          </span>
        </div>
        <div className="ot-row">
          <span className="ot-k">{isBuy ? '可买(股)' : '可卖(股)'}</span>
          <span className="ot-v num">
            <button type="button" className="ot-link strong" onClick={() => frac(1)} title="点击填入全部">{fmt.int(maxQ)}</button>
            {!isBuy && pos && pos.locked > 0 && <em className="ot-note">今日买入 {fmt.int(pos.locked)} 股 T+1 次日可卖</em>}
          </span>
        </div>
        <label className="ot-row">
          <span className="ot-k">{isBuy ? '买入数量' : '卖出数量'}</span>
          <span className="ot-spin">
            <input
              ref={qtyRef}
              className="ot-in num"
              value={qty}
              onChange={(e) => setQty(e.target.value.replace(/[^\d]/g, ''))}
              inputMode="numeric"
              placeholder={isUS ? '1股起' : q?.board === 'STAR' ? '200股起' : '100股整数倍'}
              aria-label="委托数量"
            />
            <span className="ot-arr">
              <button type="button" tabIndex={-1} onClick={() => setQty(String(nQty + (nQty === 0 ? lot : step)))}>▲</button>
              <button type="button" tabIndex={-1} onClick={() => setQty(String(Math.max(0, nQty - step)))}>▼</button>
            </span>
          </span>
        </label>
        <div className="ot-row">
          <span className="ot-k" />
          <span className="ot-v ot-fr">
            {([['全部', 1], ['1/2', 0.5], ['1/3', 1 / 3], ['1/4', 0.25]] as [string, number][]).map(([l, f]) => (
              <button type="button" key={l} className="ot-link" onClick={() => frac(f)}>{l}</button>
            ))}
          </span>
        </div>
        <div className="ot-row"><span className="ot-k">预估金额</span><span className="ot-v num">{isUS ? '$' : '¥'}{fmt.cash(est)}{isUS && est > 0 ? `（≈¥${fmt.cash(est * fx)}）` : ''}</span></div>
        <div className="ot-row ot-lim">
          <span className="ot-k">预计成交</span>
          <span className={`ot-v num ot-pv ${pvErr ? 'err' : ''}`} title={pvTitle}>{pvText}</span>
        </div>
        {warn && <div className="ot-warn">{warn}</div>}
        <div className="ot-btns">
          <button type="submit" className={`ot-go ${isBuy ? 'buy' : 'sell'}`} disabled={busy || !!blocked}>
            {blocked ? '停牌' : isBuy ? '买入' : '卖出'}
          </button>
          <button type="button" className="btn" onClick={() => { setQty(''); setMode(orderPrefs.priceMode); setFollow(true) }}>重填</button>
        </div>
      </form>
      <MiniBook
        onPick={(p) => { setOtype('LIMIT'); setPrice(p.toFixed(2)); setFollow(false) }}
        onQuick={orderPrefs.dblClick ? (p) => { setOtype('LIMIT'); setPrice(p.toFixed(2)); setFollow(false); if (!busy) void submit(p) } : undefined}
      />
      <div className="ot-right">
        <AssetLine />
        <div className="ot-rtabs">
          {([['pos', '持仓'], ['orders', '当日委托'], ['fills', '当日成交']] as [typeof rtab, string][]).map(([k, l]) => (
            <button key={k} className={`ot-rtab ${rtab === k ? 'on' : ''}`} onClick={() => setRtab(k)}>{l}</button>
          ))}
        </div>
        <div className="ot-rbody">
          {rtab === 'pos' && <PositionsTable compact />}
          {rtab === 'orders' && <OrdersTable which="today" compact />}
          {rtab === 'fills' && <FillsTable which="today" compact />}
        </div>
      </div>
    </div>
  )
}

/** 下单旁的五档行情 */
function MiniBook({ onPick, onQuick }: { onPick: (p: number) => void; onQuick?: (p: number) => void }) {
  const { quote, sym } = useSim()
  const q = quote && quote.symbol === sym ? quote : null
  const pc = q?.prev_close
  const sells: (Level | null)[] = [4, 3, 2, 1, 0].map((i) => q?.asks[i] ?? null)
  const buys: (Level | null)[] = [0, 1, 2, 3, 4].map((i) => q?.bids[i] ?? null)
  const row = (lbl: string, lv: Level | null, key: string) => (
    <tr key={key} className={lv ? 'click' : ''} onClick={() => lv && onPick(lv.price)}
      onDoubleClick={() => lv && onQuick?.(lv.price)} title={lv ? (onQuick ? '单击填价，双击按此价直接下单' : '单击填入价格') : undefined}>
      <td className="bk-l">{lbl}</td>
      <td className={`bk-p ${lv ? cls(lv.price, pc) : ''}`}>{lv ? lv.price.toFixed(2) : '--'}</td>
      <td className="bk-v">{lv ? lv.vol : ''}</td>
    </tr>
  )
  return (
    <div className="mbk num">
      <table>
        <tbody>
          {sells.map((lv, i) => row(`卖${5 - i}`, lv, `s${i}`))}
          <tr className="mbk-last" onClick={() => q && onPick(q.price)}>
            <td className="bk-l">最新</td>
            <td className={`bk-p ${cls(q?.price, pc)}`}>{fmt.p(q?.price)}</td>
            <td className={`bk-v ${sgn(q?.pct)}`}>{q ? fmt.pct(q.pct) : ''}</td>
          </tr>
          {buys.map((lv, i) => row(`买${i + 1}`, lv, `b${i}`))}
        </tbody>
      </table>
      {q && q.board !== 'US' ? (
        <div className="mbk-lim">
          <button type="button" className="ot-link down" onClick={() => onPick(q.dn_limit)} title="填入跌停价">跌停 {fmt.p(q.dn_limit)}</button>
          <button type="button" className="ot-link up" onClick={() => onPick(q.up_limit)} title="填入涨停价">涨停 {fmt.p(q.up_limit)}</button>
        </div>
      ) : q ? <div className="mbk-note">美股无涨跌停（LULD 波动保护）</div> : null}
      {q?.auction && <div className="mbk-note">集合竞价 匹配价 {fmt.p(q.auction.price)}</div>}
    </div>
  )
}

function AssetLine() {
  const { account } = useSim()
  const a = account
  const fl = (a?.positions ?? []).reduce((s, p) => s + p.pnl, 0)
  const items: [string, ReactNode][] = [
    ['资金余额', fmt.cash(a?.cash)],
    ['可用金额', fmt.cash(a?.available)],
    ['冻结金额', fmt.cash(a?.frozen)],
    ['股票市值', fmt.cash(a?.market_value)],
    ['净资产', fmt.cash(a?.equity)],
    ['浮动盈亏', <span className={sgn(fl)}>{fmt.cash(fl)}</span>],
  ]
  return (
    <div className="al num">
      {items.map(([k, v]) => <span key={k} className="al-i"><span className="al-k">{k}</span><b>{v}</b></span>)}
    </div>
  )
}

// ------------------------------------------------------------------ 表格

function PositionsTable({ compact }: { compact?: boolean }) {
  const { account, rowMap, setSym, openTrade, tradeTab, fillPrice } = useSim()
  const list = (account?.positions ?? []).filter((p) => p.total > 0)
  const pick = (p: Position) => {
    setSym(p.symbol)
    if (tradeTab === 'sell') {
      const bid = rowMap.get(p.symbol)?.bid1
      if (bid) fillPrice(bid, 'SELL')
    }
  }
  return (
    <div className="dt-wrap">
      <table className="dt num">
        <thead>
          <tr>
            <th className="l">证券代码</th><th className="l">证券名称</th><th>股票余额</th><th>可用余额</th><th>冻结数量</th>
            <th>成本价</th><th>市价</th><th>浮动盈亏</th><th>盈亏比例(%)</th><th>市值</th>{!compact && <th>当日盈亏</th>}
          </tr>
        </thead>
        <tbody>
          {list.map((p) => (
            <tr key={p.symbol} onClick={() => pick(p)} onDoubleClick={() => openTrade('sell', { symbol: p.symbol, qty: p.sellable || null })} title="单击选中，双击卖出">
              <td className="l">{p.symbol.replace(/^(sh|sz|bj|us)/, '')}</td>
              <td className="l">{p.name}</td>
              <td>{fmt.int(p.total)}</td>
              <td className={p.sellable < p.total ? 'hl' : ''} title={p.locked > 0 ? `今日买入 ${p.locked} 股，T+1 次日可卖` : undefined}>{fmt.int(p.sellable)}</td>
              <td>{fmt.int(p.frozen)}</td>
              <td>{fmt.p(p.cost, 3)}</td>
              <td>{fmt.p(p.price)}</td>
              <td className={sgn(p.pnl)}>{fmt.cash(p.pnl)}</td>
              <td className={sgn(p.pnl_pct)}>{p.pnl_pct.toFixed(2)}</td>
              <td>{fmt.cash(p.value)}</td>
              {!compact && <td className={sgn(p.today_pnl)}>{fmt.cash(p.today_pnl)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {list.length === 0 && <div className="dt-empty">没有持仓</div>}
    </div>
  )
}

function useCancel() {
  const { confirm, alert, toast, refreshTrading } = useSim()
  return async (o: OrderRec, ask = true) => {
    if (ask) {
      const ok = await confirm(
        <div className="num">您确定要撤销以下委托吗？<br />合同编号 {o.oid}　{o.name}　{o.side}　{o.price ? fmt.p(o.price) : '市价'} × {o.qty}</div>,
        { title: '撤单确认' },
      )
      if (!ok) return false
    }
    try {
      await api.cancel(o.oid)
      toast('info', '撤单成功', `${o.name} ${o.side} ${o.qty} 股（合同编号 ${o.oid}）`)
      refreshTrading()
      return true
    } catch (e: any) {
      await alert(`撤单失败：${e?.message ?? e}`, { icon: 'error' })
      return false
    }
  }
}

function OrdersTable({ which, compact }: { which: 'today'; compact?: boolean }) {
  const { orders } = useSim()
  const cancel = useCancel()
  void which
  return (
    <div className="dt-wrap">
      <table className="dt num">
        <thead>
          <tr>
            <th className="l">委托时间</th><th className="l">证券代码</th><th className="l">证券名称</th><th className="l">操作</th>
            <th>委托价格</th><th>委托数量</th><th>成交数量</th><th>成交均价</th><th className="l">状态</th><th>合同编号</th>
            {!compact && <th className="l">委托方式</th>}{!compact && <th className="l">备注</th>}
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
            <tr key={o.oid} className={isOpenOrder(o) ? 'open' : ''} onDoubleClick={() => { if (isOpenOrder(o)) void cancel(o) }} title={isOpenOrder(o) ? '双击撤单' : o.msg || undefined}>
              <td className="l">{o.time}</td>
              <td className="l">{o.symbol.replace(/^(sh|sz|bj|us)/, '')}</td>
              <td className="l">{o.name}</td>
              <td className={`l ${o.side === '买入' ? 'up' : 'blue'}`}>{o.side}</td>
              <td>{o.price ? fmt.p(o.price) : '市价'}</td>
              <td>{fmt.int(o.qty)}</td>
              <td>{fmt.int(o.filled)}</td>
              <td>{o.avg_price ? fmt.p(o.avg_price, 3) : '0.000'}</td>
              <td className={`l st-${o.status}`}>{o.status}</td>
              <td>{o.oid}</td>
              {!compact && <td className="l">{o.otype_cn}</td>}
              {!compact && <td className="l dt-msg">{o.queue_ahead !== null && isOpenOrder(o) ? `前方排队 ${fmt.int(o.queue_ahead)}${o.msg ? '；' : ''}` : ''}{o.msg}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {orders.length === 0 && <div className="dt-empty">今日没有委托</div>}
    </div>
  )
}

function FillsTable({ which, compact }: { which: 'today' | 'all'; compact?: boolean }) {
  const { fills, status } = useSim()
  const list: FillRec[] = which === 'today' ? fills.filter((f) => f.date === status?.date) : fills
  return (
    <div className="dt-wrap">
      <table className="dt num">
        <thead>
          <tr>
            {which === 'all' && <th className="l">成交日期</th>}
            <th className="l">成交时间</th><th className="l">证券代码</th><th className="l">证券名称</th><th className="l">操作</th>
            <th>成交价格</th><th>成交数量</th><th>成交金额</th>{!compact && <th>手续费</th>}<th>合同编号</th>
          </tr>
        </thead>
        <tbody>
          {list.map((f, i) => (
            <tr key={`${f.oid}-${f.date}-${f.time}-${i}`}>
              {which === 'all' && <td className="l">{f.date}</td>}
              <td className="l">{f.time}</td>
              <td className="l">{f.symbol.replace(/^(sh|sz|bj|us)/, '')}</td>
              <td className="l">{f.name}</td>
              <td className={`l ${f.side === '买入' ? 'up' : 'blue'}`}>{f.side}</td>
              <td>{fmt.p(f.price)}</td>
              <td>{fmt.int(f.qty)}</td>
              <td>{fmt.cash(f.amount)}</td>
              {!compact && <td>{fmt.cash(f.fee)}</td>}
              <td>{f.oid}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {list.length === 0 && <div className="dt-empty">{which === 'today' ? '今日没有成交' : '没有成交记录'}</div>}
    </div>
  )
}

// ------------------------------------------------------------------ 撤单

function CancelTab() {
  const { orders, toast, refreshTrading, confirm } = useSim()
  const cancel = useCancel()
  const open = useMemo(() => orders.filter(isOpenOrder), [orders])
  const [checked, setChecked] = useState<Set<number>>(new Set())
  useEffect(() => { setChecked((s) => new Set([...s].filter((id) => open.some((o) => o.oid === id)))) }, [open])
  const toggle = (id: number) => setChecked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const batch = async (list: OrderRec[], label: string) => {
    if (!list.length) { toast('info', '没有可撤的委托'); return }
    if (!(await confirm(`确定${label}吗？共 ${list.length} 笔委托。`, { title: '撤单确认' }))) return
    let n = 0
    for (const o of list) {
      try { await api.cancel(o.oid); n += 1 } catch { /* 已成交或不可撤 */ }
    }
    toast('info', `已撤单 ${n} 笔`)
    refreshTrading()
  }
  return (
    <div className="cx">
      <div className="cx-bar">
        <button className="btn" onClick={() => setChecked(new Set(open.map((o) => o.oid)))}>全选</button>
        <button className="btn" onClick={() => setChecked(new Set())}>全不选</button>
        <button className="btn btn-def" onClick={() => batch(open.filter((o) => checked.has(o.oid)), '撤销选中委托')}>撤单</button>
        <button className="btn" onClick={() => batch(open, '全部撤单')}>全撤(Z)</button>
        <button className="btn" onClick={() => batch(open.filter((o) => o.side === '买入'), '撤销全部买单')}>撤买(X)</button>
        <button className="btn" onClick={() => batch(open.filter((o) => o.side === '卖出'), '撤销全部卖单')}>撤卖(C)</button>
        <button className="btn" onClick={refreshTrading}>刷新</button>
        <span className="cx-hint">双击某条委托即可撤单　共 {open.length} 笔可撤</span>
      </div>
      <div className="dt-wrap">
        <table className="dt num">
          <thead>
            <tr>
              <th className="c" style={{ width: 28 }} />
              <th className="l">委托时间</th><th className="l">证券代码</th><th className="l">证券名称</th><th className="l">操作</th>
              <th>委托价格</th><th>委托数量</th><th>成交数量</th><th>撤单数量</th><th className="l">状态</th><th>合同编号</th><th className="l">委托方式</th><th className="l">排队</th>
            </tr>
          </thead>
          <tbody>
            {open.map((o) => (
              <tr key={o.oid} className={checked.has(o.oid) ? 'sel' : ''} onClick={() => toggle(o.oid)} onDoubleClick={() => void cancel(o)} title="双击撤单">
                <td className="c"><input type="checkbox" checked={checked.has(o.oid)} onChange={() => toggle(o.oid)} onClick={(e) => e.stopPropagation()} /></td>
                <td className="l">{o.time}</td>
                <td className="l">{o.symbol.replace(/^(sh|sz|bj|us)/, '')}</td>
                <td className="l">{o.name}</td>
                <td className={`l ${o.side === '买入' ? 'up' : 'blue'}`}>{o.side}</td>
                <td>{o.price ? fmt.p(o.price) : '市价'}</td>
                <td>{fmt.int(o.qty)}</td>
                <td>{fmt.int(o.filled)}</td>
                <td>0</td>
                <td className="l">{o.status}</td>
                <td>{o.oid}</td>
                <td className="l">{o.otype_cn}</td>
                <td className="l">{o.queue_ahead !== null ? `前方 ${fmt.int(o.queue_ahead)}` : '--'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {open.length === 0 && <div className="dt-empty">当前没有可撤销的委托</div>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ 查询

function FundsTab() {
  const { account } = useSim()
  const a = account
  const pos = (a?.positions ?? []).filter((p) => p.total > 0)
  const fl = pos.reduce((s, p) => s + p.pnl, 0)
  const today = a?.today_pnl ?? 0
  const items: [string, ReactNode][] = [
    ['资金余额', fmt.cash(a?.cash)], ['可用金额', fmt.cash(a?.available)], ['冻结金额', fmt.cash(a?.frozen)],
    ['股票市值', fmt.cash(a?.market_value)], ['净资产', fmt.cash(a?.equity)], ['期初净资产', fmt.cash(a?.initial)],
    ['浮动盈亏', <span className={sgn(fl)}>{fmt.cash(fl)}</span>], ['当日盈亏', <span className={sgn(today)}>{fmt.cash(today)}</span>],
    ['总盈亏', <span className={sgn(a?.total_pnl)}>{fmt.cash(a?.total_pnl)}</span>], ['累计费用', fmt.cash(a?.fees)],
  ]
  return (
    <div className="fd">
      <div className="fd-sum num">
        {items.map(([k, v]) => <div key={k} className="fd-i"><span className="al-k">{k}</span><b>{v}</b></div>)}
      </div>
      <PositionsTable />
    </div>
  )
}

function OtherPositions() {
  const { workbench, openWin } = useSim()
  const d = workbench?.derivatives
  if (!d) return <div className="dt-empty">加载中…</div>
  const fut = d.futures.filter((f) => f.qty !== 0)
  return (
    <div className="fd">
      <div className="fd-sum num">
        <div className="fd-i"><span className="al-k">逆回购</span><b>{fmt.cash(d.repo_balance)}</b></div>
        <div className="fd-i"><span className="al-k">债券</span><b>{fmt.cash(d.bond_balance)}</b></div>
        <div className="fd-i"><span className="al-k">可转债</span><b>{fmt.cash(d.cb_balance)}</b></div>
        <div className="fd-i"><span className="al-k">融资负债</span><b>{fmt.cash(d.margin_loan)}</b></div>
        <div className="fd-i"><span className="al-k">维持担保比例</span><b>{d.maintenance_ratio ? `${d.maintenance_ratio}%` : '--'}</b></div>
        <div className="fd-i"><span className="al-k">组合净值</span><b>{fmt.cash(d.net_equity)}</b></div>
        <div className="fd-i"><button className="btn" onClick={() => openWin('deriv', 'fut')}>打开衍生品窗口</button></div>
      </div>
      <div className="dt-wrap">
        <table className="dt num">
          <thead><tr><th className="l">品种</th><th className="l">合约/证券</th><th>持仓</th><th>开仓均价</th><th>现价</th><th>浮动盈亏</th><th className="l">说明</th></tr></thead>
          <tbody>
            {fut.map((f) => (
              <tr key={f.code}>
                <td className="l">股指期货</td><td className="l">{f.code} {f.name}</td>
                <td className={f.qty > 0 ? 'up' : 'down'}>{f.qty > 0 ? `多 ${f.qty}` : `空 ${-f.qty}`} 手</td>
                <td>{fmt.p(f.avg_price)}</td><td>{fmt.p(f.price)}</td>
                <td className={sgn(f.unrealized_pnl)}>{fmt.cash(f.unrealized_pnl)}</td>
                <td className="l">名义 {fmt.big(f.notional)} · 保证金率 {(f.margin_rate * 100).toFixed(0)}%</td>
              </tr>
            ))}
            {d.shorts.map((s) => (
              <tr key={`s-${s.symbol}`}>
                <td className="l">融券卖空</td><td className="l">{s.name}</td><td className="down">{fmt.int(s.qty)} 股</td>
                <td>{fmt.p(s.avg_price)}</td><td>{fmt.p(s.cur_price)}</td>
                <td className={sgn(s.pnl)}>{fmt.cash(s.pnl)}</td><td className="l">保证金 {fmt.big(s.margin)}</td>
              </tr>
            ))}
            {d.options.map((o) => (
              <tr key={`o-${o.oid}`}>
                <td className="l">期权</td><td className="l">{o.underlying} {o.kind === 'CALL' ? '认购' : '认沽'} @{o.strike}</td>
                <td className={o.qty > 0 ? 'up' : 'down'}>{o.qty} 张</td><td>{fmt.p(o.entry_px, 3)}</td><td>{fmt.p(o.cur_px, 3)}</td>
                <td className={sgn(o.pnl)}>{fmt.cash(o.pnl)}</td><td className="l">Delta {o.delta} · 剩 {o.rem_days} 日</td>
              </tr>
            ))}
          </tbody>
        </table>
        {fut.length + d.shorts.length + d.options.length === 0 && <div className="dt-empty">没有期货、融券或期权持仓</div>}
      </div>
    </div>
  )
}
