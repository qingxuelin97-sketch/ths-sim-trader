import { useEffect, useState } from 'react'
import { api, fmt } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface Seat { seat: string; buy: number; sell: number; net: number }
interface Entry {
  symbol: string; name: string; board: string; close: number; pct: number; dev_pct: number; amp_pct: number
  turnover_pct: number; amount: number; reasons: string[]; buy_seats: Seat[]; sell_seats: Seat[]; est: boolean; mine: boolean
}
interface Lhb { date: string | null; dates: string[]; entries: Entry[] }

const wan = (v: number) => (Math.abs(v) >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : `${(v / 1e4).toFixed(0)}万`)

function SeatTable({ title, rows, side }: { title: string; rows: Seat[]; side: 'buy' | 'sell' }) {
  return (
    <Group title={title}>
      <table className="dt num">
        <thead><tr><th className="l">营业部 / 交易单元</th><th>买入金额</th><th>卖出金额</th><th>净额</th></tr></thead>
        <tbody>
          {rows.map((s, i) => (
            <tr key={i} className={s.seat.startsWith('本人') || s.seat.includes('（本人') ? 'sel' : ''}>
              <td className="l">{s.seat}</td>
              <td className={side === 'buy' ? 'up' : ''}>{wan(s.buy)}</td>
              <td className={side === 'sell' ? 'down' : ''}>{wan(s.sell)}</td>
              <td className={s.net > 0 ? 'up' : s.net < 0 ? 'down' : ''}>{wan(s.net)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Group>
  )
}

/** 龙虎榜：按交易所公开信息标准上榜（主板偏离值±7%、振幅15%、换手率20%；双创±15%、30%、30%） */
export function LhbWin() {
  const { openStock } = useSim()
  const [data, setData] = useState<Lhb | null>(null)
  const [date, setDate] = useState<string>('')
  const [sel, setSel] = useState<string>('')
  useEffect(() => {
    api.x<Lhb>('lhb', { date }).then((d) => {
      setData(d)
      if (d.entries.length && !d.entries.some((e) => e.symbol === sel)) setSel(d.entries[0].symbol)
    }).catch(() => setData({ date: null, dates: [], entries: [] }))
  }, [date])
  if (!data) return <div className="w-empty">正在加载…</div>
  if (!data.date) return <div className="w-empty">还没有龙虎榜：收盘后（15:00）按交易所标准生成当日榜单。</div>
  const cur = data.entries.find((e) => e.symbol === sel) ?? data.entries[0]
  return (
    <div className="w-stack">
      <div className="rc-head">
        <b>{data.date} 龙虎榜</b>
        <span className="w-dim">共 {data.entries.length} 只</span>
        <span className="rc-fill" />
        <select value={data.date ?? ''} onChange={(e) => setDate(e.target.value)}>
          {data.dates.slice().reverse().map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
      </div>
      <div className="w-cols lhb-cols">
        <div className="w-col">
          <table className="dt num">
            <thead><tr><th className="l">代码</th><th className="l">名称</th><th>收盘</th><th>涨跌幅</th><th>成交额</th><th className="l">上榜原因</th></tr></thead>
            <tbody>
              {data.entries.map((e) => (
                <tr key={e.symbol} className={`open ${e.symbol === cur?.symbol ? 'sel' : ''}`} onClick={() => setSel(e.symbol)} onDoubleClick={() => openStock(e.symbol)}>
                  <td className="l">{e.symbol.slice(2)}</td>
                  <td className="l">{e.name}{e.mine && <span className="tag red">本人上榜</span>}</td>
                  <td>{e.close.toFixed(2)}</td>
                  <td className={e.pct > 0 ? 'up' : e.pct < 0 ? 'down' : ''}>{fmt.pct(e.pct)}</td>
                  <td>{wan(e.amount)}</td>
                  <td className="l dt-msg">{e.reasons[0]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="w-col">
          {cur && (
            <>
              <Group title={`${cur.name}（${cur.symbol.slice(2)}）`} extra={cur.est ? <span className="tag orange">全市场层估算席位</span> : <span className="tag blue">逐账户成交统计</span>}>
                <div className="w-desc">{cur.reasons.join('；')}</div>
                <div className="w-dim">偏离值 {cur.dev_pct.toFixed(2)}% · 振幅 {cur.amp_pct.toFixed(2)}% · 换手率 {cur.turnover_pct.toFixed(2)}%</div>
              </Group>
              <SeatTable title="买入金额最大的前 5 名" rows={cur.buy_seats} side="buy" />
              <SeatTable title="卖出金额最大的前 5 名" rows={cur.sell_seats} side="sell" />
            </>
          )}
        </div>
      </div>
      <div className="w-dim">出处：沪深交易所公开信息规则（主板偏离值、振幅、换手率；创业板 2020 年改革后为涨跌幅 ±15%、振幅 30%、换手率 30%）。北交所口径未核实，按创业板口径。全市场层股票没有逐账户成交，席位按典型集中度估算并已标注。</div>
    </div>
  )
}
