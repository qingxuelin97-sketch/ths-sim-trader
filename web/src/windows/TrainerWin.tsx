import { useEffect, useState } from 'react'
import { api, fmt } from '../api'
import { C } from '../components/charts/canvas'
import { KlineChart, type SubInd } from '../components/charts/Kline'
import { HOLD, LineChart } from '../components/charts/ResearchCharts'
import { Group, Tabs } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV } from '../views/ProDeskView'

/* K 线盲练：从全市场随机抽一段真实日线，隐藏名称和日期；看收盘做决定，下一根开盘成交。
   练习账户和模拟盘的资金、持仓互不影响；遵守 T+1、整手、费用和开盘封板。 */

interface TBar { open: number; high: number; low: number; close: number; volume: number; amount: number; number: number; date?: string }
interface TAction { step: number; action: string; qty: number; price: number | null; fee: number; blocked: string | null }
interface TView {
  session_id: string | null; finished: boolean; step?: number; pattern_focus?: string; cash?: number; position?: number
  equity?: number; fees?: number; return_pct?: number; benchmark_pct?: number; excess_pct?: number; max_drawdown_pct?: number
  remaining?: number; board?: string; actions?: TAction[]; bars?: TBar[]; symbol?: string; name?: string; curve?: number[]
}
interface THist {
  session_id: string; step: number; pattern_focus: string; return_pct: number; benchmark_pct: number; excess_pct: number
  max_drawdown_pct: number; symbol: string; name: string; fees: number; equity: number
}

const FOCUS: [string, string][] = [
  ['ANY', '随机'], ['GOLDEN_PIT', '黄金坑（深跌后企稳）'], ['BREAKOUT_RETEST', '突破回踩'],
  ['TREND_MARKUP', '主升浪'], ['HIGH_DISTRIBUTION', '高位放量滞涨'],
]
const FOCUS_CN = Object.fromEntries(FOCUS)
const ACT_CN: Record<string, string> = { buy: '买入', sell: '卖出', hold: '观望' }
const BOARD_CN: Record<string, string> = { MAIN: '主板', ST: '风险警示', STAR: '科创板', CHINEXT: '创业板', BSE: '北交所' }
const sgn = (v: number | undefined) => (v === undefined ? '' : v > 0 ? 'up' : v < 0 ? 'down' : '')

export function TrainerWin({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const t = tab === 'history' ? 'history' : 'play'
  return (
    <div className="w-stack">
      <Tabs<'play' | 'history'> value={t} onChange={onTab} tabs={[['play', '盲练'], ['history', '历史成绩']]} />
      {t === 'play' ? <Play /> : <History />}
    </div>
  )
}

function Play() {
  const { account, alert, sym } = useSim()
  const role = account?.role
  const [v, setV] = useState<TView | null>(null)
  const [busy, setBusy] = useState(false)
  const [steps, setSteps] = useState('20')
  const [context, setContext] = useState('40')
  const [focus, setFocus] = useState('ANY')
  const [cash, setCash] = useState('1000000')
  const [useCur, setUseCur] = useState(false)
  const [sub, setSub] = useState<SubInd>('MACD')
  useEffect(() => { api.x<TView>('trainer', { role }).then(setV).catch(() => {}) }, [role])
  const call = async (body: Record<string, unknown>) => {
    setBusy(true)
    try {
      setV(await api.x<TView>('trainer', { role, ...body }, true))
    } catch (e: any) {
      await alert(<><div>操作失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { title: '提示', icon: 'error' })
    } finally {
      setBusy(false)
    }
  }
  const start = () => call({
    action: 'start', steps: Number(steps), context: Number(context), pattern_focus: focus, initial_cash: Number(cash),
    ...(useCur && /^(sh|sz|bj)\d{6}$/.test(sym) ? { symbol: sym } : {}),
  })
  const act = (action: string, fraction = 1) => v?.session_id && call({ action, session_id: v.session_id, step: v.step, fraction })
  const live = !!v?.session_id && !v.finished
  const total = (v?.step ?? 0) + (v?.remaining ?? 0)
  const bars = (v?.bars ?? []).map((b) => ({
    date: b.date ?? `第${b.number}根`, open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume, amount: b.amount,
  }))
  const pos = v?.position ?? 0
  const title = !v?.session_id ? 'K 线盲练' : v.finished
    ? <span>揭晓：<b>{v.name} {v.symbol?.slice(2)}</b>　{v.bars?.[0]?.date} 至 {v.bars?.[v.bars.length - 1]?.date}</span>
    : <span>盲练 · 第 <b>{v.step}</b> / {total} 步 · {FOCUS_CN[v.pattern_focus ?? 'ANY']} · {BOARD_CN[v.board ?? ''] ?? v.board}</span>
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">练习长度</span>
        <select className="ot-in" style={{ width: 70 }} value={steps} onChange={(e) => setSteps(e.target.value)} disabled={live}>
          {[10, 20, 30, 40, 60].map((n) => <option key={n} value={n}>{n} 根</option>)}
        </select>
        <span className="w-dim">先看</span>
        <select className="ot-in" style={{ width: 70 }} value={context} onChange={(e) => setContext(e.target.value)} disabled={live}>
          {[30, 40, 60, 80, 100].map((n) => <option key={n} value={n}>{n} 根</option>)}
        </select>
        <span className="w-dim">形态</span>
        <select className="ot-in" style={{ width: 150 }} value={focus} onChange={(e) => setFocus(e.target.value)} disabled={live}>
          {FOCUS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <span className="w-dim">资金</span>
        <select className="ot-in" style={{ width: 92 }} value={cash} onChange={(e) => setCash(e.target.value)} disabled={live}>
          {['100000', '1000000', '10000000'].map((n) => <option key={n} value={n}>{fmt.big(Number(n), 0)}</option>)}
        </select>
        <label className="w-dim"><input type="checkbox" checked={useCur} onChange={(e) => setUseCur(e.target.checked)} disabled={live} /> 用当前股票（不再盲）</label>
        <button className="btn btn-def" disabled={busy || live} onClick={() => void start()}>{v?.finished ? '再来一局' : '开始练习'}</button>
        {live && <span className="w-dim">本局结束后才能开始新的一局</span>}
      </div>
      {!v?.session_id ? (
        <div className="w-empty">
          从沪深京全部 A 股里随机抽一段真实日线，隐藏股票名称和日期。看完已出现的 K 线做决定，下一根开盘价成交；
          练完揭晓是哪只股票、哪段时间。练习账户和模拟盘互不影响。
        </div>
      ) : (
        <div className="tr-main">
          <div className="tr-chart">
            <KlineChart key={v.session_id} bars={bars} period="day" title={title} sub={sub} volDiv={100} />
            <div className="sp-tabs">
              <span className="sp-sub">
                <span className="sp-sub-l">副图</span>
                {(['MACD', 'KDJ'] as SubInd[]).map((x) => (
                  <button key={x} className={`sp-tab ${sub === x ? 'on' : ''}`} onClick={() => setSub(x)}>{x}</button>
                ))}
              </span>
            </div>
          </div>
          <div className="tr-side">
            <KV cols={2} items={[
              ['总资产', fmt.cash(v.equity)], ['收益率', fmt.pct(v.return_pct), sgn(v.return_pct)],
              ['同期涨幅', fmt.pct(v.benchmark_pct), sgn(v.benchmark_pct)], ['超额', fmt.pct(v.excess_pct), sgn(v.excess_pct)],
              ['可用资金', fmt.cash(v.cash)], ['持仓（股）', fmt.int(pos)],
              ['最大回撤', fmt.pp(v.max_drawdown_pct)], ['手续费', fmt.cash(v.fees)],
            ]} />
            {live ? (
              <div className="tr-acts">
                <div className="tr-row">
                  <button className="btn btn-red" disabled={busy} onClick={() => void act('buy', 1)}>全仓买入</button>
                  <button className="btn btn-red" disabled={busy} onClick={() => void act('buy', 0.5)}>半仓买入</button>
                  <button className="btn btn-red" disabled={busy} onClick={() => void act('buy', 1 / 3)}>1/3 仓买入</button>
                </div>
                <div className="tr-row">
                  <button className="btn btn-blue" disabled={busy || !pos} onClick={() => void act('sell', 1)}>全部卖出</button>
                  <button className="btn btn-blue" disabled={busy || !pos} onClick={() => void act('sell', 0.5)}>卖出一半</button>
                  <button className="btn" disabled={busy} onClick={() => void act('hold')}>观望（下一根）</button>
                </div>
                <button className="btn" disabled={busy} onClick={() => void act('finish')}>提前结束并揭晓</button>
                <div className="stmt-note">
                  按下按钮 = 今天收盘后下单，下一根 K 线开盘价成交，然后显示下一根。今天买的明天才能卖（T+1）；
                  开盘就封涨停买不进、封跌停卖不出；按真实费用扣费。
                </div>
              </div>
            ) : (
              <div className="tr-acts">
                <div className={`note ${(v.excess_pct ?? 0) >= 0 ? '' : 'red'}`}>
                  本局 {fmt.pct(v.return_pct)}，同期这只股票 {fmt.pct(v.benchmark_pct)}，
                  {(v.excess_pct ?? 0) >= 0 ? `跑赢 ${fmt.pp(v.excess_pct)}` : `跑输 ${fmt.pp(-(v.excess_pct ?? 0))}`}。
                </div>
                {!!v.curve?.length && <Result v={v} />}
              </div>
            )}
          </div>
        </div>
      )}
      {!!v?.actions?.length && (
        <Group title={`操作记录（${v.actions.length}）`}>
          <div className="dt-wrap" style={{ maxHeight: 150 }}>
            <table className="dt num">
              <thead><tr><th>步</th><th className="l">操作</th><th>数量</th><th>成交价</th><th>费用</th><th className="l">说明</th></tr></thead>
              <tbody>{[...v.actions].reverse().map((a) => (
                <tr key={a.step}>
                  <td>{a.step}</td><td className={`l ${a.action === 'buy' ? 'up' : a.action === 'sell' ? 'down' : ''}`}>{ACT_CN[a.action] ?? a.action}</td>
                  <td>{a.qty ? fmt.int(a.qty) : '--'}</td><td>{a.price === null ? '--' : fmt.p(a.price)}</td><td>{a.fee ? fmt.cash(a.fee) : '--'}</td>
                  <td className="l dt-msg">{a.blocked ?? (a.action !== 'hold' && !a.qty ? '数量不足一手' : '')}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Group>
      )}
    </>
  )
}

/** 揭晓后的净值对比：练习账户 vs 一开始就满仓持有 */
function Result({ v }: { v: TView }) {
  const curve = v.curve ?? []
  const bars = v.bars ?? []
  const start = bars.length - curve.length
  if (start < 0 || !curve.length) return null
  const base = bars[start].close
  const labels = bars.slice(start).map((b) => b.date ?? `第${b.number}根`)
  return (
    <LineChart label="练习账户与满仓持有的净值对比" labels={labels} height={190} width={300}
      series={[
        { key: 'a', name: '你的账户', color: C.blue, values: curve },
        { key: 'h', name: '满仓持有', color: HOLD, values: bars.slice(start).map((b) => (curve[0] * b.close) / base), width: 1.5 },
      ]} />
  )
}

function History() {
  const { account } = useSim()
  const [h, setH] = useState<THist[] | null>(null)
  useEffect(() => { api.x<{ history: THist[] }>('trainer', { role: account?.role, action: 'history' }).then((r) => setH(r.history)).catch(() => setH([])) }, [account?.role])
  if (!h) return <div className="w-empty">正在读取…</div>
  const n = h.length
  const win = h.filter((x) => x.excess_pct > 0).length
  const avg = n ? h.reduce((s, x) => s + x.excess_pct, 0) / n : 0
  return (
    <>
      <KV cols={4} items={[
        ['练习局数', `${n}`], ['跑赢同期的局数', `${win}（${n ? ((win / n) * 100).toFixed(0) : 0}%）`],
        ['平均超额', fmt.pct(avg), sgn(avg)], ['最好一局', n ? fmt.pct(Math.max(...h.map((x) => x.excess_pct))) : '--'],
      ]} />
      <Group title="历史成绩（当前身份）">
        <div className="dt-wrap" style={{ maxHeight: 460 }}>
          <table className="dt num">
            <thead><tr><th className="l">股票</th><th className="l">形态</th><th>步数</th><th>收益率</th><th>同期涨幅</th><th>超额</th><th>最大回撤</th><th>手续费</th></tr></thead>
            <tbody>{h.map((x) => (
              <tr key={x.session_id}>
                <td className="l">{x.name} {x.symbol.slice(2)}</td><td className="l">{FOCUS_CN[x.pattern_focus] ?? x.pattern_focus}</td><td>{x.step}</td>
                <td className={sgn(x.return_pct)}>{fmt.pct(x.return_pct)}</td><td className={sgn(x.benchmark_pct)}>{fmt.pct(x.benchmark_pct)}</td>
                <td className={sgn(x.excess_pct)}>{fmt.pct(x.excess_pct)}</td><td>{fmt.pp(x.max_drawdown_pct)}</td><td>{fmt.cash(x.fees)}</td>
              </tr>
            ))}</tbody>
          </table>
          {n === 0 && <div className="dt-empty">还没有练完的局</div>}
        </div>
      </Group>
    </>
  )
}
