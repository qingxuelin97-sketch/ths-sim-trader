import { useEffect, useState } from 'react'
import { api } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface Stake {
  symbol: string; name: string; held: number; total_shares: number; ratio_pct: number; next_5_pct: number
  shares_to_next_5: number; is_5pct_holder: boolean; ban_active: boolean; ban_until_day: number; short_swing_gain: number
}
interface Rec { date: string; time: string; symbol: string; name: string; kind: string; ratio?: number; touched?: number; side?: string; rule: string; gain?: number; account?: string }
interface Ann { date: string; symbol: string; name: string; kind: string; detail: string; basis?: string }

/** 权益披露：本人及一致行动账户的合计持股、举牌刻度、禁买卖期、短线交易；全市场公告 */
export function DiscloseWin() {
  const { openStock, sym } = useSim()
  const [d, setD] = useState<{ items: Rec[]; stakes: Stake[] } | null>(null)
  const [ann, setAnn] = useState<Ann[]>([])
  const [onlySym, setOnlySym] = useState(false)
  useEffect(() => {
    const load = () => {
      api.x('disclosures').then(setD).catch(() => {})
      api.x<Ann[]>('announcements', { symbol: onlySym ? sym : '', limit: 80 }).then(setAnn).catch(() => {})
    }
    load()
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [onlySym, sym])
  if (!d) return <div className="w-empty">正在加载…</div>
  return (
    <div className="w-stack">
      <Group title="本人合计持股（全部身份账户 = 一致行动人）" extra={<span className="w-dim">证券法第六十三条 · 法律适用意见第19号（触及 5%、1% 整数倍）</span>}>
        <table className="dt num">
          <thead><tr><th className="l">股票</th><th>合计持股</th><th>占总股本</th><th>下一 5% 刻度</th><th>还差</th><th className="c">状态</th><th>短线交易被收回</th></tr></thead>
          <tbody>
            {d.stakes.length === 0 && <tr><td colSpan={7} className="c w-dim">暂无 A 股持仓</td></tr>}
            {d.stakes.map((s) => (
              <tr key={s.symbol} className="open" onDoubleClick={() => openStock(s.symbol)}>
                <td className="l">{s.name} <span className="w-dim">{s.symbol.slice(2)}</span></td>
                <td>{s.held.toLocaleString()}</td>
                <td className={s.ratio_pct >= 4 ? 'warn-t' : ''}>{s.ratio_pct.toFixed(3)}%</td>
                <td>{s.next_5_pct.toFixed(0)}%</td>
                <td>{s.shares_to_next_5.toLocaleString()}</td>
                <td className="c">{s.ban_active ? <span className="tag red">禁止买卖期</span> : s.is_5pct_holder ? <span className="tag orange">5%以上股东</span> : <span className="tag green">正常</span>}</td>
                <td>{s.short_swing_gain ? s.short_swing_gain.toLocaleString() : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Group>
      <Group title="权益变动与短线交易记录">
        <table className="dt num">
          <thead><tr><th className="l">日期</th><th className="l">时间</th><th className="l">股票</th><th className="l">事项</th><th>持股比例</th><th className="l">规则</th></tr></thead>
          <tbody>
            {d.items.length === 0 && <tr><td colSpan={6} className="c w-dim">暂无记录</td></tr>}
            {d.items.map((r, i) => (
              <tr key={i}>
                <td className="l">{r.date}</td><td className="l">{r.time}</td>
                <td className="l">{r.name}</td>
                <td className="l"><b>{r.kind}</b>{r.gain ? `（${r.gain.toLocaleString()} 元）` : ''}</td>
                <td>{r.ratio !== undefined ? `${r.ratio.toFixed(2)}%` : '—'}</td>
                <td className="l dt-msg wrap">{r.rule}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Group>
      <Group title="公告（异常波动、严重异常波动、关注函、权益变动、融资监控、龙虎榜）" extra={
        <label className="chk"><input type="checkbox" checked={onlySym} onChange={(e) => setOnlySym(e.target.checked)} />只看当前股票</label>}>
        <table className="dt num">
          <thead><tr><th className="l">日期</th><th className="l">股票</th><th className="l">类别</th><th className="l">内容</th></tr></thead>
          <tbody>
            {ann.length === 0 && <tr><td colSpan={4} className="c w-dim">暂无公告</td></tr>}
            {ann.map((a, i) => (
              <tr key={i} className="open" onDoubleClick={() => openStock(a.symbol)}>
                <td className="l">{a.date}</td><td className="l">{a.name}</td>
                <td className="l"><b>{a.kind}</b></td>
                <td className="l dt-msg wrap">{a.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Group>
    </div>
  )
}
