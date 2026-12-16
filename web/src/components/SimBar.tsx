import { useState } from 'react'
import { cls, fmt, WEEK } from '../api'
import { useSim } from '../store'
import { IconFlag, IconNext, IconPause, IconPlay, Mark } from './Icons'

const SPEEDS = [1, 5, 20, 60]

export function phaseTone(phase: string | undefined, paused?: boolean) {
  if (paused) return 'paused'
  if (!phase) return 'idle'
  if (phase === 'CONTINUOUS') return 'live'
  if (phase === 'CLOSED') return 'closed'
  return 'auction'
}

const SHORT_PHASE: Record<string, string> = {
  OPEN_AUCTION: '集合竞价', OPEN_AUCTION_NC: '集合竞价', PRE_OPEN: '待开盘', CONTINUOUS: '交易中', CLOSE_AUCTION: '收盘竞价', CLOSED: '已收盘',
}
const shortPhase = (phase?: string, paused?: boolean) => (paused ? '已暂停' : phase ? SHORT_PHASE[phase] ?? phase : '连接中')

const shortWeek = (date: string) => {
  const d = new Date(`${date}T00:00:00`)
  return Number.isNaN(d.getTime()) ? '' : `周${WEEK[d.getDay()]}`
}

export function SimBar({ wide }: { wide: boolean }) {
  const { status, ctl, conn } = useSim()
  const [busy, setBusy] = useState<string | null>(null)
  const run = async (label: string, action: string, value?: number | boolean) => {
    if (busy) return
    setBusy(label)
    try { await ctl(action, value) } finally { setBusy(null) }
  }
  const tone = phaseTone(status?.phase, status?.paused)
  const phaseText = status ? (status.paused ? `${status.phase_cn} · 已暂停` : status.phase_cn) : '连接中'
  const speedOn = (s: number) => !!status && Math.abs(status.speed - s) < 1e-6
  const setSpeed = (s: number) => run('', 'speed', s).then(() => { if (status?.paused) ctl('resume') })

  const controls = (
    <div className="sb-ctl">
      <button className={`sb-btn icon ${status?.paused ? 'on' : ''}`} title={status?.paused ? '继续' : '暂停'}
        onClick={() => ctl(status?.paused ? 'resume' : 'pause')}>
        {status?.paused ? <IconPlay size={14} /> : <IconPause size={14} />}{wide && <span>{status?.paused ? '继续' : '暂停'}</span>}
      </button>
      <div className="sb-seg" role="group" aria-label="模拟速度">
        {SPEEDS.map((s) => (
          <button key={s} className={speedOn(s) ? 'on' : ''} onClick={() => setSpeed(s)}>{s}×</button>
        ))}
      </div>
      {wide && (
        <button className="sb-btn" disabled={!!busy} onClick={() => run('正在推进到收盘…', 'run_to_close')} title="把今天快进到 15:00 收盘">
          <IconFlag size={14} /><span>到收盘</span>
        </button>
      )}
      <button className="sb-btn primary" disabled={!!busy} onClick={() => run('正在推进到下一交易日…', 'next_day')} title="结束今天并开始下一个模拟交易日">
        <IconNext size={14} /><span>{wide ? '下一交易日' : '下一日'}</span>
      </button>
    </div>
  )

  if (!wide) {
    return (
      <div className="simbar narrow">
        <span className={`sb-phase ${tone}`}><i />{busy ? '推进中…' : shortPhase(status?.phase, status?.paused)}</span>
        <span className="sb-tclk">
          <span className="sb-clock num">{status?.time ?? '--:--:--'}</span>
          <span className="sb-date num">{status ? `${status.date.slice(5)} ${shortWeek(status.date)}` : ''}</span>
        </span>
        <span className="grow" />
        {controls}
      </div>
    )
  }

  return (
    <div className="simbar wide">
      <div className="sb-brand"><Mark size={26} /><b>模拟炒股</b><span className="sb-tag">虚拟资金</span></div>
      <div className="sb-idx num">
        {status?.indices.map((i) => {
          const c = cls(i.last, i.prev_close)
          return (
            <div key={i.symbol} className="sb-ix">
              <span className="n">{i.name}</span>
              <span className={`v ${c}`}>{i.last.toFixed(2)}</span>
              <span className={`p ${c}`} title={`${fmt.chg(i.change)}`}>{fmt.pct(i.pct)}</span>
            </div>
          )
        })}
      </div>
      <span className="grow" />
      <div className="sb-time">
        <span className="sb-date num" title={status ? `第${status.day_index + 1}个模拟交易日` : ''}>{status ? `${status.date} ${shortWeek(status.date)} · 第${status.day_index + 1}日` : ''}</span>
        <span className="sb-clock num">{status?.time ?? '--:--:--'}</span>
        <span className={`sb-phase ${tone}`}><i />{busy || phaseText}</span>
      </div>
      {controls}
      <span className={`sb-conn ${conn ? 'ok' : ''}`} title={conn ? '行情连接正常' : '正在连接行情…'} />
    </div>
  )
}
