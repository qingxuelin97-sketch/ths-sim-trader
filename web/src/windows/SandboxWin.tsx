import { useEffect, useState } from 'react'
import { api } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface Camp {
  symbol: string; name: string; stage: string; stage_cn: string; day_in_stage: number; stage_days: number; days: number
  shares: number; hold_pct: number; avg_cost: number; cash: number; counterplay: string; start_date: string
  play?: string; play_phase?: string
}
interface MF { sandbox: boolean; note: string; campaigns?: Camp[]; log?: { date: string; name: string; msg: string }[]; stages?: Record<string, string>; tactics?: Record<string, string> }

/** 主力沙盒（上帝视角）+ 导演台：默认关闭；打开后可看 AI 主力的阶段、成本、仓位并强制切换阶段 */
export function SandboxWin() {
  const { sym, confirm, toast, alert } = useSim()
  const [d, setD] = useState<MF | null>(null)
  const [stage, setStage] = useState('TREND_MARKUP')
  const [tactic, setTactic] = useState('PRESS_ACCUMULATE')
  const load = () => api.x<MF>('mainforce').then(setD).catch(() => {})
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t) }, [])
  const act = async (args: Record<string, unknown>, ok: string) => {
    try {
      setD(await api.x<MF>('sandbox', args, true))
      toast('ok', ok, '')
    } catch (e: any) {
      await alert(<><div>操作失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    }
  }
  const enable = async () => {
    if (await confirm(<div>打开沙盒后可以看到 AI 主力的阶段、成本和仓位——这是<b>上帝视角</b>，真实市场里看不到。<br />确认打开？</div>, { title: '主力沙盒', icon: 'warn' })) {
      act({ action: 'enable' }, '沙盒已打开（上帝视角）')
    }
  }
  if (!d) return <div className="w-empty">正在加载…</div>
  if (!d.sandbox) {
    return (
      <div className="w-stack">
        <Group title="主力沙盒（上帝视角）">
          <div className="w-desc">{d.note}</div>
          <div className="w-desc">AI 主力按「股票 × 交易日」决定是否在场（小盘股更常见），资金有限、守 T+1、受同样的异常交易监控，阶段为：吸筹 → 洗盘 → 突破 → 主升 → 派发 → 出清。它看不到你的持仓，只会根据龙虎榜等公开信息对跟风资金做反制。</div>
          <div className="btn-row"><button className="btn btn-def" onClick={enable}>打开沙盒（上帝视角）</button></div>
        </Group>
      </div>
    )
  }
  return (
    <div className="w-stack">
      <div className="rc-head">
        <span className="tag red">上帝视角</span>
        <span className="w-dim">真实市场中看不到下列信息</span>
        <span className="rc-fill" />
        <button className="btn" onClick={() => act({ action: 'disable' }, '沙盒已关闭')}>关闭沙盒</button>
      </div>
      <Group title="导演台" extra={<span className="w-dim">当前股票 {sym}</span>}>
        <div className="btn-row">
          <select value={stage} onChange={(e) => setStage(e.target.value)}>
            {Object.entries(d.stages ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button className="btn btn-def" onClick={() => act({ action: 'force_stage', symbol: sym, stage }, '已切换主力阶段')}>对当前股票切换阶段</button>
          <button className="btn" onClick={() => act({ action: 'start', symbol: sym }, '已在当前股票安排 AI 主力')}>在当前股票安排主力</button>
        </div>
        <div className="btn-row">
          <select value={tactic} onChange={(e) => setTactic(e.target.value)}>
            {Object.entries(d.tactics ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button className="btn btn-def" onClick={() => act({ action: 'tactic', symbol: sym, tactic }, '已发动盘口战术')}>对当前股票发动盘口战术</button>
          <span className="w-dim">挂出的墙是真实委托，会被成交；撤单同样受异常交易监控</span>
        </div>
      </Group>
      <Group title={`在场的 AI 主力（${d.campaigns?.length ?? 0}）`}>
        <table className="dt num">
          <thead><tr><th className="l">股票</th><th className="l">阶段</th><th>阶段天数</th><th>坐庄天数</th><th>持股</th><th>占总股本</th><th>成本</th><th>可用资金</th><th className="l">盘口战术</th><th className="l">反制</th></tr></thead>
          <tbody>
            {(d.campaigns ?? []).map((c) => (
              <tr key={c.symbol}>
                <td className="l">{c.name}</td><td className="l">{c.stage_cn}</td>
                <td>{c.day_in_stage}/{c.stage_days}</td><td>{c.days}</td>
                <td>{c.shares.toLocaleString()}</td><td>{c.hold_pct.toFixed(2)}%</td>
                <td>{c.avg_cost ? c.avg_cost.toFixed(2) : '—'}</td><td>{(c.cash / 1e4).toFixed(0)}万</td>
                <td className="l dt-msg">{c.play ? `${c.play} · ${c.play_phase}` : '—'}</td>
                <td className="l dt-msg">{c.counterplay || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Group>
      <Group title="主力日志">
        <table className="dt">
          <tbody>
            {(d.log ?? []).map((l, i) => <tr key={i}><td className="l">{l.date}</td><td className="l">{l.name}</td><td className="l dt-msg">{l.msg}</td></tr>)}
          </tbody>
        </table>
      </Group>
    </div>
  )
}
