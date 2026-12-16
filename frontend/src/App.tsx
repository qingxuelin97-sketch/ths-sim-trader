import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  ArrowRightLeft,
  BarChart2,
  Bell,
  Bot,
  CalendarPlus,
  CandlestickChart,
  ChevronDown,
  ChevronUp,
  Columns2,
  Compass,
  Crosshair,
  FastForward,
  Flame,
  FlaskConical,
  Gauge,
  GraduationCap,
  Home,
  List,
  Minus,
  Pause,
  Percent,
  Play,
  Plus,
  RefreshCw,
  Ruler,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  TrendingDown,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react';
import { api, fmtLots, fmtMoney, fmtNum, priceColorClass } from './api';
import { BottomBlotter, type DockTab } from './components/BottomBlotter';
import { MarketChart } from './components/MarketChart';
import { OrderBookPanel, type RightDrawerTab } from './components/OrderBookPanel';
import { OrderTicket } from './components/OrderTicket';
import { MultiDayDebriefModal } from './components/MultiDayDebriefModal';
import { RadarTickerBar } from './components/RadarTickerBar';
import type { ProLabQuantSub, ProLabTab } from './components/ProLabModal';
import type { PaletteCommandItem } from './components/CommandPaletteModal';
import type { BacktestLabMode } from './components/BacktestModal';
import type { MarketTab } from './components/MarketBoard';

const BacktestModal = lazy(() => import('./components/BacktestModal').then((m) => ({ default: m.BacktestModal })));
const CommandPaletteModal = lazy(() => import('./components/CommandPaletteModal').then((m) => ({ default: m.CommandPaletteModal })));
const HomePortal = lazy(() => import('./components/HomePortal').then((m) => ({ default: m.HomePortal })));
const KlineTrainerModal = lazy(() => import('./components/KlineTrainerModal').then((m) => ({ default: m.KlineTrainerModal })));
const MarketBoard = lazy(() => import('./components/MarketBoard').then((m) => ({ default: m.MarketBoard })));
const ProLabModal = lazy(() => import('./components/ProLabModal').then((m) => ({ default: m.ProLabModal })));
import type { DrawTool, SubIndicator } from './utils/indicators';
import { playTradeChime } from './utils/sound';
import type {
  AccountSnapshot,
  AlertMetric,
  AlertRuleRecord,
  AlgoTaskRecord,
  ArenaStatusResponse,
  CashFlowItem,
  ChartTab,
  ChipProfileResponse,
  FillRecord,
  HoveredBarInfo,
  IndexQuote,
  Intraday5DResponse,
  IntradayPoint,
  KlineBar,
  KlineCampaignResponse,
  LiquidityProfile,
  MarketMode,
  ModelLogItem,
  OrderBookSnapshot,
  OrderRecord,
  ScenarioType,
  SearchResult,
  Side,
  SimMarketBreadthResponse,
  SimulateDaysResponse,
  SubAccountsListResponse,
  SurveillanceStatusResponse,
  SystemStatus,
  TickTrade,
  WatchlistItem,
} from './types';

type PageView = 'home' | 'market' | 'trade';

interface Toast {
  id: number;
  msg: string;
  level: 'ok' | 'warn' | 'err';
}

interface PriceAlertItem {
  id: string;
  symbol: string;
  name: string;
  op: 'GTE' | 'LTE';
  price: number;
  triggered: boolean;
}

const BOARD_LABEL: Record<string, string> = {
  MAIN: '主板 ±10%',
  CHINEXT: '创业板 ±20%',
  STAR: '科创板 ±20%',
  BSE: '北交所 ±30%',
  ST: 'ST ±10%',
};

/** Exact 10jqka red royal-flush fan cards logo */
const ThsLogoSvg: React.FC = () => (
  <svg width="26" height="24" viewBox="0 0 30 26" fill="none" xmlns="http://www.w3.org/2000/svg">
    <rect x="2" y="4" width="14" height="19" rx="2.5" fill="#FF2436" opacity="0.22" transform="rotate(-14 2 4)" />
    <rect x="6" y="3" width="15" height="20" rx="2.8" fill="#FF2436" opacity="0.52" transform="rotate(-6 6 3)" />
    <rect x="10" y="3" width="16" height="20" rx="3" fill="#FF2436" />
    <path d="M18 8.5L21.5 13L18 17.5L14.5 13L18 8.5Z" fill="#FFFFFF" />
  </svg>
);

export function App() {
  const [pageView, setPageView] = useState<PageView>('home');
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [indices, setIndices] = useState<IndexQuote[]>([]);
  const [activeSymbol, setActiveSymbol] = useState<string>('sh600519');
  const [orderbook, setOrderbook] = useState<OrderBookSnapshot | null>(null);
  const [ticks, setTicks] = useState<TickTrade[]>([]);
  const [intraday, setIntraday] = useState<IntradayPoint[]>([]);
  const [intraday5d, setIntraday5d] = useState<Intraday5DResponse | null>(null);
  const [klines, setKlines] = useState<KlineBar[]>([]);
  const [chartTab, setChartTab] = useState<ChartTab>('intraday');
  const [dualChart, setDualChart] = useState<boolean>(false);
  const [dualKlineTab, setDualKlineTab] = useState<Exclude<ChartTab, 'intraday' | '5d'>>('1d');
  const [account, setAccount] = useState<AccountSnapshot | null>(null);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [fills, setFills] = useState<FillRecord[]>([]);
  const [cashFlows, setCashFlows] = useState<CashFlowItem[]>([]);
  const [algoTasks, setAlgoTasks] = useState<AlgoTaskRecord[]>([]);
  const [arena, setArena] = useState<ArenaStatusResponse | null>(null);
  const [modelLogs, setModelLogs] = useState<ModelLogItem[]>([]);

  const [showWatchlistFlyout, setShowWatchlistFlyout] = useState(false);
  const [watchlistGroup, setWatchlistGroup] = useState<'all' | 'star' | 'tech' | 'finance' | 'consumer' | 'hot'>('all');
  const [starredSymbols, setStarredSymbols] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem('ths_sim_starred_v1');
      return raw ? (JSON.parse(raw) as string[]) : ['sh600519', 'sz300059', 'sz300750'];
    } catch {
      return ['sh600519', 'sz300059', 'sz300750'];
    }
  });
  const toggleStarSymbol = useCallback((ev: React.MouseEvent, sym: string) => {
    ev.stopPropagation();
    setStarredSymbols((prev) => {
      const next = prev.includes(sym) ? prev.filter((x) => x !== sym) : [sym, ...prev];
      try {
        localStorage.setItem('ths_sim_starred_v1', JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
  }, []);
  const [showSimPopover, setShowSimPopover] = useState(false);
  const [showFidelityPopover, setShowFidelityPopover] = useState(false);
  const [stockFidelity, setStockFidelity] = useState<any | null>(null);
  const [stockFidelityLoading, setStockFidelityLoading] = useState(false);
  const [showAccountPopover, setShowAccountPopover] = useState(false);
  const [subAccounts, setSubAccounts] = useState<SubAccountsListResponse | null>(null);
  const [subAccountsLoading, setSubAccountsLoading] = useState(false);
  const [newSubLabel, setNewSubLabel] = useState('');
  const [newSubCash, setNewSubCash] = useState(1_000_000);
  const [showBreadthPopover, setShowBreadthPopover] = useState(false);
  const [simBreadth, setSimBreadth] = useState<SimMarketBreadthResponse | null>(null);
  const [simBreadthLoading, setSimBreadthLoading] = useState(false);
  const [showIndPopover, setShowIndPopover] = useState(false);
  const [showAlertPopover, setShowAlertPopover] = useState(false);
  const [showBacktestModal, setShowBacktestModal] = useState(false);
  const [backtestInitialMode, setBacktestInitialMode] = useState<BacktestLabMode>('single');
  const [marketInitialTab, setMarketInitialTab] = useState<MarketTab>('watchlist');
  const [showTrainerModal, setShowTrainerModal] = useState(false);
  const [showGuideModal, setShowGuideModal] = useState(false);
  const [showProLabModal, setShowProLabModal] = useState(false);
  const [proLabTab, setProLabTab] = useState<ProLabTab>('kline-audit');
  const [proLabQuantSub, setProLabQuantSub] = useState<ProLabQuantSub>('alpha');
  const [quickSimBusy, setQuickSimBusy] = useState(false);
  const [multiDayDebrief, setMultiDayDebrief] = useState<SimulateDaysResponse | null>(null);
  const [showMultiDayDebrief, setShowMultiDayDebrief] = useState(false);
  const [inspectedFill, setInspectedFill] = useState<{ fill: FillRecord; order?: OrderRecord } | null>(null);
  const [activeCampaign, setActiveCampaign] = useState<KlineCampaignResponse | null>(null);
  const [liveSurveillance, setLiveSurveillance] = useState<SurveillanceStatusResponse | null>(null);
  const [homeIndexSym, setHomeIndexSym] = useState<string>('sh000001');
  const [searchLoading, setSearchLoading] = useState(false);
  const [alertOp, setAlertOp] = useState<AlertMetric>('PRICE_GTE');
  const [alertPriceStr, setAlertPriceStr] = useState('');
  const [alertOneShot, setAlertOneShot] = useState(true);
  const [alertOnlyCur, setAlertOnlyCur] = useState(false);
  const [serverAlerts, setServerAlerts] = useState<AlertRuleRecord[]>([]);
  const seenServerAlertHitsRef = useRef<Record<string, number>>({});
  const alertsBootstrappedRef = useRef(false);
  const [priceAlerts, setPriceAlerts] = useState<PriceAlertItem[]>(() => {
    try {
      const raw = localStorage.getItem('ths_sim_price_alerts_v1');
      return raw ? (JSON.parse(raw) as PriceAlertItem[]) : [];
    } catch {
      return [];
    }
  });
  const [showMA, setShowMA] = useState(true);
  const [showBOLL, setShowBOLL] = useState(false);
  const [showMainForceLines, setShowMainForceLines] = useState(true);
  const [showChipOverlay, setShowChipOverlay] = useState(false);
  const [chipAsOfDate, setChipAsOfDate] = useState<string | null>(null);
  const [chipProfile, setChipProfile] = useState<ChipProfileResponse | null>(null);
  const [showBenchOverlay, setShowBenchOverlay] = useState(false);
  const [customBenchSym, setCustomBenchSym] = useState<string | null>(null);
  const [benchIntraday, setBenchIntraday] = useState<{
    symbol: string;
    name: string;
    prevClose: number;
    points: IntradayPoint[];
  } | null>(null);
  const [peerKlineOverlay, setPeerKlineOverlay] = useState<{
    symbol: string;
    name: string;
    bars: KlineBar[];
  } | null>(null);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const soundEnabledRef = useRef(true);
  soundEnabledRef.current = soundEnabled;
  const prevFillIdRef = useRef<string>('');
  const [subIndicator, setSubIndicator] = useState<SubIndicator>('VOL');
  const [drawTool, setDrawTool] = useState<DrawTool>('cursor');
  const [clearDrawSeq, setClearDrawSeq] = useState(0);
  const [forcedSide, setForcedSide] = useState<{ side: Side; seq: number } | null>(null);
  const [hoveredBar, setHoveredBar] = useState<HoveredBarInfo | null>(null);
  const [tradeDockOpen, setTradeDockOpen] = useState(true);
  const [rightDrawerOpen, setRightDrawerOpen] = useState(true);
  const [rightDrawerTab, setRightDrawerTab] = useState<RightDrawerTab>('pankou');
  const [blotterTab, setBlotterTab] = useState<DockTab>('positions');

  const [pickedPrice, setPickedPrice] = useState<{ price: number; side?: Side; seq: number } | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [showSearch, setShowSearch] = useState(false);
  const [showCmdPalette, setShowCmdPalette] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [resetCashInput, setResetCashInput] = useState('1000000');
  const [exemptMinComm, setExemptMinComm] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const activeSymbolRef = useRef(activeSymbol);
  activeSymbolRef.current = activeSymbol;
  const watchlistRef = useRef(watchlist);
  watchlistRef.current = watchlist;
  const handleSelectStockRef = useRef<(sym: string) => void>(() => {});

  const notify = useCallback((msg: string, level: 'ok' | 'warn' | 'err' = 'ok') => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [{ id, msg, level }, ...prev].slice(0, 4));
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4200);
  }, []);

  const loadChartData = useCallback(async (sym: string, tab: ChartTab) => {
    try {
      if (tab === 'intraday') {
        const res = await api.getIntraday(sym);
        setIntraday(res.points);
      } else if (tab === '5d') {
        const res = await api.getIntraday5D(sym);
        setIntraday5d(res);
      } else {
        const res = await api.getKlines(sym, tab);
        setKlines(res.bars);
      }
    } catch {
      // ignore transient errors
    }
  }, []);

  // WebSocket live connection
  useEffect(() => {
    let alive = true;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (!alive) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${proto}//${window.location.host}/ws/stream`);
      wsRef.current = ws;

      ws.onmessage = (ev) => {
        try {
          const data = JSON.parse(ev.data);
          if (data.type === 'init') {
            setStatus(data.status);
            setWatchlist(data.watchlist || []);
            if (data.indices) setIndices(data.indices);
            if (data.status?.active_symbol) setActiveSymbol(data.status.active_symbol);
            if (data.orderbook) setOrderbook(data.orderbook);
            if (data.ticks) setTicks(data.ticks);
            if (data.intraday) setIntraday(data.intraday);
            if (data.account) setAccount(data.account);
            if (data.orders) setOrders(data.orders);
            if (data.fills) {
              setFills(data.fills);
              const latestId = data.fills[0]?.fill_id || '';
              if (latestId && prevFillIdRef.current && latestId !== prevFillIdRef.current && soundEnabledRef.current) {
                playTradeChime('fill');
              }
              if (latestId) prevFillIdRef.current = latestId;
            }
            if (data.model_logs) setModelLogs(data.model_logs);
            if (data.algo_tasks) setAlgoTasks(data.algo_tasks);
            if (data.arena) setArena(data.arena);
          } else if (data.type === 'tick_frame') {
            setStatus((prev) =>
              prev
                ? {
                    ...prev,
                    mode: data.mode,
                    paused: data.paused,
                    speed: data.speed,
                    latency_ms: data.latency_ms,
                    price_cage_enabled: data.price_cage_enabled,
                    live_connected: data.live_connected,
                    demo_bot_enabled: data.demo_bot_enabled,
                    active_symbol: data.active_symbol,
                  }
                : prev,
            );
            if (data.watchlist) setWatchlist(data.watchlist);
            if (data.indices) setIndices(data.indices);
            if (data.orderbook && data.orderbook.symbol === activeSymbolRef.current) {
              setOrderbook(data.orderbook);
            }
            if (data.ticks && data.active_symbol === activeSymbolRef.current) {
              setTicks(data.ticks);
            }
            if (data.intraday_tail && data.active_symbol === activeSymbolRef.current) {
              setIntraday((prev) => {
                if (!prev.length) return [data.intraday_tail];
                const last = prev[prev.length - 1];
                if (last.time_str === data.intraday_tail.time_str) {
                  const next = prev.slice();
                  next[next.length - 1] = data.intraday_tail;
                  return next;
                }
                return [...prev.slice(-241), data.intraday_tail];
              });
            }
            if (data.account) setAccount(data.account);
            if (data.orders) setOrders(data.orders);
            if (data.fills) {
              setFills(data.fills);
              const latestId = data.fills[0]?.fill_id || '';
              if (latestId && prevFillIdRef.current && latestId !== prevFillIdRef.current && soundEnabledRef.current) {
                playTradeChime('fill');
              }
              if (latestId) prevFillIdRef.current = latestId;
            }
            if (data.model_logs) setModelLogs(data.model_logs);
            if (data.algo_tasks) setAlgoTasks(data.algo_tasks);
            if (data.arena) setArena(data.arena);
          } else if (data.type === 'symbol_switched') {
            setActiveSymbol(data.active_symbol);
            if (data.orderbook) setOrderbook(data.orderbook);
            if (data.ticks) setTicks(data.ticks);
            if (data.intraday) setIntraday(data.intraday);
          }
        } catch {
          // ignore
        }
      };

      ws.onclose = () => {
        if (alive) reconnectTimer = setTimeout(connect, 1500);
      };
    };

    connect();
    return () => {
      alive = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, []);

  useEffect(() => {
    loadChartData(activeSymbol, chartTab);
    if (dualChart) {
      loadChartData(activeSymbol, 'intraday');
      loadChartData(activeSymbol, dualKlineTab);
    }
  }, [activeSymbol, chartTab, dualChart, dualKlineTab, status?.mode, loadChartData]);

  useEffect(() => {
    if (chartTab === 'intraday' && !dualChart) return;
    const targetPeriod = dualChart ? dualKlineTab : chartTab;
    const t = setInterval(() => loadChartData(activeSymbol, targetPeriod), 4000);
    return () => clearInterval(t);
  }, [activeSymbol, chartTab, dualChart, dualKlineTab, loadChartData]);

  // Fetch matching A-share board benchmark index OR chosen peer stock overlay (both Intraday & Daily K-Line!)
  useEffect(() => {
    if (!showBenchOverlay) {
      setPeerKlineOverlay(null);
      return;
    }
    let alive = true;
    const symLow = activeSymbol.toLowerCase();
    const autoBenchSym = symLow.startsWith('sh688')
      ? 'sh000688'
      : symLow.startsWith('sz300') || symLow.startsWith('sz301')
        ? 'sz399006'
        : symLow.startsWith('sz')
          ? 'sz399001'
          : 'sh000001';
    const benchSym = customBenchSym || autoBenchSym;
    const fallbackName: Record<string, string> = {
      sh000001: '上证指数',
      sz399001: '深证成指',
      sz399006: '创业板指',
      sh000688: '科创50',
      sh000300: '沪深300',
      bj899050: '北证50',
    };
    const isIndexSym = benchSym in fallbackName;
    const watchItem = watchlistRef.current.find((w) => w.symbol === benchSym);
    const peerLabel = watchItem?.name || fallbackName[benchSym] || benchSym;

    const fetchBench = () => {
      if (isIndexSym) {
        api
          .getIndexIntraday(benchSym)
          .then((res) => {
            if (!alive) return;
            const pts = res.points || [];
            const pc = Number(res.meta?.prev_close) || (pts[0]?.price ?? 0);
            if (pts.length > 0 && pc > 0) {
              setBenchIntraday({
                symbol: benchSym,
                name: res.meta?.name || fallbackName[benchSym] || '上证指数',
                prevClose: pc,
                points: pts,
              });
            }
          })
          .catch(() => {});
        setPeerKlineOverlay(null);
      } else {
        // Peer stock overlay: supports BOTH Intraday and Daily K-line normalized % comparison!
        api
          .getIntraday(benchSym)
          .then((res) => {
            if (!alive) return;
            const pts = res.points || [];
            const pc = Number(watchItem?.prev_close) || (pts[0]?.price ?? 0);
            if (pts.length > 0 && pc > 0) {
              setBenchIntraday({
                symbol: benchSym,
                name: peerLabel,
                prevClose: pc,
                points: pts,
              });
            }
          })
          .catch(() => {});
        api
          .getKlines(benchSym, '1d')
          .then((res) => {
            if (!alive) return;
            if (res.bars && res.bars.length >= 2) {
              setPeerKlineOverlay({ symbol: benchSym, name: peerLabel, bars: res.bars });
            }
          })
          .catch(() => {});
      }
    };
    fetchBench();
    const timer = setInterval(fetchBench, 30000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [showBenchOverlay, activeSymbol, customBenchSym]);

  // Persist and evaluate live custom Price Alerts across all watchlist symbols!
  useEffect(() => {
    try {
      localStorage.setItem('ths_sim_price_alerts_v1', JSON.stringify(priceAlerts));
    } catch {
      // ignore storage quota
    }
  }, [priceAlerts]);

  useEffect(() => {
    if (!priceAlerts.some((a) => !a.triggered)) return;
    const priceBySym = new Map<string, number>();
    for (const w of watchlist) priceBySym.set(w.symbol, w.last_price);
    if (orderbook && orderbook.last_price > 0) priceBySym.set(orderbook.symbol, orderbook.last_price);

    const hitIds: string[] = [];
    for (const a of priceAlerts) {
      if (a.triggered) continue;
      const lp = priceBySym.get(a.symbol);
      if (!lp || lp <= 0) continue;
      if ((a.op === 'GTE' && lp >= a.price) || (a.op === 'LTE' && lp <= a.price)) {
        hitIds.push(a.id);
        notify(
          `🔔 价格预警触发：${a.name}(${a.symbol.slice(2)}) 现价 ¥${lp.toFixed(2)} ${a.op === 'GTE' ? '涨破' : '跌破'} ¥${a.price.toFixed(2)}`,
          'warn',
        );
        if (soundEnabledRef.current) playTradeChime('alert');
      }
    }
    if (hitIds.length > 0) {
      setPriceAlerts((prev) => prev.map((a) => (hitIds.includes(a.id) ? { ...a, triggered: true } : a)));
    }
  }, [orderbook?.last_price, watchlist]);

  const fmtServerAlertCond = useCallback((metric: AlertMetric, threshold: number) => {
    switch (metric) {
      case 'PRICE_GTE':
        return `现价 ≥ ¥${threshold.toFixed(2)}`;
      case 'PRICE_LTE':
        return `现价 ≤ ¥${threshold.toFixed(2)}`;
      case 'CHANGE_PCT_GTE':
        return `涨幅 ≥ +${threshold.toFixed(1)}%`;
      case 'CHANGE_PCT_LTE':
        return `跌幅 ≤ ${threshold.toFixed(1)}%`;
      case 'OBI_L5_GTE':
        return `L5买压 ≥ ${threshold.toFixed(2)}`;
      case 'OBI_L5_LTE':
        return `L5卖压 ≤ ${threshold.toFixed(2)}`;
      case 'VPIN_GTE':
        return `VPIN毒性 ≥ ${threshold.toFixed(2)}`;
      case 'LIMIT_UP_SEAL':
        return '触及涨停封板';
      case 'LIMIT_DOWN_SEAL':
        return '触及跌停封板';
      default:
        return `${metric} ${threshold}`;
    }
  }, []);

  // Continuous background sync of server-side multi-factor alerts -> live toast + audio chime on trigger!
  useEffect(() => {
    let alive = true;
    const syncAlerts = async () => {
      try {
        const ls = await api.listAlerts();
        if (!alive) return;
        const rows = ls.alerts || [];
        setServerAlerts(rows);
        if (!alertsBootstrappedRef.current) {
          const initMap: Record<string, number> = {};
          for (const r of rows) initMap[r.alert_id] = r.trigger_count || 0;
          seenServerAlertHitsRef.current = initMap;
          alertsBootstrappedRef.current = true;
          return;
        }
        let anyNewHit = false;
        for (const r of rows) {
          const prevCnt = seenServerAlertHitsRef.current[r.alert_id] ?? 0;
          const curCnt = r.trigger_count || 0;
          if (curCnt > prevCnt) {
            anyNewHit = true;
            notify(
              `🔔 服务端预警触发：${r.name} ${fmtServerAlertCond(r.metric, r.threshold)}`,
              'warn',
            );
          }
          seenServerAlertHitsRef.current[r.alert_id] = curCnt;
        }
        if (anyNewHit && soundEnabledRef.current) {
          playTradeChime('alert');
        }
      } catch {
        /* ignore transient poll error */
      }
    };
    syncAlerts();
    const timer = window.setInterval(syncAlerts, 6000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [fmtServerAlertCond, notify]);

  useEffect(() => {
    setChipAsOfDate(null);
    setAlertPriceStr('');
  }, [activeSymbol]);

  useEffect(() => {
    if (!showChipOverlay) return;
    let alive = true;
    api
      .getChipProfile(activeSymbol, 44, chipAsOfDate || undefined)
      .then((res) => {
        if (alive) setChipProfile(res);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [showChipOverlay, activeSymbol, chipAsOfDate, account?.trading_day, klines.length]);

  // Global trading keyboard shortcuts (F1 Buy / F2 Sell / D toggle 分时↔日K / ? Guide / Esc close)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toUpperCase();
      const inInput = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target as HTMLElement | null)?.isContentEditable;
      if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        setShowCmdPalette((v) => !v);
        return;
      }
      if (e.key === 'F1') {
        e.preventDefault();
        setPageView('trade');
        setTradeDockOpen(true);
        setForcedSide({ side: 'BUY', seq: Date.now() });
      } else if (e.key === 'F2') {
        e.preventDefault();
        setPageView('trade');
        setTradeDockOpen(true);
        setForcedSide({ side: 'SELL', seq: Date.now() });
      } else if (e.key === 'Escape') {
        setDrawTool('cursor');
        setShowIndPopover(false);
        setShowSimPopover(false);
        setShowFidelityPopover(false);
        setShowAccountPopover(false);
        setShowBreadthPopover(false);
        setShowAlertPopover(false);
        setShowBacktestModal(false);
        setShowGuideModal(false);
        setShowWatchlistFlyout(false);
        setShowCmdPalette(false);
      } else if (!inInput && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (e.key === '?') {
          e.preventDefault();
          setShowGuideModal((v) => !v);
        } else if (e.key === 'd' || e.key === 'D') {
          setPageView('trade');
          setChartTab((cur) => (cur === 'intraday' ? '1d' : 'intraday'));
        } else if (e.key === '[' || e.key === ']') {
          const list = watchlistRef.current;
          if (list.length > 1) {
            e.preventDefault();
            const curI = Math.max(0, list.findIndex((w) => w.symbol === activeSymbolRef.current));
            const nextI = (curI + (e.key === ']' ? 1 : list.length - 1)) % list.length;
            handleSelectStockRef.current(list[nextI].symbol);
          }
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (!searchQuery.trim()) {
      setSearchResults([]);
      setSearchLoading(false);
      return;
    }
    setSearchLoading(true);
    const t = setTimeout(async () => {
      try {
        const res = await api.searchStocks(searchQuery.trim());
        setSearchResults(res.results);
      } catch {
        setSearchResults([]);
      } finally {
        setSearchLoading(false);
      }
    }, 160);
    return () => clearTimeout(t);
  }, [searchQuery]);

  const handleSelectSymbol = async (sym: string) => {
    setActiveSymbol(sym);
    setHoveredBar(null);
    setShowSearch(false);
    setShowWatchlistFlyout(false);
    setSearchQuery('');
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: 'subscribe', symbol: sym }));
    } else {
      await api.selectStock(sym);
    }
    loadChartData(sym, chartTab);
  };
  handleSelectStockRef.current = handleSelectSymbol;

  const handleOpenStock = async (sym: string, focusModel = false) => {
    const inWatchlist = watchlist.some((w) => w.symbol === sym || w.code === sym);
    if (!inWatchlist) {
      try {
        const added = await api.addAndSelectStock(sym);
        const normSym = added?.meta?.symbol || sym;
        await handleSelectSymbol(normSym);
      } catch (e: any) {
        notify(`载入股票 ${sym} 失败：${e?.message || e}`, 'err');
        return;
      }
    } else {
      await handleSelectSymbol(sym);
    }
    setPageView('trade');
    setTradeDockOpen(true);
    setRightDrawerOpen(true);
    if (focusModel) {
      setRightDrawerTab('model');
      setBlotterTab('model');
    } else {
      setRightDrawerTab('pankou');
    }
  };

  const handleAddSearchStock = async (sym: string) => {
    try {
      const added = await api.addAndSelectStock(sym);
      const normSym = added?.meta?.symbol || sym;
      await handleSelectSymbol(normSym);
      setPageView('trade');
      setTradeDockOpen(true);
      setRightDrawerOpen(true);
      setRightDrawerTab('pankou');
      notify(`已载入 ${added?.meta?.name || normSym} (${normSym.slice(2)}) 并切换至盘口交易页`, 'ok');
    } catch (e: any) {
      notify(`载入股票失败：${e?.message || e}`, 'err');
    }
  };

  const handleSearchEnter = async () => {
    const q = searchQuery.trim();
    if (!q) return;
    if (searchResults.length > 0) {
      await handleAddSearchStock(searchResults[0].symbol);
      return;
    }
    if (/^(sh|sz|bj)?\d{6}$/i.test(q)) {
      await handleAddSearchStock(q.toLowerCase());
      return;
    }
    try {
      const res = await api.searchStocks(q);
      if (res.results.length > 0) {
        await handleAddSearchStock(res.results[0].symbol);
        return;
      }
    } catch {
      // fall through
    }
    notify(`未找到匹配「${q}」的 A 股标的`, 'warn');
  };

  const handleControl = async (patch: Parameters<typeof api.simControl>[0], toastMsg?: string) => {
    try {
      const next = await api.simControl({ symbol: activeSymbol, ...patch });
      setStatus(next);
      if (toastMsg) notify(toastMsg, 'warn');
    } catch (e: any) {
      notify(`操作失败：${e?.message || e}`, 'err');
    }
  };

  const handleAdvanceDay = async () => {
    try {
      const res = await api.advanceTradingDay(true);
      setAccount(res.account);
      setStatus((prev) => (prev ? { ...prev, trading_day: res.trading_day } : prev));
      loadChartData(activeSymbol, chartTab);
      api.getKlineCampaign(activeSymbol).then(setActiveCampaign).catch(() => {});
      notify(`已切换至第 ${res.trading_day} 交易日，昨日买入持仓已解除 T+1 锁定（当日日K已按主力剧本完整收盘）`, 'ok');
    } catch (e: any) {
      notify(`切日失败：${e?.message || e}`, 'err');
    }
  };

  const handleSimulateDaysDone = useCallback(
    (days: number, tradingDayAfter: number, summary: string) => {
      setStatus((prev) => (prev ? { ...prev, trading_day: tradingDayAfter } : prev));
      setChartTab((prev) => (prev === 'intraday' ? '1d' : prev));
      loadChartData(activeSymbol, chartTab === 'intraday' ? '1d' : chartTab);
      api.getKlineCampaign(activeSymbol).then(setActiveCampaign).catch(() => {});
      api.getStatus().then((st) => setStatus(st)).catch(() => {});
      notify(`已完成全市场连演 +${days} 日（当前第 ${tradingDayAfter} 交易日）：${summary}`, 'ok');
    },
    [activeSymbol, chartTab, loadChartData, notify],
  );

  const handleQuickSimulateDays = async (days: number, customSymbols: string[] = []) => {
    if (quickSimBusy) return;
    setQuickSimBusy(true);
    try {
      const res = await api.simulateDays(days, customSymbols, true);
      setMultiDayDebrief(res);
      setShowMultiDayDebrief(true);
      handleSimulateDaysDone(days, res.trading_day_after, res.summary);
    } catch (e: any) {
      notify(`连演失败：${e?.message || e}`, 'err');
    } finally {
      setQuickSimBusy(false);
    }
  };

  const openProLab = (tab: ProLabTab, quantSub?: ProLabQuantSub) => {
    setProLabTab(tab);
    if (quantSub) setProLabQuantSub(quantSub);
    setShowProLabModal(true);
    setShowGuideModal(false);
    setShowSimPopover(false);
  };

  useEffect(() => {
    let alive = true;
    const refreshBadges = () => {
      api.getKlineCampaign(activeSymbol).then((c) => {
        if (alive) setActiveCampaign(c);
      }).catch(() => {});
      api.getSurveillance().then((s) => {
        if (alive) setLiveSurveillance(s);
      }).catch(() => {});
    };
    refreshBadges();
    const timer = setInterval(refreshBadges, 6000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [activeSymbol]);

  const handleResetAccount = async () => {
    const val = parseFloat(resetCashInput);
    if (!Number.isFinite(val) || val < 10000) {
      notify('初始资金不得低于 10,000 元', 'err');
      return;
    }
    try {
      const snap = await api.resetAccount(val, exemptMinComm ? 0 : 5);
      setAccount(snap);
      setResetModalOpen(false);
      notify(`模拟账户已重置，初始本金 ¥${val.toLocaleString('zh-CN')}`, 'ok');
    } catch (e: any) {
      notify(`重置失败：${e?.message || e}`, 'err');
    }
  };

  const handleToggleDemoBot = async (enabled: boolean) => {
    await api.toggleDemoBot(enabled, activeSymbol);
    setStatus((prev) => (prev ? { ...prev, demo_bot_enabled: enabled } : prev));
    notify(
      enabled
        ? `已启动盘口感知 AI 演示机器人（标的: ${activeSymbol.slice(2)}）`
        : '已停止 AI 演示机器人',
      enabled ? 'ok' : 'warn',
    );
  };

  const handleAimeCommand = async (raw: string) => {
    const text = raw.trim();
    if (/^\d{6}$/.test(text)) {
      await handleAddSearchStock(text);
      return;
    }
    if (text.includes('集合竞价') || text.includes('竞价')) {
      setPageView('trade');
      const target = text.includes('收盘') ? 'CLOSE_AUCTION' : text.includes('锁') ? 'OPEN_AUCTION_LOCKED' : 'OPEN_AUCTION';
      await handleControl({ mode: 'SIM', jump_session: target }, `已跳转至真实集合竞价时段 (${target})`);
      return;
    }
    if (text.includes('盘后')) {
      setPageView('trade');
      await handleControl({ mode: 'SIM', jump_session: 'AFTER_HOURS' }, '已跳至 15:05 科创板/创业板盘后固定价格交易时段');
      return;
    }
    if (text.includes('连演') || text.includes('推演')) {
      setPageView('trade');
      const m = text.match(/(\d+)/);
      const d = m ? Math.max(1, Math.min(60, parseInt(m[1], 10))) : 5;
      await handleQuickSimulateDays(d);
      return;
    }
    if (text.includes('主力') || text.includes('压单') || text.includes('画线')) {
      setPageView('trade');
      setRightDrawerOpen(true);
      setRightDrawerTab('zhuli');
      return;
    }
    if (text.includes('监管') || text.includes('两融') || text.includes('做空')) {
      setPageView('trade');
      setRightDrawerOpen(true);
      setRightDrawerTab('jianguan');
      return;
    }
    if (text.includes('拟真') || text.includes('自愈') || text.includes('体检')) {
      openProLab('realism');
      return;
    }
    if (text.includes('涨停') || text.includes('拉板')) {
      setPageView('trade');
      await handleControl({ mode: 'SIM', scenario: 'RALLY_LIMIT_UP' }, '🔥 游资点火拉涨停封板！请观察卖盘清空后的排板效果');
      return;
    }
    if (text.includes('跌停') || text.includes('核按钮')) {
      setPageView('trade');
      await handleControl({ mode: 'SIM', scenario: 'CRASH_LIMIT_DOWN' }, '💥 核按钮砸跌停封死！买盘归零无法直接卖出');
      return;
    }
    if (text.includes('稀薄') || text.includes('枯竭')) {
      setPageView('trade');
      await handleControl({ mode: 'SIM', liquidity_profile: text.includes('枯竭') ? 'CRISIS' : 'THIN' }, '已切换至低流动性盘口深度，大单极易扫穿！');
      return;
    }
    if (text.includes('财务') || text.includes('财报') || text.toLowerCase().includes('f10')) {
      setPageView('trade');
      setRightDrawerOpen(true);
      setRightDrawerTab('caiwu');
      return;
    }
    if (text.includes('实盘')) {
      setPageView('trade');
      await handleControl({ mode: 'LIVE' }, '已切换至腾讯/新浪实盘五档盘口模式');
      return;
    }
    if (text.includes('机器人') || text.includes('模型')) {
      await handleToggleDemoBot(!status?.demo_bot_enabled);
      return;
    }
    if (text.includes('次日') || text.includes('T+1')) {
      await handleAdvanceDay();
      return;
    }
    // Search matching stock by name or code
    const matched = watchlist.find((w) => text.includes(w.name) || text.includes(w.code));
    if (matched) {
      await handleOpenStock(matched.symbol);
      return;
    }
    try {
      const res = await api.searchStocks(text);
      if (res.results.length > 0) {
        await handleAddSearchStock(res.results[0].symbol);
        return;
      }
    } catch {
      // fall through
    }
    notify(`未识别指令「${text}」，可输入 6 位代码、股票名、拉涨停、核按钮、切稀薄、切实盘或启动机器人`, 'warn');
  };

  const handleModifyOrder = async (orderId: string, newPrice: number) => {
    try {
      const rec = await api.replaceOrder(orderId, newPrice);
      notify(`图表改价成功 → ¥${rec.price.toFixed(2)}（${rec.status === 'FILLED' ? '立即成交' : `新单 ${rec.order_id}`}）`, 'ok');
      if (soundEnabled) playTradeChime('fill');
    } catch (e: any) {
      notify(`改价失败: ${e?.message || e}`, 'err');
    }
  };

  const handleModifyAlgo = async (taskId: string, newPrice: number) => {
    try {
      const rec = await api.modifyAlgoTask(taskId, newPrice);
      setAlgoTasks((prev) => prev.map((t) => (t.task_id === rec.task_id ? rec : t)));
      const tag = rec.oco_group_id ? (rec.trigger_op === 'GTE' ? 'OCO止盈' : 'OCO止损') : rec.kind === 'TRAILING_STOP' ? '移动止损' : '条件单';
      notify(`🎯 图表拖拽改${tag}成功 → ¥${(rec.trigger_price ?? newPrice).toFixed(2)}`, 'ok');
      if (soundEnabled) playTradeChime('fill');
    } catch (e: any) {
      notify(`修改触发价失败: ${e?.message || e}`, 'err');
    }
  };

  const handleQuickConditional = async (price: number, side: 'BUY' | 'SELL', op: 'GTE' | 'LTE') => {
    try {
      const pos = account?.positions.find((p) => p.symbol === activeSymbol);
      const qty = side === 'SELL' && pos && pos.total_qty > 0 ? pos.total_qty : activeSymbol.startsWith('sh688') ? 200 : 200;
      const rec = await api.createConditionalOrder({
        symbol: activeSymbol,
        side,
        trigger_op: op,
        trigger_price: price,
        quantity: qty,
        order_type: 'MARKET_IOC',
        note: `图表右键快捷${op === 'GTE' ? '止盈' : '止损'}单`,
      });
      setAlgoTasks((prev) => [rec, ...prev.filter((t) => t.task_id !== rec.task_id)]);
      setTradeDockOpen(true);
      setBlotterTab('algo');
      notify(
        `${op === 'GTE' ? '🎯 已设图上止盈条件单' : '🛡️ 已设图上止损条件单'}：${stockName} ${op === 'GTE' ? '≥' : '≤'} ¥${price.toFixed(2)} (${Math.floor(qty / 100)}手，可直接拖拽图线调价)`,
        'ok',
      );
    } catch (e: any) {
      notify(`快捷条件单创建失败: ${e?.message || e}`, 'err');
    }
  };

  const handleRemoveWatchlist = async (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    try {
      const res = await api.removeWatchlistStock(sym);
      notify(`已从自选移出 ${name} (${sym.slice(2)})`, 'ok');
      if (res.active_symbol && res.active_symbol !== activeSymbol) {
        setActiveSymbol(res.active_symbol);
      }
    } catch (err: any) {
      notify(`移出自选失败: ${err?.message || err}`, 'err');
    }
  };

  const activeWatch = watchlist.find((w) => w.symbol === activeSymbol);
  const stockName = activeWatch?.name || activeSymbol;
  const boardLabel = activeWatch ? BOARD_LABEL[activeWatch.board] || activeWatch.board : '';
  const mode: MarketMode = status?.mode || 'SIM';
  const curProfile: LiquidityProfile = orderbook?.liquidity_profile || 'NORMAL';

  /** Shared Pixel-Exact Single-Row 10jqka Header */
  const renderHeader = (fullBleed: boolean) => (
    <header className={`jqka-header-wrap ${fullBleed ? 'compact' : ''}`}>
      <div className={`jqka-header ${fullBleed ? 'full-bleed' : ''}`}>
        <div className="jqka-header-left">
          <div className="jqka-logo" onClick={() => setPageView('home')}>
            <ThsLogoSvg />
            <span className="jqka-logo-text">同花顺</span>
          </div>

          <nav className="jqka-nav">
            <button
              className={`jqka-nav-btn ${pageView === 'home' ? 'active' : ''}`}
              onClick={() => setPageView('home')}
            >
              首页
            </button>
            <button
              className={`jqka-nav-btn ${pageView === 'market' ? 'active' : ''}`}
              onClick={() => setPageView('market')}
            >
              行情
            </button>
            <button
              className={`jqka-nav-btn ${pageView === 'trade' && mode === 'SIM' && blotterTab !== 'model' ? 'active' : ''}`}
              onClick={() => {
                setPageView('trade');
                if (blotterTab === 'model') setBlotterTab('positions');
                if (mode !== 'SIM') handleControl({ mode: 'SIM' }, '已切换至【仿真微观撮合盘】');
              }}
            >
              仿真盘
            </button>
            <button
              className={`jqka-nav-btn ${pageView === 'trade' && mode === 'LIVE' && blotterTab !== 'model' ? 'active' : ''}`}
              onClick={() => {
                setPageView('trade');
                if (blotterTab === 'model') setBlotterTab('positions');
                if (mode !== 'LIVE') handleControl({ mode: 'LIVE' }, '已切换至【实盘五档盘口】');
              }}
            >
              实盘五档
            </button>
            <button
              className={`jqka-nav-btn ${pageView === 'trade' && blotterTab === 'model' ? 'active' : ''}`}
              onClick={() => {
                setPageView('trade');
                setTradeDockOpen(true);
                setBlotterTab('model');
                setRightDrawerOpen(true);
                setRightDrawerTab('model');
              }}
            >
              AI竞技场
            </button>
            <button
              className={`jqka-nav-btn ${showProLabModal ? 'active' : ''}`}
              onClick={() => openProLab('kline-audit')}
              title="打开全市场26股主力K线审计、主线轮动、6支柱实盘拟真评分、短线精灵雷达、监管压测与盘口回放控制台"
            >
              主力/拟真台
            </button>
          </nav>
        </div>

        {/* Center Search (Enter-Supported) + Honest Feature Directory Entry */}
        <div className="jqka-search-cluster">
          <div className="search-wrap">
            <Search size={15} className="search-icon" />
            <input
              className="search-input"
              placeholder="搜代码/简称"
              value={searchQuery}
              onFocus={() => setShowSearch(true)}
              onBlur={() => setTimeout(() => setShowSearch(false), 220)}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setShowSearch(true);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  handleSearchEnter();
                }
              }}
            />
            {showSearch && searchQuery.trim() && (
              <div className="search-dropdown">
                {searchLoading && searchResults.length === 0 ? (
                  <div style={{ padding: '10px 12px', fontSize: 12, color: '#888' }}>正在检索全市场 A 股...</div>
                ) : searchResults.length === 0 ? (
                  <div
                    className="search-item"
                    onMouseDown={() => handleSearchEnter()}
                  >
                    <span style={{ fontSize: 12, color: '#555' }}>
                      {/^(sh|sz|bj)?\d{6}$/i.test(searchQuery.trim())
                        ? `按回车或点击直接载入代码 ${searchQuery.trim()}`
                        : `未匹配「${searchQuery.trim()}」`}
                    </span>
                  </div>
                ) : (
                  searchResults.map((item) => (
                    <div
                      key={item.symbol}
                      className="search-item"
                      onMouseDown={() => handleAddSearchStock(item.symbol)}
                    >
                      <div>
                        <b style={{ color: '#222222' }}>{item.name}</b>
                        <span className="mono muted" style={{ marginLeft: 6 }}>
                          {item.code}
                        </span>
                      </div>
                      <span className="tag-mini tag-board">{item.market}</span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>

          <button
            className="ctrl-btn"
            style={{ height: 30, padding: '0 8px', borderRadius: 15, fontSize: 12, fontWeight: 600, gap: 4 }}
            title="打开全部功能直达导航面板（每个功能均可一键进入）"
            onClick={() => setShowGuideModal(true)}
          >
            <Compass size={13} color="#ff2436" />
            功能导览
          </button>
          <button
            className="ctrl-btn mono"
            style={{ height: 30, padding: '0 8px', borderRadius: 14, fontSize: 11, fontWeight: 700, color: '#cf1322', borderColor: '#ffd6d6', background: '#fff5f5' }}
            title="全局快捷键命令面板 (Ctrl+K / ⌘K) — 秒搜全站个股与22个核心功能"
            onClick={() => setShowCmdPalette(true)}
          >
            ⌘K
          </button>
        </div>

        {/* Right 3 Exact 10jqka Action Controls + Quick Multi-Day Simulation */}
        <div className="jqka-header-right">
          <button className="jqka-text-btn" onClick={handleAdvanceDay} title="按主力剧本走完当日K线并切下一交易日（解锁T+1）">
            切次日(D{account?.trading_day || 1})
          </button>
          <button
            className="ctrl-btn danger"
            style={{ height: 28, padding: '0 8px', fontSize: 12, fontWeight: 700, borderRadius: 14 }}
            disabled={quickSimBusy}
            onClick={() => handleQuickSimulateDays(5)}
            title="全市场所有股票同步连续推演 5 个交易日（按主力画线/MA/MACD/主线轮动）"
          >
            <FastForward size={12} />
            {quickSimBusy ? '推演中' : '+5日'}
          </button>
          {multiDayDebrief && (
            <button
              className="ctrl-btn"
              style={{ height: 28, padding: '0 7px', fontSize: 11.5, fontWeight: 700, borderRadius: 14, color: '#cf1322', borderColor: '#ffa39e', background: '#fff1f0' }}
              onClick={() => setShowMultiDayDebrief((v) => !v)}
              title="展开/收起最近一次多日推演战报"
            >
              战报
            </button>
          )}
          <button
            className="jqka-btn-gray mono"
            style={showAccountPopover ? { borderColor: '#ff4d4f', background: '#fff1f0', color: '#cf1322' } : undefined}
            onClick={async () => {
              const next = !showAccountPopover;
              setShowAccountPopover(next);
              if (next) {
                setSubAccountsLoading(true);
                try {
                  const lb = await api.getSubAccountsLeaderboard();
                  setSubAccounts(lb);
                } catch {
                  // silent fallback
                } finally {
                  setSubAccountsLoading(false);
                }
              }
            }}
            title="点击展开多账户切换、资金总览与收益排行"
          >
            <Wallet size={13} style={{ flexShrink: 0, opacity: 0.85 }} />
            <span>资产 {account ? fmtMoney(account.total_equity) : '--'}</span>
            {account && (
              <span className={account.total_pnl >= 0 ? 'up' : 'down'} style={{ fontWeight: 700, fontSize: 12 }}>
                {account.total_pnl >= 0 ? '+' : ''}
                {account.total_pnl_pct.toFixed(1)}%
              </span>
            )}
            <ChevronDown size={12} style={{ opacity: 0.7 }} />
          </button>

          {showAccountPopover && (
            <div className="account-popover">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Wallet size={14} color="#ff2436" />
                  <b style={{ fontSize: 13 }}>多账户切换 & 资产总览</b>
                  {subAccounts?.active_account_id && (
                    <span
                      className="mono"
                      style={{
                        fontSize: 10.5,
                        padding: '1px 6px',
                        borderRadius: 10,
                        background: '#fff1f0',
                        color: '#cf1322',
                        border: '1px solid #ffa39e',
                      }}
                    >
                      {subAccounts.accounts.find((a) => a.is_active)?.label || subAccounts.active_account_id}
                    </span>
                  )}
                </div>
                <button
                  className="icon-btn"
                  style={{ width: 22, height: 22 }}
                  onClick={() => setShowAccountPopover(false)}
                  title="关闭"
                >
                  <X size={13} />
                </button>
              </div>

              {account && (
                <div className="account-kpi-grid mono">
                  <div className="account-kpi-card">
                    <div style={{ fontSize: 10.5, color: '#6b7280' }}>可用现金</div>
                    <div style={{ fontSize: 13, fontWeight: 700, marginTop: 2 }}>{fmtMoney(account.available_cash)}</div>
                  </div>
                  <div className="account-kpi-card">
                    <div style={{ fontSize: 10.5, color: '#6b7280' }}>持仓市值</div>
                    <div style={{ fontSize: 13, fontWeight: 700, marginTop: 2 }}>{fmtMoney(account.market_value)}</div>
                  </div>
                  <div className="account-kpi-card">
                    <div style={{ fontSize: 10.5, color: '#6b7280' }}>累计盈亏</div>
                    <div
                      className={account.total_pnl >= 0 ? 'up' : 'down'}
                      style={{ fontSize: 13, fontWeight: 700, marginTop: 2 }}
                    >
                      {account.total_pnl >= 0 ? '+' : ''}
                      {fmtMoney(account.total_pnl)} ({account.total_pnl_pct >= 0 ? '+' : ''}
                      {account.total_pnl_pct.toFixed(2)}%)
                    </div>
                  </div>
                  <div className="account-kpi-card">
                    <div style={{ fontSize: 10.5, color: '#6b7280' }}>持仓 / 交易日</div>
                    <div style={{ fontSize: 13, fontWeight: 700, marginTop: 2 }}>
                      {account.positions.length} 只 · D{account.trading_day || 1}
                    </div>
                  </div>
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <span style={{ fontSize: 11.5, fontWeight: 700, color: '#374151' }}>
                  🏆 隔离子账户收益排行 ({subAccounts?.accounts.length || 1})
                </span>
                <button
                  className="ctrl-btn"
                  style={{ height: 22, padding: '0 6px', fontSize: 11 }}
                  disabled={subAccountsLoading}
                  onClick={async () => {
                    setSubAccountsLoading(true);
                    try {
                      setSubAccounts(await api.getSubAccountsLeaderboard());
                    } finally {
                      setSubAccountsLoading(false);
                    }
                  }}
                >
                  <RefreshCw size={11} /> 刷新
                </button>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 5, maxHeight: 175, overflowY: 'auto', marginBottom: 10 }}>
                {subAccountsLoading && !subAccounts && (
                  <div style={{ fontSize: 11.5, color: '#888', textAlign: 'center', padding: '12px 0' }}>
                    正在拉取子账户排行...
                  </div>
                )}
                {(subAccounts?.accounts || []).map((acc, idx) => (
                  <div key={acc.account_id} className={`account-list-row ${acc.is_active ? 'active' : ''}`}>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                        <span
                          className="mono"
                          style={{
                            fontSize: 10.5,
                            fontWeight: 700,
                            color: idx === 0 ? '#d46b08' : '#6b7280',
                          }}
                        >
                          #{idx + 1}
                        </span>
                        <b style={{ fontSize: 12, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {acc.label || acc.account_id}
                        </b>
                        {acc.is_active && (
                          <span
                            style={{
                              fontSize: 10,
                              padding: '0 5px',
                              borderRadius: 8,
                              background: '#ff4d4f',
                              color: '#fff',
                              fontWeight: 700,
                            }}
                          >
                            当前
                          </span>
                        )}
                      </div>
                      <div className="mono" style={{ fontSize: 10.5, color: '#6b7280', marginTop: 2 }}>
                        权益 {fmtMoney(acc.total_equity)} ·{' '}
                        <span className={acc.total_pnl >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          {acc.total_pnl_pct >= 0 ? '+' : ''}
                          {acc.total_pnl_pct.toFixed(2)}%
                        </span>{' '}
                        · 胜率 {acc.win_rate_pct.toFixed(0)}% · {acc.positions_count}仓
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexShrink: 0 }}>
                      {!acc.is_active && (
                        <button
                          className="ctrl-btn danger"
                          style={{ height: 24, padding: '0 8px', fontSize: 11, fontWeight: 700 }}
                          onClick={async () => {
                            try {
                              await api.activateSubAccount(acc.account_id);
                              const [lb, freshAcc, ordRes, fillRes, cfRes, st] = await Promise.all([
                                api.getSubAccountsLeaderboard(),
                                api.getAccount(),
                                api.listOrders(),
                                api.listFills(),
                                api.getCashFlows(),
                                api.getStatus(),
                              ]);
                              setSubAccounts(lb);
                              setAccount(freshAcc);
                              setOrders(ordRes.orders);
                              setFills(fillRes.fills);
                              setCashFlows(cfRes.items);
                              setStatus(st);
                              notify(`已切换活跃账户为「${acc.label || acc.account_id}」`, 'ok');
                            } catch (e: any) {
                              notify(`切换子账户失败：${e?.message || e}`, 'err');
                            }
                          }}
                        >
                          切换
                        </button>
                      )}
                      {!acc.is_active && acc.account_id !== 'default' && (
                        <button
                          className="ctrl-btn"
                          style={{ height: 24, padding: '0 6px', fontSize: 11, color: '#8c8c8c' }}
                          title="删除此隔离子账户"
                          onClick={async () => {
                            try {
                              await api.deleteSubAccount(acc.account_id);
                              setSubAccounts(await api.getSubAccountsLeaderboard());
                              notify(`已删除子账户「${acc.label || acc.account_id}」`, 'ok');
                            } catch (e: any) {
                              notify(`删除失败：${e?.message || e}`, 'err');
                            }
                          }}
                        >
                          <Trash2 size={11} />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <div
                style={{
                  background: '#f8fafc',
                  border: '1px solid #e5e9f2',
                  borderRadius: 8,
                  padding: '8px',
                  marginBottom: 8,
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 700, color: '#374151', marginBottom: 6 }}>
                  ➕ 快速新建独立模拟子账户
                </div>
                <div style={{ display: 'flex', gap: 5, marginBottom: 6 }}>
                  <input
                    className="form-input"
                    style={{ flex: 1, height: 26, fontSize: 11.5, padding: '0 8px' }}
                    placeholder="账户别名（如：打板小号 / 价值长线）"
                    value={newSubLabel}
                    onChange={(e) => setNewSubLabel(e.target.value)}
                  />
                  <button
                    className="ctrl-btn danger"
                    style={{ height: 26, padding: '0 9px', fontSize: 11.5, fontWeight: 700, flexShrink: 0 }}
                    onClick={async () => {
                      const label = newSubLabel.trim() || `策略号${(subAccounts?.accounts.length || 1) + 1}`;
                      const id = `sub_${Date.now().toString(36).slice(-5)}`;
                      try {
                        await api.createSubAccount(id, label, newSubCash, false);
                        setSubAccounts(await api.getSubAccountsLeaderboard());
                        setNewSubLabel('');
                        notify(`已创建隔离子账户「${label}」（本金 ${fmtMoney(newSubCash)}）`, 'ok');
                      } catch (e: any) {
                        notify(`创建子账户失败：${e?.message || e}`, 'err');
                      }
                    }}
                  >
                    <Plus size={12} /> 创建
                  </button>
                </div>
                <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                  <span style={{ fontSize: 10.5, color: '#6b7280' }}>初始本金：</span>
                  {[
                    { label: '10万', val: 100_000 },
                    { label: '100万', val: 1_000_000 },
                    { label: '1000万', val: 10_000_000 },
                  ].map((p) => (
                    <button
                      key={p.val}
                      className={`ctrl-btn ${newSubCash === p.val ? 'danger' : ''}`}
                      style={{ height: 22, padding: '0 7px', fontSize: 10.5 }}
                      onClick={() => setNewSubCash(p.val)}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  className="ctrl-btn"
                  style={{ flex: 1, justifyContent: 'center', height: 26, fontSize: 11.5 }}
                  onClick={() => {
                    setShowAccountPopover(false);
                    setPageView('trade');
                    setTradeDockOpen(true);
                    setBlotterTab('positions');
                  }}
                >
                  查看持仓/资金
                </button>
                <button
                  className="ctrl-btn"
                  style={{ flex: 1, justifyContent: 'center', height: 26, fontSize: 11.5 }}
                  onClick={() => {
                    setShowAccountPopover(false);
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('jianguan');
                  }}
                >
                  监管与两融
                </button>
                <button
                  className="ctrl-btn"
                  style={{ height: 26, padding: '0 8px', fontSize: 11.5, color: '#cf1322' }}
                  onClick={() => {
                    setShowAccountPopover(false);
                    setResetModalOpen(true);
                  }}
                >
                  重置
                </button>
              </div>
            </div>
          )}
          <button className="jqka-btn-red" onClick={() => setResetModalOpen(true)}>
            重置账户
          </button>
        </div>
      </div>
    </header>
  );

  return (
    <>
      {pageView === 'home' && (
        <>
          {renderHeader(false)}
          <Suspense fallback={<div style={{ padding: 24, color: '#888' }}>加载首页看板...</div>}>
            <HomePortal
            indices={indices}
            initialIndexSym={homeIndexSym}
            watchlist={watchlist}
            account={account}
            orders={orders}
            ticks={ticks}
            modelLogs={modelLogs}
            mode={mode}
            demoBotEnabled={!!status?.demo_bot_enabled || !!arena?.any_enabled}
            onNavigateView={setPageView}
            onOpenStock={handleOpenStock}
            onQuickAction={async (act) => {
              if (act.nextDay) {
                await handleAdvanceDay();
                return;
              }
              if (act.toggleBot) {
                await handleToggleDemoBot(!status?.demo_bot_enabled);
                return;
              }
              if (act.openTrainer) {
                setShowTrainerModal(true);
                return;
              }
              if (act.openRealism) {
                openProLab('realism');
                return;
              }
              if (act.openStreakLadder) {
                openProLab('quant', 'streak');
                return;
              }
              if (act.openCmdPalette) {
                setShowCmdPalette(true);
                return;
              }
              if (act.openTrade) setPageView('trade');
              if (act.focusPositions) {
                setTradeDockOpen(true);
                setBlotterTab('positions');
              }
              if (act.openF10) {
                setRightDrawerOpen(true);
                setRightDrawerTab('caiwu');
              }
              if (act.openBacktest) {
                setShowBacktestModal(true);
              }
              if (act.focusModel) {
                setRightDrawerOpen(true);
                setRightDrawerTab('model');
                setBlotterTab('model');
                setTradeDockOpen(true);
              }
              if (act.mode) await handleControl({ mode: act.mode }, `已切换至 ${act.mode === 'LIVE' ? '实盘五档' : '仿真微观盘'}`);
              if (act.liquidity) await handleControl({ mode: 'SIM', liquidity_profile: act.liquidity }, '已切换至稀薄流动性模式（易扫穿盘口）');
              if (act.scenario) await handleControl({ mode: 'SIM', scenario: act.scenario }, `已注入极端行情场景: ${act.scenario}`);
            }}
            onCommandSubmit={handleAimeCommand}
          />
          </Suspense>
        </>
      )}

      {pageView === 'market' && (
        <>
          {renderHeader(false)}
          <Suspense fallback={<div style={{ padding: 24, color: '#888' }}>加载全市场行情...</div>}>
            <MarketBoard
              watchlist={watchlist}
              initialTab={marketInitialTab}
              onNavigateView={setPageView}
              onOpenStock={(sym) => handleOpenStock(sym)}
              onNotify={notify}
            />
          </Suspense>
        </>
      )}

      {pageView === 'trade' && (
        <div className="stockpage-shell">
          {renderHeader(true)}

          <div className="stockpage-body">
            {/* 1. Far-Left Labeled 52px Tool Rail (Every Icon Has Explicit Chinese Text!) */}
            <div className="left-tool-rail">
              <button className="tool-btn" onClick={() => setPageView('home')} title="返回首页">
                <Home size={15} />
                <span>首页</span>
              </button>
              <button
                className={`tool-btn ${showWatchlistFlyout ? 'active' : ''}`}
                onClick={() => setShowWatchlistFlyout((v) => !v)}
                title="展开/收起左侧自选股列表"
              >
                <List size={15} />
                <span>自选</span>
              </button>
              <div className="tool-sep" />
              <button
                className={`tool-btn ${drawTool === 'cursor' ? 'active' : ''}`}
                onClick={() => setDrawTool('cursor')}
                title="十字光标与主图平移 (Esc)"
              >
                <Crosshair size={15} />
                <span>光标</span>
              </button>
              <button
                className={`tool-btn ${drawTool === 'hline' ? 'active' : ''}`}
                onClick={() => setDrawTool(drawTool === 'hline' ? 'cursor' : 'hline')}
                title="在主图画水平支撑/压力线"
              >
                <Minus size={15} />
                <span>水平线</span>
              </button>
              <button
                className={`tool-btn ${drawTool === 'trendline' ? 'active' : ''}`}
                onClick={() => setDrawTool(drawTool === 'trendline' ? 'cursor' : 'trendline')}
                title="在主图画两点趋势线"
              >
                <TrendingUp size={14} />
                <span>趋势线</span>
              </button>
              <button
                className={`tool-btn ${drawTool === 'fib' ? 'active' : ''}`}
                onClick={() => setDrawTool(drawTool === 'fib' ? 'cursor' : 'fib')}
                title="在主图画两点黄金分割回撤带（0% / 23.6% / 38.2% / 50% / 61.8% / 78.6% / 100%）"
              >
                <Percent size={14} />
                <span>黄金割</span>
              </button>
              <button
                className={`tool-btn ${drawTool === 'ruler' ? 'active' : ''}`}
                onClick={() => setDrawTool(drawTool === 'ruler' ? 'cursor' : 'ruler')}
                title="K线区间测距统计：点选起止两根K线测算涨跌幅、振幅、成交额与区间均价（也支持光标模式下 Shift+点选）"
              >
                <Ruler size={14} />
                <span>测距尺</span>
              </button>
              <button
                className="tool-btn"
                onClick={() => {
                  setClearDrawSeq((n) => n + 1);
                  setDrawTool('cursor');
                  notify('已清空当前标的的全部自定义画线', 'ok');
                }}
                title="清空当前标的画线"
              >
                <Trash2 size={14} />
                <span>清画线</span>
              </button>
              <div className="tool-sep" />
              <button
                className="tool-btn"
                onClick={() => handleControl({ paused: !status?.paused })}
                title={status?.paused ? '继续仿真撮合' : '暂停仿真撮合'}
              >
                {status?.paused ? <Play size={14} color="#009c67" /> : <Pause size={14} color="#ff2436" />}
                <span>{status?.paused ? '继续' : '暂停'}</span>
              </button>
              <button
                className="tool-btn"
                onClick={() => handleControl({ mode: 'SIM', scenario: 'RALLY_LIMIT_UP' }, '🔥 游资点火拉涨停封板！')}
                title="演练注入：游资点火拉涨停封板"
              >
                <Flame size={14} color="#ff2436" />
                <span>拉涨停</span>
              </button>
              <button
                className="tool-btn"
                onClick={() => handleControl({ mode: 'SIM', scenario: 'CRASH_LIMIT_DOWN' }, '💥 核按钮砸跌停封死！')}
                title="演练注入：核按钮砸跌停"
              >
                <TrendingDown size={14} color="#009c67" />
                <span>核按钮</span>
              </button>
              <button
                className="tool-btn"
                onClick={() => handleControl({ mode: 'SIM', scenario: 'BREAK_LIMIT' }, '⚡ 反向大资金炸板/撬板！')}
                title="演练注入：大资金炸板或撬板"
              >
                <ShieldAlert size={14} color="#ff6a00" />
                <span>炸/撬板</span>
              </button>
            </div>

            {/* Slide-Over Watchlist Drawer with 同花顺自选分组 + ★星标关注 + 一键本组推演 */}
            {showWatchlistFlyout && (() => {
              const matchesGroup = (w: WatchlistItem, g: typeof watchlistGroup): boolean => {
                if (g === 'all') return true;
                if (g === 'star') return starredSymbols.includes(w.symbol);
                const txt = `${w.sector || ''} ${w.name}`;
                if (g === 'tech') {
                  return (
                    w.board === 'STAR' ||
                    /半导体|芯片|软件|通信|计算机|人工智能|算力|科技|电子|网安|量子|寒武纪|中芯|讯飞|荣联|格尔|华胜|大唐|二六三|常山|闻泰/.test(txt)
                  );
                }
                if (g === 'finance') return /银行|证券|金融|保险|东方财富|平安|招商/.test(txt);
                if (g === 'consumer') return /白酒|消费|食品|家电|汽车|电池|能源|医药|茅台|比亚迪|宁德|赛力斯|九阳|化工/.test(txt);
                return w.board === 'ST' || w.name.includes('ST') || w.is_limit_up || Math.abs(w.change_pct) >= 4.0;
              };
              const filteredWatchlist = watchlist.filter((w) => matchesGroup(w, watchlistGroup));
              const groupTabs: Array<{ id: typeof watchlistGroup; label: string }> = [
                { id: 'all', label: `全部(${watchlist.length})` },
                { id: 'star', label: `★星标(${watchlist.filter((w) => starredSymbols.includes(w.symbol)).length})` },
                { id: 'tech', label: '科技芯片' },
                { id: 'finance', label: '大金融' },
                { id: 'consumer', label: '消费制造' },
                { id: 'hot', label: '异动/ST' },
              ];
              return (
              <div className="watchlist-flyout">
                <div
                  style={{
                    height: 36,
                    padding: '0 10px',
                    borderBottom: '1px solid #f0f0f0',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    fontWeight: 700,
                  }}
                >
                  <span>自选分组 ({filteredWatchlist.length}/{watchlist.length})</span>
                  <button
                    style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#666' }}
                    onClick={() => setShowWatchlistFlyout(false)}
                  >
                    <X size={16} />
                  </button>
                </div>
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: 4,
                    padding: '6px 8px',
                    borderBottom: '1px solid #f0f0f0',
                    background: '#fafafa',
                  }}
                >
                  {groupTabs.map((gt) => (
                    <button
                      key={gt.id}
                      type="button"
                      onClick={() => setWatchlistGroup(gt.id)}
                      style={{
                        border: watchlistGroup === gt.id ? '1px solid #ff4d4f' : '1px solid #e5e7eb',
                        background: watchlistGroup === gt.id ? '#fff1f0' : '#ffffff',
                        color: watchlistGroup === gt.id ? '#cf1322' : '#4b5563',
                        borderRadius: 4,
                        padding: '2px 6px',
                        fontSize: 10.5,
                        fontWeight: watchlistGroup === gt.id ? 700 : 500,
                        cursor: 'pointer',
                      }}
                    >
                      {gt.label}
                    </button>
                  ))}
                </div>
                <div style={{ flex: 1, overflowY: 'auto' }}>
                  <table className="data-table mono" style={{ tableLayout: 'fixed', width: '100%' }}>
                    <thead>
                      <tr>
                        <th style={{ width: 22, padding: '4px 2px 4px 6px' }}>★</th>
                        <th>名称</th>
                        <th style={{ width: 64, textAlign: 'right' }}>现价</th>
                        <th style={{ width: 62, textAlign: 'right' }}>涨幅</th>
                        <th style={{ width: 22, padding: '4px 4px 4px 0' }} />
                      </tr>
                    </thead>
                    <tbody>
                      {filteredWatchlist.length === 0 ? (
                        <tr>
                          <td colSpan={5} style={{ textAlign: 'center', padding: 24, color: '#999', fontSize: 11.5 }}>
                            当前分组暂无标的，可点左侧 ☆ 收藏入「★星标」
                          </td>
                        </tr>
                      ) : (
                      filteredWatchlist.map((w) => {
                        const cls = priceColorClass(w.last_price, w.prev_close);
                        const isStar = starredSymbols.includes(w.symbol);
                        return (
                          <tr
                            key={w.symbol}
                            style={{
                              cursor: 'pointer',
                              background: w.symbol === activeSymbol ? '#fff2f2' : undefined,
                            }}
                            onClick={() => handleSelectSymbol(w.symbol)}
                          >
                            <td style={{ padding: '4px 2px 4px 6px', textAlign: 'center' }}>
                              <button
                                type="button"
                                onClick={(ev) => toggleStarSymbol(ev, w.symbol)}
                                title={isStar ? `取消星标 ${w.name}` : `收藏 ${w.name} 到★星标组`}
                                style={{
                                  border: 'none',
                                  background: 'transparent',
                                  cursor: 'pointer',
                                  color: isStar ? '#f59e0b' : '#cbd5e1',
                                  fontSize: 12.5,
                                  padding: 0,
                                  lineHeight: 1,
                                }}
                              >
                                {isStar ? '★' : '☆'}
                              </button>
                            </td>
                            <td style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              <b style={{ color: '#222' }}>{w.name}</b>
                              {w.best_ask_lots === 0 && <span className="up" style={{ fontSize: 9.5, fontWeight: 700, marginLeft: 3 }}>封</span>}
                              <div className="muted" style={{ fontSize: 10 }}>{w.code}</div>
                            </td>
                            <td className={cls} style={{ textAlign: 'right', fontWeight: 700, paddingRight: 4 }}>{fmtNum(w.last_price)}</td>
                            <td className={cls} style={{ textAlign: 'right', fontWeight: 600, paddingRight: 4 }}>
                              {w.change_pct >= 0 ? '+' : ''}
                              {w.change_pct.toFixed(2)}%
                            </td>
                            <td style={{ textAlign: 'center', padding: '0 4px 0 0' }}>
                              <button
                                onClick={(ev) => handleRemoveWatchlist(ev, w.symbol, w.name)}
                                title={`从自选移出 ${w.name}`}
                                style={{
                                  border: 'none',
                                  background: 'transparent',
                                  color: '#bbb',
                                  cursor: 'pointer',
                                  padding: 2,
                                  lineHeight: 1,
                                  fontSize: 12,
                                }}
                              >
                                ×
                              </button>
                            </td>
                          </tr>
                        );
                      })
                      )}
                    </tbody>
                  </table>
                </div>
                {filteredWatchlist.length > 0 && (
                  <div
                    style={{
                      padding: '6px 8px',
                      borderTop: '1px solid #f0f0f0',
                      background: '#fafafa',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    <span style={{ fontSize: 10.5, color: '#64748b' }}>
                      {watchlistGroup === 'all' ? '全自选' : groupTabs.find((g) => g.id === watchlistGroup)?.label} · {filteredWatchlist.length}股
                    </span>
                    <button
                      type="button"
                      className="ctrl-btn danger"
                      style={{ height: 24, fontSize: 11, padding: '0 8px' }}
                      disabled={quickSimBusy}
                      onClick={() => {
                        const syms = watchlistGroup === 'all' ? [] : filteredWatchlist.map((x) => x.symbol);
                        setShowWatchlistFlyout(false);
                        handleQuickSimulateDays(5, syms);
                      }}
                    >
                      <FastForward size={11} />
                      {quickSimBusy ? '推演中...' : '推演本组+5日'}
                    </button>
                  </div>
                )}
              </div>
              );
            })()}

            {/* 2. Wide Center Stage (expands to full width when right drawer is closed!) */}
            <main className="sp-center">
              {orderbook && (() => {
                const isHoverKline = !!hoveredBar && chartTab !== 'intraday' && chartTab !== '5d';
                const dispPrice = hoveredBar ? hoveredBar.price : orderbook.last_price;
                const dispPrev = hoveredBar ? hoveredBar.prevClose : orderbook.prev_close;
                const dispChg = hoveredBar ? hoveredBar.change : orderbook.change;
                const dispPct = hoveredBar ? hoveredBar.changePct : orderbook.change_pct;
                const dispHigh = isHoverKline ? hoveredBar.high : orderbook.high_price;
                const dispLow = isHoverKline ? hoveredBar.low : orderbook.low_price;
                const dispOpen = isHoverKline ? hoveredBar.open : orderbook.open_price;
                const dispVolLots = hoveredBar ? hoveredBar.volumeLots : orderbook.total_volume_lots;
                const dispTurnover = hoveredBar ? hoveredBar.turnover : orderbook.total_turnover;
                const dispAmp = isHoverKline && dispPrev > 0
                  ? ((hoveredBar.high - hoveredBar.low) / dispPrev) * 100
                  : orderbook.amplitude_pct;

                return (
                <div className="sp-quote-header">
                  <div className="sp-quote-id">
                    <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'nowrap' }}>
                      {watchlist.length > 1 && (
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 1, marginRight: 5 }}>
                          <button
                            onClick={() => {
                              const curI = Math.max(0, watchlist.findIndex((w) => w.symbol === activeSymbol));
                              const prevI = (curI + watchlist.length - 1) % watchlist.length;
                              handleSelectSymbol(watchlist[prevI].symbol);
                            }}
                            title="上一只自选股 (快捷键 [)"
                            style={{
                              border: '1px solid #e5e7eb',
                              background: '#fafbfc',
                              color: '#666',
                              borderRadius: 3,
                              width: 18,
                              height: 18,
                              lineHeight: '16px',
                              fontSize: 10,
                              cursor: 'pointer',
                              padding: 0,
                            }}
                          >
                            ◀
                          </button>
                          <button
                            onClick={() => {
                              const curI = Math.max(0, watchlist.findIndex((w) => w.symbol === activeSymbol));
                              const nextI = (curI + 1) % watchlist.length;
                              handleSelectSymbol(watchlist[nextI].symbol);
                            }}
                            title="下一只自选股 (快捷键 ])"
                            style={{
                              border: '1px solid #e5e7eb',
                              background: '#fafbfc',
                              color: '#666',
                              borderRadius: 3,
                              width: 18,
                              height: 18,
                              lineHeight: '16px',
                              fontSize: 10,
                              cursor: 'pointer',
                              padding: 0,
                            }}
                          >
                            ▶
                          </button>
                        </span>
                      )}
                      <span className="sp-stock-name">{stockName}</span>
                      <span className="sp-stock-code mono">{orderbook.symbol.slice(2)}</span>
                      {hoveredBar ? (
                        <span className="hover-date-badge mono">{hoveredBar.time}</span>
                      ) : (
                        <>
                          <span className="tag-mini tag-board" style={{ marginLeft: 6 }}>{boardLabel}</span>
                          {orderbook.is_limit_up && <span className="tag-mini tag-up" style={{ marginLeft: 4 }}>涨停封板</span>}
                          {orderbook.is_limit_down && <span className="tag-mini tag-down" style={{ marginLeft: 4 }}>跌停封死</span>}
                        </>
                      )}
                    </div>
                    <div className="sp-price-row mono">
                      <span className={`sp-big-price ${priceColorClass(dispPrice, dispPrev)}`}>
                        {dispPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                      </span>
                      <span className={`sp-delta ${priceColorClass(dispPrice, dispPrev)}`}>
                        {dispChg >= 0 ? '+' : ''}
                        {fmtNum(dispChg)}
                      </span>
                      <span className={`sp-delta ${priceColorClass(dispPrice, dispPrev)}`}>
                        {dispPct >= 0 ? '+' : ''}
                        {dispPct.toFixed(2)}%
                      </span>
                    </div>
                  </div>

                  {/* Exact 10jqka 3-Row Dense Metric Grid (Live synced to Crosshair!) */}
                  <div className="sp-metrics-grid mono">
                    <div className="qm-cell">
                      <span className="qm-k">高</span>
                      <span className={`qm-v ${priceColorClass(dispHigh, dispPrev)}`}>
                        {fmtNum(dispHigh)}
                      </span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">涨停</span>
                      <span className="qm-v up">{fmtNum(orderbook.limit_up)}</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">量比</span>
                      <span className="qm-v">{orderbook.volume_ratio.toFixed(2)}</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">量</span>
                      <span className="qm-v">{fmtLots(dispVolLots)}手</span>
                    </div>

                    <div className="qm-cell">
                      <span className="qm-k">低</span>
                      <span className={`qm-v ${priceColorClass(dispLow, dispPrev)}`}>
                        {fmtNum(dispLow)}
                      </span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">跌停</span>
                      <span className="qm-v down">{fmtNum(orderbook.limit_down)}</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">换</span>
                      <span className="qm-v">{orderbook.turnover_rate.toFixed(2)}%</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">均价</span>
                      <span className="qm-v gold">{fmtNum(orderbook.avg_price)}</span>
                    </div>

                    <div className="qm-cell">
                      <span className="qm-k">开</span>
                      <span className={`qm-v ${priceColorClass(dispOpen, dispPrev)}`}>
                        {fmtNum(dispOpen)}
                      </span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">昨收</span>
                      <span className="qm-v">{fmtNum(dispPrev)}</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">额</span>
                      <span className="qm-v">{fmtMoney(dispTurnover)}</span>
                    </div>
                    <div className="qm-cell">
                      <span className="qm-k">振幅</span>
                      <span className="qm-v">{dispAmp.toFixed(2)}%</span>
                    </div>
                  </div>

                  {/* Clean Wrapping Action Bar: 主力 + 监管 + F10 + 回测 + 预警 + 指标 + 设置(1x) */}
                  <div className="sp-header-actions">
                    <button
                      className={`ctrl-btn ${rightDrawerOpen && rightDrawerTab === 'zhuli' ? 'danger' : ''}`}
                      style={{ padding: '0 6px', fontSize: 11.5 }}
                      onClick={() => {
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                        setRightDrawerOpen(true);
                        setRightDrawerTab('zhuli');
                      }}
                      title={`主力多日画线阶段：${activeCampaign?.stage_cn || '查看详情'} · 高阶形态：${activeCampaign?.active_setup_cn || '--'}`}
                    >
                      <Flame size={11} color="#ff2436" />
                      {activeCampaign
                        ? `主力·${
                            ({
                              BOX_ACCUMULATION: '箱体吸筹',
                              GOLDEN_PIT_SHAKEOUT: '黄金坑洗',
                              BREAKOUT_RETEST: '突破回踩',
                              TREND_MARKUP: '均线主升',
                              HIGH_DISTRIBUTION: '高位派发',
                              DOWNTREND_REPAIR: '下跌修复',
                            } as Record<string, string>)[activeCampaign.stage] || activeCampaign.stage_cn.slice(0, 4)
                          }`
                        : '主力'}
                    </button>
                    <button
                      className={`ctrl-btn ${rightDrawerOpen && rightDrawerTab === 'jianguan' || (liveSurveillance && liveSurveillance.risk_score >= 30) ? 'danger' : ''}`}
                      style={{ padding: '0 6px', fontSize: 11.5 }}
                      onClick={() => {
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                        setRightDrawerOpen(true);
                        setRightDrawerTab('jianguan');
                      }}
                      title={`沪深交易所实时异常交易监管状态：${liveSurveillance?.enforcement_label || '正常'}`}
                    >
                      {liveSurveillance && liveSurveillance.risk_score >= 30 ? (
                        <ShieldAlert size={11} color="#ff2436" />
                      ) : (
                        <ShieldCheck size={11} color="#009c67" />
                      )}
                      {liveSurveillance && liveSurveillance.risk_score > 0
                        ? `监管${liveSurveillance.risk_score.toFixed(0)}分`
                        : '监管'}
                    </button>
                    <button
                      className={`ctrl-btn ${rightDrawerOpen && rightDrawerTab === 'caiwu' ? 'danger' : ''}`}
                      style={{ padding: '0 6px' }}
                      onClick={() => {
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                        setRightDrawerOpen(true);
                        setRightDrawerTab('caiwu');
                      }}
                      title="查看公司 F10 财务报表、估值、两融与龙虎榜席位"
                    >
                      F10
                    </button>
                    <button
                      className={`ctrl-btn ${showBacktestModal ? 'danger' : ''}`}
                      onClick={() => {
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                        setShowBacktestModal(true);
                      }}
                      title="基于真实历史前复权 K 线运行 A 股量化策略回测（严格 T+1、佣金印花税与滑点）"
                    >
                      <FlaskConical size={12} />
                      回测
                    </button>
                    <button
                      className={`ctrl-btn ${showTrainerModal ? 'danger' : ''}`}
                      onClick={() => {
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                        setShowTrainerModal(true);
                      }}
                      title="同花顺 K线双盲训练营：隐藏真实股票名与日期，严格 A股 T+1 逐日买卖实战，结束后揭晓 Alpha 与 S/A/B/C/D 评级"
                    >
                      <GraduationCap size={12} />
                      K线训练
                    </button>
                    <button
                      className={`ctrl-btn ${showAlertPopover ? 'danger' : ''}`}
                      onClick={() => {
                        const next = !showAlertPopover;
                        setShowAlertPopover(next);
                        setShowIndPopover(false);
                        setShowSimPopover(false);
                        if (!alertPriceStr && dispPrice > 0) setAlertPriceStr((dispPrice * 1.01).toFixed(2));
                        if (next) {
                          api
                            .listAlerts()
                            .then((ls) => setServerAlerts(ls.alerts || []))
                            .catch(() => {});
                        }
                      }}
                      title="服务端多因子实时预警（价格 / 涨跌幅 / L5 OBI 失衡 / VPIN 毒性 / 涨跌停封板）"
                    >
                      <Bell size={12} />
                      预警
                      {serverAlerts.filter((a) => a.status === 'ACTIVE').length > 0 && (
                        <span className="badge-cnt mono" style={{ background: '#fff1f0', color: '#ff2436', fontWeight: 700 }}>
                          {serverAlerts.filter((a) => a.status === 'ACTIVE').length}
                        </span>
                      )}
                    </button>

                    {showAlertPopover && (() => {
                      const visibleAlerts = alertOnlyCur
                        ? serverAlerts.filter((a) => a.symbol === activeSymbol)
                        : serverAlerts;
                      const triggeredCnt = serverAlerts.filter((a) => a.status === 'TRIGGERED').length;
                      const quickCreateAlert = async (metric: AlertMetric, threshold: number) => {
                        try {
                          await api.createAlert({
                            symbol: activeSymbol,
                            metric,
                            threshold,
                            one_shot: alertOneShot,
                          });
                          const ls = await api.listAlerts();
                          setServerAlerts(ls.alerts || []);
                          notify(`已创建服务端预警：${stockName} ${fmtServerAlertCond(metric, threshold)}`, 'ok');
                        } catch (e: any) {
                          notify(`创建预警失败：${e?.message || e}`, 'err');
                        }
                      };
                      return (
                        <div className="ind-popover" style={{ width: 356 }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                            <b style={{ fontSize: 12.5 }}>🔔 服务端多因子预警 ({stockName})</b>
                            <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                              <button
                                className="ctrl-btn"
                                style={{ height: 22, fontSize: 10.5, padding: '0 6px' }}
                                onClick={async () => {
                                  try {
                                    const res = await api.evaluateAlerts();
                                    const ls = await api.listAlerts();
                                    setServerAlerts(ls.alerts || []);
                                    notify(
                                      res.triggered_count > 0
                                        ? `🔔 立即扫描触发 ${res.triggered_count} 条服务端预警！`
                                        : `扫描完成：当前 ${ls.alerts?.length || 0} 条规则均在监控中`,
                                      res.triggered_count > 0 ? 'warn' : 'ok',
                                    );
                                  } catch (e: any) {
                                    notify(`评估预警失败：${e?.message || e}`, 'err');
                                  }
                                }}
                              >
                                立即评估
                              </button>
                              <button
                                style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#888' }}
                                onClick={() => setShowAlertPopover(false)}
                              >
                                <X size={14} />
                              </button>
                            </div>
                          </div>

                          {/* 1-Click Quick Preset Bar */}
                          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', alignItems: 'center' }}>
                            <span className="muted" style={{ fontSize: 10.5 }}>快捷预设:</span>
                            {dispPrice > 0 && (
                              <>
                                <button
                                  type="button"
                                  className="q-pill mono"
                                  style={{ fontSize: 10, padding: '1px 5px', color: '#cf1322', borderColor: '#ffa39e', background: '#fff1f0' }}
                                  onClick={() => quickCreateAlert('PRICE_GTE', +(dispPrice * 1.02).toFixed(2))}
                                  title={`设置现价涨破 ¥${(dispPrice * 1.02).toFixed(2)} (+2%) 预警`}
                                >
                                  +2%突破
                                </button>
                                <button
                                  type="button"
                                  className="q-pill mono"
                                  style={{ fontSize: 10, padding: '1px 5px', color: '#008758', borderColor: '#b7eb8f', background: '#f6ffed' }}
                                  onClick={() => quickCreateAlert('PRICE_LTE', +Math.max(0.01, dispPrice * 0.98).toFixed(2))}
                                  title={`设置现价跌破 ¥${Math.max(0.01, dispPrice * 0.98).toFixed(2)} (-2%) 预警`}
                                >
                                  -2%预警
                                </button>
                              </>
                            )}
                            <button
                              type="button"
                              className="q-pill"
                              style={{ fontSize: 10, padding: '1px 5px' }}
                              onClick={() => quickCreateAlert('LIMIT_UP_SEAL', 0)}
                            >
                              涨停封板
                            </button>
                            <button
                              type="button"
                              className="q-pill"
                              style={{ fontSize: 10, padding: '1px 5px' }}
                              onClick={() => quickCreateAlert('LIMIT_DOWN_SEAL', 0)}
                            >
                              跌停封板
                            </button>
                            <button
                              type="button"
                              className="q-pill"
                              style={{ fontSize: 10, padding: '1px 5px' }}
                              onClick={() => quickCreateAlert('OBI_L5_GTE', 0.5)}
                            >
                              买压≥0.5
                            </button>
                          </div>

                          <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                            <select
                              className="ctrl-select"
                              style={{ height: 26, fontSize: 11, flex: 1, minWidth: 0 }}
                              value={alertOp}
                              onChange={(e) => setAlertOp(e.target.value as AlertMetric)}
                            >
                              <option value="PRICE_GTE">现价涨破 ≥ ¥</option>
                              <option value="PRICE_LTE">现价跌破 ≤ ¥</option>
                              <option value="CHANGE_PCT_GTE">涨幅达到 ≥ %</option>
                              <option value="CHANGE_PCT_LTE">跌幅达到 ≤ %</option>
                              <option value="OBI_L5_GTE">L5买压失衡 ≥</option>
                              <option value="OBI_L5_LTE">L5卖压失衡 ≤</option>
                              <option value="VPIN_GTE">毒性流VPIN ≥</option>
                              <option value="LIMIT_UP_SEAL">触及涨停封板</option>
                              <option value="LIMIT_DOWN_SEAL">触及跌停封板</option>
                            </select>
                            {alertOp !== 'LIMIT_UP_SEAL' && alertOp !== 'LIMIT_DOWN_SEAL' && (
                              <input
                                className="ticket-input mono"
                                style={{ height: 26, fontSize: 11.5, width: 74, flexShrink: 0 }}
                                type="number"
                                step="0.01"
                                value={alertPriceStr}
                                onChange={(e) => setAlertPriceStr(e.target.value)}
                                placeholder={
                                  alertOp.startsWith('PRICE')
                                    ? dispPrice > 0
                                      ? dispPrice.toFixed(2)
                                      : '目标价'
                                    : alertOp.startsWith('CHANGE')
                                      ? '3.0'
                                      : '0.50'
                                }
                              />
                            )}
                            <button
                              type="button"
                              className="ctrl-btn"
                              style={{ height: 26, fontSize: 10.5, padding: '0 6px', flexShrink: 0 }}
                              onClick={() => setAlertOneShot((v) => !v)}
                              title={alertOneShot ? '单次触发后自动停止，点击切换为持续循环监控' : '持续循环监控（冷却后重复触发），点击切换为单次'}
                            >
                              {alertOneShot ? '单次' : '循环'}
                            </button>
                            <button
                              className="ctrl-btn danger"
                              style={{ height: 26, flexShrink: 0 }}
                              onClick={async () => {
                                const needsThr = alertOp !== 'LIMIT_UP_SEAL' && alertOp !== 'LIMIT_DOWN_SEAL';
                                const tp = needsThr ? parseFloat(alertPriceStr) : 0;
                                if (needsThr && !Number.isFinite(tp)) {
                                  notify('请输入有效的预警阈值', 'err');
                                  return;
                                }
                                await quickCreateAlert(alertOp, tp);
                              }}
                            >
                              添加
                            </button>
                          </div>

                          {/* Filter & Bulk Clear Bar */}
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10.5 }}>
                            <div style={{ display: 'flex', gap: 4 }}>
                              <button
                                type="button"
                                className={`q-pill ${!alertOnlyCur ? 'active' : ''}`}
                                style={{ fontSize: 10, padding: '1px 6px' }}
                                onClick={() => setAlertOnlyCur(false)}
                              >
                                全部 ({serverAlerts.length})
                              </button>
                              <button
                                type="button"
                                className={`q-pill ${alertOnlyCur ? 'active' : ''}`}
                                style={{ fontSize: 10, padding: '1px 6px' }}
                                onClick={() => setAlertOnlyCur(true)}
                              >
                                当前股 ({serverAlerts.filter((a) => a.symbol === activeSymbol).length})
                              </button>
                            </div>
                            {triggeredCnt > 0 && (
                              <button
                                type="button"
                                style={{ border: 'none', background: 'transparent', color: '#cf1322', fontSize: 10.5, cursor: 'pointer', fontWeight: 600 }}
                                onClick={async () => {
                                  const res = await api.clearTriggeredAlerts();
                                  const ls = await api.listAlerts();
                                  setServerAlerts(ls.alerts || []);
                                  notify(`已清空 ${res.cleared_count} 条已触发预警`, 'ok');
                                }}
                              >
                                清已触发({triggeredCnt})
                              </button>
                            )}
                          </div>

                          <div style={{ maxHeight: 185, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 4 }}>
                            {visibleAlerts.length === 0 ? (
                              <div className="muted" style={{ fontSize: 11, textAlign: 'center', padding: 8 }}>
                                暂无服务端预警 · 点上方快捷预设或输入条件，触发时自动响铃+弹窗提醒
                              </div>
                            ) : (
                              visibleAlerts.map((al) => (
                                <div
                                  key={al.alert_id}
                                  className="mono"
                                  style={{
                                    display: 'flex',
                                    justifyContent: 'space-between',
                                    alignItems: 'center',
                                    gap: 5,
                                    fontSize: 11,
                                    padding: '4px 6px',
                                    borderRadius: 4,
                                    background: al.status === 'TRIGGERED' ? '#f5f6f8' : '#fffaf9',
                                    border: `1px solid ${al.status === 'TRIGGERED' ? '#e5e7eb' : '#ffe0db'}`,
                                  }}
                                >
                                  <button
                                    type="button"
                                    onClick={() => {
                                      handleSelectSymbol(al.symbol);
                                      setShowAlertPopover(false);
                                    }}
                                    title={`点击切换至 ${al.name}(${al.symbol})`}
                                    style={{
                                      flex: 1,
                                      minWidth: 0,
                                      textAlign: 'left',
                                      border: 'none',
                                      background: 'transparent',
                                      padding: 0,
                                      cursor: 'pointer',
                                      color: al.status === 'TRIGGERED' ? '#888' : '#222',
                                      fontSize: 11,
                                      fontFamily: 'inherit',
                                      overflow: 'hidden',
                                      textOverflow: 'ellipsis',
                                      whiteSpace: 'nowrap',
                                    }}
                                  >
                                    <b>{al.name}</b> {fmtServerAlertCond(al.metric, al.threshold)}{' '}
                                    {!al.one_shot && <span className="tag-mini" style={{ background: '#e6f4ff', color: '#1677ff' }}>循环</span>}
                                    {al.status === 'TRIGGERED' && (
                                      <span className="tag-mini tag-board" style={{ marginLeft: 3 }}>
                                        已触发×{al.trigger_count}
                                      </span>
                                    )}
                                  </button>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 3, flexShrink: 0 }}>
                                    {al.status === 'TRIGGERED' && (
                                      <button
                                        type="button"
                                        title="重新启用此预警规则"
                                        style={{
                                          border: '1px solid #91caff',
                                          background: '#e6f4ff',
                                          color: '#1677ff',
                                          borderRadius: 3,
                                          fontSize: 10,
                                          padding: '0 4px',
                                          cursor: 'pointer',
                                        }}
                                        onClick={async () => {
                                          await api.rearmAlert(al.alert_id);
                                          const ls = await api.listAlerts();
                                          setServerAlerts(ls.alerts || []);
                                          notify(`已重启预警：${al.name} ${fmtServerAlertCond(al.metric, al.threshold)}`, 'ok');
                                        }}
                                      >
                                        重启
                                      </button>
                                    )}
                                    <button
                                      style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#999', padding: 0 }}
                                      title="删除预警"
                                      onClick={async () => {
                                        await api.deleteAlert(al.alert_id);
                                        setServerAlerts((prev) => prev.filter((x) => x.alert_id !== al.alert_id));
                                      }}
                                    >
                                      <X size={12} />
                                    </button>
                                  </div>
                                </div>
                              ))
                            )}
                          </div>
                        </div>
                      );
                    })()}

                    <button
                      className={`ctrl-btn ${showIndPopover ? 'danger' : ''}`}
                      onClick={() => {
                        setShowIndPopover((v) => !v);
                        setShowSimPopover(false);
                        setShowAlertPopover(false);
                      }}
                      title="技术指标叠加（MA / BOLL）"
                    >
                      <span style={{ fontStyle: 'italic', fontWeight: 700, fontFamily: 'Georgia, serif' }}>fx</span>
                      指标
                      <ChevronDown size={12} />
                    </button>

                    {showIndPopover && (
                      <div className="ind-popover">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <b style={{ fontSize: 12.5 }}>主图技术指标</b>
                          <button
                            style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#888' }}
                            onClick={() => setShowIndPopover(false)}
                          >
                            <X size={14} />
                          </button>
                        </div>
                        <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, cursor: 'pointer' }}>
                          <input type="checkbox" checked={showMA} onChange={(e) => setShowMA(e.target.checked)} />
                          <span>MA 均线 (5 / 10 / 20 / 30 / 60)</span>
                        </label>
                        <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, cursor: 'pointer' }}>
                          <input type="checkbox" checked={showBOLL} onChange={(e) => setShowBOLL(e.target.checked)} />
                          <span>BOLL 布林带 (20, 2)</span>
                        </label>
                        <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, cursor: 'pointer' }}>
                          <input
                            type="checkbox"
                            checked={showMainForceLines}
                            onChange={(e) => setShowMainForceLines(e.target.checked)}
                          />
                          <span>主力画线与做盘标注 (成本/颈线/箱体/K线事件)</span>
                        </label>
                        <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, cursor: 'pointer' }}>
                          <input
                            type="checkbox"
                            checked={showChipOverlay}
                            onChange={(e) => {
                              const next = e.target.checked;
                              setShowChipOverlay(next);
                              if (next && (chartTab === 'intraday' || chartTab === '5d') && !dualChart) setChartTab('1d');
                            }}
                          />
                          <span>筹码分布直方图 CYQ (获利盘/套牢峰/平均成本)</span>
                        </label>
                        <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 6 }}>
                          <div style={{ fontSize: 11, color: '#666', marginBottom: 5, fontWeight: 600 }}>副图技术指标（K线模式）</div>
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 4 }}>
                            {(['VOL', 'MACD', 'KDJ', 'RSI'] as SubIndicator[]).map((ind) => (
                              <button
                                key={ind}
                                className={`fin-seg-btn ${subIndicator === ind ? 'active' : ''}`}
                                onClick={() => {
                                  setSubIndicator(ind);
                                  if ((chartTab === 'intraday' || chartTab === '5d') && ind !== 'VOL') setChartTab('1d');
                                }}
                              >
                                {ind}
                              </button>
                            ))}
                          </div>
                        </div>
                        <div style={{ fontSize: 11, color: '#888', borderTop: '1px solid #f0f0f0', paddingTop: 6, lineHeight: 1.5 }}>
                          快捷键：F1买入 / F2卖出 / ←→移光标；左侧栏可画水平线与趋势线。
                        </div>
                      </div>
                    )}

                    <button
                      className={`ctrl-btn ${showSimPopover ? 'danger' : ''}`}
                      style={{ padding: '0 7px' }}
                      onClick={() => {
                        setShowSimPopover((v) => !v);
                        setShowIndPopover(false);
                        setShowAlertPopover(false);
                        setShowFidelityPopover(false);
                      }}
                      title="撮合模式、流动性深度、集合竞价跳转、T+1/价格笼子/机构风控护栏与延迟设置"
                    >
                      <SlidersHorizontal size={12} />
                      {mode === 'SIM' ? `设置(${status?.speed || 1}x)` : '实盘设置'}
                      <ChevronDown size={12} />
                    </button>

                    <button
                      className={`ctrl-btn ${showFidelityPopover ? 'danger' : ''}`}
                      style={{ padding: '0 7px', color: showFidelityPopover ? undefined : '#008758', borderColor: showFidelityPopover ? undefined : '#b7ebcf', background: showFidelityPopover ? undefined : '#f6fffa' }}
                      onClick={async () => {
                        const next = !showFidelityPopover;
                        setShowFidelityPopover(next);
                        setShowSimPopover(false);
                        setShowIndPopover(false);
                        setShowAlertPopover(false);
                        if (next) {
                          setStockFidelityLoading(true);
                          try {
                            const d = await api.getStockFidelity(activeSymbol, true);
                            setStockFidelity(d);
                          } catch (e: any) {
                            notify(`拉取个股拟真体检失败：${e?.message || e}`, 'err');
                          } finally {
                            setStockFidelityLoading(false);
                          }
                        }
                      }}
                      title="一键查看当前标的实时 L2五档 / 逐笔微结构 / 1m典型事实 实盘拟真度体检"
                    >
                      <Gauge size={12} />
                      拟真体检
                    </button>

                    {showFidelityPopover && (
                      <div className="sim-popover" style={{ width: 348 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <b style={{ fontSize: 13 }}>
                            🔬 {stockName} 实时实盘拟真体检
                            {stockFidelity && (
                              <span
                                className="mono"
                                style={{
                                  marginLeft: 6,
                                  padding: '1px 6px',
                                  borderRadius: 10,
                                  fontSize: 11,
                                  background: stockFidelity.overall_score >= 80 ? '#f6ffed' : '#fff7e6',
                                  color: stockFidelity.overall_score >= 80 ? '#008758' : '#d46b08',
                                  border: `1px solid ${stockFidelity.overall_score >= 80 ? '#b7ebcf' : '#ffd591'}`,
                                }}
                              >
                                {stockFidelity.overall_score}/100 ({stockFidelity.grade})
                              </span>
                            )}
                          </b>
                          <button
                            style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#888' }}
                            onClick={() => setShowFidelityPopover(false)}
                          >
                            <X size={15} />
                          </button>
                        </div>

                        {stockFidelityLoading || !stockFidelity ? (
                          <div style={{ padding: '16px 0', textAlign: 'center', fontSize: 12, color: '#888' }}>
                            正在对照沪深交易所实时五档与逐笔...
                          </div>
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 7, fontSize: 11.5 }}>
                            {/* L2 Orderbook Card */}
                            {stockFidelity.l2 && (
                              <div style={{ background: '#f8faff', border: '1px solid #d6e4ff', borderRadius: 6, padding: '6px 8px' }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                                  <b style={{ color: '#1d39c4' }}>📊 L2 五档盘口微结构</b>
                                  <b className="mono" style={{ color: stockFidelity.l2.fidelity_score >= 80 ? '#008758' : '#d46b08' }}>
                                    {stockFidelity.l2.fidelity_score}/100
                                  </b>
                                </div>
                                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '2px 8px', fontSize: 10.5, color: '#333' }}>
                                  <span>价差: <b>{stockFidelity.l2.sim_spread_bps}</b> / 实盘 {stockFidelity.l2.live_spread_bps}bp</span>
                                  <span>厚度比: <b>{stockFidelity.l2.depth_ratio}x</b></span>
                                  <span>OFI预测: <b>{stockFidelity.l2.sim_ofi_return_corr >= 0 ? '+' : ''}{stockFidelity.l2.sim_ofi_return_corr}</b></span>
                                  <span>空盘步数: <b style={{ color: stockFidelity.l2.sim_empty_book_steps === 0 ? '#008758' : '#cf1322' }}>{stockFidelity.l2.sim_empty_book_steps}</b></span>
                                </div>
                              </div>
                            )}
                            {/* Tape Microstructure Card */}
                            {stockFidelity.tape && (
                              <div style={{ background: '#fff9f5', border: '1px solid #ffd8bf', borderRadius: 6, padding: '6px 8px' }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                                  <b style={{ color: '#d4380d' }}>⚡ 逐笔成交微结构</b>
                                  <b className="mono" style={{ color: stockFidelity.tape.tape_fidelity_score >= 80 ? '#008758' : '#d46b08' }}>
                                    {stockFidelity.tape.tape_fidelity_score}/100
                                  </b>
                                </div>
                                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '2px 8px', fontSize: 10.5, color: '#333' }}>
                                  <span>中位手数: <b>{stockFidelity.tape.sim_median_lots}</b> / 实盘 {stockFidelity.tape.live_median_lots}手</span>
                                  <span>P90大单: <b>{stockFidelity.tape.sim_p90_lots}</b> / 实盘 {stockFidelity.tape.live_p90_lots}手</span>
                                  <span>外盘买比: <b>{stockFidelity.tape.sim_outer_buy_pct}%</b> / 实盘 {stockFidelity.tape.live_outer_buy_pct}%</span>
                                  <span>连击ACF1: <b>{stockFidelity.tape.sim_sign_acf1}</b> / 实盘 {stockFidelity.tape.live_sign_acf1}</span>
                                </div>
                              </div>
                            )}
                            {/* Stylized Facts + Main-Force Craftsmanship */}
                            <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 6, padding: '6px 8px' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                                <b style={{ color: '#008758' }}>🎯 1m典型事实 & 主力K线工艺</b>
                                <b className="mono" style={{ color: '#008758' }}>
                                  工艺 {stockFidelity.kline_craft_score}/100
                                </b>
                              </div>
                              {stockFidelity.stylized?.sim && stockFidelity.stylized.sim.n_minutes >= 3 && (
                                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '2px 8px', fontSize: 10.5, color: '#22543d', marginBottom: 3 }}>
                                  <span>
                                    1m波动: <b>{Number(stockFidelity.stylized.sim.sigma_1m_bps || 0).toFixed(1)}</b>
                                    {stockFidelity.stylized.live?.sigma_1m_bps > 0
                                      ? ` / 实盘 ${Number(stockFidelity.stylized.live.sigma_1m_bps).toFixed(1)}bp`
                                      : 'bp'}
                                  </span>
                                  <span>
                                    平盘率: <b>{Number(stockFidelity.stylized.sim.zero_ret_pct || 0).toFixed(0)}%</b>
                                    {stockFidelity.stylized.sim.n_minutes < 8
                                      ? ` (${Math.round(stockFidelity.stylized.sim.n_minutes)}/8m预热)`
                                      : stockFidelity.stylized.fidelity_score > 0
                                        ? ` · 评分 ${stockFidelity.stylized.fidelity_score}`
                                        : ''}
                                  </span>
                                </div>
                              )}
                              <div style={{ fontSize: 10.5, color: '#444', lineHeight: 1.4 }}>
                                {stockFidelity.stylized?.diagnosis || '分钟级波动率、厚尾与量能脉冲运行正常'}
                              </div>
                            </div>
                            <div style={{ display: 'flex', gap: 6, marginTop: 2 }}>
                              <button
                                className="ctrl-btn danger"
                                style={{ flex: 1, justifyContent: 'center', height: 28, fontSize: 11.5, fontWeight: 700 }}
                                disabled={stockFidelityLoading}
                                onClick={async () => {
                                  setStockFidelityLoading(true);
                                  try {
                                    await api.healSingleStockRealism(activeSymbol);
                                    const fresh = await api.getStockFidelity(activeSymbol, true);
                                    setStockFidelity(fresh);
                                    notify(`已用最新实盘数据重校准 ${stockName}（综合 ${fresh.overall_score}/100）`, 'ok');
                                  } catch (e: any) {
                                    notify(`重校准失败：${e?.message || e}`, 'err');
                                  } finally {
                                    setStockFidelityLoading(false);
                                  }
                                }}
                              >
                                ⚡ 一键实盘重校准此股
                              </button>
                              <button
                                className="ctrl-btn"
                                style={{ height: 28, fontSize: 11.5 }}
                                onClick={() => {
                                  setShowFidelityPopover(false);
                                  openProLab('realism');
                                }}
                              >
                                全池总评 →
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {showSimPopover && (
                      <div className="sim-popover">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <b style={{ fontSize: 13 }}>撮合引擎与极端行情控制台</b>
                          <button
                            style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#888' }}
                            onClick={() => setShowSimPopover(false)}
                          >
                            <X size={15} />
                          </button>
                        </div>

                        <div style={{ display: 'flex', gap: 6 }}>
                          <button
                            className={`ctrl-btn ${mode === 'SIM' ? 'danger' : ''}`}
                            style={{ flex: 1, justifyContent: 'center' }}
                            onClick={() => handleControl({ mode: 'SIM' }, '已切换至仿真微观盘')}
                          >
                            仿真微观盘
                          </button>
                          <button
                            className={`ctrl-btn ${mode === 'LIVE' ? 'success' : ''}`}
                            style={{ flex: 1, justifyContent: 'center' }}
                            onClick={() => handleControl({ mode: 'LIVE' }, '已切换至真实五档实盘')}
                          >
                            实盘五档
                          </button>
                        </div>

                        {mode === 'SIM' ? (
                          <>
                            <div style={{ display: 'flex', gap: 6 }}>
                              <button
                                className="ctrl-btn"
                                onClick={() => handleControl({ paused: !status?.paused })}
                              >
                                {status?.paused ? <Play size={12} className="down" /> : <Pause size={12} className="up" />}
                                {status?.paused ? '继续' : '暂停'}
                              </button>
                              <select
                                className="ctrl-select mono"
                                style={{ flex: 1 }}
                                value={status?.speed || 1}
                                onChange={(e) => handleControl({ speed: parseFloat(e.target.value) })}
                              >
                                <option value={0.5}>倍速: 0.5x</option>
                                <option value={1}>倍速: 1x</option>
                                <option value={2}>倍速: 2x</option>
                                <option value={5}>倍速: 5x</option>
                                <option value={10}>倍速: 10x</option>
                              </select>
                            </div>
                            <select
                              className="ctrl-select"
                              value={curProfile}
                              onChange={(e) =>
                                handleControl(
                                  { liquidity_profile: e.target.value as LiquidityProfile },
                                  `盘口深度切换为：${e.target.options[e.target.selectedIndex].text}`,
                                )
                              }
                            >
                              <option value="DEEP">盘口深度: 充裕(大盘)</option>
                              <option value="NORMAL">盘口深度: 标准(中盘)</option>
                              <option value="THIN">盘口深度: 稀薄(易扫穿)</option>
                              <option value="CRISIS">盘口深度: 枯竭(流动性危机)</option>
                            </select>
                            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6 }}>
                              <button
                                className="ctrl-btn danger"
                                style={{ justifyContent: 'center' }}
                                onClick={() => handleControl({ scenario: 'RALLY_LIMIT_UP' }, '🔥 拉涨停封板！')}
                              >
                                拉涨停
                              </button>
                              <button
                                className="ctrl-btn success"
                                style={{ justifyContent: 'center' }}
                                onClick={() => handleControl({ scenario: 'CRASH_LIMIT_DOWN' }, '💥 核按钮跌停！')}
                              >
                                核按钮
                              </button>
                              <button
                                className="ctrl-btn gold-btn"
                                style={{ justifyContent: 'center' }}
                                onClick={() => handleControl({ scenario: 'BREAK_LIMIT' }, '⚡ 炸板/撬板！')}
                              >
                                炸/撬板
                              </button>
                            </div>

                            {/* Authentic A-Share Session Phase Jump */}
                            <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 8 }}>
                              <div className="muted" style={{ fontSize: 11, marginBottom: 5 }}>交易时段演练跳转（真实交易所时钟）</div>
                              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
                                <button
                                  className="ctrl-btn"
                                  style={{ justifyContent: 'center' }}
                                  onClick={() => handleControl({ jump_session: 'OPEN_AUCTION' }, '已跳至 09:15 开盘集合竞价（可撤单）')}
                                >
                                  09:15 竞价(可撤)
                                </button>
                                <button
                                  className="ctrl-btn"
                                  style={{ justifyContent: 'center', color: '#d4380d', borderColor: '#ffbb96', background: '#fff2e8', fontWeight: 600 }}
                                  onClick={() => handleControl({ jump_session: 'OPEN_AUCTION_PRE_LOCK' }, '已跳至 09:19:12 假封单试盘闪撤演练（锁前数秒随时撤单！）')}
                                >
                                  09:19 闪撤试盘
                                </button>
                                <button
                                  className="ctrl-btn danger"
                                  style={{ justifyContent: 'center' }}
                                  onClick={() => handleControl({ jump_session: 'OPEN_AUCTION_LOCKED' }, '已跳至 09:20 开盘集合竞价（禁止撤单！）')}
                                >
                                  09:20 竞价(锁撤)
                                </button>
                                <button
                                  className="ctrl-btn"
                                  style={{ justifyContent: 'center' }}
                                  onClick={() => handleControl({ jump_session: 'MORNING' }, '已跳至 09:30 早盘连续竞价')}
                                >
                                  09:30 连续竞价
                                </button>
                                <button
                                  className="ctrl-btn gold-btn"
                                  style={{ justifyContent: 'center' }}
                                  onClick={() => handleControl({ jump_session: 'CLOSE_AUCTION' }, '已跳至 14:57 收盘集合竞价（禁止撤单！）')}
                                >
                                  14:57 收盘竞价
                                </button>
                                <button
                                  className="ctrl-btn"
                                  style={{ gridColumn: '1 / -1', justifyContent: 'center', color: '#722ed1', borderColor: '#d3adf7', background: '#f9f0ff', fontWeight: 600 }}
                                  onClick={() => handleControl({ jump_session: 'AFTER_HOURS' }, '已跳至 15:05 科创板/创业板盘后固定价格交易（仅收盘价撮合）')}
                                >
                                  15:05 盘后固定定价（科创板 688 / 创业板 300）
                                </button>
                              </div>
                            </div>

                            {/* Quick Multi-Day Simulation & Realism Console Entry */}
                            <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 5 }}>
                              <div className="muted" style={{ fontSize: 11 }}>全市场主力画线连演 & 6支柱实盘拟真体检</div>
                              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1.3fr', gap: 5 }}>
                                <button
                                  className="ctrl-btn danger"
                                  style={{ justifyContent: 'center' }}
                                  disabled={quickSimBusy}
                                  onClick={() => handleQuickSimulateDays(5)}
                                >
                                  连演+5日
                                </button>
                                <button
                                  className="ctrl-btn danger"
                                  style={{ justifyContent: 'center' }}
                                  disabled={quickSimBusy}
                                  onClick={() => handleQuickSimulateDays(20)}
                                >
                                  连演+20日
                                </button>
                                <button
                                  className="ctrl-btn"
                                  style={{ justifyContent: 'center', color: '#1677ff', borderColor: '#91caff' }}
                                  onClick={() => openProLab('realism')}
                                >
                                  <Gauge size={11} /> 拟真评分/自愈
                                </button>
                              </div>
                            </div>

                            {/* Realistic Exchange Network Latency */}
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                              <span style={{ fontSize: 12, color: '#555' }}>通道撮合延迟</span>
                              <select
                                className="ctrl-select mono"
                                value={status?.latency_ms ?? 0}
                                onChange={(e) =>
                                  handleControl(
                                    { latency_ms: parseInt(e.target.value, 10) },
                                    `撮合通道延迟已设为 ${e.target.value}ms`,
                                  )
                                }
                              >
                                <option value={0}>0ms（极速直连）</option>
                                <option value={40}>40ms（机构VIP通道）</option>
                                <option value={180}>180ms（普通散户网络）</option>
                                <option value={500}>500ms（高峰拥堵易被抢单）</option>
                              </select>
                            </div>
                          </>
                        ) : (
                          <>
                            <button
                              className="ctrl-btn gold-btn"
                              style={{ justifyContent: 'center' }}
                              onClick={() => handleControl({ clone_live_to_sim: true }, `已克隆 ${stockName} 真实五档进仿真引擎`)}
                            >
                              <ArrowRightLeft size={12} /> 克隆当前实盘盘口进仿真
                            </button>
                            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                              <input
                                type="checkbox"
                                checked={!!status?.allow_live_after_hours}
                                onChange={(e) => handleControl({ allow_live_after_hours: e.target.checked })}
                              />
                              休市时允许按实盘快照演练
                            </label>
                          </>
                        )}

                        <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
                          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                            <input
                              type="checkbox"
                              checked={!!status?.t_plus_1_enabled}
                              onChange={(e) => handleControl({ t_plus_1_enabled: e.target.checked })}
                            />
                            严格开启 A 股 T+1 交收限制
                          </label>
                          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                            <input
                              type="checkbox"
                              checked={status?.price_cage_enabled !== false}
                              onChange={(e) => handleControl({ price_cage_enabled: e.target.checked })}
                            />
                            开启全面注册制 2% 价格笼子校验
                          </label>
                          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                            <input
                              type="checkbox"
                              checked={!!status?.risk_enabled}
                              onChange={(e) =>
                                handleControl(
                                  { risk_enabled: e.target.checked },
                                  e.target.checked
                                    ? `机构风控已开启（单票上限 ${status?.max_single_position_pct || 40}% · 日亏 ${status?.max_daily_loss_pct || 5}% 熔断）`
                                    : '机构风控护栏已关闭',
                                )
                              }
                            />
                            机构风控护栏（单票≤{status?.max_single_position_pct || 40}% / 日亏-{status?.max_daily_loss_pct || 5}%熔断）
                          </label>
                          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                            <input
                              type="checkbox"
                              checked={soundEnabled}
                              onChange={(e) => setSoundEnabled(e.target.checked)}
                            />
                            开启成交 / 条件单提示音
                          </label>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
                );
              })()}

              {/* Exact 10jqka Full 12-Period Bar (Matching Recording!) */}
              <div className="sp-period-bar">
                <div className="sp-period-tabs">
                  {(
                    [
                      ['intraday', '分时'],
                      ['5d', '五日'],
                      ['1d', '日K'],
                      ['1w', '周K'],
                      ['1M', '月K'],
                      ['1Q', '季K'],
                      ['1Y', '年K'],
                      ['120m', '120分'],
                      ['60m', '60分'],
                      ['30m', '30分'],
                      ['15m', '15分'],
                      ['5m', '5分'],
                      ['1m', '1分'],
                    ] as Array<[ChartTab, string]>
                  ).map(([k, label]) => (
                    <button
                      key={k}
                      className={`chart-tab ${dualChart ? (k === 'intraday' || k === dualKlineTab ? 'active' : '') : chartTab === k ? 'active' : ''}`}
                      onClick={() => {
                        setHoveredBar(null);
                        if (dualChart && k !== 'intraday' && k !== '5d') {
                          setDualKlineTab(k);
                        } else {
                          if (dualChart && k === '5d') setDualChart(false);
                          setChartTab(k);
                          if (k !== 'intraday' && k !== '5d') setDualKlineTab(k);
                        }
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                  {showChipOverlay && chipAsOfDate && (
                    <button
                      className="ctrl-btn"
                      style={{ height: 24, fontSize: 11, color: '#ad6800', borderColor: '#ffd591', background: '#fff7e6', padding: '0 6px' }}
                      onClick={() => setChipAsOfDate(null)}
                      title="当前展示历史日期筹码峰，点击恢复最新实时筹码分布"
                    >
                      📅 {chipAsOfDate.slice(5)} ×
                    </button>
                  )}
                  <button
                    className={`ctrl-btn ${showBenchOverlay ? 'danger' : ''}`}
                    style={{ height: 24, fontSize: 11.5 }}
                    onClick={() => {
                      const next = !showBenchOverlay;
                      setShowBenchOverlay(next);
                      if (!next) {
                        setCustomBenchSym(null);
                        setPeerKlineOverlay(null);
                      } else if (chartTab !== 'intraday' && !dualChart) {
                        // When enabling comparison on 日K, default immediately to a top peer stock from watchlist!
                        const peerCand = watchlist.find((w) => w.symbol !== activeSymbol);
                        if (peerCand) setCustomBenchSym(peerCand.symbol);
                      }
                    }}
                    title="同花顺叠加对比：分时可叠大盘指数或任意自选股，日K可叠任意同板块/自选股对比超额强弱"
                  >
                    {showBenchOverlay ? '叠对比' : '叠大盘'}
                  </button>
                  {showBenchOverlay && (
                    <select
                      value={customBenchSym || ''}
                      onChange={(e) => setCustomBenchSym(e.target.value || null)}
                      title="选择叠加对比的大盘指数或自选个股"
                      style={{
                        height: 24,
                        maxWidth: 96,
                        fontSize: 11,
                        border: '1px solid #d3adf7',
                        borderRadius: 4,
                        background: '#f9f0ff',
                        color: '#531dab',
                        fontWeight: 600,
                        padding: '0 4px',
                      }}
                    >
                      <option value="">默认大盘</option>
                      <option value="sh000001">上证指数</option>
                      <option value="sz399006">创业板指</option>
                      <option value="sh000688">科创50</option>
                      {watchlist
                        .filter((w) => w.symbol !== activeSymbol)
                        .slice(0, 14)
                        .map((w) => (
                          <option key={w.symbol} value={w.symbol}>
                            ⚔ {w.name}
                          </option>
                        ))}
                    </select>
                  )}
                  <button
                    className={`ctrl-btn ${showChipOverlay ? 'danger' : ''}`}
                    style={{ height: 24, fontSize: 11.5 }}
                    onClick={() => {
                      const next = !showChipOverlay;
                      setShowChipOverlay(next);
                      if (!next) setChipAsOfDate(null);
                      if (next && (chartTab === 'intraday' || chartTab === '5d') && !dualChart) setChartTab('1d');
                    }}
                    title="同花顺右侧筹码分布直方图 (CYQ)：红=获利盘 / 蓝=套牢盘 / 金线=平均成本；右键K线可查任意历史日期筹码峰"
                  >
                    筹码CYQ
                  </button>
                  <button
                    className={`ctrl-btn ${dualChart ? 'danger' : ''}`}
                    style={{ height: 24, fontSize: 11.5 }}
                    onClick={() => setDualChart((v) => !v)}
                    title="同花顺专业双图同屏：左侧实时分时 + 右侧 K 线并排联动"
                  >
                    <Columns2 size={12} />
                    {dualChart ? '单图模式' : '双图同屏'}
                  </button>
                  <button
                    className="ctrl-btn"
                    style={{ height: 24, fontSize: 11.5 }}
                    onClick={() => setTradeDockOpen((v) => !v)}
                  >
                    {tradeDockOpen ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
                    {tradeDockOpen ? '收起下单栏' : '展开下单栏'}
                  </button>
                </div>
              </div>

              {/* Pure-White High-DPI Interactive Chart Canvas (Single OR Dual-Chart Split View!) */}
              {dualChart ? (
                <div style={{ flex: 1, minHeight: 190, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 1, background: '#e5e7eb' }}>
                  <div style={{ position: 'relative', display: 'flex', minWidth: 0, minHeight: 0, background: '#fff' }}>
                    <span style={{ position: 'absolute', top: 22, right: 64, zIndex: 11, fontSize: 10, padding: '1px 6px', borderRadius: 3, background: 'rgba(255,36,54,0.08)', color: '#ff2436', fontWeight: 700, pointerEvents: 'none' }}>
                      实时分时
                    </span>
                    <MarketChart
                      tab="intraday"
                      prevClose={orderbook?.prev_close || 1}
                      limitUp={orderbook?.limit_up || 1}
                      limitDown={orderbook?.limit_down || 0.01}
                      simTimeStr={orderbook?.sim_time_str}
                      showMA={false}
                      showBOLL={false}
                      benchmarkOverlay={showBenchOverlay ? benchIntraday : null}
                      subIndicator="VOL"
                      drawTool="cursor"
                      lastPrice={orderbook?.last_price}
                      positionCost={account?.positions.find((p) => p.symbol === activeSymbol)?.avg_cost ?? null}
                      openOrders={orders}
                      algoTasks={algoTasks}
                      onModifyOrder={handleModifyOrder}
                      onModifyAlgo={handleModifyAlgo}
                      onQuickConditional={handleQuickConditional}
                      onQuickAlert={async (price, metric) => {
                        try {
                          await api.createAlert({ symbol: activeSymbol, metric, threshold: price, one_shot: true });
                          const ls = await api.listAlerts();
                          setServerAlerts(ls.alerts || []);
                          notify(`已右键设置预警：${stockName} ${metric === 'PRICE_GTE' ? '上穿 ≥' : '下破 ≤'} ¥${price.toFixed(2)}`, 'ok');
                        } catch (err: any) {
                          notify(`创建预警失败：${err?.message || err}`, 'err');
                        }
                      }}
                      onQuickOrderPrice={(price, side) => {
                        setTradeDockOpen(true);
                        setPickedPrice({ price, side, seq: Date.now() });
                      }}
                      intraday={intraday}
                      klines={klines}
                      fills={fills}
                      focusedFill={inspectedFill?.fill.symbol === activeSymbol ? inspectedFill.fill : null}
                      symbol={activeSymbol}
                      onHoverBar={setHoveredBar}
                    />
                  </div>
                  <div style={{ position: 'relative', display: 'flex', minWidth: 0, minHeight: 0, background: '#fff' }}>
                    <span style={{ position: 'absolute', top: 22, right: 64, zIndex: 11, fontSize: 10, padding: '1px 6px', borderRadius: 3, background: 'rgba(22,119,255,0.08)', color: '#1677ff', fontWeight: 700, pointerEvents: 'none' }}>
                      {dualKlineTab.toUpperCase()} 联动
                    </span>
                    <MarketChart
                      tab={dualKlineTab}
                      prevClose={orderbook?.prev_close || 1}
                      limitUp={orderbook?.limit_up || 1}
                      limitDown={orderbook?.limit_down || 0.01}
                      simTimeStr={orderbook?.sim_time_str}
                      showMA={showMA}
                      showBOLL={showBOLL}
                      showMainForceLines={showMainForceLines}
                      showChipOverlay={showChipOverlay}
                      chipProfile={chipProfile}
                      chipAsOfDate={chipAsOfDate}
                      onInspectChipAsOf={(d) => {
                        setChipAsOfDate(d);
                        if (d) setShowChipOverlay(true);
                      }}
                      mainForceLevels={
                        activeCampaign
                          ? {
                              cost: activeCampaign.main_force_cost,
                              neckline: activeCampaign.neckline_price,
                              boxHigh: activeCampaign.box_high,
                              boxLow: activeCampaign.box_low,
                              stageCn: activeCampaign.stage_cn,
                            }
                          : null
                      }
                      subIndicator={subIndicator}
                      onChangeSubIndicator={setSubIndicator}
                      drawTool={drawTool}
                      clearDrawSeq={clearDrawSeq}
                      onFinishDrawTool={() => setDrawTool('cursor')}
                      lastPrice={orderbook?.last_price}
                      positionCost={account?.positions.find((p) => p.symbol === activeSymbol)?.avg_cost ?? null}
                      openOrders={orders}
                      algoTasks={algoTasks}
                      onModifyOrder={handleModifyOrder}
                      onModifyAlgo={handleModifyAlgo}
                      onQuickConditional={handleQuickConditional}
                      onQuickAlert={async (price, metric) => {
                        try {
                          await api.createAlert({ symbol: activeSymbol, metric, threshold: price, one_shot: true });
                          const ls = await api.listAlerts();
                          setServerAlerts(ls.alerts || []);
                          notify(`已右键设置预警：${stockName} ${metric === 'PRICE_GTE' ? '上穿 ≥' : '下破 ≤'} ¥${price.toFixed(2)}`, 'ok');
                        } catch (err: any) {
                          notify(`创建预警失败：${err?.message || err}`, 'err');
                        }
                      }}
                      onQuickOrderPrice={(price, side) => {
                        setTradeDockOpen(true);
                        setPickedPrice({ price, side, seq: Date.now() });
                      }}
                      intraday={intraday}
                      klines={klines}
                      fills={fills}
                      focusedFill={inspectedFill?.fill.symbol === activeSymbol ? inspectedFill.fill : null}
                      symbol={activeSymbol}
                      onHoverBar={setHoveredBar}
                    />
                  </div>
                </div>
              ) : (
                <div style={{ position: 'relative', flex: 1, minHeight: 190, display: 'flex', minWidth: 0 }}>
                {inspectedFill && inspectedFill.fill.symbol === activeSymbol && (
                  <div
                    className="mono"
                    style={{
                      position: 'absolute',
                      top: 24,
                      left: 14,
                      zIndex: 18,
                      maxWidth: 420,
                      background: 'rgba(255, 251, 235, 0.96)',
                      border: '1px solid #f59e0b',
                      borderRadius: 7,
                      padding: '6px 10px',
                      boxShadow: '0 8px 20px rgba(15, 23, 42, 0.14)',
                      fontSize: 11,
                      color: '#334155',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 3,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span
                          style={{
                            padding: '1px 5px',
                            borderRadius: 3,
                            fontWeight: 800,
                            color: '#fff',
                            background: inspectedFill.fill.side === 'BUY' ? '#ff2436' : '#0284c7',
                          }}
                        >
                          {inspectedFill.fill.side === 'BUY' ? '买' : '卖'}
                        </span>
                        <b style={{ color: '#0f172a' }}>
                          ⚡ 成交复盘 · {inspectedFill.fill.name}
                        </b>
                        <span style={{ color: '#92400e', fontSize: 10.5 }}>
                          {inspectedFill.fill.sim_date ? `${inspectedFill.fill.sim_date} ` : ''}
                          {inspectedFill.fill.time_str}
                        </span>
                      </div>
                      <button
                        style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#92400e', padding: 0 }}
                        onClick={() => setInspectedFill(null)}
                        title="关闭复盘定位"
                      >
                        <X size={13} />
                      </button>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '3px 10px', color: '#1e293b' }}>
                      <span>
                        成交 <b>¥{fmtNum(inspectedFill.fill.price)}</b> × {inspectedFill.fill.lots}手 ({fmtMoney(inspectedFill.fill.amount)})
                      </span>
                      <span>
                        角色: <b>{inspectedFill.fill.role === 'MAKER' ? '挂单MAKER' : '吃单TAKER'}</b>
                      </span>
                      {inspectedFill.order && (
                        <span style={{ color: inspectedFill.order.slippage_bps > 0 ? '#cf1322' : '#009c67', fontWeight: 700 }}>
                          滑点: {inspectedFill.order.slippage_bps >= 0 ? '+' : ''}
                          {inspectedFill.order.slippage_bps.toFixed(1)}bp
                        </span>
                      )}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, fontSize: 10.5, color: '#64748b' }}>
                      <span>
                        佣金 ¥{inspectedFill.fill.commission.toFixed(2)} + 印花税 ¥{inspectedFill.fill.stamp_duty.toFixed(2)} = 总费{' '}
                        <b style={{ color: '#b45309' }}>¥{inspectedFill.fill.total_fee.toFixed(2)}</b> (
                        {((inspectedFill.fill.total_fee / Math.max(1, inspectedFill.fill.amount)) * 10000).toFixed(1)}bp)
                      </span>
                      {inspectedFill.fill.sim_date && (
                        <button
                          className="ctrl-btn"
                          style={{ height: 19, padding: '0 6px', fontSize: 10, borderColor: '#f59e0b', color: '#b45309', background: '#fff' }}
                          onClick={() => {
                            setChipAsOfDate(inspectedFill.fill.sim_date || null);
                            setShowChipOverlay(true);
                          }}
                        >
                          查当日筹码CYQ
                        </button>
                      )}
                    </div>
                    {inspectedFill.order?.liquidity_note && (
                      <div style={{ fontSize: 10.5, color: '#78350f', borderTop: '1px dashed #fde68a', paddingTop: 2 }}>
                        盘口回执：{inspectedFill.order.liquidity_note}
                      </div>
                    )}
                  </div>
                )}
                <MarketChart
                  tab={chartTab}
                  prevClose={orderbook?.prev_close || 1}
                  limitUp={orderbook?.limit_up || 1}
                  limitDown={orderbook?.limit_down || 0.01}
                  simTimeStr={orderbook?.sim_time_str}
                  showMA={showMA}
                  showBOLL={showBOLL}
                  showMainForceLines={showMainForceLines}
                  showChipOverlay={showChipOverlay}
                  chipProfile={chipProfile}
                  chipAsOfDate={chipAsOfDate}
                  benchmarkOverlay={showBenchOverlay ? benchIntraday : null}
                  peerKlineOverlay={showBenchOverlay ? peerKlineOverlay : null}
                  onInspectChipAsOf={(d) => {
                    setChipAsOfDate(d);
                    if (d) setShowChipOverlay(true);
                  }}
                  mainForceLevels={
                    activeCampaign
                      ? {
                          cost: activeCampaign.main_force_cost,
                          neckline: activeCampaign.neckline_price,
                          boxHigh: activeCampaign.box_high,
                          boxLow: activeCampaign.box_low,
                          stageCn: activeCampaign.stage_cn,
                        }
                      : null
                  }
                  subIndicator={subIndicator}
                  onChangeSubIndicator={setSubIndicator}
                  drawTool={drawTool}
                  clearDrawSeq={clearDrawSeq}
                  onFinishDrawTool={() => setDrawTool('cursor')}
                  lastPrice={orderbook?.last_price}
                  positionCost={account?.positions.find((p) => p.symbol === activeSymbol)?.avg_cost ?? null}
                  openOrders={orders}
                  algoTasks={algoTasks}
                  onModifyOrder={handleModifyOrder}
                  onModifyAlgo={handleModifyAlgo}
                  onQuickConditional={handleQuickConditional}
                  onQuickAlert={async (price, metric) => {
                    try {
                      await api.createAlert({ symbol: activeSymbol, metric, threshold: price, one_shot: true });
                      const ls = await api.listAlerts();
                      setServerAlerts(ls.alerts || []);
                      notify(`已右键设置预警：${stockName} ${metric === 'PRICE_GTE' ? '上穿 ≥' : '下破 ≤'} ¥${price.toFixed(2)}`, 'ok');
                    } catch (err: any) {
                      notify(`创建预警失败：${err?.message || err}`, 'err');
                    }
                  }}
                  onQuickOrderPrice={(price, side) => {
                    setTradeDockOpen(true);
                    setPickedPrice({ price, side, seq: Date.now() });
                  }}
                  intraday={intraday}
                  intraday5d={intraday5d}
                  klines={klines}
                  fills={fills}
                  focusedFill={inspectedFill?.fill.symbol === activeSymbol ? inspectedFill.fill : null}
                  symbol={activeSymbol}
                  onHoverBar={setHoveredBar}
                />
                </div>
              )}

              {/* Wide ~1000px Bottom Order Ticket + Blotter Dock (Zero Clipping!) */}
              {tradeDockOpen && (
                <section className="sp-trade-dock">
                  <OrderTicket
                    symbol={activeSymbol}
                    stockName={stockName}
                    orderbook={orderbook}
                    account={account}
                    pickedPrice={pickedPrice}
                    forcedSide={forcedSide}
                    onOrderSubmitted={() => {}}
                    onNotify={notify}
                    onOpenAlgoTab={() => {
                      setTradeDockOpen(true);
                      setBlotterTab('algo');
                    }}
                  />

                  <BottomBlotter
                    activeSymbol={activeSymbol}
                    activePrice={orderbook?.symbol === activeSymbol ? (orderbook.last_price || 0) : 0}
                    activeTab={blotterTab}
                    onTabChange={setBlotterTab}
                    account={account}
                    orders={orders}
                    fills={fills}
                    cashFlows={cashFlows}
                    algoTasks={algoTasks}
                    arena={arena}
                    modelLogs={modelLogs}
                    demoBotEnabled={!!status?.demo_bot_enabled || !!arena?.any_enabled}
                    onSelectSymbol={handleSelectSymbol}
                    onInspectKline={(sym) => {
                      if (sym !== activeSymbol) handleSelectSymbol(sym);
                      setChartTab('1d');
                      loadChartData(sym, '1d');
                    }}
                    focusedFillId={inspectedFill?.fill.fill_id ?? null}
                    onInspectFill={(fill, order) => {
                      if (fill.symbol !== activeSymbol) handleSelectSymbol(fill.symbol);
                      setChartTab('1d');
                      loadChartData(fill.symbol, '1d');
                      setInspectedFill({ fill, order });
                      notify(`⚡ 已定位 ${fill.name} ${fill.side === 'BUY' ? '买' : '卖'}${fill.lots}手 @ ¥${fill.price.toFixed(2)} 日K复盘坐标`, 'ok');
                    }}
                    onQuickSell={(sym, _availQty, price, side) => {
                      if (sym !== activeSymbol) handleSelectSymbol(sym);
                      setPickedPrice({ price, side, seq: Date.now() });
                      notify(`已切至卖出 ${sym.slice(2)}，可点「全仓」一键填入全部可卖股数`, 'ok');
                    }}
                    onCancelOrder={async (oid) => {
                      try {
                        await api.cancelOrder(oid);
                        notify(`撤单成功 (${oid})`, 'ok');
                      } catch (e: any) {
                        notify(`撤单失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onCancelAll={async () => {
                      const res = await api.cancelAllOrders();
                      notify(`已撤销 ${res.cancelled_count} 笔挂单`, 'ok');
                    }}
                    onCancelAlgoTask={async (tid) => {
                      try {
                        await api.cancelAlgoTask(tid);
                        notify(`已撤销任务 (${tid})`, 'ok');
                      } catch (e: any) {
                        notify(`撤销失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onToggleArenaBot={async (botId, enabled) => {
                      try {
                        const res = await api.toggleArenaBot(botId, enabled, activeSymbol);
                        setArena(res);
                        notify(
                          botId === 'all'
                            ? enabled
                              ? '多策略 AI 竞技场全员开战！'
                              : '已暂停全部 AI 竞技策略'
                            : `${botId} ${enabled ? '已启动' : '已暂停'}`,
                          'ok',
                        );
                      } catch (e: any) {
                        notify(`操作失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onResetArena={async () => {
                      try {
                        const res = await api.resetArena();
                        setArena(res);
                        notify('已重置全部 AI 策略独立账本至 ¥100万', 'ok');
                      } catch (e: any) {
                        notify(`重置失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onStepArena={async () => {
                      try {
                        const res = await api.stepArena();
                        setArena(res);
                        notify('已触发 AI 竞技策略立即执行一轮盘口决策', 'ok');
                      } catch (e: any) {
                        notify(`执行失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onConfigureArenaBot={async (botId, patch) => {
                      try {
                        const res = await api.configureArenaBot({ bot_id: botId, ...patch });
                        setArena(res);
                        notify(`已更新 ${botId} 策略参数`, 'ok');
                      } catch (e: any) {
                        notify(`参数更新失败：${e?.message || e}`, 'err');
                      }
                    }}
                    onNotify={notify}
                    onToggleDemoBot={handleToggleDemoBot}
                    onRefreshCashFlows={async () => {
                      const res = await api.getCashFlows();
                      setCashFlows(res.items);
                    }}
                  />
                </section>
              )}
            </main>

            {/* 3. Collapsible 356px Right Drawer (盘口 / 主力 / 资金 / 监管 / 财务 / 模型) */}
            {rightDrawerOpen && (
              <OrderBookPanel
                drawerTab={rightDrawerTab}
                symbol={activeSymbol}
                stockName={stockName}
                orderbook={orderbook}
                ticks={ticks}
                account={account}
                modelLogs={modelLogs}
                demoBotEnabled={!!status?.demo_bot_enabled || !!arena?.any_enabled}
                onPickPrice={(price, suggestedSide) => {
                  setTradeDockOpen(true);
                  setPickedPrice({ price, side: suggestedSide, seq: Date.now() });
                }}
                onToggleDemoBot={async (enabled) => {
                  try {
                    const res = await api.toggleArenaBot('all', enabled, activeSymbol);
                    setArena(res);
                    setStatus((prev) => (prev ? { ...prev, demo_bot_enabled: res.any_enabled } : prev));
                    notify(enabled ? 'AI 多策略竞技场已全员开战！' : '已暂停全部 AI 竞技策略', 'ok');
                  } catch (e: any) {
                    notify(`操作失败：${e?.message || e}`, 'err');
                  }
                }}
                onOpenArena={() => {
                  setTradeDockOpen(true);
                  setBlotterTab('model');
                }}
                onOpenProLab={(tab) => openProLab(tab)}
                onSimulateDaysDone={handleSimulateDaysDone}
                onAccountChanged={() => {
                  api.getStatus().then(setStatus).catch(() => {});
                  api.getCashFlows().then((r) => setCashFlows(r.items)).catch(() => {});
                }}
                onNotify={notify}
                onSwitchDrawerTab={(tab) => {
                  setRightDrawerOpen(true);
                  setRightDrawerTab(tab);
                }}
                onClose={() => setRightDrawerOpen(false)}
              />
            )}

            {/* 4. Far-Right 50px Vertical Drawer Rail (All 6 Real Panels + Swagger API) */}
            <div className="right-text-rail">
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'pankou' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'pankou') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('pankou');
                    setRightDrawerOpen(true);
                  }
                }}
              >
                盘口
              </button>
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'zhuli' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'zhuli') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('zhuli');
                    setRightDrawerOpen(true);
                  }
                }}
                title="主力多日画线、连演推演、压单吸筹/托单派发战术剧本、CVD背离、筹码峰CYQ与仿真龙虎榜"
              >
                主力
              </button>
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'zijin' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'zijin') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('zijin');
                    setRightDrawerOpen(true);
                  }
                }}
                title="十档累计深度图、扫盘冲击测算与真实主力资金流向"
              >
                资金流
              </button>
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'jianguan' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'jianguan') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('jianguan');
                    setRightDrawerOpen(true);
                  }
                }}
                title="沪深交易所四级异常交易操盘监管、A股融资融券与做空、多子账户切换与Kill-Switch熔断"
              >
                监管
              </button>
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'caiwu' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'caiwu') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('caiwu');
                    setRightDrawerOpen(true);
                  }
                }}
                title="F10 企业财务报表、分红送转、两融余额与龙虎榜席位"
              >
                财务
              </button>
              <button
                className={`r-rail-tab ${rightDrawerOpen && rightDrawerTab === 'model' ? 'active' : ''}`}
                onClick={() => {
                  if (rightDrawerOpen && rightDrawerTab === 'model') {
                    setRightDrawerOpen(false);
                  } else {
                    setRightDrawerTab('model');
                    setRightDrawerOpen(true);
                  }
                }}
                title="AI 模型交易口与决策日志"
              >
                模型
              </button>
              <a href="/docs" target="_blank" rel="noreferrer" className="r-rail-tab" title="打开 Swagger 开放 API 文档">
                API
              </a>
            </div>
          </div>

          {/* Clickable Bottom Sticky Market Index Bar */}
          <footer className="bottom-index-bar mono">
            <div className="index-items">
              {indices.map((idx) => {
                const cls = idx.change_pct > 0 ? 'up' : idx.change_pct < 0 ? 'down' : 'flat';
                const isBenchActive = showBenchOverlay && benchIntraday?.symbol === idx.symbol;
                return (
                  <button
                    key={idx.symbol}
                    className="index-chip"
                    style={{
                      border: isBenchActive ? '1px solid #d3adf7' : '1px solid transparent',
                      background: isBenchActive ? '#f9f0ff' : 'transparent',
                      borderRadius: 4,
                      cursor: 'pointer',
                      padding: '1px 5px',
                    }}
                    title={`单击将 ${idx.name} 叠加至当前分时图对照（再点取消）；Shift+单击返回首页看指数`}
                    onClick={(ev) => {
                      if (ev.shiftKey) {
                        setHomeIndexSym(idx.symbol);
                        setPageView('home');
                        return;
                      }
                      if (isBenchActive) {
                        setShowBenchOverlay(false);
                        setCustomBenchSym(null);
                      } else {
                        setCustomBenchSym(idx.symbol);
                        setShowBenchOverlay(true);
                        if (chartTab !== 'intraday' && !dualChart) setChartTab('intraday');
                        notify(`已在分时主图叠加 ${idx.name} 基准对照线`, 'ok');
                      }
                    }}
                  >
                    <span className="index-name" style={isBenchActive ? { color: '#722ed1', fontWeight: 700 } : undefined}>
                      {isBenchActive ? '● ' : ''}
                      {idx.name}
                    </span>
                    <span className={cls} style={{ fontWeight: 700 }}>{idx.last_price.toFixed(2)}</span>
                    <span className={cls} style={{ fontSize: 11 }}>
                      {idx.change_pct >= 0 ? '+' : ''}
                      {idx.change_pct.toFixed(2)}%
                    </span>
                  </button>
                );
              })}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0, position: 'relative' }}>
              {watchlist.length > 0 && (() => {
                let upN = 0;
                let dnN = 0;
                let flatN = 0;
                let luN = 0;
                let ldN = 0;
                let sumChg = 0;
                for (const w of watchlist) {
                  sumChg += w.change_pct || 0;
                  if (w.is_limit_up) luN++;
                  if (w.is_limit_down) ldN++;
                  if ((w.change_pct || 0) > 0.005) upN++;
                  else if ((w.change_pct || 0) < -0.005) dnN++;
                  else flatN++;
                }
                const totN = Math.max(1, watchlist.length);
                const upPct = Math.round((upN / totN) * 100);
                const avgChg = sumChg / totN;
                return (
                  <button
                    className="mono"
                    onClick={async () => {
                      const next = !showBreadthPopover;
                      setShowBreadthPopover(next);
                      if (next) {
                        setSimBreadthLoading(true);
                        try {
                          setSimBreadth(await api.getSimMarketBreadth());
                        } catch {
                          // silent fallback
                        } finally {
                          setSimBreadthLoading(false);
                        }
                      }
                    }}
                    title={`全池实时涨跌广度（${totN}股）：上涨 ${upN} / 平盘 ${flatN} / 下跌 ${dnN} · 涨停 ${luN} · 跌停 ${ldN} · 等权均幅 ${avgChg >= 0 ? '+' : ''}${avgChg.toFixed(2)}%（点击展开情绪温度计、7档直方图与跨日ADL曲线）`}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 5,
                      height: 20,
                      padding: '0 7px',
                      borderRadius: 999,
                      border: showBreadthPopover ? '1px solid #ff4d4f' : '1px solid #e2e8f0',
                      background: showBreadthPopover ? '#fff1f0' : '#f8fafc',
                      fontSize: 10.5,
                      cursor: 'pointer',
                      flexShrink: 0,
                      color: '#334155',
                    }}
                  >
                    <span style={{ color: '#e11d48', fontWeight: 700 }}>涨{upN}</span>
                    <span
                      style={{
                        display: 'inline-flex',
                        width: 28,
                        height: 5,
                        borderRadius: 3,
                        overflow: 'hidden',
                        background: '#e2e8f0',
                      }}
                    >
                      <span style={{ width: `${upPct}%`, background: '#ff2436' }} />
                      <span style={{ flex: 1, background: '#00a854' }} />
                    </span>
                    <span style={{ color: '#00a854', fontWeight: 700 }}>跌{dnN}</span>
                    {luN > 0 && <span style={{ color: '#cf1322', fontWeight: 800 }}>🔥{luN}</span>}
                    {ldN > 0 && <span style={{ color: '#047857', fontWeight: 800 }}>❄{ldN}</span>}
                  </button>
                );
              })()}
              <RadarTickerBar
                activeSymbol={activeSymbol}
                onSelectSymbol={(sym) => {
                  handleSelectSymbol(sym);
                  setChartTab('intraday');
                }}
                onQuickAlert={(sym) => {
                  handleSelectSymbol(sym);
                  setShowAlertPopover(true);
                  setShowIndPopover(false);
                  setShowSimPopover(false);
                }}
              />
              <button
                style={{ border: 'none', background: 'transparent', color: '#1677ff', fontSize: 11, cursor: 'pointer', flexShrink: 0 }}
                onClick={() => setShowGuideModal(true)}
                title="打开全部功能直达导览面板"
              >
                导览→
              </button>
            </div>
          </footer>
        </div>
      )}

      {showBreadthPopover && (
        <div className="breadth-popover">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <b style={{ fontSize: 13 }}>🌡️ 市场广度与情绪温度计</b>
              {simBreadth && (
                <span
                  className="mono"
                  style={{
                    fontSize: 10.5,
                    fontWeight: 700,
                    padding: '1px 7px',
                    borderRadius: 10,
                    background: simBreadth.sentiment_score >= 60 ? '#fff1f0' : simBreadth.sentiment_score <= 40 ? '#f0fdf4' : '#f8fafc',
                    color: simBreadth.sentiment_score >= 60 ? '#cf1322' : simBreadth.sentiment_score <= 40 ? '#047857' : '#334155',
                    border: '1px solid #e2e8f0',
                  }}
                >
                  {simBreadth.sentiment_score.toFixed(0)}分 · {simBreadth.sentiment_label}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              <button
                className="ctrl-btn"
                style={{ height: 22, padding: '0 6px', fontSize: 10.5 }}
                disabled={simBreadthLoading}
                onClick={async () => {
                  setSimBreadthLoading(true);
                  try {
                    setSimBreadth(await api.getSimMarketBreadth());
                  } finally {
                    setSimBreadthLoading(false);
                  }
                }}
              >
                <RefreshCw size={10} /> 刷新
              </button>
              <button
                className="icon-btn"
                style={{ width: 22, height: 22 }}
                onClick={() => setShowBreadthPopover(false)}
                title="关闭"
              >
                <X size={13} />
              </button>
            </div>
          </div>

          {simBreadthLoading && !simBreadth ? (
            <div style={{ fontSize: 11.5, color: '#888', textAlign: 'center', padding: '18px 0' }}>
              正在聚合全池涨跌分布与跨日 ADL 曲线...
            </div>
          ) : simBreadth ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {/* KPI Strip */}
              <div className="mono" style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 5 }}>
                <div style={{ background: '#f8fafc', border: '1px solid #eaedf3', borderRadius: 6, padding: '5px 6px' }}>
                  <div style={{ fontSize: 10, color: '#64748b' }}>涨 / 平 / 跌</div>
                  <div style={{ fontSize: 11.5, fontWeight: 700, marginTop: 2 }}>
                    <span className="up">{simBreadth.up_count}</span>/<span>{simBreadth.flat_count}</span>/
                    <span className="down">{simBreadth.down_count}</span>
                  </div>
                </div>
                <div style={{ background: '#f8fafc', border: '1px solid #eaedf3', borderRadius: 6, padding: '5px 6px' }}>
                  <div style={{ fontSize: 10, color: '#64748b' }}>中位涨跌幅</div>
                  <div className={simBreadth.median_change_pct >= 0 ? 'up' : 'down'} style={{ fontSize: 11.5, fontWeight: 700, marginTop: 2 }}>
                    {simBreadth.median_change_pct >= 0 ? '+' : ''}
                    {simBreadth.median_change_pct.toFixed(2)}%
                  </div>
                </div>
                <div style={{ background: '#f8fafc', border: '1px solid #eaedf3', borderRadius: 6, padding: '5px 6px' }}>
                  <div style={{ fontSize: 10, color: '#64748b' }}>涨跌停 / 炸板</div>
                  <div style={{ fontSize: 11.5, fontWeight: 700, marginTop: 2 }}>
                    <span className="up">{simBreadth.limit_up_count}</span>/<span className="down">{simBreadth.limit_down_count}</span>
                    <span style={{ fontSize: 10, color: '#64748b' }}> ({simBreadth.broken_board_rate_pct.toFixed(0)}%)</span>
                  </div>
                </div>
                <div style={{ background: '#f8fafc', border: '1px solid #eaedf3', borderRadius: 6, padding: '5px 6px' }}>
                  <div style={{ fontSize: 10, color: '#64748b' }}>全池成交 / ADL</div>
                  <div style={{ fontSize: 10.5, fontWeight: 700, marginTop: 2, whiteSpace: 'nowrap' }}>
                    {simBreadth.total_turnover_yi.toFixed(0)}亿 · {simBreadth.adl_current >= 0 ? '+' : ''}
                    {simBreadth.adl_current}
                  </div>
                </div>
              </div>

              {/* Mainline Rotation Banner */}
              <div style={{ background: '#fff7e6', border: '1px solid #ffd591', borderRadius: 6, padding: '5px 8px', fontSize: 11, color: '#873800', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <span>
                  🔥 主线 <b>{simBreadth.active_mainline_sector}</b> ({simBreadth.mainline_phase_cn}) · 龙头 <b>{simBreadth.mainline_leader_name || '--'}</b>
                </span>
                <span style={{ fontSize: 10.5, color: '#64748b', flexShrink: 0 }}>
                  跷跷板: {simBreadth.defensive_counter_sector || '--'}
                </span>
              </div>

              {/* 7-Bucket Advance/Decline Histogram */}
              <div style={{ background: '#fafbfc', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 8px' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: '#334155', marginBottom: 6 }}>
                  📊 7档涨跌幅分布直方图 (共 {simBreadth.total_count} 只 · 上涨占比 {simBreadth.up_ratio_pct.toFixed(1)}%)
                </div>
                {(() => {
                  const maxCnt = Math.max(1, ...simBreadth.buckets.map((b) => b.count));
                  return (
                    <div style={{ display: 'grid', gridTemplateColumns: `repeat(${Math.max(1, simBreadth.buckets.length)}, 1fr)`, gap: 4, alignItems: 'end', height: 82 }}>
                      {simBreadth.buckets.map((bk) => {
                        const hPct = Math.max(8, Math.round((bk.count / maxCnt) * 44));
                        const col = bk.tone === 'up' ? '#ff4d4f' : bk.tone === 'down' ? '#10b981' : '#94a3b8';
                        return (
                          <div key={bk.label} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
                            <span className="mono" style={{ fontSize: 10, fontWeight: 700, color: col }}>{bk.count}</span>
                            <div style={{ width: '78%', height: hPct, borderRadius: '3px 3px 0 0', background: col, opacity: 0.88 }} />
                            <span className="mono" style={{ fontSize: 9.5, color: '#64748b', whiteSpace: 'nowrap' }}>{bk.label}</span>
                          </div>
                        );
                      })}
                    </div>
                  );
                })()}
              </div>

              {/* Multi-Day ADL Sparkline */}
              {simBreadth.adl_history.length >= 1 && (() => {
                const pts = simBreadth.adl_history;
                const vals = pts.map((p) => p.adl);
                const minV = Math.min(0, ...vals);
                const maxV = Math.max(1, ...vals);
                const span = Math.max(1, maxV - minV);
                const W = 336;
                const H = 44;
                const poly = pts
                  .map((p, i) => {
                    const x = pts.length === 1 ? W / 2 : (i / (pts.length - 1)) * (W - 12) + 6;
                    const y = H - 6 - ((p.adl - minV) / span) * (H - 12);
                    return `${x.toFixed(1)},${y.toFixed(1)}`;
                  })
                  .join(' ');
                const zeroY = H - 6 - ((0 - minV) / span) * (H - 12);
                const isPos = simBreadth.adl_current >= 0;
                return (
                  <div style={{ background: '#f8fafc', border: '1px solid #edf0f5', borderRadius: 6, padding: '6px 8px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontSize: 11, fontWeight: 700, color: '#334155' }}>📈 跨日累计腾落指数 (ADL · D1–D{simBreadth.trading_day})</span>
                      <span className={`mono ${isPos ? 'up' : 'down'}`} style={{ fontSize: 11, fontWeight: 700 }}>
                        {isPos ? '+' : ''}{simBreadth.adl_current}
                      </span>
                    </div>
                    <svg width={W} height={H} style={{ display: 'block', width: '100%', height: H }}>
                      <line x1={4} y1={zeroY} x2={W - 4} y2={zeroY} stroke="#cbd5e1" strokeDasharray="3 3" strokeWidth={1} />
                      {pts.length >= 2 ? (
                        <polyline fill="none" stroke={isPos ? '#e11d48' : '#059669'} strokeWidth={2} points={poly} />
                      ) : (
                        <circle cx={W / 2} cy={H - 6 - ((pts[0].adl - minV) / span) * (H - 12)} r={3.5} fill={isPos ? '#e11d48' : '#059669'} />
                      )}
                    </svg>
                  </div>
                );
              })()}

              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  className="ctrl-btn danger"
                  style={{ flex: 1, justifyContent: 'center', height: 26, fontSize: 11.5, fontWeight: 700 }}
                  onClick={() => {
                    setShowBreadthPopover(false);
                    setPageView('market');
                  }}
                >
                  行情全景热力图 →
                </button>
                <button
                  className="ctrl-btn"
                  style={{ height: 26, padding: '0 9px', fontSize: 11.5 }}
                  disabled={quickSimBusy}
                  onClick={async () => {
                    await handleQuickSimulateDays(5);
                    try {
                      setSimBreadth(await api.getSimMarketBreadth());
                    } catch {
                      // ignore
                    }
                  }}
                >
                  ⏩ +5日演进ADL
                </button>
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* Multi-Day Simulation Debrief & Main-Force K-Line Replay Cockpit */}
      {multiDayDebrief && showMultiDayDebrief && (
        <MultiDayDebriefModal
          data={multiDayDebrief}
          busy={quickSimBusy}
          activeSymbol={activeSymbol}
          onStepDays={handleQuickSimulateDays}
          onSelectSymbol={(sym) => {
            handleSelectSymbol(sym);
            setChartTab('1d');
          }}
          onClose={() => setShowMultiDayDebrief(false)}
        />
      )}

      {/* Historical Strategy Backtest Lab Modal */}
      {showBacktestModal && (
        <Suspense fallback={null}>
          <BacktestModal
            symbol={activeSymbol}
            stockName={stockName}
            initialLabMode={backtestInitialMode}
            onClose={() => {
              setShowBacktestModal(false);
              setBacktestInitialMode('single');
            }}
          />
        </Suspense>
      )}

      {/* Blind K-Line & Main-Force Cycle Trainer Modal */}
      {showTrainerModal && (
        <Suspense fallback={null}>
          <KlineTrainerModal
            onJumpToSymbol={(sym) => {
              handleOpenStock(sym);
              setChartTab('1d');
            }}
            onNotify={notify}
            onClose={() => setShowTrainerModal(false)}
          />
        </Suspense>
      )}

      {/* Pro Lab Command Center Modal (26-Stock K-Line Audit / 6-Pillar Realism / Radar / Surveillance & Stress Test / Replay) */}
      {showProLabModal && (
        <Suspense fallback={null}>
          <ProLabModal
            initialTab={proLabTab}
            initialQuantSub={proLabQuantSub}
            activeSymbol={activeSymbol}
            activeStockName={stockName}
            onSelectSymbol={(sym) => {
              handleOpenStock(sym);
              setChartTab('1d');
            }}
            onSimulateDaysDone={handleSimulateDaysDone}
            onNotify={notify}
            onClose={() => setShowProLabModal(false)}
          />
        </Suspense>
      )}

      {/* Honest 1-Click Direct Functional Directory Modal (功能导览 — Every Row Opens the Real Feature!) */}
      {showGuideModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.42)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 310,
          }}
          onClick={() => setShowGuideModal(false)}
        >
          <div
            style={{
              width: 680,
              maxWidth: '94vw',
              maxHeight: '86vh',
              overflowY: 'auto',
              background: '#ffffff',
              border: '1px solid #e5e7eb',
              borderRadius: 10,
              padding: 18,
              boxShadow: '0 18px 48px rgba(0,0,0,0.18)',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #f0f0f0', paddingBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Compass size={18} color="#ff2436" />
                <b style={{ fontSize: 16, color: '#1f1f1f' }}>全部真实功能直达导览</b>
                <span className="muted" style={{ fontSize: 12 }}>点击右侧按钮立即跳转至对应真实入口</span>
              </div>
              <button className="drawer-close-btn" onClick={() => setShowGuideModal(false)}>
                <X size={17} />
              </button>
            </div>

            <div
              className="mono"
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: '6px 12px',
                padding: '7px 10px',
                borderRadius: 6,
                background: '#f5f8ff',
                border: '1px solid #d6e4ff',
                fontSize: 11,
                color: '#1d39c4',
              }}
            >
              <b>⌨ 快捷操作：</b>
              <span><b>Ctrl+K</b> 命令面板</span>
              <span><b>F1</b> 闪电买</span>
              <span><b>F2</b> 闪电卖</span>
              <span><b>D</b> 切分时/日K</span>
              <span><b>Shift+点选</b> K线测距尺</span>
              <span><b>主图右键</b> 预警/填单/水平线</span>
              <span><b>?</b> 功能导览</span>
              <span><b>Esc</b> 退出画线/关闭</span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              {[
                {
                  title: '1. 主力多日画线周期 · 一键连演多日',
                  where: '右侧窄栏「主力」或顶部「+5日」',
                  desc: '查看吸筹/黄金坑/主升/派发阶段、MA5/10/20、MACD/BOLL高阶形态，一键连演1/5/10/20日',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('zhuli');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '2. 盘口战术剧本 (压单吸筹/托单派发) & 消息催化',
                  where: '右侧「主力」→「盘口战术」子页',
                  desc: '实时 CVD 订单流背离、暗盘冰山与假压单检测，一键演练压单吸筹/洗盘挖坑/利好共振',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('zhuli');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '3. 全市场 26 股 K 线工艺审计 & 主线轮动',
                  where: '顶部导航「主力/拟真台」→ Tab 1',
                  desc: '一览全市场26股主力阶段、当前领涨主线/龙头/防御跷跷板、同步连演5~30日并点击直达看图',
                  action: () => openProLab('kline-audit'),
                },
                {
                  title: '4. 6 支柱实盘拟真度总评分卡 & 一键闭环自愈',
                  where: '顶部导航「主力/拟真台」→ Tab 2',
                  desc: 'L2五档、1m典型事实、逐笔微结构、跨股PCA、6时段U型曲线与制度评分，一键实盘自愈对齐',
                  action: () => openProLab('realism'),
                },
                {
                  title: '5. 沪深交易所 4 级操盘监管 & Kill-Switch 熔断',
                  where: '右侧窄栏「监管」或「主力/拟真台」Tab 4',
                  desc: '拉抬打压/闪撤幌骗/对倒/尾盘拉升实时计分与四级递进限制，支持整改申诉与全局紧急熔断',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('jianguan');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '6. A 股融资融券 / 融券做空 & 多子账户隔离',
                  where: '右侧窄栏「监管」→「两融/做空」与「多账户」',
                  desc: '开启最高2.5x融资融券、维持担保比例监控、真实融券卖出与买券还券、多策略子账户自由切换',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('jianguan');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '7. 短线精灵异动雷达 · 情绪周期 · ¥100万冲击矩阵',
                  where: '顶部导航「主力/拟真台」→ Tab 3',
                  desc: '全市场火箭发射/封板/炸板/登榜异动流、情绪冰点-高潮温度计、跨盘股大单真实滑点对比',
                  action: () => openProLab('radar'),
                },
                {
                  title: '8. 组合 VaR 股灾压力测试 & 机构级 TCA 归因',
                  where: '顶部导航「主力/拟真台」→ Tab 4',
                  desc: '沪深300 Beta、1日VaR/CVaR、大盘暴跌情景强平预警与分标的 Maker/Taker 滑点成本分析',
                  action: () => openProLab('risk'),
                },
                {
                  title: '9. 盘口录制逐帧回放 & A 股除权除息演练',
                  where: '顶部导航「主力/拟真台」→ Tab 5',
                  desc: '录制并逐帧回放仿真/实盘盘口，支持模拟现金分红（20%/10%/0%红利税）与送转股摊薄',
                  action: () => openProLab('replay'),
                },
                {
                  title: '10. 筹码分布峰 CYQ & 仿真龙虎榜席位',
                  where: '右侧窄栏「主力」→「筹码/龙虎」子页',
                  desc: '获利盘/套牢盘筹码峰、90%/70%集中度，以及仿真盘龙虎榜买卖前五游资/机构/个人席位',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('zhuli');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '11. 盘口深度与扫盘冲击测算',
                  where: '交易页 → 右侧窄栏「资金流」',
                  desc: '十档累计深度面积图、扫光五档/十档资金测算与真实主力超大单流向',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('zijin');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '12. F10 财报 / 分红 / 实盘两融与龙虎榜',
                  where: '交易页 → 顶部「F10」或右侧「财务」',
                  desc: '季报/单季/年报、分红股息率、近10日融资融券与真实交易所龙虎榜席位',
                  action: () => {
                    setPageView('trade');
                    setRightDrawerOpen(true);
                    setRightDrawerTab('caiwu');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '13. 机构级回测实验室 (寻优 / WFO / 蒙特卡洛)',
                  where: '交易页 → 顶部「回测」按钮',
                  desc: '6大策略+止盈止损、64组参数网格寻优、Walk-Forward 样本外防过拟合与 500次蒙特卡洛分布',
                  action: () => {
                    setPageView('trade');
                    setShowBacktestModal(true);
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '14. 9大机构算法单 (移动止损/VWAP/网格/狙击/打板)',
                  where: '交易页 → 底部「条件/算法」页签',
                  desc: '条件单、OCO、移动追踪止损、TWAP、VWAP U型、POV跟量、震荡网格、盘口狙击与打板扫货',
                  action: () => {
                    setPageView('trade');
                    setTradeDockOpen(true);
                    setBlotterTab('algo');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '15. 量化投研台 (多因子Alpha / RRG / 配对 / ORB / 连板)',
                  where: '顶部「主力/拟真台」→ Tab 6 量化投研',
                  desc: '横截面6因子Alpha打分榜、RRG相对旋转象限、早盘ORB突破、双股协整配对、连板天梯与FIFO复盘',
                  action: () => openProLab('quant'),
                },
                {
                  title: '16. 集合竞价 / 15:05 科创创业盘后定价 / AI竞技场',
                  where: '顶部「设置(1x)」与「AI竞技场」',
                  desc: '09:15/09:20/14:57集合竞价、15:05科创/创业盘后定价、2%价格笼子与3大AI策略实盘博弈',
                  action: () => {
                    setPageView('trade');
                    setShowSimPopover(true);
                    setShowIndPopover(false);
                    setShowAlertPopover(false);
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '17. 全池主力K线形态选股雷达 (黄金坑/布林收口/背离)',
                  where: '顶部「行情」→「🔍 主力K线形态雷达」页签',
                  desc: '全池30+标的按黄金坑、突破回踩、缩量箱体、布林收口、MACD金叉/顶底背离一键筛选，直达日K',
                  action: () => {
                    setPageView('market');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '18. 个股复盘归因 + 全11周期K线红B/蓝S成交打点',
                  where: '交易页 → 底部「业绩复盘 → 个股复盘」',
                  desc: '按标的汇总已实现/浮动盈亏与多日FIFO闭环回合明细，一键「看日K」定位精确红B/蓝S买卖点',
                  action: () => {
                    setPageView('trade');
                    setTradeDockOpen(true);
                    setBlotterTab('analytics');
                    setShowGuideModal(false);
                  },
                },
                {
                  title: '19. K线双盲训练营 (真实历史 / 主力周期盲测)',
                  where: '标的顶部操作栏「K线训练」按钮',
                  desc: '隐藏股票名称与真实日期，按 A股 T+1 + 万2.5佣金 + 卖万5印花税逐日盲操，结束后揭晓真实标的与 Alpha 评级',
                  action: () => {
                    setShowGuideModal(false);
                    setShowTrainerModal(true);
                  },
                },
              ].map((item) => (
                <div
                  key={item.title}
                  style={{
                    border: '1px solid #eeeeee',
                    borderRadius: 8,
                    padding: '10px 12px',
                    background: '#fafafa',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                    gap: 6,
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 13, color: '#1f1f1f', marginBottom: 2 }}>{item.title}</div>
                    <div className="mono" style={{ fontSize: 11, color: '#1677ff', marginBottom: 4 }}>位置：{item.where}</div>
                    <div style={{ fontSize: 11.5, color: '#555', lineHeight: 1.45 }}>{item.desc}</div>
                  </div>
                  <button
                    className="ctrl-btn danger"
                    style={{ alignSelf: 'flex-end', height: 24, fontSize: 11.5, fontWeight: 600 }}
                    onClick={item.action}
                  >
                    立即前往 →
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Global Keyboard Command Palette (Ctrl+K / ⌘K) */}
      {showCmdPalette && (
        <Suspense fallback={null}>
          <CommandPaletteModal
            open={showCmdPalette}
            watchlist={watchlist}
            activeSymbol={activeSymbol}
            onSelectSymbol={(sym) => {
              setPageView('trade');
              handleSelectSymbol(sym);
            }}
            onClose={() => setShowCmdPalette(false)}
            actions={([
              {
                id: 'cmd_trainer',
                category: 'action',
                title: '🎓 打开 K 线双盲训练营（含黄金坑/突破/逃顶专练）',
                subtitle: '隐名隐期逐日盲测，真实 A 股 T+1 + 佣金印花税，结束后揭晓 Alpha 与历史战绩榜',
                keywords: 'kline trainer 双盲 训练营 黄金坑 逃顶 专练 盲测',
                badge: '训练营',
                badgeColor: '#cf1322',
                run: () => setShowTrainerModal(true),
              },
              {
                id: 'cmd_sim5',
                category: 'action',
                title: '⏩ 全市场同步连续推演 +5 个交易日',
                subtitle: '联动主线轮动 + 主力五阶段画线 + 突发业绩公告催化 + 净值曲线战报',
                keywords: 'simulate multiday +5日 推演 多日 战报 连续模拟',
                badge: '多日推演',
                badgeColor: '#ff2436',
                run: () => handleQuickSimulateDays(5),
              },
              {
                id: 'cmd_sim10',
                category: 'action',
                title: '⏩ 全市场同步连续推演 +10 个交易日',
                subtitle: '深度波段推演（10日周期），自动校验条件/OCO单与净值回撤曲线',
                keywords: 'simulate +10日 推演 波段 多日',
                badge: '波段',
                badgeColor: '#fa541c',
                run: () => handleQuickSimulateDays(10),
              },
              {
                id: 'cmd_nextday',
                category: 'action',
                title: `📅 切下一交易日 (D${account?.trading_day || 1} → D${(account?.trading_day || 1) + 1})`,
                subtitle: '按主力剧本走完当日收盘并解锁 T+1 持仓',
                keywords: '切次日 next day t+1 交易日 解锁',
                badge: 'T+1',
                badgeColor: '#1677ff',
                run: () => handleAdvanceDay(),
              },
              {
                id: 'cmd_realism',
                category: 'lab',
                title: '📊 6 支柱实盘拟真度总评分卡 & 一键实盘闭环自愈',
                subtitle: 'L2五档、1m典型事实、逐笔微结构、跨股PCA、6时段U型曲线、交易所制度全维对照',
                keywords: 'realism scorecard 实盘 拟真 评分 对照 自愈 校准',
                badge: '实盘对照',
                badgeColor: '#008758',
                run: () => openProLab('realism'),
              },
              {
                id: 'cmd_kline_audit',
                category: 'lab',
                title: '🎯 全市场 26 股主力 K 线审计 & 主线轮动监控',
                subtitle: '查看全部股票主力五阶段分布、领涨主线板块、跷跷板防御板块与工艺评分',
                keywords: 'kline audit 主力 审计 主线 轮动 剧本',
                badge: '主力台',
                badgeColor: '#cf1322',
                run: () => openProLab('kline-audit'),
              },
              {
                id: 'cmd_radar',
                category: 'lab',
                title: '⚡ 短线精灵异动雷达 · 情绪周期 · ¥100万资金冲击矩阵',
                subtitle: '全市场火箭发射/封板/炸板/登榜流、冰点高潮情绪温度计与跨盘股扫盘滑点矩阵',
                keywords: 'radar 异动 短线精灵 情绪 冲击 矩阵 封板 炸板',
                badge: '雷达',
                badgeColor: '#fa541c',
                run: () => openProLab('radar'),
              },
              {
                id: 'cmd_risk',
                category: 'lab',
                title: '🛡️ 组合 VaR 股灾压力测试 · 监管审计 · Kill-Switch 熔断',
                subtitle: '沪深300 Beta、1日VaR/CVaR、暴跌强平模拟、异常波动监管与一键紧急熔断',
                keywords: 'risk var 压力 熔断 kill switch 监管 风控 tca',
                badge: '风控',
                badgeColor: '#d4380d',
                run: () => openProLab('risk'),
              },
              {
                id: 'cmd_replay',
                category: 'lab',
                title: '🎞️ L2 盘口录制回放 & A 股分红除权除息演练',
                subtitle: '录制并逐帧回放实盘/仿真 L2 五档与逐笔，模拟现金分红红利税与送转股',
                keywords: 'replay record 录盘 回放 分红 除权 除息',
                badge: '回放',
                badgeColor: '#722ed1',
                run: () => openProLab('replay'),
              },
              {
                id: 'cmd_quant',
                category: 'lab',
                title: '🧮 量化投研台（多因子 Alpha / RRG 轮动 / 配对 / ORB / 连板）',
                subtitle: '6因子横截面Alpha打分、RRG象限、早盘ORB、双股配对协整与连板天梯',
                keywords: 'quant alpha rrg orb 配对 连板 因子 投研',
                badge: '量化',
                badgeColor: '#1677ff',
                run: () => openProLab('quant'),
              },
              {
                id: 'cmd_backtest',
                category: 'lab',
                title: '🧪 量化策略回测实验室（网格寻优 / WFO / 500次蒙特卡洛）',
                subtitle: '双均线/MACD/布林/RSI/海龟/动量策略回测与样本外过拟合检测',
                keywords: 'backtest 回测 策略 寻优 蒙特卡洛 wfo',
                badge: '回测',
                badgeColor: '#0958d9',
                run: () => {
                  setPageView('trade');
                  setBacktestInitialMode('single');
                  setShowBacktestModal(true);
                },
              },
              {
                id: 'cmd_backtest_pk',
                category: 'lab',
                title: '🏆 量化回测 · 六策略横向 PK 排行榜 & 净值叠加对比',
                subtitle: '并行回测 6 大经典 A 股策略 vs 买持基准，一眼锁定最高 Sharpe / Alpha 策略',
                keywords: 'pk compare 对比 六策略 排行 回测 净值 基准 alpha sharpe',
                badge: '策略PK',
                badgeColor: '#d46b08',
                run: () => {
                  setPageView('trade');
                  setBacktestInitialMode('compare');
                  setShowBacktestModal(true);
                },
              },
              {
                id: 'cmd_fib_tool',
                category: 'trade',
                title: '📐 开启主图黄金分割回撤画线 (Fibonacci 0%–100%)',
                subtitle: '切换日K并激活两点黄金分割画线（含 38.2%–61.8% 黄金口袋高亮与本地持久化）',
                keywords: 'fib fibonacci 黄金分割 黄金割 回撤 画线 0.618 0.382',
                badge: '画线工具',
                badgeColor: '#fa8c16',
                run: () => {
                  setPageView('trade');
                  setChartTab('1d');
                  setDrawTool('fib');
                  notify('已激活「黄金分割」画线工具：请在 K 线图上依次点击起止两点', 'ok');
                },
              },
              {
                id: 'cmd_sector_butterfly',
                category: 'action',
                title: '📊 板块主力资金流向蝴蝶图（全市场行业 / 概念吸金 vs 失血）',
                subtitle: '直观对比 Top 8 净流入与净流出板块，一键跳转领涨/领跌龙头标的',
                keywords: 'sector flow 板块 资金流 蝴蝶图 行业 概念 主力净流入 净流出',
                badge: '资金流',
                badgeColor: '#cf1322',
                run: () => {
                  setMarketInitialTab('sectorflows');
                  setPageView('market');
                },
              },
              {
                id: 'cmd_kline_radar_direct',
                category: 'action',
                title: '🔍 主力 K 线形态与多日周期选股雷达（黄金坑 / 突破回踩 / MACD背离）',
                subtitle: '按主力五阶段、布林收口与工艺评分全池筛选标的，一键同步推演 +5 日',
                keywords: 'radar 选股 雷达 黄金坑 突破 回踩 布林收口 macd 主力形态',
                badge: '形态雷达',
                badgeColor: '#722ed1',
                run: () => {
                  setMarketInitialTab('kline_radar');
                  setPageView('market');
                },
              },
              {
                id: 'cmd_zhuli',
                category: 'lab',
                title: '🔥 右侧「主力」面板（五阶段剧本 / 盘口战术 / 筹码CYQ / 龙虎榜）',
                subtitle: '查看当前标的实时主力行为、CVD订单流背离、筹码峰与仿真龙虎榜席位',
                keywords: 'zhuli 主力 筹码 cyq 龙虎榜 盘口战术 cvd 冰山',
                badge: '右侧栏',
                badgeColor: '#cf1322',
                run: () => {
                  setPageView('trade');
                  setRightDrawerOpen(true);
                  setRightDrawerTab('zhuli');
                },
              },
              {
                id: 'cmd_f10',
                category: 'lab',
                title: '🏦 F10 企业财务 · 杜邦 ROE 质量体检 · 分红两融与龙虎榜',
                subtitle: '查看杜邦 ROE 拆解、盈利/现金流含金量趋势、历史分红与实盘两融/龙虎榜',
                keywords: 'f10 财务 财报 杜邦 dupont 现金流 基本面 分红 两融 龙虎榜 roe pe',
                badge: 'F10',
                badgeColor: '#1677ff',
                run: () => {
                  setPageView('trade');
                  setRightDrawerOpen(true);
                  setRightDrawerTab('caiwu');
                },
              },
              {
                id: 'cmd_jianguan',
                category: 'lab',
                title: '⚖️ 沪深交易所 7 大操盘监管红线 · 融资融券做空 · 多子账户',
                subtitle: '查看4级处罚刻度与7大异常交易红线（含严打模式）、融资融券及隔离策略子账户',
                keywords: 'jianguan 监管 红线 严打 融资 融券 做空 杠杆 多账户 子账户 异常交易',
                badge: '监管两融',
                badgeColor: '#d46b08',
                run: () => {
                  setPageView('trade');
                  setRightDrawerOpen(true);
                  setRightDrawerTab('jianguan');
                },
              },
              {
                id: 'cmd_arena',
                category: 'trade',
                title: '🤖 AI 模型竞技场 & 现场调用 97 个 Agent 工具 (/agent/execute)',
                subtitle: '与三大 AI 策略实时 PK 净值，或在「API接入」中现场调用任意大模型工具',
                keywords: 'ai arena model 竞技场 模型 api 工具 sandbox execute',
                badge: 'AI竞技',
                badgeColor: '#722ed1',
                run: () => {
                  setPageView('trade');
                  setTradeDockOpen(true);
                  setBlotterTab('model');
                },
              },
              {
                id: 'cmd_algo',
                category: 'trade',
                title: '⚙️ 条件单 / OCO 止盈止损 / TWAP / VWAP / 网格 / 打板狙击',
                subtitle: '打开底部「条件/算法」页签，配置9大机构级自动执行算法与冲击测算',
                keywords: 'algo oco twap vwap pov 网格 条件单 止盈 止损 打板',
                badge: '算法单',
                badgeColor: '#0958d9',
                run: () => {
                  setPageView('trade');
                  setTradeDockOpen(true);
                  setBlotterTab('algo');
                },
              },
              {
                id: 'cmd_toggle_kline',
                category: 'trade',
                title: `📈 切换主图周期（当前 ${chartTab === 'intraday' ? '分时 → 日K' : '日K → 分时'}）`,
                subtitle: '一键在分时走势与前复权日K线之间快速切换',
                keywords: '分时 日k kline chart 切换 周期',
                shortcut: 'D',
                badge: '图表',
                badgeColor: '#1677ff',
                run: () => {
                  setPageView('trade');
                  setChartTab((cur) => (cur === 'intraday' ? '1d' : 'intraday'));
                },
              },
              {
                id: 'cmd_cyq',
                category: 'trade',
                title: `📊 ${showChipOverlay ? '关闭' : '开启'}日K主图右侧筹码分布峰 (CYQ)`,
                subtitle: '叠加获利盘/套牢盘直方图、平均成本线与 90% 筹码集中度',
                keywords: 'cyq 筹码 筹码峰 获利盘 成本',
                badge: 'CYQ',
                badgeColor: '#d46b08',
                run: () => {
                  setPageView('trade');
                  setChartTab('1d');
                  setShowChipOverlay((v) => !v);
                },
              },
              {
                id: 'cmd_dual',
                category: 'trade',
                title: `🪟 ${dualChart ? '退出' : '开启'}分时 + 日K 双图同屏`,
                subtitle: '左右双图同步联动观察盘中分时与多日主力画线结构',
                keywords: 'dual 双图 同屏 分时 日k',
                badge: '双图',
                badgeColor: '#1677ff',
                run: () => {
                  setPageView('trade');
                  setDualChart((v) => !v);
                },
              },
              {
                id: 'cmd_mode',
                category: 'trade',
                title: `🔄 切换撮合源（当前 ${mode === 'SIM' ? '仿真微观盘 → 实盘五档' : '实盘五档 → 仿真微观盘'}）`,
                subtitle: '在全天候自研 L2 仿真撮合盘与实时腾讯/交易所五档撮合之间无缝切换',
                keywords: 'sim live 仿真 实盘 五档 切换 模式',
                badge: mode === 'SIM' ? '切实盘' : '切仿真',
                badgeColor: '#008758',
                run: () => {
                  const next = mode === 'SIM' ? 'LIVE' : 'SIM';
                  handleControl({ mode: next }, next === 'LIVE' ? '已切换至【实盘五档盘口】' : '已切换至【仿真微观撮合盘】');
                },
              },
              {
                id: 'cmd_market',
                category: 'trade',
                title: '🌐 打开行情大盘 & 全池主力 K 线形态选股雷达',
                subtitle: '按涨跌幅/资金流/黄金坑/突破回踩/MACD背离一键筛选全池标的',
                keywords: 'market 行情 大盘 选股 雷达 涨幅榜',
                badge: '行情',
                badgeColor: '#cf1322',
                run: () => setPageView('market'),
              },
              {
                id: 'cmd_csv',
                category: 'trade',
                title: '📥 导出全部成交明细 CSV (Excel 兼容 UTF-8)',
                subtitle: '直接下载服务器导出的完整历史成交、滑点与佣金印花税 CSV 文件',
                keywords: 'csv export 导出 成交 明细 excel 下载',
                badge: '导出',
                badgeColor: '#008758',
                run: () => {
                  window.open(api.exportFillsCsvUrl(), '_blank', 'noopener,noreferrer');
                  notify('已开始下载成交明细 CSV', 'ok');
                },
              },
            ] as PaletteCommandItem[])}
          />
        </Suspense>
      )}

      {/* Toasts */}
      <div className="toast-container">
        {toasts.map((t) => (
          <div key={t.id} className={`toast-card toast-${t.level}`}>
            {t.msg}
          </div>
        ))}
      </div>

      {/* Reset Account Modal */}
      {resetModalOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.42)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 300,
          }}
          onClick={() => setResetModalOpen(false)}
        >
          <div
            style={{
              width: 360,
              background: '#ffffff',
              border: '1px solid #e5e7eb',
              borderRadius: 10,
              padding: 20,
              boxShadow: '0 16px 40px rgba(0,0,0,0.16)',
              display: 'flex',
              flexDirection: 'column',
              gap: 14,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 style={{ fontSize: 16, color: '#1f1f1f', fontWeight: 700 }}>重置模拟盘账户与费率</h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <label style={{ color: '#666', fontSize: 12.5 }}>初始模拟本金（元）</label>
              <input
                className="ticket-input mono"
                style={{ height: 34 }}
                type="number"
                value={resetCashInput}
                onChange={(e) => setResetCashInput(e.target.value)}
              />
              <div className="quick-pills" style={{ marginTop: 4 }}>
                <button className="q-pill" onClick={() => setResetCashInput('100000')}>10万</button>
                <button className="q-pill" onClick={() => setResetCashInput('1000000')}>100万</button>
                <button className="q-pill" onClick={() => setResetCashInput('5000000')}>500万</button>
                <button className="q-pill" onClick={() => setResetCashInput('20000000')}>2000万(游资)</button>
              </div>
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer', color: '#333' }}>
              <input
                type="checkbox"
                checked={exemptMinComm}
                onChange={(e) => setExemptMinComm(e.target.checked)}
              />
              佣金免五（关闭最低 5 元佣金限制）
            </label>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 4 }}>
              <button className="jqka-btn-gray" style={{ height: 34 }} onClick={() => setResetModalOpen(false)}>
                取消
              </button>
              <button className="jqka-btn-red" style={{ height: 34 }} onClick={handleResetAccount}>
                确认重置
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
export default App;
