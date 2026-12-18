import { useEffect, useRef, useState } from 'react'
import { ArrowDownRight, ArrowUpRight, ChartCandlestick, ChevronDown, ChevronLeft, ChevronRight, ChevronsRight, CircleHelp, Expand, FastForward, ListPlus, MoreHorizontal, PanelLeft, Pause, Play, RefreshCcw, Save, Search, Settings2, Shrink, SkipForward, Star, Volume2, VolumeX } from 'lucide-react'
import { api, fmt, sgn } from '../api'
import { SearchBox } from '../shell/KeySprite'
import { useSim, type WinId } from '../store'
import type { MarketRow } from '../types'
import { QuoteTable } from '../views/QuoteTable'
import { ChartArea, InfoPanel } from '../views/StockPage'
import { PortfolioView } from '../views/PortfolioView'
import { armAudio, cue, getVolume, setVolume } from './audio'
import { useFeed, usePulse } from './hooks'
import { Ticket } from './Ticket'
import { Blotter, QuantView } from './Workspace'

type Screen = 'desk' | 'quant' | 'assets'
type ListItem = MarketRow & { series: number[] }
const tools: [WinId, string][] = [
  ['algo', '条件与算法单'], ['radar', '盘口雷达'], ['hunter', '主力跟踪'], ['review', '交易复盘'],
  ['role', '身份与规则'], ['deriv', '衍生品与两融'], ['funding', '资金压力'], ['fund', '基金申赎'],
  ['mm', '做市台'], ['live', '实盘行情模拟'], ['lhb', '龙虎榜'], ['disclose', '权益披露'],
  ['sandbox', '主力沙盒'], ['shortline', '短线精灵'], ['help', '使用帮助'],
]

function MiniLine({ values }: { values: number[] }) {
  if (values.length < 2) return <span />
  const lo = Math.min(...values), hi = Math.max(...values)
  const path = values.map((n, i) => (i ? 'L' : 'M') + (i * 56 / (values.length - 1)).toFixed(1) + ',' +
    (hi === lo ? 13 : 24 - (n - lo) / (hi - lo) * 22).toFixed(1)).join('')
  return <svg viewBox="0 0 56 28" preserveAspectRatio="none" aria-hidden="true">
    <path d={path + 'L56 28H0Z'} fill="currentColor" opacity=".08"/>
    <path d={path} stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" fill="none" />
  </svg>
}

function Instrument({ row, active, onClick }: { row: ListItem; active: boolean; onClick: () => void }) {
  const ref = usePulse(row.price)
  return <button className={'tr-instrument ' + (active ? 'selected' : '')} onClick={onClick} aria-pressed={active}>
    <span><strong>{row.name}</strong><small>{row.code}</small></span>
    <span className={sgn(row.pct)} title="近期收盘价及最新价，无日线时使用盘中价格"><MiniLine values={row.series}/></span>
    <span className="tr-r"><b ref={ref}>{fmt.p(row.price)}</b>
      <small className={sgn(row.pct)}>{row.suspended ? '停牌' : fmt.pct(row.pct)}</small></span>
  </button>
}

function Watch({ pick }: { pick: (s: string) => void }) {
  const { sym, watch, openSprite, account, setBoard } = useSim()
  const [board, set] = useState('watch')
  const [page, move] = useState(0)
  const { value, error } = useFeed<{rows: ListItem[]; total: number}>('desk_list',
    { board, offset: 50 * page, revision: watch.length, role: account?.role }, 2200)
  const list = useRef<HTMLDivElement>(null)
  useEffect(() => { if (list.current) list.current.scrollTop = 0 }, [board, page])
  return <aside className="tr-watch tr-paper">
    <div className="tr-row tr-pad"><b className="tr-title">行情列表</b>
      <button aria-label="搜索证券" title="搜索证券" className="tr-icon" onClick={() => openSprite('')}><ListPlus size={17}/></button>
    </div>
    <div className="tr-pills">{[['watch','自选'], ['hold','持仓'], ['all','涨幅榜']].map(([k, l]) =>
      <button key={k} className={k === board ? 'selected' : ''} onClick={() => {set(k); move(0)}}>{l}</button>)}</div>
    <div className="tr-row tr-label"><span>证券 / 代码</span><span>最新 / 涨幅</span></div>
    <div ref={list} className="tr-watch-scroll">
      {value?.rows.map(r => <Instrument key={r.symbol} row={r} active={r.symbol === sym} onClick={() => pick(r.symbol)}/>)}
      {!value?.rows.length && <div className="tr-empty">{error || (!value ? '正在获取行情…' : board === 'hold' ? '当前账户暂无持仓' : '暂无证券')}</div>}
    </div>
    <div className="tr-row tr-watch-end">
      <button className="tr-link" onClick={() => setBoard(board === 'hold' ? 'hold' : 'all')}>完整行情 <ChevronRight size={14}/></button>
      {(page > 0 || (value?.total ?? 0) > 50) && <div className="tr-flex"><button aria-label="上一组" disabled={!page} className="tr-icon" onClick={() => move(page - 1)}><ChevronLeft/></button>
      <button aria-label="下一组" disabled={(page + 1) * 50 >= (value?.total ?? 0)} className="tr-icon" onClick={() => move(page + 1)}><ChevronRight/></button></div>}
    </div>
  </aside>
}

function MarketChart({ focus, expand, info }: {focus: boolean; expand: () => void; info: () => void}) {
  const { quote, sym, watch, toggleWatch, chartKeys } = useSim()
  const q = quote?.symbol === sym ? quote : null
  const price = usePulse(q?.price)
  const selected = watch.includes(sym)
  return <section className="tr-chart tr-paper">
    <div className="tr-row tr-symbol">
      <div className="tr-flex"><h1>{q?.name ?? '行情加载中'}</h1>
        <span className="tr-code">{q?.exchange} {q?.code}</span>
        <button title={selected ? '移出自选' : '加入自选'} aria-label={selected ? '移出自选' : '加入自选'} className={'tr-icon ' + (selected ? 'gold' : '')} onClick={() => toggleWatch(sym)}><Star size={16} fill={selected ? 'currentColor' : 'none'}/></button>
      </div>
      <div className="tr-flex">
        <button className="tr-link" onClick={info}>个股资料</button>
        <button className="tr-icon" title={focus ? '退出专注' : '专注看盘'} aria-label={focus ? '退出专注' : '专注看盘'} onClick={expand}>{focus ? <Shrink/> : <Expand/>}</button>
      </div>
    </div>
    <div className="tr-stats">
      <div className={'tr-lead ' + sgn(q?.pct)}><span ref={price}>{fmt.p(q?.price)}</span>
        <span>{(q?.pct ?? 0) >= 0 ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>}{fmt.chg(q?.change)}　{fmt.pct(q?.pct)}</span>
      </div>
      {[['今开', fmt.p(q?.open)],['最高',fmt.p(q?.high)],['最低',fmt.p(q?.low)],['成交额',fmt.big(q?.amount)],['换手率',fmt.pp(q?.turnover)]].map(([k,v]) =>
        <div key={k}><small>{k}</small><b>{v}</b></div>)}
    </div>
    <div className="tr-plot" key={sym}>
      <ChartArea />
      <div className="tr-zoom"><button title="放大" onClick={() => chartKeys.current?.('ArrowUp')}>＋</button>
        <button title="缩小" onClick={() => chartKeys.current?.('ArrowDown')}>−</button></div>
    </div>
  </section>
}

function MarketStrip() {
  const { status: st, breadth: b, conn, ctl } = useSim()
  const running = !!st && !st.paused && !st.fast_forward
  const fast = !!st?.fast_forward
  return <div className="tr-strip">
    <div className="tr-tickers">
      {st?.indices.filter(i => i.market !== 'US').slice(0, 3).map(i =>
        <span key={i.symbol}>{i.name}<b className={sgn(i.pct)}>{fmt.p(i.last)}</b><small className={sgn(i.pct)}>{fmt.pct(i.pct)}</small></span>)}
      {b && <span className="tr-breadth"><b className="up">涨 {b.up}</b><span className="tr-ratio">
        <i style={{ width: b.up * 100 / Math.max(1, b.total) + '%' }}/><i style={{ width: b.down * 100 / Math.max(1, b.total) + '%' }}/></span>
        <b className="down">跌 {b.down}</b></span>}
    </div>
    <div className="tr-time">
      <span className={'tr-led ' + (conn ? 'ok' : '')}/><span>{!conn ? '连接中' : fast ? '快进中' : st?.paused ? '已暂停' : st?.phase_cn}</span>
      <span className="tr-date">{st?.date}</span><b>{st?.time ?? '--:--:--'}</b>
      <button aria-label={running || fast ? '暂停' : '继续'} title={running || fast ? '暂停' : '继续'} className="tr-icon tr-play" onClick={() => ctl(running || fast ? 'pause' : 'resume')}>
        {running || fast ? <Pause size={13} fill="currentColor"/> : <Play size={13} fill="currentColor"/>}
      </button>
      <select aria-label="模拟速度" value={st?.speed ?? 1} onChange={e => ctl('speed',Number(e.target.value))}>
        {Array.from(new Set([0.5,1,2,5,10,20,60,st?.speed ?? 1])).map(n => <option value={n} key={n}>{n}×</option>)}
      </select>
      <button aria-label="跑到收盘" title="跑到收盘" disabled={fast} className="tr-icon" onClick={() => ctl('run_to_close')}><FastForward/></button>
      <button aria-label="下一交易日" title="下一交易日" disabled={fast} className="tr-icon" onClick={() => ctl('next_day')}><SkipForward/></button>
    </div>
  </div>
}

function Navigation({ screen, go, classic, collapse }: { screen: string; go: (s: Screen | 'list')=>void; classic:()=>void; collapse:()=>void }) {
  const { openWin, workbench, confirmOrders, setConfirmOrders, palette, setPalette, ctl, status, toast, confirm } = useSim()
  const [pop, setPop] = useState('')
  const [sound, setSound] = useState(getVolume)
  const hdr = useRef<HTMLElement>(null)
  const toggle = (p: string) => setPop(x => x === p ? '' : p)
  useEffect(() => {
    const click = (e: PointerEvent) => {
      if (!hdr.current?.contains(e.target as Node) || (e.target as HTMLElement).closest('.tr-search')) setPop('')
    }
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && pop) { e.preventDefault(); setPop('') }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault(); hdr.current?.querySelector<HTMLInputElement>('.sb input')?.focus()
      }
    }
    document.addEventListener('pointerdown', click)
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('pointerdown', click); document.removeEventListener('keydown', key) }
  }, [pop])
  const save = async () => {
    setPop('')
    try { const r = await api.control('save'); toast('ok', '模拟进度已保存', r.date + ' ' + r.time) }
    catch (e: any) { toast('error', '存档失败', e.message) }
  }
  const check = (text: string, flag: boolean, action: () => void) => <button role="switch" aria-checked={flag} onClick={action}>{text}<i className={'tr-switch ' + (flag ? 'on' : '')}/></button>
  return <header className="tr-header" ref={hdr}>
    <button className="tr-brand" onClick={() => go('desk')} title="模拟交易">
      <svg viewBox="0 0 32 32" width="30" height="30" fill="currentColor" aria-hidden="true"><path d="M2 22 9 12 14 17 7 27H2zM10 27 24 5h6L16 27zM20 27l10-15v10l-3 5z"/></svg>
      <b>模拟交易</b></button>
    <button className="tr-icon tr-side-btn" aria-label="切换行情列表" onClick={collapse}><PanelLeft/></button>
    <nav>{([['desk','交易台'],['list','行情'],['quant','量化策略'],['assets','账户']] as const).map(([s,l]) =>
      <button key={s} className={s === screen ? 'selected' : ''} onClick={() => { setPop(''); go(s) }}>{l}</button>)}
      <button onClick={() => toggle('more')} aria-label="更多工具"><MoreHorizontal size={19}/></button></nav>
    <div className="tr-search"><Search size={15}/><SearchBox placeholder="证券代码 / 名称 / 拼音" /><kbd>Ctrl K</kbd></div>
    <div className="tr-actions">
      <button className="tr-icon tr-save" aria-label="保存进度" title="保存进度" onClick={save}><Save/></button>
      <button className="tr-icon" aria-label="交易音效" title="交易音效" onClick={() => toggle('audio')}>{sound ? <Volume2/> : <VolumeX/>}</button>
      <button className="tr-icon" aria-label="交易设置" title="交易设置" onClick={() => toggle('config')}><Settings2/></button>
      <button className="tr-profile" onClick={() => {setPop('');openWin('role','hall')}}><span>{workbench?.role.short?.slice(0,1) ?? '模'}</span><b>{workbench?.role.short ?? '模拟账户'}</b><ChevronDown size={13}/></button>
    </div>
    {pop && <div className={'tr-menu tr-menu-' + pop}>
      {pop === 'more' && tools.map(([k,l]) => <button key={k} onClick={() => {setPop(''); openWin(k)}}>{l}</button>)}
      {pop === 'audio' && <>
        {check('交易音效', !!sound, () => { const v = sound ? 0 : 0.28; setVolume(v); setSound(v); if (v) cue('test') })}
        <div className="tr-row"><input aria-label="交易音量" type="range" min={0} max={100} value={Math.round(sound*100)} onChange={e => {setVolume(Number(e.target.value)/100);setSound(getVolume())}}/><b>{Math.round(sound*100)}%</b></div>
        <small>试听提示音</small><div className="tr-demo">{(['sent','fill','cancel','reject'] as const).map((k,i) =>
          <button key={k} disabled={!sound} onClick={() => cue(k)}>{['报单','成交','撤销','拒单'][i]}</button>)}</div>
      </>}
      {pop === 'config' && <>
        {check('下单前确认', confirmOrders, () => setConfirmOrders(!confirmOrders))}
        {check('红涨绿跌', palette === 'cn', () => setPalette(palette === 'cn' ? 'us' : 'cn'))}
        {check('收盘后自动进入下个交易日', !!status?.auto_next_day, () => ctl('auto_next_day', !status?.auto_next_day))}
        <button onClick={save}>保存模拟进度 <Save size={15}/></button>
        <button onClick={() => {setPop('');ctl('jump_open')}}>跳过开盘竞价 <ChevronsRight size={15}/></button>
        <button onClick={() => {setPop('');openWin('help')}}>快捷键与使用帮助 <CircleHelp size={15}/></button>
        <button onClick={classic}>切换至经典版 <ChartCandlestick size={15}/></button>
        <button className="tr-danger" onClick={async () => {setPop('');if(await confirm('重置后全部模拟账户和进度将清空，无法恢复。', {title:'重置确认',icon:'warn'})) ctl('reset_account')}}>重置模拟进度 <RefreshCcw size={15}/></button>
      </>}
    </div>}
  </header>
}

export function Terminal({ classic }: { classic: () => void }) {
  const s = useSim()
  const [mode, setMode] = useState<Screen>('desk')
  const [tab, setTab] = useState('holdings')
  const [focus, setFocus] = useState(false)
  const [info, setInfo] = useState(false)
  const [hidden, setHidden] = useState(() => localStorage.getItem('sim.sidebar') === 'hide')
  const [mobile, setMobile] = useState('chart')
  const [pane, setPane] = useState('signals')
  const [signalId, setSignalId] = useState('')
  const screen = s.page === 'list' ? 'list' : mode
  const go = (next: Screen | 'list') => {
    setFocus(false); setInfo(false); setMobile('chart')
    if (next === 'list') { s.setBoard('all'); return }
    setMode(next); s.openStock(s.sym)
    if (next === 'desk') s.setTradeOpen(true)
  }
  useEffect(() => {
    if (!s.draft.nonce) return
    setMode('desk'); setInfo(false); setFocus(false)
    if (s.page === 'stock') {
      const viaOrder = s.draft.qty != null || s.draft.price != null
      setMobile(viaOrder ? 'ticket' : 'chart')
    }
  }, [s.draft.nonce])
  useEffect(() => {
    if (s.infoTab !== 'bi') {setInfo(true);setMobile('ticket')}
  }, [s.infoTab])
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (s.msg || s.windows.length || s.spriteSeed !== null) return
      if (e.key === 'Escape' && (focus || info || mode !== 'desk')) {
        e.preventDefault();setInfo(false);setFocus(false);setMode('desk')
      }
      if (e.key === 'F10') {setMode('desk');setInfo(true);setFocus(false)}
      if (['F1','F2','F3','F4'].includes(e.key)) {
        setMode('desk');setFocus(false);setInfo(false);s.openStock()
        setPane(e.key === 'F3' ? 'orders' : e.key === 'F4' ? 'positions' : 'signals')
        setMobile(['F1','F2'].includes(e.key) ? 'ticket' : 'chart')
      }
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [focus, info, mode, s])
  useEffect(() => {
    document.addEventListener('pointerdown', armAudio)
    document.addEventListener('keydown', armAudio)
    return () => { document.removeEventListener('pointerdown', armAudio); document.removeEventListener('keydown', armAudio) }
  }, [])
  const visible = !focus && !hidden
  return <div className="terminal">
    <Navigation screen={screen} go={go} classic={classic} collapse={() => {
      localStorage.setItem('sim.sidebar',hidden ? 'show' : 'hide'); setHidden(!hidden)
    }}/>
    <MarketStrip/>
    {screen === 'desk' && <>
      <div className="tr-mobile-nav">{[['watch','自选'],['chart','图表'],['ticket','交易']].map(([k,l]) =>
        <button key={k} className={k===mobile ? 'selected' : ''} onClick={() => {setMobile(k); setFocus(false);s.setTradeOpen(true)}}>{l}</button>)}</div>
      <main className={'tr-layout ' + (visible ? '' : 'no-watch ') + (focus ? 'focus ' : '') + 'mobile-' + mobile}>
        <Watch pick={sym => {s.openStock(sym); setMobile('chart')}}/>
        <div className="tr-center">
          <MarketChart focus={focus} expand={() => setFocus(!focus)} info={() => {setInfo(!info);setFocus(false);setMobile('ticket')}}/>
          {!focus && <Blotter sid={signalId} choose={setSignalId} pane={pane} setPane={setPane} quant={() => go('quant')} />}
        </div>
        {!focus && (info ? <section className="tr-info tr-paper"><button className="tr-return" onClick={() => setInfo(false)}><ChevronLeft size={16}/> 返回交易</button><InfoPanel/></section>
          : <Ticket onOrders={() => { setPane('orders'); setMobile('chart') }}/>)}
      </main>
    </>}
    {screen === 'list' && <main className="tr-market tr-paper"><QuoteTable/></main>}
    {screen === 'quant' && <QuantView sid={signalId} select={setSignalId} onChart={() => go('desk')}/>}
    {screen === 'assets' && <main className="tr-assets tr-paper"><div className="tr-row"><h2>模拟账户</h2><button className="tr-link" onClick={() => s.openWin('role','hall')}>切换身份 <ChevronRight size={15}/></button></div>
      <PortfolioView tab={tab} onTab={setTab}/></main>}
  </div>
}
