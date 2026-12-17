import { useSim } from '../store'

/** 短线精灵：全市场异动（时间 / 股票 / 异动类型 / 数值），双击打开个股 */
export function ShortLine() {
  const { reg, openStock } = useSim()
  const alerts = reg?.alerts ?? []
  return (
    <div className="sl">
      <table className="dt num">
        <thead><tr><th className="l">时间</th><th className="l">名称</th><th className="l">异动</th><th>数值</th></tr></thead>
        <tbody>
          {alerts.map((a, i) => {
            const down = /跌|砸|卖|空|低/.test(a.kind)
            return (
              <tr key={i} onDoubleClick={() => openStock(a.symbol)} title="双击打开个股">
                <td className="l">{a.time}</td>
                <td className="l">{a.name}</td>
                <td className={`l ${down ? 'down' : 'up'}`}>{a.kind}</td>
                <td className={down ? 'down' : 'up'}>{a.value}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {alerts.length === 0 && <div className="dt-empty">暂无异动。连续竞价开始后，这里实时列出大笔买卖、快速拉升、封涨停等异动。</div>}
    </div>
  )
}
