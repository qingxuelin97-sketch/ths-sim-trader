import { api, type Board, type FallbackCtx, type SortKey } from './api'
import type { MarketRow } from './types'

/** 每次按 offset 取 100 行（虚拟滚动窗口） */
export const BLOCK = 100

/**
 * 报价表数据模型：服务端排序 + 按 100 行分块懒加载。
 * 存在 store 里（不随页面卸载），个股页的 PgUp/PgDn 也用它找上一只/下一只。
 */
export class TableModel {
  board: Board = 'watch'
  sort: SortKey | '' = ''
  desc = true
  total = -1                      // -1 = 尚未加载
  rows: (MarketRow | undefined)[] = []
  error = ''
  private stamp = new Map<number, number>()
  private inflight = new Map<number, Promise<void>>()
  private gen = 0
  private listeners = new Set<() => void>()
  version = 0

  constructor(private ctx: () => FallbackCtx) {}

  get key() { return `${this.board}|${this.sort}|${this.desc ? 1 : 0}` }

  setQuery(board: Board, sort: SortKey | '', desc: boolean) {
    if (board === this.board && sort === this.sort && desc === this.desc) return
    this.board = board
    this.sort = sort
    this.desc = desc
    this.reset()
  }

  /** 清空缓存（自选股增删、持仓变化后） */
  reset() {
    this.gen += 1
    this.total = -1
    this.rows = []
    this.error = ''
    this.stamp.clear()
    this.inflight.clear()
    this.emit()
  }

  private lastRange: [number, number] | null = null

  /** 报价表可见区间（记录下来，失效后立即按此区间重取） */
  view(from: number, to: number, maxAge = 2000): Promise<void> {
    this.lastRange = [from, to]
    return this.ensure(from, to, maxAge)
  }

  /** 数据过期（自选/持仓变化、换日）：保留旧行，立即重取可见区间 */
  invalidate() {
    this.gen += 1
    this.inflight.clear()
    this.stamp.clear()
    const [a, b] = this.lastRange ?? [0, BLOCK]
    void this.ensure(a, b, 0)
  }

  /** 让 [from, to) 覆盖的块不旧于 maxAge 毫秒 */
  ensure(from: number, to: number, maxAge = 2000): Promise<void> {
    const lo = Math.max(0, Math.floor(from / BLOCK) * BLOCK)
    const hiRow = this.total >= 0 ? Math.min(to, this.total) : to
    const jobs: Promise<void>[] = []
    for (let b = lo; b < Math.max(hiRow, lo + 1); b += BLOCK) {
      const t = this.stamp.get(b)
      if (t !== undefined && Date.now() - t < maxAge) continue
      jobs.push(this.fetchBlock(b))
      if (this.total >= 0 && b + BLOCK >= this.total) break
    }
    return Promise.all(jobs).then(() => undefined)
  }

  private fetchBlock(start: number): Promise<void> {
    const cur = this.inflight.get(start)
    if (cur) return cur
    const g = this.gen
    const p = api.marketTable({ board: this.board, sort: this.sort, desc: this.desc, offset: start, limit: BLOCK }, this.ctx())
      .then((r) => {
        if (g !== this.gen) return
        this.error = ''
        this.total = r.total
        if (this.rows.length > r.total) this.rows.length = r.total
        r.rows.forEach((row, i) => { this.rows[start + i] = row })
        this.stamp.set(start, Date.now())
        this.emit()
      })
      .catch((e) => {
        if (g !== this.gen) return
        this.error = String(e?.message ?? e)
        if (this.total < 0) this.total = 0
        this.emit()
      })
      .finally(() => { if (this.inflight.get(start) === p) this.inflight.delete(start) })
    this.inflight.set(start, p)
    return p
  }

  row(i: number): MarketRow | undefined { return this.rows[i] }

  indexOf(sym: string): number {
    for (let i = 0; i < this.rows.length; i++) if (this.rows[i]?.symbol === sym) return i
    return -1
  }

  /** 取第 i 行（必要时向服务端拉取所在块） */
  async fetchRow(i: number): Promise<MarketRow | undefined> {
    if (i < 0) return undefined
    if (!this.rows[i]) await this.ensure(i, i + 1, 60000)
    return this.rows[i]
  }

  subscribe(fn: () => void) {
    this.listeners.add(fn)
    return () => { this.listeners.delete(fn) }
  }

  private emit() {
    this.version += 1
    for (const fn of this.listeners) fn()
  }
}
