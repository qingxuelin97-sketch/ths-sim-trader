import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api, fmt } from '../api'
import { C } from '../components/charts/canvas'
import { HOLD, LineChart, RrgChart, corrStyle, type LineMark, type RrgItem } from '../components/charts/ResearchCharts'
import { Group, Tabs } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV } from '../views/ProDeskView'

/* 研究：条件选股 · 策略回测 · 组合回测 · 配对分析 · 相关矩阵 · 相对轮动。
   全部只读：不下单、不改模拟时钟、不把股票拉进完整撮合。历史只用已收盘的交易日。 */

type RTab = 'screener' | 'backtest' | 'portfolio' | 'pairs' | 'corr' | 'rrg'
const TABS: [RTab, string][] = [
  ['screener', '条件选股'], ['backtest', '策略回测'], ['portfolio', '组合回测'],
  ['pairs', '配对分析'], ['corr', '相关矩阵'], ['rrg', '相对轮动'],
]

interface Catalog {
  strategies: Record<string, string>; defaults: Record<string, Record<string, number>>
  industries: string[]; benchmarks: { symbol: string; name: string }[]; max_symbols: number; session: string
}

const sgn = (v: number | null | undefined) => (v === null || v === undefined ? '' : v > 0 ? 'up' : v < 0 ? 'down' : '')
const code = (s: string) => s.replace(/^(sh|sz|bj)/, '')
const isA = (s: string) => /^(sh|sz|bj)\d{6}$/.test(s)

/** 运行一次查询：失败用同花顺式提示框，成功返回结果 */
function useQuery<T>() {
  const { alert } = useSim()
  const [busy, setBusy] = useState(false)
  const [data, setData] = useState<T | null>(null)
  const run = async (method: string, args: Record<string, unknown>) => {
    setBusy(true)
    try {
      const r = await api.x<T>(method, args, true)
      setData(r)
      return r
    } catch (e: any) {
      await alert(<><div>查询失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { title: '提示', icon: 'error' })
      return null
    } finally {
      setBusy(false)
    }
  }
  return { busy, data, setData, run }
}

export function ResearchWin({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const t = (TABS.some(([k]) => k === tab) ? tab : 'screener') as RTab
  const [cat, setCat] = useState<Catalog | null>(null)
  useEffect(() => { api.x<Catalog>('research', {}).then(setCat).catch(() => {}) }, [])
  return (
    <div className="w-stack">
      <Tabs<RTab> value={t} onChange={onTab} tabs={TABS} />
      {t === 'screener' && <Screener cat={cat} />}
      {t === 'backtest' && <Backtest cat={cat} />}
      {t === 'portfolio' && <Portfolio cat={cat} />}
      {t === 'pairs' && <Pairs />}
      {t === 'corr' && <Correlation />}
      {t === 'rrg' && <Rotation cat={cat} />}
    </div>
  )
}

/* ------------------------------------------------------------------ 条件选股 */

interface SRow {
  symbol: string; code: string; name: string; price: number; pct: number; speed5: number; turnover: number; vol_ratio: number
  amplitude: number; amount: number; float_cap: number | null; industry?: string; sector?: string
}
interface SRes { date: string; time: string; total: number; offset: number; rows: SRow[] }

const CONDS: { key: string; label: string; unit: string; scale: number }[] = [
  { key: 'price', label: '现价', unit: '元', scale: 1 },
  { key: 'pct', label: '涨幅', unit: '%', scale: 1 },
  { key: 'speed', label: '涨速', unit: '%', scale: 1 },
  { key: 'turnover', label: '换手', unit: '%', scale: 1 },
  { key: 'vol_ratio', label: '量比', unit: '', scale: 1 },
  { key: 'amplitude', label: '振幅', unit: '%', scale: 1 },
  { key: 'amount', label: '成交额', unit: '亿', scale: 1e8 },
  { key: 'float_cap', label: '流通市值', unit: '亿', scale: 1e8 },
]
const SCOPES: [string, string][] = [
  ['all', '沪深京A股'], ['sh', '上证A股'], ['sz', '深证A股'], ['main', '主板'], ['cyb', '创业板'], ['kcb', '科创板'],
  ['bj', '北证A股'], ['st', 'ST板块'], ['watch', '自选股'], ['hold', '持仓股'],
]
const SORT_COLS: [string, string][] = [
  ['price', '现价'], ['pct', '涨幅'], ['speed', '涨速'], ['turnover', '换手'], ['vol_ratio', '量比'],
  ['amplitude', '振幅'], ['amount', '成交额'], ['float_cap', '流通市值'],
]

function Screener({ cat }: { cat: Catalog | null }) {
  const { openStock } = useSim()
  const q = useQuery<SRes>()
  const [scope, setScope] = useState('all')
  const [industry, setIndustry] = useState('')
  const [noSt, setNoSt] = useState(false)
  const [sort, setSort] = useState('pct')
  const [desc, setDesc] = useState(true)
  const [limit, setLimit] = useState(50)
  const [cond, setCond] = useState<Record<string, [string, string]>>({})
  const [auto, setAuto] = useState(false)
  const args = (offset: number, s = sort, d = desc) => {
    const a: Record<string, unknown> = { board: scope, sort: s, desc: d, limit, offset, exclude_st: noSt }
    if (industry) a.industry = industry
    for (const c of CONDS) {
      const [lo, hi] = cond[c.key] ?? ['', '']
      if (lo.trim() !== '') a[`min_${c.key}`] = Number(lo) * c.scale
      if (hi.trim() !== '') a[`max_${c.key}`] = Number(hi) * c.scale
    }
    return a
  }
  const go = (offset = 0, s = sort, d = desc) => q.run('screener', args(offset, s, d))
  useEffect(() => { void go(0) }, [])
  useEffect(() => {
    if (!auto) return
    const h = window.setInterval(() => { void api.x<SRes>('screener', args(q.data?.offset ?? 0), true).then(q.setData).catch(() => {}) }, 3000)
    return () => window.clearInterval(h)
  })
  const setC = (k: string, i: 0 | 1, v: string) => setCond((c) => {
    const cur = c[k] ?? ['', '']
    return { ...c, [k]: (i === 0 ? [v, cur[1]] : [cur[0], v]) as [string, string] }
  })
  const head = (k: string, label: string) => (
    <th className={sort === k ? 'sorted' : ''} title="点击按此列排序"
      onClick={() => { const d = sort === k ? !desc : true; setSort(k); setDesc(d); void go(0, k, d) }}>
      {label}{sort === k ? (desc ? '↓' : '↑') : ''}
    </th>
  )
  const r = q.data
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">范围</span>
        <select className="ot-in" style={{ width: 96 }} value={scope} onChange={(e) => setScope(e.target.value)}>
          {SCOPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <span className="w-dim">行业</span>
        <select className="ot-in" style={{ width: 110 }} value={industry} onChange={(e) => setIndustry(e.target.value)}>
          <option value="">全部行业</option>
          {(cat?.industries ?? []).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <label className="w-dim"><input type="checkbox" checked={noSt} onChange={(e) => setNoSt(e.target.checked)} /> 排除ST</label>
        <span className="w-dim">排序</span>
        <select className="ot-in" style={{ width: 82 }} value={sort} onChange={(e) => setSort(e.target.value)}>
          {SORT_COLS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <label className="w-dim"><input type="checkbox" checked={desc} onChange={(e) => setDesc(e.target.checked)} /> 从高到低</label>
        <span className="w-dim">每页</span>
        <select className="ot-in" style={{ width: 56 }} value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
          {[30, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
        <button className="btn btn-def" disabled={q.busy} onClick={() => void go(0)}>执行选股</button>
        <button className="btn" onClick={() => setCond({})}>清空条件</button>
        <label className="w-dim"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> 每 3 秒刷新</label>
      </div>
      <Group title="选股条件（留空表示不限）">
        <div className="rx-conds">
          {CONDS.map((c) => (
            <label key={c.key} className="rx-cond">
              <span className="rx-cl">{c.label}{c.unit ? `（${c.unit}）` : ''}</span>
              <input className="ot-in num" value={cond[c.key]?.[0] ?? ''} placeholder="不限" onChange={(e) => setC(c.key, 0, e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') void go(0) }} />
              <span className="w-dim">至</span>
              <input className="ot-in num" value={cond[c.key]?.[1] ?? ''} placeholder="不限" onChange={(e) => setC(c.key, 1, e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') void go(0) }} />
            </label>
          ))}
        </div>
      </Group>
      <Group title={r ? `选股结果：共 ${fmt.int(r.total)} 只 · ${r.date} ${r.time}` : '选股结果'} extra={r && (
        <span className="btn-row tight">
          <span className="w-dim">第 {r.total ? r.offset + 1 : 0}–{Math.min(r.total, r.offset + limit)} 只</span>
          <button className="btn sm" disabled={q.busy || r.offset === 0} onClick={() => void go(Math.max(0, r.offset - limit))}>上一页</button>
          <button className="btn sm" disabled={q.busy || r.offset + limit >= r.total} onClick={() => void go(r.offset + limit)}>下一页</button>
        </span>
      )}>
        <div className="dt-wrap" style={{ maxHeight: 420 }}>
          <table className="dt num rx-sort">
            <thead><tr>
              <th className="l">代码</th><th className="l">名称</th>
              {head('price', '现价')}{head('pct', '涨幅')}{head('speed', '涨速')}{head('turnover', '换手')}{head('vol_ratio', '量比')}
              {head('amplitude', '振幅')}{head('amount', '成交额')}{head('float_cap', '流通市值')}<th className="l">行业</th>
            </tr></thead>
            <tbody>
              {(r?.rows ?? []).map((x) => (
                <tr key={x.symbol} className="rx-row" onDoubleClick={() => openStock(x.symbol)} title="双击打开个股">
                  <td className="l">{x.code}</td><td className="l">{x.name}</td>
                  <td className={sgn(x.pct)}>{fmt.p(x.price)}</td><td className={sgn(x.pct)}>{fmt.pct(x.pct)}</td>
                  <td className={sgn(x.speed5)}>{fmt.pct(x.speed5)}</td><td>{fmt.pp(x.turnover)}</td><td>{fmt.p(x.vol_ratio)}</td>
                  <td>{fmt.pp(x.amplitude)}</td><td>{fmt.big(x.amount)}</td><td>{fmt.big(x.float_cap)}</td>
                  <td className="l">{x.industry || x.sector || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {r && r.rows.length === 0 && <div className="dt-empty">没有符合条件的股票</div>}
          {!r && <div className="dt-empty">{q.busy ? '正在筛选全市场…' : ''}</div>}
        </div>
        <div className="stmt-note">按模拟行情实时筛选（未完整模拟的股票用全市场层的报价），先筛选再分页。双击一行打开个股。量比开盘后才有意义。</div>
      </Group>
    </>
  )
}

/* ------------------------------------------------------------------ 策略回测（单股 / 组合共用的参数） */

const PARAM_CN: Record<string, string> = {
  fast: '快线周期', slow: '慢线周期', signal: '信号线周期', period: '周期', buy_j: '买入 J 值上限', sell_j: '卖出 J 值',
  std_mult: '标准差倍数', oversold: '超卖线', overbought: '超买线', lookback: '突破回看天数', vol_mult: '放量倍数', exit_lookback: '止损回看天数',
}

interface BtForm {
  strategy: string; params: Record<string, string>; cash: string; position: string; slip: string; stop: string; take: string
  impact: boolean; coef: string; part: string; days: string; asOf: string; start: string
}
const BT0: BtForm = {
  strategy: 'MA_CROSS', params: {}, cash: '1000000', position: '100', slip: '5', stop: '0', take: '0',
  impact: false, coef: '120', part: '15', days: '160', asOf: '', start: '',
}

function btArgs(f: BtForm, cat: Catalog | null): Record<string, unknown> {
  const defaults = cat?.defaults[f.strategy] ?? {}
  const params: Record<string, number> = {}
  for (const k of Object.keys(defaults)) params[k] = f.params[k] !== undefined && f.params[k] !== '' ? Number(f.params[k]) : defaults[k]
  const a: Record<string, unknown> = {
    strategy: f.strategy, params, initial_cash: Number(f.cash), position_pct: Number(f.position), slippage_bps: Number(f.slip),
    stop_loss_pct: Number(f.stop), take_profit_pct: Number(f.take), volume_impact_enabled: f.impact,
    impact_coeff_bps: Number(f.coef), max_bar_participation_pct: Number(f.part), lookback_days: Number(f.days),
  }
  if (f.asOf) a.as_of = f.asOf
  if (f.start) a.start = f.start
  return a
}

function Field({ label, children, title }: { label: string; children: ReactNode; title?: string }) {
  return <label className="rx-f" title={title}><span>{label}</span>{children}</label>
}

function StrategyForm({ f, set, cat }: { f: BtForm; set: (f: BtForm) => void; cat: Catalog | null }) {
  const defaults = cat?.defaults[f.strategy] ?? {}
  const up = (patch: Partial<BtForm>) => set({ ...f, ...patch })
  return (
    <>
      <Field label="策略">
        <select className="ot-in" value={f.strategy} onChange={(e) => up({ strategy: e.target.value, params: {} })}>
          {Object.entries(cat?.strategies ?? { MA_CROSS: '双均线趋势跟踪' }).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Field>
      {Object.entries(defaults).map(([k, v]) => (
        <Field key={k} label={PARAM_CN[k] ?? k}>
          <input className="ot-in num" value={f.params[k] ?? String(v)} onChange={(e) => up({ params: { ...f.params, [k]: e.target.value } })} />
        </Field>
      ))}
      <Field label="初始资金（元）" title="期初资金；组合回测平均分给每只股票"><input className="ot-in num" value={f.cash} onChange={(e) => up({ cash: e.target.value })} /></Field>
      <Field label="买入仓位（%）" title="每次买入用可用资金的百分之几"><input className="ot-in num" value={f.position} onChange={(e) => up({ position: e.target.value })} /></Field>
      <Field label="滑点（基点）" title="1 基点 = 0.01%，买入加价、卖出减价"><input className="ot-in num" value={f.slip} onChange={(e) => up({ slip: e.target.value })} /></Field>
      <Field label="止损（%）" title="收盘亏损达到这个比例就在下一交易日开盘卖出；0 表示不设"><input className="ot-in num" value={f.stop} onChange={(e) => up({ stop: e.target.value })} /></Field>
      <Field label="止盈（%）" title="收盘盈利达到这个比例就在下一交易日开盘卖出；0 表示不设"><input className="ot-in num" value={f.take} onChange={(e) => up({ take: e.target.value })} /></Field>
      <label className="rx-f chk"><input type="checkbox" checked={f.impact} onChange={(e) => up({ impact: e.target.checked })} /> 按成交量估算冲击成本</label>
      {f.impact && (
        <>
          <Field label="冲击系数（基点）" title="冲击 = 系数 × √(下单量 ÷ 前 20 日平均成交量)"><input className="ot-in num" value={f.coef} onChange={(e) => up({ coef: e.target.value })} /></Field>
          <Field label="最多占成交量（%）" title="单日成交不超过前 20 日平均成交量的这个比例"><input className="ot-in num" value={f.part} onChange={(e) => up({ part: e.target.value })} /></Field>
        </>
      )}
      <Field label="回看交易日"><input className="ot-in num" value={f.days} onChange={(e) => up({ days: e.target.value })} /></Field>
      <Field label="截止日" title="不填 = 最近一个已收盘的交易日"><input className="ot-in num" type="date" value={f.asOf} onChange={(e) => up({ asOf: e.target.value })} /></Field>
      <Field label="起始日" title="可不填；不填则按回看交易日往前数"><input className="ot-in num" type="date" value={f.start} onChange={(e) => up({ start: e.target.value })} /></Field>
    </>
  )
}

interface CurvePt { date: string; close?: number; signal?: string | null; strategy_equity: number; benchmark_equity: number }
interface Trade { symbol: string; date: string; signal_date: string; side: string; reason: string; price: number; qty: number; fees: number; realized: number | null; slippage_bps: number }
interface BtRes {
  strategy: string; strategy_name: string; start: string; as_of: string; bars_count: number; initial_cash: number; final_equity: number
  return_pct: number; benchmark_pct: number; max_drawdown_pct: number; annualized_pct: number
  sharpe: number | null; sortino: number | null; calmar: number | null; fees: number; trade_count: number
  curve: CurvePt[]; slippage_bps: number; volume_impact_enabled: boolean
  symbol?: string; name?: string; board?: string; trades?: Trade[]; blocked?: { date: string; signal_date: string; side: string; reason: string }[]
  open_qty?: number; ending_cash?: number; simulated_bars?: number; pending?: string | null; params_used?: Record<string, number>
  sleeves?: (Omit<BtRes, 'curve'> & { symbol: string; name: string })[]
}

const SIDE_CN: Record<string, string> = { BUY: '买入', SELL: '卖出' }
const ratio = (v: number | null) => (v === null ? '--' : v.toFixed(2))

function Metrics({ r }: { r: BtRes }) {
  const ex = r.return_pct - r.benchmark_pct
  return (
    <KV cols={6} items={[
      ['区间', `${r.start} 至 ${r.as_of}`], ['交易日', `${r.bars_count} 天`],
      ['策略收益', fmt.pct(r.return_pct), sgn(r.return_pct)], ['持有不动', fmt.pct(r.benchmark_pct), sgn(r.benchmark_pct)],
      ['超额收益', fmt.pct(ex), sgn(ex)], ['最大回撤', fmt.pp(r.max_drawdown_pct)],
      ['年化收益', fmt.pct(r.annualized_pct), sgn(r.annualized_pct)], ['夏普比率', ratio(r.sharpe)],
      ['索提诺比率', ratio(r.sortino)], ['卡玛比率', ratio(r.calmar)],
      ['成交笔数', `${r.trade_count}`], ['手续费', fmt.cash(r.fees)],
    ]} />
  )
}

function EquityCurve({ r, title }: { r: BtRes; title: string }) {
  const [table, setTable] = useState(false)
  const labels = r.curve.map((p) => p.date)
  const marks: LineMark[] = useMemo(() => {
    const at = new Map(r.curve.map((p, i) => [p.date, i]))
    return (r.trades ?? []).flatMap((t) => (at.has(t.date) ? [{ i: at.get(t.date) as number, kind: (t.side === 'BUY' ? 'B' : 'S') as 'B' | 'S' }] : []))
  }, [r])
  return (
    <Group title={title} extra={
      <span className="btn-row tight">
        <button className={`btn sm ${!table ? 'btn-on' : ''}`} onClick={() => setTable(false)}>曲线</button>
        <button className={`btn sm ${table ? 'btn-on' : ''}`} onClick={() => setTable(true)}>数据表</button>
      </span>
    }>
      {table ? (
        <div className="dt-wrap" style={{ maxHeight: 240 }}>
          <table className="dt num">
            <thead><tr><th className="l">日期</th><th>策略净值</th><th>持有不动</th>{r.curve[0]?.signal !== undefined && <th className="l">当日信号</th>}</tr></thead>
            <tbody>{r.curve.map((p) => (
              <tr key={p.date}><td className="l">{p.date}</td><td>{fmt.cash(p.strategy_equity)}</td><td>{fmt.cash(p.benchmark_equity)}</td>
                {p.signal !== undefined && <td className="l">{p.signal ? SIDE_CN[p.signal] ?? p.signal : ''}</td>}</tr>
            ))}</tbody>
          </table>
        </div>
      ) : (
        <LineChart label={`${title}：策略净值与持有不动对比`} labels={labels} marks={marks} height={230}
          series={[
            { key: 's', name: '策略净值', color: C.blue, values: r.curve.map((p) => p.strategy_equity) },
            { key: 'h', name: r.sleeves ? '等额买入持有' : '买入后一直持有', color: HOLD, values: r.curve.map((p) => p.benchmark_equity), width: 1.5 },
          ]} />
      )}
    </Group>
  )
}

function RulesNote({ r }: { r: BtRes }) {
  const sim = r.simulated_bars ?? (r.sleeves ?? []).reduce((s, x) => s + (x.simulated_bars ?? 0), 0)
  return (
    <div className="stmt-note">
      收盘出信号，下一交易日按开盘价成交（买入加、卖出减 {r.slippage_bps} 个基点滑点{r.volume_impact_enabled ? '，另按成交量估算冲击成本' : ''}）；
      遵守 T+1、整手、单笔申报上限和真实费用；开盘就封涨停买不进、封跌停卖不出（卖出顺延到下一个交易日）。
      历史涨跌停按该股现在所属板块的规则判断。{sim > 0 ? `其中 ${sim} 个交易日是模拟器跑出来的行情（真实日线之后）。` : ''}
      {r.pending ? `最后一个${SIDE_CN[r.pending] ?? ''}信号要到下一交易日开盘才执行，未计入。` : ''}
      日线回测还原不了盘中排队和真实冲击，结果只作参考。
    </div>
  )
}

function SymbolBox({ value, onChange, width = 90 }: { value: string; onChange: (v: string) => void; width?: number }) {
  const { sym } = useSim()
  return (
    <span className="btn-row tight">
      <input className="ot-in num" style={{ width }} value={value} onChange={(e) => onChange(e.target.value.trim())} placeholder="代码" />
      <button className="btn sm" disabled={!isA(sym)} onClick={() => onChange(sym)} title="填入当前股票">当前股票</button>
    </span>
  )
}

function Backtest({ cat }: { cat: Catalog | null }) {
  const { sym } = useSim()
  const [symbol, setSymbol] = useState(isA(sym) ? sym : 'sh600519')
  const [f, setF] = useState<BtForm>(BT0)
  const q = useQuery<BtRes>()
  const r = q.data
  return (
    <div className="rx-split">
      <div className="rx-form">
        <Field label="股票"><SymbolBox value={symbol} onChange={setSymbol} /></Field>
        <StrategyForm f={f} set={setF} cat={cat} />
        <button className="btn btn-def" disabled={q.busy || !symbol} onClick={() => void q.run('backtest', { symbol, ...btArgs(f, cat) })}>
          {q.busy ? '回测中…' : '开始回测'}
        </button>
      </div>
      <div className="rx-out">
        {!r ? <div className="w-empty">选好股票和策略，点「开始回测」。用已收盘的日线，不影响模拟盘。</div> : (
          <>
            <div className="rx-title">{r.name} {code(r.symbol ?? '')} · {r.strategy_name}</div>
            <Metrics r={r} />
            <EquityCurve r={r} title="净值曲线" />
            <Group title={`成交记录（${r.trades?.length ?? 0}）`}>
              <div className="dt-wrap" style={{ maxHeight: 200 }}>
                <table className="dt num">
                  <thead><tr><th className="l">信号日</th><th className="l">成交日</th><th className="l">方向</th><th>成交价</th><th>数量</th><th>费用</th><th>平仓盈亏</th><th>滑点（基点）</th><th className="l">理由</th></tr></thead>
                  <tbody>{(r.trades ?? []).map((x, i) => (
                    <tr key={i}>
                      <td className="l">{x.signal_date}</td><td className="l">{x.date}</td>
                      <td className={`l ${x.side === 'BUY' ? 'up' : 'down'}`}>{SIDE_CN[x.side] ?? x.side}</td>
                      <td>{fmt.p(x.price)}</td><td>{fmt.int(x.qty)}</td><td>{fmt.cash(x.fees)}</td>
                      <td className={sgn(x.realized)}>{x.realized === null ? '--' : fmt.cash(x.realized)}</td><td>{x.slippage_bps.toFixed(1)}</td>
                      <td className="l dt-msg">{x.reason}</td>
                    </tr>
                  ))}</tbody>
                </table>
                {!r.trades?.length && <div className="dt-empty">这段时间没有成交</div>}
              </div>
            </Group>
            {!!r.blocked?.length && (
              <Group title={`未能成交的信号（${r.blocked.length}）`}>
                <div className="dt-wrap" style={{ maxHeight: 140 }}>
                  <table className="dt">
                    <thead><tr><th className="l">日期</th><th className="l">信号日</th><th className="l">方向</th><th className="l">原因</th></tr></thead>
                    <tbody>{r.blocked.map((b, i) => <tr key={i}><td className="l">{b.date}</td><td className="l">{b.signal_date}</td><td className="l">{SIDE_CN[b.side] ?? b.side}</td><td className="l dt-msg">{b.reason}</td></tr>)}</tbody>
                  </table>
                </div>
              </Group>
            )}
            <RulesNote r={r} />
          </>
        )}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ 组合回测 */

function useDefaultList() {
  const { watch, sym } = useSim()
  return () => {
    const a = watch.filter(isA).slice(0, 8)
    if (!a.includes(sym) && isA(sym)) a.unshift(sym)
    return a.slice(0, 12).map(code).join(',')
  }
}

function ListBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const fill = useDefaultList()
  return (
    <span className="btn-row tight" style={{ flex: 1 }}>
      <input className="ot-in num" style={{ flex: 1, minWidth: 220 }} value={value} onChange={(e) => onChange(e.target.value)} placeholder="代码，用逗号分隔，最多 12 只" />
      <button className="btn sm" onClick={() => onChange(fill())} title="填入自选股（含当前股票）">自选股</button>
    </span>
  )
}
function ListArea({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const fill = useDefaultList()
  return (
    <div className="rx-list">
      <div className="btn-row"><span className="w-dim">股票（2–12 只，逗号分隔）</span>
        <button className="btn sm" style={{ marginLeft: 'auto' }} onClick={() => onChange(fill())} title="填入自选股（含当前股票）">自选股</button></div>
      <textarea className="ot-in num" rows={3} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  )
}
const listArg = (s: string) => s.split(/[,，\s]+/).map((x) => x.trim()).filter(Boolean)

function Portfolio({ cat }: { cat: Catalog | null }) {
  const fill = useDefaultList()
  const [list, setList] = useState(() => fill())
  const [f, setF] = useState<BtForm>(BT0)
  const q = useQuery<BtRes>()
  const r = q.data
  return (
    <div className="rx-split">
      <div className="rx-form">
        <ListArea value={list} onChange={setList} />
        <StrategyForm f={f} set={setF} cat={cat} />
        <button className="btn btn-def" disabled={q.busy} onClick={() => void q.run('portfolio_backtest', { symbols: listArg(list), ...btArgs(f, cat) })}>
          {q.busy ? '回测中…' : '开始回测'}
        </button>
      </div>
      <div className="rx-out">
        {!r ? <div className="w-empty">期初把资金平均分给每只股票，各自按同一个策略交易；停牌期间按最近净值计。</div> : (
          <>
            <div className="rx-title">{r.sleeves?.length} 只股票等额分配 · {r.strategy_name}</div>
            <Metrics r={r} />
            <EquityCurve r={r} title="组合净值曲线" />
            <Group title="各股表现">
              <div className="dt-wrap" style={{ maxHeight: 220 }}>
                <table className="dt num">
                  <thead><tr><th className="l">股票</th><th>交易日</th><th>策略收益</th><th>持有不动</th><th>最大回撤</th><th>成交笔数</th><th>手续费</th><th>期末持仓</th><th>未成交信号</th></tr></thead>
                  <tbody>{(r.sleeves ?? []).map((s) => (
                    <tr key={s.symbol}>
                      <td className="l">{s.name} {code(s.symbol)}</td><td>{s.bars_count}</td>
                      <td className={sgn(s.return_pct)}>{fmt.pct(s.return_pct)}</td><td className={sgn(s.benchmark_pct)}>{fmt.pct(s.benchmark_pct)}</td>
                      <td>{fmt.pp(s.max_drawdown_pct)}</td><td>{s.trade_count}</td><td>{fmt.cash(s.fees)}</td>
                      <td>{fmt.int(s.open_qty ?? 0)}</td><td>{s.blocked?.length ?? 0}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </Group>
            <RulesNote r={r} />
          </>
        )}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ 配对分析 */

interface PairRes {
  symbol_a: string; symbol_b: string; name_a: string; name_b: string; observations: number; as_of: string
  beta: number; alpha: number; r_squared: number | null; return_correlation: number | null; half_life_days: number | null
  z_score: number | null; series: { date: string; spread: number; z: number | null }[]
}

function Pairs() {
  const { sym, watch } = useSim()
  const [a, setA] = useState(isA(sym) ? sym : 'sh600519')
  const [b, setB] = useState(() => watch.find((s) => isA(s) && s !== sym) ?? '')
  const [days, setDays] = useState('80')
  const [asOf, setAsOf] = useState('')
  const [table, setTable] = useState(false)
  const q = useQuery<PairRes>()
  const r = q.data
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">股票 A</span><SymbolBox value={a} onChange={setA} />
        <span className="w-dim">股票 B</span><input className="ot-in num" style={{ width: 90 }} value={b} onChange={(e) => setB(e.target.value.trim())} placeholder="代码" />
        <span className="w-dim">回看交易日</span><input className="ot-in num" style={{ width: 50 }} value={days} onChange={(e) => setDays(e.target.value)} />
        <span className="w-dim">截止日</span><input className="ot-in num" type="date" style={{ width: 130 }} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        <button className="btn btn-def" disabled={q.busy || !a || !b}
          onClick={() => void q.run('pairs', { symbol_a: a, symbol_b: b, lookback_days: Number(days), ...(asOf ? { as_of: asOf } : {}) })}>分析</button>
      </div>
      {!r ? <div className="w-empty">两只股票按共同交易日对齐：用 B 的对数价格回归 A 的对数价格，看价差偏离均值多少个标准差。</div> : (
        <>
          <div className="rx-title">{r.name_a} {code(r.symbol_a)} ↔ {r.name_b} {code(r.symbol_b)}</div>
          <KV cols={4} items={[
            ['样本', `${r.observations} 个共同交易日（至 ${r.as_of}）`], ['当前价差标准分', r.z_score === null ? '--' : r.z_score.toFixed(2), Math.abs(r.z_score ?? 0) >= 2 ? 'up' : ''],
            ['回归系数 β', r.beta.toFixed(3)], ['截距 α', r.alpha.toFixed(3)],
            ['拟合度 R²', r.r_squared === null ? '--' : r.r_squared.toFixed(3)], ['日收益相关系数', r.return_correlation === null ? '--' : r.return_correlation.toFixed(3)],
            ['价差半衰期', r.half_life_days === null ? '估不出（价差不回归）' : `${r.half_life_days.toFixed(1)} 天`], ['价差公式', `ln(A) − α − β·ln(B)`],
          ]} />
          <Group title="价差标准分" extra={
            <span className="btn-row tight">
              <button className={`btn sm ${!table ? 'btn-on' : ''}`} onClick={() => setTable(false)}>曲线</button>
              <button className={`btn sm ${table ? 'btn-on' : ''}`} onClick={() => setTable(true)}>数据表</button>
            </span>
          }>
            {table ? (
              <div className="dt-wrap" style={{ maxHeight: 260 }}>
                <table className="dt num">
                  <thead><tr><th className="l">日期</th><th>价差</th><th>标准分</th></tr></thead>
                  <tbody>{r.series.map((p) => <tr key={p.date}><td className="l">{p.date}</td><td>{p.spread.toFixed(4)}</td><td>{p.z === null ? '--' : p.z.toFixed(2)}</td></tr>)}</tbody>
                </table>
              </div>
            ) : (
              <LineChart label="价差标准分随时间变化" labels={r.series.map((p) => p.date)} height={240} fmtY={(v) => v.toFixed(1)}
                refs={[{ y: 2, label: '+2 标准差' }, { y: 0, label: '均值 0' }, { y: -2, label: '−2 标准差' }]}
                series={[{ key: 'z', name: '价差标准分', color: C.blue, values: r.series.map((p) => p.z) }]} />
            )}
          </Group>
          <div className="stmt-note">标准分超过 ±2 常被当作价差偏离过大的信号，但这只是统计描述：两只股票的关系可能已经变了，价差不一定回到均值。条件单里的「配对」算法单用的是同一套价差算法。</div>
        </>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ 相关矩阵 */

interface CorrRes { symbols: string[]; names: string[]; observations: number; from: string; as_of: string; matrix: (number | null)[][]; annualized_vol_pct: number[] }

function Correlation() {
  const fill = useDefaultList()
  const [list, setList] = useState(() => fill())
  const [days, setDays] = useState('80')
  const [asOf, setAsOf] = useState('')
  const q = useQuery<CorrRes>()
  const r = q.data
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">股票</span><ListBox value={list} onChange={setList} />
        <span className="w-dim">回看交易日</span><input className="ot-in num" style={{ width: 50 }} value={days} onChange={(e) => setDays(e.target.value)} />
        <span className="w-dim">截止日</span><input className="ot-in num" type="date" style={{ width: 130 }} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        <button className="btn btn-def" disabled={q.busy}
          onClick={() => void q.run('correlation', { symbols: listArg(list), lookback_days: Number(days), ...(asOf ? { as_of: asOf } : {}) })}>计算</button>
      </div>
      {!r ? <div className="w-empty">按共同交易日对齐收盘价，计算日收益率之间的相关系数。</div> : (
        <Group title={`日收益相关系数（${r.from} 至 ${r.as_of}，${r.observations} 个交易日）`}>
          <div className="dt-wrap" style={{ maxHeight: 460 }}>
            <table className="dt num rx-corr">
              <thead><tr><th className="l" />{r.names.map((n, i) => <th key={i} title={r.symbols[i]}>{n}</th>)}</tr></thead>
              <tbody>
                {r.matrix.map((row, i) => (
                  <tr key={i}>
                    <td className="l rx-rowh">{r.names[i]}</td>
                    {row.map((v, j) => (
                      <td key={j} style={i === j ? { background: '#F5F5F5', color: '#888' } : corrStyle(v)}
                        title={`${r.names[i]} × ${r.names[j]}：${v === null ? '无法计算（价格没有波动）' : v.toFixed(3)}`}>
                        {v === null ? '--' : v.toFixed(2)}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr className="rx-vol"><td className="l rx-rowh">年化波动率</td>{r.annualized_vol_pct.map((v, i) => <td key={i}>{v.toFixed(1)}%</td>)}</tr>
              </tbody>
            </table>
          </div>
          <div className="rx-scale">
            <span>−1 负相关</span><i style={{ background: 'linear-gradient(90deg, rgba(30,91,198,.78), #fff, rgba(228,57,60,.78))' }} /><span>正相关 +1</span>
          </div>
          <div className="stmt-note">相关系数只描述过去这段时间涨跌是否同步，换一段时间可能完全不同。价格没有波动的股票算不出相关系数，显示为 --。</div>
        </Group>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ 相对轮动 */

interface RrgRes { benchmark: string; items: RrgItem[]; skipped: { symbol: string; reason: string }[] }

function Rotation({ cat }: { cat: Catalog | null }) {
  const fill = useDefaultList()
  const [list, setList] = useState(() => fill())
  const [bench, setBench] = useState('sh000300')
  const [tail, setTail] = useState('6')
  const [days, setDays] = useState('80')
  const [active, setActive] = useState<string | null>(null)
  const q = useQuery<RrgRes>()
  const r = q.data
  const benchName = cat?.benchmarks.find((b) => b.symbol === (r?.benchmark ?? bench))?.name ?? bench
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">股票</span><ListBox value={list} onChange={setList} />
        <span className="w-dim">基准</span>
        <select className="ot-in" style={{ width: 96 }} value={bench} onChange={(e) => setBench(e.target.value)}>
          {(cat?.benchmarks ?? [{ symbol: 'sh000300', name: '沪深300' }]).map((b) => <option key={b.symbol} value={b.symbol}>{b.name}</option>)}
        </select>
        <span className="w-dim">尾迹</span><input className="ot-in num" style={{ width: 40 }} value={tail} onChange={(e) => setTail(e.target.value)} />
        <span className="w-dim">回看交易日</span><input className="ot-in num" style={{ width: 50 }} value={days} onChange={(e) => setDays(e.target.value)} />
        <button className="btn btn-def" disabled={q.busy}
          onClick={() => void q.run('rrg', { symbols: listArg(list), benchmark: bench, tail_length: Number(tail), lookback_days: Number(days) })}>计算</button>
      </div>
      {!r ? <div className="w-empty">把每只股票相对基准的强弱（横轴）和强弱的变化（纵轴）画在一张图上；尾迹从旧到新，圆点是最新一天。</div> : (
        <div className="rx-split wide">
          <Group title={`相对 ${benchName} 的轮动`}>
            <RrgChart items={r.items} active={active} onActive={setActive} />
          </Group>
          <div className="rx-out">
            <table className="dt num">
              <thead><tr><th className="l">股票</th><th className="l">象限</th><th>相对强度</th><th>相对动量</th><th className="l">截止</th></tr></thead>
              <tbody>{r.items.map((it) => {
                const p = it.tail[it.tail.length - 1]
                return (
                  <tr key={it.symbol} className={active === it.symbol ? 'sel' : ''} onMouseEnter={() => setActive(it.symbol)} onMouseLeave={() => setActive(null)}>
                    <td className="l">{it.name}</td><td className="l">{it.quadrant_cn.split(' ')[0]}</td>
                    <td>{p.rs_ratio.toFixed(2)}</td><td>{p.rs_momentum.toFixed(2)}</td><td className="l">{p.date}</td>
                  </tr>
                )
              })}</tbody>
            </table>
            {r.skipped.length > 0 && <div className="stmt-note">未纳入：{r.skipped.map((s) => `${code(s.symbol)}（${s.reason}）`).join('；')}</div>}
            <div className="stmt-note">相对强度、相对动量都以 100 为基准：强度 &gt; 100 表示近期跑赢基准，动量 &gt; 100 表示相对强度还在上升。沿用旧版的计算方法（平滑后的相对价格比与其变化率，做滚动标准化）。</div>
          </div>
        </div>
      )}
    </>
  )
}
