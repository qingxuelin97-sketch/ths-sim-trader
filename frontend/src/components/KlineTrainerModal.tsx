import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Award,
  FastForward,
  GraduationCap,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  TrendingUp,
  Trophy,
  X,
} from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  KlineBar,
  TrainerBarMarker,
  TrainerHistoryResponse,
  TrainerPatternFocus,
  TrainerSessionResponse,
} from '../types';

interface Props {
  onJumpToSymbol: (symbol: string) => void;
  onNotify: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onClose: () => void;
}

function calcMA(bars: KlineBar[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(bars.length).fill(null);
  let sum = 0;
  for (let i = 0; i < bars.length; i++) {
    sum += bars[i].close;
    if (i >= period) sum -= bars[i - period].close;
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

function calcBOLL(bars: KlineBar[], period = 20, k = 2) {
  const mid = calcMA(bars, period);
  const upper: (number | null)[] = new Array(bars.length).fill(null);
  const lower: (number | null)[] = new Array(bars.length).fill(null);
  for (let i = period - 1; i < bars.length; i++) {
    const m = mid[i]!;
    let v = 0;
    for (let j = i - period + 1; j <= i; j++) {
      const d = bars[j].close - m;
      v += d * d;
    }
    const sd = Math.sqrt(v / period);
    upper[i] = m + k * sd;
    lower[i] = m - k * sd;
  }
  return { mid, upper, lower };
}

function calcMACD(bars: KlineBar[]) {
  const n = bars.length;
  const dif: number[] = new Array(n).fill(0);
  const dea: number[] = new Array(n).fill(0);
  const hist: number[] = new Array(n).fill(0);
  if (n === 0) return { dif, dea, hist };
  let ema12 = bars[0].close;
  let ema26 = bars[0].close;
  let sig = 0;
  const k12 = 2 / 13;
  const k26 = 2 / 27;
  const k9 = 2 / 10;
  for (let i = 0; i < n; i++) {
    const c = bars[i].close;
    ema12 = i === 0 ? c : c * k12 + ema12 * (1 - k12);
    ema26 = i === 0 ? c : c * k26 + ema26 * (1 - k26);
    const d = ema12 - ema26;
    sig = i === 0 ? d : d * k9 + sig * (1 - k9);
    dif[i] = d;
    dea[i] = sig;
    hist[i] = (d - sig) * 2;
  }
  return { dif, dea, hist };
}

function calcRSI(bars: KlineBar[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(bars.length).fill(null);
  if (bars.length <= period) return out;
  let avgGain = 0;
  let avgLoss = 0;
  for (let i = 1; i < bars.length; i++) {
    const diff = bars[i].close - bars[i - 1].close;
    const g = diff > 0 ? diff : 0;
    const l = diff < 0 ? -diff : 0;
    if (i <= period) {
      avgGain += g / period;
      avgLoss += l / period;
      if (i === period) {
        out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
      }
    } else {
      avgGain = (avgGain * (period - 1) + g) / period;
      avgLoss = (avgLoss * (period - 1) + l) / period;
      out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
    }
  }
  return out;
}

const GRADE_STYLE: Record<string, { bg: string; fg: string; border: string; label: string }> = {
  S: { bg: 'linear-gradient(135deg,#fffbeb,#fef08a)', fg: '#b45309', border: '#f59e0b', label: '大师级游资' },
  A: { bg: 'linear-gradient(135deg,#fff1f0,#ffd6e7)', fg: '#cf1322', border: '#ff4d4f', label: '一线波段手' },
  B: { bg: 'linear-gradient(135deg,#eff6ff,#dbeafe)', fg: '#1d4ed8', border: '#3b82f6', label: '稳健交易员' },
  C: { bg: 'linear-gradient(135deg,#fff7ed,#ffedd5)', fg: '#c2410c', border: '#fb923c', label: '进阶磨砺中' },
  D: { bg: 'linear-gradient(135deg,#f8fafc,#e2e8f0)', fg: '#475569', border: '#94a3b8', label: '风控需强化' },
};

export const KlineTrainerModal: React.FC<Props> = ({ onJumpToSymbol, onNotify, onClose }) => {
  const [mode, setMode] = useState<'HISTORY_BLIND' | 'MAINFORCE_SIM'>('HISTORY_BLIND');
  const [patternFocus, setPatternFocus] = useState<TrainerPatternFocus>('ANY');
  const [sessionDays, setSessionDays] = useState<number>(20);
  const [session, setSession] = useState<TrainerSessionResponse | null>(null);
  const [historyData, setHistoryData] = useState<TrainerHistoryResponse | null>(null);
  const [showHistory, setShowHistory] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string>('');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [overlayInd, setOverlayInd] = useState<'MA' | 'BOLL' | 'BOTH'>('MA');
  const [subInd, setSubInd] = useState<'VOL' | 'MACD' | 'RSI'>('VOL');

  const canvasWrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [canvasSize, setCanvasSize] = useState<{ w: number; h: number }>({ w: 860, h: 350 });

  const refreshHistory = useCallback(() => {
    api
      .getKlineTrainerHistory()
      .then((h) => setHistoryData(h))
      .catch(() => {});
  }, []);

  const startNewSession = useCallback(
    async (
      nextMode: 'HISTORY_BLIND' | 'MAINFORCE_SIM' = mode,
      nextDays: number = sessionDays,
      nextPattern: TrainerPatternFocus = patternFocus,
    ) => {
      setLoading(true);
      setErrorMsg('');
      setHoverIdx(null);
      setShowHistory(false);
      try {
        const res = await api.startKlineTrainer({
          mode: nextMode,
          pattern_focus: nextPattern,
          bars_visible: 42,
          session_days: nextDays,
          initial_cash: 1_000_000,
        });
        setSession(res);
      } catch (e: any) {
        const msg = e?.message || String(e);
        setErrorMsg(msg);
        onNotify(`开启 K 线双盲训练失败：${msg}`, 'err');
      } finally {
        setLoading(false);
      }
    },
    [mode, sessionDays, patternFocus, onNotify],
  );

  useEffect(() => {
    startNewSession('HISTORY_BLIND', 20, 'ANY');
    refreshHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleAction = useCallback(
    async (action: 'BUY' | 'SELL' | 'HOLD' | 'FINISH', fraction = 1.0) => {
      if (!session || session.finished || busyAction) return;
      setBusyAction(true);
      try {
        const res = await api.trainerAction(session.session_id, action, fraction);
        setSession(res);
        setHoverIdx(null);
        if (res.finished) {
          refreshHistory();
        }
      } catch (e: any) {
        onNotify(`训练操作失败：${e?.message || e}`, 'err');
      } finally {
        setBusyAction(false);
      }
    },
    [session, busyAction, onNotify, refreshHistory],
  );

  // Keyboard shortcuts inside trainer modal
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        onClose();
        return;
      }
      if (!session || session.finished || busyAction || loading) return;
      const tag = (ev.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
      if (ev.code === 'Space' || ev.key === 'ArrowRight') {
        ev.preventDefault();
        handleAction('HOLD', 1.0);
      } else if (ev.key === 'b' || ev.key === 'B') {
        ev.preventDefault();
        handleAction('BUY', 0.5);
      } else if (ev.key === 's' || ev.key === 'S') {
        ev.preventDefault();
        handleAction('SELL', 1.0);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [session, busyAction, loading, handleAction, onClose]);

  // Responsive canvas observer
  useEffect(() => {
    const el = canvasWrapRef.current;
    if (!el) return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 120 && rect.height > 120) {
        setCanvasSize({ w: Math.floor(rect.width), h: Math.floor(rect.height) });
      }
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const maData = useMemo(() => {
    const bars = session?.bars || [];
    return {
      ma5: calcMA(bars, 5),
      ma10: calcMA(bars, 10),
      ma20: calcMA(bars, 20),
      boll: calcBOLL(bars, 20, 2),
      macd: calcMACD(bars),
      rsi6: calcRSI(bars, 6),
      rsi12: calcRSI(bars, 12),
    };
  }, [session?.bars]);

  const startBoundaryIdx = useMemo(() => {
    if (!session) return -1;
    // Start bar index is total visible bars minus day_current
    const idx = session.bars.length - 1 - session.day_current;
    return idx >= 0 && idx < session.bars.length ? idx : -1;
  }, [session]);

  // Draw crisp High-DPI Candlestick + MA5/10/20 + VOL + B/S markers
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !session || session.bars.length === 0) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const { w, h } = canvasSize;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const bars = session.bars;
    const n = bars.length;

    // Layout geometry
    const padL = 12;
    const padR = 64;
    const padT = 26;
    const padB = 22;
    const plotW = Math.max(80, w - padL - padR);
    const totalPlotH = Math.max(80, h - padT - padB);
    const mainH = Math.floor(totalPlotH * 0.72);
    const volGap = 10;
    const volTop = padT + mainH + volGap;
    const volH = Math.max(24, totalPlotH - mainH - volGap);

    // Clear background
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, w, h);

    // Price range across visible candles + MAs + avgCost
    let pMin = Infinity;
    let pMax = -Infinity;
    let vMax = 1;
    for (let i = 0; i < n; i++) {
      const b = bars[i];
      if (b.low < pMin) pMin = b.low;
      if (b.high > pMax) pMax = b.high;
      if (b.volume_lots > vMax) vMax = b.volume_lots;
      if (overlayInd === 'MA' || overlayInd === 'BOTH') {
        const m5 = maData.ma5[i];
        const m10 = maData.ma10[i];
        const m20 = maData.ma20[i];
        if (m5 !== null) {
          if (m5 < pMin) pMin = m5;
          if (m5 > pMax) pMax = m5;
        }
        if (m10 !== null) {
          if (m10 < pMin) pMin = m10;
          if (m10 > pMax) pMax = m10;
        }
        if (m20 !== null) {
          if (m20 < pMin) pMin = m20;
          if (m20 > pMax) pMax = m20;
        }
      }
      if (overlayInd === 'BOLL' || overlayInd === 'BOTH') {
        const bu = maData.boll.upper[i];
        const bl = maData.boll.lower[i];
        if (bu !== null && bu > pMax) pMax = bu;
        if (bl !== null && bl < pMin) pMin = bl;
      }
    }
    if (session.position_qty > 0 && session.avg_cost > 0) {
      if (session.avg_cost < pMin) pMin = session.avg_cost;
      if (session.avg_cost > pMax) pMax = session.avg_cost;
    }
    const span = Math.max(0.02, pMax - pMin);
    pMin = Math.max(0.01, pMin - span * 0.11);
    pMax = pMax + span * 0.12;

    const yPrice = (p: number) => padT + ((pMax - p) / (pMax - pMin)) * mainH;
    const step = plotW / Math.max(1, n);
    const xCenter = (i: number) => padL + (i + 0.5) * step;
    const candleW = Math.max(2.5, Math.min(12, step * 0.68));

    // Horizontal gridlines & right Y-axis labels
    ctx.strokeStyle = '#f1f5f9';
    ctx.lineWidth = 1;
    ctx.font = '10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillStyle = '#64748b';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    const gridRows = 4;
    for (let r = 0; r <= gridRows; r++) {
      const y = Math.round(padT + (mainH * r) / gridRows) + 0.5;
      const pv = pMax - ((pMax - pMin) * r) / gridRows;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(w - padR, y);
      ctx.stroke();
      ctx.fillText(pv.toFixed(2), w - padR + 6, y);
    }

    // Divider line between price and volume
    ctx.strokeStyle = '#e2e8f0';
    ctx.beginPath();
    ctx.moveTo(padL, volTop - volGap / 2);
    ctx.lineTo(w - padR, volTop - volGap / 2);
    ctx.stroke();

    // Right border separator
    ctx.beginPath();
    ctx.moveTo(w - padR + 0.5, padT - 4);
    ctx.lineTo(w - padR + 0.5, h - padB);
    ctx.stroke();

    // Blind start vertical dashed divider (T+0 boundary)
    if (startBoundaryIdx >= 0 && startBoundaryIdx < n) {
      const sx = xCenter(startBoundaryIdx);
      ctx.save();
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = 'rgba(37,99,235,0.42)';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(sx, padT);
      ctx.lineTo(sx, volTop + volH);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = 'rgba(37,99,235,0.10)';
      ctx.fillRect(sx - 22, padT, 44, 15);
      ctx.fillStyle = '#1d4ed8';
      ctx.font = 'bold 10px system-ui, -apple-system, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('起训日', sx, padT + 7.5);
      ctx.restore();
    }

    // Draw Candles + Volume bars
    for (let i = 0; i < n; i++) {
      const b = bars[i];
      const cx = xCenter(i);
      const isUp = b.close >= b.open;
      const color = isUp ? '#ff2436' : '#00a854';

      // Highlight training period lightly
      if (startBoundaryIdx >= 0 && i > startBoundaryIdx) {
        ctx.fillStyle = 'rgba(255, 241, 240, 0.22)';
        ctx.fillRect(cx - step / 2, padT, step, mainH);
      }

      // Wick
      const yH = yPrice(b.high);
      const yL = yPrice(b.low);
      const yO = yPrice(b.open);
      const yC = yPrice(b.close);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(cx, yH);
      ctx.lineTo(cx, yL);
      ctx.stroke();

      // Body
      const top = Math.min(yO, yC);
      const bh = Math.max(1.5, Math.abs(yC - yO));
      ctx.fillStyle = color;
      ctx.fillRect(cx - candleW / 2, top, candleW, bh);

      // Sub-pane VOL bar (when subInd === 'VOL')
      if (subInd === 'VOL') {
        const vh = Math.max(1.5, (b.volume_lots / vMax) * (volH - 4));
        ctx.fillStyle = isUp ? 'rgba(255, 36, 54, 0.68)' : 'rgba(0, 168, 84, 0.68)';
        ctx.fillRect(cx - candleW / 2, volTop + volH - vh, candleW, vh);
      }
    }

    // Draw Sub-pane MACD or RSI when selected
    if (subInd === 'MACD' && n > 0) {
      const { dif, dea, hist } = maData.macd;
      let mAbs = 0.01;
      for (let i = 0; i < n; i++) {
        mAbs = Math.max(mAbs, Math.abs(dif[i]), Math.abs(dea[i]), Math.abs(hist[i]));
      }
      const yM = (val: number) => volTop + volH / 2 - (val / (mAbs * 1.15)) * (volH / 2 - 4);
      const yZero = yM(0);
      ctx.save();
      ctx.strokeStyle = '#cbd5e1';
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.moveTo(padL, yZero);
      ctx.lineTo(w - padR, yZero);
      ctx.stroke();
      for (let i = 0; i < n; i++) {
        const cx = xCenter(i);
        const yh = yM(hist[i]);
        ctx.fillStyle = hist[i] >= 0 ? 'rgba(255, 36, 54, 0.72)' : 'rgba(0, 168, 84, 0.72)';
        const bw = Math.max(2, candleW * 0.6);
        ctx.fillRect(cx - bw / 2, Math.min(yZero, yh), bw, Math.max(1, Math.abs(yh - yZero)));
      }
      const drawSubLine = (arr: number[], stroke: string) => {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          const x = xCenter(i);
          const y = yM(arr[i]);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      };
      drawSubLine(dif, '#2563eb');
      drawSubLine(dea, '#f59e0b');
      ctx.fillStyle = '#64748b';
      ctx.font = '9.5px ui-monospace, monospace';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(`+${mAbs.toFixed(2)}`, w - padR + 6, volTop + 6);
      ctx.fillText(`-${mAbs.toFixed(2)}`, w - padR + 6, volTop + volH - 6);
      ctx.restore();
    } else if (subInd === 'RSI' && n > 0) {
      const yR = (v: number) => volTop + 4 + ((100 - Math.max(0, Math.min(100, v))) / 100) * (volH - 8);
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = '#cbd5e1';
      ctx.lineWidth = 0.8;
      for (const lvl of [80, 50, 20]) {
        const yl = yR(lvl);
        ctx.beginPath();
        ctx.moveTo(padL, yl);
        ctx.lineTo(w - padR, yl);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      const drawRsiLine = (arr: (number | null)[], stroke: string) => {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        let st = false;
        for (let i = 0; i < n; i++) {
          const v = arr[i];
          if (v === null) continue;
          const x = xCenter(i);
          const y = yR(v);
          if (!st) {
            ctx.moveTo(x, y);
            st = true;
          } else {
            ctx.lineTo(x, y);
          }
        }
        ctx.stroke();
      };
      drawRsiLine(maData.rsi6, '#7c3aed');
      drawRsiLine(maData.rsi12, '#ea580c');
      ctx.fillStyle = '#64748b';
      ctx.font = '9.5px ui-monospace, monospace';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText('80', w - padR + 6, yR(80));
      ctx.fillText('20', w - padR + 6, yR(20));
      ctx.restore();
    }

    // Draw MA5 / MA10 / MA20 and/or BOLL(20,2) overlay lines
    const drawMA = (arr: (number | null)[], color: string, dashed = false) => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.25;
      if (dashed) ctx.setLineDash([4, 3]);
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < n; i++) {
        const v = arr[i];
        if (v === null) continue;
        const x = xCenter(i);
        const y = yPrice(v);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
      ctx.restore();
    };
    if (overlayInd === 'BOLL' || overlayInd === 'BOTH') {
      // Translucent Bollinger Channel fill
      const ptsU: [number, number][] = [];
      const ptsL: [number, number][] = [];
      for (let i = 0; i < n; i++) {
        const u = maData.boll.upper[i];
        const l = maData.boll.lower[i];
        if (u !== null && l !== null) {
          ptsU.push([xCenter(i), yPrice(u)]);
          ptsL.push([xCenter(i), yPrice(l)]);
        }
      }
      if (ptsU.length >= 2) {
        ctx.save();
        ctx.fillStyle = 'rgba(14, 165, 233, 0.07)';
        ctx.beginPath();
        ctx.moveTo(ptsU[0][0], ptsU[0][1]);
        for (let k = 1; k < ptsU.length; k++) ctx.lineTo(ptsU[k][0], ptsU[k][1]);
        for (let k = ptsL.length - 1; k >= 0; k--) ctx.lineTo(ptsL[k][0], ptsL[k][1]);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }
      drawMA(maData.boll.upper, '#0284c7', true);
      drawMA(maData.boll.mid, '#0ea5e9', false);
      drawMA(maData.boll.lower, '#0284c7', true);
    }
    if (overlayInd === 'MA' || overlayInd === 'BOTH') {
      drawMA(maData.ma5, '#2563eb');
      drawMA(maData.ma10, '#f59e0b');
      drawMA(maData.ma20, '#9333ea');
    }

    // Average holding cost horizontal dashed line
    if (session.position_qty > 0 && session.avg_cost > 0) {
      const cy = yPrice(session.avg_cost);
      ctx.save();
      ctx.setLineDash([5, 3]);
      ctx.strokeStyle = '#ea580c';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(padL, cy);
      ctx.lineTo(w - padR, cy);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#ea580c';
      ctx.fillRect(w - padR + 2, cy - 8, padR - 4, 16);
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 10px ui-monospace, monospace';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(session.avg_cost.toFixed(2), w - padR + 6, cy);
      ctx.restore();
    }

    // Latest close horizontal indicator pill on right Y-axis
    const lastBar = bars[n - 1];
    const lastY = yPrice(lastBar.close);
    const lastUp = lastBar.close >= lastBar.open;
    ctx.fillStyle = lastUp ? '#ff2436' : '#00a854';
    ctx.fillRect(w - padR + 2, lastY - 8, padR - 4, 16);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 10px ui-monospace, monospace';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(lastBar.close.toFixed(2), w - padR + 6, lastY);

    // Draw B / S trade markers cleanly stacked per bar
    const markersByBar = new Map<number, TrainerBarMarker[]>();
    for (const m of session.markers) {
      const arr = markersByBar.get(m.bar_index) || [];
      arr.push(m);
      markersByBar.set(m.bar_index, arr);
    }
    markersByBar.forEach((list, barIdx) => {
      if (barIdx < 0 || barIdx >= n) return;
      const b = bars[barIdx];
      const cx = xCenter(barIdx);
      list.forEach((m, offsetIdx) => {
        const isBuy = m.side === 'BUY';
        const badgeY = isBuy
          ? Math.min(padT + mainH - 10, yPrice(b.low) + 14 + offsetIdx * 16)
          : Math.max(padT + 10, yPrice(b.high) - 14 - offsetIdx * 16);
        ctx.save();
        ctx.fillStyle = isBuy ? '#ff2436' : '#009c67';
        ctx.beginPath();
        ctx.roundRect(cx - 8, badgeY - 8, 16, 16, 4);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 10.5px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(isBuy ? 'B' : 'S', cx, badgeY + 0.5);
        ctx.restore();
      });
    });

    // Bottom X-axis date / T-offset labels
    ctx.fillStyle = '#64748b';
    ctx.font = '10px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const tickCount = Math.min(6, n);
    for (let k = 0; k < tickCount; k++) {
      const idx = Math.min(n - 1, Math.round((k * (n - 1)) / Math.max(1, tickCount - 1)));
      const lbl = bars[idx].time.length > 10 ? bars[idx].time.slice(0, 10) : bars[idx].time;
      const x = Math.max(padL + 22, Math.min(w - padR - 22, xCenter(idx)));
      ctx.fillText(lbl, x, h - padB + 5);
    }

    // Hover crosshair
    if (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < n) {
      const hx = xCenter(hoverIdx);
      const hy = yPrice(bars[hoverIdx].close);
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = 'rgba(15, 23, 42, 0.35)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, volTop + volH);
      ctx.moveTo(padL, hy);
      ctx.lineTo(w - padR, hy);
      ctx.stroke();
      ctx.restore();
    }
  }, [session, canvasSize, maData, startBoundaryIdx, hoverIdx, overlayInd, subInd]);

  const handleMouseMove = (ev: React.MouseEvent<HTMLCanvasElement>) => {
    if (!session || session.bars.length === 0) return;
    const rect = ev.currentTarget.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const padL = 12;
    const padR = 64;
    const plotW = Math.max(80, rect.width - padL - padR);
    if (x < padL || x > rect.width - padR) {
      setHoverIdx(null);
      return;
    }
    const idx = Math.floor(((x - padL) / plotW) * session.bars.length);
    setHoverIdx(Math.max(0, Math.min(session.bars.length - 1, idx)));
  };

  const inspectIdx = hoverIdx !== null && session && hoverIdx < session.bars.length ? hoverIdx : (session?.bars.length ?? 1) - 1;
  const inspectBar = session && session.bars.length > 0 ? session.bars[Math.max(0, inspectIdx)] : null;
  const prevInspectClose =
    session && inspectIdx > 0 ? session.bars[inspectIdx - 1].close : inspectBar?.open ?? 1;
  const inspectChgPct =
    inspectBar && prevInspectClose > 0 ? ((inspectBar.close - prevInspectClose) / prevInspectClose) * 100 : 0;

  const isT1Locked = Boolean(session && session.position_qty > 0 && session.available_sell_qty <= 0);
  const progressPct = session && session.day_total > 0 ? Math.min(100, (session.day_current / session.day_total) * 100) : 0;
  const gradeMeta = session?.report ? GRADE_STYLE[session.report.grade] || GRADE_STYLE.B : null;

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.56)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 320,
        padding: 12,
      }}
      onClick={onClose}
    >
      <div
        style={{
          width: 960,
          maxWidth: '97vw',
          maxHeight: '94vh',
          background: '#ffffff',
          border: '1px solid #e2e8f0',
          borderRadius: 10,
          boxShadow: '0 22px 60px rgba(15, 23, 42, 0.28)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header Bar: Row 1 identity + pinned top-right close; Row 2 crisp training controls */}
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            padding: '8px 14px',
            borderBottom: '1px solid #eef2f6',
            background: 'linear-gradient(90deg, #fff5f5 0%, #ffffff 55%, #f8fafc 100%)',
            gap: 6,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <GraduationCap size={18} color="#ff2436" />
              <b style={{ fontSize: 15, color: '#0f172a' }}>K线双盲训练营</b>
              {session && (
                <span
                  className="mono"
                  style={{
                    fontSize: 12,
                    fontWeight: 700,
                    padding: '2px 8px',
                    borderRadius: 4,
                    background: session.finished ? '#fff1f0' : '#eff6ff',
                    color: session.finished ? '#cf1322' : '#1d4ed8',
                    border: `1px solid ${session.finished ? '#ffa39e' : '#bfdbfe'}`,
                  }}
                >
                  {session.display_name}
                </span>
              )}
              {session && (
                <span
                  style={{
                    fontSize: 11,
                    padding: '2px 6px',
                    borderRadius: 4,
                    background: '#f1f5f9',
                    color: '#475569',
                  }}
                >
                  {session.board_label}
                </span>
              )}
              {session?.pattern_label && session.pattern_focus !== 'ANY' && (
                <span
                  style={{
                    fontSize: 11,
                    padding: '2px 6px',
                    borderRadius: 4,
                    background: '#fff7ed',
                    color: '#c2410c',
                    border: '1px solid #fed7aa',
                    fontWeight: 600,
                  }}
                >
                  {session.pattern_label}
                </span>
              )}
            </div>
            <button className="drawer-close-btn" onClick={onClose} title="关闭 (Esc)">
              <X size={17} />
            </button>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <div
              style={{
                display: 'inline-flex',
                border: '1px solid #e2e8f0',
                borderRadius: 6,
                overflow: 'hidden',
                fontSize: 11,
              }}
            >
              <button
                style={{
                  border: 'none',
                  padding: '4px 8px',
                  cursor: 'pointer',
                  fontWeight: mode === 'HISTORY_BLIND' ? 700 : 500,
                  background: mode === 'HISTORY_BLIND' ? '#ff2436' : '#fff',
                  color: mode === 'HISTORY_BLIND' ? '#fff' : '#475569',
                }}
                onClick={() => {
                  setMode('HISTORY_BLIND');
                  startNewSession('HISTORY_BLIND', sessionDays, patternFocus);
                }}
              >
                真实历史双盲
              </button>
              <button
                style={{
                  border: 'none',
                  borderLeft: '1px solid #e2e8f0',
                  padding: '4px 8px',
                  cursor: 'pointer',
                  fontWeight: mode === 'MAINFORCE_SIM' ? 700 : 500,
                  background: mode === 'MAINFORCE_SIM' ? '#ff2436' : '#fff',
                  color: mode === 'MAINFORCE_SIM' ? '#fff' : '#475569',
                }}
                onClick={() => {
                  setMode('MAINFORCE_SIM');
                  startNewSession('MAINFORCE_SIM', sessionDays, patternFocus);
                }}
              >
                主力周期演练
              </button>
            </div>

            <select
              value={patternFocus}
              onChange={(e) => {
                const nextP = e.target.value as TrainerPatternFocus;
                setPatternFocus(nextP);
                startNewSession(mode, sessionDays, nextP);
              }}
              title="选择专项主力形态靶向抽题（零未来函数，仅按起训日前可见 K 线形态筛选）"
              style={{
                height: 26,
                fontSize: 11,
                border: '1px solid #d9d9d9',
                borderRadius: 5,
                padding: '0 6px',
                background: patternFocus !== 'ANY' ? '#fff7ed' : '#fff',
                color: patternFocus !== 'ANY' ? '#c2410c' : '#334155',
                fontWeight: patternFocus !== 'ANY' ? 700 : 500,
              }}
            >
              <option value="ANY">随机全市场</option>
              <option value="GOLDEN_PIT">专练·黄金坑洗盘</option>
              <option value="BREAKOUT_RETEST">专练·突破回踩</option>
              <option value="TREND_MARKUP">专练·主升浪加速</option>
              <option value="HIGH_DISTRIBUTION">专练·高位派发逃顶</option>
            </select>

            <select
              value={sessionDays}
              onChange={(e) => {
                const d = Number(e.target.value);
                setSessionDays(d);
                startNewSession(mode, d, patternFocus);
              }}
              style={{
                height: 26,
                fontSize: 11,
                border: '1px solid #d9d9d9',
                borderRadius: 5,
                padding: '0 6px',
                background: '#fff',
                color: '#334155',
              }}
            >
              <option value={15}>15 交易日</option>
              <option value={20}>20 交易日</option>
              <option value={30}>30 交易日</option>
            </select>

            <button
              className={`ctrl-btn ${showHistory ? 'danger' : ''}`}
              style={{ height: 26, fontSize: 11.5, padding: '0 8px' }}
              onClick={() => {
                if (!showHistory) refreshHistory();
                setShowHistory((v) => !v);
              }}
              title="查看历史双盲训练战绩统计、评级分布与复盘列表"
            >
              <Trophy size={12} />
              战绩榜{historyData && historyData.total_rounds > 0 ? ` (${historyData.total_rounds})` : ''}
            </button>

            <button
              className="ctrl-btn"
              style={{ height: 26, fontSize: 11.5, padding: '0 8px' }}
              disabled={loading}
              onClick={() => startNewSession(mode, sessionDays, patternFocus)}
              title="随机抽取一只新的 A 股历史片段重新开始"
            >
              <RefreshCw size={12} />
              换一只重练
            </button>
          </div>
        </div>

        {/* Optional Career Leaderboard Overlay View */}
        {showHistory ? (
          <div
            style={{
              flex: '1 1 auto',
              overflowY: 'auto',
              padding: '14px 16px',
              background: '#f8fafc',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              minHeight: 420,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Trophy size={16} color="#f59e0b" />
                <b style={{ fontSize: 14, color: '#0f172a' }}>K线双盲训练营 · 历史战绩排行榜</b>
                <span style={{ fontSize: 11.5, color: '#64748b' }}>
                  统计本会话全部已结业盲测回合，点击任意标的直达主图日K复盘
                </span>
              </div>
              <button
                className="ctrl-btn"
                style={{ height: 26, fontSize: 11.5, padding: '0 10px' }}
                onClick={() => setShowHistory(false)}
              >
                返回当前训练 →
              </button>
            </div>

            {historyData && (
              <div
                className="mono"
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(5, minmax(0, 1fr))',
                  gap: 8,
                }}
              >
                <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 10.5, color: '#64748b' }}>累计结业局数</div>
                  <b style={{ fontSize: 16, color: '#0f172a' }}>{historyData.total_rounds} 局</b>
                </div>
                <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 10.5, color: '#64748b' }}>平均策略收益</div>
                  <b style={{ fontSize: 16, color: historyData.avg_return_pct >= 0 ? '#ff2436' : '#00a854' }}>
                    {historyData.avg_return_pct >= 0 ? '+' : ''}
                    {historyData.avg_return_pct.toFixed(2)}%
                  </b>
                </div>
                <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 10.5, color: '#64748b' }}>平均超额 Alpha</div>
                  <b style={{ fontSize: 16, color: historyData.avg_alpha_pct >= 0 ? '#cf1322' : '#00a854' }}>
                    {historyData.avg_alpha_pct >= 0 ? '+' : ''}
                    {historyData.avg_alpha_pct.toFixed(2)}%
                  </b>
                </div>
                <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 10.5, color: '#64748b' }}>跑赢基准胜率</div>
                  <b style={{ fontSize: 16, color: '#1d4ed8' }}>{historyData.beat_benchmark_rate_pct.toFixed(1)}%</b>
                </div>
                <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ fontSize: 10.5, color: '#64748b' }}>评级分布 (S/A/B/C/D)</div>
                  <b style={{ fontSize: 13, color: '#334155' }}>
                    {['S', 'A', 'B', 'C', 'D'].map((g) => `${g}:${historyData.grade_counts[g] || 0}`).join(' ')}
                  </b>
                </div>
              </div>
            )}

            <div
              style={{
                background: '#ffffff',
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                overflow: 'hidden',
              }}
            >
              {!historyData || historyData.items.length === 0 ? (
                <div style={{ padding: 36, textAlign: 'center', color: '#64748b', fontSize: 12.5 }}>
                  暂无已结业的训练记录 —— 完成一局双盲交易或点击「立即揭晓」后将自动记入战绩榜！
                </div>
              ) : (
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ background: '#f1f5f9', color: '#475569', textAlign: 'left' }}>
                      <th style={{ padding: '7px 10px' }}>评级</th>
                      <th style={{ padding: '7px 8px' }}>真实标的</th>
                      <th style={{ padding: '7px 8px' }}>训练形态</th>
                      <th style={{ padding: '7px 8px' }}>历史窗口</th>
                      <th style={{ padding: '7px 8px', textAlign: 'right' }}>策略收益</th>
                      <th style={{ padding: '7px 8px', textAlign: 'right' }}>超额 Alpha</th>
                      <th style={{ padding: '7px 8px', textAlign: 'right' }}>最大回撤</th>
                      <th style={{ padding: '7px 10px', textAlign: 'right' }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {historyData.items.map((it) => {
                      const gs = GRADE_STYLE[it.grade] || GRADE_STYLE.B;
                      return (
                        <tr key={it.session_id} style={{ borderTop: '1px solid #f1f5f9' }}>
                          <td style={{ padding: '7px 10px' }}>
                            <span
                              className="mono"
                              style={{
                                display: 'inline-block',
                                width: 22,
                                textAlign: 'center',
                                fontWeight: 800,
                                borderRadius: 4,
                                background: gs.bg,
                                color: gs.fg,
                                border: `1px solid ${gs.border}`,
                              }}
                            >
                              {it.grade}
                            </span>
                          </td>
                          <td style={{ padding: '7px 8px', fontWeight: 700, color: '#0f172a' }}>
                            {it.true_name}{' '}
                            <span className="mono" style={{ fontWeight: 400, color: '#64748b', fontSize: 11 }}>
                              {it.true_symbol}
                            </span>
                          </td>
                          <td style={{ padding: '7px 8px', color: '#475569', fontSize: 11.5 }}>{it.pattern_label}</td>
                          <td className="mono" style={{ padding: '7px 8px', color: '#64748b', fontSize: 11 }}>
                            {it.date_range}
                          </td>
                          <td
                            className="mono"
                            style={{
                              padding: '7px 8px',
                              textAlign: 'right',
                              fontWeight: 700,
                              color: it.strategy_return_pct >= 0 ? '#ff2436' : '#00a854',
                            }}
                          >
                            {it.strategy_return_pct >= 0 ? '+' : ''}
                            {it.strategy_return_pct.toFixed(2)}%
                          </td>
                          <td
                            className="mono"
                            style={{
                              padding: '7px 8px',
                              textAlign: 'right',
                              fontWeight: 700,
                              color: it.alpha_pct >= 0 ? '#cf1322' : '#00a854',
                            }}
                          >
                            {it.alpha_pct >= 0 ? '+' : ''}
                            {it.alpha_pct.toFixed(2)}%
                          </td>
                          <td className="mono" style={{ padding: '7px 8px', textAlign: 'right', color: '#00a854' }}>
                            -{it.max_drawdown_pct.toFixed(2)}%
                          </td>
                          <td style={{ padding: '7px 10px', textAlign: 'right' }}>
                            <button
                              className="ctrl-btn"
                              style={{ height: 22, fontSize: 11, padding: '0 7px' }}
                              onClick={() => {
                                onJumpToSymbol(it.true_symbol);
                                onClose();
                              }}
                            >
                              复盘日K →
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        ) : (
        <>
        {/* KPI & Progress Strip */}
        {session && (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(5, minmax(0, 1fr))',
              gap: 8,
              padding: '8px 14px',
              background: '#f8fafc',
              borderBottom: '1px solid #eef2f6',
            }}
          >
            <div>
              <div style={{ fontSize: 10.5, color: '#64748b' }}>
                进度 · 第 {session.day_current}/{session.day_total} 日
              </div>
              <div className="mono" style={{ fontSize: 14, fontWeight: 700, color: '#0f172a', marginTop: 1 }}>
                ¥{fmtNum(session.last_price)}
              </div>
              <div style={{ height: 4, background: '#e2e8f0', borderRadius: 2, marginTop: 4, overflow: 'hidden' }}>
                <div
                  style={{
                    width: `${progressPct}%`,
                    height: '100%',
                    background: session.finished ? '#00a854' : '#ff2436',
                    transition: 'width 0.2s ease',
                  }}
                />
              </div>
            </div>

            <div>
              <div style={{ fontSize: 10.5, color: '#64748b' }}>模拟总资产 / 策略收益</div>
              <div
                className="mono"
                style={{
                  fontSize: 13.5,
                  fontWeight: 700,
                  color: session.return_pct > 0 ? '#ff2436' : session.return_pct < 0 ? '#00a854' : '#334155',
                  marginTop: 1,
                }}
              >
                {fmtMoney(session.total_equity)} ({session.return_pct >= 0 ? '+' : ''}
                {session.return_pct.toFixed(2)}%)
              </div>
              <div style={{ fontSize: 10.5, color: '#64748b', marginTop: 2 }}>
                已实现盈亏：{session.realized_pnl >= 0 ? '+' : ''}¥{fmtNum(session.realized_pnl, 0)}
              </div>
            </div>

            <div>
              <div style={{ fontSize: 10.5, color: '#64748b' }}>同期买持 / 超额 Alpha</div>
              <div className="mono" style={{ fontSize: 13.5, fontWeight: 700, marginTop: 1 }}>
                <span style={{ color: session.benchmark_return_pct >= 0 ? '#ff2436' : '#00a854' }}>
                  {session.benchmark_return_pct >= 0 ? '+' : ''}
                  {session.benchmark_return_pct.toFixed(2)}%
                </span>
                <span style={{ color: '#94a3b8', margin: '0 4px' }}>/</span>
                <span style={{ color: session.alpha_pct >= 0 ? '#cf1322' : '#00a854' }}>
                  α {session.alpha_pct >= 0 ? '+' : ''}
                  {session.alpha_pct.toFixed(2)}%
                </span>
              </div>
              <div style={{ fontSize: 10.5, color: '#64748b', marginTop: 2 }}>
                已执行 {session.markers.length} 笔买卖
              </div>
            </div>

            <div>
              <div style={{ fontSize: 10.5, color: '#64748b' }}>当前持仓 / 成本均价</div>
              <div className="mono" style={{ fontSize: 13.5, fontWeight: 700, color: '#0f172a', marginTop: 1 }}>
                {session.board === 'STAR' || session.position_qty % 100 !== 0
                  ? `${session.position_qty}股`
                  : `${Math.floor(session.position_qty / 100)}手`}{' '}
                {session.position_qty > 0 ? `@ ¥${fmtNum(session.avg_cost)}` : '(空仓)'}
              </div>
              <div
                style={{
                  fontSize: 10.5,
                  marginTop: 2,
                  color: isT1Locked ? '#d97706' : '#64748b',
                  fontWeight: isT1Locked ? 600 : 400,
                }}
              >
                {isT1Locked
                  ? '🔒 T+1 今日买入次日可卖'
                  : `可卖 ${
                      session.board === 'STAR' || session.available_sell_qty % 100 !== 0
                        ? `${session.available_sell_qty}股`
                        : `${Math.floor(session.available_sell_qty / 100)}手`
                    } · 市值 ${fmtMoney(session.market_value)}`}
              </div>
            </div>

            <div>
              <div style={{ fontSize: 10.5, color: '#64748b' }}>可用现金</div>
              <div className="mono" style={{ fontSize: 13.5, fontWeight: 700, color: '#0f172a', marginTop: 1 }}>
                {fmtMoney(session.cash)}
              </div>
              <div style={{ fontSize: 10.5, color: '#64748b', marginTop: 2 }}>
                佣金万2.5 · 过户万0.1 · 卖印万5{session.board === 'STAR' ? ' · 科创≥200股' : ''}
              </div>
            </div>
          </div>
        )}

        {/* Chart Area */}
        <div
          style={{
            position: 'relative',
            flex: '1 1 auto',
            minHeight: 300,
            maxHeight: session?.finished ? 310 : 390,
            display: 'flex',
            flexDirection: 'column',
            background: '#ffffff',
          }}
        >
          {/* Compact Indicator Switcher Bar (Overlay: MA/BOLL + Sub-pane: VOL/MACD/RSI) */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              padding: '4px 14px',
              borderBottom: '1px solid #f1f5f9',
              background: '#fcfcfd',
              fontSize: 11,
            }}
          >
            <div className="mono" style={{ display: 'flex', flexWrap: 'wrap', gap: '2px 8px', color: '#334155', alignItems: 'center' }}>
              {inspectBar && (
                <>
                  <b style={{ color: '#0f172a' }}>{inspectBar.time}</b>
                  <span>开{fmtNum(inspectBar.open)}</span>
                  <span>高{fmtNum(inspectBar.high)}</span>
                  <span>低{fmtNum(inspectBar.low)}</span>
                  <span style={{ color: inspectChgPct >= 0 ? '#ff2436' : '#00a854', fontWeight: 700 }}>
                    收{fmtNum(inspectBar.close)} ({inspectChgPct >= 0 ? '+' : ''}{inspectChgPct.toFixed(2)}%)
                  </span>
                  {(overlayInd === 'MA' || overlayInd === 'BOTH') && maData.ma5[inspectIdx] !== null && (
                    <span style={{ color: '#2563eb' }}>MA5:{maData.ma5[inspectIdx]!.toFixed(2)}</span>
                  )}
                  {(overlayInd === 'MA' || overlayInd === 'BOTH') && maData.ma20[inspectIdx] !== null && (
                    <span style={{ color: '#9333ea' }}>MA20:{maData.ma20[inspectIdx]!.toFixed(2)}</span>
                  )}
                  {(overlayInd === 'BOLL' || overlayInd === 'BOTH') && maData.boll.upper[inspectIdx] !== null && (
                    <span style={{ color: '#0284c7' }}>
                      BOLL:{maData.boll.upper[inspectIdx]!.toFixed(2)}/{maData.boll.lower[inspectIdx]!.toFixed(2)}
                    </span>
                  )}
                  {subInd === 'MACD' && maData.macd.dif[inspectIdx] !== undefined && (
                    <span style={{ color: '#2563eb' }}>
                      DIF:{maData.macd.dif[inspectIdx].toFixed(2)} DEA:{maData.macd.dea[inspectIdx].toFixed(2)}
                    </span>
                  )}
                  {subInd === 'RSI' && maData.rsi6[inspectIdx] !== null && (
                    <span style={{ color: '#7c3aed' }}>
                      RSI6:{maData.rsi6[inspectIdx]!.toFixed(1)}
                      {maData.rsi12[inspectIdx] !== null ? ` RSI12:${maData.rsi12[inspectIdx]!.toFixed(1)}` : ''}
                    </span>
                  )}
                </>
              )}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexShrink: 0 }}>
              {(['MA', 'BOLL', 'BOTH'] as const).map((ov) => (
                <button
                  key={ov}
                  onClick={() => setOverlayInd(ov)}
                  style={{
                    height: 20,
                    padding: '0 6px',
                    fontSize: 10.5,
                    borderRadius: 4,
                    cursor: 'pointer',
                    fontWeight: overlayInd === ov ? 700 : 500,
                    border: `1px solid ${overlayInd === ov ? '#0284c7' : '#e2e8f0'}`,
                    background: overlayInd === ov ? '#e0f2fe' : '#ffffff',
                    color: overlayInd === ov ? '#0369a1' : '#64748b',
                  }}
                >
                  {ov === 'BOTH' ? 'MA+BOLL' : ov}
                </button>
              ))}
              <span style={{ color: '#cbd5e1' }}>|</span>
              {(['VOL', 'MACD', 'RSI'] as const).map((sb) => (
                <button
                  key={sb}
                  onClick={() => setSubInd(sb)}
                  style={{
                    height: 20,
                    padding: '0 6px',
                    fontSize: 10.5,
                    borderRadius: 4,
                    cursor: 'pointer',
                    fontWeight: subInd === sb ? 700 : 500,
                    border: `1px solid ${subInd === sb ? '#e11d48' : '#e2e8f0'}`,
                    background: subInd === sb ? '#fff1f2' : '#ffffff',
                    color: subInd === sb ? '#be123c' : '#64748b',
                  }}
                >
                  {sb}
                </button>
              ))}
            </div>
          </div>

          <div ref={canvasWrapRef} style={{ width: '100%', height: session?.finished ? 280 : 345 }}>
            {loading && !session ? (
              <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
                正在抽取双盲 K 线片段...
              </div>
            ) : errorMsg && !session ? (
              <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#cf1322' }}>
                {errorMsg}
              </div>
            ) : (
              <canvas
                ref={canvasRef}
                style={{ width: '100%', height: '100%', display: 'block', cursor: 'crosshair' }}
                onMouseMove={handleMouseMove}
                onMouseLeave={() => setHoverIdx(null)}
              />
            )}
          </div>
        </div>

        {/* Last Action Feedback Strip */}
        {session && (
          <div
            style={{
              padding: '6px 14px',
              borderTop: '1px solid #eef2f6',
              background: session.finished
                ? '#f0fdf4'
                : session.last_message.includes('T+1')
                ? '#fffbeb'
                : '#f8fafc',
              color: session.finished
                ? '#15803d'
                : session.last_message.includes('T+1')
                ? '#b45309'
                : '#334155',
              fontSize: 12,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
            }}
          >
            <span style={{ fontWeight: 500 }}>{session.last_message || '观察量价均线形态，点击下方按钮执行决策。'}</span>
            {!session.finished && (
              <span className="mono" style={{ fontSize: 10.5, color: '#94a3b8', whiteSpace: 'nowrap' }}>
                快捷键：Space/→ 观望下一日 · B 买半仓 · S 全卖 · Esc 退出
              </span>
            )}
          </div>
        )}

        {/* Reveal Scorecard (when finished) OR Interactive Action Bar */}
        {session?.finished && session.report && gradeMeta ? (
          <div
            style={{
              padding: '12px 14px',
              borderTop: '1px solid #e2e8f0',
              background: '#fafafa',
              display: 'flex',
              flexDirection: 'column',
              gap: 10,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <div
                style={{
                  minWidth: 68,
                  height: 58,
                  borderRadius: 10,
                  background: gradeMeta.bg,
                  border: `1.5px solid ${gradeMeta.border}`,
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: gradeMeta.fg,
                }}
              >
                <div className="mono" style={{ fontSize: 24, fontWeight: 900, lineHeight: 1 }}>
                  {session.report.grade}
                </div>
                <div style={{ fontSize: 10, fontWeight: 700, marginTop: 2 }}>{gradeMeta.label}</div>
              </div>

              <div style={{ flex: '1 1 260px', minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Award size={15} color="#ff2436" />
                  <b style={{ fontSize: 14.5, color: '#0f172a' }}>
                    真实标的揭晓：{session.report.true_name} ({session.report.true_symbol})
                  </b>
                  <span className="mono" style={{ fontSize: 11.5, color: '#64748b' }}>
                    窗口：{session.report.date_range}
                  </span>
                </div>
                <div style={{ fontSize: 12, color: '#334155', marginTop: 4, lineHeight: 1.5 }}>
                  <Sparkles size={12} color="#f59e0b" style={{ verticalAlign: '-2px', marginRight: 4 }} />
                  {session.report.comment}
                </div>
              </div>

              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button
                  className="ctrl-btn"
                  style={{ height: 32, fontSize: 12, padding: '0 10px' }}
                  onClick={() => {
                    onJumpToSymbol(session.report!.true_symbol);
                    onClose();
                  }}
                >
                  切到主图复盘该股 →
                </button>
                <button
                  className="jqka-btn-red"
                  style={{ height: 32, fontSize: 12, padding: '0 14px' }}
                  onClick={() => startNewSession(mode, sessionDays, patternFocus)}
                >
                  再来一局
                </button>
              </div>
            </div>

            <div
              className="mono"
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(5, minmax(0, 1fr))',
                gap: 8,
                padding: '8px 10px',
                background: '#ffffff',
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                fontSize: 12,
              }}
            >
              <div>
                <div style={{ fontSize: 10.5, color: '#64748b' }}>策略收益率</div>
                <b style={{ color: session.report.strategy_return_pct >= 0 ? '#ff2436' : '#00a854' }}>
                  {session.report.strategy_return_pct >= 0 ? '+' : ''}
                  {session.report.strategy_return_pct.toFixed(2)}%
                </b>
              </div>
              <div>
                <div style={{ fontSize: 10.5, color: '#64748b' }}>标的买持收益</div>
                <b style={{ color: session.report.benchmark_return_pct >= 0 ? '#ff2436' : '#00a854' }}>
                  {session.report.benchmark_return_pct >= 0 ? '+' : ''}
                  {session.report.benchmark_return_pct.toFixed(2)}%
                </b>
              </div>
              <div>
                <div style={{ fontSize: 10.5, color: '#64748b' }}>超额 Alpha</div>
                <b style={{ color: session.report.alpha_pct >= 0 ? '#cf1322' : '#00a854' }}>
                  {session.report.alpha_pct >= 0 ? '+' : ''}
                  {session.report.alpha_pct.toFixed(2)}%
                </b>
              </div>
              <div>
                <div style={{ fontSize: 10.5, color: '#64748b' }}>最大回撤</div>
                <b style={{ color: '#00a854' }}>-{session.report.max_drawdown_pct.toFixed(2)}%</b>
              </div>
              <div>
                <div style={{ fontSize: 10.5, color: '#64748b' }}>胜率 / 笔数 / 税费</div>
                <b style={{ color: '#0f172a' }}>
                  {session.report.win_rate_pct.toFixed(0)}% · {session.report.trades_count}笔 · ¥
                  {session.report.total_fees_rmb.toFixed(0)}
                </b>
              </div>
            </div>

            {/* Post-Game Strategy Equity vs Buy-and-Hold Benchmark Curve SVG */}
            {session.report.equity_curve_pct && session.report.equity_curve_pct.length >= 2 && (() => {
              const eqArr = session.report!.equity_curve_pct!;
              const bhArr = session.report!.benchmark_curve_pct || eqArr.map(() => 0);
              const dtArr = session.report!.curve_dates || [];
              const W = 820;
              const H = 86;
              const pL = 36;
              const pR = 14;
              const pT = 12;
              const pB = 18;
              const cW = W - pL - pR;
              const cH = H - pT - pB;
              const allV = [...eqArr, ...bhArr, 0];
              const maxV = Math.max(1.0, ...allV);
              const minV = Math.min(-1.0, ...allV);
              const span = Math.max(0.5, maxV - minV);
              const xOf = (i: number) => pL + (eqArr.length <= 1 ? cW : (i / (eqArr.length - 1)) * cW);
              const yOf = (v: number) => pT + ((maxV - v) / span) * cH;
              const zeroY = yOf(0);
              const eqPath = eqArr.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
              const bhPath = bhArr.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
              const stratColor = session.report!.strategy_return_pct >= 0 ? '#ff2436' : '#00a854';
              const alphaFill = session.report!.alpha_pct >= 0 ? 'rgba(255, 36, 54, 0.08)' : 'rgba(0, 168, 84, 0.08)';
              const areaPath =
                eqPath +
                ' ' +
                bhArr
                  .map((v, i) => ({ x: xOf(i), y: yOf(v) }))
                  .reverse()
                  .map((pt) => `L${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
                  .join(' ') +
                ' Z';
              return (
                <div
                  style={{
                    background: '#ffffff',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                    padding: '6px 10px',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11, marginBottom: 3 }} className="mono">
                    <b style={{ color: '#0f172a' }}>📈 本局双盲策略净值 vs 标的买持曲线</b>
                    <div style={{ display: 'flex', gap: 10, fontSize: 10.5 }}>
                      <span style={{ color: stratColor, fontWeight: 700 }}>
                        ━━ 我的策略 {session.report!.strategy_return_pct >= 0 ? '+' : ''}{session.report!.strategy_return_pct.toFixed(2)}%
                      </span>
                      <span style={{ color: '#64748b' }}>
                        ┅┅ 标的买持 {session.report!.benchmark_return_pct >= 0 ? '+' : ''}{session.report!.benchmark_return_pct.toFixed(2)}%
                      </span>
                      <span style={{ color: session.report!.alpha_pct >= 0 ? '#cf1322' : '#00a854', fontWeight: 700 }}>
                        Alpha {session.report!.alpha_pct >= 0 ? '+' : ''}{session.report!.alpha_pct.toFixed(2)}%
                      </span>
                    </div>
                  </div>
                  <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 86, display: 'block' }}>
                    <line x1={pL} y1={zeroY} x2={W - pR} y2={zeroY} stroke="#cbd5e1" strokeDasharray="3 3" strokeWidth="1" />
                    <path d={areaPath} fill={alphaFill} />
                    <path d={bhPath} fill="none" stroke="#94a3b8" strokeDasharray="4 3" strokeWidth="1.4" />
                    <path d={eqPath} fill="none" stroke={stratColor} strokeWidth="2.1" />
                    <text x={pL - 4} y={pT + 4} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">
                      {maxV >= 0 ? '+' : ''}{maxV.toFixed(1)}%
                    </text>
                    <text x={pL - 4} y={H - pB + 3} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">
                      {minV >= 0 ? '+' : ''}{minV.toFixed(1)}%
                    </text>
                    <text x={pL} y={H - 4} textAnchor="start" fontSize="9.5" fill="#94a3b8" fontFamily="Consolas, monospace">
                      {dtArr[0] || 'T+0'}
                    </text>
                    <text x={W - pR} y={H - 4} textAnchor="end" fontSize="9.5" fill="#94a3b8" fontFamily="Consolas, monospace">
                      {dtArr[dtArr.length - 1] || `T+${eqArr.length - 1}`} ({eqArr.length}日)
                    </text>
                  </svg>
                </div>
              );
            })()}
          </div>
        ) : (
          <div
            style={{
              padding: '10px 14px',
              borderTop: '1px solid #e2e8f0',
              background: '#ffffff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              flexWrap: 'wrap',
            }}
          >
            {/* Buy buttons */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <button
                className="jqka-btn-red"
                style={{ height: 32, padding: '0 10px', fontSize: 12, background: '#fff1f0', color: '#cf1322', border: '1px solid #ffa39e' }}
                disabled={!session || busyAction || loading}
                onClick={() => handleAction('BUY', 0.25)}
              >
                买 1/4
              </button>
              <button
                className="jqka-btn-red"
                style={{ height: 32, padding: '0 12px', fontSize: 12, background: '#ff4d4f' }}
                disabled={!session || busyAction || loading}
                onClick={() => handleAction('BUY', 0.5)}
              >
                <TrendingUp size={13} style={{ marginRight: 4 }} />
                买 1/2 (B)
              </button>
              <button
                className="jqka-btn-red"
                style={{ height: 32, padding: '0 12px', fontSize: 12 }}
                disabled={!session || busyAction || loading}
                onClick={() => handleAction('BUY', 1.0)}
              >
                全仓买
              </button>
            </div>

            {/* Hold / Next Day */}
            <button
              className="ctrl-btn"
              style={{
                height: 34,
                padding: '0 18px',
                fontSize: 12.5,
                fontWeight: 700,
                background: '#eff6ff',
                borderColor: '#93c5fd',
                color: '#1d4ed8',
              }}
              disabled={!session || busyAction || loading}
              onClick={() => handleAction('HOLD', 1.0)}
            >
              <FastForward size={14} />
              观望下一日 (Space)
            </button>

            {/* Sell & Finish buttons */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <button
                className="ctrl-btn"
                style={{
                  height: 32,
                  padding: '0 10px',
                  fontSize: 12,
                  background: isT1Locked || !session?.position_qty ? '#f8fafc' : '#ecfdf5',
                  color: isT1Locked || !session?.position_qty ? '#94a3b8' : '#009c67',
                  borderColor: isT1Locked || !session?.position_qty ? '#e2e8f0' : '#6ee7b7',
                }}
                disabled={!session || busyAction || loading || !session.position_qty}
                onClick={() => handleAction('SELL', 0.5)}
                title={isT1Locked ? 'T+1限制：当日买入需次日方可卖出' : '按收盘价卖出当前可卖仓位的一半'}
              >
                卖一半
              </button>
              <button
                className="ctrl-btn"
                style={{
                  height: 32,
                  padding: '0 12px',
                  fontSize: 12,
                  fontWeight: 700,
                  background: isT1Locked || !session?.position_qty ? '#f8fafc' : '#00a854',
                  color: isT1Locked || !session?.position_qty ? '#94a3b8' : '#ffffff',
                  borderColor: isT1Locked || !session?.position_qty ? '#e2e8f0' : '#00a854',
                }}
                disabled={!session || busyAction || loading || !session.position_qty}
                onClick={() => handleAction('SELL', 1.0)}
                title={isT1Locked ? 'T+1限制：当日买入需次日方可卖出' : '按收盘价清仓全部可卖股数'}
              >
                <TrendingDown size={13} />
                全卖 (S)
              </button>
              <button
                className="ctrl-btn"
                style={{ height: 32, padding: '0 10px', fontSize: 11.5 }}
                disabled={!session || busyAction || loading}
                onClick={() => handleAction('FINISH', 1.0)}
                title="提前结束本局并揭晓真实股票与成绩单"
              >
                <ShieldCheck size={13} />
                立即揭晓
              </button>
            </div>
          </div>
        )}
        </>
        )}
      </div>
    </div>
  );
};
