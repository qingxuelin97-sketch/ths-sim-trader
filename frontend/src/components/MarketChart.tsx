import React, { useEffect, useRef, useState } from 'react';
import type { AlgoTaskRecord, ChartTab, ChipProfileResponse, FillRecord, HoveredBarInfo, Intraday5DResponse, IntradayPoint, KlineBar, OrderRecord } from '../types';
import { calcKDJ, calcMACD, calcRSI, type DrawTool, type SubIndicator } from '../utils/indicators';

interface HLineDrawing {
  id: string;
  kind: 'hline';
  price: number;
}

interface TrendlineDrawing {
  id: string;
  kind: 'trendline';
  t1: string;
  p1: number;
  t2: string;
  p2: number;
}

interface FibDrawing {
  id: string;
  kind: 'fib';
  t1: string;
  p1: number;
  t2: string;
  p2: number;
}

type ChartDrawing = HLineDrawing | TrendlineDrawing | FibDrawing;
type PendingAnchor = { kind: 'trendline' | 'fib'; t1: string; p1: number };

const FIB_LEVELS: Array<{ r: number; label: string; color: string; bold?: boolean }> = [
  { r: 0.0, label: '0.0%', color: '#64748b', bold: true },
  { r: 0.236, label: '23.6%', color: '#0284c7' },
  { r: 0.382, label: '38.2%', color: '#d97706', bold: true },
  { r: 0.5, label: '50.0%', color: '#16a34a', bold: true },
  { r: 0.618, label: '61.8%', color: '#dc2626', bold: true },
  { r: 0.786, label: '78.6%', color: '#7c3aed' },
  { r: 1.0, label: '100.0%', color: '#64748b', bold: true },
];

interface Props {
  tab: ChartTab;
  prevClose: number;
  limitUp: number;
  limitDown: number;
  simTimeStr?: string;
  showMA?: boolean;
  showBOLL?: boolean;
  showMainForceLines?: boolean;
  showChipOverlay?: boolean;
  chipProfile?: ChipProfileResponse | null;
  chipAsOfDate?: string | null;
  onInspectChipAsOf?: (dateStr: string | null) => void;
  benchmarkOverlay?: {
    symbol: string;
    name: string;
    prevClose: number;
    points: IntradayPoint[];
  } | null;
  peerKlineOverlay?: {
    symbol: string;
    name: string;
    bars: KlineBar[];
  } | null;
  mainForceLevels?: {
    cost: number;
    neckline: number;
    boxHigh: number;
    boxLow: number;
    stageCn: string;
  } | null;
  subIndicator?: SubIndicator;
  onChangeSubIndicator?: (ind: SubIndicator) => void;
  drawTool?: DrawTool;
  clearDrawSeq?: number;
  onFinishDrawTool?: () => void;
  positionCost?: number | null;
  lastPrice?: number;
  openOrders?: OrderRecord[];
  algoTasks?: AlgoTaskRecord[];
  onModifyOrder?: (orderId: string, newPrice: number) => void;
  onModifyAlgo?: (taskId: string, newPrice: number) => void;
  onQuickAlert?: (price: number, metric: 'PRICE_GTE' | 'PRICE_LTE') => void;
  onQuickConditional?: (price: number, side: 'BUY' | 'SELL', op: 'GTE' | 'LTE') => void;
  onQuickOrderPrice?: (price: number, side: 'BUY' | 'SELL') => void;
  intraday: IntradayPoint[];
  intraday5d?: Intraday5DResponse | null;
  klines: KlineBar[];
  fills: FillRecord[];
  focusedFill?: FillRecord | null;
  symbol: string;
  onHoverBar?: (info: HoveredBarInfo | null) => void;
}

const WEEKDAYS_CN = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'];
const DRAW_STORAGE_KEY = 'ths_sim_chart_drawings_v1';

function loadDrawings(sym: string): ChartDrawing[] {
  try {
    const raw = localStorage.getItem(DRAW_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed?.[sym]) ? parsed[sym] : [];
  } catch {
    return [];
  }
}

function saveDrawings(sym: string, list: ChartDrawing[]) {
  try {
    const raw = localStorage.getItem(DRAW_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    parsed[sym] = list;
    localStorage.setItem(DRAW_STORAGE_KEY, JSON.stringify(parsed));
  } catch {
    // ignore storage quota errors
  }
}

function formatDateWithWeekday(raw: string): string {
  const datePart = raw.slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(datePart)) {
    const [y, m, d] = datePart.split('-').map(Number);
    const dt = new Date(y, m - 1, d);
    const wk = WEEKDAYS_CN[dt.getDay()];
    if (raw.length > 10) {
      return `${datePart} ${raw.slice(11, 16)} ${wk}`;
    }
    return `${datePart} ${wk}`;
  }
  return raw;
}

function fmtVolShort(lots: number): string {
  if (lots >= 1_000_000) return `${(lots / 1_000_000).toFixed(2)}M`;
  if (lots >= 10_000) return `${(lots / 10_000).toFixed(2)}万`;
  return `${lots}`;
}

/**
 * Full-gesture interactive 10jqka.com.cn (新版同花顺财经) Canvas Chart Engine:
 * - Left-drag horizontal pan across hundreds of historical candles + cursor-anchored wheel zoom
 * - Right Y-axis vertical drag to stretch/compress price scale (+ double-click / button reset)
 * - Dark-charcoal (#262626) X-axis date+weekday pill & Y-axis cursor price pill
 * - 5 Moving Averages (MA5/10/20/30/60) + optional Bollinger Bands (20, 2)
 * - Classic A-share Sub-Chart Indicators: VOL / MACD(12,26,9) / KDJ(9,3,3) / RSI(6,12,24)
 * - Position Cost Line + Live Resting Order Price Lines on chart
 * - Persistent Horizontal Support/Resistance & 2-Point Trendline Drawing Tools
 */
export const MarketChart: React.FC<Props> = ({
  tab,
  prevClose,
  limitUp,
  limitDown,
  simTimeStr,
  showMA = true,
  showBOLL = false,
  showMainForceLines = false,
  showChipOverlay = false,
  chipProfile = null,
  chipAsOfDate = null,
  onInspectChipAsOf,
  benchmarkOverlay = null,
  peerKlineOverlay = null,
  mainForceLevels = null,
  subIndicator = 'VOL',
  onChangeSubIndicator,
  drawTool = 'cursor',
  clearDrawSeq = 0,
  onFinishDrawTool,
  positionCost = null,
  lastPrice,
  openOrders = [],
  algoTasks = [],
  onModifyOrder,
  onModifyAlgo,
  onQuickAlert,
  onQuickConditional,
  onQuickOrderPrice,
  intraday,
  intraday5d,
  klines,
  fills,
  focusedFill = null,
  symbol,
  onHoverBar,
}) => {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const [size, setSize] = useState({ w: 800, h: 360 });
  const [cursor, setCursor] = useState<{ x: number; y: number } | null>(null);
  const [cursorStyle, setCursorStyle] = useState<string>('crosshair');

  // Interactive viewport state
  const [visibleCount, setVisibleCount] = useState<number>(95);
  const [endIdx, setEndIdx] = useState<number>(-1);
  const [yScale, setYScale] = useState<number>(1.0);
  const [yShiftRatio, setYShiftRatio] = useState<number>(0.0);

  // User chart drawings (persisted per symbol)
  const [drawings, setDrawings] = useState<ChartDrawing[]>(() => loadDrawings(symbol));
  const [pendingTrend, setPendingTrend] = useState<PendingAnchor | null>(null);
  // Interactive K-Line Range Ruler (同花顺区间统计测距尺)
  const [rulerRange, setRulerRange] = useState<{ startTime: string; endTime: string | null } | null>(null);
  // Right-click chart price context menu (设预警 / 填入委托 / 画支撑压力线 / 历史筹码CYQ复盘)
  const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number; price: number; barDate?: string } | null>(null);

  // Latest computed coordinate mapping for click-to-draw accuracy
  const coordRef = useRef<{
    padL: number;
    padT: number;
    chartW: number;
    mainH: number;
    mainBottom: number;
    yMax: number;
    ySpan: number;
    barTimes: string[];
  }>({
    padL: 10,
    padT: 26,
    chartW: 600,
    mainH: 200,
    mainBottom: 226,
    yMax: 100,
    ySpan: 10,
    barTimes: [],
  });

  const [draggingOrder, setDraggingOrder] = useState<{ order: OrderRecord; price: number } | null>(null);
  const draggingOrderRef = useRef<{ order: OrderRecord; price: number } | null>(null);
  draggingOrderRef.current = draggingOrder;

  const [draggingAlgo, setDraggingAlgo] = useState<{ task: AlgoTaskRecord; price: number } | null>(null);
  const draggingAlgoRef = useRef<{ task: AlgoTaskRecord; price: number } | null>(null);
  draggingAlgoRef.current = draggingAlgo;

  const dragRef = useRef<{
    mode: 'none' | 'pan' | 'yaxis' | 'order' | 'algo';
    startX: number;
    startY: number;
    startEndIdx: number;
    startYScale: number;
    startYShift: number;
  }>({
    mode: 'none',
    startX: 0,
    startY: 0,
    startEndIdx: 0,
    startYScale: 1,
    startYShift: 0,
  });

  // Load persisted drawings on symbol change
  useEffect(() => {
    setDrawings(loadDrawings(symbol));
    setPendingTrend(null);
    setRulerRange(null);
    setCtxMenu(null);
  }, [symbol]);

  // Clear drawings when parent increments clearDrawSeq
  const lastClearRef = useRef(clearDrawSeq);
  useEffect(() => {
    if (clearDrawSeq !== lastClearRef.current) {
      lastClearRef.current = clearDrawSeq;
      setDrawings([]);
      setPendingTrend(null);
      setRulerRange(null);
      saveDrawings(symbol, []);
    }
  }, [clearDrawSeq, symbol]);

  // Undo latest chart drawing with Ctrl+Z / Cmd+Z (outside text inputs)
  useEffect(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && ev.key.toLowerCase() === 'z') {
        const tag = (ev.target as HTMLElement | null)?.tagName || '';
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        setDrawings((prev) => {
          if (prev.length === 0) return prev;
          ev.preventDefault();
          const next = prev.slice(0, -1);
          saveDrawings(symbol, next);
          return next;
        });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [symbol]);

  // Cancel pending 2-point anchor when switching tool off trendline/fib; clear incomplete ruler on tool exit
  useEffect(() => {
    if (drawTool !== 'trendline' && drawTool !== 'fib') setPendingTrend(null);
    else if (pendingTrend && pendingTrend.kind !== drawTool) setPendingTrend(null);
    if (drawTool !== 'ruler') {
      setRulerRange((prev) => (prev && prev.endTime === null ? null : prev));
    }
  }, [drawTool]);

  // Reset viewport cleanly when symbol or chart period changes
  useEffect(() => {
    setVisibleCount(95);
    setEndIdx(-1);
    setYScale(1.0);
    setYShiftRatio(0.0);
    setCursor(null);
    setRulerRange(null);
    onHoverBar?.(null);
  }, [symbol, tab]);

  // ResizeObserver for crisp HiDPI rendering
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const cr = entry.contentRect;
        if (cr.width > 10 && cr.height > 10) {
          setSize({ w: Math.floor(cr.width), h: Math.floor(cr.height) });
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Resolve effective visible slice indices for K-lines
  const totalBars = klines.length;
  const effCount = Math.max(12, Math.min(Math.max(12, totalBars), Math.round(visibleCount)));
  const resolvedEnd =
    totalBars === 0
      ? 0
      : endIdx < 0
        ? totalBars - 1
        : Math.max(Math.min(effCount - 1, totalBars - 1), Math.min(totalBars - 1, Math.round(endIdx)));
  const startIdx = Math.max(0, resolvedEnd - effCount + 1);
  const sliceLen = Math.max(0, resolvedEnd - startIdx + 1);

  // Non-passive wheel listener for smooth cursor-anchored zoom
  const stateRef = useRef({ tab, totalBars, effCount, resolvedEnd, startIdx, sliceLen, w: size.w });
  stateRef.current = { tab, totalBars, effCount, resolvedEnd, startIdx, sliceLen, w: size.w };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const onWheel = (e: WheelEvent) => {
      const st = stateRef.current;
      if (st.tab === 'intraday' || st.tab === '5d' || st.totalBars <= 12) return;
      e.preventDefault();

      const rect = canvas.getBoundingClientRect();
      const mouseX = e.clientX - rect.left;
      const padL = 10;
      const padR = 66;
      const chartW = Math.max(100, st.w - padL - padR);
      const relX = Math.max(0, Math.min(1, (mouseX - padL) / chartW));

      const anchorBar = st.startIdx + relX * st.sliceLen;
      const zoomFactor = e.deltaY < 0 ? 0.84 : 1.19;
      const nextCount = Math.max(12, Math.min(st.totalBars, Math.round(st.effCount * zoomFactor)));
      if (nextCount === st.effCount) return;

      const nextStart = anchorBar - relX * nextCount;
      let nextEnd = Math.round(nextStart + nextCount - 1);
      if (nextEnd >= st.totalBars - 1) {
        nextEnd = -1;
      } else {
        nextEnd = Math.max(nextCount - 1, nextEnd);
      }

      setVisibleCount(nextCount);
      setEndIdx(nextEnd);
    };

    canvas.addEventListener('wheel', onWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', onWheel);
  }, []);

  // Keyboard arrow navigation for candle-by-candle crosshair nudging
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'Escape') {
        setRulerRange(null);
        setPendingTrend(null);
        setCtxMenu(null);
        return;
      }
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      const st = stateRef.current;
      if (st.tab === 'intraday' || st.tab === '5d' || st.sliceLen <= 0) return;
      const padL = 10;
      const padR = 66;
      const chartW = Math.max(100, st.w - padL - padR);
      const step = chartW / st.sliceLen;
      setCursor((prev) => {
        const curIdx = prev
          ? Math.max(0, Math.min(st.sliceLen - 1, Math.floor(((prev.x - padL) / chartW) * st.sliceLen)))
          : st.sliceLen - 1;
        const nextIdx = Math.max(0, Math.min(st.sliceLen - 1, curIdx + (e.key === 'ArrowRight' ? 1 : -1)));
        const nextX = padL + step * nextIdx + step / 2;
        return { x: nextX, y: prev ? prev.y : 120 };
      });
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const padL = 10;
  const padR = 66;
  const padT = 26;
  const padB = 24;

  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (ctxMenu) setCtxMenu(null);
    if (e.button !== 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const chartW = Math.max(100, size.w - padL - padR);
    const cm = coordRef.current;

    const hitActiveOrder = (py: number): OrderRecord | null => {
      if (!onModifyOrder || cm.ySpan <= 0 || cm.mainH <= 0) return null;
      const actives = openOrders
        .filter((o) => o.symbol === symbol && (o.status === 'OPEN' || o.status === 'PARTIALLY_FILLED'))
        .slice(0, 6);
      for (const o of actives) {
        const oy = cm.padT + ((cm.yMax - o.price) / cm.ySpan) * cm.mainH;
        if (Math.abs(oy - py) <= 7) return o;
      }
      return null;
    };

    const hitActiveAlgo = (py: number): AlgoTaskRecord | null => {
      if (!onModifyAlgo || cm.ySpan <= 0 || cm.mainH <= 0) return null;
      const actives = algoTasks
        .filter(
          (t) =>
            t.symbol === symbol &&
            t.status === 'ACTIVE' &&
            (t.kind === 'CONDITIONAL' || t.kind === 'TRAILING_STOP') &&
            typeof t.trigger_price === 'number' &&
            t.trigger_price > 0,
        )
        .slice(0, 6);
      for (const t of actives) {
        const ay = cm.padT + ((cm.yMax - Number(t.trigger_price)) / cm.ySpan) * cm.mainH;
        if (Math.abs(ay - py) <= 8) return t;
      }
      return null;
    };

    // Interactive Chart Resting-Order Drag-to-Modify (Cancel & Replace)
    if (drawTool === 'cursor' && onModifyOrder && x >= padL && x <= padL + chartW && y >= cm.padT && y <= cm.mainBottom) {
      const hit = hitActiveOrder(y);
      if (hit) {
        dragRef.current = {
          mode: 'order',
          startX: x,
          startY: y,
          startEndIdx: resolvedEnd,
          startYScale: yScale,
          startYShift: yShiftRatio,
        };
        setDraggingOrder({ order: hit, price: hit.price });
        setCursorStyle('ns-resize');
        return;
      }
    }

    // Interactive Chart OCO / Conditional / Trailing-Stop Drag-to-Modify Trigger Price
    if (drawTool === 'cursor' && onModifyAlgo && x >= padL && x <= padL + chartW && y >= cm.padT && y <= cm.mainBottom) {
      const hitA = hitActiveAlgo(y);
      if (hitA && hitA.trigger_price) {
        dragRef.current = {
          mode: 'algo',
          startX: x,
          startY: y,
          startEndIdx: resolvedEnd,
          startYScale: yScale,
          startYShift: yShiftRatio,
        };
        setDraggingAlgo({ task: hitA, price: Number(hitA.trigger_price) });
        setCursorStyle('ns-resize');
        return;
      }
    }

    // Interactive K-Line Range Ruler (测距尺 / Shift+Click on K-line bars)
    const isRulerAction = tab !== 'intraday' && tab !== '5d' && (drawTool === 'ruler' || (drawTool === 'cursor' && e.shiftKey));
    if (isRulerAction && x >= padL && x <= padL + chartW && y >= cm.padT && y <= cm.mainBottom && cm.barTimes.length > 0) {
      const idx = Math.max(0, Math.min(cm.barTimes.length - 1, Math.floor(((x - padL) / chartW) * cm.barTimes.length)));
      const tStr = cm.barTimes[idx];
      if (!rulerRange || rulerRange.endTime !== null) {
        setRulerRange({ startTime: tStr, endTime: null });
      } else {
        setRulerRange({ startTime: rulerRange.startTime, endTime: tStr });
        if (drawTool === 'ruler') {
          onFinishDrawTool?.();
        }
      }
      return;
    }

    // Interactive Drawing Tool Mode (Horizontal Line / 2-Point Trendline)
    if (drawTool !== 'cursor' && drawTool !== 'ruler' && x >= padL && x <= padL + chartW && y >= cm.padT && y <= cm.mainBottom) {
      const clickedPrice = Math.round((cm.yMax - ((y - cm.padT) / Math.max(1, cm.mainH)) * cm.ySpan) * 100) / 100;
      if (drawTool === 'hline') {
        const next: ChartDrawing[] = [...drawings, { id: `hl_${Date.now()}`, kind: 'hline', price: clickedPrice }];
        setDrawings(next);
        saveDrawings(symbol, next);
        onFinishDrawTool?.();
        return;
      }
      if ((drawTool === 'trendline' || drawTool === 'fib') && cm.barTimes.length > 0) {
        const idx = Math.max(0, Math.min(cm.barTimes.length - 1, Math.floor(((x - padL) / chartW) * cm.barTimes.length)));
        const tStr = cm.barTimes[idx];
        if (!pendingTrend || pendingTrend.kind !== drawTool) {
          setPendingTrend({ kind: drawTool, t1: tStr, p1: clickedPrice });
        } else {
          const next: ChartDrawing[] = [
            ...drawings,
            drawTool === 'fib'
              ? { id: `fib_${Date.now()}`, kind: 'fib', t1: pendingTrend.t1, p1: pendingTrend.p1, t2: tStr, p2: clickedPrice }
              : { id: `tl_${Date.now()}`, kind: 'trendline', t1: pendingTrend.t1, p1: pendingTrend.p1, t2: tStr, p2: clickedPrice },
          ];
          setDrawings(next);
          saveDrawings(symbol, next);
          setPendingTrend(null);
          onFinishDrawTool?.();
        }
        return;
      }
    }

    if (x >= padL + chartW) {
      dragRef.current = {
        mode: 'yaxis',
        startX: x,
        startY: y,
        startEndIdx: resolvedEnd,
        startYScale: yScale,
        startYShift: yShiftRatio,
      };
      setCursorStyle('ns-resize');
    } else {
      dragRef.current = {
        mode: 'pan',
        startX: x,
        startY: y,
        startEndIdx: resolvedEnd,
        startYScale: yScale,
        startYShift: yShiftRatio,
      };
      setCursorStyle('grabbing');
    }
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const chartW = Math.max(100, size.w - padL - padR);
    const drag = dragRef.current;

    if (drag.mode === 'order') {
      const curDrag = draggingOrderRef.current;
      const cm = coordRef.current;
      if (curDrag && cm.mainH > 0 && cm.ySpan > 0) {
        const rawP = cm.yMax - ((y - cm.padT) / Math.max(1, cm.mainH)) * cm.ySpan;
        const clamped = Math.max(limitDown || 0.01, Math.min(limitUp || rawP, Math.round(rawP * 100) / 100));
        setDraggingOrder({ order: curDrag.order, price: clamped });
      }
      setCursorStyle('ns-resize');
      return;
    }

    if (drag.mode === 'algo') {
      const curDrag = draggingAlgoRef.current;
      const cm = coordRef.current;
      if (curDrag && cm.mainH > 0 && cm.ySpan > 0) {
        const rawP = cm.yMax - ((y - cm.padT) / Math.max(1, cm.mainH)) * cm.ySpan;
        const clamped = Math.max(0.01, Math.round(rawP * 100) / 100);
        setDraggingAlgo({ task: curDrag.task, price: clamped });
      }
      setCursorStyle('ns-resize');
      return;
    }

    if (drag.mode === 'yaxis') {
      const dy = y - drag.startY;
      const nextScale = Math.max(0.25, Math.min(4.5, drag.startYScale * Math.exp(-dy * 0.0085)));
      setYScale(nextScale);
      return;
    }

    if (drag.mode === 'pan') {
      const dx = x - drag.startX;
      const dy = y - drag.startY;
      if (tab !== 'intraday' && tab !== '5d' && totalBars > 0) {
        const pxPerBar = chartW / Math.max(1, effCount);
        const shiftBars = Math.round(dx / pxPerBar);
        let nextEnd = drag.startEndIdx - shiftBars;
        if (nextEnd >= totalBars - 1) {
          setEndIdx(-1);
        } else {
          nextEnd = Math.max(Math.min(effCount - 1, totalBars - 1), nextEnd);
          setEndIdx(nextEnd);
        }
      }
      if (Math.abs(yScale - 1.0) > 0.03) {
        const volH = Math.max(46, Math.floor((size.h - padT - padB) * 0.25));
        const mainH = Math.max(90, size.h - padT - padB - volH - 20);
        setYShiftRatio(Math.max(-1.2, Math.min(1.2, drag.startYShift + dy / mainH)));
      }
      setCursor({ x, y });
      return;
    }

    if (x >= padL + chartW) {
      setCursorStyle('ns-resize');
      setCursor(null);
      onHoverBar?.(null);
    } else {
      let overOrder = false;
      const cm = coordRef.current;
      if (drawTool === 'cursor' && cm.ySpan > 0 && cm.mainH > 0 && y >= cm.padT && y <= cm.mainBottom) {
        if (onModifyOrder) {
          for (const o of openOrders
            .filter((od) => od.symbol === symbol && (od.status === 'OPEN' || od.status === 'PARTIALLY_FILLED'))
            .slice(0, 6)) {
            const oy = cm.padT + ((cm.yMax - o.price) / cm.ySpan) * cm.mainH;
            if (Math.abs(oy - y) <= 7) {
              overOrder = true;
              break;
            }
          }
        }
        if (!overOrder && onModifyAlgo) {
          for (const t of algoTasks
            .filter(
              (a) =>
                a.symbol === symbol &&
                a.status === 'ACTIVE' &&
                (a.kind === 'CONDITIONAL' || a.kind === 'TRAILING_STOP') &&
                typeof a.trigger_price === 'number' &&
                a.trigger_price > 0,
            )
            .slice(0, 6)) {
            const ay = cm.padT + ((cm.yMax - Number(t.trigger_price)) / cm.ySpan) * cm.mainH;
            if (Math.abs(ay - y) <= 8) {
              overOrder = true;
              break;
            }
          }
        }
      }
      setCursorStyle(drawTool !== 'cursor' ? 'cell' : overOrder ? 'ns-resize' : 'crosshair');
      setCursor({ x, y });
    }
  };

  const stopDrag = (commitOrder = true) => {
    if (dragRef.current.mode === 'order') {
      const curDrag = draggingOrderRef.current;
      dragRef.current.mode = 'none';
      setDraggingOrder(null);
      setCursorStyle(drawTool !== 'cursor' ? 'cell' : 'crosshair');
      if (commitOrder && curDrag && Math.abs(curDrag.price - curDrag.order.price) >= 0.01) {
        onModifyOrder?.(curDrag.order.order_id, curDrag.price);
      }
      return;
    }
    if (dragRef.current.mode === 'algo') {
      const curDrag = draggingAlgoRef.current;
      dragRef.current.mode = 'none';
      setDraggingAlgo(null);
      setCursorStyle(drawTool !== 'cursor' ? 'cell' : 'crosshair');
      if (commitOrder && curDrag && Math.abs(curDrag.price - Number(curDrag.task.trigger_price || 0)) >= 0.01) {
        onModifyAlgo?.(curDrag.task.task_id, curDrag.price);
      }
      return;
    }
    if (dragRef.current.mode !== 'none') {
      dragRef.current.mode = 'none';
      setCursorStyle(drawTool !== 'cursor' ? 'cell' : 'crosshair');
    }
  };

  const handleMouseLeave = () => {
    stopDrag(false);
    setCursor(null);
    onHoverBar?.(null);
  };

  const handleDoubleClick = () => {
    setYScale(1.0);
    setYShiftRatio(0.0);
    setEndIdx(-1);
    setVisibleCount(95);
    setCtxMenu(null);
  };

  const handleContextMenu = (e: React.MouseEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const cm = coordRef.current;
    const chartW = Math.max(100, size.w - padL - padR);
    if (cm.ySpan <= 0 || cm.mainH <= 0 || x < padL || x > padL + chartW || y < cm.padT || y > cm.mainBottom) {
      setCtxMenu(null);
      return;
    }
    const rawP = cm.yMax - ((y - cm.padT) / Math.max(1, cm.mainH)) * cm.ySpan;
    // Keep exact unclamped chart price for historical K-line horizontal lines & multi-day price alerts;
    // limit-order quick-fill clamps cleanly to today's [limitDown, limitUp] inside the menu renderer.
    const clickedPrice = Math.max(0.01, Math.round(rawP * 100) / 100);
    let barDate: string | undefined;
    if (tab !== 'intraday' && tab !== '5d' && cm.barTimes.length > 0) {
      const bi = Math.max(0, Math.min(cm.barTimes.length - 1, Math.floor(((x - padL) / chartW) * cm.barTimes.length)));
      const rawT = cm.barTimes[bi] || '';
      if (/^\d{4}-\d{2}-\d{2}/.test(rawT)) barDate = rawT.slice(0, 10);
    }
    const menuX = Math.max(8, Math.min(size.w - 232, x + 4));
    const menuY = Math.max(8, Math.min(size.h - 190, y + 4));
    setCtxMenu({ x: menuX, y: menuY, price: clickedPrice, barDate });
  };

  // Emit hovered bar to parent Quote Header
  useEffect(() => {
    if (!onHoverBar) return;
    if (!cursor) {
      onHoverBar(null);
      return;
    }
    const chartW = Math.max(100, size.w - padL - padR);
    if (cursor.x < padL || cursor.x > padL + chartW) {
      onHoverBar(null);
      return;
    }

    if (tab === 'intraday') {
      const n = intraday.length;
      if (n <= 0) return;
      const denom = Math.max(n, 240);
      const idx = Math.max(0, Math.min(n - 1, Math.round(((cursor.x - padL) / chartW) * (denom - 1))));
      const pt = intraday[idx];
      if (!pt) return;
      const chg = pt.price - prevClose;
      const pct = prevClose > 0 ? (chg / prevClose) * 100 : 0;
      onHoverBar({
        time: pt.time_str,
        price: pt.price,
        open: intraday[0]?.price || pt.price,
        high: pt.price,
        low: pt.price,
        close: pt.price,
        prevClose,
        change: chg,
        changePct: pct,
        volumeLots: pt.volume_lots,
        turnover: pt.turnover,
      });
    } else if (tab === '5d') {
      const pts5 = intraday5d?.points || [];
      const days5 = intraday5d?.days || [];
      const refPrev = intraday5d?.prev_close || prevClose;
      if (pts5.length <= 0 || days5.length <= 0) return;
      const nDays = days5.length;
      const colW = chartW / nDays;
      const relX = cursor.x - padL;
      const dIdx = Math.max(0, Math.min(nDays - 1, Math.floor(relX / colW)));
      const dayPts = pts5.filter((p) => p.day_index === dIdx);
      if (dayPts.length <= 0) return;
      const fracInDay = Math.max(0, Math.min(1, (relX - dIdx * colW) / Math.max(1, colW)));
      const pIdx = Math.max(0, Math.min(dayPts.length - 1, Math.round(fracInDay * Math.max(dayPts.length - 1, 47))));
      const pt = dayPts[pIdx];
      if (!pt) return;
      const chg = pt.price - refPrev;
      const pct = refPrev > 0 ? (chg / refPrev) * 100 : 0;
      onHoverBar({
        time: `${pt.date.slice(5)} ${pt.time}`,
        price: pt.price,
        open: dayPts[0]?.price || pt.price,
        high: pt.price,
        low: pt.price,
        close: pt.price,
        prevClose: refPrev,
        change: chg,
        changePct: pct,
        volumeLots: pt.volume_lots,
        turnover: pt.volume_lots * 100 * pt.price,
      });
    } else {
      if (sliceLen <= 0) return;
      const relIdx = Math.max(0, Math.min(sliceLen - 1, Math.floor(((cursor.x - padL) / chartW) * sliceLen)));
      const absIdx = startIdx + relIdx;
      const b = klines[absIdx];
      if (!b) return;
      const refPrev = absIdx > 0 ? klines[absIdx - 1].close : b.open;
      const chg = b.close - refPrev;
      const pct = refPrev > 0 ? (chg / refPrev) * 100 : 0;
      onHoverBar({
        time: b.time,
        price: b.close,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        prevClose: refPrev,
        change: chg,
        changePct: pct,
        volumeLots: b.volume_lots,
        turnover: b.turnover || b.volume_lots * 100 * b.close,
      });
    }
  }, [cursor?.x, tab, startIdx, sliceLen, intraday, intraday5d, klines, prevClose, size.w]);

  const effSubInd: SubIndicator = tab === 'intraday' || tab === '5d' ? 'VOL' : subIndicator;
  const volRatio = effSubInd === 'VOL' ? 0.23 : 0.27;
  const volH = Math.max(54, Math.floor((size.h - padT - padB) * volRatio));
  const gapV = 20;
  const mainH = Math.max(90, size.h - padT - padB - volH - gapV);
  const mainBottom = padT + mainH;
  const volTop = mainBottom + gapV;

  // Main Canvas Render Effect
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = size.w * dpr;
    canvas.height = size.h * dpr;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const W = size.w;
    const H = size.h;
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, W, H);

    const chartW = Math.max(100, W - padL - padR);
    const volBottom = volTop + volH;

    // Subtle 10jqka grid lines
    ctx.strokeStyle = '#f2f3f5';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 5; i++) {
      const y = Math.round(padT + (mainH * i) / 5) + 0.5;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + chartW, y);
      ctx.stroke();
    }
    ctx.strokeStyle = '#ebedf0';
    ctx.beginPath();
    ctx.moveTo(padL, mainBottom + 2.5);
    ctx.lineTo(W, mainBottom + 2.5);
    ctx.moveTo(padL, volBottom + 0.5);
    ctx.lineTo(W, volBottom + 0.5);
    ctx.moveTo(padL + chartW + 0.5, padT);
    ctx.lineTo(padL + chartW + 0.5, volBottom);
    ctx.stroke();

    const symFills = fills.filter((f) => f.symbol === symbol);
    const symOpenOrders = openOrders.filter(
      (o) => o.symbol === symbol && (o.status === 'OPEN' || o.status === 'PARTIALLY_FILLED'),
    );

    if (tab === 'intraday') {
      const res = drawIntraday(ctx, {
        W,
        H,
        padL,
        padT,
        chartW,
        mainH,
        mainBottom,
        volTop,
        volH,
        volBottom,
        prevClose,
        intraday,
        cursor,
        yScale,
        yShiftRatio,
        symFills,
        simTimeStr,
        positionCost,
        openOrders: symOpenOrders,
        drawings,
        pendingTrend,
        benchmarkOverlay,
      });
      if (res) coordRef.current = res;
    } else if (tab === '5d') {
      const res = drawFiveDayIntraday(ctx, {
        W,
        H,
        padL,
        padT,
        chartW,
        mainH,
        mainBottom,
        volTop,
        volH,
        volBottom,
        fallbackPrevClose: prevClose,
        intraday5d: intraday5d || null,
        cursor,
        yScale,
        yShiftRatio,
        simTimeStr,
        positionCost,
        openOrders: symOpenOrders,
        drawings,
        pendingTrend,
      });
      if (res) coordRef.current = res;
    } else {
      const res = drawKlines(ctx, {
        W,
        H,
        padL,
        padT,
        chartW,
        mainH,
        mainBottom,
        volTop,
        volH,
        volBottom,
        klines,
        startIdx,
        resolvedEnd,
        cursor,
        yScale,
        yShiftRatio,
        showMA,
        showBOLL,
        showMainForceMarkers: showMainForceLines,
        showChipOverlay,
        chipProfile,
        chipAsOfDate,
        peerKlineOverlay,
        subIndicator: effSubInd,
        simTimeStr,
        symFills,
        focusedFill: focusedFill && focusedFill.symbol === symbol ? focusedFill : null,
        positionCost,
        openOrders: symOpenOrders,
        drawings,
        pendingTrend,
      });
      if (res) {
        coordRef.current = res;
        // Optional Main-Force K-Line Key Price Lines Overlay (主力成本 / 颈线位 / 箱体上下沿)
        if (showMainForceLines && mainForceLevels && res.ySpan > 0 && res.mainH > 0) {
          const guideLevels: Array<{ price: number; label: string; color: string; dash: number[] }> = [
            { price: mainForceLevels.cost, label: `主力成本 ¥${mainForceLevels.cost.toFixed(2)}`, color: '#722ed1', dash: [6, 3] },
            { price: mainForceLevels.neckline, label: `颈线位 ¥${mainForceLevels.neckline.toFixed(2)}`, color: '#fa8c16', dash: [4, 3] },
            { price: mainForceLevels.boxHigh, label: `箱体上沿 ¥${mainForceLevels.boxHigh.toFixed(2)}`, color: '#1677ff', dash: [2, 4] },
            { price: mainForceLevels.boxLow, label: `箱体下沿 ¥${mainForceLevels.boxLow.toFixed(2)}`, color: '#1677ff', dash: [2, 4] },
          ];
          ctx.save();
          const placedGuideBadges: Array<{ x: number; y: number; w: number }> = [];
          for (const lv of guideLevels) {
            if (!lv.price || lv.price <= 0) continue;
            const gy = Math.round(res.padT + ((res.yMax - lv.price) / res.ySpan) * res.mainH) + 0.5;
            if (gy < res.padT + 4 || gy > res.mainBottom - 4) continue;
            ctx.strokeStyle = lv.color;
            ctx.globalAlpha = 0.72;
            ctx.lineWidth = 1.1;
            ctx.setLineDash(lv.dash);
            ctx.beginPath();
            ctx.moveTo(padL, gy);
            ctx.lineTo(padL + chartW, gy);
            ctx.stroke();
            ctx.setLineDash([]);
            ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
            const tw = ctx.measureText(lv.label).width + 8;
            let lx = padL + 6;
            const by = Math.max(res.padT + 2, gy - 13);
            for (const pb of placedGuideBadges) {
              if (Math.abs(pb.y - by) < 15 && lx < pb.x + pb.w + 4 && lx + tw > pb.x - 4) {
                lx = pb.x + pb.w + 4;
              }
            }
            placedGuideBadges.push({ x: lx, y: by, w: tw });
            ctx.globalAlpha = 0.9;
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(lx, by, tw, 13);
            ctx.strokeStyle = lv.color;
            ctx.lineWidth = 0.7;
            ctx.strokeRect(lx, by, tw, 13);
            ctx.fillStyle = lv.color;
            ctx.textAlign = 'left';
            ctx.fillText(lv.label, lx + 4, by + 9.5);
          }
          ctx.restore();
        }
        // Interactive K-Line Range Ruler Overlay (shaded zone + start/end markers + diagonal delta connector)
        if (rulerRange && klines.length > 0 && res.ySpan > 0 && res.mainH > 0) {
          const nVisR = Math.max(1, resolvedEnd - startIdx + 1);
          const stepR = chartW / nVisR;
          const idxA = klines.findIndex((b) => b.time === rulerRange.startTime);
          let idxB = -1;
          if (rulerRange.endTime !== null) {
            idxB = klines.findIndex((b) => b.time === rulerRange.endTime);
          } else if (cursor && cursor.x >= padL && cursor.x <= padL + chartW) {
            const hoverLocal = Math.max(0, Math.min(nVisR - 1, Math.floor(((cursor.x - padL) / chartW) * nVisR)));
            idxB = Math.min(klines.length - 1, startIdx + hoverLocal);
          }
          if (idxA >= 0 && idxB >= 0) {
            const loI = Math.min(idxA, idxB);
            const hiI = Math.max(idxA, idxB);
            const basePx = loI > 0 ? klines[loI - 1].close : klines[loI].open;
            const isGain = klines[hiI].close >= basePx;
            const bandFill = isGain ? 'rgba(255, 57, 26, 0.08)' : 'rgba(0, 156, 103, 0.09)';
            const bandStroke = isGain ? '#ff391a' : '#009c67';
            const visLo = loI - startIdx;
            const visHi = hiI - startIdx;
            if (visHi >= 0 && visLo < nVisR) {
              const x1 = Math.max(padL, padL + stepR * Math.max(0, visLo));
              const x2 = Math.min(padL + chartW, padL + stepR * (Math.min(nVisR - 1, visHi) + 1));
              ctx.save();
              ctx.fillStyle = bandFill;
              ctx.fillRect(x1, padT, Math.max(2, x2 - x1), volBottom - padT);
              ctx.strokeStyle = bandStroke;
              ctx.lineWidth = 1.1;
              ctx.setLineDash([4, 3]);
              if (visLo >= 0 && visLo < nVisR) {
                const sx = Math.round(padL + stepR * visLo + stepR / 2) + 0.5;
                ctx.beginPath();
                ctx.moveTo(sx, padT);
                ctx.lineTo(sx, volBottom);
                ctx.stroke();
              }
              if (visHi >= 0 && visHi < nVisR) {
                const ex = Math.round(padL + stepR * visHi + stepR / 2) + 0.5;
                ctx.beginPath();
                ctx.moveTo(ex, padT);
                ctx.lineTo(ex, volBottom);
                ctx.stroke();
              }
              if (visLo >= 0 && visLo < nVisR && visHi >= 0 && visHi < nVisR) {
                const sx = padL + stepR * visLo + stepR / 2;
                const ex = padL + stepR * visHi + stepR / 2;
                const sy = Math.max(padT + 2, Math.min(mainBottom - 2, res.padT + ((res.yMax - klines[loI].close) / res.ySpan) * res.mainH));
                const ey = Math.max(padT + 2, Math.min(mainBottom - 2, res.padT + ((res.yMax - klines[hiI].close) / res.ySpan) * res.mainH));
                ctx.setLineDash([3, 2]);
                ctx.lineWidth = 1.4;
                ctx.beginPath();
                ctx.moveTo(sx, sy);
                ctx.lineTo(ex, ey);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.fillStyle = bandStroke;
                ctx.beginPath();
                ctx.arc(sx, sy, 3.2, 0, Math.PI * 2);
                ctx.arc(ex, ey, 3.2, 0, Math.PI * 2);
                ctx.fill();
              }
              ctx.restore();
            }
          }
        }
      }
    }

    // Live Active OCO / Conditional / Trailing-Stop Trigger Lines Overlay (across 分时, 五日, and ALL K-Line periods!)
    if (algoTasks && algoTasks.length > 0 && coordRef.current.ySpan > 0 && coordRef.current.mainH > 0) {
      const cm = coordRef.current;
      const symAlgos = algoTasks.filter(
        (t) =>
          t.symbol === symbol &&
          t.status === 'ACTIVE' &&
          (t.kind === 'CONDITIONAL' || t.kind === 'TRAILING_STOP') &&
          typeof t.trigger_price === 'number' &&
          t.trigger_price > 0,
      );
      let topOffCount = 0;
      let botOffCount = 0;
      const refBase = positionCost && positionCost > 0 ? positionCost : lastPrice && lastPrice > 0 ? lastPrice : prevClose;
      ctx.save();
      for (const t of symAlgos.slice(0, 6)) {
        const px = Number(t.trigger_price);
        const pctStr = refBase > 0 ? `${px >= refBase ? '+' : ''}${(((px - refBase) / refBase) * 100).toFixed(1)}%` : '';
        const isTp = t.side === 'SELL' && t.trigger_op === 'GTE';
        const isSl = t.kind === 'TRAILING_STOP' || (t.side === 'SELL' && t.trigger_op === 'LTE');
        const col = isTp ? '#cf1322' : isSl ? '#008758' : '#722ed1';
        const prefix =
          t.kind === 'TRAILING_STOP'
            ? '移动止损'
            : t.oco_group_id
              ? isTp
                ? 'OCO止盈'
                : 'OCO止损'
              : t.side === 'BUY'
                ? '买条件'
                : '卖条件';
        const label = `${onModifyAlgo ? '↕ ' : ''}${prefix} ¥${px.toFixed(2)}${pctStr ? ` (${pctStr})` : ''}`;
        const ay = Math.round(cm.padT + ((cm.yMax - px) / cm.ySpan) * cm.mainH) + 0.5;
        ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
        if (ay >= cm.padT + 2 && ay <= cm.mainBottom - 2) {
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.15;
          ctx.setLineDash([5, 3]);
          ctx.beginPath();
          ctx.moveTo(padL, ay);
          ctx.lineTo(padL + chartW, ay);
          ctx.stroke();
          ctx.setLineDash([]);
          const tw = ctx.measureText(label).width + 10;
          const bx = padL + chartW - tw - 4;
          const by = Math.max(cm.padT + 2, ay - 15);
          ctx.fillStyle = col;
          ctx.beginPath();
          ctx.roundRect(bx, by, tw, 14, 3);
          ctx.fill();
          ctx.fillStyle = '#ffffff';
          ctx.textAlign = 'left';
          ctx.fillText(label, bx + 5, by + 10.5);
        } else if (ay < cm.padT + 2) {
          // Clamped top-edge indicator pill when trigger lies above zoomed intraday range (never squishes curve!)
          const edgeLbl = `▲ ${label}`;
          const tw = ctx.measureText(edgeLbl).width + 10;
          const bx = padL + chartW - tw - 4;
          const by = cm.padT + 4 + topOffCount * 16;
          topOffCount += 1;
          ctx.fillStyle = 'rgba(255,255,255,0.92)';
          ctx.beginPath();
          ctx.roundRect(bx, by, tw, 14, 3);
          ctx.fill();
          ctx.strokeStyle = col;
          ctx.lineWidth = 0.9;
          ctx.stroke();
          ctx.fillStyle = col;
          ctx.textAlign = 'left';
          ctx.fillText(edgeLbl, bx + 5, by + 10.5);
        } else {
          // Clamped bottom-edge indicator pill when trigger lies below zoomed intraday range
          const edgeLbl = `▼ ${label}`;
          const tw = ctx.measureText(edgeLbl).width + 10;
          const bx = padL + chartW - tw - 4;
          const by = cm.mainBottom - 18 - botOffCount * 16;
          botOffCount += 1;
          ctx.fillStyle = 'rgba(255,255,255,0.92)';
          ctx.beginPath();
          ctx.roundRect(bx, by, tw, 14, 3);
          ctx.fill();
          ctx.strokeStyle = col;
          ctx.lineWidth = 0.9;
          ctx.stroke();
          ctx.fillStyle = col;
          ctx.textAlign = 'left';
          ctx.fillText(edgeLbl, bx + 5, by + 10.5);
        }
      }
      ctx.restore();
    }

    // Live Drag-to-Modify OCO / Conditional Trigger Line Preview Overlay
    if (draggingAlgo && coordRef.current.ySpan > 0 && coordRef.current.mainH > 0) {
      const cm = coordRef.current;
      const dy = Math.round(cm.padT + ((cm.yMax - draggingAlgo.price) / cm.ySpan) * cm.mainH) + 0.5;
      if (dy >= cm.padT - 2 && dy <= cm.mainBottom + 2) {
        const t = draggingAlgo.task;
        const isTp = t.side === 'SELL' && t.trigger_op === 'GTE';
        const tag = t.kind === 'TRAILING_STOP' ? '移动止损' : t.oco_group_id ? (isTp ? 'OCO止盈' : 'OCO止损') : '条件单';
        const refBase = positionCost && positionCost > 0 ? positionCost : lastPrice && lastPrice > 0 ? lastPrice : prevClose;
        const pctStr = refBase > 0 ? ` (${draggingAlgo.price >= refBase ? '+' : ''}${(((draggingAlgo.price - refBase) / refBase) * 100).toFixed(1)}%)` : '';
        ctx.strokeStyle = '#d97706';
        ctx.lineWidth = 1.65;
        ctx.setLineDash([5, 3]);
        ctx.beginPath();
        ctx.moveTo(padL, dy);
        ctx.lineTo(padL + chartW, dy);
        ctx.stroke();
        ctx.setLineDash([]);
        const lbl = `↕ 松手改${tag}: ¥${Number(t.trigger_price || 0).toFixed(2)} → ¥${draggingAlgo.price.toFixed(2)}${pctStr}`;
        ctx.font = 'bold 10.5px -apple-system, Consolas, sans-serif';
        const tw = ctx.measureText(lbl).width + 12;
        const bx = padL + chartW - tw - 4;
        const by = Math.max(padT + 2, dy - 16);
        ctx.fillStyle = '#d97706';
        ctx.beginPath();
        ctx.roundRect(bx, by, tw, 15, 3);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'left';
        ctx.fillText(lbl, bx + 6, by + 11);
        drawRightPricePill(ctx, padL + chartW, dy, draggingAlgo.price.toFixed(2), '#d97706');
      }
    }

    // Live Drag-to-Modify Resting Order Preview Overlay
    if (draggingOrder && coordRef.current.ySpan > 0 && coordRef.current.mainH > 0) {
      const cm = coordRef.current;
      const dy = Math.round(cm.padT + ((cm.yMax - draggingOrder.price) / cm.ySpan) * cm.mainH) + 0.5;
      if (dy >= cm.padT - 2 && dy <= cm.mainBottom + 2) {
        const isBuy = draggingOrder.order.side === 'BUY';
        const remQty = draggingOrder.order.remaining_quantity;
        const isStarDrag = draggingOrder.order.symbol.startsWith('sh688') || draggingOrder.order.symbol.startsWith('sh689');
        const remLbl = isStarDrag || remQty % 100 !== 0 ? `${remQty}股` : `${Math.max(1, Math.floor(remQty / 100))}手`;
        ctx.strokeStyle = '#d97706';
        ctx.lineWidth = 1.6;
        ctx.setLineDash([5, 3]);
        ctx.beginPath();
        ctx.moveTo(padL, dy);
        ctx.lineTo(padL + chartW, dy);
        ctx.stroke();
        ctx.setLineDash([]);
        const lbl = `↕ 松手改价: ${isBuy ? '买' : '卖'}${remLbl} ¥${draggingOrder.order.price.toFixed(2)} → ¥${draggingOrder.price.toFixed(2)}`;
        ctx.font = 'bold 10.5px -apple-system, Consolas, sans-serif';
        const tw = ctx.measureText(lbl).width + 12;
        const bx = padL + chartW - tw - 4;
        const by = Math.max(padT + 2, dy - 16);
        ctx.fillStyle = '#d97706';
        ctx.beginPath();
        ctx.roundRect(bx, by, tw, 15, 3);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'left';
        ctx.fillText(lbl, bx + 6, by + 11);
        drawRightPricePill(ctx, padL + chartW, dy, draggingOrder.price.toFixed(2), '#d97706');
      }
    }
  }, [
    tab,
    prevClose,
    simTimeStr,
    showMA,
    showBOLL,
    showMainForceLines,
    showChipOverlay,
    chipProfile,
    chipAsOfDate,
    benchmarkOverlay,
    peerKlineOverlay,
    mainForceLevels,
    effSubInd,
    positionCost,
    openOrders,
    algoTasks,
    draggingOrder,
    draggingAlgo,
    drawings,
    pendingTrend,
    rulerRange,
    intraday,
    intraday5d,
    klines,
    fills,
    focusedFill,
    symbol,
    cursor,
    size,
    startIdx,
    resolvedEnd,
    yScale,
    yShiftRatio,
    mainH,
    mainBottom,
    volTop,
    volH,
  ]);

  const defaultCount = Math.min(95, Math.max(12, totalBars));
  const isViewModified =
    endIdx >= 0 ||
    Math.abs(yScale - 1.0) > 0.04 ||
    Math.abs(yShiftRatio) > 0.02 ||
    (tab !== 'intraday' && tab !== '5d' && totalBars > 12 && Math.abs(effCount - defaultCount) > 6);

  // Compute live K-Line Range Ruler summary card stats
  const rulerStats = (() => {
    if (tab === 'intraday' || tab === '5d' || !rulerRange || klines.length === 0) return null;
    const idxA = klines.findIndex((b) => b.time === rulerRange.startTime);
    if (idxA < 0) return null;
    let idxB = -1;
    if (rulerRange.endTime !== null) {
      idxB = klines.findIndex((b) => b.time === rulerRange.endTime);
    } else if (cursor && sliceLen > 0) {
      const cw = Math.max(100, size.w - padL - padR);
      if (cursor.x >= padL && cursor.x <= padL + cw) {
        const hoverLocal = Math.max(0, Math.min(sliceLen - 1, Math.floor(((cursor.x - padL) / cw) * sliceLen)));
        idxB = Math.min(klines.length - 1, startIdx + hoverLocal);
      }
    }
    if (idxB < 0) return null;
    const loI = Math.min(idxA, idxB);
    const hiI = Math.max(idxA, idxB);
    const seg = klines.slice(loI, hiI + 1);
    if (seg.length === 0) return null;
    const basePx = loI > 0 ? klines[loI - 1].close : seg[0].open;
    const endClose = seg[seg.length - 1].close;
    const chg = endClose - basePx;
    const chgPct = basePx > 0 ? (chg / basePx) * 100 : 0;
    let maxH = -Infinity;
    let minL = Infinity;
    let totLots = 0;
    let totTurn = 0;
    let upBars = 0;
    for (const b of seg) {
      if (b.high > maxH) maxH = b.high;
      if (b.low < minL) minL = b.low;
      totLots += b.volume_lots;
      const barTurn = b.turnover && b.turnover > 0 ? b.turnover : b.volume_lots * 100 * ((b.high + b.low + 2 * b.close) / 4);
      totTurn += barTurn;
      if (b.close >= b.open) upBars += 1;
    }
    const ampPct = basePx > 0 ? ((maxH - minL) / basePx) * 100 : 0;
    const vwap = totLots > 0 ? totTurn / (totLots * 100) : endClose;
    return {
      startTime: seg[0].time,
      endTime: seg[seg.length - 1].time,
      bars: seg.length,
      upBars,
      downBars: seg.length - upBars,
      basePx,
      endClose,
      chg,
      chgPct,
      maxH,
      minL,
      ampPct,
      totLots,
      totTurn,
      vwap,
      locked: rulerRange.endTime !== null,
    };
  })();

  return (
    <div ref={wrapRef} className="chart-stage">
      <canvas
        ref={canvasRef}
        className="chart-canvas"
        style={{ cursor: cursorStyle }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={() => stopDrag(true)}
        onMouseLeave={handleMouseLeave}
        onDoubleClick={handleDoubleClick}
        onContextMenu={handleContextMenu}
      />

      {/* Right-Click Chart Price Context Menu (同花顺右键画线/预警/快捷填单) */}
      {ctxMenu && (() => {
        const refPx = lastPrice && lastPrice > 0 ? lastPrice : prevClose;
        const isAbove = ctxMenu.price >= refPx;
        const metric: 'PRICE_GTE' | 'PRICE_LTE' = isAbove ? 'PRICE_GTE' : 'PRICE_LTE';
        const orderPx = Math.max(limitDown || 0.01, Math.min(limitUp || ctxMenu.price, ctxMenu.price));
        const clampedOrder = Math.abs(orderPx - ctxMenu.price) >= 0.01;
        return (
          <div
            style={{
              position: 'absolute',
              left: ctxMenu.x,
              top: ctxMenu.y,
              zIndex: 30,
              minWidth: 214,
              background: '#ffffff',
              border: '1px solid #dcdfe6',
              borderRadius: 6,
              boxShadow: '0 8px 22px rgba(15, 23, 42, 0.16)',
              padding: '4px 0',
              fontSize: 12,
              color: '#1d2129',
            }}
            onMouseDown={(ev) => ev.stopPropagation()}
          >
            <div
              className="mono"
              style={{
                padding: '4px 10px 5px',
                fontSize: 11,
                fontWeight: 700,
                color: '#555',
                borderBottom: '1px solid #f0f0f0',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span>光标价位 ¥{ctxMenu.price.toFixed(2)}</span>
              <button
                onClick={() => setCtxMenu(null)}
                style={{ border: 'none', background: 'transparent', color: '#999', cursor: 'pointer', fontSize: 12, padding: 0 }}
              >
                ×
              </button>
            </div>
            {onQuickAlert && (
              <button
                onClick={() => {
                  onQuickAlert(ctxMenu.price, metric);
                  setCtxMenu(null);
                }}
                style={{
                  display: 'block',
                  width: '100%',
                  textAlign: 'left',
                  padding: '6px 10px',
                  border: 'none',
                  background: 'transparent',
                  cursor: 'pointer',
                  fontSize: 12,
                  color: '#d46b08',
                  fontWeight: 600,
                }}
              >
                🔔 设{isAbove ? '上穿 ≥' : '下破 ≤'} ¥{ctxMenu.price.toFixed(2)} 预警
              </button>
            )}
            {onQuickConditional && (
              <button
                onClick={() => {
                  onQuickConditional(ctxMenu.price, 'SELL', isAbove ? 'GTE' : 'LTE');
                  setCtxMenu(null);
                }}
                style={{
                  display: 'block',
                  width: '100%',
                  textAlign: 'left',
                  padding: '6px 10px',
                  border: 'none',
                  background: 'transparent',
                  cursor: 'pointer',
                  fontSize: 12,
                  color: isAbove ? '#cf1322' : '#008758',
                  fontWeight: 700,
                }}
              >
                {isAbove
                  ? `🎯 在此价设止盈卖单 (≥ ¥${ctxMenu.price.toFixed(2)})`
                  : `🛡️ 在此价设止损卖单 (≤ ¥${ctxMenu.price.toFixed(2)})`}
              </button>
            )}
            {onQuickOrderPrice && (
              <>
                <button
                  onClick={() => {
                    onQuickOrderPrice(orderPx, 'BUY');
                    setCtxMenu(null);
                  }}
                  style={{
                    display: 'block',
                    width: '100%',
                    textAlign: 'left',
                    padding: '6px 10px',
                    border: 'none',
                    background: 'transparent',
                    cursor: 'pointer',
                    fontSize: 12,
                    color: '#e11d48',
                  }}
                >
                  ⚡ 以 ¥{orderPx.toFixed(2)} 填入限价买入{clampedOrder ? ' (今日限价)' : ''}
                </button>
                <button
                  onClick={() => {
                    onQuickOrderPrice(orderPx, 'SELL');
                    setCtxMenu(null);
                  }}
                  style={{
                    display: 'block',
                    width: '100%',
                    textAlign: 'left',
                    padding: '6px 10px',
                    border: 'none',
                    background: 'transparent',
                    cursor: 'pointer',
                    fontSize: 12,
                    color: '#059669',
                  }}
                >
                  ⚡ 以 ¥{orderPx.toFixed(2)} 填入限价卖出{clampedOrder ? ' (今日限价)' : ''}
                </button>
              </>
            )}
            <button
              onClick={() => {
                const next: ChartDrawing[] = [...drawings, { id: `hl_${Date.now()}`, kind: 'hline', price: ctxMenu.price }];
                setDrawings(next);
                saveDrawings(symbol, next);
                setCtxMenu(null);
              }}
              style={{
                display: 'block',
                width: '100%',
                textAlign: 'left',
                padding: '6px 10px',
                border: 'none',
                borderTop: '1px solid #f5f5f5',
                background: 'transparent',
                cursor: 'pointer',
                fontSize: 12,
                color: '#1d4ed8',
              }}
            >
              📏 在 ¥{ctxMenu.price.toFixed(2)} 放置水平线
            </button>
            {drawings.length > 0 && (
              <button
                onClick={() => {
                  const next = drawings.slice(0, -1);
                  setDrawings(next);
                  saveDrawings(symbol, next);
                  setCtxMenu(null);
                }}
                style={{
                  display: 'block',
                  width: '100%',
                  textAlign: 'left',
                  padding: '6px 10px',
                  border: 'none',
                  background: 'transparent',
                  cursor: 'pointer',
                  fontSize: 12,
                  color: '#64748b',
                }}
              >
                ↩ 撤销最近一条画线 (共{drawings.length}条 · Ctrl+Z)
              </button>
            )}
            {tab !== 'intraday' && tab !== '5d' && ctxMenu.barDate && onInspectChipAsOf && (
              <button
                onClick={() => {
                  onInspectChipAsOf(ctxMenu.barDate!);
                  setCtxMenu(null);
                }}
                style={{
                  display: 'block',
                  width: '100%',
                  textAlign: 'left',
                  padding: '6px 10px',
                  border: 'none',
                  borderTop: '1px solid #f5f5f5',
                  background: 'transparent',
                  cursor: 'pointer',
                  fontSize: 12,
                  color: '#ad6800',
                  fontWeight: 600,
                }}
              >
                📊 查看 {ctxMenu.barDate} 当日筹码峰 (CYQ)
              </button>
            )}
          </div>
        );
      })()}

      {/* Drawing Mode Guide Banner */}
      {drawTool !== 'cursor' && (
        <div className="draw-hint-pill">
          {drawTool === 'hline'
            ? '📏 水平画线模式：在主图点击放置支撑/压力位（Esc 退出）'
            : drawTool === 'ruler'
              ? tab === 'intraday' || tab === '5d'
                ? '📐 区间测距尺仅支持 K 线周期（请先切换日K / 分钟K）'
                : rulerRange && rulerRange.endTime === null
                  ? '📐 区间测距：请点击终点 K 线锁定区间统计（Esc 取消）'
                  : '📐 区间测距模式：在 K 线图依次点击起点与终点测算涨跌幅、振幅与均价（Esc 退出）'
            : drawTool === 'fib'
              ? pendingTrend && pendingTrend.kind === 'fib'
                ? '📐 黄金分割：请点击波段终点锁定 23.6% / 38.2% / 50% / 61.8% / 78.6% 回撤带（Esc 取消）'
                : '📐 黄金分割模式：依次点击波段起点与终点绘制黄金分割回撤支撑/压力位（Esc 退出）'
              : pendingTrend
                ? '📐 趋势线：请点击第二个端点完成画线（Esc 取消）'
                : '📐 趋势线模式：在主图点击起点与终点连线（Esc 退出）'}
        </div>
      )}

      {/* Interactive K-Line Range Ruler Statistics Card (同花顺区间统计浮窗) */}
      {rulerStats && (
        <div
          className="mono"
          style={{
            position: 'absolute',
            left: 16,
            top: 32,
            zIndex: 12,
            background: 'rgba(255, 255, 255, 0.96)',
            border: `1px solid ${rulerStats.chg >= 0 ? '#ffa39e' : '#87e8de'}`,
            borderRadius: 6,
            padding: '7px 10px',
            boxShadow: '0 4px 14px rgba(15, 23, 42, 0.12)',
            fontSize: 11,
            lineHeight: 1.55,
            minWidth: 224,
            color: '#222',
            pointerEvents: 'auto',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4, borderBottom: '1px solid #f0f0f0', paddingBottom: 3 }}>
            <span style={{ fontWeight: 700, color: '#1d2129', fontFamily: '-apple-system, "Microsoft YaHei", sans-serif' }}>
              📏 区间统计 · {rulerStats.bars} 根K线{rulerStats.locked ? '' : ' (预览)'}
            </span>
            <button
              onClick={() => setRulerRange(null)}
              style={{ border: 'none', background: 'transparent', color: '#888', cursor: 'pointer', fontSize: 12, padding: '0 2px', lineHeight: 1 }}
              title="清除区间测距 (Esc)"
            >
              ×
            </button>
          </div>
          <div style={{ fontSize: 10.5, color: '#666', marginBottom: 3 }}>
            {rulerStats.startTime.slice(0, 16)} → {rulerStats.endTime.slice(0, 16)}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '2px 10px' }}>
            <span>
              区间涨跌:{' '}
              <b style={{ color: rulerStats.chg >= 0 ? '#ff391a' : '#009c67' }}>
                {rulerStats.chg >= 0 ? '+' : ''}
                {rulerStats.chgPct.toFixed(2)}%
              </b>
            </span>
            <span>
              涨跌额:{' '}
              <b style={{ color: rulerStats.chg >= 0 ? '#ff391a' : '#009c67' }}>
                {rulerStats.chg >= 0 ? '+' : ''}
                {rulerStats.chg.toFixed(2)}
              </b>
            </span>
            <span>
              最高 / 最低:{' '}
              <b>
                {rulerStats.maxH.toFixed(2)}/{rulerStats.minL.toFixed(2)}
              </b>
            </span>
            <span>
              区间振幅: <b style={{ color: '#fa541c' }}>{rulerStats.ampPct.toFixed(2)}%</b>
            </span>
            <span>
              区间均价: <b style={{ color: '#2b5aed' }}>¥{rulerStats.vwap.toFixed(2)}</b>
            </span>
            <span>
              阳/阴线:{' '}
              <b>
                <span style={{ color: '#ff391a' }}>{rulerStats.upBars}</span>/
                <span style={{ color: '#009c67' }}>{rulerStats.downBars}</span>
              </b>
            </span>
            <span>
              累计成交量: <b>{fmtVolShort(rulerStats.totLots)}手</b>
            </span>
            <span>
              累计成交额:{' '}
              <b>
                {rulerStats.totTurn >= 1e8
                  ? `${(rulerStats.totTurn / 1e8).toFixed(2)}亿`
                  : `${(rulerStats.totTurn / 1e4).toFixed(0)}万`}
              </b>
            </span>
          </div>
        </div>
      )}

      {/* Sleek Sub-Pane Indicator Switcher right above sub-chart (K-line tabs only) */}
      {tab !== 'intraday' && tab !== '5d' && onChangeSubIndicator && (
        <div className="sub-ind-switcher" style={{ top: mainBottom + 4, right: padR + 8 }}>
          {(['VOL', 'MACD', 'KDJ', 'RSI'] as SubIndicator[]).map((ind) => (
            <button
              key={ind}
              className={`sub-ind-btn ${effSubInd === ind ? 'active' : ''}`}
              onClick={() => onChangeSubIndicator(ind)}
            >
              {ind}
            </button>
          ))}
        </div>
      )}

      {isViewModified && (
        <button
          onClick={handleDoubleClick}
          style={{
            position: 'absolute',
            right: 76,
            bottom: 30,
            padding: '2px 8px',
            borderRadius: 4,
            border: '1px solid #dcdfe6',
            background: 'rgba(255,255,255,0.92)',
            color: '#444',
            fontSize: 11,
            cursor: 'pointer',
            boxShadow: '0 2px 6px rgba(0,0,0,0.08)',
          }}
          title="恢复默认缩放并回到最新 K 线（也可双击图表）"
        >
          回到最新 / 重置缩放
        </button>
      )}
    </div>
  );
};

function drawRightPricePill(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  priceStr: string,
  bgColor: string,
) {
  const pillW = 60;
  const pillH = 19;
  const top = Math.max(2, y - pillH / 2);
  ctx.fillStyle = bgColor;
  ctx.beginPath();
  ctx.roundRect(x + 2, top, pillW, pillH, 3);
  ctx.fill();
  ctx.fillStyle = '#ffffff';
  ctx.font = 'bold 11px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText(priceStr, x + 2 + pillW / 2, top + 13);
}

function drawBottomTimePill(ctx: CanvasRenderingContext2D, cx: number, yTop: number, label: string, maxX: number) {
  ctx.font = 'bold 11px -apple-system, Consolas, sans-serif';
  const tw = ctx.measureText(label).width;
  const pillW = tw + 14;
  const pillH = 19;
  const left = Math.max(6, Math.min(maxX - pillW, cx - pillW / 2));
  ctx.fillStyle = '#262626';
  ctx.beginPath();
  ctx.roundRect(left, yTop + 2, pillW, pillH, 3);
  ctx.fill();
  ctx.fillStyle = '#ffffff';
  ctx.textAlign = 'center';
  ctx.fillText(label, left + pillW / 2, yTop + 15);
}

function drawPositionOrdersAndUserLines(
  ctx: CanvasRenderingContext2D,
  opts: {
    padL: number;
    padT: number;
    chartW: number;
    mainBottom: number;
    yOf: (price: number) => number;
    xOfTime: (t: string) => number | null;
    positionCost: number | null;
    openOrders: OrderRecord[];
    drawings: ChartDrawing[];
    pendingTrend: PendingAnchor | null;
    cursor: { x: number; y: number } | null;
  },
) {
  const { padL, padT, chartW, mainBottom, yOf, xOfTime, positionCost, openOrders, drawings, pendingTrend, cursor } = opts;

  const drawTaggedHLine = (price: number, color: string, label: string, dash: number[], labelRight = false) => {
    const y = Math.round(yOf(price)) + 0.5;
    if (y < padT - 2 || y > mainBottom + 2) return;
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.1;
    ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(padL + chartW, y);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
    const tw = ctx.measureText(label).width + 10;
    const bx = labelRight ? padL + chartW - tw - 4 : padL + 4;
    const by = Math.max(padT + 2, y - 15);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(bx, by, tw, 14, 3);
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.textAlign = 'left';
    ctx.fillText(label, bx + 5, by + 10.5);
  };

  // 1. Held Position Average Cost Line
  if (positionCost && positionCost > 0) {
    drawTaggedHLine(positionCost, '#2563eb', `持仓成本 ¥${positionCost.toFixed(2)}`, [5, 4], false);
  }

  // 2. Active Resting Orders (up to 6 visible lines)
  openOrders.slice(0, 6).forEach((o) => {
    const isBuy = o.side === 'BUY';
    const col = isBuy ? '#ff2436' : '#009c67';
    const isStarOrd = o.symbol.startsWith('sh688') || o.symbol.startsWith('sh689');
    const remLbl =
      isStarOrd || o.remaining_quantity % 100 !== 0
        ? `${o.remaining_quantity}股`
        : `${Math.max(1, Math.floor(o.remaining_quantity / 100))}手`;
    drawTaggedHLine(o.price, col, `↕ ${isBuy ? '买挂' : '卖挂'} ¥${o.price.toFixed(2)} · ${remLbl}`, [2, 3], true);
  });

  // Helper: render 2-point Fibonacci Retracement (黄金分割回撤带) with golden-pocket shading & right-edge tags
  const drawFibRetracement = (x1: number, p1: number, x2: number, p2: number, preview = false) => {
    const xLeft = Math.max(padL, Math.min(x1, x2));
    const xRight = padL + chartW;
    const y1 = yOf(p1);
    const y2 = yOf(p2);
    const alphaMult = preview ? 0.72 : 1.0;

    // 1. Soft translucent band fills (Golden Pocket 38.2%..61.8% highlighted in warm amber)
    const y0 = yOf(p2);
    const y382 = yOf(p2 - (p2 - p1) * 0.382);
    const y618 = yOf(p2 - (p2 - p1) * 0.618);
    const y100 = yOf(p1);
    const fillZone = (ya: number, yb: number, fillStyle: string) => {
      const top = Math.max(padT, Math.min(ya, yb));
      const bot = Math.min(mainBottom, Math.max(ya, yb));
      if (bot > top + 1) {
        ctx.fillStyle = fillStyle;
        ctx.fillRect(xLeft, top, Math.max(4, xRight - xLeft), bot - top);
      }
    };
    fillZone(y0, y382, `rgba(14, 165, 233, ${(0.038 * alphaMult).toFixed(3)})`);
    fillZone(y382, y618, `rgba(245, 158, 11, ${(0.085 * alphaMult).toFixed(3)})`);
    fillZone(y618, y100, `rgba(124, 58, 237, ${(0.038 * alphaMult).toFixed(3)})`);

    // 2. Diagonal wave anchor line
    ctx.save();
    ctx.strokeStyle = preview ? 'rgba(217, 119, 6, 0.7)' : 'rgba(217, 119, 6, 0.85)';
    ctx.lineWidth = 1.25;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    ctx.setLineDash([]);

    // 3. Horizontal Fibonacci ratio lines & crisp right-aligned price labels
    for (const lv of FIB_LEVELS) {
      const lvPrice = p2 - (p2 - p1) * lv.r;
      const ly = Math.round(yOf(lvPrice)) + 0.5;
      if (ly < padT - 1 || ly > mainBottom + 1) continue;
      ctx.strokeStyle = lv.color;
      ctx.globalAlpha = preview ? 0.68 : lv.bold ? 0.88 : 0.62;
      ctx.lineWidth = lv.bold ? 1.2 : 0.95;
      ctx.setLineDash(lv.r === 0 || lv.r === 1 ? [] : [5, 3]);
      ctx.beginPath();
      ctx.moveTo(xLeft, ly);
      ctx.lineTo(xRight, ly);
      ctx.stroke();
      ctx.setLineDash([]);

      const tag = `${lv.label} ¥${lvPrice.toFixed(2)}`;
      ctx.font = `${lv.bold ? 'bold ' : ''}9.5px -apple-system, Consolas, sans-serif`;
      const tw = ctx.measureText(tag).width + 8;
      const bx = xRight - tw - 4;
      const by = Math.max(padT + 1, Math.min(mainBottom - 13, ly - 12));
      ctx.globalAlpha = preview ? 0.82 : 0.92;
      ctx.fillStyle = lv.color;
      ctx.beginPath();
      ctx.roundRect(bx, by, tw, 12.5, 2.5);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.textAlign = 'left';
      ctx.fillText(tag, bx + 4, by + 9.2);
    }

    // 4. Anchor dots
    ctx.globalAlpha = alphaMult;
    for (const [px, py] of [[x1, y1], [x2, y2]]) {
      if (py >= padT - 4 && py <= mainBottom + 4) {
        ctx.fillStyle = '#d97706';
        ctx.beginPath();
        ctx.arc(px, py, 3.2, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1;
        ctx.stroke();
      }
    }
    ctx.restore();
  };

  // 3. User-Drawn Horizontal Lines, Trendlines & Fibonacci Retracements
  for (const d of drawings) {
    if (d.kind === 'hline') {
      drawTaggedHLine(d.price, '#7c3aed', `画线 ¥${d.price.toFixed(2)}`, [6, 3], true);
    } else if (d.kind === 'fib') {
      const x1 = xOfTime(d.t1);
      const x2 = xOfTime(d.t2);
      if (x1 === null || x2 === null) continue;
      drawFibRetracement(x1, d.p1, x2, d.p2, false);
    } else {
      const x1 = xOfTime(d.t1);
      const x2 = xOfTime(d.t2);
      if (x1 === null || x2 === null) continue;
      const y1 = yOf(d.p1);
      const y2 = yOf(d.p2);
      ctx.strokeStyle = '#7c3aed';
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      for (const [px, py] of [[x1, y1], [x2, y2]]) {
        ctx.fillStyle = '#7c3aed';
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  // Live rubber-band preview for pending trendline or Fibonacci retracement
  if (pendingTrend && cursor && cursor.x >= padL && cursor.x <= padL + chartW && cursor.y >= padT && cursor.y <= mainBottom) {
    const x1 = xOfTime(pendingTrend.t1);
    if (x1 !== null) {
      if (pendingTrend.kind === 'fib') {
        const y0 = yOf(0);
        const yOne = yOf(1);
        const slope = yOne - y0;
        const pCursor = Math.abs(slope) > 1e-9 ? Math.round(((cursor.y - y0) / slope) * 100) / 100 : pendingTrend.p1;
        drawFibRetracement(x1, pendingTrend.p1, cursor.x, pCursor, true);
      } else {
        const y1 = yOf(pendingTrend.p1);
        ctx.strokeStyle = 'rgba(124, 58, 237, 0.75)';
        ctx.lineWidth = 1.3;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(cursor.x, cursor.y);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }
  }
}

function drawIntraday(
  ctx: CanvasRenderingContext2D,
  p: {
    W: number;
    H: number;
    padL: number;
    padT: number;
    chartW: number;
    mainH: number;
    mainBottom: number;
    volTop: number;
    volH: number;
    volBottom: number;
    prevClose: number;
    intraday: IntradayPoint[];
    cursor: { x: number; y: number } | null;
    yScale: number;
    yShiftRatio: number;
    symFills: FillRecord[];
    simTimeStr?: string;
    positionCost: number | null;
    openOrders: OrderRecord[];
    drawings: ChartDrawing[];
    pendingTrend: PendingAnchor | null;
    benchmarkOverlay?: {
      symbol: string;
      name: string;
      prevClose: number;
      points: IntradayPoint[];
    } | null;
  },
) {
  const {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    volTop,
    volH,
    volBottom,
    prevClose,
    intraday,
    cursor,
    yScale,
    yShiftRatio,
    simTimeStr,
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
    benchmarkOverlay,
  } = p;

  if (!intraday.length || prevClose <= 0) {
    ctx.fillStyle = '#999999';
    ctx.font = '12px sans-serif';
    ctx.fillText('正在加载分时数据...', padL + 12, padT + 28);
    return null;
  }

  let hiP = -Infinity;
  let loP = Infinity;
  let hiIdx = 0;
  let loIdx = 0;
  let maxVol = 1;
  intraday.forEach((pt, idx) => {
    if (pt.price > hiP) {
      hiP = pt.price;
      hiIdx = idx;
    }
    if (pt.price < loP) {
      loP = pt.price;
      loIdx = idx;
    }
    maxVol = Math.max(maxVol, pt.volume_lots);
  });

  // Map benchmark index intraday % onto stock prevClose scale if 叠大盘 is enabled!
  // Keep hiP/loP strictly for the stock's own intraday high/low callouts, and expand axisHi/axisLo
  // only over the synchronized window (0..intraday.length) so early-morning stock curves never squish!
  let axisHi = hiP;
  let axisLo = loP;
  const benchPts = benchmarkOverlay && benchmarkOverlay.prevClose > 0 ? benchmarkOverlay.points : [];
  const benchMapped: number[] = [];
  if (benchPts.length > 0 && benchmarkOverlay && benchmarkOverlay.prevClose > 0) {
    const bPc = benchmarkOverlay.prevClose;
    for (let i = 0; i < benchPts.length; i++) {
      const mp = prevClose * (benchPts[i].price / bPc);
      benchMapped.push(mp);
      if (i < Math.max(intraday.length, 2)) {
        if (mp > axisHi) axisHi = mp;
        if (mp < axisLo) axisLo = mp;
      }
    }
  }

  const baseMid = (Math.max(axisHi, prevClose) + Math.min(axisLo, prevClose)) / 2;
  const baseHalf = Math.max(prevClose * 0.005, (Math.max(axisHi, prevClose) - Math.min(axisLo, prevClose)) * 0.58);
  const scaledHalf = baseHalf / yScale;
  const center = baseMid + yShiftRatio * scaledHalf * 2;
  const yMax = center + scaledHalf;
  const yMin = center - scaledHalf;
  const ySpan = Math.max(0.01, yMax - yMin);

  const totalSlots = Math.max(intraday.length, 240);
  const xOf = (i: number) => padL + (i / Math.max(1, totalSlots - 1)) * chartW;
  const yOf = (price: number) => padT + ((yMax - price) / ySpan) * mainH;
  const priceOfY = (y: number) => yMax - ((y - padT) / mainH) * ySpan;

  const lastPt = intraday[intraday.length - 1];
  const isUp = lastPt.price >= prevClose;
  const lineColor = isUp ? '#ff391a' : '#009c67';

  // Top-left header strip when `叠大盘` is enabled (y = padT - 7, zero overlap with curves!)
  if (benchmarkOverlay && benchPts.length > 0 && benchmarkOverlay.prevClose > 0) {
    const matchIdx = Math.min(benchPts.length - 1, Math.max(0, intraday.length - 1));
    const benchNowPct = ((benchPts[matchIdx].price - benchmarkOverlay.prevClose) / benchmarkOverlay.prevClose) * 100;
    const stockNowPct = ((lastPt.price - prevClose) / prevClose) * 100;
    const alphaPct = stockNowPct - benchNowPct;
    ctx.font = '11px -apple-system, Consolas, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillStyle = '#722ed1';
    ctx.fillText(
      `─ 叠大盘: ${benchmarkOverlay.name} ${benchNowPct >= 0 ? '+' : ''}${benchNowPct.toFixed(2)}%`,
      padL + 4,
      padT - 7,
    );
    ctx.fillStyle = alphaPct >= 0 ? '#ff2436' : '#009c67';
    ctx.fillText(
      `相对强弱: ${alphaPct >= 0 ? '强于大盘 +' : '弱于大盘 '}${alphaPct.toFixed(2)}%`,
      padL + 178,
      padT - 7,
    );
  }

  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, padT, chartW, mainH);
  ctx.clip();

  // Prev close reference dashed line
  const prevY = Math.round(yOf(prevClose)) + 0.5;
  ctx.strokeStyle = '#d4d8e0';
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, prevY);
  ctx.lineTo(padL + chartW, prevY);
  ctx.stroke();
  ctx.setLineDash([]);

  // Soft gradient fill under price curve
  const grad = ctx.createLinearGradient(0, padT, 0, mainBottom);
  grad.addColorStop(0, isUp ? 'rgba(255, 57, 26, 0.14)' : 'rgba(0, 156, 103, 0.14)');
  grad.addColorStop(1, isUp ? 'rgba(255, 57, 26, 0.01)' : 'rgba(0, 156, 103, 0.01)');

  ctx.beginPath();
  intraday.forEach((pt, i) => {
    const x = xOf(i);
    const y = yOf(pt.price);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  const lastX = xOf(intraday.length - 1);
  ctx.lineTo(lastX, mainBottom);
  ctx.lineTo(xOf(0), mainBottom);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // Price line
  ctx.beginPath();
  intraday.forEach((pt, i) => {
    const x = xOf(i);
    const y = yOf(pt.price);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = lineColor;
  ctx.lineWidth = 1.45;
  ctx.stroke();

  // VWAP yellow average line
  ctx.beginPath();
  intraday.forEach((pt, i) => {
    const x = xOf(i);
    const y = yOf(pt.avg_price);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = '#f5a623';
  ctx.lineWidth = 1.15;
  ctx.stroke();

  // Optional 同花顺 叠大盘 Benchmark Index Curve (solid purple up to current SIM minute + soft dashed reference ahead)
  if (benchMapped.length > 1) {
    const syncLen = Math.min(benchMapped.length, Math.max(1, intraday.length));
    if (syncLen > 1) {
      ctx.beginPath();
      for (let i = 0; i < syncLen; i++) {
        const x = xOf(i);
        const y = yOf(benchMapped[i]);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = '#722ed1';
      ctx.lineWidth = 1.3;
      ctx.stroke();
    }
    if (benchMapped.length > syncLen) {
      ctx.beginPath();
      for (let i = Math.max(0, syncLen - 1); i < benchMapped.length; i++) {
        const x = xOf(i);
        const y = yOf(benchMapped[i]);
        if (i === Math.max(0, syncLen - 1)) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = 'rgba(114, 46, 209, 0.32)';
      ctx.lineWidth = 1.1;
      ctx.setLineDash([4, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  // Position Cost Line, Open Orders & User Drawings
  const timeIndex = new Map<string, number>();
  intraday.forEach((pt, i) => timeIndex.set(pt.time_str, i));
  drawPositionOrdersAndUserLines(ctx, {
    padL,
    padT,
    chartW,
    mainBottom,
    yOf,
    xOfTime: (t) => {
      const idx = timeIndex.get(t);
      return idx !== undefined ? xOf(idx) : null;
    },
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
    cursor,
  });

  // Live price horizontal dashed line
  const lastY = yOf(lastPt.price);
  ctx.strokeStyle = isUp ? 'rgba(255, 57, 26, 0.45)' : 'rgba(0, 156, 103, 0.45)';
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, Math.round(lastY) + 0.5);
  ctx.lineTo(padL + chartW, Math.round(lastY) + 0.5);
  ctx.stroke();
  ctx.setLineDash([]);

  // Low & High callout pointers
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#444444';
  ctx.strokeStyle = '#999999';
  ctx.lineWidth = 0.8;
  const loX = xOf(loIdx);
  const loY = yOf(loP);
  const loOnRight = loX > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(loX, loY);
  ctx.lineTo(loOnRight ? loX - 12 : loX + 12, loY);
  ctx.stroke();
  ctx.textAlign = loOnRight ? 'right' : 'left';
  ctx.fillText(loP.toFixed(2), loOnRight ? loX - 14 : loX + 14, loY + 3);

  const hiX = xOf(hiIdx);
  const hiY = yOf(hiP);
  const hiOnRight = hiX > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(hiX, hiY);
  ctx.lineTo(hiOnRight ? hiX - 12 : hiX + 12, hiY);
  ctx.stroke();
  ctx.textAlign = hiOnRight ? 'right' : 'left';
  ctx.fillText(hiP.toFixed(2), hiOnRight ? hiX - 14 : hiX + 14, hiY + 3);

  // User B/S execution dots
  p.symFills.slice(0, 8).forEach((f, idx) => {
    const fx = Math.max(padL + 10, lastX - idx * 8);
    const fy = Math.max(padT + 8, Math.min(mainBottom - 8, yOf(f.price)));
    ctx.fillStyle = f.side === 'BUY' ? '#ff2436' : '#009c67';
    ctx.beginPath();
    ctx.arc(fx, fy, 5.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 8.5px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(f.side === 'BUY' ? 'B' : 'S', fx, fy + 3);
  });

  ctx.restore();

  // Right Y-axis ticks + live price pill
  const showLastPill = lastY >= padT - 4 && lastY <= mainBottom + 4;
  const showCursorYPill = !!cursor && cursor.x >= padL && cursor.x <= padL + chartW && cursor.y >= padT && cursor.y <= mainBottom;
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#666666';
  ctx.textAlign = 'left';
  for (let i = 0; i <= 5; i++) {
    const val = yMax - (ySpan * i) / 5;
    const y = padT + (mainH * i) / 5;
    if (showLastPill && Math.abs(y - lastY) < 15) continue;
    if (showCursorYPill && cursor && Math.abs(y - cursor.y) < 15) continue;
    ctx.fillText(val.toFixed(2), padL + chartW + 6, y + 4);
  }
  if (showLastPill) {
    drawRightPricePill(ctx, padL + chartW, lastY, lastPt.price.toFixed(2), lineColor);
  }

  // Volume bars
  const barW = Math.max(1.5, chartW / totalSlots - 0.8);
  intraday.forEach((pt, i) => {
    const x = xOf(i);
    const prevP = i > 0 ? intraday[i - 1].price : prevClose;
    const h = Math.max(1, (pt.volume_lots / maxVol) * (volH - 4));
    ctx.fillStyle = pt.price >= prevP ? '#ff391a' : '#009c67';
    ctx.fillRect(x - barW / 2, volBottom - h, barW, h);
  });

  ctx.fillStyle = '#888888';
  ctx.font = '10px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(fmtVolShort(maxVol), padL + chartW + 6, volTop + 9);
  ctx.fillText('0', padL + chartW + 6, volBottom);

  let hoverIdx: number | null = null;
  if (cursor && cursor.x >= padL && cursor.x <= padL + chartW) {
    hoverIdx = Math.max(0, Math.min(intraday.length - 1, Math.round(((cursor.x - padL) / chartW) * (totalSlots - 1))));
  }
  const activePt = hoverIdx !== null ? intraday[hoverIdx] : lastPt;

  ctx.textAlign = 'left';
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#666666';
  ctx.fillText('VOL', padL + 4, volTop - 4);
  ctx.fillStyle = '#3366ff';
  ctx.fillText(`volume:${fmtVolShort(activePt.volume_lots)}`, padL + 32, volTop - 4);

  ctx.fillStyle = '#888888';
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(intraday[0]?.time_str || '09:30', padL, volBottom + 15);
  ctx.textAlign = 'center';
  ctx.fillText('11:30 / 13:00', padL + chartW / 2, volBottom + 15);
  ctx.textAlign = 'right';
  if (simTimeStr) {
    ctx.fillStyle = '#555555';
    ctx.fillText(`${simTimeStr} UTC+8`, p.W - 6, volBottom + 15);
  } else {
    ctx.fillText('15:00', padL + chartW, volBottom + 15);
  }

  // Crosshair
  if (cursor && hoverIdx !== null && intraday[hoverIdx]) {
    const pt = intraday[hoverIdx];
    const cx = Math.round(xOf(hoverIdx)) + 0.5;
    const cy = Math.round(Math.max(padT, Math.min(mainBottom, cursor.y))) + 0.5;
    ctx.strokeStyle = 'rgba(102, 112, 133, 0.55)';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, volBottom);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      ctx.moveTo(padL, cy);
      ctx.lineTo(padL + chartW, cy);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      drawRightPricePill(ctx, padL + chartW, cy, priceOfY(cy).toFixed(2), '#262626');
    }
    drawBottomTimePill(ctx, cx, volBottom, pt.time_str, padL + chartW);
  }

  return {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    yMax,
    ySpan,
    barTimes: intraday.map((pt) => pt.time_str),
  };
}

function drawFiveDayIntraday(
  ctx: CanvasRenderingContext2D,
  p: {
    W: number;
    H: number;
    padL: number;
    padT: number;
    chartW: number;
    mainH: number;
    mainBottom: number;
    volTop: number;
    volH: number;
    volBottom: number;
    fallbackPrevClose: number;
    intraday5d: Intraday5DResponse | null;
    cursor: { x: number; y: number } | null;
    yScale: number;
    yShiftRatio: number;
    simTimeStr?: string;
    positionCost: number | null;
    openOrders: OrderRecord[];
    drawings: ChartDrawing[];
    pendingTrend: PendingAnchor | null;
  },
) {
  const {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    volTop,
    volH,
    volBottom,
    fallbackPrevClose,
    intraday5d,
    cursor,
    yScale,
    yShiftRatio,
    simTimeStr,
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
  } = p;

  const pts = intraday5d?.points || [];
  const days = intraday5d?.days || [];
  const refPrev = intraday5d?.prev_close && intraday5d.prev_close > 0 ? intraday5d.prev_close : fallbackPrevClose;

  if (!pts.length || !days.length || refPrev <= 0) {
    ctx.fillStyle = '#999999';
    ctx.font = '12px sans-serif';
    ctx.fillText('正在加载五日分时数据...', padL + 12, padT + 28);
    return null;
  }

  const nDays = days.length;
  const colW = chartW / nDays;

  // Group points per day column and precompute exact canvas X coordinates
  const byDay: Array<Array<{ pt: Intraday5DResponse['points'][number]; x: number; globalIdx: number }>> = Array.from(
    { length: nDays },
    () => [],
  );
  pts.forEach((pt, idx) => {
    if (pt.day_index >= 0 && pt.day_index < nDays) {
      byDay[pt.day_index].push({ pt, x: 0, globalIdx: idx });
    }
  });

  const flatPts: Array<{ pt: Intraday5DResponse['points'][number]; x: number }> = [];
  for (let d = 0; d < nDays; d++) {
    const arr = byDay[d];
    const slots = d === nDays - 1 ? Math.max(48, arr.length) : Math.max(1, arr.length);
    const xStart = padL + d * colW;
    arr.forEach((item, i) => {
      const frac = slots <= 1 ? 0.5 : i / (slots - 1);
      item.x = xStart + 2 + frac * Math.max(4, colW - 4);
      flatPts.push({ pt: item.pt, x: item.x });
    });
  }

  let hiP = -Infinity;
  let loP = Infinity;
  let hiIdx = 0;
  let loIdx = 0;
  let maxVol = 1;
  flatPts.forEach((item, idx) => {
    if (item.pt.price > hiP) {
      hiP = item.pt.price;
      hiIdx = idx;
    }
    if (item.pt.price < loP) {
      loP = item.pt.price;
      loIdx = idx;
    }
    maxVol = Math.max(maxVol, item.pt.volume_lots);
  });

  const baseMid = (Math.max(hiP, refPrev) + Math.min(loP, refPrev)) / 2;
  const baseHalf = Math.max(refPrev * 0.008, (Math.max(hiP, refPrev) - Math.min(loP, refPrev)) * 0.58);
  const scaledHalf = baseHalf / yScale;
  const center = baseMid + yShiftRatio * scaledHalf * 2;
  const yMax = center + scaledHalf;
  const yMin = center - scaledHalf;
  const ySpan = Math.max(0.01, yMax - yMin);
  const yOf = (price: number) => padT + ((yMax - price) / ySpan) * mainH;
  const priceOfY = (y: number) => yMax - ((y - padT) / mainH) * ySpan;

  const lastItem = flatPts[flatPts.length - 1];
  const isUp = lastItem.pt.price >= refPrev;
  const lineColor = isUp ? '#ff391a' : '#009c67';

  // Top legend header strip (y = padT - 7, zero overlap with curves)
  const pct5 = refPrev > 0 ? ((lastItem.pt.price - refPrev) / refPrev) * 100 : 0;
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#555555';
  ctx.fillText(`五日分时 (${days[0].slice(5)} ~ ${days[nDays - 1].slice(5)})`, padL + 4, padT - 7);
  ctx.fillStyle = '#888888';
  ctx.fillText(`基准昨收: ¥${refPrev.toFixed(2)}`, padL + 156, padT - 7);
  ctx.fillStyle = lineColor;
  ctx.fillText(`5日涨跌: ${pct5 >= 0 ? '+' : ''}${pct5.toFixed(2)}%`, padL + 266, padT - 7);
  ctx.fillStyle = '#d48806';
  ctx.fillText(`当日均价: ¥${lastItem.pt.avg_price.toFixed(2)}`, padL + 372, padT - 7);

  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, padT, chartW, mainH);
  ctx.clip();

  // Vertical day-separator grid lines across main chart
  ctx.strokeStyle = '#dde2ea';
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);
  for (let d = 1; d < nDays; d++) {
    const dx = Math.round(padL + d * colW) + 0.5;
    ctx.beginPath();
    ctx.moveTo(dx, padT);
    ctx.lineTo(dx, mainBottom);
    ctx.stroke();
  }
  ctx.setLineDash([]);

  // 5D baseline prev_close reference dashed line (0.00%)
  const prevY = Math.round(yOf(refPrev)) + 0.5;
  ctx.strokeStyle = '#cfd5df';
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, prevY);
  ctx.lineTo(padL + chartW, prevY);
  ctx.stroke();
  ctx.setLineDash([]);

  // Soft gradient fill under 5-day price curve
  const grad = ctx.createLinearGradient(0, padT, 0, mainBottom);
  grad.addColorStop(0, isUp ? 'rgba(255, 57, 26, 0.13)' : 'rgba(0, 156, 103, 0.13)');
  grad.addColorStop(1, isUp ? 'rgba(255, 57, 26, 0.01)' : 'rgba(0, 156, 103, 0.01)');

  ctx.beginPath();
  flatPts.forEach((item, i) => {
    const y = yOf(item.pt.price);
    if (i === 0) ctx.moveTo(item.x, y);
    else ctx.lineTo(item.x, y);
  });
  ctx.lineTo(lastItem.x, mainBottom);
  ctx.lineTo(flatPts[0].x, mainBottom);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // Continuous 5-day price line
  ctx.beginPath();
  flatPts.forEach((item, i) => {
    const y = yOf(item.pt.price);
    if (i === 0) ctx.moveTo(item.x, y);
    else ctx.lineTo(item.x, y);
  });
  ctx.strokeStyle = lineColor;
  ctx.lineWidth = 1.4;
  ctx.stroke();

  // Per-day resetting golden VWAP curve (authentic 同花顺 五日均价线!)
  ctx.strokeStyle = '#f5a623';
  ctx.lineWidth = 1.1;
  for (let d = 0; d < nDays; d++) {
    const arr = byDay[d];
    if (arr.length < 2) continue;
    ctx.beginPath();
    arr.forEach((item, i) => {
      const y = yOf(item.pt.avg_price);
      if (i === 0) ctx.moveTo(item.x, y);
      else ctx.lineTo(item.x, y);
    });
    ctx.stroke();
  }

  // Position Cost Line, Open Orders & User Drawings
  const timeXMap = new Map<string, number>();
  flatPts.forEach((item) => timeXMap.set(`${item.pt.date} ${item.pt.time}`, item.x));
  drawPositionOrdersAndUserLines(ctx, {
    padL,
    padT,
    chartW,
    mainBottom,
    yOf,
    xOfTime: (t) => timeXMap.get(t) ?? null,
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
    cursor,
  });

  // Live price horizontal dashed line
  const lastY = yOf(lastItem.pt.price);
  ctx.strokeStyle = isUp ? 'rgba(255, 57, 26, 0.42)' : 'rgba(0, 156, 103, 0.42)';
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, Math.round(lastY) + 0.5);
  ctx.lineTo(padL + chartW, Math.round(lastY) + 0.5);
  ctx.stroke();
  ctx.setLineDash([]);

  // 5D Low & High callout pointers
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#444444';
  ctx.strokeStyle = '#999999';
  ctx.lineWidth = 0.8;
  const loItem = flatPts[loIdx];
  const loY = yOf(loP);
  const loOnRight = loItem.x > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(loItem.x, loY);
  ctx.lineTo(loOnRight ? loItem.x - 12 : loItem.x + 12, loY);
  ctx.stroke();
  ctx.textAlign = loOnRight ? 'right' : 'left';
  ctx.fillText(loP.toFixed(2), loOnRight ? loItem.x - 14 : loItem.x + 14, loY + 3);

  const hiItem = flatPts[hiIdx];
  const hiY = yOf(hiP);
  const hiOnRight = hiItem.x > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(hiItem.x, hiY);
  ctx.lineTo(hiOnRight ? hiItem.x - 12 : hiItem.x + 12, hiY);
  ctx.stroke();
  ctx.textAlign = hiOnRight ? 'right' : 'left';
  ctx.fillText(hiP.toFixed(2), hiOnRight ? hiItem.x - 14 : hiItem.x + 14, hiY + 3);

  ctx.restore();

  // Right Y-axis price ticks + live price pill
  const showLastPill = lastY >= padT - 4 && lastY <= mainBottom + 4;
  const showCursorYPill = !!cursor && cursor.x >= padL && cursor.x <= padL + chartW && cursor.y >= padT && cursor.y <= mainBottom;
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#666666';
  ctx.textAlign = 'left';
  for (let i = 0; i <= 5; i++) {
    const val = yMax - (ySpan * i) / 5;
    const y = padT + (mainH * i) / 5;
    if (showLastPill && Math.abs(y - lastY) < 15) continue;
    if (showCursorYPill && cursor && Math.abs(y - cursor.y) < 15) continue;
    ctx.fillText(val.toFixed(2), padL + chartW + 6, y + 4);
  }
  if (showLastPill) {
    drawRightPricePill(ctx, padL + chartW, lastY, lastItem.pt.price.toFixed(2), lineColor);
  }

  // Volume pane day dividers + bars
  ctx.strokeStyle = '#e5e8ef';
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);
  for (let d = 1; d < nDays; d++) {
    const dx = Math.round(padL + d * colW) + 0.5;
    ctx.beginPath();
    ctx.moveTo(dx, volTop);
    ctx.lineTo(dx, volBottom);
    ctx.stroke();
  }
  ctx.setLineDash([]);

  const barW = Math.max(1.5, Math.min(5, colW / 48 - 0.6));
  flatPts.forEach((item, i) => {
    const prevP = i > 0 ? flatPts[i - 1].pt.price : refPrev;
    const h = Math.max(1, (item.pt.volume_lots / maxVol) * (volH - 4));
    ctx.fillStyle = item.pt.price >= prevP ? '#ff391a' : '#009c67';
    ctx.fillRect(item.x - barW / 2, volBottom - h, barW, h);
  });

  ctx.fillStyle = '#888888';
  ctx.font = '10px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(fmtVolShort(maxVol), padL + chartW + 6, volTop + 9);
  ctx.fillText('0', padL + chartW + 6, volBottom);

  // Resolve hovered point cleanly across 5 daily columns
  let hoverItem: { pt: Intraday5DResponse['points'][number]; x: number } | null = null;
  if (cursor && cursor.x >= padL && cursor.x <= padL + chartW) {
    let bestDist = Infinity;
    for (const item of flatPts) {
      const dist = Math.abs(item.x - cursor.x);
      if (dist < bestDist) {
        bestDist = dist;
        hoverItem = item;
      }
    }
  }
  const activePt = hoverItem ? hoverItem.pt : lastItem.pt;

  ctx.textAlign = 'left';
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#666666';
  ctx.fillText('VOL (5m)', padL + 4, volTop - 4);
  ctx.fillStyle = '#3366ff';
  ctx.fillText(`volume:${fmtVolShort(activePt.volume_lots)}`, padL + 60, volTop - 4);

  // Centered MM-DD date label under each of the 5 daily columns!
  ctx.fillStyle = '#777777';
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'center';
  for (let d = 0; d < nDays; d++) {
    const cxDay = padL + d * colW + colW / 2;
    ctx.fillText(days[d].slice(5), cxDay, volBottom + 15);
  }
  if (simTimeStr) {
    ctx.textAlign = 'right';
    ctx.fillStyle = '#555555';
    ctx.fillText(`${simTimeStr} UTC+8`, p.W - 6, volBottom + 15);
  }

  // Interactive Crosshair
  if (cursor && hoverItem) {
    const cx = Math.round(hoverItem.x) + 0.5;
    const cy = Math.round(Math.max(padT, Math.min(mainBottom, cursor.y))) + 0.5;
    ctx.strokeStyle = 'rgba(102, 112, 133, 0.55)';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, volBottom);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      ctx.moveTo(padL, cy);
      ctx.lineTo(padL + chartW, cy);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      drawRightPricePill(ctx, padL + chartW, cy, priceOfY(cy).toFixed(2), '#262626');
    }
    drawBottomTimePill(ctx, cx, volBottom, `${hoverItem.pt.date.slice(5)} ${hoverItem.pt.time}`, padL + chartW);
  }

  return {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    yMax,
    ySpan,
    barTimes: flatPts.map((item) => `${item.pt.date} ${item.pt.time}`),
  };
}

function drawKlines(
  ctx: CanvasRenderingContext2D,
  p: {
    W: number;
    H: number;
    padL: number;
    padT: number;
    chartW: number;
    mainH: number;
    mainBottom: number;
    volTop: number;
    volH: number;
    volBottom: number;
    klines: KlineBar[];
    startIdx: number;
    resolvedEnd: number;
    cursor: { x: number; y: number } | null;
    yScale: number;
    yShiftRatio: number;
    showMA: boolean;
    showBOLL: boolean;
    showMainForceMarkers?: boolean;
    showChipOverlay?: boolean;
    chipProfile?: ChipProfileResponse | null;
    chipAsOfDate?: string | null;
    peerKlineOverlay?: { symbol: string; name: string; bars: KlineBar[] } | null;
    subIndicator: SubIndicator;
    simTimeStr?: string;
    symFills?: FillRecord[];
    focusedFill?: FillRecord | null;
    positionCost: number | null;
    openOrders: OrderRecord[];
    drawings: ChartDrawing[];
    pendingTrend: PendingAnchor | null;
  },
) {
  const {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    volTop,
    volH,
    volBottom,
    klines,
    startIdx,
    resolvedEnd,
    cursor,
    yScale,
    yShiftRatio,
    showMA,
    showBOLL,
    showMainForceMarkers = true,
    showChipOverlay = false,
    chipProfile = null,
    chipAsOfDate = null,
    peerKlineOverlay = null,
    subIndicator,
    simTimeStr,
    symFills = [],
    focusedFill = null,
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
  } = p;

  if (!klines.length || resolvedEnd < startIdx) {
    ctx.fillStyle = '#999999';
    ctx.font = '12px sans-serif';
    ctx.fillText('正在加载历史前复权 K 线数据...', padL + 12, padT + 28);
    return null;
  }

  const closes = klines.map((b) => b.close);

  // Full-series 5 MAs
  const calcMAFull = (n: number): Array<number | null> => {
    const out: Array<number | null> = new Array(klines.length).fill(null);
    let sum = 0;
    for (let i = 0; i < klines.length; i++) {
      sum += closes[i];
      if (i >= n) sum -= closes[i - n];
      if (i + 1 >= n) out[i] = sum / n;
    }
    return out;
  };
  const ma5 = calcMAFull(5);
  const ma10 = calcMAFull(10);
  const ma20 = calcMAFull(20);
  const ma30 = calcMAFull(30);
  const ma60 = calcMAFull(60);

  const bollUp: Array<number | null> = new Array(klines.length).fill(null);
  const bollDn: Array<number | null> = new Array(klines.length).fill(null);
  if (showBOLL) {
    for (let i = 19; i < klines.length; i++) {
      const m = ma20[i]!;
      let varSum = 0;
      for (let j = i - 19; j <= i; j++) {
        const d = closes[j] - m;
        varSum += d * d;
      }
      const sd = Math.sqrt(varSum / 20);
      bollUp[i] = m + 2 * sd;
      bollDn[i] = m - 2 * sd;
    }
  }

  const visible = klines.slice(startIdx, resolvedEnd + 1);
  const nVis = visible.length;

  let hi = -Infinity;
  let lo = Infinity;
  let hiLocal = 0;
  let loLocal = 0;
  let maxVol = 1;
  for (let i = 0; i < nVis; i++) {
    const b = visible[i];
    if (b.high > hi) {
      hi = b.high;
      hiLocal = i;
    }
    if (b.low < lo) {
      lo = b.low;
      loLocal = i;
    }
    if (showBOLL) {
      const absI = startIdx + i;
      if (bollUp[absI] !== null) hi = Math.max(hi, bollUp[absI]!);
      if (bollDn[absI] !== null) lo = Math.min(lo, bollDn[absI]!);
    }
    maxVol = Math.max(maxVol, b.volume_lots);
  }

  // Gently expand Y-axis bounds (capped within ±25% of stock span) so normalized peer comparison line never flatlines on the edge
  if (peerKlineOverlay && peerKlineOverlay.bars.length >= 2 && nVis >= 2 && hi > lo) {
    const stockSpan = hi - lo;
    const peerMap = new Map<string, number>();
    for (const pb of peerKlineOverlay.bars) peerMap.set(pb.time.slice(0, 10), pb.close);
    let aStock = 0;
    let aPeer = 0;
    for (let i = 0; i < nVis; i++) {
      const pc = peerMap.get(visible[i].time.slice(0, 10));
      if (pc !== undefined && pc > 0 && visible[i].close > 0) {
        aStock = visible[i].close;
        aPeer = pc;
        break;
      }
    }
    if (aStock > 0 && aPeer > 0) {
      let pHi = hi;
      let pLo = lo;
      for (let i = 0; i < nVis; i++) {
        const pc = peerMap.get(visible[i].time.slice(0, 10));
        if (pc === undefined || pc <= 0) continue;
        const m = aStock * (pc / aPeer);
        if (m > pHi) pHi = m;
        if (m < pLo) pLo = m;
      }
      hi = Math.min(hi + stockSpan * 0.25, pHi);
      lo = Math.max(lo - stockSpan * 0.25, pLo);
    }
  }

  const baseMid = (hi + lo) / 2;
  const baseHalf = Math.max(baseMid * 0.008, (hi - lo) * 0.56);
  const scaledHalf = baseHalf / yScale;
  const center = baseMid + yShiftRatio * scaledHalf * 2;
  const yMax = center + scaledHalf;
  const yMin = center - scaledHalf;
  const ySpan = Math.max(0.01, yMax - yMin);

  const step = chartW / Math.max(1, nVis);
  const candleW = Math.max(2, Math.min(28, step * 0.68));
  const yOf = (price: number) => padT + ((yMax - price) / ySpan) * mainH;
  const priceOfY = (y: number) => yMax - ((y - padT) / mainH) * ySpan;

  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, padT, chartW, mainH);
  ctx.clip();

  // Authentic 同花顺 Right-Edge CYQ Chip Distribution Histogram Overlay (筹码分布直方图: 获利盘红/套牢盘蓝 + 平均成本线)
  if (showChipOverlay && chipProfile && chipProfile.bins && chipProfile.bins.length > 0) {
    const bins = chipProfile.bins;
    const maxPct = Math.max(0.1, ...bins.map((b) => b.pct));
    const maxBarW = Math.min(138, Math.max(54, chartW * 0.24));
    const refPx = chipAsOfDate ? chipProfile.last_price : (visible[nVis - 1]?.close || chipProfile.last_price);
    const barH = Math.max(2, Math.min(6.5, (mainH / Math.max(22, bins.length)) * 0.82));
    const rightEdge = padL + chartW;

    ctx.save();
    // Subtle vertical reference line marking the exact historical CYQ replay date when `chipAsOfDate` is active
    if (chipAsOfDate) {
      const asOfLocal = visible.findIndex((vb) => vb.time.slice(0, 10) === chipAsOfDate);
      if (asOfLocal >= 0) {
        const vx = Math.round(padL + step * asOfLocal + step / 2) + 0.5;
        ctx.strokeStyle = 'rgba(212, 136, 6, 0.72)';
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(vx, padT);
        ctx.lineTo(vx, mainBottom);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    for (const b of bins) {
      const by = yOf(b.price);
      if (by < padT - barH || by > mainBottom + barH) continue;
      const bw = Math.max(2, (b.pct / maxPct) * maxBarW);
      const isPeak = Math.abs(b.price - chipProfile.peak_cost) <= Math.max(0.02, ySpan * 0.015);
      const isProf = b.price <= refPx + 1e-6;
      ctx.fillStyle = isProf
        ? isPeak
          ? 'rgba(255, 45, 55, 0.46)'
          : 'rgba(255, 57, 26, 0.22)'
        : isPeak
          ? 'rgba(22, 119, 255, 0.44)'
          : 'rgba(22, 119, 255, 0.20)';
      ctx.fillRect(rightEdge - bw, by - barH / 2, bw, barH);
      ctx.fillStyle = isProf ? 'rgba(255, 45, 55, 0.55)' : 'rgba(22, 119, 255, 0.50)';
      ctx.fillRect(rightEdge - bw, by - barH / 2, 1.5, barH);
    }

    // Dashed Golden Average Chip Cost Line across CYQ band
    if (chipProfile.avg_cost > 0) {
      const ay = Math.round(yOf(chipProfile.avg_cost)) + 0.5;
      if (ay >= padT + 4 && ay <= mainBottom - 4) {
        ctx.strokeStyle = '#d48806';
        ctx.lineWidth = 1.25;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(rightEdge - maxBarW - 6, ay);
        ctx.lineTo(rightEdge, ay);
        ctx.stroke();
        ctx.setLineDash([]);

        const avgLbl = `均本 ¥${chipProfile.avg_cost.toFixed(2)}`;
        ctx.font = 'bold 10px Consolas, sans-serif';
        const aw = ctx.measureText(avgLbl).width + 8;
        const ax = Math.max(padL + 4, rightEdge - aw - 4);
        const aTop = ay > padT + 18 ? ay - 14 : ay + 2;
        ctx.fillStyle = 'rgba(255, 251, 230, 0.92)';
        ctx.fillRect(ax, aTop, aw, 13);
        ctx.strokeStyle = '#faad14';
        ctx.lineWidth = 0.7;
        ctx.strokeRect(ax, aTop, aw, 13);
        ctx.fillStyle = '#ad6800';
        ctx.textAlign = 'left';
        ctx.fillText(avgLbl, ax + 4, aTop + 9.5);
      }
    }
    ctx.restore();
  }

  // Candles
  for (let i = 0; i < nVis; i++) {
    const b = visible[i];
    const cx = padL + step * i + step / 2;
    const isUp = b.close >= b.open;
    const col = isUp ? '#ff391a' : '#009c67';
    const yH = yOf(b.high);
    const yL = yOf(b.low);
    const yO = yOf(b.open);
    const yC = yOf(b.close);

    ctx.strokeStyle = col;
    ctx.lineWidth = step > 14 ? 1.4 : 1.05;
    ctx.beginPath();
    ctx.moveTo(Math.round(cx) + 0.5, yH);
    ctx.lineTo(Math.round(cx) + 0.5, yL);
    ctx.stroke();

    const bodyTop = Math.min(yO, yC);
    const bodyH = Math.max(1.4, Math.abs(yC - yO));
    ctx.fillStyle = col;
    ctx.fillRect(cx - candleW / 2, bodyTop, candleW, bodyH);
  }

  const drawOverlay = (arr: Array<number | null>, color: string, width = 1.1) => {
    ctx.beginPath();
    let started = false;
    for (let i = 0; i < nVis; i++) {
      const v = arr[startIdx + i];
      if (v === null || v === undefined) {
        started = false;
        continue;
      }
      const x = padL + step * i + step / 2;
      const y = yOf(v);
      if (!started) {
        ctx.moveTo(x, y);
        started = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  };

  if (showMA) {
    drawOverlay(ma5, '#3366ff');
    drawOverlay(ma10, '#f5a623');
    drawOverlay(ma20, '#e056fd');
    drawOverlay(ma30, '#00b8d9');
    drawOverlay(ma60, '#8b5cf6');
  }
  if (showBOLL) {
    drawOverlay(bollUp, 'rgba(255, 106, 0, 0.7)', 1);
    drawOverlay(ma20, 'rgba(51, 102, 255, 0.7)', 1);
    drawOverlay(bollDn, 'rgba(0, 156, 103, 0.7)', 1);
  }

  // Optional Normalized Peer-Stock / Leader Relative Strength Overlay on K-Lines (同花顺个股/龙头叠加对比!)
  let peerHeaderPill: { full: string; compact: string } | null = null;
  if (peerKlineOverlay && peerKlineOverlay.bars.length >= 2 && nVis >= 2) {
    const peerByDate = new Map<string, number>();
    for (const pb of peerKlineOverlay.bars) {
      peerByDate.set(pb.time.slice(0, 10), pb.close);
    }
    // Find first visible bar that aligns with peer dates to anchor % return cleanly at the left edge
    let anchorStock = 0;
    let anchorPeer = 0;
    let firstAligned = -1;
    for (let i = 0; i < nVis; i++) {
      const pc = peerByDate.get(visible[i].time.slice(0, 10));
      if (pc !== undefined && pc > 0 && visible[i].close > 0) {
        anchorStock = visible[i].close;
        anchorPeer = pc;
        firstAligned = i;
        break;
      }
    }
    if (firstAligned >= 0 && anchorStock > 0 && anchorPeer > 0) {
      ctx.save();
      ctx.beginPath();
      let started = false;
      let lastPeerClose = anchorPeer;
      let lastStockClose = anchorStock;
      let lastX = padL;
      let lastY = yOf(anchorStock);
      for (let i = firstAligned; i < nVis; i++) {
        const pc = peerByDate.get(visible[i].time.slice(0, 10));
        if (pc === undefined || pc <= 0) continue;
        lastPeerClose = pc;
        lastStockClose = visible[i].close;
        const mappedPx = anchorStock * (pc / anchorPeer);
        const pxX = padL + step * i + step / 2;
        const pxY = Math.max(padT + 2, Math.min(mainBottom - 2, yOf(mappedPx)));
        lastX = pxX;
        lastY = pxY;
        if (!started) {
          ctx.moveTo(pxX, pxY);
          started = true;
        } else {
          ctx.lineTo(pxX, pxY);
        }
      }
      ctx.strokeStyle = '#722ed1';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([5, 2]);
      ctx.stroke();
      ctx.setLineDash([]);
      if (started) {
        const stockRet = ((lastStockClose - anchorStock) / anchorStock) * 100;
        const peerRet = ((lastPeerClose - anchorPeer) / anchorPeer) * 100;
        const alpha = stockRet - peerRet;
        peerHeaderPill = {
          full: `⚔️ ${peerKlineOverlay.name} 本${stockRet >= 0 ? '+' : ''}${stockRet.toFixed(1)}% vs 彼${peerRet >= 0 ? '+' : ''}${peerRet.toFixed(1)}% (${alpha >= 0 ? '强' : '弱'}${Math.abs(alpha).toFixed(1)}%)`,
          compact: `⚔️ ${peerKlineOverlay.name} ${alpha >= 0 ? '强' : '弱'}${Math.abs(alpha).toFixed(1)}%`,
        };
        // Dot at latest peer point
        ctx.fillStyle = '#722ed1';
        ctx.beginPath();
        ctx.arc(lastX, lastY, 3, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  // Position Cost Line, Active Resting Orders & User Drawings
  const barTimeIndex = new Map<string, number>();
  visible.forEach((b, i) => barTimeIndex.set(b.time, i));
  drawPositionOrdersAndUserLines(ctx, {
    padL,
    padT,
    chartW,
    mainBottom,
    yOf,
    xOfTime: (t) => {
      const local = barTimeIndex.get(t);
      return local !== undefined ? padL + step * local + step / 2 : null;
    },
    positionCost,
    openOrders,
    drawings,
    pendingTrend,
    cursor,
  });

  // On-chart Main-Force K-Line Painting & Corporate Catalyst Event Badges
  if (showMainForceMarkers) {
    const BOTTOM_TAGS = new Set(['黄金坑', '金针', '踩颈', '护线', 'W底', '底背', '龙二', '跌停', '分红除息']);
    const BEAR_TAGS = new Set(['顶背', '补竭', '假突', '派发', '炸板', '跌停', '试盘', '股东减持', '问询利空']);
    const PURPLE_TAGS = new Set(['拒死', '布突', '护缺', '阳包', '龙二', 'W底', '底背', '除权', '除息', '分红除息']);
    const CATALYST_TAGS = new Set(['业绩预增', '重大中标', '股东减持', '问询利空', '分红除息']);
    ctx.save();
    ctx.font = 'bold 9.5px -apple-system, "Microsoft YaHei", sans-serif';
    ctx.textAlign = 'center';
    let lastTopX = -9999;
    let lastBotX = -9999;
    for (let i = 0; i < nVis; i++) {
      const b = visible[i];
      if (!b.event_tag) continue;
      const tag = b.event_tag;
      const isCatalyst = CATALYST_TAGS.has(tag);
      const cx = padL + step * i + step / 2;
      if (cx < padL || cx > padL + chartW) continue;
      const isBot = BOTTOM_TAGS.has(tag);
      const dispTag = isCatalyst ? `📰${tag}` : tag;
      const tw = Math.max(22, ctx.measureText(dispTag).width + 8);
      let extraShiftY = 0;
      if (isBot) {
        if (!isCatalyst && cx - lastBotX < Math.max(26, tw + 3)) continue;
        if (isCatalyst && cx - lastBotX < Math.max(26, tw + 3)) extraShiftY = 15;
        lastBotX = cx;
      } else {
        if (!isCatalyst && cx - lastTopX < Math.max(26, tw + 3)) continue;
        if (isCatalyst && cx - lastTopX < Math.max(26, tw + 3)) extraShiftY = -15;
        lastTopX = cx;
      }
      const bg = BEAR_TAGS.has(tag)
        ? (tag === '跌停' || tag === '股东减持' || tag === '问询利空' ? '#059669' : '#d97706')
        : PURPLE_TAGS.has(tag)
          ? '#7c3aed'
          : isBot
            ? '#0284c7'
            : '#e11d48';
      const py = isBot
        ? Math.min(mainBottom - 16, yOf(b.low) + 4 + extraShiftY)
        : Math.max(padT + 2, yOf(b.high) - 18 + extraShiftY);
      const bx = Math.max(padL + 2, Math.min(padL + chartW - tw - 2, cx - tw / 2));
      ctx.fillStyle = bg;
      ctx.globalAlpha = isCatalyst ? 0.98 : 0.92;
      ctx.beginPath();
      ctx.roundRect(bx, py, tw, 13, 3);
      ctx.fill();
      if (isCatalyst) {
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 0.9;
        ctx.stroke();
      }
      ctx.globalAlpha = 1.0;
      ctx.fillStyle = '#ffffff';
      ctx.fillText(dispTag, bx + tw / 2, py + 9.8);
    }
    ctx.restore();
  }

  // On-chart User B / S Trade Execution Markers across ALL K-line timeframes (同花顺交易复盘打点!)
  type BarFillAgg = { buyLots: number; buyAmt: number; buyCnt: number; sellLots: number; sellAmt: number; sellCnt: number };
  const fillsByLocal = new Map<number, BarFillAgg>();
  if (symFills.length > 0 && nVis > 0) {
    const isIntradayBars = visible[0].time.length > 10;
    for (const f of symFills) {
      const fDate = (f.sim_date || '').slice(0, 10);
      const fTime = (f.sim_time || '').slice(0, 16);
      let matchLocal = -1;
      if (isIntradayBars) {
        if (fTime) {
          for (let i = 0; i < nVis; i++) {
            const bt = visible[i].time.slice(0, 16);
            if (bt.slice(0, 10) === fDate && bt >= fTime) {
              matchLocal = i;
              break;
            }
          }
          if (matchLocal < 0 && fDate) {
            for (let i = nVis - 1; i >= 0; i--) {
              if (visible[i].time.slice(0, 10) === fDate) {
                matchLocal = i;
                break;
              }
            }
          }
        }
      } else if (fDate) {
        for (let i = 0; i < nVis; i++) {
          if (visible[i].time.slice(0, 10) === fDate) {
            matchLocal = i;
            break;
          }
        }
        // Weekly / Monthly / Quarterly / Yearly fallback: attach to the enclosing period bar
        if (matchLocal < 0) {
          for (let i = nVis - 1; i >= 0; i--) {
            if (visible[i].time.slice(0, 10) <= fDate) {
              matchLocal = i;
              break;
            }
          }
        }
      } else {
        matchLocal = nVis - 1;
      }
      if (matchLocal < 0) continue;
      const cur = fillsByLocal.get(matchLocal) || { buyLots: 0, buyAmt: 0, buyCnt: 0, sellLots: 0, sellAmt: 0, sellCnt: 0 };
      if (f.side === 'BUY') {
        cur.buyLots += f.lots;
        cur.buyAmt += f.price * f.lots;
        cur.buyCnt += 1;
      } else {
        cur.sellLots += f.lots;
        cur.sellAmt += f.price * f.lots;
        cur.sellCnt += 1;
      }
      fillsByLocal.set(matchLocal, cur);
    }

    if (fillsByLocal.size > 0) {
      const EV_BOT = new Set(['黄金坑', '金针', '踩颈', '护线', 'W底', '底背', '龙二', '跌停']);
      ctx.save();
      ctx.font = 'bold 9.5px -apple-system, Consolas, sans-serif';
      ctx.textAlign = 'center';
      fillsByLocal.forEach((agg, i) => {
        const b = visible[i];
        const cx = padL + step * i + step / 2;
        if (cx < padL || cx > padL + chartW) return;
        const hasBotEv = showMainForceMarkers && !!b.event_tag && EV_BOT.has(b.event_tag);
        const hasTopEv = showMainForceMarkers && !!b.event_tag && !EV_BOT.has(b.event_tag);
        if (agg.buyCnt > 0) {
          const lbl = agg.buyCnt > 1 ? `B${agg.buyCnt}` : 'B';
          const pw = Math.max(15, ctx.measureText(lbl).width + 6);
          const bx = Math.max(padL + 1, Math.min(padL + chartW - pw - 1, cx - pw / 2));
          const ptrX = Math.max(bx + 3, Math.min(bx + pw - 3, cx));
          const py = Math.min(mainBottom - 16, yOf(b.low) + (hasBotEv ? 19 : 6));
          // Upward pointer triangle + red B pill
          ctx.fillStyle = '#ff2436';
          ctx.beginPath();
          ctx.moveTo(ptrX, py - 4);
          ctx.lineTo(ptrX - 3.2, py + 0.5);
          ctx.lineTo(ptrX + 3.2, py + 0.5);
          ctx.closePath();
          ctx.fill();
          ctx.beginPath();
          ctx.roundRect(bx, py, pw, 14, 3);
          ctx.fill();
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 0.8;
          ctx.stroke();
          ctx.fillStyle = '#ffffff';
          ctx.fillText(lbl, bx + pw / 2, py + 10.5);
        }
        if (agg.sellCnt > 0) {
          const lbl = agg.sellCnt > 1 ? `S${agg.sellCnt}` : 'S';
          const pw = Math.max(15, ctx.measureText(lbl).width + 6);
          const bx = Math.max(padL + 1, Math.min(padL + chartW - pw - 1, cx - pw / 2));
          const ptrX = Math.max(bx + 3, Math.min(bx + pw - 3, cx));
          const py = Math.max(padT + 2, yOf(b.high) - (hasTopEv ? 34 : 20));
          // Downward pointer triangle + blue S pill
          ctx.fillStyle = '#0284c7';
          ctx.beginPath();
          ctx.moveTo(ptrX, py + 18);
          ctx.lineTo(ptrX - 3.2, py + 13.5);
          ctx.lineTo(ptrX + 3.2, py + 13.5);
          ctx.closePath();
          ctx.fill();
          ctx.beginPath();
          ctx.roundRect(bx, py, pw, 14, 3);
          ctx.fill();
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 0.8;
          ctx.stroke();
          ctx.fillStyle = '#ffffff';
          ctx.fillText(lbl, bx + pw / 2, py + 10.5);
        }
      });
      ctx.restore();
    }
  }

  // Click-to-Replay Trade Execution Spotlight (amber candle band + dashed exact fill price + target ring)
  if (focusedFill && nVis > 0) {
    const fDate = (focusedFill.sim_date || '').slice(0, 10);
    let focusIdx = -1;
    if (fDate) {
      for (let i = 0; i < nVis; i++) {
        if (visible[i].time.slice(0, 10) === fDate) {
          focusIdx = i;
          break;
        }
      }
      if (focusIdx < 0) {
        for (let i = nVis - 1; i >= 0; i--) {
          if (visible[i].time.slice(0, 10) <= fDate) {
            focusIdx = i;
            break;
          }
        }
      }
    }
    if (focusIdx < 0) focusIdx = nVis - 1;
    const fcx = padL + step * focusIdx + step / 2;
    const fpy = yOf(focusedFill.price);
    const isBuyFocus = focusedFill.side === 'BUY';
    const fCol = isBuyFocus ? '#ff2436' : '#0284c7';
    ctx.save();
    // Vertical spotlight column across price & volume
    ctx.fillStyle = 'rgba(245, 158, 11, 0.13)';
    ctx.fillRect(fcx - Math.max(8, step * 0.55), padT, Math.max(16, step * 1.1), volBottom - padT);
    ctx.strokeStyle = 'rgba(217, 119, 6, 0.65)';
    ctx.lineWidth = 1.2;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(fcx, padT);
    ctx.lineTo(fcx, volBottom);
    ctx.stroke();
    // Horizontal execution price dashed line + label
    if (fpy >= padT - 2 && fpy <= mainBottom + 2) {
      ctx.strokeStyle = fCol;
      ctx.lineWidth = 1.3;
      ctx.setLineDash([5, 3]);
      ctx.beginPath();
      ctx.moveTo(padL, fpy);
      ctx.lineTo(padL + chartW, fpy);
      ctx.stroke();
      ctx.setLineDash([]);
      // Glowing target halo at (fcx, fpy)
      ctx.beginPath();
      ctx.arc(fcx, fpy, 7.5, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(245, 158, 11, 0.28)';
      ctx.fill();
      ctx.strokeStyle = '#d97706';
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(fcx, fpy, 3.2, 0, Math.PI * 2);
      ctx.fillStyle = fCol;
      ctx.fill();
      // Execution price tag near candle
      const tagTxt = `⚡ ${isBuyFocus ? '买' : '卖'}${focusedFill.lots}手 ¥${focusedFill.price.toFixed(2)}`;
      ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
      const tw = ctx.measureText(tagTxt).width + 10;
      const tx = Math.max(padL + 4, Math.min(padL + chartW - tw - 4, fcx + 10));
      const ty = Math.max(padT + 4, Math.min(mainBottom - 18, fpy - 18));
      ctx.fillStyle = '#fffbeb';
      ctx.strokeStyle = '#f59e0b';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(tx, ty, tw, 15, 3);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#b45309';
      ctx.textAlign = 'left';
      ctx.fillText(tagTxt, tx + 5, ty + 11);
    }
    ctx.restore();
  }

  // Visible window High / Low flags
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#444444';
  ctx.strokeStyle = '#999999';
  const hiX = padL + step * hiLocal + step / 2;
  const hiY = yOf(hi);
  const hiRight = hiX > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(hiX, hiY);
  ctx.lineTo(hiRight ? hiX - 11 : hiX + 11, hiY);
  ctx.stroke();
  ctx.textAlign = hiRight ? 'right' : 'left';
  ctx.fillText(hi.toFixed(2), hiRight ? hiX - 13 : hiX + 13, hiY + 3);

  const loX = padL + step * loLocal + step / 2;
  const loY = yOf(lo);
  const loRight = loX > padL + chartW * 0.72;
  ctx.beginPath();
  ctx.moveTo(loX, loY);
  ctx.lineTo(loRight ? loX - 11 : loX + 11, loY);
  ctx.stroke();
  ctx.textAlign = loRight ? 'right' : 'left';
  ctx.fillText(lo.toFixed(2), loRight ? loX - 13 : loX + 13, loY + 3);

  // Latest candle horizontal dashed reference line
  const lastB = klines[klines.length - 1];
  const lastColor = lastB.close >= lastB.open ? '#ff391a' : '#009c67';
  const lastY = yOf(lastB.close);
  ctx.strokeStyle = lastB.close >= lastB.open ? 'rgba(255,57,26,0.4)' : 'rgba(0,156,103,0.4)';
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, Math.round(lastY) + 0.5);
  ctx.lineTo(padL + chartW, Math.round(lastY) + 0.5);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.restore();

  // Right Y-axis ticks + solid latest price pill
  const showLastPill = lastY >= padT - 4 && lastY <= mainBottom + 4;
  const showCursorYPill = !!cursor && cursor.x >= padL && cursor.x <= padL + chartW && cursor.y >= padT && cursor.y <= mainBottom;
  ctx.font = '11px -apple-system, Consolas, sans-serif';
  ctx.fillStyle = '#666666';
  ctx.textAlign = 'left';
  for (let i = 0; i <= 5; i++) {
    const val = yMax - (ySpan * i) / 5;
    const y = padT + (mainH * i) / 5;
    if (showLastPill && Math.abs(y - lastY) < 15) continue;
    if (showCursorYPill && cursor && Math.abs(y - cursor.y) < 15) continue;
    ctx.fillText(val.toFixed(2), padL + chartW + 6, y + 4);
  }
  if (showLastPill) {
    drawRightPricePill(ctx, padL + chartW, lastY, lastB.close.toFixed(2), lastColor);
  }

  // Determine hovered bar early so both MA legend & Sub-Chart Legend stay in sync!
  let hoverLocal: number | null = null;
  if (cursor && cursor.x >= padL && cursor.x <= padL + chartW) {
    hoverLocal = Math.max(0, Math.min(nVis - 1, Math.floor(((cursor.x - padL) / chartW) * nVis)));
  }
  const activeAbs = hoverLocal !== null ? startIdx + hoverLocal : resolvedEnd;
  const activeBar = klines[activeAbs];

  // ==================== SUB-PANE RENDERER (VOL / MACD / KDJ / RSI) ====================
  if (subIndicator === 'VOL') {
    for (let i = 0; i < nVis; i++) {
      const b = visible[i];
      const cx = padL + step * i + step / 2;
      const isUp = b.close >= b.open;
      const vh = Math.max(1, (b.volume_lots / maxVol) * (volH - 4));
      ctx.fillStyle = isUp ? '#ff391a' : '#009c67';
      ctx.fillRect(cx - candleW / 2, volBottom - vh, candleW, vh);
    }
    ctx.fillStyle = '#888888';
    ctx.font = '10px -apple-system, Consolas, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText(fmtVolShort(maxVol), padL + chartW + 6, volTop + 9);
    ctx.fillText('0', padL + chartW + 6, volBottom);
    if (activeBar) {
      ctx.font = '11px -apple-system, Consolas, sans-serif';
      ctx.fillStyle = '#666666';
      ctx.fillText('VOL', padL + 4, volTop - 4);
      ctx.fillStyle = '#3366ff';
      ctx.fillText(`volume:${fmtVolShort(activeBar.volume_lots)}`, padL + 32, volTop - 4);
    }
  } else if (subIndicator === 'MACD') {
    const { dif, dea, hist } = calcMACD(closes);
    let maxAbs = 0.01;
    for (let i = 0; i < nVis; i++) {
      const a = startIdx + i;
      maxAbs = Math.max(maxAbs, Math.abs(dif[a]), Math.abs(dea[a]), Math.abs(hist[a]));
    }
    maxAbs *= 1.15;
    const midY = volTop + volH / 2;
    const ySub = (v: number) => midY - (v / maxAbs) * (volH / 2 - 3);

    // Zero guide line
    ctx.strokeStyle = '#e5e7eb';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(padL, Math.round(midY) + 0.5);
    ctx.lineTo(padL + chartW, Math.round(midY) + 0.5);
    ctx.stroke();
    ctx.setLineDash([]);

    // Histogram bars
    const bw = Math.max(1.5, candleW * 0.72);
    for (let i = 0; i < nVis; i++) {
      const v = hist[startIdx + i];
      const cx = padL + step * i + step / 2;
      const yv = ySub(v);
      ctx.fillStyle = v >= 0 ? '#ff391a' : '#009c67';
      ctx.fillRect(cx - bw / 2, Math.min(midY, yv), bw, Math.max(1, Math.abs(yv - midY)));
    }

    // DIF & DEA curves
    const drawSubLine = (arr: number[], col: string) => {
      ctx.beginPath();
      for (let i = 0; i < nVis; i++) {
        const x = padL + step * i + step / 2;
        const y = ySub(arr[startIdx + i]);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.15;
      ctx.stroke();
    };
    drawSubLine(dif, '#f59e0b');
    drawSubLine(dea, '#3366ff');

    ctx.fillStyle = '#888888';
    ctx.font = '10px -apple-system, Consolas, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText(maxAbs.toFixed(2), padL + chartW + 6, volTop + 9);
    ctx.fillText('0.00', padL + chartW + 6, midY + 3);
    ctx.fillText((-maxAbs).toFixed(2), padL + chartW + 6, volBottom);

    // Legend
    ctx.font = '11px -apple-system, Consolas, sans-serif';
    let lx = padL + 4;
    ctx.fillStyle = '#666666';
    ctx.fillText('MACD(12,26,9)', lx, volTop - 4);
    lx += 88;
    const items: Array<[string, string]> = [
      [`DIF:${dif[activeAbs].toFixed(2)}`, '#f59e0b'],
      [`DEA:${dea[activeAbs].toFixed(2)}`, '#3366ff'],
      [`MACD:${hist[activeAbs].toFixed(2)}`, hist[activeAbs] >= 0 ? '#ff391a' : '#009c67'],
    ];
    for (const [txt, col] of items) {
      ctx.fillStyle = col;
      ctx.fillText(txt, lx, volTop - 4);
      lx += ctx.measureText(txt).width + 10;
    }
  } else if (subIndicator === 'KDJ') {
    const { k, d, j } = calcKDJ(klines, 9);
    let loV = 0;
    let hiV = 100;
    for (let i = 0; i < nVis; i++) {
      const a = startIdx + i;
      loV = Math.min(loV, k[a], d[a], j[a]);
      hiV = Math.max(hiV, k[a], d[a], j[a]);
    }
    const span = Math.max(10, hiV - loV);
    const ySub = (v: number) => volTop + 3 + ((hiV - v) / span) * (volH - 6);

    for (const ref of [80, 50, 20]) {
      const yr = Math.round(ySub(ref)) + 0.5;
      ctx.strokeStyle = '#eceff4';
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(padL, yr);
      ctx.lineTo(padL + chartW, yr);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    const drawSubLine = (arr: number[], col: string) => {
      ctx.beginPath();
      for (let i = 0; i < nVis; i++) {
        const x = padL + step * i + step / 2;
        const y = ySub(arr[startIdx + i]);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.15;
      ctx.stroke();
    };
    drawSubLine(k, '#3366ff');
    drawSubLine(d, '#f59e0b');
    drawSubLine(j, '#a855f7');

    ctx.fillStyle = '#888888';
    ctx.font = '10px -apple-system, Consolas, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('80', padL + chartW + 6, ySub(80) + 3);
    ctx.fillText('20', padL + chartW + 6, ySub(20) + 3);

    ctx.font = '11px -apple-system, Consolas, sans-serif';
    let lx = padL + 4;
    ctx.fillStyle = '#666666';
    ctx.fillText('KDJ(9,3,3)', lx, volTop - 4);
    lx += 68;
    for (const [txt, col] of [
      [`K:${k[activeAbs].toFixed(1)}`, '#3366ff'],
      [`D:${d[activeAbs].toFixed(1)}`, '#f59e0b'],
      [`J:${j[activeAbs].toFixed(1)}`, '#a855f7'],
    ] as Array<[string, string]>) {
      ctx.fillStyle = col;
      ctx.fillText(txt, lx, volTop - 4);
      lx += ctx.measureText(txt).width + 10;
    }
  } else {
    // RSI(6, 12, 24)
    const r6 = calcRSI(closes, 6);
    const r12 = calcRSI(closes, 12);
    const r24 = calcRSI(closes, 24);
    const ySub = (v: number) => volTop + 3 + ((100 - v) / 100) * (volH - 6);

    for (const ref of [70, 50, 30]) {
      const yr = Math.round(ySub(ref)) + 0.5;
      ctx.strokeStyle = '#eceff4';
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(padL, yr);
      ctx.lineTo(padL + chartW, yr);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    const drawNullable = (arr: Array<number | null>, col: string) => {
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < nVis; i++) {
        const v = arr[startIdx + i];
        if (v === null) {
          started = false;
          continue;
        }
        const x = padL + step * i + step / 2;
        const y = ySub(v);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.15;
      ctx.stroke();
    };
    drawNullable(r6, '#ff391a');
    drawNullable(r12, '#f59e0b');
    drawNullable(r24, '#3366ff');

    ctx.fillStyle = '#888888';
    ctx.font = '10px -apple-system, Consolas, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('70', padL + chartW + 6, ySub(70) + 3);
    ctx.fillText('30', padL + chartW + 6, ySub(30) + 3);

    ctx.font = '11px -apple-system, Consolas, sans-serif';
    let lx = padL + 4;
    ctx.fillStyle = '#666666';
    ctx.fillText('RSI', lx, volTop - 4);
    lx += 28;
    for (const [lbl, val, col] of [
      ['RSI6', r6[activeAbs], '#ff391a'],
      ['RSI12', r12[activeAbs], '#f59e0b'],
      ['RSI24', r24[activeAbs], '#3366ff'],
    ] as Array<[string, number | null, string]>) {
      if (val === null) continue;
      const txt = `${lbl}:${val.toFixed(1)}`;
      ctx.fillStyle = col;
      ctx.fillText(txt, lx, volTop - 4);
      lx += ctx.measureText(txt).width + 10;
    }
  }

  // Evenly spaced X-axis date ticks
  ctx.fillStyle = '#777777';
  ctx.font = '10.5px -apple-system, Consolas, sans-serif';
  ctx.textAlign = 'center';
  const labelCount = Math.min(6, nVis);
  for (let k = 0; k < labelCount; k++) {
    const localI = Math.floor((k * (nVis - 1)) / Math.max(1, labelCount - 1));
    const cx = padL + step * localI + step / 2;
    const rawT = visible[localI].time;
    const fmt = rawT.length > 10 ? rawT.slice(5) : rawT;
    if (cx > padL + 36 && cx < padL + chartW - 36) {
      ctx.fillText(fmt, cx, volBottom + 15);
    }
  }
  if (simTimeStr) {
    ctx.fillStyle = '#555555';
    ctx.textAlign = 'right';
    ctx.fillText(`${simTimeStr} UTC+8`, p.W - 6, volBottom + 15);
  }

  // Top-left 5-MA legend strip
  if (activeBar) {
    ctx.textAlign = 'left';
    ctx.font = '11px -apple-system, Consolas, sans-serif';
    let lx = padL + 4;
    if (showMA) {
      ctx.fillStyle = '#888888';
      ctx.fillText('MA:', lx, padT - 8);
      lx += 26;
      const maPairs: Array<[string, number | null, string]> = [
        ['ma1', ma5[activeAbs], '#3366ff'],
        ['ma2', ma10[activeAbs], '#f5a623'],
        ['ma3', ma20[activeAbs], '#e056fd'],
        ['ma4', ma30[activeAbs], '#00b8d9'],
        ['ma5', ma60[activeAbs], '#8b5cf6'],
      ];
      for (const [name, val, col] of maPairs) {
        if (val === null) continue;
        const txt = `${name}:${val.toFixed(2)}`;
        ctx.fillStyle = col;
        ctx.fillText(txt, lx, padT - 8);
        lx += ctx.measureText(txt).width + 10;
      }
    }
    if (showMainForceMarkers && activeBar.event_detail) {
      const evTxt = `🎯 ${activeBar.event_detail}`;
      ctx.font = 'bold 10.5px -apple-system, "Microsoft YaHei", sans-serif';
      const evW = ctx.measureText(evTxt).width + 10;
      if (lx + evW < padL + chartW) {
        ctx.fillStyle = 'rgba(124, 58, 237, 0.11)';
        ctx.beginPath();
        ctx.roundRect(lx, padT - 19, evW, 15, 3);
        ctx.fill();
        ctx.fillStyle = '#6d28d9';
        ctx.fillText(evTxt, lx + 5, padT - 8);
        lx += evW + 6;
      }
    }
    const activeFillAgg = fillsByLocal.get(activeAbs - startIdx);
    if (activeFillAgg) {
      const parts: string[] = [];
      if (activeFillAgg.buyCnt > 0) {
        const bp = activeFillAgg.buyAmt / Math.max(1, activeFillAgg.buyLots);
        parts.push(`★买${activeFillAgg.buyLots}手@¥${bp.toFixed(2)}`);
      }
      if (activeFillAgg.sellCnt > 0) {
        const sp = activeFillAgg.sellAmt / Math.max(1, activeFillAgg.sellLots);
        parts.push(`★卖${activeFillAgg.sellLots}手@¥${sp.toFixed(2)}`);
      }
      const fTxt = parts.join(' ');
      ctx.font = 'bold 10.5px -apple-system, Consolas, sans-serif';
      const fw = ctx.measureText(fTxt).width + 10;
      if (lx + fw < padL + chartW) {
        ctx.fillStyle = 'rgba(255, 36, 54, 0.11)';
        ctx.beginPath();
        ctx.roundRect(lx, padT - 19, fw, 15, 3);
        ctx.fill();
        ctx.fillStyle = '#cf1322';
        ctx.fillText(fTxt, lx + 5, padT - 8);
        lx += fw + 6;
      }
    }
    // Right-aligned CYQ + Peer Comparison Pills in the dedicated top header strip (outside plot clip -> 0px overlap with high wicks/swing tags!)
    let rightEdge = padL + chartW;
    if (showChipOverlay && chipProfile && chipProfile.bins && chipProfile.bins.length > 0) {
      const dateTag = chipAsOfDate ? `(${chipAsOfDate.slice(5)})` : '';
      const fullCyq = `CYQ${dateTag} 获利${chipProfile.profit_ratio_pct.toFixed(0)}% · 均本¥${chipProfile.avg_cost.toFixed(2)} · 集中${chipProfile.concentration_90_pct.toFixed(1)}%`;
      const shortCyq = `CYQ${dateTag} 获利${chipProfile.profit_ratio_pct.toFixed(0)}% · 集中${chipProfile.concentration_90_pct.toFixed(1)}%`;
      ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
      const wFull = ctx.measureText(fullCyq).width + 10;
      const wShort = ctx.measureText(shortCyq).width + 10;
      const avail = rightEdge - lx - 4;
      const chosen = avail >= wFull ? fullCyq : avail >= wShort ? shortCyq : '';
      if (chosen) {
        const cw = chosen === fullCyq ? wFull : wShort;
        const cxPill = rightEdge - cw;
        ctx.fillStyle = chipAsOfDate ? '#fff7e6' : 'rgba(255, 251, 230, 0.95)';
        ctx.beginPath();
        ctx.roundRect(cxPill, padT - 19, cw, 15, 3);
        ctx.fill();
        ctx.strokeStyle = chipAsOfDate ? '#fa8c16' : '#ffd591';
        ctx.lineWidth = 0.8;
        ctx.stroke();
        ctx.fillStyle = chipProfile.profit_ratio_pct >= 50 ? '#cf1322' : '#0958d9';
        ctx.textAlign = 'left';
        ctx.fillText(chosen, cxPill + 5, padT - 8);
        rightEdge = cxPill - 5;
      }
    }
    if (peerHeaderPill) {
      ctx.font = 'bold 10px -apple-system, Consolas, sans-serif';
      const wPFull = ctx.measureText(peerHeaderPill.full).width + 10;
      const wPComp = ctx.measureText(peerHeaderPill.compact).width + 10;
      const availP = rightEdge - lx - 4;
      const chosenP = availP >= wPFull ? peerHeaderPill.full : availP >= wPComp ? peerHeaderPill.compact : '';
      if (chosenP) {
        const pw = chosenP === peerHeaderPill.full ? wPFull : wPComp;
        const pxPill = rightEdge - pw;
        ctx.fillStyle = 'rgba(249, 240, 255, 0.96)';
        ctx.beginPath();
        ctx.roundRect(pxPill, padT - 19, pw, 15, 3);
        ctx.fill();
        ctx.strokeStyle = '#d3adf7';
        ctx.lineWidth = 0.8;
        ctx.stroke();
        ctx.fillStyle = '#531dab';
        ctx.textAlign = 'left';
        ctx.fillText(chosenP, pxPill + 5, padT - 8);
      } else {
        // Fallback inside bottom-center (clear of both swing highs and left-edge labels)
        const pw = Math.min(chartW - 12, wPComp);
        const pxPill = padL + Math.max(6, (chartW - pw) / 2);
        const pyPill = mainBottom - 19;
        ctx.fillStyle = 'rgba(249, 240, 255, 0.94)';
        ctx.beginPath();
        ctx.roundRect(pxPill, pyPill, pw, 15, 3);
        ctx.fill();
        ctx.strokeStyle = '#d3adf7';
        ctx.lineWidth = 0.8;
        ctx.stroke();
        ctx.fillStyle = '#531dab';
        ctx.textAlign = 'left';
        ctx.fillText(peerHeaderPill.compact, pxPill + 5, pyPill + 11);
      }
    }
  }

  // Crosshair
  if (cursor && hoverLocal !== null && visible[hoverLocal]) {
    const cx = Math.round(padL + step * hoverLocal + step / 2) + 0.5;
    const cy = Math.round(Math.max(padT, Math.min(mainBottom, cursor.y))) + 0.5;
    ctx.strokeStyle = 'rgba(102, 112, 133, 0.55)';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, volBottom);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      ctx.moveTo(padL, cy);
      ctx.lineTo(padL + chartW, cy);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    if (cursor.y >= padT && cursor.y <= mainBottom) {
      drawRightPricePill(ctx, padL + chartW, cy, priceOfY(cy).toFixed(2), '#262626');
    }
    drawBottomTimePill(ctx, cx, volBottom, formatDateWithWeekday(visible[hoverLocal].time), padL + chartW);
  }

  return {
    padL,
    padT,
    chartW,
    mainH,
    mainBottom,
    yMax,
    ySpan,
    barTimes: visible.map((b) => b.time),
  };
}
