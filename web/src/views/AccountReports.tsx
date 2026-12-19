import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api, fmt, sgn } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV } from './ProDeskView'

/* 账户总览里的报表：交易日志（回合复盘）、成本分析、合规报告、审计日志，以及 CSV 导出。
   全部只读当前身份账户自己的委托、成交、资金流水和审计记录。 */

const EXPORTS: [string, string][] = [['fills', '成交'], ['orders', '委托'], ['ledger', '资金流水'], ['journal', '交易日志'], ['tca', '成本分析'], ['audit', '审计日志']]
const LIQ_CN: Record<string, string> = { taker: '主动成交', maker: '被动成交', auction: '集合竞价', unknown: '未记录' }
const bp = (v: number | null | undefined) => (v === null || v === undefined ? '--' : `${v > 0 ? '+' : ''}${v.toFixed(1)}`)
const num = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '--' : v.toFixed(d))

/** 下载 CSV：本地版和网页版都走同一个接口，浏览器里生成文件 */
export async function downloadCsv(kind: string, role?: string) {
  const r = await api.x<{ filename: string; csv: string }>('export', { kind, role })
  const url = URL.createObjectURL(new Blob([r.csv], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = r.filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export function ExportBar() {
  const { account, alert } = useSim()
  const go = (k: string) => downloadCsv(k, account?.role).catch((e) => alert(`导出失败：${e?.message ?? e}`, { icon: 'error' }))
  return (
    <span className="btn-row tight rp-export">
      <span className="w-dim">导出 CSV</span>
      {EXPORTS.map(([k, l]) => <button key={k} className="btn sm" onClick={() => void go(k)}>{l}</button>)}
    </span>
  )
}

/** 每 5 秒刷新一次的报表数据 */
function useReport<T>(method: string, extra: Record<string, unknown> = {}) {
  const { account } = useSim()
  const role = account?.role
  const [d, setD] = useState<T | null>(null)
  const [err, setErr] = useState('')
  const key = JSON.stringify(extra)
  useEffect(() => {
    let live = true
    const load = () => api.x<T>(method, { role, ...extra })
      .then((r) => { if (live) { setD(r); setErr('') } })
      .catch((e) => { if (live) setErr(e?.message ?? String(e)) })
    void load()
    const h = window.setInterval(load, 5000)
    return () => { live = false; window.clearInterval(h) }
  }, [method, role, key])
  return { d, err }
}

function Wait({ err, children }: { err: string; children: ReactNode }) {
  return err ? <div className="w-empty">{err}</div> : <>{children}</>
}

/* ------------------------------------------------------------------ 交易日志 */

interface Round {
  no: number; symbol: string; name: string; book: string; qty: number; entry_date: string; entry_time: string
  exit_date: string; exit_time: string; days: number; entry_price: number; exit_price: number
  gross: number; fees: number; net: number; ret_pct: number; outcome: string
}
interface Journal {
  rounds: Round[]; unmatched_qty: number; fills_kept: number
  open: { symbol: string; name: string; book: string; qty: number; entry_date: string; avg_price: number; last: number | null; floating: number; days: number }[]
  stats: { rounds: number; wins: number; losses: number; win_rate: number | null; avg_win: number; avg_loss: number; payoff: number | null
    profit_factor: number | null; expectancy: number | null; net_total: number; fees_total: number; max_win_streak: number
    max_loss_streak: number; avg_days: number | null }
  by_symbol: { symbol: string; name: string; rounds: number; wins: number; win_rate: number; net: number; fees: number }[]
}

export function JournalTab() {
  const { openStock } = useSim()
  const { d, err } = useReport<Journal>('journal')
  if (!d) return <Wait err={err}><div className="w-empty">正在整理交易回合…</div></Wait>
  const s = d.stats
  return (
    <>
      <KV cols={6} items={[
        ['已结束回合', `${s.rounds}（盈 ${s.wins} / 亏 ${s.losses}）`], ['胜率', s.win_rate === null ? '--' : `${s.win_rate.toFixed(1)}%`],
        ['平均盈利', fmt.cash(s.avg_win), 'up'], ['平均亏损', fmt.cash(s.avg_loss), s.avg_loss < 0 ? 'down' : ''],
        ['盈亏比', num(s.payoff)], ['利润因子', num(s.profit_factor)],
        ['每回合期望', s.expectancy === null ? '--' : fmt.cash(s.expectancy), sgn(s.expectancy ?? 0)], ['净盈亏合计', fmt.cash(s.net_total), sgn(s.net_total)],
        ['手续费合计', fmt.cash(s.fees_total)], ['最长连胜 / 连亏', `${s.max_win_streak} / ${s.max_loss_streak}`],
        ['平均持有', s.avg_days === null ? '--' : `${s.avg_days.toFixed(1)} 个交易日`], ['未平仓回合', `${d.open.length}`],
      ]} />
      <Group title={`已结束回合（${d.rounds.length}）`}>
        <div className="dt-wrap" style={{ maxHeight: 260 }}>
          <table className="dt num">
            <thead><tr><th>序号</th><th className="l">证券</th><th className="l">方向</th><th>数量</th><th className="l">建仓</th><th className="l">平仓</th><th>持有(日)</th>
              <th>建仓均价</th><th>平仓均价</th><th>毛盈亏</th><th>费用</th><th>净盈亏</th><th>收益率</th></tr></thead>
            <tbody>{d.rounds.map((r) => (
              <tr key={r.no}>
                <td>{r.no}</td><td className="l"><button className="ot-link" onClick={() => openStock(r.symbol)}>{r.name}</button></td><td className="l">{r.book}</td>
                <td>{fmt.int(r.qty)}</td><td className="l">{r.entry_date} {r.entry_time}</td><td className="l">{r.exit_date} {r.exit_time}</td><td>{r.days}</td>
                <td>{num(r.entry_price, 3)}</td><td>{num(r.exit_price, 3)}</td><td className={sgn(r.gross)}>{fmt.cash(r.gross)}</td>
                <td>{fmt.cash(r.fees)}</td><td className={sgn(r.net)}>{fmt.cash(r.net)}</td><td className={sgn(r.ret_pct)}>{fmt.pct(r.ret_pct)}</td>
              </tr>
            ))}</tbody>
          </table>
          {d.rounds.length === 0 && <div className="dt-empty">还没有从建仓到清仓的完整回合</div>}
        </div>
      </Group>
      <div className="w-cols">
        <Group title="未平仓回合">
          <table className="dt num">
            <thead><tr><th className="l">证券</th><th className="l">方向</th><th>数量</th><th className="l">建仓日</th><th>成本价</th><th>现价</th><th>浮动盈亏</th><th>已持有(日)</th></tr></thead>
            <tbody>{d.open.map((o) => (
              <tr key={o.symbol + o.book}><td className="l">{o.name}</td><td className="l">{o.book}</td><td>{fmt.int(o.qty)}</td><td className="l">{o.entry_date}</td>
                <td>{num(o.avg_price, 3)}</td><td>{num(o.last, 2)}</td><td className={sgn(o.floating)}>{fmt.cash(o.floating)}</td><td>{o.days}</td></tr>
            ))}</tbody>
          </table>
          {d.open.length === 0 && <div className="dt-empty">没有持仓</div>}
        </Group>
        <Group title="按股票汇总">
          <table className="dt num">
            <thead><tr><th className="l">证券</th><th>回合</th><th>胜率</th><th>净盈亏</th><th>费用</th></tr></thead>
            <tbody>{d.by_symbol.map((b) => (
              <tr key={b.symbol}><td className="l">{b.name}</td><td>{b.rounds}</td><td>{b.win_rate.toFixed(0)}%</td><td className={sgn(b.net)}>{fmt.cash(b.net)}</td><td>{fmt.cash(b.fees)}</td></tr>
            ))}</tbody>
          </table>
        </Group>
      </div>
      <div className="stmt-note">
        回合 = 一只股票从空仓到建仓、再回到空仓（先进先出配对）；融券回合单独计算。费用含佣金、印花税、过户费。
        {d.unmatched_qty > 0 ? ` 有 ${fmt.int(d.unmatched_qty)} 股卖出找不到对应买入（较早的成交记录已滚动删除，只保留最近 ${d.fills_kept} 笔），没有计入统计。` : ''}
      </div>
    </>
  )
}

/* ------------------------------------------------------------------ 成本分析 */

interface Agg { key: string; label: string; amount: number; fills: number; slip_bps: number; fee_bps: number; total_bps: number; vwap_bps: number | null; cost: number }
interface Tca {
  fills: number; amount: number; slip_bps: number; fee_bps: number; total_bps: number; vwap_bps: number | null
  slip_cost: number; fee_cost: number; opportunity_cost: number; shortfall_bps: number | null
  liquidity: Record<string, number>; by_symbol: Agg[]; by_strategy: Agg[]; by_time: Agg[]
  rows: { date: string; time: string; symbol: string; name: string; side: string; qty: number; price: number; arrival: number | null
    vwap: number | null; slip_bps: number | null; fee_bps: number; vwap_bps: number | null; liq: string; strategy: string }[]
}

function AggTable({ rows, first }: { rows: Agg[]; first: string }) {
  return (
    <table className="dt num">
      <thead><tr><th className="l">{first}</th><th>成交额</th><th>笔数</th><th>执行落差</th><th>费用</th><th>合计</th><th>相对当日均价</th><th>成本(元)</th></tr></thead>
      <tbody>{rows.map((a) => (
        <tr key={a.key}><td className="l">{a.label}</td><td>{fmt.big(a.amount)}</td><td>{a.fills}</td><td className={sgn(-a.slip_bps)}>{bp(a.slip_bps)}</td>
          <td>{bp(a.fee_bps)}</td><td className={sgn(-a.total_bps)}>{bp(a.total_bps)}</td><td className={sgn(-(a.vwap_bps ?? 0))}>{bp(a.vwap_bps)}</td><td>{fmt.cash(a.cost)}</td></tr>
      ))}</tbody>
    </table>
  )
}

export function TcaTab() {
  const { d, err } = useReport<Tca>('tca')
  if (!d) return <Wait err={err}><div className="w-empty">正在计算交易成本…</div></Wait>
  const liq = Object.entries(d.liquidity).sort((a, b) => b[1] - a[1])
  return (
    <>
      <KV cols={6} items={[
        ['成交额', fmt.cash(d.amount)], ['成交笔数', `${d.fills}`],
        ['执行落差（基点）', bp(d.slip_bps), sgn(-d.slip_bps)], ['费用（基点）', bp(d.fee_bps)],
        ['合计成本（基点）', bp(d.total_bps), sgn(-d.total_bps)], ['相对当日均价（基点）', bp(d.vwap_bps), sgn(-(d.vwap_bps ?? 0))],
        ['执行落差（元）', fmt.cash(d.slip_cost)], ['费用（元）', fmt.cash(d.fee_cost)],
        ['未成交机会成本（元）', fmt.cash(d.opportunity_cost)], ['含机会成本的总落差（基点）', bp(d.shortfall_bps)],
        ['成交方式', liq.map(([k, v]) => `${LIQ_CN[k] ?? k} ${v.toFixed(0)}%`).join('  ') || '--'], ['', ''],
      ]} />
      <div className="w-cols">
        <Group title="按下单方式"><AggTable rows={d.by_strategy} first="方式 / 策略" /></Group>
        <Group title="按时段"><AggTable rows={d.by_time} first="时段" /></Group>
      </div>
      <Group title="按股票"><div className="dt-wrap" style={{ maxHeight: 200 }}><AggTable rows={d.by_symbol} first="证券" /></div></Group>
      <Group title={`逐笔成交（${d.rows.length}）`}>
        <div className="dt-wrap" style={{ maxHeight: 240 }}>
          <table className="dt num">
            <thead><tr><th className="l">时间</th><th className="l">证券</th><th className="l">方向</th><th>数量</th><th>成交价</th><th>下单时中间价</th><th>当日均价</th>
              <th>执行落差</th><th>费用</th><th>相对均价</th><th className="l">成交方式</th><th className="l">方式 / 策略</th></tr></thead>
            <tbody>{d.rows.map((r, i) => (
              <tr key={i}><td className="l">{r.date.slice(5)} {r.time}</td><td className="l">{r.name}</td><td className={`l ${r.side === '买入' ? 'up' : 'down'}`}>{r.side}</td>
                <td>{fmt.int(r.qty)}</td><td>{r.price.toFixed(2)}</td><td>{num(r.arrival, 3)}</td><td>{num(r.vwap, 3)}</td>
                <td className={sgn(-(r.slip_bps ?? 0))}>{bp(r.slip_bps)}</td><td>{bp(r.fee_bps)}</td><td className={sgn(-(r.vwap_bps ?? 0))}>{bp(r.vwap_bps)}</td>
                <td className="l">{LIQ_CN[r.liq] ?? r.liq}</td><td className="l">{r.strategy}</td></tr>
            ))}</tbody>
          </table>
          {d.rows.length === 0 && <div className="dt-empty">还没有成交</div>}
        </div>
      </Group>
      <div className="stmt-note">
        执行落差 = 成交价相对下单那一刻买一卖一中间价的偏离（买入高于中间价、卖出低于中间价为正，即成本）；1 基点 = 0.01%。
        相对当日均价 = 成交价相对该股当天成交均价（成交额 ÷ 成交量）的偏离。未成交机会成本 = 撤单或收盘时没成交的数量 × 当天收盘价相对下单时中间价的变化。
      </div>
    </>
  )
}

/* ------------------------------------------------------------------ 合规报告 */

interface Compliance {
  status: string; notes: string[]; turnover: number; buy: number; sell: number; commission: number; stamp: number; transfer: number
  fees: number; fees_check: number; fee_bps: number | null; fee_drag_pct: number; other_items: Record<string, number>
  orders: number; orders_filled: number; orders_cancelled: number; orders_part_cancelled: number; rejected: number; blocked: number
  fills: number; cancel_ratio_pct: number | null; order_to_trade: number | null; peak_per_sec: number; peak_per_day: number
  hft_limits: { per_sec: number; per_day: number }; hft: boolean; prog_reported: boolean
  cases: { date: string; time: string; name: string; kind: string; detail: string; measure: string; basis: string }[]
  by_symbol: { symbol: string; name: string; fills: number; turnover: number; commission: number; stamp: number; transfer: number; fee: number }[]
  fee_rules: Record<string, string>
}

export function ComplianceTab() {
  const { account } = useSim()
  const { d, err } = useReport<Compliance>('compliance')
  if (!d) return <Wait err={err}><div className="w-empty">正在生成合规报告…</div></Wait>
  const others = Object.entries(d.other_items)
  return (
    <>
      <div className={`note ${d.status === '正常' ? '' : 'red'}`}><b>合规状态：{d.status}</b>　{d.notes.join(' ')}</div>
      <Group title="税费核对">
        <KV cols={6} items={[
          ['成交总额', fmt.cash(d.turnover)], ['买入 / 卖出', `${fmt.big(d.buy)} / ${fmt.big(d.sell)}`],
          ['佣金', fmt.cash(d.commission)], ['印花税', fmt.cash(d.stamp)], ['过户费', fmt.cash(d.transfer)], ['费用合计', fmt.cash(d.fees)],
          ['明细与合计差额', fmt.cash(d.fees_check), Math.abs(d.fees_check) > 0.05 ? 'down' : ''], ['综合费率（基点）', d.fee_bps === null ? '--' : d.fee_bps.toFixed(2)],
          ['费用占初始资金', `${d.fee_drag_pct.toFixed(3)}%`], ...others.map(([k, v]) => [k, fmt.cash(v)] as [string, string]),
        ]} />
        <div className="stmt-note">{Object.values(d.fee_rules).join('；')}。</div>
      </Group>
      <Group title="委托与程序化交易指标">
        <KV cols={6} items={[
          ['委托笔数', `${d.orders}`], ['有成交的委托', `${d.orders_filled}`], ['未成交撤单', `${d.orders_cancelled}`], ['部分成交后撤单', `${d.orders_part_cancelled}`],
          ['拒单 / 废单', `${d.rejected}`], ['风控拦截', `${d.blocked}`],
          ['撤单率', d.cancel_ratio_pct === null ? '--' : `${d.cancel_ratio_pct.toFixed(1)}%`], ['委托成交比', num(d.order_to_trade)],
          ['申报+撤单 峰值/秒', `${d.peak_per_sec}（认定线 ${d.hft_limits.per_sec}）`, d.peak_per_sec >= d.hft_limits.per_sec ? 'down' : ''],
          ['申报+撤单 峰值/日', `${fmt.int(d.peak_per_day)}（认定线 ${fmt.int(d.hft_limits.per_day)}）`, d.peak_per_day >= d.hft_limits.per_day ? 'down' : ''],
          ['高频交易认定', d.hft ? '已认定' : '未认定', d.hft ? 'down' : ''],
          ['程序化交易报告', account?.role === 'quant_manager' ? (d.prog_reported ? '已报告' : '未报告') : '不适用'],
        ]} />
      </Group>
      <Group title={`监管措施（本人全部身份账户合并，${d.cases.length}）`}>
        <div className="dt-wrap" style={{ maxHeight: 160 }}>
          <table className="dt">
            <thead><tr><th className="l">时间</th><th className="l">证券</th><th className="l">类型</th><th className="l">情况</th><th className="l">措施</th><th className="l">依据</th></tr></thead>
            <tbody>{d.cases.map((c, i) => (
              <tr key={i}><td className="l">{c.date} {c.time}</td><td className="l">{c.name}</td><td className="l rp-warn">{c.kind}</td><td className="l dt-msg">{c.detail}</td>
                <td className="l">{c.measure}</td><td className="l dt-msg">{c.basis}</td></tr>
            ))}</tbody>
          </table>
          {d.cases.length === 0 && <div className="dt-empty">没有监管措施</div>}
        </div>
      </Group>
      <Group title="分股票费用">
        <div className="dt-wrap" style={{ maxHeight: 180 }}>
          <table className="dt num">
            <thead><tr><th className="l">证券</th><th>成交笔数</th><th>成交额</th><th>佣金</th><th>印花税</th><th>过户费</th><th>合计</th></tr></thead>
            <tbody>{d.by_symbol.map((b) => (
              <tr key={b.symbol}><td className="l">{b.name}</td><td>{b.fills}</td><td>{fmt.cash(b.turnover)}</td><td>{fmt.cash(b.commission)}</td>
                <td>{fmt.cash(b.stamp)}</td><td>{fmt.cash(b.transfer)}</td><td>{fmt.cash(b.fee)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Group>
    </>
  )
}

/* ------------------------------------------------------------------ 审计日志 */

interface AuditEv { id: number; date: string; time: string; level: string; kind: string; symbol: string; oid: number | null; summary: string }

export function AuditTab() {
  const [kind, setKind] = useState('')
  const [symbol, setSymbol] = useState('')
  const { d, err } = useReport<{ total: number; kinds: string[]; events: AuditEv[] }>('audit', { kind, symbol: symbol.trim(), limit: 1000 })
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">类型</span>
        <select className="ot-in" style={{ width: 110 }} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">全部</option>
          {(d?.kinds ?? []).map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <span className="w-dim">代码</span>
        <input className="ot-in num" style={{ width: 90 }} value={symbol} onChange={(e) => setSymbol(e.target.value)} placeholder="如 sz000001" />
        <span className="w-dim">共 {d?.total ?? 0} 条，显示最近 {d?.events.length ?? 0} 条</span>
      </div>
      <Wait err={err}>
        <div className="dt-wrap" style={{ maxHeight: 470 }}>
          <table className="dt">
            <thead><tr><th>编号</th><th className="l">时间</th><th className="l">级别</th><th className="l">类型</th><th className="l">代码</th><th>委托编号</th><th className="l">内容</th></tr></thead>
            <tbody>{(d?.events ?? []).map((e) => (
              <tr key={e.id}><td className="num">{e.id}</td><td className="l num">{e.date} {e.time}</td>
                <td className={`l ${e.level === '警告' ? 'rp-warn' : e.level === '严重' ? 'rp-err' : ''}`}>{e.level}</td><td className="l">{e.kind}</td>
                <td className="l num">{e.symbol}</td><td className="num">{e.oid ?? ''}</td><td className="l dt-msg wrap">{e.summary}</td></tr>
            ))}</tbody>
          </table>
          {d && d.events.length === 0 && <div className="dt-empty">没有记录</div>}
        </div>
      </Wait>
      <div className="stmt-note">审计日志按时间记录本账户的每一笔委托、撤单、成交、拒单、风控拦截和监管措施，只追加、不修改，最多保留 5000 条。</div>
    </>
  )
}
