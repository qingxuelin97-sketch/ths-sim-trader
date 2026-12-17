import { useEffect, useRef, useState } from 'react'

export type ThemeName = 'obsidian' | 'ivory'
export type ColorPalette = 'cn' | 'us'

interface ChartPalette {
  bg: string; grid: string; gridMid: string; axis: string; text: string
  up: string; down: string; flat: string; line: string; fillTop: string; fillBot: string
  avg: string; cross: string; tagBg: string; ma: string[]; up2: string; blue: string
}

const DARK_BASE: Omit<ChartPalette, 'up' | 'down' | 'up2'> = {
  bg: '#111620',
  grid: '#1c2434',
  gridMid: '#2a364d',
  axis: '#6d7c96',
  text: '#cfd8ea',
  flat: '#7b8aa3',
  line: '#4d94ff',
  fillTop: 'rgba(77,148,255,0.22)',
  fillBot: 'rgba(77,148,255,0.01)',
  avg: '#f0b429',
  cross: '#7f92b0',
  tagBg: '#27344a',
  ma: ['#cfd8ea', '#e879f9', '#f0b429', '#38bdf8'],
  blue: '#4d94ff',
}

const LIGHT_BASE: Omit<ChartPalette, 'up' | 'down' | 'up2'> = {
  bg: '#ffffff',
  grid: '#efede8',
  gridMid: '#dad6cc',
  axis: '#7f899a',
  text: '#1c2230',
  flat: '#7f899a',
  line: '#2563eb',
  fillTop: 'rgba(37,99,235,0.16)',
  fillBot: 'rgba(37,99,235,0.01)',
  avg: '#d97706',
  cross: '#64748b',
  tagBg: '#334155',
  ma: ['#334155', '#c026d3', '#d97706', '#2563eb'],
  blue: '#2563eb',
}

function computePalette(): ChartPalette {
  const ds = typeof document !== 'undefined' ? document.documentElement.dataset : {}
  const isLight = ds.theme === 'ivory'
  const isUS = ds.palette === 'us'
  const base = isLight ? LIGHT_BASE : DARK_BASE
  const red = isLight ? '#d9303e' : '#f24957'
  const green = isLight ? '#0b9e63' : '#1dc982'
  const red2 = isLight ? '#eb5763' : '#ff6b78'
  const green2 = isLight ? '#18b574' : '#34d896'
  return {
    ...base,
    up: isUS ? green : red,
    down: isUS ? red : green,
    up2: isUS ? green2 : red2,
  }
}

/** Dynamic theme-aware chart palette (mutated in-place on theme switch so existing imports always stay fresh). */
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

export const NUM_FONT = '"JetBrains Mono","DIN Alternate","Bahnschrift","Roboto Mono",ui-monospace,monospace'
export const font = (px: number, weight = 500) => `${weight} ${px}px ${NUM_FONT}`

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

export function tag(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, align: 'left' | 'right' | 'center', bg = C.tagBg) {
  ctx.save()
  ctx.font = font(10.5, 600)
  const w = ctx.measureText(text).width + 10
  const h = 16
  let bx = align === 'left' ? x : align === 'right' ? x - w : x - w / 2
  bx = Math.max(0, bx)
  const by = Math.round(y - h / 2)
  ctx.fillStyle = bg
  roundRect(ctx, bx, by, w, h, 3)
  ctx.fill()
  ctx.fillStyle = '#f8fafc'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, bx + 5, by + h / 2 + 0.5)
  ctx.restore()
}

export function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

export const colorOf = (v: number, ref: number) => (v > ref + 1e-9 ? C.up : v < ref - 1e-9 ? C.down : C.flat)

export function sma(vals: number[], n: number): (number | null)[] {
  const out: (number | null)[] = []
  let s = 0
  for (let i = 0; i < vals.length; i++) {
    s += vals[i]
    if (i >= n) s -= vals[i - n]
    out.push(i >= n - 1 ? s / n : null)
  }
  return out
}

export function minuteClock(i: number): string {
  if (i <= 0) return '09:30'
  const m = i <= 120 ? 9 * 60 + 30 + i : 13 * 60 + (i - 120)
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

export function relPos(e: { clientX: number; clientY: number; currentTarget: Element }) {
  const r = e.currentTarget.getBoundingClientRect()
  return { x: e.clientX - r.left, y: e.clientY - r.top }
}
