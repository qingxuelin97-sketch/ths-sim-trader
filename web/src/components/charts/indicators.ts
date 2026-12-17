/** 技术指标：MA / EMA / MACD(12,26,9) / KDJ(9,3,3)，口径与常见行情软件一致 */

export type Series = (number | null)[]

export function sma(vals: number[], n: number): Series {
  const out: Series = []
  let s = 0
  for (let i = 0; i < vals.length; i++) {
    s += vals[i]
    if (i >= n) s -= vals[i - n]
    out.push(i >= n - 1 ? s / n : null)
  }
  return out
}

export function ema(vals: number[], n: number): number[] {
  const out: number[] = []
  const k = 2 / (n + 1)
  vals.forEach((v, i) => out.push(i === 0 ? v : out[i - 1] + k * (v - out[i - 1])))
  return out
}

export function macd(closes: number[], s = 12, l = 26, m = 9) {
  const e1 = ema(closes, s)
  const e2 = ema(closes, l)
  const dif = closes.map((_, i) => e1[i] - e2[i])
  const dea = ema(dif, m)
  const bar = dif.map((d, i) => 2 * (d - dea[i]))
  return { dif, dea, bar }
}

export function kdj(high: number[], low: number[], close: number[], n = 9, m1 = 3, m2 = 3) {
  const K: number[] = [], D: number[] = [], J: number[] = []
  let k = 50, d = 50
  for (let i = 0; i < close.length; i++) {
    let hh = -Infinity, ll = Infinity
    for (let j = Math.max(0, i - n + 1); j <= i; j++) { hh = Math.max(hh, high[j]); ll = Math.min(ll, low[j]) }
    const rsv = hh > ll ? ((close[i] - ll) / (hh - ll)) * 100 : 50
    k = ((m1 - 1) * k + rsv) / m1
    d = ((m2 - 1) * d + k) / m2
    K.push(k); D.push(d); J.push(3 * k - 2 * d)
  }
  return { K, D, J }
}
