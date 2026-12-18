import { useEffect, useRef, useState } from 'react'
import { api } from '../api'

/** No overlapping RPCs. Discard the previous symbol immediately on a switch. */
export function useFeed<T>(method: string, args: Record<string, unknown>, ms: number, enabled = true, delay = 0) {
  const key = JSON.stringify([method, args])
  const [state, set] = useState<{ key: string; value?: T; error?: string }>({ key: '' })
  useEffect(() => {
    if (!enabled) return
    let active = true, timeout = 0
    async function update() {
      if (!active) return
      if (!document.hidden) {
        try {
          const value = await api.x<T>(method, args)
          if (active) set({ key, value })
        } catch (err: any) {
          if (active) set({ key, error: err?.message || '数据暂不可用' })
        }
      }
      if (active) timeout = window.setTimeout(update, ms)
    }
    timeout = window.setTimeout(update, delay)
    return () => { active = false; clearTimeout(timeout) }
  }, [key, ms, enabled, delay])
  return enabled && state.key === key ? state : { key }
}

export function usePulse(value?: number) {
  const node = useRef<HTMLSpanElement>(null)
  const prev = useRef(value)
  useEffect(() => {
    if (value !== undefined && prev.current !== undefined && value !== prev.current &&
        !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const c = value > prev.current ? 'var(--up)' : 'var(--down)'
      node.current?.animate([{ background: 'color-mix(in srgb, ' + c + ' 20%, transparent)' },
        { background: 'transparent' }], { duration: 420, easing: 'ease-out' })
    }
    prev.current = value
  }, [value])
  return node
}
