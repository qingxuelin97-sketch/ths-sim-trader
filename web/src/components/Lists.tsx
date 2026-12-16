import { fmt } from '../api'
import type { ListRow } from '../types'

export function Watchlist({ rows, active, onPick }: { rows: ListRow[]; active: string; onPick: (s: string) => void }) {
  return (
    <div className="side">
      <div className="hd">自选股</div>
      <div className="wl num">
        <table>
          <thead><tr><th>名称</th><th>涨幅%</th><th>现价</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.symbol} className={r.symbol === active ? 'sel' : ''} onClick={() => onPick(r.symbol)}>
                <td><span className="nm">{r.name}</span></td>
                <td className={fmt.cls(r.price, r.prev_close)}>{r.suspended ? '停牌' : fmt.pct(r.pct)}</td>
                <td className={fmt.cls(r.price, r.prev_close)}>{fmt.p(r.price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** 报价列表（沪深京A 行情表） */
export function QuoteList({ rows, active, onPick, onOpen }: {
  rows: ListRow[]; active: string; onPick: (s: string) => void; onOpen: (s: string) => void
}) {
  return (
    <div className="qlist num">
      <table className="qtable">
        <thead>
          <tr>
            <th className="l">序</th><th className="l">代码</th><th className="l">名称</th><th>涨幅%</th><th>现价</th><th>涨跌</th>
            <th>买价</th><th>卖价</th><th>总手</th><th>金额</th><th>涨速%</th><th>换手%</th><th>量比</th><th>振幅%</th>
            <th>今开</th><th>最高</th><th>最低</th><th>昨收</th><th className="l">板块</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const c = fmt.cls(r.price, r.prev_close)
            return (
              <tr key={r.symbol} className={r.symbol === active ? 'sel' : ''} onClick={() => onPick(r.symbol)} onDoubleClick={() => onOpen(r.symbol)}>
                <td className="l dim">{i + 1}</td>
                <td className="l code">{r.code}</td>
                <td className="l nm">{r.name}{r.sealed_up ? <span className="up"> 封</span> : r.sealed_dn ? <span className="down"> 封</span> : null}</td>
                <td className={c}>{r.suspended ? '停牌' : fmt.pct(r.pct)}</td>
                <td className={c}>{fmt.p(r.price)}</td>
                <td className={c}>{r.change.toFixed(2)}</td>
                <td className={fmt.cls(r.bid1 ?? r.prev_close, r.prev_close)}>{fmt.p(r.bid1)}</td>
                <td className={fmt.cls(r.ask1 ?? r.prev_close, r.prev_close)}>{fmt.p(r.ask1)}</td>
                <td className="yellow">{fmt.vol(r.volume)}</td>
                <td className="cyan">{fmt.amt(r.amount)}</td>
                <td className={r.speed5 > 0 ? 'up' : r.speed5 < 0 ? 'down' : 'flat'}>{r.speed5.toFixed(2)}</td>
                <td className="flat">{r.turnover.toFixed(2)}</td>
                <td className="flat">{r.vol_ratio.toFixed(2)}</td>
                <td className="flat">{r.amplitude.toFixed(2)}</td>
                <td className={fmt.cls(r.open ?? r.prev_close, r.prev_close)}>{fmt.p(r.open)}</td>
                <td className={fmt.cls(r.high ?? r.prev_close, r.prev_close)}>{fmt.p(r.high)}</td>
                <td className={fmt.cls(r.low ?? r.prev_close, r.prev_close)}>{fmt.p(r.low)}</td>
                <td className="flat">{fmt.p(r.prev_close)}</td>
                <td className="l label">{r.board_cn}·{r.sector}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
