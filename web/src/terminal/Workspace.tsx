import { useState } from 'react'
import { Activity, ArrowRight, ChevronRight, Pause, Play, SlidersHorizontal, Square } from 'lucide-react'
import { api, fmt, sgn } from '../api'
import { isOpenOrder, useSim } from '../store'
import type { OrderRec, QuantStrategyRow } from '../types'
import { useFeed } from './hooks'
import { cue } from './audio'

type Decision = {
  sid: string; name: string; status: string; reason: string; score: number; threshold: number
  qty: number; cap: number | null; owned: number
}
type Feed = {time: string; symbol: string; role: string; factors: Record<string, number>; rows: Decision[]}
const state = { RUNNING: '运行中', PAUSED: '已暂停', RETIRED: '已停止', THROTTLED: '已降频' }
const factorNames = [
  ['book','五档失衡','经挂单可信度修正的五档买卖强度差'],
  ['flow','主动成交','过去 60 秒主动买卖量差占比'],
  ['momentum','五分钟动量','最近五分钟的价格变化，开盘初期取已交易区间'],
  ['spoof','异常挂单压力','买方与卖方异常挂单压力之差，超过 0.38 时停止新开仓'],
]

function Insights({ selected, choose, full = false, quant }: {selected: string; choose:(id:string)=>void; full?:boolean; quant?:()=>void}) {
  const { sym, account, quote, status } = useSim()
  const {value, error} = useFeed<Feed>('signals', { symbol: sym, role: account?.role }, 1450, !!quote && quote.symbol === sym)
  if (!value || value.role !== account?.role) return <div className="tr-empty">{error ?? '读取盘口信号…'}</div>
  const r = value.rows.find(x => x.sid === selected) ?? value.rows[0]
  if (!r) return <div className="tr-empty">暂无策略</div>
  const active = r.status === 'RUNNING' || r.status === 'THROTTLED'
  return <section className={'tr-insight ' + (full ? 'full' : '')}>
    <div className="tr-insight-head">
      {full ? <strong>{quote?.name} · {quote?.code}</strong> :
        <select aria-label="监测策略" value={r.sid} onChange={e => choose(e.target.value)}>{value.rows.map(v => <option key={v.sid} value={v.sid}>{v.name}</option>)}</select>}
      <span className="tr-muted">{active ? '策略运行中' : '仅观察'}</span>
      <span className="tr-insight-clock">{value.time}</span>
      {quant && <button onClick={quant} className="tr-link">策略详情 <ArrowRight size={14}/></button>}
    </div>
    <div className="tr-factors">
      {factorNames.map(([key, label, hint]) => {
        const v = value.factors[key], risk = key === 'spoof'
        const color = risk ? (v > 0.38 ? 'var(--gold)' : 'var(--muted)') : v > 0 ? 'var(--up)' : 'var(--down)'
        const width = Math.min(1, Math.abs(key === 'momentum' ? v / 3 : v)) * 50
        return <div key={key} title={hint}>
          <div className="tr-row"><span>{label}</span><b style={{color}}>{risk ? fmt.p(v) : key==='momentum' ? fmt.pct(v) : fmt.chg(v,2)}</b></div>
          <div className={'tr-gauge ' + (risk ? 'risk' : '')}><i style={{width:width+'%', left: v >= 0 ? '50%' : (50-width)+'%',background:color}}/></div>
        </div>
      })}
    </div>
    <div className="tr-verdict">
      <span>信号 <b className={sgn(r.score)}>{fmt.p(r.score,3)}</b> / 阈值 {fmt.p(r.threshold,2)}</span>
      <span className={r.reason ? 'tr-muted' : 'accent'}>{r.reason || '满足初筛 · 上限 ' + fmt.int(r.qty) + ' 股'}</span>
    </div>
    {full && <p className="tr-note">{status?.paused ? '模拟已暂停。' : ''}{active ? '每次评估从可交易标的中选择一个分数最高的候选。' : '当前策略未启用，观察信号不会发出委托。'}
      {r.owned ? '本策略持有该股 ' + fmt.int(r.owned) + ' 股。' : ''}信号分数反映模型条件，不代表上涨概率。</p>}
  </section>
}

export function Blotter({sid,choose,pane,setPane,quant}:{sid:string;choose:(id:string)=>void;pane:string;setPane:(k:string)=>void;quant:()=>void}) {
  const s = useSim()
  const [sending, setSending] = useState<number | null>(null)
  const open = s.orders.filter(isOpenOrder)
  const holdings = s.account?.positions.filter(p => p.total > 0) ?? []
  const cancel = async (o:OrderRec) => {
    if (sending !== null) return
    setSending(o.oid)
    try {
      if (s.confirmOrders && !await s.confirm('撤销 ' + o.name + ' 未成交的 ' + fmt.int(o.qty - o.filled) + ' 股？',{title:'确认撤单'})) return
      await api.cancel(o.oid); cue('cancel'); s.refreshTrading()
      s.toast('info','剩余委托已撤销',o.name + ' · ' + o.oid)
    } catch (err: any) { cue('reject'); s.toast('error','撤单失败',err.message) }
    finally {setSending(null)}
  }
  const tabs = [['signals','策略信号'],['positions','持仓 '+holdings.length],['orders','委托 '+open.length],['fills','成交'],['ticks','分笔']]
  const heads: Record<string,string[]>={
    positions:['证券','持仓 / 可卖','成本','现价','浮动盈亏','操作'],
    orders:['时间','证券','委托价','成交 / 委托','状态','操作'],
    fills:['时间','证券','方向','成交价','数量','费用'],
    ticks:['时间','成交价','数量（'+(s.quote?.t0?'股':'手')+'）','金额','方向'],
  }
  const none = pane==='positions' ? !holdings.length : pane==='orders' ? !s.orders.length : pane==='fills' ? !s.fills.length : !s.ticks.length
  return <section className="tr-bottom tr-paper">
    <div className="tr-tabs">{tabs.map(([k,l]) => <button className={pane===k?'selected':''} key={k} onClick={()=>setPane(k)}>{l}</button>)}
      <button className="tr-link" onClick={() => s.openWin('portfolio','ledger')}>资金流水 <ChevronRight size={13}/></button>
    </div>
    <div className="tr-bottom-content" key={pane}>
      {pane==='signals' ? <Insights selected={sid} choose={choose} quant={quant}/> :
      <table className="tr-grid"><thead><tr>{heads[pane].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{none && <tr><td colSpan={heads[pane].length}><div className="tr-empty">{({positions:'暂无持仓',orders:'今天还没有委托',fills:'暂无成交记录',ticks:'等待分笔成交'} as Record<string,string>)[pane]}</div></td></tr>}
          {pane==='positions' && holdings.map(p=><tr key={p.symbol}><td><button onClick={()=>s.openStock(p.symbol)}>{p.name}</button></td><td>{fmt.int(p.total)} / {fmt.int(p.sellable)}</td>
            <td>{fmt.p(p.cost,3)}</td><td>{fmt.p(p.price)}</td><td className={sgn(p.pnl)}>{fmt.cash(p.pnl)}</td>
            <td><button className="accent" disabled={!p.sellable} onClick={()=>s.openTrade('sell',{symbol:p.symbol,qty:p.sellable})}>卖出</button></td></tr>)}
          {pane==='orders' && s.orders.map(o=><tr key={o.oid}><td>{o.time}</td><td className={o.side==='买入'?'up':'down'}>{o.name} · {o.side.slice(0,1)}</td>
            <td>{fmt.p(o.price)}</td><td>{fmt.int(o.filled)} / {fmt.int(o.qty)}</td><td title={o.msg}>{o.status}</td>
            <td>{isOpenOrder(o)?<button className="accent" disabled={sending!==null} onClick={()=>cancel(o)}>撤单</button>:'—'}</td></tr>)}
          {pane==='fills' && s.fills.slice(0,150).map((f,i)=><tr key={f.oid+'-'+i}><td>{f.time}</td><td>{f.name}</td><td className={f.side==='买入'?'up':'down'}>{f.side}</td>
            <td>{fmt.p(f.price)}</td><td>{fmt.int(f.qty)}</td><td>{fmt.cash(f.fee)}</td></tr>)}
          {pane==='ticks' && s.ticks.slice(0,120).map((t,i)=><tr key={t.slot ?? t.time+'-'+i}><td>{t.time}</td>
            <td className={sgn(t.price - (s.quote?.prev_close ?? t.price))}>{fmt.p(t.price)}</td><td>{t.vol.toLocaleString()}</td><td>{fmt.cash(t.amt)}</td>
            <td className={t.dir==='B'?'up': t.dir==='S'?'down':''}>{t.dir==='B'?'净主买': t.dir==='S'?'净主卖':'中性'}</td></tr>)}
        </tbody></table>}
    </div>
  </section>
}

const params = [
  ['entry_threshold','入场阈值',0.01,20],['budget_pct','单票预算 (%)',0.1,100],
  ['take_profit_pct','止盈 (%)',0.01,1000],['stop_loss_pct','止损 (%)',0.01,100],
  ['max_dd_pct','最大回撤 (%)',0.01,100],['max_positions','持仓数上限',1,100],
  ['cooldown_sec','评估间隔 (秒)',1,14400],['time_stop_min','时间止损 (分钟)',1,60000],
] as const

function Parameters({st, run, busy}:{st:QuantStrategyRow;run:(payload:Record<string,unknown>)=>Promise<boolean>;busy:boolean}) {
  const initial = () => Object.fromEntries(params.map(([k])=>[k,String(st[k])]))
  const [form,set] = useState<Record<string,string>>(initial)
  const dirty = params.some(([k])=>Number(form[k])!==st[k])
  return <form className="tr-params tr-paper" onSubmit={async e=>{
    e.preventDefault()
    await run({action:'update',sid:st.sid,params:Object.fromEntries(params.map(([k])=>[k,Number(form[k])]))})
  }}>
    <h3><SlidersHorizontal size={16}/> 策略参数</h3>
    <div>{params.map(([k,l,min,max])=><label key={k}>{l}<input type="number" required min={min} max={max} step={k==='max_positions' ? 1 : 'any'}
      value={form[k]} onChange={e=>set({...form,[k]:e.target.value})}/></label>)}</div>
    <footer className="tr-flex"><button className="tr-flat" type="button" disabled={!dirty} onClick={()=>set(initial())}>还原</button>
      <button disabled={busy || !dirty} className="tr-primary">{dirty ? '应用参数' : '参数已同步'}</button></footer>
  </form>
}

export function QuantView({sid,select,onChart}:{sid:string;select:(id:string)=>void;onChart:()=>void}) {
  const s = useSim()
  const [busy,setBusy]=useState(false)
  const q = s.workbench?.quant
  const st = q?.strategies.find(x=>x.sid===sid) ?? q?.strategies[0]
  if(!q || !st) return <div className="tr-empty">正在加载策略…</div>
  const active = ['RUNNING','THROTTLED'].includes(st.status)
  const run = async (payload:Record<string,unknown>) => {
    if (busy) return false
    setBusy(true)
    try {
      const r = await api.quantAction({...payload,role:s.account?.role})
      if (r.ok===false) throw new Error(r.err)
      s.refreshWorkbench();s.refreshTrading()
      if (r.sid) select(r.sid)
      s.toast('ok',payload.action==='kill'?'策略已停止':payload.action==='update'?'策略参数已更新':payload.action==='preset'?'已加载，尚未启动':payload.run?'模拟策略已启动':'策略已暂停',
        payload.action==='kill' ? '已撤销 '+r.cancelled+' 笔，未能撤销 '+r.pending+' 笔' : st.name)
      return true
    } catch(e:any) {s.toast('error','策略操作失败',e.message);return false}
    finally {setBusy(false)}
  }
  const toggle=async()=>{
    if(!active && !await s.confirm('启动「'+st.name+'」后，策略会在当前模拟账户的股票池中自动报单。确认使用已保存的参数？',{title:'启动模拟策略'}))return
    await run({action:'toggle',sid:st.sid,run:!active})
  }
  const stop=async()=>{
    if(await s.confirm('停止该策略并尝试撤销它的挂单，保留已成交持仓和手动委托。',{title:'停止策略'}))await run({action:'kill',sid:st.sid,flatten:false})
  }
  const logs=q.log.filter(x=>x.sid===st.sid||x.sid==='SYS')
  return <main className="tr-quant">
    <aside className="tr-paper">
      <h3>策略列表 <small>{q.strategies.length}</small></h3>
      {q.strategies.map(item=><button className={'tr-strategy '+(st.sid===item.sid?'selected':'')} key={item.sid} onClick={()=>select(item.sid)}>
        <b>{item.name}</b><span>{item.sid}　{state[item.status]}　{item.trades} 次平仓</span></button>)}
      <h3>添加预设</h3>
      {q.presets.map(p=><button disabled={busy} className="tr-preset" title={p.desc} key={p.key} onClick={()=>run({action:'preset',key:p.key,auto_start:false})}>＋ {p.name}</button>)}
      <button className="tr-link" onClick={()=>s.openWin('quant')}>锁股与高级管理 <ChevronRight size={14}/></button>
    </aside>
    <div className="tr-qcontent">
      <section className="tr-paper tr-qhead">
        <div className="tr-row"><h2>{st.name}</h2><span className={active?'accent':'tr-muted'}>{state[st.status]}</span>
          <button className="tr-primary" disabled={busy} onClick={toggle}>{active?<Pause size={14}/>:<Play size={14}/>}{active?'暂停':'启动策略'}</button>
          <button className="tr-flat" disabled={busy || st.status==='RETIRED'} onClick={stop}><Square size={14}/>停止</button></div>
        <p className="tr-note">{st.desc}</p>
        <div className="tr-kpis">{[['已实现盈亏',fmt.cash(st.realized_pnl)],['已平仓',fmt.int(st.trades)],['胜率',st.trades?fmt.pp(st.win_rate_pct):'—'],['已实现回撤',fmt.pp(st.dd_pct)],['今日申报',String(st.orders_today)]].map(([k,v])=>
          <div key={k}><small>{k}</small><b>{v}</b></div>)}</div>
      </section>
      <section className="tr-paper"><h3><Activity size={16}/> 标的观察 <button className="tr-link" onClick={onChart}>返回图表 <ArrowRight size={14}/></button></h3>
        <Insights full selected={st.sid} choose={select}/></section>
      <section className="tr-paper tr-log"><h3>执行日志</h3>
        {logs.map((l,i)=><div key={i}><time>{l.date.slice(5)} {l.time}</time><b>{l.stage}</b><span>{l.msg}</span></div>)}
        {!logs.length && <div className="tr-empty">暂无执行记录</div>}
      </section>
    </div>
    <Parameters key={s.account?.role+st.sid} st={st} run={run} busy={busy}/>
  </main>
}
