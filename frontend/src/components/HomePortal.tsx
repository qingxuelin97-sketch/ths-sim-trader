import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  BarChart3,
  Bot,
  Briefcase,
  CalendarPlus,
  Flame,
  Gauge,
  Layers,
  ShieldAlert,
  TrendingDown,
  Zap,
} from 'lucide-react';
import { api, fmtLots, fmtMoney, fmtNum, priceColorClass } from '../api';
import type {
  AccountSnapshot,
  IndexQuote,
  IntradayPoint,
  LiquidityProfile,
  LiveNewsItem,
  MarketBreadthSnapshot,
  MarketMode,
  ModelLogItem,
  OrderRecord,
  RealismScorecardResponse,
  ScenarioType,
  SimMarketBreadthResponse,
  TickTrade,
  WatchlistItem,
} from '../types';

interface Props {
  indices: IndexQuote[];
  initialIndexSym?: string;
  watchlist: WatchlistItem[];
  account: AccountSnapshot | null;
  orders: OrderRecord[];
  ticks: TickTrade[];
  modelLogs: ModelLogItem[];
  mode: MarketMode;
  demoBotEnabled: boolean;
  onNavigateView: (view: 'home' | 'market' | 'trade') => void;
  onOpenStock: (symbol: string, focusModel?: boolean) => void;
  onQuickAction: (action: {
    mode?: MarketMode;
    liquidity?: LiquidityProfile;
    scenario?: ScenarioType;
    nextDay?: boolean;
    toggleBot?: boolean;
    openTrade?: boolean;
    focusModel?: boolean;
    focusPositions?: boolean;
    openBacktest?: boolean;
    openF10?: boolean;
    openTrainer?: boolean;
    openRealism?: boolean;
    openStreakLadder?: boolean;
    openCmdPalette?: boolean;
  }) => void;
  onCommandSubmit: (cmd: string) => void;
}

const IndexMiniChart: React.FC<{ points: IntradayPoint[]; prevClose: number }> = ({
  points,
  prevClose,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    const W = c.clientWidth || 560;
    const H = c.clientHeight || 168;
    c.width = W * dpr;
    c.height = H * dpr;
    const ctx = c.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, W, H);

    const padL = 6;
    const padR = 54;
    const padT = 10;
    const padB = 20;
    const cw = W - padL - padR;
    const ch = H - padT - padB;

    // Subtle horizontal grid
    ctx.strokeStyle = '#f2f3f5';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 3; i++) {
      const y = Math.round(padT + (ch * i) / 3) + 0.5;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + cw, y);
      ctx.stroke();
    }

    if (!points.length || prevClose <= 0) {
      ctx.fillStyle = '#999';
      ctx.font = '12px sans-serif';
      ctx.fillText('正在同步实时大盘分时走势...', 14, H / 2);
      return;
    }

    let hi = prevClose;
    let lo = prevClose;
    for (const pt of points) {
      if (pt.price > hi) hi = pt.price;
      if (pt.price < lo) lo = pt.price;
    }
    const pad = Math.max(prevClose * 0.002, (hi - lo) * 0.16);
    const yMax = hi + pad;
    const yMin = lo - pad;
    const span = yMax - yMin || 1;
    const yOf = (v: number) => padT + ((yMax - v) / span) * ch;
    const slots = Math.max(240, points.length);
    const xOf = (i: number) => padL + (i / Math.max(1, slots - 1)) * cw;

    // Prev close dashed line
    const pcY = Math.round(yOf(prevClose)) + 0.5;
    ctx.strokeStyle = '#d4d8df';
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(padL, pcY);
    ctx.lineTo(padL + cw, pcY);
    ctx.stroke();
    ctx.setLineDash([]);

    const last = points[points.length - 1];
    const isUp = last.price >= prevClose;
    const col = isUp ? '#ff391a' : '#009c67';

    const grad = ctx.createLinearGradient(0, padT, 0, padT + ch);
    grad.addColorStop(0, isUp ? 'rgba(255,57,26,0.22)' : 'rgba(0,156,103,0.20)');
    grad.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.beginPath();
    points.forEach((pt, i) => {
      const x = xOf(i);
      const y = yOf(pt.price);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineTo(xOf(points.length - 1), padT + ch);
    ctx.lineTo(xOf(0), padT + ch);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.strokeStyle = col;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    points.forEach((pt, i) => {
      const x = xOf(i);
      const y = yOf(pt.price);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();

    // Authentic 10jqka yellow intraday average line (only when within sane index point range)
    const hasValidAvg = points.some((pt) => pt.avg_price > 0 && Math.abs(pt.avg_price - pt.price) / Math.max(1, pt.price) < 0.25);
    if (hasValidAvg) {
      ctx.strokeStyle = '#faad14';
      ctx.lineWidth = 1.05;
      ctx.beginPath();
      let started = false;
      points.forEach((pt, i) => {
        if (pt.avg_price > 0 && Math.abs(pt.avg_price - pt.price) / Math.max(1, pt.price) < 0.25) {
          const x = xOf(i);
          const y = yOf(pt.avg_price);
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else {
            ctx.lineTo(x, y);
          }
        }
      });
      ctx.stroke();
    }

    // Interactive hover crosshair + highlighted point dot
    if (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < points.length) {
      const hp = points[hoverIdx];
      const hx = Math.round(xOf(hoverIdx)) + 0.5;
      const hy = Math.round(yOf(hp.price)) + 0.5;
      const hCol = hp.price >= prevClose ? '#ff391a' : '#009c67';
      ctx.strokeStyle = 'rgba(22, 119, 255, 0.55)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, padT + ch);
      ctx.moveTo(padL, hy);
      ctx.lineTo(padL + cw, hy);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.beginPath();
      ctx.arc(hx, hy, 3.5, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = hCol;
      ctx.stroke();
    }

    // Right price labels
    ctx.font = '10.5px Consolas, sans-serif';
    ctx.fillStyle = '#888';
    ctx.textAlign = 'left';
    ctx.fillText(yMax.toFixed(1), padL + cw + 6, padT + 8);
    ctx.fillText(prevClose.toFixed(1), padL + cw + 6, pcY + 3);
    ctx.fillText(yMin.toFixed(1), padL + cw + 6, padT + ch);

    // Time ticks
    ctx.fillStyle = '#999';
    ctx.fillText('09:30', padL, H - 4);
    ctx.textAlign = 'center';
    ctx.fillText('11:30/13:00', padL + cw / 2, H - 4);
    ctx.textAlign = 'right';
    ctx.fillText('15:00', padL + cw, H - 4);
  }, [points, prevClose, hoverIdx]);

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!points.length) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const padL = 6;
    const padR = 54;
    const cw = Math.max(1, rect.width - padL - padR);
    const relX = Math.max(0, Math.min(cw, e.clientX - rect.left - padL));
    const slots = Math.max(240, points.length);
    const idx = Math.min(points.length - 1, Math.max(0, Math.round((relX / cw) * (slots - 1))));
    setHoverIdx(idx);
  };

  const hovered = hoverIdx !== null && hoverIdx >= 0 && hoverIdx < points.length ? points[hoverIdx] : null;
  const hoverPct = hovered && prevClose > 0 ? ((hovered.price - prevClose) / prevClose) * 100 : 0;

  return (
    <div style={{ position: 'relative' }}>
      <canvas
        ref={canvasRef}
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverIdx(null)}
        style={{ width: '100%', height: 168, display: 'block', cursor: points.length ? 'crosshair' : 'default' }}
      />
      {hovered && (
        <div
          className="mono"
          style={{
            position: 'absolute',
            top: 4,
            left: 8,
            pointerEvents: 'none',
            background: 'rgba(255, 255, 255, 0.94)',
            border: '1px solid #d9e2f3',
            borderRadius: 5,
            padding: '2px 7px',
            fontSize: 10.5,
            display: 'flex',
            alignItems: 'center',
            gap: 7,
            boxShadow: '0 2px 6px rgba(0, 0, 0, 0.08)',
          }}
        >
          <span style={{ color: '#555', fontWeight: 700 }}>{hovered.time_str}</span>
          <b className={hoverPct >= 0 ? 'up' : 'down'}>{hovered.price.toFixed(2)}</b>
          <span className={hoverPct >= 0 ? 'up' : 'down'}>
            {hoverPct >= 0 ? '+' : ''}
            {hoverPct.toFixed(2)}%
          </span>
          {hovered.avg_price > 0 && <span className="muted">均 {hovered.avg_price.toFixed(2)}</span>}
        </div>
      )}
    </div>
  );
};

export const HomePortal: React.FC<Props> = ({
  indices,
  initialIndexSym,
  watchlist,
  account,
  orders,
  ticks,
  modelLogs,
  mode,
  demoBotEnabled,
  onNavigateView,
  onOpenStock,
  onQuickAction,
  onCommandSubmit,
}) => {
  const [selectedIndexSym, setSelectedIndexSym] = useState(initialIndexSym || 'sh000001');
  useEffect(() => {
    if (initialIndexSym) setSelectedIndexSym(initialIndexSym);
  }, [initialIndexSym]);
  const [idxPoints, setIdxPoints] = useState<IntradayPoint[]>([]);
  const [liveNews, setLiveNews] = useState<LiveNewsItem[]>([]);
  const [breadth, setBreadth] = useState<MarketBreadthSnapshot | null>(null);
  const [simBreadth, setSimBreadth] = useState<SimMarketBreadthResponse | null>(null);
  const [realismSc, setRealismSc] = useState<RealismScorecardResponse | null>(null);
  const [breadthTab, setBreadthTab] = useState<'zt' | 'dt'>('zt');
  const [conceptTab, setConceptTab] = useState<'all' | 'main' | 'growth' | 'thin'>('all');
  const [flashTab, setFlashTab] = useState<'news' | 'orders' | 'model'>('news');
  const [cmdInput, setCmdInput] = useState('');

  useEffect(() => {
    let alive = true;
    const loadNews = () => {
      api
        .getLiveNews(25)
        .then((res) => {
          if (alive && res.items) setLiveNews(res.items);
        })
        .catch(() => {});
    };
    const loadBreadth = () => {
      api
        .getMarketBreadth(16)
        .then((res) => {
          if (alive) setBreadth(res);
        })
        .catch(() => {});
    };
    const loadSimBreadth = () => {
      api
        .getSimMarketBreadth()
        .then((res) => {
          if (alive) setSimBreadth(res);
        })
        .catch(() => {});
    };
    const loadRealism = () => {
      api
        .getRealismScorecard(false)
        .then((res) => {
          if (alive) setRealismSc(res);
        })
        .catch(() => {});
    };
    loadNews();
    loadBreadth();
    loadSimBreadth();
    loadRealism();
    const t = setInterval(loadNews, 30_000);
    const t2 = setInterval(loadBreadth, 60_000);
    const t3 = setInterval(loadSimBreadth, 8_000);
    const t4 = setInterval(loadRealism, 20_000);
    return () => {
      alive = false;
      clearInterval(t);
      clearInterval(t2);
      clearInterval(t3);
      clearInterval(t4);
    };
  }, []);

  useEffect(() => {
    let alive = true;
    api
      .getIndexIntraday(selectedIndexSym)
      .then((res) => {
        if (alive) setIdxPoints(res.points || []);
      })
      .catch(() => {
        if (alive) setIdxPoints([]);
      });
    return () => {
      alive = false;
    };
  }, [selectedIndexSym]);

  const activeIdx = indices.find((i) => i.symbol === selectedIndexSym) || indices[0];
  const shTurn = indices.find((i) => i.symbol === 'sh000001')?.total_turnover || 0;
  const szTurn = indices.find((i) => i.symbol === 'sz399001')?.total_turnover || 0;
  const totalMarketTurn = shTurn + szTurn;

  // Dynamic headlines from real watchlist liquidity & momentum
  const sortedByChg = [...watchlist].sort((a, b) => b.change_pct - a.change_pct);
  const thinnestAsk = [...watchlist].sort((a, b) => a.best_ask_lots - b.best_ask_lots)[0];
  const topGainer = sortedByChg[0];

  const filteredStocks = watchlist.filter((w) => {
    if (conceptTab === 'main') return w.board === 'MAIN';
    if (conceptTab === 'growth') return w.board === 'CHINEXT' || w.board === 'STAR';
    if (conceptTab === 'thin') return w.best_ask_lots <= 50;
    return true;
  });

  const quickTools = [
    { label: '闪电模拟盘', color: '#1677ff', icon: <Zap size={21} />, onClick: () => onNavigateView('trade') },
    { label: '拉涨停演练', color: '#ff9f0a', icon: <Flame size={21} />, onClick: () => onQuickAction({ scenario: 'RALLY_LIMIT_UP', openTrade: true }) },
    { label: '核按钮演练', color: '#ff2436', icon: <TrendingDown size={21} />, onClick: () => onQuickAction({ scenario: 'CRASH_LIMIT_DOWN', openTrade: true }) },
    { label: '炸板撬板', color: '#f5222d', icon: <ShieldAlert size={21} />, onClick: () => onQuickAction({ scenario: 'BREAK_LIMIT', openTrade: true }) },
    { label: '稀薄盘口', color: '#ff3b5c', icon: <Gauge size={21} />, onClick: () => onQuickAction({ liquidity: 'THIN', openTrade: true }) },
    { label: '实盘五档', color: '#fa8c16', icon: <Activity size={21} />, onClick: () => onQuickAction({ mode: 'LIVE', openTrade: true }) },
    { label: 'AI竞技场', color: '#2563eb', icon: <Bot size={21} />, onClick: () => onQuickAction({ focusModel: true, openTrade: true }) },
    { label: 'T+1切日', color: '#eb2f5b', icon: <CalendarPlus size={21} />, onClick: () => onQuickAction({ nextDay: true }) },
    { label: '持仓盈亏', color: '#f59e0b', icon: <Briefcase size={21} />, onClick: () => onQuickAction({ focusPositions: true, openTrade: true }) },
    { label: '板块/选股', color: '#e11d48', icon: <Layers size={21} />, onClick: () => onNavigateView('market') },
  ];

  // Build 7x24 real-time flash stream combining LIVE 7x24 financial breaking news + orders + AI logs
  const flashItems: Array<{
    id: string;
    time: string;
    title: string;
    desc: string;
    symbol?: string;
    stockLabel?: string;
    pct?: number;
    important?: boolean;
    kind: 'news' | 'orders' | 'model';
  }> = [];

  for (const n of liveNews) {
    const firstSym = n.symbols[0];
    const wl = firstSym ? watchlist.find((w) => w.symbol === firstSym) : undefined;
    flashItems.push({
      id: n.id,
      time: n.time_str,
      title: n.title,
      desc: n.summary,
      symbol: firstSym,
      stockLabel: wl ? wl.name : firstSym ? firstSym.slice(2) : undefined,
      pct: wl?.change_pct,
      important: n.important,
      kind: 'news',
    });
  }
  for (const m of modelLogs.slice(0, 12)) {
    flashItems.push({
      id: `m-${m.id}`,
      time: m.time_str,
      title: `[AI模型 ${m.source.replace('MODEL:', '')}] ${m.action} ${m.symbol.slice(2)}`,
      desc: m.detail,
      symbol: m.symbol,
      kind: 'model',
    });
  }
  for (const o of orders.slice(0, 12)) {
    flashItems.push({
      id: `o-${o.order_id}`,
      time: o.time_str,
      title: `${o.side === 'BUY' ? '买入' : '卖出'} ${o.name} ${o.quantity}股 · ${o.status === 'FILLED' ? '全部成交' : o.status === 'REJECTED' ? '被拒' : `已成${o.filled_quantity}股`}`,
      desc: o.reject_reason || o.liquidity_note || `委托价 ¥${o.price.toFixed(2)}`,
      symbol: o.symbol,
      stockLabel: o.name,
      kind: 'orders',
    });
  }
  if (liveNews.length === 0) {
    for (const t of ticks.filter((x) => x.is_big || x.involves_user).slice(0, 8)) {
      const wl = watchlist.find((w) => w.symbol === t.symbol);
      flashItems.push({
        id: `t-${t.seq}`,
        time: t.time_str,
        title: `${wl?.name || t.symbol.slice(2)} 出现${t.involves_user ? '我方成交' : '盘口大单'}：${t.side === 'B' ? '主动买入' : '主动卖出'} ${t.lots}手`,
        desc: `成交价 ¥${t.price.toFixed(2)}，单笔成交额 ${fmtMoney(t.price * t.quantity)}，直接消耗真实盘口挂单深度。`,
        symbol: t.symbol,
        stockLabel: wl?.name,
        pct: wl?.change_pct,
        kind: 'news',
      });
    }
  }

  const visibleFlash = flashItems.filter((item) => item.kind === flashTab);

  return (
    <div className="portal-page">
      <div className="portal-grid">
        {/* Left Sticky Vertical Rail (Exact 10jqka 首页 / 行情 / 交易) */}
        <nav className="portal-left-rail">
          <button className="portal-rail-link active" onClick={() => onNavigateView('home')}>
            首页
          </button>
          <button className="portal-rail-link" onClick={() => onNavigateView('market')}>
            行情
          </button>
          <button className="portal-rail-link" onClick={() => onNavigateView('trade')}>
            交易
          </button>
        </nav>

        {/* Center Main Column */}
        <div className="portal-center">
          {/* Card 1: Market Index + Live Intraday Chart + Turnover & Sim Account Box */}
          <section className="jqka-card">
            <div className="index-hero-grid">
              <div style={{ minWidth: 0 }}>
                <div className="index-pill-row">
                  {indices.slice(0, 5).map((idx) => {
                    const cls = idx.change_pct > 0 ? 'up' : idx.change_pct < 0 ? 'down' : 'flat';
                    return (
                      <button
                        key={idx.symbol}
                        className={`index-tab-pill ${selectedIndexSym === idx.symbol ? 'active' : ''}`}
                        onClick={() => setSelectedIndexSym(idx.symbol)}
                      >
                        <div className="index-tab-name">{idx.name}</div>
                        <div className={`index-tab-val mono ${cls}`}>
                          <span>{idx.last_price.toFixed(2)}</span>
                          <span style={{ fontSize: 11 }}>
                            {idx.change_pct >= 0 ? '+' : ''}
                            {idx.change_pct.toFixed(2)}%
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>

                {activeIdx && (
                  <div className="mono muted" style={{ fontSize: 11.5, marginBottom: 6, display: 'flex', gap: 14 }}>
                    <span>
                      最新 <b className={activeIdx.change_pct >= 0 ? 'up' : 'down'}>{activeIdx.last_price.toFixed(2)}</b>
                    </span>
                    <span>最高 <b>{activeIdx.high_price ? activeIdx.high_price.toFixed(2) : '--'}</b></span>
                    <span>最低 <b>{activeIdx.low_price ? activeIdx.low_price.toFixed(2) : '--'}</b></span>
                    <span>成交额 <b>{activeIdx.total_turnover ? fmtMoney(activeIdx.total_turnover) : '--'}</b></span>
                  </div>
                )}

                <IndexMiniChart points={idxPoints} prevClose={activeIdx?.prev_close || 1} />
              </div>

              {/* Right Turnover & Simulation Account Summary Sub-card */}
              <div className="turnover-subcard">
                <div>
                  <div className="muted" style={{ fontSize: 11.5 }}>两市实时成交额</div>
                  <div className="mono" style={{ fontSize: 19, fontWeight: 800, color: '#1f1f1f', marginTop: 2 }}>
                    {totalMarketTurn > 0 ? fmtMoney(totalMarketTurn) : '同步中'}
                  </div>
                  <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>
                    当前撮合：{mode === 'SIM' ? '仿真微观盘' : '真实五档盘口'}
                  </div>
                </div>

                {account && (
                  <div style={{ borderTop: '1px solid #eceef2', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 4 }} className="mono">
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <span className="muted">模拟总资产</span>
                      <b>{fmtMoney(account.total_equity)}</b>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <span className="muted">可用资金</span>
                      <b>{fmtMoney(account.available_cash)}</b>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <span className="muted">累计盈亏</span>
                      <b className={account.total_pnl >= 0 ? 'up' : 'down'}>
                        {account.total_pnl >= 0 ? '+' : ''}
                        {account.total_pnl_pct.toFixed(2)}%
                      </b>
                    </div>
                    {account.margin_enabled && (
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5 }}>
                        <span style={{ color: '#722ed1', fontWeight: 600 }}>⚡ 融资可用</span>
                        <b style={{ color: '#722ed1' }}>{fmtMoney(account.margin_buying_power ?? 0)}</b>
                      </div>
                    )}
                    {account.margin_enabled && (account.margin_debt ?? 0) > 0 && (
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
                        <span className="muted">融资负债</span>
                        <b className="up">{fmtMoney(account.margin_debt ?? 0)}</b>
                      </div>
                    )}
                  </div>
                )}

                {realismSc && (() => {
                  const l2p = realismSc.pillars.find((p) => p.pillar === 'L2_ORDERBOOK');
                  const tpp = realismSc.pillars.find((p) => p.pillar === 'TAPE_MICROSTRUCTURE');
                  const gradeCol = realismSc.grade === 'S' ? '#cf1322' : realismSc.grade === 'A' ? '#008758' : '#1677ff';
                  return (
                    <button
                      onClick={() => onQuickAction({ openRealism: true })}
                      className="mono"
                      style={{
                        width: '100%',
                        textAlign: 'left',
                        border: '1px solid #d9f7be',
                        background: 'linear-gradient(135deg, #f6ffed 0%, #f0f9ff 100%)',
                        borderRadius: 7,
                        padding: '6px 8px',
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 2,
                      }}
                      title="点击直达「6支柱实盘拟真总评 & 一键实盘自愈」控制台"
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5 }}>
                        <span style={{ fontWeight: 700, color: '#1f2329' }}>🎯 实盘拟真度</span>
                        <span style={{ fontWeight: 800, color: gradeCol }}>
                          {realismSc.overall_score.toFixed(1)} ({realismSc.grade}级)
                        </span>
                      </div>
                      <div style={{ fontSize: 10, color: '#555', display: 'flex', justifyContent: 'space-between' }}>
                        <span>L2 {l2p ? l2p.score.toFixed(0) : '--'} · 逐笔 {tpp ? tpp.score.toFixed(0) : '--'}</span>
                        <span style={{ color: '#1677ff', fontWeight: 600 }}>体检→</span>
                      </div>
                    </button>
                  );
                })()}

                <button
                  className="ai-prompt-chip"
                  onClick={() => onQuickAction({ focusModel: true, openTrade: true })}
                >
                  <Bot size={14} />
                  {demoBotEnabled ? '进入 AI 竞技场（运行中）' : '进入 AI 多策略竞技场 →'}
                </button>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
                  <button
                    className="ctrl-btn"
                    style={{ height: 25, justifyContent: 'center', fontSize: 11, fontWeight: 600 }}
                    onClick={() => onQuickAction({ openTrainer: true })}
                    title="打开隐藏代码历史K线双盲实训与主力画线实战"
                  >
                    🎓 K线盲测
                  </button>
                  <button
                    className="ctrl-btn"
                    style={{ height: 25, justifyContent: 'center', fontSize: 11, fontWeight: 600 }}
                    onClick={() => onQuickAction({ openBacktest: true })}
                    title="打开多策略量化回测与组合参数优化实验室"
                  >
                    🔬 策略回测
                  </button>
                </div>
              </div>
            </div>
          </section>

          {/* Card 2: Exact 10 Vibrant Rounded-Square Tool Icons */}
          <section className="jqka-card">
            <div className="quick-icons-grid">
              {quickTools.map((tool) => (
                <button key={tool.label} className="quick-icon-item" onClick={tool.onClick}>
                  <div className="quick-icon-box" style={{ background: tool.color }}>
                    {tool.icon}
                  </div>
                  <span className="quick-icon-label">{tool.label}</span>
                </button>
              ))}
            </div>
          </section>

          {/* Card 2.2: Live Simulation Mainline & Sentiment Pulse Strip */}
          {simBreadth && (() => {
            const sb = simBreadth;
            const sentCol = sb.sentiment_score >= 62 ? '#ff2436' : sb.sentiment_score <= 38 ? '#009c67' : '#d97706';
            return (
              <section
                className="jqka-card"
                style={{
                  padding: '10px 16px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                  flexWrap: 'wrap',
                  background: 'linear-gradient(90deg, #fffaf9 0%, #ffffff 55%, #f7fbff 100%)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <b style={{ fontSize: 13.5, color: '#1f1f1f' }}>🌡️ 仿真盘情绪脉搏 (D{sb.trading_day})</b>
                  <span className="mono" style={{ fontSize: 11.5, fontWeight: 800, color: '#fff', background: sentCol, padding: '1px 7px', borderRadius: 10 }}>
                    {sb.sentiment_score.toFixed(0)}分 · {sb.sentiment_label}
                  </span>
                  <span className="mono" style={{ fontSize: 12 }}>
                    <span className="up">涨 <b>{sb.up_count}</b></span> / <span className="down">跌 <b>{sb.down_count}</b></span>
                    {' · '}中位数 <b className={sb.median_change_pct >= 0 ? 'up' : 'down'}>{sb.median_change_pct >= 0 ? '+' : ''}{sb.median_change_pct.toFixed(2)}%</b>
                    {' · '}ADL <b className={sb.adl_current >= 0 ? 'up' : 'down'}>{sb.adl_current >= 0 ? '+' : ''}{sb.adl_current}</b>
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  {sb.active_mainline_sector && (
                    <span className="tag-mini tag-up mono">
                      主线「{sb.active_mainline_sector}」· {sb.mainline_leader_name || '--'} ({sb.mainline_phase_cn.split('(')[0]})
                    </span>
                  )}
                  <button
                    className="ctrl-btn"
                    style={{ height: 24, fontSize: 11.5 }}
                    onClick={() => onNavigateView('market')}
                  >
                    行情热力图 & 分布直方图 →
                  </button>
                </div>
              </section>
            );
          })()}

          {/* Card 2.5: Live Full-Market Limit-Up / Limit-Down Sentiment & Consecutive-Board Ladder */}
          {breadth && (breadth.limit_up_count > 0 || breadth.limit_down_count > 0) && (() => {
            const totalLim = Math.max(1, breadth.limit_up_count + breadth.limit_down_count);
            const upRatio = Math.round((breadth.limit_up_count / totalLim) * 100);
            const activePool = breadthTab === 'zt' ? breadth.limit_up_pool : breadth.limit_down_pool;
            return (
              <section className="jqka-card" style={{ padding: '12px 16px' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', marginBottom: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <b style={{ fontSize: 14.5, color: '#1f1f1f' }}>A股短线情绪 · 连板天梯</b>
                    <span className="tag-mini tag-up mono">涨停 {breadth.limit_up_count} 家</span>
                    <span className="tag-mini tag-down mono">跌停 {breadth.limit_down_count} 家</span>
                    {breadth.max_streak >= 2 && (
                      <span className="tag-mini mono" style={{ background: '#fff4e6', color: '#d95a00', fontWeight: 700 }}>
                        最高 {breadth.max_streak} 连板
                      </span>
                    )}
                    <span className="muted mono" style={{ fontSize: 11 }}>{breadth.trade_date}</span>
                  </div>
                  <div style={{ display: 'flex', gap: 4 }}>
                    <button
                      className={`fin-seg-btn ${breadthTab === 'zt' ? 'active' : ''}`}
                      onClick={() => setBreadthTab('zt')}
                    >
                      涨停连板池 ({breadth.limit_up_pool.length})
                    </button>
                    <button
                      className={`fin-seg-btn ${breadthTab === 'dt' ? 'active' : ''}`}
                      onClick={() => setBreadthTab('dt')}
                    >
                      跌停池 ({breadth.limit_down_pool.length})
                    </button>
                    <button
                      className="ctrl-btn danger"
                      style={{ height: 24, fontSize: 11, padding: '0 8px', marginLeft: 4 }}
                      onClick={() => onQuickAction({ openStreakLadder: true })}
                      title="打开全市场实盘连板天梯金字塔、空间总龙头与盘中炸板池"
                    >
                      🔥 完整连板金字塔 &amp; 炸板池 →
                    </button>
                  </div>
                </div>

                {/* Red/Green Market Sentiment Bar */}
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, marginBottom: 3 }} className="mono">
                  <span className="up">涨停强势占比 <b>{upRatio}%</b></span>
                  <span className="muted">{breadth.source}</span>
                  <span className="down">跌停占比 <b>{100 - upRatio}%</b></span>
                </div>
                <div style={{ height: 6, borderRadius: 4, overflow: 'hidden', display: 'flex', background: '#009c67', marginBottom: 10 }}>
                  <div style={{ width: `${upRatio}%`, background: '#ff391a', transition: 'width 0.3s' }} />
                </div>

                {/* Clickable Limit-Up / Limit-Down Stock Chips (Opens directly in Simulator!) */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }}>
                  {activePool.slice(0, 8).map((st) => (
                    <button
                      key={st.symbol}
                      onClick={() => onOpenStock(st.symbol)}
                      style={{
                        textAlign: 'left',
                        padding: '7px 9px',
                        borderRadius: 7,
                        border: `1px solid ${breadthTab === 'zt' ? '#ffe0db' : '#d2f4e8'}`,
                        background: breadthTab === 'zt' ? '#fffaf9' : '#f7fefb',
                        cursor: 'pointer',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 3,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4 }}>
                        <b style={{ fontSize: 12.5, color: '#1f1f1f', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {st.name}
                        </b>
                        {breadthTab === 'zt' ? (
                          <span className="tag-mini tag-up mono" style={{ flexShrink: 0 }}>
                            {st.limit_streak >= 2 ? `${st.limit_streak}连板` : '首板'}
                          </span>
                        ) : (
                          <span className="tag-mini tag-down mono" style={{ flexShrink: 0 }}>跌停</span>
                        )}
                      </div>
                      <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5 }}>
                        <span className={breadthTab === 'zt' ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          ¥{st.price.toFixed(2)} {st.change_pct >= 0 ? '+' : ''}{st.change_pct.toFixed(1)}%
                        </span>
                        <span className="muted">{st.first_seal_time || st.code}</span>
                      </div>
                      <div className="muted" style={{ fontSize: 10.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {st.industry || st.code} · 额{st.turnover_yi.toFixed(1)}亿
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            );
          })()}

          {/* Card 3: Headlines + Real-Time Stock Liquidity Board */}
          <section className="jqka-card">
            <div className="concept-tabs">
              {(
                [
                  ['all', '头条自选'],
                  ['main', '沪深主板 ±10%'],
                  ['growth', '创业板/科创板 ±20%'],
                  ['thin', '低卖量稀薄盘口'],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  className={`concept-tab ${conceptTab === k ? 'active' : ''}`}
                  onClick={() => setConceptTab(k)}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Numbered 1 Lead Story */}
            {topGainer && (
              <div className="lead-story-1" onClick={() => onOpenStock(topGainer.symbol)}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span className="rank-badge rank-1">1</span>
                  <span className="lead-title">
                    {topGainer.name}({topGainer.code}) 领跑自选股榜！最新价 ¥{fmtNum(topGainer.last_price)}（
                    {topGainer.change_pct >= 0 ? '+' : ''}
                    {topGainer.change_pct.toFixed(2)}%），点击进入真实盘口撮合
                  </span>
                </div>
                <div className="lead-desc">
                  当前卖一挂单 {topGainer.best_ask_lots} 手、买一挂单 {topGainer.best_bid_lots} 手，盘口委比{' '}
                  {topGainer.weibi_pct >= 0 ? '+' : ''}
                  {topGainer.weibi_pct.toFixed(1)}%。本模拟盘严格按价格优先/时间优先 FIFO 消耗挂单，卖量不足绝不凭空成交。
                </div>
                <div style={{ marginTop: 6, fontSize: 11.5, display: 'flex', gap: 10 }}>
                  <span className="up">真实深度撮合</span>
                  <span className="muted">同花顺拟真引擎 · 实时推送</span>
                </div>
              </div>
            )}

            {/* Numbered 2 & 3 Two-Column Stories */}
            <div className="lead-stories-2col">
              {thinnestAsk && (
                <div className="lead-subcard" onClick={() => onOpenStock(thinnestAsk.symbol)}>
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 7 }}>
                    <span className="rank-badge rank-2" style={{ marginTop: 2 }}>2</span>
                    <span className="lead-subtitle">
                      低流动性预警：{thinnestAsk.name} 卖一仅剩 {thinnestAsk.best_ask_lots} 手，大单扫盘将直接吃穿多档！
                    </span>
                  </div>
                  <div className="lead-desc">
                    适合体验五档即成剩撤 / FOK 全成或撤，以及限价买单买不进足额时自动进入买盘队列排队的真实冲击。
                  </div>
                </div>
              )}

              <div className="lead-subcard" onClick={() => onQuickAction({ focusModel: true, openTrade: true })}>
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 7 }}>
                  <span className="rank-badge rank-3" style={{ marginTop: 2 }}>3</span>
                  <span className="lead-subtitle">
                    点击进入 AI 多策略竞技场 & 模型 API/LLM 接入面板
                  </span>
                </div>
                <div className="lead-desc">
                  内置 6 大独立账本 AI 策略同场争夺真实盘口流动性，并提供 <span className="mono">/api/v1/agent/observation</span> 与 Python SDK / Swagger 接入示例。
                </div>
              </div>
            </div>

            {/* Live Self-Selected Stock Liquidity Cards (Click to Trade!) */}
            <div className="stock-cards-2col">
              {filteredStocks.map((w) => {
                const cls = priceColorClass(w.last_price, w.prev_close);
                return (
                  <div key={w.symbol} className="portal-stock-tile" onClick={() => onOpenStock(w.symbol)}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap' }}>
                        <b style={{ fontSize: 14.5, color: '#1f1f1f' }}>{w.name}</b>
                        <span className="mono muted" style={{ fontSize: 12 }}>{w.code}</span>
                        {(() => {
                          const isSt = w.board === 'ST' || w.name.toUpperCase().includes('ST');
                          const pctLbl = `±${Math.round((w.limit_pct || 0.1) * 100)}%`;
                          if (isSt) {
                            const prefix = w.board === 'CHINEXT' ? '创业ST' : w.board === 'STAR' ? '科创ST' : 'ST';
                            return (
                              <span className="tag-mini mono" style={{ background: '#fff1f0', color: '#cf1322', border: '1px solid #ffa39e' }}>
                                {prefix}{pctLbl}
                              </span>
                            );
                          }
                          if (w.board === 'STAR') {
                            return (
                              <span className="tag-mini mono" style={{ background: '#f0f5ff', color: '#1d39c4', border: '1px solid #adc6ff' }}>
                                科创{pctLbl}
                              </span>
                            );
                          }
                          if (w.board === 'CHINEXT') {
                            return (
                              <span className="tag-mini mono" style={{ background: '#fff7e6', color: '#ad6800', border: '1px solid #ffd591' }}>
                                创业{pctLbl}
                              </span>
                            );
                          }
                          if (w.board === 'BSE') {
                            return (
                              <span className="tag-mini mono" style={{ background: '#f9f0ff', color: '#722ed1', border: '1px solid #d3adf7' }}>
                                北证{pctLbl}
                              </span>
                            );
                          }
                          return null;
                        })()}
                        {w.is_limit_up && <span className="tag-mini tag-up">涨停封板</span>}
                        {w.is_limit_down && <span className="tag-mini tag-down">跌停封死</span>}
                      </div>
                      <div className={`mono ${cls}`} style={{ fontWeight: 700, fontSize: 15 }}>
                        {fmtNum(w.last_price)}{' '}
                        <span style={{ fontSize: 12 }}>
                          {w.change_pct >= 0 ? '+' : ''}
                          {w.change_pct.toFixed(2)}%
                        </span>
                      </div>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }} className="mono">
                      <span className="muted">
                        卖一 <b className="down">{fmtLots(w.best_ask_lots)}手</b> · 买一{' '}
                        <b className="up">{fmtLots(w.best_bid_lots)}手</b>
                      </span>
                      <span style={{ color: '#ff2436', fontWeight: 600 }}>进入盘口交易 →</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        </div>

        {/* Right Sticky Column: Exact 快讯 7x24 Real-Time Feed */}
        <aside className="flash-7x24-card">
          <div className="flash-header">
            <span className="flash-logo-txt">快讯</span>
            <span className="flash-7x24-pill">7x24</span>
          </div>
          <div className="flash-tabs">
            {(
              [
                ['news', '财经快讯'],
                ['orders', '委托成交'],
                ['model', 'AI模型'],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                className={`flash-tab ${flashTab === k ? 'active' : ''}`}
                onClick={() => setFlashTab(k)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="flash-feed">
            {visibleFlash.length === 0 ? (
              <div style={{ padding: 28, textAlign: 'center', color: '#999' }}>
                暂无该分类快讯 — 发起模拟委托或启动 AI 机器人后将实时播报
              </div>
            ) : (
              visibleFlash.slice(0, 24).map((item) => (
                <div
                  key={item.id}
                  className="flash-item"
                  onClick={() => item.symbol && onOpenStock(item.symbol, item.kind === 'model')}
                >
                  <div className="flash-time mono">{item.time}</div>
                  <div className="flash-item-title" style={item.important ? { color: '#cf1322' } : undefined}>
                    {item.title}
                  </div>
                  <div className="flash-item-desc">{item.desc}</div>
                  {item.stockLabel && (
                    <span className="flash-stock-chip mono">
                      <span>{item.stockLabel}</span>
                      {item.pct !== undefined && (
                        <b className={item.pct >= 0 ? 'up' : 'down'}>
                          {item.pct >= 0 ? '+' : ''}
                          {item.pct.toFixed(2)}%
                        </b>
                      )}
                    </span>
                  )}
                </div>
              ))
            )}
          </div>
        </aside>
      </div>

      {/* Honest Quick-Jump Stock & Action Bar (No Fake Chatbot Pretense!) */}
      <form
        className="floating-aime-wrap"
        onSubmit={(e) => {
          e.preventDefault();
          if (cmdInput.trim()) {
            onCommandSubmit(cmdInput.trim());
            setCmdInput('');
          }
        }}
      >
        <div className="floating-aime-pill" style={{ gap: 8 }}>
          <input
            className="floating-aime-input"
            style={{ fontSize: 13.5 }}
            value={cmdInput}
            onChange={(e) => setCmdInput(e.target.value)}
            placeholder="输入任意 A 股代码或简称回车直达交易页（如 300027 / ST华谊 / 宁德时代 / 600519）"
          />
          <button
            type="button"
            className="ctrl-btn"
            style={{ height: 28, borderRadius: 14, fontSize: 11.5, flexShrink: 0, color: '#cf1322', borderColor: '#ffd6d6', background: '#fff5f5', fontWeight: 600 }}
            onClick={() => onQuickAction({ openTrainer: true })}
            title="打开 K 线双盲训练营（含黄金坑/突破/逃顶专练）"
          >
            🎓 K线训练
          </button>
          <button
            type="button"
            className="ctrl-btn"
            style={{ height: 28, borderRadius: 14, fontSize: 11.5, flexShrink: 0, color: '#008758', borderColor: '#b7ebcf', background: '#f6fffa', fontWeight: 600 }}
            onClick={() => onQuickAction({ openRealism: true })}
            title="打开 6 支柱实盘拟真度总评分卡与一键自愈"
          >
            📊 拟真评分
          </button>
          <button
            type="button"
            className="ctrl-btn"
            style={{ height: 28, borderRadius: 14, fontSize: 11.5, flexShrink: 0 }}
            onClick={() => onQuickAction({ openF10: true, openTrade: true })}
          >
            F10/两融
          </button>
          <button
            type="button"
            className="ctrl-btn"
            style={{ height: 28, borderRadius: 14, fontSize: 11.5, flexShrink: 0 }}
            onClick={() => onQuickAction({ openBacktest: true, openTrade: true })}
          >
            策略回测
          </button>
          <button
            type="button"
            className="ctrl-btn mono"
            style={{ height: 28, borderRadius: 14, fontSize: 11, flexShrink: 0, fontWeight: 700 }}
            onClick={() => onQuickAction({ openCmdPalette: true })}
            title="打开全局快捷键命令面板 (Ctrl+K)"
          >
            ⌘K
          </button>
          <button
            type="submit"
            className="ctrl-btn danger"
            style={{ height: 30, padding: '0 14px', borderRadius: 15, flexShrink: 0 }}
          >
            直达
          </button>
        </div>
      </form>
    </div>
  );
};
