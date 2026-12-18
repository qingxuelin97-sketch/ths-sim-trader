import { useEffect, useState } from 'react'
import { api } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface Wall { side: string; level: number; price: number; qty: number; amount: number; x_median: number; largest_order: number; age_sec: number }
interface Absorb { side: string; price: number; traded: number; shown: number; x_shown: number }
interface Radar {
  symbol: string; name: string; time: string; walls: Wall[]; absorption: Absorb[]
  cvd: { window_min: number; buy: number; sell: number; ratio: number; price_move_pct: number; divergence: string; divergence_cn: string }
  big_trades: { count: number; net_amount: number; threshold: number }
  events: { time: string; kind: string; text: string }[]
  guess: { label: string; why: string }[]
  holders: { holders_count?: number; date?: string; change_pct?: number | null }
  note: string
}

const wan = (v: number) => (Math.abs(v) >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : `${(v / 1e4).toFixed(0)}万`)
const lots = (q: number) => `${Math.round(q / 100).toLocaleString()}手`

/** 盘口雷达：只用公开盘口（十档、逐笔委托）、逐笔成交与 F10 推断主力手法（旧版战术诊断接回） */
export function RadarWin() {
  const { sym } = useSim()
  const [d, setD] = useState<Radar | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    let live = true
    const load = () => api.x<Radar>('radar', { symbol: sym }).then((r) => { if (live) { setD(r); setErr('') } })
      .catch((e) => { if (live) setErr(e?.message ?? String(e)) })
    load()
    const t = setInterval(load, 2000)
    return () => { live = false; clearInterval(t) }
  }, [sym])
  if (err) return <div className="w-empty">{err}</div>
  if (!d) return <div className="w-empty">正在加载…</div>
  const hc = d.holders
  return (
    <div className="w-stack">
      <div className="rc-head">
        <b>{d.name}</b><span className="w-dim">{d.symbol.slice(2)} · {d.time}</span>
        <span className="rc-fill" />
        <span className="w-dim">{d.note}</span>
      </div>
      <Group title="盘口判断（推断）">
        <table className="dt">
          <tbody>
            {d.guess.map((g, i) => (
              <tr key={i}><td className="l"><b className={g.label.includes('派发') || g.label.includes('诱多') ? 'down' : g.label.startsWith('疑似') ? 'up' : ''}>{g.label}</b></td><td className="l dt-msg">{g.why}</td></tr>
            ))}
          </tbody>
        </table>
      </Group>
      <div className="w-cols">
        <Group title="大单墙（某档 ≥ 十档中位数 4 倍、≥ 前五档中位数 3 倍，且 ≥ 30 万元）">
          <table className="dt num">
            <thead><tr><th className="l">方向</th><th>档位</th><th>价格</th><th>挂单</th><th>金额</th><th>倍数</th><th>最大单笔</th><th>挂了</th></tr></thead>
            <tbody>
              {d.walls.length === 0 && <tr><td className="l w-dim" colSpan={8}>暂无</td></tr>}
              {d.walls.map((w, i) => (
                <tr key={i}>
                  <td className={`l ${w.side === '买' ? 'up' : 'down'}`}>{w.side}{w.level}</td><td>{w.level}</td><td>{w.price.toFixed(2)}</td>
                  <td>{lots(w.qty)}</td><td>{wan(w.amount)}</td><td>{w.x_median}×</td><td>{lots(w.largest_order)}</td>
                  <td>{w.age_sec >= 60 ? `${Math.round(w.age_sec / 60)}分` : `${w.age_sec}秒`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Group>
        <Group title={`主动买卖差 CVD（近 ${d.cvd.window_min} 分钟，最长 30 分钟）`}>
          <table className="ip-kv num">
            <tbody>
              <tr><td className="g-k">主动买入</td><td className="up">{lots(d.cvd.buy)}</td></tr>
              <tr><td className="g-k">主动卖出</td><td className="down">{lots(d.cvd.sell)}</td></tr>
              <tr><td className="g-k">买卖差占比</td><td className={d.cvd.ratio > 0 ? 'up' : d.cvd.ratio < 0 ? 'down' : ''}>{(d.cvd.ratio * 100).toFixed(1)}%</td></tr>
              <tr><td className="g-k">同期涨跌</td><td className={d.cvd.price_move_pct > 0 ? 'up' : d.cvd.price_move_pct < 0 ? 'down' : ''}>{d.cvd.price_move_pct.toFixed(2)}%</td></tr>
              <tr><td className="g-k">量价关系</td><td>{d.cvd.divergence_cn}</td></tr>
              <tr><td className="g-k">超大单（10分钟）</td><td>{d.big_trades.count} 笔，净额 <span className={d.big_trades.net_amount > 0 ? 'up' : d.big_trades.net_amount < 0 ? 'down' : ''}>{wan(d.big_trades.net_amount)}</span></td></tr>
              {hc.holders_count ? <tr><td className="g-k">股东户数</td><td>{(hc.holders_count / 1e4).toFixed(2)}万（{hc.date}{hc.change_pct != null ? `，较上期 ${hc.change_pct > 0 ? '+' : ''}${hc.change_pct.toFixed(1)}%` : ''}）</td></tr> : null}
            </tbody>
          </table>
        </Group>
      </div>
      <div className="w-cols">
        <Group title="持续承接 / 持续出货（5 分钟内成交 ≥ 显示量 3 倍，疑似冰山单）">
          <table className="dt num">
            <thead><tr><th className="l">位置</th><th>价格</th><th>5分钟成交</th><th>当前显示</th><th>倍数</th></tr></thead>
            <tbody>
              {d.absorption.length === 0 && <tr><td className="l w-dim" colSpan={5}>暂无</td></tr>}
              {d.absorption.map((a, i) => (
                <tr key={i}><td className={`l ${a.side.startsWith('买') ? 'up' : 'down'}`}>{a.side}</td><td>{a.price.toFixed(2)}</td><td>{lots(a.traded)}</td><td>{lots(a.shown)}</td><td>{a.x_shown}×</td></tr>
              ))}
            </tbody>
          </table>
        </Group>
        <Group title="闪撤记录（大单墙挂出后很快撤掉、几乎没有成交）">
          <table className="dt">
            <tbody>
              {d.events.length === 0 && <tr><td className="l w-dim">暂无</td></tr>}
              {d.events.map((e, i) => <tr key={i}><td className="l num">{e.time}</td><td className="l dt-msg">{e.text}</td></tr>)}
            </tbody>
          </table>
        </Group>
      </div>
    </div>
  )
}

interface HRow { symbol: string; code: string; name: string; board: string; price: number; pct: number; vol_ratio: number; score: number; stage: string; signals: string[]; full_sim: boolean }

/** 主力跟庄猎手：全市场按公开信息打分（日 K 形态、量比、龙虎榜席位、盘口），旧版竞技场 AI 的扫描逻辑 */
export function HunterWin() {
  const { openStock } = useSim()
  const [d, setD] = useState<{ rows: HRow[]; time: string; note: string } | null>(null)
  useEffect(() => {
    let live = true
    const load = () => api.x<{ rows: HRow[]; time: string; note: string }>('hunter', { limit: 80 }).then((r) => { if (live) setD(r) }).catch(() => {})
    load()
    const t = setInterval(load, 5000)
    return () => { live = false; clearInterval(t) }
  }, [])
  if (!d) return <div className="w-empty">正在扫描全市场…</div>
  return (
    <div className="w-stack">
      <div className="rc-head"><b>主力跟庄猎手</b><span className="w-dim">{d.time}</span><span className="rc-fill" /><span className="w-dim">{d.note}</span></div>
      <table className="dt num">
        <thead><tr><th className="l">代码</th><th className="l">名称</th><th>现价</th><th>涨幅</th><th>量比</th><th>评分</th><th className="l">判断</th><th className="l">依据（公开信息）</th></tr></thead>
        <tbody>
          {d.rows.length === 0 && <tr><td className="l w-dim" colSpan={8}>暂无信号（开盘半小时后量比才计入）</td></tr>}
          {d.rows.map((r) => (
            <tr key={r.symbol} className="clickable" onDoubleClick={() => openStock(r.symbol)} title="双击打开个股">
              <td className="l">{r.code}</td><td className="l">{r.name}</td>
              <td>{r.price.toFixed(2)}</td>
              <td className={r.pct > 0 ? 'up' : r.pct < 0 ? 'down' : ''}>{r.pct > 0 ? '+' : ''}{r.pct.toFixed(2)}%</td>
              <td>{r.vol_ratio.toFixed(2)}</td>
              <td className={r.score > 0 ? 'up' : r.score < 0 ? 'down' : ''}>{r.score > 0 ? '+' : ''}{r.score.toFixed(1)}</td>
              <td className={`l ${r.stage === '疑似派发' ? 'down' : r.stage === '观察' ? '' : 'up'}`}>{r.stage}</td>
              <td className="l dt-msg">{r.signals.join('；')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
