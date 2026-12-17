import { fmt, sgn } from '../api'
import { useSim } from '../store'

const SPEEDS = [1, 5, 20, 60]

export function TopBar({ onOpenSearch }: { onOpenSearch: () => void }) {
  const { status, conn, ctl, workbench, theme, setTheme, palette, setPalette, setRoleHallOpen, setRightTab } = useSim()

  const role = workbench?.role
  const breaches = workbench?.compliance.breach_count ?? 0
  const regime = status?.session_regime ?? 'OPEN_PRIME'
  const regimeCls = regime === 'MIDDAY_LULL' ? 'lull' : regime === 'CLOSE_FOCUS' ? 'focus' : 'prime'
  const watchPct = Math.round((status?.watch_rate ?? 1) * 100)

  // Show 4 flagship indices across CN + US (SSE, ChiNext, BSE50, NDX)
  const keySyms = ['sh000001', 'sz399006', 'bj899050', 'usNDX']
  const indices = (status?.indices || []).filter((i) => keySyms.includes(i.symbol))

  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-mark">QD</div>
        <div>
          <span className="brand-name">QUANT·DESK v3</span>
          <span className="brand-sub">A股 · 北证 · 美股 全市场沙盘</span>
        </div>
      </div>

      <button className="role-pill" onClick={() => setRoleHallOpen(true)} title="打开主控身份与资金规模大厅">
        <span className="role-dot" style={{ background: role?.accent || '#3b82f6' }} />
        <span className="role-pill-name">{role?.short || '主力/游资'}</span>
        <span className="role-pill-tier num">{role?.tier_info?.label || '100万'}</span>
        <span className={`role-pill-status ${breaches > 0 ? 'breach' : 'ok'}`}>
          {breaches > 0 ? `违约 ${breaches}` : '合规'}
        </span>
      </button>

      <div className="idx-strip">
        {indices.map((i) => (
          <div key={i.symbol} className="idx-chip">
            <span className="idx-name">{i.name.replace('指数', '').replace('100', '')}</span>
            <span className={`idx-val num ${sgn(i.pct)}`}>{fmt.p(i.last, 2)}</span>
            <span className={`num ${sgn(i.pct)}`}>{fmt.pct(i.pct)}</span>
          </div>
        ))}
      </div>

      {status && (
        <div className={`session-pill ${regimeCls}`} title="四时段真实盯盘节律：开盘与尾盘流动性最强，午盘冷清分化">
          <span>{status.session_regime_cn || status.phase_cn}</span>
          <span className="num">盯盘 {watchPct}%</span>
        </div>
      )}

      <div className="clock-grp">
        <span className={`conn-dot ${conn ? '' : 'off'}`} title={conn ? '引擎运行中' : '引擎加载中'} />
        <span className="clock-time num">{status?.time || '09:15:00'}</span>
        <span className="clock-date num">{status?.date || ''}</span>
      </div>

      <div className="ctl-grp">
        <button className={`tbtn ${status?.paused ? 'on' : ''}`} onClick={() => ctl(status?.paused ? 'resume' : 'pause')}>
          {status?.paused ? '▶ 继续' : '⏸ 暂停'}
        </button>
        {SPEEDS.map((sp) => (
          <button key={sp} className={`tbtn num ${status?.speed === sp ? 'on' : ''}`} onClick={() => ctl('speed', sp)}>
            {sp}×
          </button>
        ))}
        <button className="tbtn" onClick={() => ctl('run_to_close')} title="加速模拟到今日收盘并生成复盘体检">
          到收盘
        </button>
        <button className="tbtn" onClick={() => ctl('next_day')} title="跳至下一交易日">
          下一日
        </button>
      </div>

      <div className="ctl-grp">
        <button className="tbtn" onClick={onOpenSearch} title="全局搜索 (支持代码/拼音首字母)">
          ⌘K
        </button>
        <button
          className="tbtn"
          onClick={() => setTheme(theme === 'obsidian' ? 'ivory' : 'obsidian')}
          title="切换暗夜专业终端 / 清雅晨间投研主题"
        >
          {theme === 'obsidian' ? '☀ 清雅' : '☾ 暗夜'}
        </button>
        <button
          className="tbtn"
          onClick={() => setPalette(palette === 'cn' ? 'us' : 'cn')}
          title="切换红涨绿跌 (A股) / 绿涨红跌 (美股)"
        >
          {palette === 'cn' ? '红涨' : '绿涨'}
        </button>
        <button className="tbtn" onClick={() => setRightTab('guide')} title="打开新手副手、通关任务与金融词典">
          引导
        </button>
        <button
          className="tbtn danger"
          onClick={() => { if (window.confirm('确认重置整个模拟盘进度与账户？')) ctl('reset_account') }}
          title="重置账户与行情日期"
        >
          重置
        </button>
      </div>
    </header>
  )
}
