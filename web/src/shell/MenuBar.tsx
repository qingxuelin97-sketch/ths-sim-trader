import { useEffect, useRef, useState } from 'react'
import { api, fmt, weekShort, type Board } from '../api'
import { BOARD_CN, useSim, type ChartMode, type InfoTab, type WinId } from '../store'

type Item =
  | { sep: true }
  | { label: string; key?: string; run: () => void; checked?: boolean; disabled?: boolean }

const SEP: Item = { sep: true }

/** 顶部菜单栏：系统 功能 报价 分析 交易 智能 工具 帮助 + 右侧身份/资产/时钟/速度 */
export function MenuBar() {
  const s = useSim()
  const {
    status, account, workbench, sym, page, tradeOpen, confirmOrders, orderPrefs, setOrderPrefs, palette, watch,
    setBoard, openStock, backToList, setInfoTab, openTrade, setTradeOpen, openWin, setConfirmOrders, setPalette,
    ctl, confirm, toggleWatch, chartMode,
  } = s
  const [open, setOpen] = useState<string | null>(null)
  const barRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (!barRef.current?.contains(e.target as Node)) setOpen(null) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); setOpen(null) } }
    window.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey, true)
    return () => { window.removeEventListener('mousedown', onDown); window.removeEventListener('keydown', onKey, true) }
  }, [open])

  const stock = (mode?: ChartMode, tab?: InfoTab) => () => { openStock(sym, mode); if (tab) setInfoTab(tab) }
  const win = (id: WinId, tab?: string) => () => openWin(id, tab)
  const board = (b: Board) => () => setBoard(b)
  const speed = status?.speed ?? 1
  const inWatch = watch.includes(sym)
  const reset = async () => {
    if (await confirm('确认清空当前模拟进度并重置账户？此操作不可恢复。', { title: '重置账户', icon: 'warn' })) ctl('reset_account')
  }

  const MENUS: [string, Item[]][] = [
    ['系统', [
      { label: '显示交易面板', key: 'F12', checked: tradeOpen, run: () => setTradeOpen(!tradeOpen) },
      { label: '下单前确认', checked: confirmOrders, run: () => setConfirmOrders(!confirmOrders) },
      { label: '下单后保留数量', checked: orderPrefs.keepQty, run: () => setOrderPrefs({ keepQty: !orderPrefs.keepQty }) },
      { label: '双击五档直接下单', checked: orderPrefs.dblClick, run: () => setOrderPrefs({ dblClick: !orderPrefs.dblClick }) },
      { label: '默认委托价：对手价', checked: orderPrefs.priceMode === 'opp', run: () => setOrderPrefs({ priceMode: 'opp' }) },
      { label: '默认委托价：最新价', checked: orderPrefs.priceMode === 'last', run: () => setOrderPrefs({ priceMode: 'last' }) },
      { label: '默认委托价：本方价', checked: orderPrefs.priceMode === 'own', run: () => setOrderPrefs({ priceMode: 'own' }) },
      SEP,
      { label: '红涨绿跌', checked: palette === 'cn', run: () => setPalette('cn') },
      { label: '绿涨红跌', checked: palette === 'us', run: () => setPalette('us') },
      SEP,
      { label: '收盘后自动进入下一交易日', checked: !!status?.auto_next_day, run: () => ctl('auto_next_day', !status?.auto_next_day) },
      SEP,
      { label: '保存模拟进度', run: async () => {
        try {
          const saved = await api.control('save')
          s.toast('info', `进度已保存至 ${saved.date} ${saved.time}`)
        } catch (e: any) { s.alert(`保存失败：${e.message}`, { icon: 'error' }) }
      } },
      { label: '重置模拟账户…', run: reset },
    ]],
    ['功能', [
      { label: '行情报价表', key: 'Esc', run: backToList },
      { label: '个股分时', key: 'F5', run: stock('min') },
      { label: '个股K线', run: stock('day') },
      SEP,
      { label: inWatch ? '删除自选股' : '加入自选股', key: inWatch ? 'Del' : 'Ins', run: () => toggleWatch(sym) },
      SEP,
      { label: '短线精灵', run: win('shortline') },
      { label: '预警…', run: win('alerts') },
      { label: '龙虎榜', run: win('lhb') },
      { label: '权益披露 / 举牌 / 公告', run: win('disclose') },
      { label: '账户总览', run: win('portfolio') },
      { label: '监管档案', run: win('review', 'debrief') },
      SEP,
      { label: '董事会与考核…', run: win('board') },
      { label: '上市公司控制权（股东会）…', run: win('board', 'control') },
    ]],
    ['报价', [
      { label: '自选股', key: 'F6', checked: page === 'list' && s.board === 'watch', run: board('watch') },
      SEP,
      ...(['all', 'sh', 'sz', 'cyb', 'kcb', 'bj', 'st', 'hold'] as Board[]).map((b) => ({
        label: BOARD_CN[b], checked: page === 'list' && s.board === b, run: board(b),
      } as Item)),
      SEP,
      { label: '美股', checked: page === 'list' && s.board === 'us', run: board('us') },
    ]],
    ['分析', [
      { label: '分时走势', key: 'F5', checked: page === 'stock' && chartMode === 'min', run: stock('min') },
      { label: '五日分时', checked: page === 'stock' && chartMode === 'min5', run: stock('min5') },
      SEP,
      { label: '日K线', checked: page === 'stock' && chartMode === 'day', run: stock('day') },
      { label: '周K线', checked: page === 'stock' && chartMode === 'week', run: stock('week') },
      { label: '月K线', checked: page === 'stock' && chartMode === 'month', run: stock('month') },
      { label: '分钟K线（5分）', checked: page === 'stock' && chartMode === '5m', run: stock('5m') },
      SEP,
      { label: '个股资料', key: 'F10', run: stock(undefined, 'zhi') },
      { label: '资金流向', run: stock(undefined, 'zi') },
      { label: '筹码分布', run: stock(undefined, 'chou') },
      { label: '分价表', run: stock(undefined, 'jia') },
      { label: '成交明细', run: stock(undefined, 'bi') },
      { label: '公告资讯', run: stock(undefined, 'gong') },
    ]],
    ['交易', [
      { label: '买入', key: 'F1', run: () => openTrade('buy') },
      { label: '卖出', key: 'F2', run: () => openTrade('sell') },
      { label: '撤单', key: 'F3', run: () => openTrade('cancel') },
      { label: '查询', key: 'F4', run: () => openTrade('funds') },
      { label: '资金流水', run: win('portfolio', 'ledger') },
      { label: '盈亏分析', run: win('portfolio', 'performance') },
      { label: '交易日志（回合复盘）', run: win('portfolio', 'journal') },
      { label: '成本分析', run: win('portfolio', 'tca') },
      { label: '合规报告', run: win('portfolio', 'compliance') },
      { label: '审计日志', run: win('portfolio', 'audit') },
      { label: '风控熔断 / 紧急停止…', run: win('portfolio', 'risk') },
      { label: '压力测试…', run: win('portfolio', 'stress') },
      { label: '条件单与算法单…', run: win('algo') },
      { label: '实盘交易（真实五档）', run: win('live') },
      SEP,
      { label: '规则卡', run: win('role', 'card') },
      { label: '身份账户（切换 / 开户）', run: win('role', 'hall') },
      { label: '身份控制台', run: win('role', 'console') },
      { label: '衍生品', run: win('deriv', 'fut') },
      { label: '融资融券', run: win('deriv', 'margin') },
      { label: '大宗交易', run: win('deriv', 'block') },
      { label: '基金申赎', run: win('fund') },
      { label: '做市台', run: win('mm') },
      { label: '量化策略', run: win('quant') },
      { label: '配资', run: win('funding') },
      SEP,
      { label: '账户总览', run: win('portfolio') },
    ]],
    ['智能', [
      { label: '新手引导', run: win('review', 'guide') },
      { label: '每日复盘', run: win('review', 'debrief') },
      { label: '白话词典', run: win('review', 'glossary') },
      { label: '短线精灵', run: win('shortline') },
      SEP,
      { label: '盘口雷达（主力手法识别）', run: win('radar') },
      { label: '主力跟庄猎手', run: win('hunter') },
      SEP,
      { label: '条件选股…', run: win('research', 'screener') },
      { label: '策略回测…', run: win('research', 'backtest') },
      { label: '组合回测…', run: win('research', 'portfolio') },
      { label: '配对分析…', run: win('research', 'pairs') },
      { label: '相关矩阵…', run: win('research', 'corr') },
      { label: '相对轮动…', run: win('research', 'rrg') },
      SEP,
      { label: 'K线盲练…', run: win('trainer', 'play') },
      { label: '预警…', run: win('alerts') },
    ]],
    ['工具', [
      { label: status?.paused ? '继续' : '暂停', run: () => ctl(status?.paused ? 'resume' : 'pause') },
      SEP,
      ...[1, 5, 20, 60].map((v) => ({ label: `${v}× 速度`, checked: speed === v, run: () => ctl('speed', v) } as Item)),
      SEP,
      { label: '跳过竞价（直接 9:30 开盘）', run: () => ctl('jump_open') },
      { label: '跑到收盘', run: () => ctl('run_to_close') },
      { label: '下一交易日', run: () => ctl('next_day') },
      SEP,
      { label: '主力沙盒（上帝视角）…', run: win('sandbox') },
      SEP,
      { label: '重置账户…', run: reset },
    ]],
    ['帮助', [
      { label: '交易规则', run: win('review', 'rules') },
      { label: '快捷键', run: win('help', 'keys') },
      SEP,
      { label: '关于模拟炒股', run: win('help', 'about') },
    ]],
  ]

  const role = workbench?.role
  const breaches = workbench?.compliance.breach_count ?? 0
  const equity = account?.equity ?? workbench?.derivatives.net_equity ?? null
  const pnl = account?.total_pnl ?? 0

  return (
    <div className="menubar" ref={barRef}>
      <div className="mb-logo"><span className="mb-mark">模</span>模拟炒股</div>
      {MENUS.map(([title, items]) => (
        <div key={title} className="mb-menu">
          <button
            className={`mb-t ${open === title ? 'on' : ''}`}
            onMouseDown={(e) => { e.preventDefault(); setOpen(open === title ? null : title) }}
            onMouseEnter={() => { if (open && open !== title) setOpen(title) }}
          >
            {title}
          </button>
          {open === title && (
            <div className="mb-drop" role="menu">
              {items.map((it, i) => ('sep' in it
                ? <div key={i} className="mb-sep" />
                : (
                  <button
                    key={i}
                    role="menuitem"
                    className="mb-item"
                    disabled={it.disabled}
                    onClick={() => { setOpen(null); it.run() }}
                  >
                    <span className="mb-chk">{it.checked ? '✓' : ''}</span>
                    <span className="mb-lbl">{it.label}</span>
                    <span className="mb-key">{it.key ?? ''}</span>
                  </button>
                )))}
            </div>
          )}
        </div>
      ))}
      <div className="mb-fill" />
      <button className="mb-role" onClick={() => openWin('role', 'hall')} title="身份账户：每个身份独立账户，切换不清空">
        <span className="mb-role-dot" style={{ background: role?.accent || '#E4393C' }} />
        <span>{role?.short ?? '—'}</span>
        <span className="mb-role-cap num">{role?.tier_info?.label ?? ''}</span>
        {breaches > 0 && <span className="mb-badge num" title="合规预警">{breaches}</span>}
      </button>
      <button className="mb-asset" onClick={() => openWin('portfolio')} title="账户总览">
        <span className="mb-k">净资产</span>
        <b className="num">{equity === null ? '--' : fmt.cash(equity)}</b>
        <span className={`num ${pnl > 0 ? 'up' : pnl < 0 ? 'down' : ''}`}>{account ? `${pnl >= 0 ? '+' : ''}${fmt.cash(pnl)}` : ''}</span>
      </button>
      {status?.career && (
        <button className={`mb-career ${status.career.status === 'dismissed' ? 'bad' : ''}`} onClick={() => openWin('board')}
          title="董事会与考核：考核结果、季度目标、成就与称号、事件">
          <span className="mb-k">{status.career.status === 'dismissed' ? '已解聘' : status.career.title}</span>
          {status.career.unread + status.career.open_events > 0 && (
            <span className="mb-badge num">{status.career.unread + status.career.open_events}</span>
          )}
        </button>
      )}
      <div className="mb-clock num" title={status?.session_regime_cn ?? ''}>
        <span>{status?.date ?? '----'}</span>
        <span>{status ? weekShort(status.date) : ''}</span>
        <b>{status?.time ?? '--:--:--'}</b>
        <span className={`mb-phase ph-${(status?.phase ?? '').toLowerCase()}`}>{status?.phase_cn ?? ''}</span>
        {status?.fast_forward && (
          <span className="mb-ff" title={`快进时其余 ${status.fast_forward.paused_stocks} 只完整模拟的股票暂由全市场层推进，收盘前恢复；点「暂停」可停止快进`}>
            快进中 → {status.fast_forward.then === 'next_day' ? '下一交易日' : status.fast_forward.target}
          </span>
        )}
      </div>
      <div className="mb-speed">
        <button className={`sp-b ${status?.paused ? 'on' : ''}`} onClick={() => ctl(status?.paused ? 'resume' : 'pause')} title={status?.paused ? '继续' : '暂停'}>
          {status?.paused ? '▶' : '❚❚'}
        </button>
        {[1, 5, 20, 60].map((v) => (
          <button key={v} className={`sp-b num ${speed === v && !status?.paused ? 'on' : ''}`} onClick={() => ctl('speed', v)}>{v}×</button>
        ))}
      </div>
    </div>
  )
}
