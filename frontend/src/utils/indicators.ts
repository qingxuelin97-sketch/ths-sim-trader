import type { KlineBar } from '../types';

export type SubIndicator = 'VOL' | 'MACD' | 'KDJ' | 'RSI';
export type DrawTool = 'cursor' | 'hline' | 'trendline' | 'fib' | 'ruler';

export function calcEMA(values: number[], period: number): number[] {
  const out: number[] = [];
  if (values.length === 0) return out;
  const k = 2 / (period + 1);
  let ema = values[0];
  out.push(ema);
  for (let i = 1; i < values.length; i++) {
    ema = values[i] * k + ema * (1 - k);
    out.push(ema);
  }
  return out;
}

/**
 * Standard Chinese A-Share (TongHuaShun / TongDaXin) MACD(12, 26, 9):
 * DIF = EMA(12) - EMA(26), DEA = EMA(DIF, 9), MACD = 2 * (DIF - DEA)
 */
export function calcMACD(closes: number[]): { dif: number[]; dea: number[]; hist: number[] } {
  if (closes.length === 0) return { dif: [], dea: [], hist: [] };
  const ema12 = calcEMA(closes, 12);
  const ema26 = calcEMA(closes, 26);
  const dif = closes.map((_, i) => ema12[i] - ema26[i]);
  const dea = calcEMA(dif, 9);
  const hist = dif.map((d, i) => 2 * (d - dea[i]));
  return { dif, dea, hist };
}

/**
 * Standard Chinese A-Share KDJ(9, 3, 3) initialized at K=50, D=50.
 */
export function calcKDJ(bars: KlineBar[], period = 9): { k: number[]; d: number[]; j: number[] } {
  const kArr: number[] = [];
  const dArr: number[] = [];
  const jArr: number[] = [];
  let prevK = 50;
  let prevD = 50;

  for (let i = 0; i < bars.length; i++) {
    const start = Math.max(0, i - period + 1);
    let lowest = Infinity;
    let highest = -Infinity;
    for (let m = start; m <= i; m++) {
      if (bars[m].low < lowest) lowest = bars[m].low;
      if (bars[m].high > highest) highest = bars[m].high;
    }
    const rsv = highest > lowest ? ((bars[i].close - lowest) / (highest - lowest)) * 100 : 50;
    const k = (2 / 3) * prevK + (1 / 3) * rsv;
    const d = (2 / 3) * prevD + (1 / 3) * k;
    const j = 3 * k - 2 * d;
    kArr.push(k);
    dArr.push(d);
    jArr.push(j);
    prevK = k;
    prevD = d;
  }
  return { k: kArr, d: dArr, j: jArr };
}

/**
 * Wilder/Smoothed RSI(period) matching TongHuaShun RSI6 / RSI12 / RSI24.
 */
export function calcRSI(closes: number[], period: number): Array<number | null> {
  const out: Array<number | null> = new Array(closes.length).fill(null);
  if (closes.length <= period) return out;

  let avgGain = 0;
  let avgLoss = 0;
  for (let i = 1; i <= period; i++) {
    const diff = closes[i] - closes[i - 1];
    if (diff > 0) avgGain += diff;
    else avgLoss += -diff;
  }
  avgGain /= period;
  avgLoss /= period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);

  for (let i = period + 1; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    const gain = diff > 0 ? diff : 0;
    const loss = diff < 0 ? -diff : 0;
    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}
