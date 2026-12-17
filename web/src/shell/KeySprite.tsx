import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useSim, type Sim } from '../store'
import type { SearchHit } from '../types'

/** 键盘精灵命令（同花顺数字快捷键） */
interface Cmd { cmd: string; label: string; run: (s: Sim) => void }
const CMDS: Cmd[] = [
  { cmd: '05', label: '分时/K线切换', run: (s) => s.openStock(s.sym, s.chartMode === 'min' || s.chartMode === 'min5' ? 'day' : 'min') },
  { cmd: '06', label: '自选股', run: (s) => s.setBoard('watch') },
  { cmd: '10', label: '个股资料', run: (s) => { s.openStock(s.sym); s.setInfoTab('zhi') } },
  { cmd: '60', label: '沪深京A股涨幅排名', run: (s) => { s.setBoard('all'); s.setSort('pct', true) } },
  { cmd: '61', label: '上证A股涨幅排名', run: (s) => { s.setBoard('sh'); s.setSort('pct', true) } },
  { cmd: '63', label: '深证A股涨幅排名', run: (s) => { s.setBoard('sz'); s.setSort('pct', true) } },
  { cmd: '66', label: '持仓股', run: (s) => s.setBoard('hold') },
  { cmd: '68', label: '科创板涨幅排名', run: (s) => { s.setBoard('kcb'); s.setSort('pct', true) } },
]

type Row = { kind: 'cmd'; c: Cmd } | { kind: 'stock'; h: SearchHit }

function useHits(q: string): Row[] {
  const [hits, setHits] = useState<SearchHit[]>([])
  useEffect(() => {
    const k = q.trim()
    if (!k) { setHits([]); return }
    let alive = true
    const id = window.setTimeout(() => {
      api.search(k, 12).then((r) => { if (alive) setHits(r) }).catch(() => { if (alive) setHits([]) })
    }, 60)
    return () => { alive = false; clearTimeout(id) }
  }, [q])
  const k = q.trim()
  const cmds: Row[] = CMDS.filter((c) => c.cmd === k).map((c) => ({ kind: 'cmd', c }))
  return [...cmds, ...hits.map((h) => ({ kind: 'stock', h }) as Row)]
}

function HitList({ rows, sel, onPick, onHover }: { rows: Row[]; sel: number; onPick: (r: Row) => void; onHover: (i: number) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current?.children[sel] as HTMLElement | undefined
    el?.scrollIntoView({ block: 'nearest' })
  }, [sel])
  return (
    <div className="ks-list" ref={ref}>
      {rows.map((r, i) => (
        <div
          key={r.kind === 'cmd' ? `c${r.c.cmd}` : r.h.symbol}
          className={`ks-row ${i === sel ? 'on' : ''}`}
          onMouseDown={(e) => { e.preventDefault(); onPick(r) }}
          onMouseEnter={() => onHover(i)}
        >
          {r.kind === 'cmd' ? (
            <>
              <span className="ks-code num">{r.c.cmd}</span>
              <span className="ks-name">{r.c.label}</span>
              <span className="ks-mk">命令</span>
            </>
          ) : (
            <>
              <span className="ks-code num">{r.h.code}</span>
              <span className="ks-name">{r.h.name}</span>
              <span className="ks-mk">{r.h.board_cn}</span>
            </>
          )}
        </div>
      ))}
    </div>
  )
}

/** 回车时结果尚未返回：完整代码/拼音直接查询后打开第一条 */
function pickLater(q: string, choose: (r: Row | undefined) => void) {
  const k = q.trim()
  const cmd = CMDS.find((c) => c.cmd === k)
  if (cmd) { choose({ kind: 'cmd', c: cmd }); return }
  if (!k) return
  api.search(k, 1).then((h) => { if (h[0]) choose({ kind: 'stock', h: h[0] }) }).catch(() => {})
}

function usePick() {
  const s = useSim()
  return (r: Row) => {
    if (r.kind === 'cmd') { r.c.run(s); return }
    s.setSym(r.h.symbol)
    s.openStock(r.h.symbol)
  }
}

/** 键盘精灵：在任意位置敲数字/字母弹出（右下角） */
export function KeySprite() {
  const { spriteSeed, closeSprite } = useSim()
  const pick = usePick()
  const [q, setQ] = useState('')
  const [sel, setSel] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const rows = useHits(q)

  // 同步聚焦：保证连续快速输入的后续按键直接进入精灵输入框
  useLayoutEffect(() => {
    if (spriteSeed === null) return
    setQ(spriteSeed)
    setSel(0)
    inputRef.current?.focus()
  }, [spriteSeed])
  useEffect(() => { setSel(0) }, [q])

  if (spriteSeed === null) return null
  const choose = (r: Row | undefined) => {
    if (!r) return
    closeSprite()
    pick(r)
  }
  return (
    <div className="ks" onMouseDown={(e) => e.stopPropagation()}>
      <div className="ks-t">
        <span>键盘精灵</span>
        <button className="win-x" onClick={closeSprite} title="关闭">×</button>
      </div>
      <input
        ref={inputRef}
        className="ks-in num"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setSel((v) => Math.min(rows.length - 1, v + 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setSel((v) => Math.max(0, v - 1)) }
          else if (e.key === 'PageDown') { e.preventDefault(); setSel((v) => Math.min(rows.length - 1, v + 8)) }
          else if (e.key === 'PageUp') { e.preventDefault(); setSel((v) => Math.max(0, v - 8)) }
          else if (e.key === 'Enter') { e.preventDefault(); const r = rows[sel] ?? rows[0]; if (r) choose(r); else pickLater(q, choose) }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeSprite() }
        }}
        onBlur={() => window.setTimeout(() => { if (document.activeElement !== inputRef.current) closeSprite() }, 120)}
        spellCheck={false}
        autoComplete="off"
      />
      <HitList rows={rows} sel={sel} onPick={choose} onHover={setSel} />
      {q.trim() && rows.length === 0 && <div className="ks-empty">无匹配的证券</div>}
    </div>
  )
}

/** 工具栏搜索框（代码/名称/拼音），下拉同键盘精灵 */
export function SearchBox({ placeholder }: { placeholder: string }) {
  const pick = usePick()
  const [q, setQ] = useState('')
  const [focus, setFocus] = useState(false)
  const [sel, setSel] = useState(0)
  const rows = useHits(q)
  useEffect(() => { setSel(0) }, [q])
  const choose = (r: Row | undefined) => {
    if (!r) return
    setQ('')
    ;(document.activeElement as HTMLElement | null)?.blur()
    pick(r)
  }
  return (
    <div className="sb">
      <input
        value={q}
        placeholder={placeholder}
        onChange={(e) => setQ(e.target.value)}
        onFocus={() => setFocus(true)}
        onBlur={() => window.setTimeout(() => setFocus(false), 150)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setSel((v) => Math.min(rows.length - 1, v + 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setSel((v) => Math.max(0, v - 1)) }
          else if (e.key === 'Enter') { e.preventDefault(); const r = rows[sel] ?? rows[0]; if (r) choose(r); else pickLater(q, choose) }
          else if (e.key === 'Escape') { setQ(''); (e.target as HTMLInputElement).blur() }
        }}
        spellCheck={false}
        autoComplete="off"
      />
      {focus && q.trim() && (
        <div className="sb-drop">
          <HitList rows={rows} sel={sel} onPick={choose} onHover={setSel} />
          {rows.length === 0 && <div className="ks-empty">无匹配的证券</div>}
        </div>
      )}
    </div>
  )
}
