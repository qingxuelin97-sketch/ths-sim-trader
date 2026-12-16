import { useEffect, useRef, useState } from 'react'

/** Fetch now and every `ms` while mounted; reset when deps change. `fn = null` disables. */
export function usePoll<T>(fn: (() => Promise<T>) | null, deps: unknown[], ms = 0): T | null {
  const [data, setData] = useState<T | null>(null)
  const fnRef = useRef(fn)
  fnRef.current = fn
  useEffect(() => {
    if (!fnRef.current) { setData(null); return }
    let alive = true
    setData(null)
    const run = () => {
      const f = fnRef.current
      if (!f) return
      f().then((d) => { if (alive) setData(d) }).catch(() => { /* keep last */ })
    }
    run()
    const id = ms ? window.setInterval(run, ms) : 0
    return () => { alive = false; if (id) clearInterval(id) }
  }, [...deps, fn === null])
  return data
}

export function useMedia(query: string): boolean {
  const [ok, setOk] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const m = window.matchMedia(query)
    const on = () => setOk(m.matches)
    m.addEventListener('change', on)
    on()
    return () => m.removeEventListener('change', on)
  }, [query])
  return ok
}

/** previous value of a variable (for flash-on-change effects) */
export function usePrevious<T>(v: T): T | undefined {
  const r = useRef<T>()
  useEffect(() => { r.current = v }, [v])
  return r.current
}
