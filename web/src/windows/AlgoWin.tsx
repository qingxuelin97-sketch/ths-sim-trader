import { Fragment, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface Task {
  id: string; kind: string; kind_cn: string; symbol: string; name: string; side: string; qty: number
  filled: number; status: string; msg: string; created: string; log: string[]; params: Record<string, unknown>
}
type F = { k: string; label: string; ph?: string; def?: string | number; opts?: [string, string][] }

// 每种类型需要填的字段（同花顺智能条件单的口径：价格条件、时间条件、止盈止损、回落卖出、反弹买入、网格……）
const FORMS: Record<string, { title: string; side?: boolean; qty?: boolean; fields: F[]; tip: string }> = {
  CONDITIONAL: { title: '条件单', side: true, qty: true, tip: '价格、涨跌幅或时间到达后自动下单；不填限价则按对手价',
    fields: [{ k: 'mode', label: '触发条件', def: 'trigger', opts: [['trigger', '价格'], ['pct', '涨跌幅%'], ['at', '时间']] },
      { k: 'op', label: '方向', def: 'GTE', opts: [['GTE', '≥ 上穿'], ['LTE', '≤ 下穿']] },
      { k: 'value', label: '触发值', ph: '价格 / 涨跌幅% / 14:30' }, { k: 'limit', label: '委托限价', ph: '可不填' },
      { k: 'days', label: '有效天数', def: 1 }] },
  OCO: { title: '止盈止损', qty: true, tip: '持仓止盈价与止损价二选一：一边触发卖出，另一边自动撤销；数量不填为全部持仓',
    fields: [{ k: 'take', label: '止盈价' }, { k: 'stop', label: '止损价' }, { k: 'days', label: '有效天数', def: 5 }] },
  TRAILING_STOP: { title: '回落卖出', qty: true, tip: '从启动后的最高价回落指定幅度时卖出（移动止损）；数量不填为全部持仓',
    fields: [{ k: 'pct', label: '回落%', def: 3 }, { k: 'activate', label: '启动价', ph: '可不填' }, { k: 'days', label: '有效天数', def: 5 }] },
  TRAILING_BUY: { title: '反弹买入', qty: true, tip: '从启动后的最低价反弹指定幅度时买入',
    fields: [{ k: 'pct', label: '反弹%', def: 3 }, { k: 'activate', label: '启动价', ph: '可不填' }, { k: 'days', label: '有效天数', def: 5 }] },
  TWAP: { title: 'TWAP', side: true, qty: true, tip: '在时间段内等分成若干片，每片按对手价报出，未成交部分顺延',
    fields: [{ k: 'minutes', label: '时长(分钟)', def: 30 }, { k: 'slices', label: '片数', def: 10 }, { k: 'limit', label: '保护限价', ph: '可不填' }] },
  VWAP: { title: 'VWAP', side: true, qty: true, tip: '按真实分时成交量分布分片（开盘、收盘多，午间少）',
    fields: [{ k: 'minutes', label: '时长(分钟)', def: 60 }, { k: 'slices', label: '片数', def: 12 }, { k: 'limit', label: '保护限价', ph: '可不填' }] },
  POV: { title: 'POV 跟量', side: true, qty: true, tip: '按市场成交量的固定比例跟着成交，量大多做、量小少做',
    fields: [{ k: 'rate', label: '参与率 1–30%', def: 10 }, { k: 'limit', label: '保护限价', ph: '可不填' }, { k: 'days', label: '有效天数', def: 1 }] },
  ICEBERG: { title: '冰山', side: true, qty: true, tip: '只在盘口露出一小部分，成交后再补下一部分',
    fields: [{ k: 'price', label: '限价' }, { k: 'display', label: '每次显示(股)', def: 1000 }, { k: 'days', label: '有效天数', def: 1 }] },
  SNIPER: { title: '狙击', side: true, qty: true, tip: '限价内对手盘累积到足够数量时一次扫掉，平时不挂单',
    fields: [{ k: 'limit', label: '限价' }, { k: 'min_lots', label: '至少(手)', def: 20 }, { k: 'max_slice', label: '单次最多(股)' }, { k: 'minutes', label: '时长(分钟)', def: 60 }] },
  GRID: { title: '网格', tip: '以锚定价为中心，每跌一格买入、每涨一格卖出（卖出只能卖昨日及以前的持仓，T+1）',
    fields: [{ k: 'anchor', label: '锚定价', ph: '默认现价' }, { k: 'step', label: '格距%', def: 1 }, { k: 'lot', label: '每格股数', def: 1000 },
      { k: 'lower', label: '下限价', ph: '默认 −15%' }, { k: 'upper', label: '上限价', ph: '默认 +15%' }, { k: 'max_trades', label: '最多成交次数', def: 20 }, { k: 'days', label: '有效天数', def: 5 }] },
  PAIRS: { title: '配对', tip: '两只股票价差偏离近 60 日均值时，卖出偏贵的（须有持仓，A 股不能直接卖空）、买入偏便宜的',
    fields: [{ k: 'symbol_b', label: '第二只股票', ph: '代码' }, { k: 'entry', label: '入场 z', def: 2 }, { k: 'exit', label: '回归 z', def: 0.5 },
      { k: 'amount', label: '每边金额(元)', def: 100000 }, { k: 'days', label: '有效天数', def: 5 }] },
  BOARD: { title: '打板', qty: true, tip: '扫板：价格逼近涨停且卖一所剩无几时按涨停价报单；回封：炸板后重新封住且封单足够时跟进',
    fields: [{ k: 'mode', label: '模式', def: 'SWEEP', opts: [['SWEEP', '扫板'], ['RESEAL', '回封']] }, { k: 'trigger_pct', label: '触发(涨停价的%)', def: 99 },
      { k: 'max_ask_lots', label: '卖一最多(手)', def: 200 }, { k: 'min_seal_lots', label: '回封最少封单(手)', def: 2000 }] },
}

interface Size { qty: number; amount: number; risk_if_stopped: number; limited_by: string; candidates: Record<string, number>; note: string }

/** 条件单与算法单：每个身份账户各一本任务簿；子委托是普通委托，T+1、价格笼子与监控照常适用 */
export function AlgoWin() {
  const { sym, toast, alert, account, workbench } = useSim()
  const role = account?.role
  const [refresh, setRefresh] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [kind, setKind] = useState('CONDITIONAL')
  const [vals, setVals] = useState<Record<string, string>>({})
  const [side, setSide] = useState('BUY')
  const [qty, setQty] = useState('')
  const [code, setCode] = useState(sym)
  const [tasks, setTasks] = useState<Task[]>([])
  const [open, setOpen] = useState<string>('')
  const [size, setSize] = useState<Size | null>(null)
  const [sz, setSz] = useState<Record<string, string>>({ stop: '', risk_pct: '1', max_pos_pct: '20', adv_pct: '2' })
  const form = FORMS[kind]
  useEffect(() => setCode(sym), [sym])
  useEffect(() => {
    const d: Record<string, string> = {}
    form.fields.forEach((f) => { if (f.def !== undefined) d[f.k] = String(f.def) })
    setVals(d)
  }, [kind])
  useEffect(() => { setTasks([]); setOpen(''); setSize(null) }, [role])
  useEffect(() => {
    let active = true
    const load = () => api.x<{ tasks: Task[] }>('algo', { role })
      .then(r => { if (active) { setTasks(r.tasks); setError('') } })
      .catch(e => { if (active) setError(e.message || '获取任务失败') })
    void load()
    const t = setInterval(load, 2000)
    return () => { active = false; clearInterval(t) }
  }, [role, refresh])
  const submit = async () => {
    const a: Record<string, unknown> = { action: 'create', kind, symbol: code, side, role, qty: Number(qty) || 0 }
    for (const f of form.fields) if (vals[f.k] !== undefined && vals[f.k] !== '') a[f.k] = vals[f.k]
    if (kind === 'CONDITIONAL') {
      const mode = vals.mode || 'trigger'
      a[mode] = vals.value
      delete a.value
      delete a.mode
    }
    try {
      setBusy(true)
      await api.x('algo', a, true)
      toast('ok', `${form.title}已创建`, code)
      setRefresh(n => n + 1)
    } catch (e: any) {
      await alert(<><div>创建失败：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { icon: 'error' })
    } finally { setBusy(false) }
  }
  const cancel = async (id: string) => {
    try {
      await api.x('algo', { action: 'cancel', id, role }, true)
      setRefresh(n => n + 1)
    } catch (e: any) { await alert(e?.message ?? '撤销失败', { icon: 'error' }) }
  }
  const calc = async () => {
    try { setSize(await api.x<Size>('smart_size', { symbol: code, ...sz })) } catch (e: any) {
      await alert(e?.message ?? String(e), { icon: 'error' })
    }
  }
  const live = useMemo(() => tasks.filter((t) => t.status === '运行中' || t.status === '等待触发').length, [tasks])
  return (
    <div className="w-stack">
      <div className="algo-kinds">
        {Object.entries(FORMS).map(([k, f]) => (
          <button key={k} className={`algo-k ${k === kind ? 'on' : ''}`} onClick={() => setKind(k)}>{f.title}</button>
        ))}
      </div>
      <div className="w-cols">
        <Group title={`新建${form.title}`}>
          <div className="w-desc">{form.tip}</div>
          <div className="algo-form">
            <label>证券代码<input value={code} onChange={(e) => setCode(e.target.value)} /></label>
            {form.side && (
              <label>方向<select value={side} onChange={(e) => setSide(e.target.value)}><option value="BUY">买入</option><option value="SELL">卖出</option></select></label>
            )}
            {form.qty && <label>数量(股)<input value={qty} onChange={(e) => setQty(e.target.value.replace(/[^\d]/g, ''))} placeholder="股" /></label>}
            {form.fields.filter(f => !(f.k === 'op' && vals.mode === 'at')).map((f) => (
              <label key={f.k}>{f.label}
                {f.opts ? (
                  <select value={vals[f.k] ?? ''} onChange={(e) => setVals({ ...vals, [f.k]: e.target.value, ...(f.k === 'mode' ? { value: '' } : {}) })}>
                    {f.opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                ) : (
                  <input type={f.k === 'value' && vals.mode === 'at' ? 'time' : 'text'} value={vals[f.k] ?? ''} placeholder={f.ph ?? ''} onChange={(e) => setVals({ ...vals, [f.k]: e.target.value })} />
                )}
              </label>
            ))}
          </div>
          <div className="btn-row"><button className="btn btn-def" disabled={busy || !role} onClick={submit}>创建{form.title}</button></div>
        </Group>
        <Group title="智能仓位（只计算，不下单）">
          <div className="algo-form">
            <label>止损价<input value={sz.stop} placeholder="默认 −7%" onChange={(e) => setSz({ ...sz, stop: e.target.value })} /></label>
            <label>单笔风险(%净资产)<input value={sz.risk_pct} onChange={(e) => setSz({ ...sz, risk_pct: e.target.value })} /></label>
            <label>单票上限(%净资产)<input value={sz.max_pos_pct} onChange={(e) => setSz({ ...sz, max_pos_pct: e.target.value })} /></label>
            <label>占日均成交(%)<input value={sz.adv_pct} onChange={(e) => setSz({ ...sz, adv_pct: e.target.value })} /></label>
          </div>
          <div className="btn-row"><button className="btn" onClick={calc}>计算 {code}</button></div>
          {size && (
            <table className="ip-kv num">
              <tbody>
                <tr><td className="g-k">建议数量</td><td><b>{size.qty.toLocaleString()} 股</b>（约 {(size.amount / 1e4).toFixed(1)} 万元，受「{size.limited_by}」约束）</td></tr>
                <tr><td className="g-k">止损时亏损</td><td>{size.risk_if_stopped.toLocaleString()} 元</td></tr>
                {Object.entries(size.candidates).map(([k, v]) => <tr key={k}><td className="g-k">{k}</td><td>{v.toLocaleString()} 股</td></tr>)}
              </tbody>
            </table>
          )}
        </Group>
      </div>
      <Group title={`${workbench?.role.short ?? ''} 任务（运行中 ${live}）`}>
        {error && <div role="alert">{error}</div>}
        <table className="dt num">
          <thead><tr><th className="l">编号</th><th className="l">类型</th><th className="l">股票</th><th className="l">方向</th><th>数量</th><th>已成交</th><th className="l">状态</th><th className="l">说明</th><th /></tr></thead>
          <tbody>
            {tasks.length === 0 && <tr><td className="l w-dim" colSpan={9}>暂无任务</td></tr>}
            {tasks.map((t) => (
              <Fragment key={t.id}>
                <tr className="clickable" onClick={() => setOpen(open === t.id ? '' : t.id)}>
                  <td className="l">{t.id}</td><td className="l">{t.kind_cn}</td><td className="l">{t.name}</td>
                  <td className={`l ${t.side === '买入' ? 'up' : 'down'}`}>{t.side}</td>
                  <td>{t.qty ? t.qty.toLocaleString() : '—'}</td><td>{t.filled.toLocaleString()}</td>
                  <td className="l">{t.status}</td><td className="l dt-msg">{t.msg}</td>
                  <td>{(t.status === '运行中' || t.status === '等待触发') && <button className="btn" onClick={(e) => { e.stopPropagation(); cancel(t.id) }}>撤销</button>}</td>
                </tr>
                {open === t.id && (
                  <tr><td colSpan={9} className="l"><div className="algo-log">{t.log.map((l, i) => <div key={i}>{l}</div>)}</div></td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </Group>
    </div>
  )
}
