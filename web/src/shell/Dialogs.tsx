import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useSim } from '../store'
import { MsgIconSvg } from './Icons'

/** 模态消息框（同花顺/Windows 风格）：提示 / 委托确认 / 拒单原因 */
export function MsgBoxHost() {
  const { msg } = useSim()
  const okRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!msg) return
    const onKey = (e: KeyboardEvent) => {
      const k = e.key
      if (k === 'Enter' && (document.activeElement === cancelRef.current || (document.activeElement as HTMLElement)?.classList.contains('win-x'))) {
        e.preventDefault(); e.stopPropagation(); msg.resolve(false); return
      }
      if (k === 'Enter' || (msg.kind === 'confirm' && (k === 'y' || k === 'Y'))) {
        e.preventDefault(); e.stopPropagation(); msg.resolve(true)
      } else if (k === 'Escape' || (msg.kind === 'confirm' && (k === 'n' || k === 'N'))) {
        e.preventDefault(); e.stopPropagation(); msg.resolve(false)
      } else if (k === 'Tab' || k === 'ArrowLeft' || k === 'ArrowRight') {
        // 允许在按钮间切换
      } else {
        e.stopPropagation()
        if (/^F\d+$/.test(k)) e.preventDefault()
      }
    }
    window.addEventListener('keydown', onKey, true)
    const t = window.setTimeout(() => okRef.current?.focus(), 0)
    return () => { window.removeEventListener('keydown', onKey, true); clearTimeout(t) }
  }, [msg])

  if (!msg) return null
  return (
    <div className="mb-mask" onMouseDown={(e) => e.stopPropagation()}>
      <div className="msgbox" role="dialog" aria-modal="true" aria-label={msg.title}>
        <div className="win-tb">
          <span className="win-title">{msg.title}</span>
          <button className="win-x" onClick={() => msg.resolve(false)} title="关闭">×</button>
        </div>
        <div className="msg-body">
          <MsgIconSvg kind={msg.icon} />
          <div className="msg-text">{msg.body}</div>
        </div>
        <div className="msg-btns">
          {msg.kind === 'confirm' ? (
            <>
              <button ref={okRef} className="btn btn-def" onClick={() => msg.resolve(true)}>{msg.yes ?? '是(Y)'}</button>
              <button ref={cancelRef} className="btn" onClick={() => msg.resolve(false)}>{msg.no ?? '否(N)'}</button>
            </>
          ) : (
            <button ref={okRef} className="btn btn-def" onClick={() => msg.resolve(true)}>确定</button>
          )}
        </div>
      </div>
    </div>
  )
}

/** 右下角成交回报 / 监管提示 */
export function ToastHost() {
  const { toasts, dismiss } = useSim()
  if (!toasts.length) return null
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div key={t.id} className={`toast t-${t.kind}`} onClick={() => dismiss(t.id)}>
          <div className="toast-t">{t.title}<span className="toast-x">×</span></div>
          {t.text && <div className="toast-b">{t.text}</div>}
        </div>
      ))}
    </div>
  )
}

export interface CtxItem { label: string; run?: () => void; sep?: boolean; disabled?: boolean; key?: string }

/** 右键菜单 */
export function ContextMenu({ x, y, items, onClose }: { x: number; y: number; items: CtxItem[]; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState({ x, y })
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const r = el.getBoundingClientRect()
    setPos({ x: Math.min(x, window.innerWidth - r.width - 4), y: Math.min(y, window.innerHeight - r.height - 4) })
  }, [x, y])
  useEffect(() => {
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) onClose() }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('blur', onClose)
    return () => {
      window.removeEventListener('mousedown', onDown)
      window.removeEventListener('keydown', onKey, true)
      window.removeEventListener('blur', onClose)
    }
  }, [onClose])
  return (
    <div ref={ref} className="ctx-menu mb-drop" style={{ left: pos.x, top: pos.y }} onContextMenu={(e) => e.preventDefault()}>
      {items.map((it, i) => (it.sep
        ? <div key={i} className="mb-sep" />
        : (
          <button key={i} className="mb-item" disabled={it.disabled} onClick={() => { onClose(); it.run?.() }}>
            <span className="mb-chk" />
            <span className="mb-lbl">{it.label}</span>
            <span className="mb-key">{it.key ?? ''}</span>
          </button>
        )))}
    </div>
  )
}

/** 同花顺风格分组框 */
export function Group({ title, extra, children, className }: { title: ReactNode; extra?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`grp ${className ?? ''}`}>
      <div className="grp-t"><span>{title}</span>{extra && <span className="grp-x">{extra}</span>}</div>
      <div className="grp-b">{children}</div>
    </section>
  )
}

/** 窗口内标签页 */
export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: [T, ReactNode][]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="wtabs">
      {tabs.map(([k, l]) => (
        <button key={k} className={`wtab ${value === k ? 'on' : ''}`} onClick={() => onChange(k)}>{l}</button>
      ))}
    </div>
  )
}
