import { useEffect, useState } from 'react'
import { api } from '../api'
import { ALERT_METRICS, alertCond, alertValue } from '../alertDefs'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'
import { useAction } from './useAction'

/* 预警：股价、涨跌幅、五档委比、涨跌停封板。只在模拟器里提醒（右下角弹出 + 触发记录），不往外发消息；按身份分别保存。 */

interface Rule {
  id: string; symbol: string; name: string; metric: string; threshold: number; one_shot: boolean
  cooldown_sec: number; active: boolean; count: number; current: number | null
}
interface Fired { id: string; date: string; time: string; metric: string; symbol: string; name?: string; threshold: number; observed: number; occurrence: number }

export function AlertsWin() {
  const { sym, quote, account } = useSim()
  const role = account?.role
  const { run, busy } = useAction()
  const [rules, setRules] = useState<Rule[] | null>(null)
  const [fired, setFired] = useState<Fired[]>([])
  const [err, setErr] = useState('')
  const [tick, setTick] = useState(0)
  const [symbol, setSymbol] = useState(sym)
  const [metric, setMetric] = useState('PRICE_GTE')
  const [value, setValue] = useState('')
  const [once, setOnce] = useState(true)
  const [cool, setCool] = useState('60')
  useEffect(() => { setSymbol(sym) }, [sym])
  useEffect(() => {
    let live = true
    const load = () => Promise.all([
      api.x<{ rules: Rule[] }>('alerts', { role }),
      api.x<{ events: Fired[] }>('alerts', { role, action: 'history' }),
    ]).then(([l, h]) => { if (live) { setRules(l.rules); setFired(h.events); setErr('') } })
      .catch((e) => { if (live) setErr(e?.message ?? String(e)) })
    void load()
    const h = window.setInterval(load, 2000)
    return () => { live = false; window.clearInterval(h) }
  }, [role, tick])
  const reload = () => setTick((n) => n + 1)
  const m = ALERT_METRICS[metric]
  const curName = symbol === sym ? quote?.name : undefined
  const hint = m.needsValue && symbol === sym && quote
    ? metric.startsWith('PRICE') ? `现价 ${quote.price?.toFixed(2) ?? '--'}` : metric.startsWith('CHANGE') ? `现涨幅 ${quote.pct?.toFixed(2) ?? '--'}%` : ''
    : ''
  const add = () => run(async () => {
    if (!symbol) throw new Error('请填写股票代码')
    const body: Record<string, unknown> = { action: 'create', role, symbol, metric, one_shot: once, cooldown_sec: Number(cool) || 0 }
    if (m.needsValue) {
      if (value.trim() === '' || !Number.isFinite(Number(value))) throw new Error('请填写预警数值')
      body.threshold = Number(value) / m.scale
    }
    return api.x('alerts', body, true)
  }, '已添加预警').then((ok) => { if (ok) { setValue(''); reload() } })
  const act = (body: Record<string, unknown>, ok: string) => run(() => api.x('alerts', { role, ...body }, true), ok).then(reload)
  if (err && !rules) return <div className="w-empty">{err}</div>
  const nTriggered = (rules ?? []).filter((r) => !r.active).length
  return (
    <div className="w-stack">
      <Group title="新建预警">
        <div className="btn-row wrap">
          <span className="w-dim">股票</span>
          <input className="ot-in num" style={{ width: 90 }} value={symbol} onChange={(e) => setSymbol(e.target.value.trim())} placeholder="代码" />
          {curName && <b>{curName}</b>}
          <span className="w-dim">条件</span>
          <select className="ot-in" style={{ width: 110 }} value={metric} onChange={(e) => setMetric(e.target.value)}>
            {Object.entries(ALERT_METRICS).map(([k, x]) => <option key={k} value={k}>{x.label}</option>)}
          </select>
          {m.needsValue && (
            <>
              <input className="ot-in num" style={{ width: 80 }} value={value} onChange={(e) => setValue(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') void add() }} placeholder={hint || '数值'} />
              <span className="w-dim">{m.unit}</span>
            </>
          )}
          <label className="w-dim"><input type="checkbox" checked={once} onChange={(e) => setOnce(e.target.checked)} /> 只提醒一次</label>
          {!once && (
            <>
              <span className="w-dim">再次提醒间隔</span>
              <input className="ot-in num" style={{ width: 50 }} value={cool} onChange={(e) => setCool(e.target.value)} />
              <span className="w-dim">秒</span>
            </>
          )}
          <button className="btn btn-def" disabled={busy} onClick={() => void add()}>添加</button>
        </div>
        <div className="stmt-note">{m.hint}。{once ? '触发一次后自动停用，可以重新启用。' : '离开条件后再次满足、且距上次提醒超过间隔才会再提醒。'}</div>
      </Group>
      <Group title={`预警列表（${rules?.length ?? 0}）`} extra={
        <button className="btn sm" disabled={busy || !nTriggered} onClick={() => void act({ action: 'clear_triggered' }, '已清除已触发的预警')}>清除已触发（{nTriggered}）</button>
      }>
        <div className="dt-wrap" style={{ maxHeight: 220 }}>
          <table className="dt num">
            <thead><tr><th className="l">代码</th><th className="l">名称</th><th className="l">条件</th><th>当前值</th><th className="l">状态</th><th>已触发</th><th className="l">提醒方式</th><th className="l">操作</th></tr></thead>
            <tbody>{(rules ?? []).map((r) => (
              <tr key={r.id}>
                <td className="l">{r.symbol.replace(/^(sh|sz|bj)/, '')}</td><td className="l">{r.name}</td>
                <td className="l">{alertCond(r.metric, r.threshold)}</td><td>{alertValue(r.metric, r.current)}</td>
                <td className={`l ${r.active ? '' : 'w-dim'}`}>{r.active ? '监控中' : '已触发，已停用'}</td><td>{r.count}</td>
                <td className="l">{r.one_shot ? '只提醒一次' : `重复，间隔 ${r.cooldown_sec} 秒`}</td>
                <td className="l">
                  <span className="btn-row tight">
                    {!r.active && <button className="btn sm" disabled={busy} onClick={() => void act({ action: 'rearm', id: r.id }, '已重新启用')}>重新启用</button>}
                    <button className="btn sm" disabled={busy} onClick={() => void act({ action: 'delete', id: r.id }, '已删除预警')}>删除</button>
                  </span>
                </td>
              </tr>
            ))}</tbody>
          </table>
          {rules && rules.length === 0 && <div className="dt-empty">还没有预警。也可以在报价表里右键一只股票选「设置预警」。</div>}
        </div>
      </Group>
      <Group title={`触发记录（${fired.length}）`}>
        <div className="dt-wrap" style={{ maxHeight: 200 }}>
          <table className="dt num">
            <thead><tr><th className="l">时间</th><th className="l">代码</th><th className="l">名称</th><th className="l">条件</th><th>触发值</th><th>第几次</th></tr></thead>
            <tbody>{fired.map((e, i) => (
              <tr key={`${e.id}-${e.occurrence}-${i}`}>
                <td className="l">{e.date} {e.time}</td><td className="l">{e.symbol.replace(/^(sh|sz|bj)/, '')}</td><td className="l">{e.name ?? ''}</td>
                <td className="l">{alertCond(e.metric, e.threshold)}</td><td>{alertValue(e.metric, e.observed)}</td><td>{e.occurrence}</td>
              </tr>
            ))}</tbody>
          </table>
          {fired.length === 0 && <div className="dt-empty">还没有触发过</div>}
        </div>
      </Group>
      <div className="stmt-note">
        预警只在模拟器里提醒：右下角弹出提示，并记入触发记录；不发短信，也不推送到别的地方。每个身份的预警分开保存。
        只在连续竞价时段检查。五档委比预警会让该股保持完整模拟，最多同时 8 只。
      </div>
    </div>
  )
}
