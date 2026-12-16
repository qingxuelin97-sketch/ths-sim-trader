import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Bot, ExternalLink, Play, Square, X } from 'lucide-react';
import { api, fmtLots, fmtMoney, fmtNum, priceColorClass } from '../api';
import type { AccountSnapshot, CapitalFlowResponse, ImpactCurveResponse, ModelLogItem, OrderBookSnapshot, Side, TickTrade } from '../types';
import type { ProLabTab } from './ProLabModal';

const FinancialsPanel = lazy(() => import('./FinancialsPanel').then((m) => ({ default: m.FinancialsPanel })));
const MainForceDrawer = lazy(() => import('./MainForceDrawer').then((m) => ({ default: m.MainForceDrawer })));
const SurveillanceDrawer = lazy(() => import('./SurveillanceDrawer').then((m) => ({ default: m.SurveillanceDrawer })));

export type RightDrawerTab = 'pankou' | 'zhuli' | 'zijin' | 'jianguan' | 'caiwu' | 'model';

interface Props {
  drawerTab: RightDrawerTab;
  symbol?: string;
  stockName?: string;
  orderbook: OrderBookSnapshot | null;
  ticks: TickTrade[];
  account: AccountSnapshot | null;
  modelLogs: ModelLogItem[];
  demoBotEnabled: boolean;
  onPickPrice: (price: number, suggestedSide?: Side) => void;
  onToggleDemoBot: (enabled: boolean) => void;
  onSwitchDrawerTab?: (tab: RightDrawerTab) => void;
  onOpenArena?: () => void;
  onOpenProLab?: (tab: ProLabTab) => void;
  onSimulateDaysDone?: (days: number, tradingDayAfter: number, summary: string) => void;
  onAccountChanged?: () => void;
  onNotify?: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onClose?: () => void;
}

const CN_NUMS = ['一', '二', '三', '四', '五', '六', '七', '八', '九', '十'];

const PHASE_LABEL: Record<string, { text: string; color: string; bg: string }> = {
  OPEN_AUCTION_CANCEL: { text: '开盘竞价·可撤', color: '#d95a00', bg: '#fff4e6' },
  OPEN_AUCTION_LOCKED: { text: '开盘竞价·锁撤', color: '#ff2436', bg: '#fff1f0' },
  PRE_OPEN_WAIT: { text: '待连续竞价', color: '#666', bg: '#f2f3f5' },
  CONTINUOUS_AM: { text: '早盘连续竞价', color: '#009c67', bg: '#e6f7ee' },
  LUNCH_BREAK: { text: '午间休市', color: '#666', bg: '#f2f3f5' },
  CONTINUOUS_PM: { text: '午盘连续竞价', color: '#009c67', bg: '#e6f7ee' },
  CLOSE_AUCTION_LOCKED: { text: '收盘竞价·锁撤', color: '#ff2436', bg: '#fff1f0' },
  AFTER_HOURS_FIXED: { text: '盘后固定定价(科创/创业)', color: '#722ed1', bg: '#f9f0ff' },
  CLOSED: { text: '已收盘', color: '#888', bg: '#f2f3f5' },
};

export const OrderBookPanel: React.FC<Props> = ({
  drawerTab,
  symbol,
  stockName,
  orderbook,
  ticks,
  account,
  modelLogs,
  demoBotEnabled,
  onPickPrice,
  onToggleDemoBot,
  onSwitchDrawerTab,
  onOpenArena,
  onOpenProLab,
  onSimulateDaysDone,
  onAccountChanged,
  onNotify,
  onClose,
}) => {
  const [depthLevels, setDepthLevels] = useState<5 | 10>(5);
  const [bigOnly, setBigOnly] = useState(false);
  const prevLadderRef = useRef<Map<string, number>>(new Map());
  const [flashMap, setFlashMap] = useState<Record<string, 'up' | 'down'>>({});
  const [capFlow, setCapFlow] = useState<CapitalFlowResponse | null>(null);
  const [impactCurve, setImpactCurve] = useState<ImpactCurveResponse | null>(null);
  const [depthHover, setDepthHover] = useState<{
    side: 'BUY' | 'SELL';
    rank: number;
    price: number;
    cumLots: number;
    cumRmb: number;
    x: number;
    y: number;
  } | null>(null);
  const [impactHoverIdx, setImpactHoverIdx] = useState<number | null>(null);

  const curSym = orderbook?.symbol || symbol || 'sh600519';
  useEffect(() => {
    if (drawerTab !== 'zijin') return;
    let alive = true;
    api
      .getCapitalFlow(curSym, 8)
      .then((res) => {
        if (alive) setCapFlow(res);
      })
      .catch(() => {});
    api
      .getImpactCurve(curSym, orderbook?.mode === 'LIVE' ? 'LIVE' : 'SIM')
      .then((res) => {
        if (alive) setImpactCurve(res);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [drawerTab, curSym, orderbook?.mode]);

  useEffect(() => {
    if (!orderbook) return;
    const prev = prevLadderRef.current;
    const next = new Map<string, number>();
    const flashes: Record<string, 'up' | 'down'> = {};
    for (const lvl of orderbook.asks.slice(0, 10)) {
      const k = `A:${lvl.price}`;
      next.set(k, lvl.lots);
      const old = prev.get(k);
      if (old !== undefined && old !== lvl.lots) {
        flashes[k] = lvl.lots > old ? 'down' : 'up';
      }
    }
    for (const lvl of orderbook.bids.slice(0, 10)) {
      const k = `B:${lvl.price}`;
      next.set(k, lvl.lots);
      const old = prev.get(k);
      if (old !== undefined && old !== lvl.lots) {
        flashes[k] = lvl.lots > old ? 'up' : 'down';
      }
    }
    prevLadderRef.current = next;
    if (Object.keys(flashes).length > 0) {
      setFlashMap(flashes);
      const t = setTimeout(() => setFlashMap({}), 360);
      return () => clearTimeout(t);
    }
  }, [orderbook?.timestamp, orderbook?.symbol]);

  const drawerFallback = (
    <aside className="right-drawer">
      <div className="drawer-header">
        <span className="drawer-title">加载模块中...</span>
      </div>
      <div style={{ padding: 16, color: '#888', fontSize: 12 }}>正在载入专业面板...</div>
    </aside>
  );

  if (drawerTab === 'caiwu') {
    return (
      <Suspense fallback={drawerFallback}>
        <FinancialsPanel
          symbol={orderbook?.symbol || symbol || 'sh600519'}
          orderbook={orderbook}
          onClose={onClose}
        />
      </Suspense>
    );
  }

  if (drawerTab === 'zhuli') {
    return (
      <Suspense fallback={drawerFallback}>
        <MainForceDrawer
          symbol={curSym}
          stockName={stockName || curSym}
          onPickPrice={onPickPrice}
          onSimulateDaysDone={(days, dAfter, summary) => onSimulateDaysDone?.(days, dAfter, summary)}
          onOpenProLab={(tab) => onOpenProLab?.(tab)}
          onNotify={(msg, lvl) => onNotify?.(msg, lvl)}
          onClose={onClose}
        />
      </Suspense>
    );
  }

  if (drawerTab === 'jianguan') {
    return (
      <Suspense fallback={drawerFallback}>
        <SurveillanceDrawer
          symbol={curSym}
          stockName={stockName || curSym}
          lastPrice={orderbook?.last_price || 0}
          marginCrowdingScore={orderbook?.margin_crowding_score ?? 0}
          marginCrowdingLabel={orderbook?.margin_crowding_label || '正常'}
          onAccountChanged={() => onAccountChanged?.()}
          onOpenProLab={(tab) => onOpenProLab?.(tab)}
          onNotify={(msg, lvl) => onNotify?.(msg, lvl)}
          onClose={onClose}
        />
      </Suspense>
    );
  }

  const renderCloseBtn = () =>
    onClose ? (
      <button className="drawer-close-btn" onClick={onClose} title="收起侧栏以全屏看图">
        <X size={16} />
      </button>
    ) : null;

  if (!orderbook) {
    return (
      <aside className="right-drawer">
        <div className="drawer-header">
          <span className="drawer-title">盘口</span>
          {renderCloseBtn()}
        </div>
        <div style={{ padding: 16, color: '#999999' }}>等待盘口数据...</div>
      </aside>
    );
  }

  // ==================== TAB: 资金与盘口深度 ====================
  if (drawerTab === 'zijin') {
    const totalLots = Math.max(1, orderbook.outer_lots + orderbook.inner_lots);
    const outerPct = Math.round((orderbook.outer_lots / totalLots) * 100);
    const netLots = orderbook.outer_lots - orderbook.inner_lots;
    const netAmtEst = netLots * 100 * orderbook.last_price;
    const askLots = Math.floor(orderbook.total_ask_volume / 100);
    const bidLots = Math.floor(orderbook.total_bid_volume / 100);
    const bookTotal = Math.max(1, askLots + bidLots);
    const bidSharePct = Math.round((bidLots / bookTotal) * 100);

    return (
      <aside className="right-drawer">
        <div className="drawer-header">
          <span className="drawer-title">资金</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <span className="muted mono" style={{ fontSize: 12 }}>{orderbook.symbol.slice(2)}</span>
            {renderCloseBtn()}
          </div>
        </div>
        <div style={{ flex: 1, overflowY: 'auto', paddingBottom: 14 }}>
          <div className="money-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <b style={{ fontSize: 13.5 }}>内外盘主动资金</b>
              <span className={netLots >= 0 ? 'money-pill-in mono' : 'money-pill-out mono'}>
                {netLots >= 0 ? '净流入 ' : '净流出 '}
                {fmtMoney(Math.abs(netAmtEst))}
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }} className="mono">
              <span>外盘(主动买) <b className="up">{fmtLots(orderbook.outer_lots)}手</b></span>
              <span>内盘(主动卖) <b className="down">{fmtLots(orderbook.inner_lots)}手</b></span>
            </div>
            <div className="weibi-track" style={{ height: 7 }}>
              <div className="weibi-fill-bid" style={{ width: `${outerPct}%` }} />
            </div>
          </div>

          <div className="money-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <b style={{ fontSize: 13.5 }}>盘口委买 / 委卖深度</b>
              <span className={`mono ${orderbook.weibi_pct >= 0 ? 'up' : 'down'}`} style={{ fontWeight: 700 }}>
                委比 {orderbook.weibi_pct >= 0 ? '+' : ''}
                {orderbook.weibi_pct.toFixed(2)}%
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }} className="mono">
              <span>买盘总量 <b className="up">{fmtLots(bidLots)}手</b></span>
              <span>卖盘总量 <b className="down">{fmtLots(askLots)}手</b></span>
            </div>
            <div className="weibi-track" style={{ height: 7 }}>
              <div className="weibi-fill-bid" style={{ width: `${bidSharePct}%` }} />
            </div>
            <div style={{ marginTop: 8, fontSize: 12, color: '#666', lineHeight: 1.6 }} className="mono">
              <div>买卖价差：{orderbook.spread.toFixed(2)} 元（{orderbook.spread_bps.toFixed(1)} bps）</div>
              <div>委差：{orderbook.weicha_lots >= 0 ? '+' : ''}{fmtLots(orderbook.weicha_lots)} 手</div>
            </div>
          </div>

          {/* 10-Level Cumulative Depth Area Chart + Sweep-Cost Impact Estimator */}
          {(() => {
            const bids10 = orderbook.bids.slice(0, 10);
            const asks10 = orderbook.asks.slice(0, 10);
            let cumB = 0;
            let cumBRmb = 0;
            const bidCum = bids10.map((l) => {
              cumB += l.lots;
              cumBRmb += l.price * l.volume;
              return { price: l.price, cum: cumB, cumRmb: cumBRmb };
            });
            let cumA = 0;
            let cumARmb = 0;
            const askCum = asks10.map((l) => {
              cumA += l.lots;
              cumARmb += l.price * l.volume;
              return { price: l.price, cum: cumA, cumRmb: cumARmb };
            });
            const maxCum = Math.max(1, cumB, cumA);
            const W = 304;
            const H = 96;
            const midX = W / 2;
            const padB = 15;
            const padT = 8;
            const ch = H - padB - padT;
            const yOf = (v: number) => padT + (1 - v / maxCum) * ch;

            // Left half: bid cumulative step from midX -> 4
            const bidStepW = (midX - 8) / Math.max(1, bidCum.length);
            const bidPts: string[] = [];
            if (bidCum.length > 0) {
              bidPts.push(`${(midX - 4).toFixed(1)},${H - padB}`);
              bidCum.forEach((pt, idx) => {
                const x1 = midX - 4 - idx * bidStepW;
                const x2 = midX - 4 - (idx + 1) * bidStepW;
                const y = yOf(pt.cum);
                bidPts.push(`${x1.toFixed(1)},${y.toFixed(1)}`);
                bidPts.push(`${x2.toFixed(1)},${y.toFixed(1)}`);
              });
              bidPts.push(`${(midX - 4 - bidCum.length * bidStepW).toFixed(1)},${H - padB}`);
            }

            // Right half: ask cumulative step from midX -> W - 4
            const askStepW = (midX - 8) / Math.max(1, askCum.length);
            const askPts: string[] = [];
            if (askCum.length > 0) {
              askPts.push(`${(midX + 4).toFixed(1)},${H - padB}`);
              askCum.forEach((pt, idx) => {
                const x1 = midX + 4 + idx * askStepW;
                const x2 = midX + 4 + (idx + 1) * askStepW;
                const y = yOf(pt.cum);
                askPts.push(`${x1.toFixed(1)},${y.toFixed(1)}`);
                askPts.push(`${x2.toFixed(1)},${y.toFixed(1)}`);
              });
              askPts.push(`${(midX + 4 + askCum.length * askStepW).toFixed(1)},${H - padB}`);
            }

            const ask5Amt = asks10.slice(0, 5).reduce((s, l) => s + l.price * l.volume, 0);
            const ask10Amt = asks10.reduce((s, l) => s + l.price * l.volume, 0);
            const bid5Amt = bids10.slice(0, 5).reduce((s, l) => s + l.price * l.volume, 0);
            const ask5Worst = asks10.length > 0 ? asks10[Math.min(4, asks10.length - 1)].price : 0;
            const ask5ImpPct = orderbook.last_price > 0 && ask5Worst > 0 ? ((ask5Worst - orderbook.last_price) / orderbook.last_price) * 100 : 0;
            const bid5Worst = bids10.length > 0 ? bids10[Math.min(4, bids10.length - 1)].price : 0;
            const bid5ImpPct = orderbook.last_price > 0 && bid5Worst > 0 ? ((bid5Worst - orderbook.last_price) / orderbook.last_price) * 100 : 0;
            const liqGrade =
              ask5Amt >= 5_000_000 && orderbook.spread_bps <= 15
                ? { label: '极深充裕', bg: '#f6ffed', col: '#007a50', bd: '#b7ebcf' }
                : ask5Amt >= 800_000 && orderbook.spread_bps <= 40
                  ? { label: '深度良好', bg: '#f0f7ff', col: '#0958d9', bd: '#91caff' }
                  : { label: '盘口偏薄', bg: '#fff7e6', col: '#d46b08', bd: '#ffd591' };

            return (
              <>
                <div className="money-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4, gap: 4 }}>
                    <b style={{ fontSize: 13 }}>十档累计深度图 (Depth)</b>
                    <span className="muted mono" style={{ fontSize: 10 }}>
                      {depthHover ? (
                        <b className={depthHover.side === 'BUY' ? 'up' : 'down'}>
                          {depthHover.side === 'BUY' ? `买${depthHover.rank}` : `卖${depthHover.rank}`} ¥{depthHover.price.toFixed(2)} · 累{fmtLots(depthHover.cumLots)}手 ({fmtMoney(depthHover.cumRmb)})
                        </b>
                      ) : (
                        `最大 ${fmtLots(maxCum)}手 · 悬停/点击填价`
                      )}
                    </span>
                  </div>
                  <svg
                    viewBox={`0 0 ${W} ${H}`}
                    style={{ width: '100%', height: 96, display: 'block', background: '#fafbfc', borderRadius: 4, border: '1px solid #f0f0f0', cursor: 'crosshair' }}
                    onMouseLeave={() => setDepthHover(null)}
                    onMouseMove={(e) => {
                      const rect = e.currentTarget.getBoundingClientRect();
                      const rx = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                      if (rx < midX && bidCum.length > 0) {
                        const idx = Math.max(0, Math.min(bidCum.length - 1, Math.floor((midX - 4 - rx) / Math.max(1, bidStepW))));
                        const pt = bidCum[idx];
                        const cx = midX - 4 - (idx + 0.5) * bidStepW;
                        setDepthHover({ side: 'BUY', rank: idx + 1, price: pt.price, cumLots: pt.cum, cumRmb: pt.cumRmb, x: cx, y: yOf(pt.cum) });
                      } else if (rx >= midX && askCum.length > 0) {
                        const idx = Math.max(0, Math.min(askCum.length - 1, Math.floor((rx - (midX + 4)) / Math.max(1, askStepW))));
                        const pt = askCum[idx];
                        const cx = midX + 4 + (idx + 0.5) * askStepW;
                        setDepthHover({ side: 'SELL', rank: idx + 1, price: pt.price, cumLots: pt.cum, cumRmb: pt.cumRmb, x: cx, y: yOf(pt.cum) });
                      }
                    }}
                    onClick={() => {
                      if (depthHover && depthHover.price > 0) {
                        onPickPrice(depthHover.price, depthHover.side);
                        onNotify?.(`已将${depthHover.side === 'BUY' ? `买${depthHover.rank}` : `卖${depthHover.rank}`} ¥${depthHover.price.toFixed(2)} 填入委托单`, 'ok');
                      }
                    }}
                  >
                    <line x1={midX} y1={padT} x2={midX} y2={H - padB} stroke="#e0e3ea" strokeDasharray="3 3" />
                    {bidPts.length > 0 && (
                      <polygon points={bidPts.join(' ')} fill="rgba(255,57,26,0.22)" stroke="#ff391a" strokeWidth="1.5" />
                    )}
                    {askPts.length > 0 && (
                      <polygon points={askPts.join(' ')} fill="rgba(0,156,103,0.20)" stroke="#009c67" strokeWidth="1.5" />
                    )}
                    {depthHover && (
                      <g>
                        <line x1={depthHover.x} y1={padT} x2={depthHover.x} y2={H - padB} stroke={depthHover.side === 'BUY' ? '#ff391a' : '#009c67'} strokeDasharray="2 2" strokeWidth="1" />
                        <circle cx={depthHover.x} cy={depthHover.y} r="3.6" fill={depthHover.side === 'BUY' ? '#ff391a' : '#009c67'} stroke="#fff" strokeWidth="1.4" />
                      </g>
                    )}
                    <text x="6" y={H - 3} fontSize="9.5" fill="#ff391a" fontFamily="Consolas, monospace">
                      {bidCum.length ? `买${bidCum.length} ¥${bidCum[bidCum.length - 1].price.toFixed(2)}` : '无买盘'}
                    </text>
                    <text x={midX} y={H - 3} textAnchor="middle" fontSize="9.5" fill="#555" fontFamily="Consolas, monospace">
                      现 ¥{orderbook.last_price.toFixed(2)}
                    </text>
                    <text x={W - 6} y={H - 3} textAnchor="end" fontSize="9.5" fill="#009c67" fontFamily="Consolas, monospace">
                      {askCum.length ? `卖${askCum.length} ¥${askCum[askCum.length - 1].price.toFixed(2)}` : '卖空'}
                    </text>
                  </svg>
                </div>

                <div className="money-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <b style={{ fontSize: 13 }}>盘口资金冲击测算器</b>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: '1px 6px', borderRadius: 4, background: liqGrade.bg, color: liqGrade.col, border: `1px solid ${liqGrade.bd}` }}>
                      {liqGrade.label}
                    </span>
                  </div>
                  <div className="fin-rows mono" style={{ fontSize: 11.5 }}>
                    <div className="fin-row">
                      <span className="muted">扫光五档卖盘需</span>
                      <span>
                        <b className="up">{ask5Amt > 0 ? fmtMoney(ask5Amt) : '已买空'}</b>
                        {ask5Amt > 0 && <span className="muted"> ({ask5ImpPct >= 0 ? '+' : ''}{ask5ImpPct.toFixed(2)}%)</span>}
                      </span>
                    </div>
                    <div className="fin-row">
                      <span className="muted">吃穿全部十档卖盘</span>
                      <b className="up">{ask10Amt > 0 ? fmtMoney(ask10Amt) : '无卖单'}</b>
                    </div>
                    <div className="fin-row">
                      <span className="muted">五档买盘承接上限</span>
                      <span>
                        <b className="down">{bid5Amt > 0 ? fmtMoney(bid5Amt) : '承接枯竭'}</b>
                        {bid5Amt > 0 && <span className="muted"> ({bid5ImpPct.toFixed(2)}%)</span>}
                      </span>
                    </div>
                  </div>
                </div>
                {impactCurve && impactCurve.points.length > 0 && (() => {
                  const pts = impactCurve.points.slice(0, 7);
                  const maxBps = Math.max(
                    10,
                    ...pts.map((p) => Math.max(p.buy_slippage_bps || 0, p.sell_slippage_bps || 0)),
                  );
                  const cW = 286;
                  const cH = 92;
                  const pL = 28;
                  const pR = 10;
                  const pT = 10;
                  const pB = 18;
                  const plotW = cW - pL - pR;
                  const plotH = cH - pT - pB;
                  const toX = (i: number) => pL + (pts.length > 1 ? (i / (pts.length - 1)) * plotW : plotW / 2);
                  const toY = (v: number) => pT + plotH - Math.min(1, Math.max(0, v / maxBps)) * plotH;
                  const buyLine = pts.map((p, i) => `${toX(i).toFixed(1)},${toY(p.buy_slippage_bps).toFixed(1)}`).join(' ');
                  const sellLine = pts.map((p, i) => `${toX(i).toFixed(1)},${toY(p.sell_slippage_bps).toFixed(1)}`).join(' ');
                  const hovImp = impactHoverIdx !== null && pts[impactHoverIdx] ? pts[impactHoverIdx] : null;
                  return (
                    <div className="money-card">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, gap: 4 }}>
                        <b style={{ fontSize: 13 }}>多档大单冲击曲线 (Kyle λ)</b>
                        <span className="muted mono" style={{ fontSize: 10 }}>
                          {hovImp ? (
                            <>
                              ¥{(hovImp.order_rmb / 10000).toFixed(0)}万: <b className="up">+{hovImp.buy_slippage_bps.toFixed(1)}</b>/<b className="down">-{hovImp.sell_slippage_bps.toFixed(1)}bp</b>
                            </>
                          ) : (
                            `50bp买容 ${fmtMoney(impactCurve.capacity_50bps_buy_rmb)}`
                          )}
                        </span>
                      </div>
                      <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5, marginBottom: 6 }}>
                        <div style={{ background: '#fff5f5', border: '1px solid #ffccc7', borderRadius: 5, padding: '3px 6px', fontSize: 10.5 }}>
                          <span className="muted">买λ </span>
                          <b className="up">{impactCurve.kyle_lambda_buy_bps_per_1m.toFixed(1)}</b>
                          <span className="muted"> bp/百万</span>
                        </div>
                        <div style={{ background: '#f0fdf4', border: '1px solid #b7ebcf', borderRadius: 5, padding: '3px 6px', fontSize: 10.5 }}>
                          <span className="muted">卖λ </span>
                          <b className="down">{impactCurve.kyle_lambda_sell_bps_per_1m.toFixed(1)}</b>
                          <span className="muted"> bp/百万</span>
                        </div>
                      </div>
                      <svg
                        viewBox={`0 0 ${cW} ${cH}`}
                        style={{ width: '100%', height: 92, display: 'block', background: '#fafbfc', border: '1px solid #edf0f5', borderRadius: 6, marginBottom: 6, cursor: 'crosshair' }}
                        onMouseLeave={() => setImpactHoverIdx(null)}
                        onMouseMove={(e) => {
                          if (pts.length <= 1) return;
                          const rect = e.currentTarget.getBoundingClientRect();
                          const rx = ((e.clientX - rect.left) / Math.max(1, rect.width)) * cW;
                          const frac = Math.max(0, Math.min(1, (rx - pL) / Math.max(1, plotW)));
                          setImpactHoverIdx(Math.round(frac * (pts.length - 1)));
                        }}
                      >
                        {[0.25, 0.5, 0.75, 1].map((fr) => {
                          const y = pT + plotH * (1 - fr);
                          return (
                            <g key={fr}>
                              <line x1={pL} y1={y} x2={cW - pR} y2={y} stroke="#eceef2" strokeWidth={1} strokeDasharray="2 2" />
                              <text x={pL - 3} y={y + 3} textAnchor="end" fontSize="8.5" fill="#94a3b8" fontFamily="Consolas, monospace">
                                {Math.round(maxBps * fr)}
                              </text>
                            </g>
                          );
                        })}
                        <polyline fill="none" stroke="#ff391a" strokeWidth={2} points={buyLine} />
                        <polyline fill="none" stroke="#009c67" strokeWidth={2} strokeDasharray="4 2" points={sellLine} />
                        {impactHoverIdx !== null && pts[impactHoverIdx] && (
                          <line x1={toX(impactHoverIdx)} y1={pT} x2={toX(impactHoverIdx)} y2={pT + plotH} stroke="#94a3b8" strokeDasharray="2 2" strokeWidth={1} />
                        )}
                        {pts.map((p, i) => {
                          const isHov = impactHoverIdx === i;
                          return (
                            <g key={p.order_rmb}>
                              <circle cx={toX(i)} cy={toY(p.buy_slippage_bps)} r={isHov ? 4.2 : 2.5} fill="#ff391a" stroke={isHov ? '#fff' : 'none'} strokeWidth={1.3}>
                                <title>{`买 ¥${(p.order_rmb / 10000).toFixed(0)}万: +${p.buy_slippage_bps.toFixed(1)}bp (${p.buy_levels_swept}档)`}</title>
                              </circle>
                              <circle cx={toX(i)} cy={toY(p.sell_slippage_bps)} r={isHov ? 4.2 : 2.5} fill="#009c67" stroke={isHov ? '#fff' : 'none'} strokeWidth={1.3}>
                                <title>{`卖 ¥${(p.order_rmb / 10000).toFixed(0)}万: -${p.sell_slippage_bps.toFixed(1)}bp (${p.sell_levels_swept}档)`}</title>
                              </circle>
                              {(i === 0 || i === pts.length - 1 || i === Math.floor(pts.length / 2)) && (
                                <text x={toX(i)} y={cH - 4} textAnchor={i === 0 ? 'start' : i === pts.length - 1 ? 'end' : 'middle'} fontSize="8.5" fill="#64748b" fontFamily="Consolas, monospace">
                                  {(p.order_rmb / 10000).toFixed(0)}万
                                </text>
                              )}
                            </g>
                          );
                        })}
                        <text x={pL + 4} y={pT + 9} fontSize="8.5" fill="#ff391a" fontWeight="700">● 买滑点(bp)</text>
                        <text x={pL + 66} y={pT + 9} fontSize="8.5" fill="#009c67" fontWeight="700">╌ 卖滑点(bp)</text>
                      </svg>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 10.5 }} className="mono">
                        <thead>
                          <tr style={{ color: '#888', borderBottom: '1px solid #f0f0f0', textAlign: 'right' }}>
                            <th style={{ textAlign: 'left', paddingBottom: 3 }}>金额</th>
                            <th style={{ paddingBottom: 3 }}>买滑点</th>
                            <th style={{ paddingBottom: 3 }}>卖滑点</th>
                            <th style={{ paddingBottom: 3 }}>吃穿</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pts.slice(0, 6).map((pt, idx) => (
                            <tr
                              key={pt.order_rmb}
                              style={{
                                borderBottom: '1px solid #f7f7f7',
                                textAlign: 'right',
                                background: impactHoverIdx === idx ? '#fff5f5' : undefined,
                              }}
                              onMouseEnter={() => setImpactHoverIdx(idx)}
                              onMouseLeave={() => setImpactHoverIdx(null)}
                            >
                              <td style={{ textAlign: 'left', padding: '2px 0' }}>¥{(pt.order_rmb / 10000).toFixed(0)}万</td>
                              <td className={pt.buy_exhausts_book ? 'up' : ''}>{pt.buy_slippage_bps.toFixed(1)}bp</td>
                              <td className={pt.sell_exhausts_book ? 'down' : ''}>{pt.sell_slippage_bps.toFixed(1)}bp</td>
                              <td className="muted">{pt.buy_exhausts_book || pt.sell_exhausts_book ? '⚠️扫空' : `${pt.buy_levels_swept}/${pt.sell_levels_swept}档`}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                })()}
              </>
            );
          })()}

          {/* Real Individual-Stock Capital Flow Breakdown (超大单/大单/中单/小单 + 近8日主力趋势) */}
          {capFlow && capFlow.latest && (() => {
            const lat = capFlow.latest;
            const tiers = [
              { label: '超大单', net: lat.super_large_net, pct: lat.super_large_pct },
              { label: '大单', net: lat.large_net, pct: lat.large_pct },
              { label: '中单', net: lat.medium_net, pct: lat.medium_pct },
              { label: '小单', net: lat.small_net, pct: lat.small_pct },
            ];
            const maxAbsTier = Math.max(1, ...tiers.map((t) => Math.abs(t.net)));
            const hist = capFlow.history.slice(-8);
            const maxAbsHist = Math.max(1, ...hist.map((h) => Math.abs(h.main_net)));
            return (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>真实主力资金流向</b>
                  <span className="muted mono" style={{ fontSize: 10.5 }}>{lat.date}</span>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 8 }} className="mono">
                  <span>
                    主力净额{' '}
                    <b className={lat.main_net >= 0 ? 'up' : 'down'}>
                      {lat.main_net >= 0 ? '+' : ''}
                      {fmtMoney(lat.main_net)}
                    </b>
                  </span>
                  <span>
                    5日累计{' '}
                    <b className={capFlow.main_net_5d >= 0 ? 'up' : 'down'}>
                      {capFlow.main_net_5d >= 0 ? '+' : ''}
                      {fmtMoney(capFlow.main_net_5d)}
                    </b>
                  </span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5, marginBottom: 9 }} className="mono">
                  {tiers.map((t) => {
                    const isPos = t.net >= 0;
                    const barW = Math.max(4, Math.round((Math.abs(t.net) / maxAbsTier) * 100));
                    return (
                      <div key={t.label} style={{ display: 'grid', gridTemplateColumns: '42px 1fr 78px', alignItems: 'center', gap: 6, fontSize: 11 }}>
                        <span className="muted">{t.label}</span>
                        <div style={{ height: 6, background: '#f0f1f5', borderRadius: 3, overflow: 'hidden' }}>
                          <div style={{ width: `${barW}%`, height: '100%', background: isPos ? '#ff391a' : '#009c67', borderRadius: 3 }} />
                        </div>
                        <span className={isPos ? 'up' : 'down'} style={{ textAlign: 'right', fontWeight: 600 }}>
                          {isPos ? '+' : ''}{fmtMoney(t.net)}
                        </span>
                      </div>
                    );
                  })}
                </div>
                {hist.length > 0 && (
                  <div>
                    <div className="muted" style={{ fontSize: 10, marginBottom: 4 }}>近{hist.length}日主力净流入趋势</div>
                    <div style={{ display: 'grid', gridTemplateColumns: `repeat(${hist.length}, 1fr)`, gap: 4, alignItems: 'center', height: 52 }}>
                      {hist.map((h) => {
                        const isPos = h.main_net >= 0;
                        const bh = Math.max(3, Math.round((Math.abs(h.main_net) / maxAbsHist) * 20));
                        return (
                          <div
                            key={h.date}
                            title={`${h.date}: 主力 ${h.main_net >= 0 ? '+' : ''}${fmtMoney(h.main_net)} (${h.change_pct >= 0 ? '+' : ''}${h.change_pct.toFixed(2)}%)`}
                            style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', height: '100%', justifyContent: 'center' }}
                          >
                            <div style={{ height: 22, display: 'flex', alignItems: 'flex-end' }}>
                              {isPos && <div style={{ width: 12, height: bh, background: '#ff391a', borderRadius: '2px 2px 0 0' }} />}
                            </div>
                            <div style={{ width: '100%', height: 1, background: '#e5e7eb' }} />
                            <div style={{ height: 22, display: 'flex', alignItems: 'flex-start' }}>
                              {!isPos && <div style={{ width: 12, height: bh, background: '#009c67', borderRadius: '0 0 2px 2px' }} />}
                            </div>
                            <span className="muted mono" style={{ fontSize: 9 }}>{h.date.slice(5)}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })()}

          {account && (
            <div className="money-card">
              <b style={{ fontSize: 13.5, display: 'block', marginBottom: 10 }}>模拟账户成本与滑点</b>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }} className="mono">
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>累计成交</div>
                  <b style={{ fontSize: 14 }}>{account.trade_count} 笔</b>
                </div>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>累计手续费</div>
                  <b style={{ fontSize: 14 }}>¥{account.total_fees_paid.toFixed(2)}</b>
                </div>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>累计滑点损耗</div>
                  <b className={account.total_slippage_cost > 0 ? 'up' : 'down'} style={{ fontSize: 14 }}>
                    ¥{account.total_slippage_cost.toFixed(2)}
                  </b>
                </div>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>冻结资金</div>
                  <b style={{ fontSize: 14 }}>{fmtMoney(account.frozen_cash)}</b>
                </div>
              </div>
            </div>
          )}
        </div>
      </aside>
    );
  }

  // ==================== TAB: 模型交易口 ====================
  if (drawerTab === 'model') {
    return (
      <aside className="right-drawer">
        <div className="drawer-header">
          <span className="drawer-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Bot size={17} color="#ff2436" /> 模型交易口
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <a href="/docs" target="_blank" rel="noreferrer" className="blue" style={{ fontSize: 12, textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
              Swagger <ExternalLink size={12} />
            </a>
            {renderCloseBtn()}
          </div>
        </div>
        <div style={{ padding: '8px 14px 12px 14px', borderBottom: '1px solid #f0f0f0', display: 'flex', flexDirection: 'column', gap: 8 }}>
          <button
            className={`submit-order-btn ${demoBotEnabled ? 'submit-sell' : 'submit-buy'}`}
            style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}
            onClick={() => onToggleDemoBot(!demoBotEnabled)}
          >
            {demoBotEnabled ? <Square size={12} /> : <Play size={12} />}
            {demoBotEnabled ? '停止全部 AI 竞技策略' : '启动 AI 多策略竞技场'}
          </button>
          {onOpenArena && (
            <button
              className="ctrl-btn"
              style={{ justifyContent: 'center', height: 28 }}
              onClick={onOpenArena}
            >
              展开底部 AI 竞技场排行榜 & 接入代码 →
            </button>
          )}
          <div style={{ fontSize: 11.5, color: '#666', lineHeight: 1.65 }} className="mono">
            <div>REST 下单：<b>POST /api/v1/orders</b></div>
            <div>模型观测：<b>GET /api/v1/agent/observation/{orderbook.symbol}</b></div>
            <div>LLM 工具：<b>GET /api/v1/agent/tools</b></div>
            <div>WS 推送：<b>ws://127.0.0.1:8765/ws/stream</b></div>
          </div>
        </div>
        <div style={{ padding: '8px 14px', fontSize: 13, fontWeight: 700, borderBottom: '1px solid #f0f0f0' }}>
          实时模型决策日志 ({modelLogs.length})
        </div>
        <div style={{ flex: 1, overflowY: 'auto', padding: '4px 12px' }} className="mono">
          {modelLogs.length === 0 ? (
            <div style={{ padding: 24, textAlign: 'center', color: '#999', fontSize: 12 }}>
              暂无外部模型调用。可启动上方演示机器人，或运行 sdk/demo_llm_agent.py
            </div>
          ) : (
            modelLogs.map((m) => (
              <div key={m.id} style={{ padding: '8px 2px', borderBottom: '1px solid #f3f4f6', fontSize: 11.5 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                  <b className="blue">{m.source.replace('MODEL:', '')}</b>
                  <span className="muted">{m.time_str}</span>
                </div>
                <div style={{ color: '#222', lineHeight: 1.4 }}>{m.detail}</div>
              </div>
            ))
          )}
        </div>
      </aside>
    );
  }

  // ==================== DEFAULT TAB: EXACT 10JQKA 盘口 ====================
  const effectiveDepth = orderbook.mode === 'LIVE' ? 5 : depthLevels;
  const rawAsks = orderbook.asks.slice(0, effectiveDepth);
  const rawBids = orderbook.bids.slice(0, effectiveDepth);

  const paddedAsks: Array<typeof rawAsks[number] | null> = [];
  for (let i = effectiveDepth - 1; i >= 0; i--) {
    paddedAsks.push(rawAsks[i] || null);
  }
  const paddedBids: Array<typeof rawBids[number] | null> = [];
  for (let i = 0; i < effectiveDepth; i++) {
    paddedBids.push(rawBids[i] || null);
  }

  const maxLots = Math.max(1, ...rawAsks.map((a) => a.lots), ...rawBids.map((b) => b.lots));
  const isCompact = effectiveDepth === 10;

  const phaseBadge = orderbook.session_phase ? PHASE_LABEL[orderbook.session_phase] : null;
  const ask1Q = orderbook.ask1_queue || [];
  const bid1Q = orderbook.bid1_queue || [];

  return (
    <aside className="right-drawer">
      <div className="drawer-header">
        <span className="drawer-title">盘口</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {orderbook.sim_time_str && (
            <span className="mono" style={{ fontSize: 11.5, color: '#555', fontWeight: 600 }}>
              {orderbook.sim_time_str}
            </span>
          )}
          {phaseBadge && orderbook.mode === 'SIM' && (
            <span
              style={{
                fontSize: 10.5,
                fontWeight: 700,
                padding: '1px 6px',
                borderRadius: 4,
                color: phaseBadge.color,
                background: phaseBadge.bg,
              }}
            >
              {phaseBadge.text}
            </span>
          )}
          {renderCloseBtn()}
        </div>
      </div>

      {/* Live Call Auction Equilibrium Visual Monitor + Spoof Alert + Timeline Chart (09:15-09:25 & 14:57-15:00) */}
      {orderbook.call_auction?.active && (() => {
        const ca = orderbook.call_auction;
        const refChgPct =
          ca.indicative_change_pct !== undefined
            ? ca.indicative_change_pct
            : orderbook.prev_close > 0 && ca.ref_price > 0
              ? ((ca.ref_price - orderbook.prev_close) / orderbook.prev_close) * 100
              : 0;
        const totalAuc = Math.max(1, ca.matched_volume_lots + ca.unmatched_volume_lots);
        const matchPct = Math.round((ca.matched_volume_lots / totalAuc) * 100);
        const unmatchPct = 100 - matchPct;
        const unmatchColor = ca.unmatched_side === 'BUY' ? '#ff391a' : ca.unmatched_side === 'SELL' ? '#009c67' : '#d0d5dd';
        const secLeft = ca.seconds_to_lock ?? 0;
        const countdownLabel =
          ca.phase === 'OPEN_AUCTION_CANCEL'
            ? `距09:20锁撤 ${secLeft}s`
            : ca.phase === 'OPEN_AUCTION_LOCKED'
              ? `距09:25开盘 ${secLeft}s`
              : `距15:00收盘 ${secLeft}s`;
        const trace = ca.trace || [];
        const ramp = ca.commitment_ramp_mult ?? 1.0;

        // Build compact Level-2 Call-Auction SVG (top: equilibrium price curve vs prev_close; bottom: matched/unmatched bars)
        const svgW = 296;
        const svgH = 74;
        const pxTop = 6;
        const pxMidH = 38;
        const barBase = 70;
        const barMaxH = 22;
        const pc = orderbook.prev_close || ca.ref_price || 1;
        const prices = trace.map((t) => t.ref_price).filter((p) => p > 0);
        const minP = Math.min(pc * 0.996, ...(prices.length ? prices : [pc]));
        const maxP = Math.max(pc * 1.004, ...(prices.length ? prices : [pc]));
        const pSpan = Math.max(0.01, maxP - minP);
        const yPx = (p: number) => pxTop + (1 - (p - minP) / pSpan) * (pxMidH - pxTop);
        const maxBarVol = Math.max(1, ...trace.map((t) => t.matched_lots + t.unmatched_lots));

        return (
          <div className="auction-box mono" style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4 }}>
              <b style={{ color: '#c75300', fontSize: 12 }}>
                竞价参考价 ¥{fmtNum(ca.ref_price)}{' '}
                <span className={refChgPct > 0 ? 'up' : refChgPct < 0 ? 'down' : 'flat'}>
                  ({refChgPct >= 0 ? '+' : ''}{refChgPct.toFixed(2)}%)
                </span>
              </b>
              <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                {ramp >= 1.5 && (
                  <span
                    className="tag-mini"
                    style={{ background: '#fff0f6', color: '#c41d7f', border: '1px solid #ffadd2' }}
                    title="机构/ETF尾秒真实申报强度倍率"
                  >
                    冲刺 {ramp.toFixed(1)}x
                  </span>
                )}
                {!ca.can_cancel ? (
                  <span className="tag-mini tag-up">不可撤单</span>
                ) : (
                  <span className="tag-mini tag-board">可撤单</span>
                )}
              </div>
            </div>

            {/* Sub-Stage Label & Live Lock/Clear Countdown */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10.5, color: '#666' }}>
              <span>{ca.auction_stage_label || (ca.can_cancel ? '早盘试盘可撤单' : '锁撤真实博弈')}</span>
              <span style={{ fontWeight: 700, color: secLeft <= 20 ? '#ff2436' : '#c75300' }}>{countdownLabel}</span>
            </div>

            {/* Authentic 14:57-15:00 Closing Call Auction Institutional MOC Banner */}
            {ca.phase === 'CLOSE_AUCTION_LOCKED' && (
              <div
                style={{
                  padding: '3px 7px',
                  borderRadius: 4,
                  background: ramp >= 2.5 ? '#fff1f0' : '#f0f5ff',
                  border: `1px solid ${ramp >= 2.5 ? '#ffa39e' : '#adc6ff'}`,
                  color: ramp >= 2.5 ? '#cf1322' : '#1d39c4',
                  fontSize: 10.5,
                  fontWeight: 600,
                }}
              >
                {ramp >= 2.5
                  ? '⚡ 最后30秒 ETF/被动指数 MOC 集中申报冲刺（不可撤单 · 15:00单一收盘价撮合）'
                  : '🏦 14:57–15:00 尾盘三分钟收盘集合竞价（锁撤 · 机构调仓与收盘价护盘博弈）'}
              </div>
            )}

            {/* Authentic 09:15-09:19:50 Test-Wall Spoof & Pre-Lock Pull Warning Banner */}
            {ca.spoof_wall_active ? (
              <div
                style={{
                  padding: '4px 7px',
                  borderRadius: 4,
                  fontSize: 10.5,
                  fontWeight: 600,
                  background: '#fff2e8',
                  border: '1px solid #ffbb96',
                  color: '#d4380d',
                  lineHeight: 1.35,
                }}
              >
                🎭 游资试盘假封单在场 · {fmtLots(ca.spoof_wall_lots || 0)}手
                {ca.spoof_wall_side === 'SELL' ? '假跌停压单' : '假涨停托单'}（09:19:50前随时闪撤！）
              </div>
            ) : ca.spoof_pulled ? (
              <div
                style={{
                  padding: '4px 7px',
                  borderRadius: 4,
                  fontSize: 10.5,
                  fontWeight: 600,
                  background: '#fff1f0',
                  border: '1px solid #ffa39e',
                  color: '#cf1322',
                  lineHeight: 1.35,
                }}
              >
                ⚡ 09:19锁前闪撤！主力刚撤离 {fmtLots(ca.spoof_wall_lots || 0)}手假封单，虚拟价回归真实均衡
              </div>
            ) : null}

            {/* Live Level-2 Call-Auction Price Curve & Matched/Unmatched Bar Sparkline */}
            {trace.length >= 2 && (
              <svg
                viewBox={`0 0 ${svgW} ${svgH}`}
                style={{
                  width: '100%',
                  height: 74,
                  display: 'block',
                  background: '#fffcf7',
                  borderRadius: 4,
                  border: '1px solid #f5e2c6',
                }}
              >
                {/* Prev Close Baseline */}
                <line
                  x1={4}
                  y1={yPx(pc)}
                  x2={svgW - 4}
                  y2={yPx(pc)}
                  stroke="#d9d9d9"
                  strokeDasharray="3 3"
                  strokeWidth="1"
                />
                {/* Equilibrium Price Curve */}
                <polyline
                  fill="none"
                  stroke={refChgPct >= 0 ? '#ff391a' : '#009c67'}
                  strokeWidth="1.6"
                  points={trace
                    .map((pt, i) => {
                      const x = 6 + (i / Math.max(1, trace.length - 1)) * (svgW - 12);
                      return `${x.toFixed(1)},${yPx(pt.ref_price).toFixed(1)}`;
                    })
                    .join(' ')}
                />
                {/* Spoof-Active Amber Highlight Dots + Matched/Unmatched Histogram Bars */}
                {trace.map((pt, i) => {
                  const x = 6 + (i / Math.max(1, trace.length - 1)) * (svgW - 12);
                  const bw = Math.max(2, Math.min(7, (svgW - 14) / Math.max(8, trace.length) - 1));
                  const mH = (pt.matched_lots / maxBarVol) * barMaxH;
                  const uH = (pt.unmatched_lots / maxBarVol) * barMaxH;
                  const uCol = pt.unmatched_side === 'BUY' ? '#ff4d4f' : pt.unmatched_side === 'SELL' ? '#00a86b' : '#ccc';
                  return (
                    <g key={`${pt.time_str}-${i}`}>
                      {pt.spoof_active && (
                        <circle cx={x} cy={yPx(pt.ref_price)} r={2.3} fill="#fa541c" stroke="#fff" strokeWidth="0.8" />
                      )}
                      <rect x={x - bw / 2} y={barBase - mH} width={bw} height={Math.max(1, mH)} fill="#fa8c16" opacity={0.85} />
                      {uH > 0.5 && (
                        <rect x={x - bw / 2} y={barBase - mH - uH} width={bw} height={uH} fill={uCol} opacity={0.78} />
                      )}
                    </g>
                  );
                })}
                <text x={6} y={13} fontSize="8.5" fill="#999">
                  {trace[0]?.time_str.slice(0, 5)}
                </text>
                <text x={svgW - 36} y={13} fontSize="8.5" fill="#999">
                  {trace[trace.length - 1]?.time_str.slice(0, 8)}
                </text>
              </svg>
            )}

            {/* Visual Matched vs Unmatched Equilibrium Bar */}
            <div style={{ height: 10, borderRadius: 4, overflow: 'hidden', display: 'flex', background: '#f0f1f4' }}>
              <div
                style={{ width: `${matchPct}%`, background: '#fa8c16', transition: 'width 0.25s' }}
                title={`虚拟匹配量 ${fmtLots(ca.matched_volume_lots)}手`}
              />
              <div
                style={{ width: `${unmatchPct}%`, background: unmatchColor, transition: 'width 0.25s' }}
                title={`未匹配量 ${fmtLots(ca.unmatched_volume_lots)}手`}
              />
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', color: '#555', fontSize: 11 }}>
              <span>
                <i style={{ display: 'inline-block', width: 7, height: 7, borderRadius: 2, background: '#fa8c16', marginRight: 4 }} />
                虚拟匹配 <b>{fmtLots(ca.matched_volume_lots)}手</b> ({matchPct}%)
              </span>
              <span>
                <i style={{ display: 'inline-block', width: 7, height: 7, borderRadius: 2, background: unmatchColor, marginRight: 4 }} />
                未匹配 <b>{fmtLots(ca.unmatched_volume_lots)}手</b>
                {ca.unmatched_side === 'BUY' ? '(买余)' : ca.unmatched_side === 'SELL' ? '(卖余)' : ''}
              </span>
            </div>
          </div>
        );
      })()}

      {/* Exact 10jqka 五档行情 + 看十档 pill */}
      <div className="ob-subhead">
        <div className="ob-subhead-left">
          <span>{effectiveDepth === 10 ? '十档行情' : '五档行情'}</span>
          {orderbook.mode === 'SIM' ? (
            <button
              className="depth-toggle-pill"
              onClick={() => setDepthLevels(depthLevels === 5 ? 10 : 5)}
            >
              {depthLevels === 5 ? '看十档' : '看五档'}
            </button>
          ) : (
            <span className="depth-toggle-pill">实盘五档</span>
          )}
        </div>
        <span className="mono muted" style={{ fontSize: 11.5 }}>
          委比{' '}
          <b className={orderbook.weibi_pct >= 0 ? 'up' : 'down'}>
            {orderbook.weibi_pct >= 0 ? '+' : ''}
            {orderbook.weibi_pct.toFixed(1)}%
          </b>
        </span>
      </div>

      {orderbook.is_limit_up ? (() => {
        const sealAmt = orderbook.seal_amount_yuan || 0;
        const turnAmt = orderbook.total_turnover || 0;
        const fcapYuan = (orderbook.float_cap_yi || 0) * 1e8;
        const sealTurnPct = turnAmt > 0 ? (sealAmt / turnAmt) * 100 : null;
        const sealFloatPct = fcapYuan > 0 ? (sealAmt / fcapYuan) * 100 : null;
        const sealGrade =
          sealTurnPct === null
            ? ''
            : sealTurnPct >= 100
              ? '铁板强封'
              : sealTurnPct >= 30
                ? '稳健封板'
                : sealTurnPct >= 12
                  ? '温和封板'
                  : '弱封防炸';
        const sealTrace = orderbook.seal_trace || [];
        const sealDeltaPm = orderbook.seal_delta_lots_per_min || 0;
        const maxTraceLots = Math.max(1, ...sealTrace.map((pt) => pt.seal_lots));
        const deltaColor = sealDeltaPm > 15 ? '#cf1322' : sealDeltaPm < -15 ? '#d46b08' : '#666';
        const deltaLabel =
          sealDeltaPm > 15
            ? `↗ 加封 +${fmtLots(Math.round(sealDeltaPm))}手/分`
            : sealDeltaPm < -15
              ? `↘ 撤单 -${fmtLots(Math.round(Math.abs(sealDeltaPm)))}手/分 ⚠防炸`
              : '→ 封单平稳';
        return (
          <div className="seal-banner seal-up mono">
            <div>
              🔒 涨停封死 · 封单 {fmtLots(orderbook.seal_lots || 0)}手 ({fmtMoney(sealAmt)}) · 买入仅能排板
            </div>
            {(sealTurnPct !== null || sealFloatPct !== null) && (
              <div style={{ fontSize: 10.5, marginTop: 2, opacity: 0.95 }}>
                {sealTurnPct !== null ? `封成比 ${sealTurnPct.toFixed(1)}% (${sealGrade})` : ''}
                {sealTurnPct !== null && sealFloatPct !== null ? ' · ' : ''}
                {sealFloatPct !== null ? `封流比 ${sealFloatPct.toFixed(2)}%` : ''}
                {(orderbook.broken_board_count || 0) > 0 ? ` · 炸板${orderbook.broken_board_count}次` : ''}
              </div>
            )}
            {sealTrace.length >= 2 && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 6,
                  marginTop: 4,
                  paddingTop: 3,
                  borderTop: '1px dashed rgba(207, 19, 34, 0.22)',
                }}
              >
                <span style={{ fontSize: 10, color: deltaColor, fontWeight: 700, whiteSpace: 'nowrap' }}>
                  {deltaLabel}
                </span>
                <svg viewBox="0 0 110 22" style={{ width: 110, height: 22, flexShrink: 0, display: 'block' }}>
                  <polyline
                    fill="none"
                    stroke={sealDeltaPm < -15 ? '#d46b08' : '#cf1322'}
                    strokeWidth="1.5"
                    points={sealTrace
                      .map((pt, idx) => {
                        const x = 2 + (idx / Math.max(1, sealTrace.length - 1)) * 106;
                        const y = 20 - (pt.seal_lots / maxTraceLots) * 17;
                        return `${x.toFixed(1)},${y.toFixed(1)}`;
                      })
                      .join(' ')}
                  />
                </svg>
              </div>
            )}
            {orderbook.limit_queue_advice ? (
              <div style={{ fontSize: 10.5, marginTop: 2, opacity: 0.92 }}>
                ⏱ {orderbook.limit_queue_advice.replace(/\s*\(封成比[^)]*\)/g, '')}
              </div>
            ) : null}
          </div>
        );
      })() : (orderbook.broken_board_count || 0) > 0 && (orderbook.seal_trace?.length || 0) >= 2 ? (
        <div
          className="seal-banner seal-vacuum-ask mono"
          style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}
        >
          <span>
            ⚡ 今日第 {orderbook.broken_board_count} 次炸板分歧 · 封单归零争夺回封
          </span>
          <svg viewBox="0 0 84 18" style={{ width: 84, height: 18, flexShrink: 0, display: 'block' }}>
            {(() => {
              const tr = orderbook.seal_trace || [];
              const mx = Math.max(1, ...tr.map((pt) => pt.seal_lots));
              return (
                <polyline
                  fill="none"
                  stroke="#d46b08"
                  strokeWidth="1.4"
                  points={tr
                    .map((pt, idx) => {
                      const x = 2 + (idx / Math.max(1, tr.length - 1)) * 80;
                      const y = 16 - (pt.seal_lots / mx) * 13;
                      return `${x.toFixed(1)},${y.toFixed(1)}`;
                    })
                    .join(' ')}
                />
              );
            })()}
          </svg>
        </div>
      ) : orderbook.ask_exhausted ? (
        <div className="seal-banner seal-vacuum-ask mono">
          🔥 卖盘被买空（流动性真空）· 当前无卖单可吃，买单排队等待高位获利盘
        </div>
      ) : null}

      {/* Alternating Pale-Mint / White Asks */}
      <div className="ladder-container">
        {paddedAsks.map((lvl, idx) => {
          const rank = effectiveDepth - idx;
          if (!lvl) {
            return (
              <div key={`ask-${rank}`} className={`ladder-row ladder-row-ask mono ${isCompact ? 'compact' : ''}`}>
                <span className="ladder-label">卖{CN_NUMS[rank - 1] || rank}</span>
                <span className="muted">--</span>
                <span className="muted" style={{ textAlign: 'right' }}>--</span>
                <span />
              </div>
            );
          }
          const barPct = Math.min(100, (lvl.lots / maxLots) * 100);
          const fl = flashMap[`A:${lvl.price}`];
          return (
            <div
              key={`ask-${rank}-${lvl.price}`}
              className={`ladder-row ladder-row-ask mono ${isCompact ? 'compact' : ''} ${fl ? `ladder-flash-${fl}` : ''}`}
              onClick={() => onPickPrice(lvl.price, 'BUY')}
              title={`点击以卖${rank}价 ¥${lvl.price.toFixed(2)} 买入 | 挂单 ${lvl.lots}手 (${lvl.volume}股)`}
            >
              <div className="ladder-depth-bar ladder-depth-ask" style={{ width: `${barPct}%` }} />
              <span className="ladder-label">卖{CN_NUMS[rank - 1] || rank}</span>
              <span className={`ladder-price ${priceColorClass(lvl.price, orderbook.prev_close)}`}>
                {fmtNum(lvl.price)}
              </span>
              <span className="ladder-vol">{fmtLots(lvl.lots)}</span>
              {lvl.my_volume > 0 ? (() => {
                const isStarBook = orderbook.symbol.startsWith('sh688') || orderbook.symbol.startsWith('sh689');
                const myStr = isStarBook || lvl.my_volume % 100 !== 0 ? `${lvl.my_volume}股` : `${lvl.my_volume / 100}手`;
                const qStr = isStarBook || lvl.my_queue_ahead % 100 !== 0 ? `${lvl.my_queue_ahead}股` : `${lvl.my_queue_ahead / 100}手`;
                return (
                  <span className="ladder-my-tag" title={`我挂单 ${myStr}，同价前方排队 ${qStr}`}>
                    我{isStarBook || lvl.my_volume % 100 !== 0 ? `${lvl.my_volume}股` : lvl.my_volume / 100}·前{Math.floor(lvl.my_queue_ahead / 100)}
                  </span>
                );
              })() : (
                <span />
              )}
            </div>
          );
        })}
      </div>

      {/* Alternating Pale-Pink / White Bids directly beneath Ask 1 (exact 10jqka!) */}
      <div className="ladder-container">
        {paddedBids.map((lvl, idx) => {
          const rank = idx + 1;
          if (!lvl) {
            return (
              <div key={`bid-${rank}`} className={`ladder-row ladder-row-bid mono ${isCompact ? 'compact' : ''}`}>
                <span className="ladder-label">买{CN_NUMS[rank - 1] || rank}</span>
                <span className="muted">--</span>
                <span className="muted" style={{ textAlign: 'right' }}>--</span>
                <span />
              </div>
            );
          }
          const barPct = Math.min(100, (lvl.lots / maxLots) * 100);
          const fl = flashMap[`B:${lvl.price}`];
          return (
            <div
              key={`bid-${rank}-${lvl.price}`}
              className={`ladder-row ladder-row-bid mono ${isCompact ? 'compact' : ''} ${fl ? `ladder-flash-${fl}` : ''}`}
              onClick={() => onPickPrice(lvl.price, 'SELL')}
              title={`点击以买${rank}价 ¥${lvl.price.toFixed(2)} 卖出 | 挂单 ${lvl.lots}手 (${lvl.volume}股)`}
            >
              <div className="ladder-depth-bar ladder-depth-bid" style={{ width: `${barPct}%` }} />
              <span className="ladder-label">买{CN_NUMS[rank - 1] || rank}</span>
              <span className={`ladder-price ${priceColorClass(lvl.price, orderbook.prev_close)}`}>
                {fmtNum(lvl.price)}
              </span>
              <span className="ladder-vol">{fmtLots(lvl.lots)}</span>
              {lvl.my_volume > 0 ? (() => {
                const isStarBook = orderbook.symbol.startsWith('sh688') || orderbook.symbol.startsWith('sh689');
                const myStr = isStarBook || lvl.my_volume % 100 !== 0 ? `${lvl.my_volume}股` : `${lvl.my_volume / 100}手`;
                const qStr = isStarBook || lvl.my_queue_ahead % 100 !== 0 ? `${lvl.my_queue_ahead}股` : `${lvl.my_queue_ahead / 100}手`;
                return (
                  <span className="ladder-my-tag" title={`我挂单 ${myStr}，同价前方排队 ${qStr}`}>
                    我{isStarBook || lvl.my_volume % 100 !== 0 ? `${lvl.my_volume}股` : lvl.my_volume / 100}·前{Math.floor(lvl.my_queue_ahead / 100)}
                  </span>
                );
              })() : (
                <span />
              )}
            </div>
          );
        })}
      </div>

      {orderbook.is_limit_down ? (() => {
        const sealAmt = orderbook.seal_amount_yuan || 0;
        const turnAmt = orderbook.total_turnover || 0;
        const fcapYuan = (orderbook.float_cap_yi || 0) * 1e8;
        const sealTurnPct = turnAmt > 0 ? (sealAmt / turnAmt) * 100 : null;
        const sealFloatPct = fcapYuan > 0 ? (sealAmt / fcapYuan) * 100 : null;
        return (
          <div className="seal-banner seal-down mono">
            <div>
              🔒 跌停封死 · 压单 {fmtLots(orderbook.seal_lots || 0)}手 ({fmtMoney(sealAmt)}) · 卖出仅能排队
            </div>
            {(sealTurnPct !== null || sealFloatPct !== null) && (
              <div style={{ fontSize: 10.5, marginTop: 2, opacity: 0.95 }}>
                {sealTurnPct !== null ? `封成比 ${sealTurnPct.toFixed(1)}%` : ''}
                {sealTurnPct !== null && sealFloatPct !== null ? ' · ' : ''}
                {sealFloatPct !== null ? `封流比 ${sealFloatPct.toFixed(2)}%` : ''}
              </div>
            )}
            {orderbook.limit_queue_advice ? (
              <div style={{ fontSize: 10.5, marginTop: 2, opacity: 0.92 }}>
                ⏱ {orderbook.limit_queue_advice.replace(/\s*\(封成比[^)]*\)/g, '')}
              </div>
            ) : null}
          </div>
        );
      })() : orderbook.bid_exhausted ? (
        <div className="seal-banner seal-vacuum-bid mono">
          💥 买盘被砸空（承接枯竭）· 买方撤单，卖单滞留卖一无人承接
        </div>
      ) : null}

      {/* Live Multi-Agent Adversarial Pulse & Finite Float Supply Bar (SIM mode) */}
      {orderbook.mode === 'SIM' && (
        <div className="game-pulse-box">
          <div className="game-pulse-top mono">
            <span className="regime-pill">{orderbook.market_regime || '多空博弈'}</span>
            <span className="muted" style={{ fontSize: 10.5 }}>
              卖盘余量 <b className={(orderbook.ask_supply_pct ?? 100) <= 25 ? 'up' : ''}>{Math.round(orderbook.ask_supply_pct ?? 100)}%</b>
              {' · '}
              买盘承接 <b className={(orderbook.bid_supply_pct ?? 100) <= 25 ? 'down' : ''}>{Math.round(orderbook.bid_supply_pct ?? 100)}%</b>
            </span>
          </div>
          {orderbook.last_game_event && (
            <div className="game-event-line" title={orderbook.last_game_event}>
              {orderbook.last_game_event}
            </div>
          )}
        </div>
      )}

      {/* Level-2 Bid 1 / Ask 1 Individual Order Queue Breakdown (同花顺千档买卖一队列) */}
      {(ask1Q.length > 0 || bid1Q.length > 0) && (
        <div className="l2-queue-box mono">
          {ask1Q.length > 0 && (
            <div className="l2-queue-row" title="卖一价位按时间优先排队的真实逐笔委托手数">
              <span className="down" style={{ fontWeight: 700, flexShrink: 0 }}>卖一队:</span>
              {ask1Q.slice(0, 8).map((q, idx) => (
                <span
                  key={`aq-${idx}`}
                  className={`l2-q-chip ${q.is_user ? 'mine' : q.lots >= 50 ? 'big' : ''}`}
                >
                  {q.is_user ? `★我${q.lots}` : q.lots}
                </span>
              ))}
              {ask1Q.length > 8 && (
                <span className="l2-q-chip" style={{ color: '#888' }}>+{ask1Q.length - 8}笔</span>
              )}
            </div>
          )}
          {bid1Q.length > 0 && (
            <div className="l2-queue-row" title="买一价位按时间优先排队的真实逐笔委托手数">
              <span className="up" style={{ fontWeight: 700, flexShrink: 0 }}>买一队:</span>
              {bid1Q.slice(0, 8).map((q, idx) => (
                <span
                  key={`bq-${idx}`}
                  className={`l2-q-chip ${q.is_user ? 'mine' : q.lots >= 50 ? 'big' : ''}`}
                >
                  {q.is_user ? `★我${q.lots}` : q.lots}
                </span>
              ))}
              {bid1Q.length > 8 && (
                <span className="l2-q-chip" style={{ color: '#888' }}>+{bid1Q.length - 8}笔</span>
              )}
            </div>
          )}
        </div>
      )}

      {/* Live L2 Microstructure Telemetry Strip (Spread / Top5 Depth / L1 Share + 1-Click Fidelity Lab Jump) */}
      {(() => {
        const a5 = orderbook.asks.slice(0, 5);
        const b5 = orderbook.bids.slice(0, 5);
        const ask1P = a5[0]?.price || 0;
        const bid1P = b5[0]?.price || 0;
        const midP = ask1P > 0 && bid1P > 0 ? (ask1P + bid1P) / 2 : 0;
        const sprBps = midP > 0 && ask1P > bid1P ? ((ask1P - bid1P) / midP) * 10000 : 0;
        const ask5Rmb = a5.reduce((s, l) => s + l.price * l.volume, 0);
        const bid5Rmb = b5.reduce((s, l) => s + l.price * l.volume, 0);
        const avgTop5Rmb = (ask5Rmb + bid5Rmb) / 2;
        const l1Rmb = ((a5[0] ? a5[0].price * a5[0].volume : 0) + (b5[0] ? b5[0].price * b5[0].volume : 0)) / 2;
        const l1Share = avgTop5Rmb > 0 ? (l1Rmb / avgTop5Rmb) * 100 : 0;
        if (avgTop5Rmb <= 0) return null;
        return (
          <div
            className="mono"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '3px 10px',
              background: '#f8fafc',
              borderTop: '1px solid #f0f2f5',
              fontSize: 10.5,
              color: '#555',
              gap: 4,
            }}
            title="实时 Level-2 盘口微结构遥测：买卖价差(bp)、单侧五档平均挂单厚度、买一/卖一档占比"
          >
            <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              价差 <b>{sprBps.toFixed(1)}bp</b> · 五档 <b>{fmtMoney(avgTop5Rmb)}</b> · L1 <b>{l1Share.toFixed(0)}%</b>
            </span>
            {onOpenProLab && (
              <button
                style={{
                  border: 'none',
                  background: 'transparent',
                  color: '#2563eb',
                  cursor: 'pointer',
                  fontSize: 10.5,
                  fontWeight: 600,
                  padding: 0,
                  whiteSpace: 'nowrap',
                  flexShrink: 0,
                }}
                onClick={() => onOpenProLab('realism')}
                title="一键打开实盘级拟真全景评分台（对比实盘五档深度/价差/OFI/逐笔）"
              >
                L2拟合→
              </button>
            )}
          </div>
        );
      })()}

      {/* Exact 10jqka summary footer line under 买五 */}
      <div className="ladder-footer-row mono">
        <span>
          卖盘 <b className="down">{fmtLots(Math.floor(orderbook.total_ask_volume / 100))}手</b> · 买盘{' '}
          <b className="up">{fmtLots(Math.floor(orderbook.total_bid_volume / 100))}手</b>
        </span>
        <button
          style={{ border: 'none', background: 'transparent', color: '#3366ff', cursor: 'pointer', fontSize: 12 }}
          onClick={() => onSwitchDrawerTab?.('zijin')}
        >
          点击查看资金
        </button>
      </div>

      {/* Real Interactive Tape Filter (No Decorative Fake Badge!) */}
      <div className="tape-head">
        <span className="tape-title">短线精灵 · 逐笔成交</span>
        <button
          className="level2-badge"
          style={{
            border: 'none',
            cursor: 'pointer',
            background: bigOnly ? '#ff2436' : undefined,
            color: bigOnly ? '#ffffff' : undefined,
          }}
          onClick={() => setBigOnly((v) => !v)}
          title="点击切换仅看大单/我方成交 vs 全部逐笔"
        >
          {bigOnly ? '✓ 仅看大单/我单' : '筛选大单'}
        </button>
      </div>
      <div className="tape-container mono">
        {(() => {
          const shownTicks = bigOnly ? ticks.filter((t) => t.is_big || t.involves_user || !!t.event_tag) : ticks;
          if (shownTicks.length === 0) {
            return (
              <div style={{ padding: 14, color: '#999', textAlign: 'center' }}>
                {bigOnly ? '暂无大单/异动成交（点击右上角恢复全部逐笔）' : '等待逐笔成交流...'}
              </div>
            );
          }
          return shownTicks.map((t) => {
            const label = t.involves_user
              ? t.user_side === 'BUY'
                ? `★我买成${t.user_lots || t.lots}手`
                : `★我卖成${t.user_lots || t.lots}手`
              : t.event_tag
                ? t.event_tag
                : t.is_big
                  ? t.side === 'B'
                    ? '特大主动买'
                    : '特大主动卖'
                  : t.side === 'B'
                    ? '主动买单'
                    : '主动卖单';
            const labelCls = t.involves_user
              ? t.user_side === 'BUY'
                ? 'up'
                : 'down'
              : t.event_tag?.startsWith('🤖')
                ? 'blue'
                : t.side === 'B'
                  ? 'up'
                  : 'down';
            return (
              <div
                key={`${t.seq}-${t.timestamp}`}
                className={`tape-row ${t.involves_user ? 'tape-user' : ''} ${t.is_big ? 'tape-big' : ''}`}
              >
                <span style={{ color: '#444444' }}>{t.time_str}</span>
                <span className={priceColorClass(t.price, orderbook.prev_close)} style={{ fontWeight: 600 }}>
                  {fmtNum(t.price)}
                </span>
                <span className={labelCls} style={{ fontWeight: t.involves_user ? 700 : undefined }}>{label}</span>
                <span
                  style={{
                    textAlign: 'right',
                    fontWeight: 600,
                    color: t.side === 'B' ? '#ff2436' : '#009c67',
                  }}
                >
                  {fmtLots(t.lots)}手
                </span>
              </div>
            );
          });
        })()}
      </div>
    </aside>
  );
};
