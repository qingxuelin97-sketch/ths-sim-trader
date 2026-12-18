// Small local earcons. No audio downloads, playback on a user gesture only.
export type Cue = 'sent' | 'fill' | 'cancel' | 'reject' | 'test'
const motifs: Record<Cue, number[]> = {
  sent: [590], fill: [659, 988], cancel: [622, 466], reject: [277, 233], test: [523, 784],
}
let ctx: AudioContext | undefined
let master: GainNode | undefined
let lastFill = -Infinity
let volume = 0.28
try {
  const v = localStorage.getItem('sim.volume')
  if (v !== null && Number.isFinite(Number(v))) volume = Math.min(1, Math.max(Number(v), 0))
} catch { /* session only */ }

export function armAudio() {
  if (!volume || typeof AudioContext === 'undefined' || document.hidden) return
  try {
    if (!ctx) {
      ctx = new AudioContext()
      master = ctx.createGain()
      master.gain.value = volume
      master.connect(ctx.destination)
    }
    if (ctx.state === 'suspended') void ctx.resume().catch(() => {})
  } catch { /* sound is optional */ }
}

export function setVolume(v: number) {
  volume = v
  if (ctx && master) master.gain.setTargetAtTime(v, ctx.currentTime, 0.01)
  try { localStorage.setItem('sim.volume', String(volume)) } catch { /* session only */ }
  armAudio()
}
export const getVolume = () => volume
export function cue(kind: Cue) {
  if (!volume || !ctx || !master || document.hidden || ctx.state !== 'running') return
  if (kind === 'fill') {
    if (performance.now() - lastFill < 450) return
    lastFill = performance.now()
  }
  const audio = ctx, out = master
  motifs[kind].forEach((frequency, i) => {
    const time = audio.currentTime + i * 0.074
    const osc = audio.createOscillator(), amp = audio.createGain()
    osc.type = kind === 'reject' ? 'triangle' : 'sine'
    osc.frequency.value = frequency
    amp.gain.setValueAtTime(0, time)
    amp.gain.linearRampToValueAtTime(0.23, time + 0.008)
    amp.gain.exponentialRampToValueAtTime(0.0001, time + 0.19)
    osc.connect(amp).connect(out)
    osc.start(time)
    osc.stop(time + 0.21)
    osc.onended = () => { osc.disconnect(); amp.disconnect() }
  })
}
