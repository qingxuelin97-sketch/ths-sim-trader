import { useMemo, useState } from 'react'
import { api, boardTag, fmt, sgn } from '../api'
import { IconCheck, IconLock } from '../components/NavIcons'
import { isOpenOrder, useSim, type PortfolioSub } from '../store'

export function PortfolioView() {
  const {
    account, workbench, rowMap, orders, fills, portfolioSub, setPortfolioSub,
    setNav, setProSub, setRoleHallOpen, openTradeFor, refreshTrading, toast,
  } = useSim()
  const [posFilter, setPosFilter] = useState<'all' | 'sellable' | 'locked'>('all')

  const positions = useMemo(
    () => (account?.positions || []).filter((p) => p.total > 0),
    [account],
  )

  const filteredPositions = useMemo(() => {
    if (posFilter === 'sellable') return positions.filter((p) => p.sellable > 0 && !rowMap.get(p.symbol)?.suspended)
    if (posFilter === 'locked') return positions.filter((p) => p.locked > 0 || p.sellable === 0)
    return positions
  }, [positions, posFilter, rowMap])

  const openOrders = useMemo(() => orders.filter(isOpenOrder), [orders])

  const d = workbench?.derivatives
  const netEq = d?.net_equity ?? account?.equity ?? 0
  const initEq = account?.initial ?? netEq
  const totalPnl = netEq - initEq
  const totalPnlPct = initEq > 0 ? (totalPnl / initEq) * 100 : 0
  const todayPnl = positions.reduce((s, p) => s + p.today_pnl, 0)
  const stockMv = account?.market_value ?? 0
  const cashAvail = account?.available ?? 0
  const fixedInc = (d?.repo_balance ?? 0) + (d?.bond_balance ?? 0) + (d?.cb_balance ?? 0)
  const denom = Math.max(1, stockMv + Math.max(0, cashAvail) + fixedInc)
  const stockW = (stockMv / denom) * 100
  const cashW = (Math.max(0, cashAvail) / denom) * 100
  const fiW = (fixedInc / denom) * 100

  const nonSpotCount = (d?.futures.filter((x) => x.qty !== 0).length ?? 0)
    + (d?.options.length ?? 0)
    + (d?.shorts.length ?? 0)
    + (fixedInc > 0 ? 1 : 0)

  const SUBS: { id: PortfolioSub; label: string; count?: number }[] = [
    { id: 'holdings', label: '股票持仓', count: positions.length },
    { id: 'orders', label: '委托与撤单', count: openOrders.length },
    { id: 'fills', label: '历史成交', count: fills.length },
    { id: 'nonspot', label: '衍生品与固收', count: nonSpotCount },
  ]

  return (
    <div className="page-wrap">
      {/* Page Title + Clean Sub-Category Switcher */}
      <div className="page-top">
        <div>
          <h1 className="page-title">资产与持仓</h1>
          <p className="page-sub">一眼看清总资产、每只持仓股的盈亏，以及哪些股票现在可卖、哪些因 T+1 锁定明日可卖</p>
        </div>
        <div className="subnav">
          {SUBS.map((s) => (
            <button key={s.id} className={`subtab ${portfolioSub === s.id ? 'on' : ''}`} onClick={() => setPortfolioSub(s.id)}>
              {s.label}
              {s.count !== undefined && s.count > 0 && <span className="cnt num">{s.count}</span>}
            </button>
          ))}
        </div>
      </div>

      {/* Hero Asset Summary Card */}
      <div className="hero-asset">
        <div className="hero-top">
          <div>
            <span className="hero-lbl">账户总净资产 (CNY 统一结算)</span>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 14, flexWrap: 'wrap' }}>
              <span className="hero-big num">¥{fmt.cash(netEq)}</span>
              <span className={`num ${sgn(totalPnl)}`} style={{ fontSize: 16, fontWeight: 700 }}>
                {fmt.money(totalPnl)} ({fmt.pct(totalPnlPct)})
              </span>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn primary" onClick={() => setNav('markets')}>去行情选股</button>
            <button className="btn" onClick={() => setRoleHallOpen(true)}>切换身份 / 资金规模</button>
          </div>
        </div>

        <div className="hero-kpis">
          <div className="hkpi">
            <span className="k">可用现金 (可买入)</span>
            <span className="v num">¥{fmt.big(cashAvail)}</span>
          </div>
          <div className="hkpi">
            <span className="k">股票持仓市值</span>
            <span className="v num">¥{fmt.big(stockMv)}</span>
          </div>
          <div className="hkpi">
            <span className="k">持仓今日盈亏</span>
            <span className={`v num ${sgn(todayPnl)}`}>{fmt.money(todayPnl)}</span>
          </div>
          <div className="hkpi">
            <span className="k">固收 / 降波仓位</span>
            <span className="v num">¥{fmt.big(fixedInc)}</span>
          </div>
          <div className="hkpi">
            <span className="k">冻结资金 / 保证金</span>
            <span className="v num">¥{fmt.big(account?.frozen ?? 0)}</span>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div className="alloc-bar">
            <div className="alloc-seg" style={{ width: `${stockW}%`, background: '#3b82f6' }} />
            <div className="alloc-seg" style={{ width: `${fiW}%`, background: '#10b981' }} />
            <div className="alloc-seg" style={{ width: `${cashW}%`, background: 'var(--border-strong)' }} />
          </div>
          <div className="alloc-legend num">
            <span><i className="alloc-dot" style={{ background: '#3b82f6' }} />股票持仓 {stockW.toFixed(1)}%</span>
            <span><i className="alloc-dot" style={{ background: '#10b981' }} />逆回购/债券/转债 {fiW.toFixed(1)}%</span>
            <span><i className="alloc-dot" style={{ background: 'var(--border-strong)' }} />可用现金 {cashW.toFixed(1)}%</span>
          </div>
        </div>
      </div>

      {/* ================= SUB 1: HOLDINGS (股票持仓) ================= */}
      {portfolioSub === 'holdings' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="card-hdr" style={{ padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
            <div>
              <div className="card-title">我的股票持仓 ({positions.length} 只)</div>
              <div className="card-desc">A股/北证遵循 T+1（今日买入明日可卖），美股支持 T+0（当日随时可卖）</div>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              {([
                ['all', `全部 (${positions.length})`],
                ['sellable', `当前可卖 (${positions.filter((p) => p.sellable > 0 && !rowMap.get(p.symbol)?.suspended).length})`],
                ['locked', `T+1 锁定 (${positions.filter((p) => p.locked > 0).length})`],
              ] as const).map(([k, lbl]) => (
                <button key={k} className={`btn-sm ${posFilter === k ? 'primary' : ''}`} onClick={() => setPosFilter(k)}>
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          {filteredPositions.length > 0 ? (
            <div className="tbl-wrap">
              <table className="data-tbl">
                <thead>
                  <tr>
                    <th>股票名称 / 代码</th>
                    <th>可卖状态 (能不能卖一眼看懂)</th>
                    <th className="r">总持仓 / 成本价</th>
                    <th className="r">现价 / 持仓市值</th>
                    <th className="r">累计浮动盈亏</th>
                    <th className="r">今日盈亏</th>
                    <th className="r">快捷操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredPositions.map((p) => {
                    const row = rowMap.get(p.symbol)
                    const suspended = row?.suspended ?? false
                    const tag = boardTag(row?.board_cn, p.name, p.board)
                    const ccy = p.currency === 'USD' ? '$' : '¥'
                    const canSellNow = p.sellable > 0 && !suspended

                    return (
                      <tr key={p.symbol}>
                        <td>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                            <b style={{ fontSize: 14, cursor: 'pointer' }} onClick={() => openTradeFor(p.symbol, 'BUY')}>
                              {p.name}
                            </b>
                            {tag && <span className={`btag ${tag}`}>{tag}</span>}
                            {p.t0 && <span className="btag t0">T+0</span>}
                          </div>
                          <div className="muted num" style={{ fontSize: 11.5 }}>{row?.code || p.symbol} · {row?.sector || ''}</div>
                        </td>

                        <td>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                            {suspended ? (
                              <span className="sell-pill halt"><IconLock />停牌核查中 · 不可卖</span>
                            ) : p.t0 ? (
                              <span className="sell-pill ready"><IconCheck />美股 T+0 · 随时可卖 {fmt.int(p.sellable)} 股</span>
                            ) : (
                              <>
                                {p.sellable > 0 && (
                                  <span className="sell-pill ready"><IconCheck />现可卖 {fmt.int(p.sellable)} 股</span>
                                )}
                                {p.locked > 0 && (
                                  <span className="sell-pill locked"><IconLock />今日新买 · T+1 明日可卖 ({fmt.int(p.locked)} 股)</span>
                                )}
                                {p.sellable === 0 && p.locked === 0 && p.frozen > 0 && (
                                  <span className="sell-pill frozen">全部挂单冻结中</span>
                                )}
                              </>
                            )}
                            {p.frozen > 0 && (
                              <span className="sell-pill frozen">卖单冻结 {fmt.int(p.frozen)} 股</span>
                            )}
                          </div>
                        </td>

                        <td className="r num">
                          <div style={{ fontWeight: 700 }}>{fmt.int(p.total)} 股</div>
                          <div className="muted" style={{ fontSize: 12 }}>成本 {ccy}{fmt.p(p.cost, 2)}</div>
                        </td>

                        <td className="r num">
                          <div style={{ fontWeight: 700 }}>{ccy}{fmt.p(p.price)}</div>
                          <div className="muted" style={{ fontSize: 12 }}>市值 ¥{fmt.big(p.value)}</div>
                        </td>

                        <td className={`r num ${sgn(p.pnl)}`}>
                          <div style={{ fontWeight: 700 }}>{fmt.money(p.pnl)}</div>
                          <div style={{ fontSize: 12 }}>{fmt.pct(p.pnl_pct)}</div>
                        </td>

                        <td className={`r num ${sgn(p.today_pnl)}`} style={{ fontWeight: 600 }}>
                          {fmt.money(p.today_pnl)}
                        </td>

                        <td className="r">
                          <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                            <button
                              className="btn-sm sell"
                              disabled={!canSellNow}
                              title={canSellNow ? `一键跳转并填入可卖 ${p.sellable} 股` : '当前无可卖股份（T+1锁定或停牌）'}
                              onClick={() => openTradeFor(p.symbol, 'SELL', row?.bid1 ?? p.price, p.sellable)}
                            >
                              {suspended ? '停牌' : canSellNow ? '卖出' : '明日可卖'}
                            </button>
                            <button
                              className="btn-sm buy"
                              disabled={suspended}
                              onClick={() => openTradeFor(p.symbol, 'BUY', row?.ask1 ?? p.price, null)}
                            >
                              加仓
                            </button>
                            <button className="btn-sm" onClick={() => openTradeFor(p.symbol, 'BUY')}>
                              看盘
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <div className="empty-title">
                {positions.length === 0 ? '当前账户空仓，尚未持有股票' : '当前筛选条件下无持仓股票'}
              </div>
              <div className="empty-desc">
                {positions.length === 0
                  ? '你可以前往「行情」挑选沪深主板、双创、北证 30cm 或美股 T+0 标的下单买入；也可以在身份大厅选择「公募 / ETF」并勾选快速建仓体验满仓运作。'
                  : '切换上方的筛选条件即可查看全部持仓股票。'}
              </div>
              {positions.length === 0 && (
                <div style={{ display: 'flex', gap: 10 }}>
                  <button className="btn primary" onClick={() => setNav('markets')}>前往「行情」选股</button>
                  <button className="btn" onClick={() => setRoleHallOpen(true)}>打开身份大厅一键建仓</button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ================= SUB 2: ORDERS (当日委托与撤单) ================= */}
      {portfolioSub === 'orders' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="card-hdr" style={{ padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
            <div>
              <div className="card-title">当日委托记录 ({orders.length})</div>
              <div className="card-desc">挂单实时显示你在当前价位的排队靠前量，支持单笔撤单或一键全撤</div>
            </div>
            {openOrders.length > 0 && (
              <button
                className="btn-sm danger"
                onClick={() => api.cancelAll().then(() => { toast('info', '已撤回全部未成交委托'); refreshTrading() })}
              >
                一键全撤 ({openOrders.length})
              </button>
            )}
          </div>
          {orders.length > 0 ? (
            <div className="tbl-wrap">
              <table className="data-tbl">
                <thead>
                  <tr>
                    <th>时间</th><th>标的 / 方向</th><th>委托方式</th>
                    <th className="r">委托价</th><th className="r">已成 / 委托量</th>
                    <th>状态与排队位置</th><th className="r">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((o) => (
                    <tr key={o.oid}>
                      <td className="num muted">{o.time}</td>
                      <td>
                        <span className={`badge ${o.side === '买入' ? 'danger' : 'ok'}`} style={{ marginRight: 6 }}>{o.side}</span>
                        <b>{o.name}</b>
                      </td>
                      <td className="muted">{o.otype_cn}</td>
                      <td className="r num">{o.price ? fmt.p(o.price) : '市价'}</td>
                      <td className="r num">{fmt.int(o.filled)} / {fmt.int(o.qty)}</td>
                      <td>
                        <span className={`badge ${o.status === '已成' ? 'ok' : o.status === '废单' ? 'danger' : 'info'}`}>{o.status}</span>
                        {o.queue_ahead !== null && (
                          <span className="muted num" style={{ marginLeft: 8, fontSize: 12 }}>前方排队 {fmt.int(o.queue_ahead)}</span>
                        )}
                        {o.msg && <div className="muted" style={{ fontSize: 11.5, marginTop: 2 }}>{o.msg}</div>}
                      </td>
                      <td className="r">
                        {isOpenOrder(o) && (
                          <button
                            className="btn-sm danger"
                            onClick={() => api.cancel(o.oid).then(() => { toast('info', '撤单成功'); refreshTrading() }).catch((e) => toast('error', '撤单失败', e.message))}
                          >
                            撤单
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <div className="empty-title">今日暂无委托记录</div>
              <div className="empty-desc">当你下单买卖任意股票后，实时挂单状态和队列位置都会显示在这里。</div>
            </div>
          )}
        </div>
      )}

      {/* ================= SUB 3: FILLS (历史成交) ================= */}
      {portfolioSub === 'fills' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="card-hdr" style={{ padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
            <div className="card-title">历史成交明细 ({fills.length})</div>
          </div>
          {fills.length > 0 ? (
            <div className="tbl-wrap">
              <table className="data-tbl">
                <thead>
                  <tr><th>日期时间</th><th>方向 / 标的</th><th className="r">成交价</th><th className="r">成交股数</th><th className="r">成交金额</th><th className="r">交易费用</th></tr>
                </thead>
                <tbody>
                  {fills.slice(0, 80).map((f, i) => (
                    <tr key={i}>
                      <td className="num muted">{f.date} {f.time}</td>
                      <td>
                        <span className={`badge ${f.side === '买入' ? 'danger' : 'ok'}`} style={{ marginRight: 6 }}>{f.side}</span>
                        <b>{f.name}</b>
                      </td>
                      <td className="r num">{fmt.p(f.price)}</td>
                      <td className="r num">{fmt.int(f.qty)}</td>
                      <td className="r num">{fmt.cash(f.amount)}</td>
                      <td className="r num muted">¥{fmt.p(f.fee)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <div className="empty-title">暂无成交记录</div>
              <div className="empty-desc">真实撮合成交后会记录成交均价与增量规费明细。</div>
            </div>
          )}
        </div>
      )}

      {/* ================= SUB 4: NON-SPOT HOLDINGS (衍生品与固收仓位) ================= */}
      {portfolioSub === 'nonspot' && d && (
        <div className="grid-2">
          <div className="card">
            <div className="card-hdr">
              <span className="card-title">股指期货 & 融券空头</span>
              <button className="btn-sm primary" onClick={() => { setProSub('deriv'); setNav('pro') }}>去工具箱操作</button>
            </div>
            <table className="data-tbl">
              <thead><tr><th>合约/标的</th><th className="r">持仓</th><th className="r">均价 / 现价</th><th className="r">浮动盈亏</th></tr></thead>
              <tbody>
                {d.futures.filter((x) => x.qty !== 0).map((f) => (
                  <tr key={f.code}>
                    <td><b>{f.code}</b> <span className="muted">{f.name}</span></td>
                    <td className="r num">{f.qty > 0 ? `多 ${f.qty}手` : `空 ${Math.abs(f.qty)}手`}</td>
                    <td className="r num">{fmt.p(f.avg_price)} / {fmt.p(f.price)}</td>
                    <td className={`r num ${sgn(f.unrealized_pnl)}`}>{fmt.money(f.unrealized_pnl)}</td>
                  </tr>
                ))}
                {d.shorts.map((s) => (
                  <tr key={s.symbol}>
                    <td><b>{s.name}</b> <span className="badge warn">融券空头</span></td>
                    <td className="r num">{fmt.int(s.qty)} 股</td>
                    <td className="r num">{fmt.p(s.avg_price)} / {fmt.p(s.cur_price)}</td>
                    <td className={`r num ${sgn(s.pnl)}`}>{fmt.money(s.pnl)}</td>
                  </tr>
                ))}
                {d.futures.every((x) => x.qty === 0) && d.shorts.length === 0 && (
                  <tr><td colSpan={4} className="muted" style={{ textAlign: 'center', padding: 24 }}>暂无期货或融券空头持仓</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="card">
            <div className="card-hdr">
              <span className="card-title">固收降波仓位 & 黑天鹅期权</span>
              <button className="btn-sm primary" onClick={() => { setProSub('deriv'); setNav('pro') }}>调仓配置</button>
            </div>
            <div className="kpi-grid cols-3">
              <div className="kpi"><span className="k">国债逆回购</span><span className="v num">¥{fmt.big(d.repo_balance)}</span></div>
              <div className="kpi"><span className="k">高评级债券</span><span className="v num">¥{fmt.big(d.bond_balance)}</span></div>
              <div className="kpi"><span className="k">可转债仓位</span><span className="v num">¥{fmt.big(d.cb_balance)}</span></div>
            </div>
            {d.options.length > 0 ? (
              <table className="data-tbl">
                <thead><tr><th>期权合约</th><th className="r">张数 / 剩日</th><th className="r">Delta</th><th className="r">浮盈</th></tr></thead>
                <tbody>
                  {d.options.map((o) => (
                    <tr key={o.oid}>
                      <td><b>{o.underlying}</b> <span className="badge info">{o.kind} @{o.strike}</span></td>
                      <td className="r num">{o.qty} / {o.rem_days}日</td>
                      <td className="r num">{o.delta}</td>
                      <td className={`r num ${sgn(o.pnl)}`}>{fmt.money(o.pnl)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="muted" style={{ textAlign: 'center', padding: 14 }}>暂无期权持仓 · 当前融资余额 ¥{fmt.big(d.margin_loan)}</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
