import type { Frame } from './types'

export interface BootState {
  staticMode: boolean
  ready: boolean
  stage: string
  pct: number
  saveError?: string | null
  error: string | null
}

const LS_STATE = 'ths.sim.v2.state'

export function isStaticBrowserMode(): boolean {
  if (typeof window === 'undefined') return false
  if ((import.meta as any).env?.VITE_STATIC_MODE === '1') return true
  const h = window.location.hostname
  return h.endsWith('.github.io') || h === 'github.io' || window.location.protocol === 'file:'
}

type Pending = { resolve: (v: any) => void; reject: (e: Error) => void }

class WorkerBridge {
  private worker: Worker | null = null
  private seq = 1
  private pending = new Map<number, Pending>()
  private frameListeners = new Set<(f: Frame) => void>()
  private stateListeners = new Set<(ok: boolean) => void>()
  private bootListeners = new Set<(b: BootState) => void>()
  private subSym = ''
  private readyResolve: (() => void) | null = null
  private readyPromise: Promise<void>
  bootState: BootState = {
    staticMode: isStaticBrowserMode(),
    ready: !isStaticBrowserMode(),
    stage: '正在准备模拟引擎…',
    pct: 5,
    error: null,
  }

  constructor() {
    this.readyPromise = new Promise<void>((res) => {
      this.readyResolve = res
    })
  }

  private emitBoot() {
    const snap = { ...this.bootState }
    for (const cb of this.bootListeners) cb(snap)
  }

  ensureStarted() {
    if (this.worker || !this.bootState.staticMode) return
    const workerUrl = new URL('./sim-worker.js', window.location.href).href
    this.worker = new Worker(workerUrl)
    this.worker.onmessage = (ev: MessageEvent) => {
      const m = ev.data || {}
      if (m.type === 'boot') {
        this.bootState = { ...this.bootState, stage: m.stage, pct: m.pct, error: null }
        this.emitBoot()
      } else if (m.type === 'ready') {
        this.bootState = { ...this.bootState, ready: true, stage: '已就绪', pct: 100, error: null }
        this.emitBoot()
        this.readyResolve?.()
        for (const cb of this.stateListeners) cb(true)
        if (this.subSym) this.worker?.postMessage({ type: 'sub', symbol: this.subSym })
      } else if (m.type === 'boot_error') {
        this.bootState = { ...this.bootState, ready: false, error: m.message || '引擎启动失败' }
        this.emitBoot()
      } else if (m.type === 'frame' && m.data) {
        for (const cb of this.frameListeners) cb(m.data as Frame)
      } else if (m.type === 'saved' || m.type === 'save_error') {
        if (m.type === 'saved') {
          try { localStorage.removeItem(LS_STATE) } catch { /* legacy data */ }
        }
        this.bootState = { ...this.bootState, saveError: m.type === 'saved' ? null : m.message }
        this.emitBoot()
      } else if (m.type === 'rpc_res') {
        const p = this.pending.get(m.id)
        if (!p) return
        this.pending.delete(m.id)
        if (m.ok) p.resolve(m.data)
        else p.reject(new Error(m.err || '请求失败'))
      }
    }
    this.worker.onerror = (e) => {
      this.bootState = { ...this.bootState, error: e.message || 'Worker 运行异常' }
      this.emitBoot()
    }
    let savedState: string | null = null
    try { savedState = localStorage.getItem(LS_STATE) } catch { /* ignore */ }
    this.worker.postMessage({ type: 'boot', savedState })
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) this.worker?.postMessage({ type: 'save' })
    })
  }

  async rpc<T>(method: string, args: Record<string, unknown> = {}): Promise<T> {
    this.ensureStarted()
    if (!this.bootState.ready) {
      await this.readyPromise
    }
    return new Promise<T>((resolve, reject) => {
      const id = this.seq++
      this.pending.set(id, { resolve, reject })
      this.worker!.postMessage({ type: 'rpc', id, method, args })
    })
  }

  openSocket(onFrame: (m: Frame) => void, onState: (ok: boolean) => void) {
    this.ensureStarted()
    this.frameListeners.add(onFrame)
    this.stateListeners.add(onState)
    onState(this.bootState.ready)
    return {
      sub: (s: string) => {
        this.subSym = s
        this.worker?.postMessage({ type: 'sub', symbol: s })
      },
      close: () => {
        this.frameListeners.delete(onFrame)
        this.stateListeners.delete(onState)
      },
    }
  }

  onBoot(cb: (b: BootState) => void): () => void {
    this.bootListeners.add(cb)
    cb({ ...this.bootState })
    if (this.bootState.staticMode) this.ensureStarted()
    return () => { this.bootListeners.delete(cb) }
  }
}

export const workerBridge = new WorkerBridge()
