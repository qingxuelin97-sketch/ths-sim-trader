import { fmt, sgn } from '../api'
import { useSim } from '../store'

const IDX: [string, string][] = [
  ['sh000001', '上证'], ['sz399001', '深证'], ['sz399006', '创业'], ['sh000688', '科创'], ['bj899050', '北证'],
  ['sh000300', '沪深300'], ['usNDX', '纳指'], ['usSPX', '标普'],
]

/** 底部状态栏：指数 / 涨跌家数 / 涨跌停 / 成交额 / 时间 / 连接 */
export function StatusBar() {
  const { status, breadth, conn } = useSim()
  const idx = new Map((status?.indices ?? []).map((i) => [i.symbol, i]))
  return (
    <div className="statusbar num">
      {IDX.map(([s, n], k) => {
        const i = idx.get(s)
        if (!i) return null
        const c = sgn(i.pct)
        return (
          <span key={s} className={`st-i ${k >= 7 ? 'st-opt2' : k >= 5 ? 'st-opt1' : ''}`}>
            <span className="st-n">{n}</span>
            <b className={c}>{i.last.toFixed(2)}</b>
            <span className={c}>{fmt.chg(i.change)}</span>
            <span className={c}>{fmt.pct(i.pct)}</span>
          </span>
        )
      })}
      <span className="st-i">
        <span className="st-n">涨</span><b className="up">{breadth ? breadth.up : '--'}</b>
        <span className="st-n">平</span><b className="flat">{breadth ? breadth.flat : '--'}</b>
        <span className="st-n">跌</span><b className="down">{breadth ? breadth.down : '--'}</b>
      </span>
      <span className="st-i">
        <span className="st-n">涨停</span><b className="up">{breadth ? breadth.limit_up : '--'}</b>
        <span className="st-n">跌停</span><b className="down">{breadth ? breadth.limit_down : '--'}</b>
      </span>
      <span className="st-i">
        <span className="st-n">成交额</span><b>{breadth ? fmt.big(breadth.amount) : '--'}</b>
      </span>
      <span className="st-fill" />
      <span className="st-i st-time">
        <b>{status?.time ?? '--:--:--'}</b>
        <span>{status?.phase_cn ?? ''}</span>
        {status?.session_regime_cn && status.phase === 'CONTINUOUS' && <span className="st-n st-regime">{status.session_regime_cn}</span>}
        {status?.paused && <span className="st-pause">暂停</span>}
        {status && status.speed !== 1 && !status.paused && <span className="st-n">{status.speed}×</span>}
      </span>
      <span className="st-i st-conn" title={conn ? '行情连接正常' : '行情连接断开，正在重连…'}>
        <i className={`st-dot ${conn ? 'ok' : 'bad'}`} />
        {conn ? '已连接' : '未连接'}
      </span>
    </div>
  )
}
