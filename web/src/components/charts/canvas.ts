import { useEffect, useRef, useState } from 'react'

/** Light chart palette (white background like the phone app) */
export const C = {
  bg: '#ffffff',
  grid: '#f0f0f0',
  gridMid: '#dddddd',
  axis: '#999999',
  text: '#333333',
  up: '#e93030',
  down: '#0a9e52',
  flat: '#999999',
  line: '#2f6fe8',
  fillTop: 'rgba(47,111,232,0.18)',
  fillBot: 'rgba(47,111,232,0.01)',
  avg: '#f4a52b',
  cross: '#7a7a7a',
  tagBg: '#525252',
  ma: ['#4f4f4f', '#c23fd6', '#eda41c', '#2f60d6'],
  up2: '#f15b5b',
  blue: '#3d7ff0',
}

export const NUM_FONT = '"DIN Alternate","Bahnschrift","Roboto","Helvetica Neue",Arial,sans-serif'
export const font = (px: number, weight = 400) => `${weight} ${px}px ${NUM_FONT}`

export function useCanvas(draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void, deps: unknown[]) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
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
  }, [size, ...deps])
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

/** value tag on an axis (rounded dark box with white text) */
export function tag(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, align: 'left' | 'right' | 'center', bg = C.tagBg) {
  ctx.save()
  ctx.font = font(11)
  const w = ctx.measureText(text).width + 8
  const h = 16
  let bx = align === 'left' ? x : align === 'right' ? x - w : x - w / 2
  bx = Math.max(0, bx)
  const by = Math.round(y - h / 2)
  ctx.fillStyle = bg
  roundRect(ctx, bx, by, w, h, 3)
  ctx.fill()
  ctx.fillStyle = '#fff'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, bx + 4, by + h / 2 + 0.5)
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

/** minute index (0..240) → clock text */
export function minuteClock(i: number): string {
  if (i <= 0) return '09:30'
  const m = i <= 120 ? 9 * 60 + 30 + i : 13 * 60 + (i - 120)
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

/** pointer position relative to the element */
export function relPos(e: { clientX: number; clientY: number; currentTarget: Element }) {
  const r = e.currentTarget.getBoundingClientRect()
  return { x: e.clientX - r.left, y: e.clientY - r.top }
}
