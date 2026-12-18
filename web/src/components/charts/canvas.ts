import { useEffect, useRef, useState } from 'react'

/** 红涨绿跌（默认）/ 绿涨红跌 */
export type ColorPalette = 'cn' | 'us'

export interface ChartPalette {
  bg: string; grid: string; gridDark: string; axis: string; text: string; text2: string
  up: string; down: string; flat: string; line: string; avg: string; cross: string; tagBg: string
  ma: string[]; blue: string
}

const RED = '#E4393C'
const GREEN = '#009944'

function computePalette(): ChartPalette {
  const isUS = typeof document !== 'undefined' && document.documentElement.dataset.palette === 'us'
  if (typeof document !== 'undefined' && document.documentElement.dataset.layout === 'terminal') {
    return {
      bg: '#141923', grid: '#252d3b', gridDark: '#30394a', axis: '#95a3b9', text: '#e5edf9', text2: '#9aa9c0',
      up: isUS ? '#28c5a0' : '#ff6173', down: isUS ? '#ff6173' : '#28c5a0', flat: '#b4bfd1',
      line: '#69aaff', avg: '#f3bf66', cross: '#a4b5cc', tagBg: '#435370',
      ma: ['#e0b85d', '#88b9ff', '#bf99ff', '#4dcbb0', '#fb8091'], blue: '#75b4ff',
    }
  }
  return {
    bg: '#FFFFFF',
    grid: '#EBEBEB',
    gridDark: '#C8C8C8',
    axis: '#666666',
    text: '#222222',
    text2: '#888888',
    up: isUS ? GREEN : RED,
    down: isUS ? RED : GREEN,
    flat: '#333333',
    line: '#1E5BC6',              // 分时价格线：深蓝
    avg: '#F5A623',               // 均价线：黄橙
    cross: '#7A7A7A',
    tagBg: '#3C5A8C',
    // MA5 MA10 MA20 MA30 MA60
    ma: ['#333333', '#F5A623', '#C838C8', '#2CA02C', '#1E5BC6'],
    blue: '#1E5BC6',
  }
}

/** 图表配色（随涨跌色切换原地更新） */
export const C: ChartPalette = computePalette()

let themeVersion = 0
const themeListeners = new Set<() => void>()

export function syncChartTheme() {
  Object.assign(C, computePalette())
  themeVersion += 1
  for (const cb of themeListeners) cb()
}

export function useThemeVersion(): number {
  const [v, setV] = useState(themeVersion)
  useEffect(() => {
    const cb = () => setV(themeVersion)
    themeListeners.add(cb)
    return () => { themeListeners.delete(cb) }
  }, [])
  return v
}

export const NUM_FONT = 'Arial,"Microsoft YaHei","PingFang SC","WenQuanYi Zen Hei",sans-serif'
export const font = (px: number, weight = 400) => `${weight} ${px}px ${NUM_FONT}`

export function useCanvas(draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void, deps: unknown[]) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const tv = useThemeVersion()
  useEffect(() => {
    const el = ref.current?.parentElement
    if (!el) return
    const measure = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }))
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    measure()
    return () => ro.disconnect()
  }, [])
  useEffect(() => {
    const cv = ref.current
    if (!cv || size.w === 0 || size.h === 0) return
    const dpr = window.devicePixelRatio || 1
    const W = Math.round(size.w * dpr), H = Math.round(size.h * dpr)
    if (cv.width !== W) cv.width = W
    if (cv.height !== H) cv.height = H
    cv.style.width = `${size.w}px`
    cv.style.height = `${size.h}px`
    const ctx = cv.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    ctx.fillStyle = C.bg
    ctx.fillRect(0, 0, size.w, size.h)
    draw(ctx, size.w, size.h)
  }, [size, tv, ...deps])
  return { ref, size }
}

export function hline(ctx: CanvasRenderingContext2D, x1: number, x2: number, y: number, color: string, dash: number[] = []) {
  ctx.save()
  ctx.strokeStyle = color
  ctx.lineWidth = 1
  ctx.setLineDash(dash)
  ctx.beginPath()
  const yy = Math.round(y) + 0.5
  ctx.moveTo(x1, yy)
  ctx.lineTo(x2, yy)
  ctx.stroke()
  ctx.restore()
}

export function vline(ctx: CanvasRenderingContext2D, x: number, y1: number, y2: number, color: string, dash: number[] = []) {
  ctx.save()
  ctx.strokeStyle = color
  ctx.lineWidth = 1
  ctx.setLineDash(dash)
  ctx.beginPath()
  const xx = Math.round(x) + 0.5
  ctx.moveTo(xx, y1)
  ctx.lineTo(xx, y2)
  ctx.stroke()
  ctx.restore()
}

/** 坐标轴上的十字光标数值标签（深色底白字，方角） */
export function tag(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, align: 'left' | 'right' | 'center', minX = 0, maxX = 1e9) {
  ctx.save()
  ctx.font = font(12)
  const w = Math.ceil(ctx.measureText(text).width) + 8
  const h = 17
  let bx = align === 'left' ? x : align === 'right' ? x - w : x - w / 2
  bx = Math.max(minX, Math.min(maxX - w, bx))
  const by = Math.round(y - h / 2)
  ctx.fillStyle = C.tagBg
  ctx.fillRect(Math.round(bx), by, w, h)
  ctx.fillStyle = '#FFFFFF'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, Math.round(bx) + 4, by + h / 2 + 0.5)
  ctx.restore()
}

export const colorOf = (v: number, ref: number) => (v > ref + 1e-9 ? C.up : v < ref - 1e-9 ? C.down : C.flat)

export function minuteClock(i: number): string {
  if (i <= 0) return '09:30'
  const m = i <= 120 ? 9 * 60 + 30 + i : 13 * 60 + (i - 120)
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

export function relPos(e: { clientX: number; clientY: number; currentTarget: Element }) {
  const r = e.currentTarget.getBoundingClientRect()
  return { x: e.clientX - r.left, y: e.clientY - r.top }
}
