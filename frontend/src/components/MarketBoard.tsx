import React, { useEffect, useMemo, useState } from 'react';
import { ArrowUpDown, Flame, Plus, Radar, RefreshCw, Search, SlidersHorizontal, TrendingUp, Zap } from 'lucide-react';
import { api, fmtLots, fmtMoney, fmtNum, priceColorClass } from '../api';
import type {
  HotRankResponse,
  HydrateHotStocksResponse,
  MarketKlineAuditResponse,
  MarketMainlineResponse,
  ScreenerResponse,
  SearchResult,
  SectorContagionResponse,
  SectorFlowsResponse,
  SimMarketBreadthResponse,
  WatchlistItem,
} from '../types';

export type MarketTab = 'watchlist' | 'kline_radar' | 'screener' | 'hotrank' | 'sectorflows' | 'contagion';

interface Props {
  watchlist: WatchlistItem[];
  initialTab?: MarketTab;
  onNavigateView: (view: 'home' | 'market' | 'trade') => void;
  onOpenStock: (symbol: string) => void;
  onNotify?: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
}

type ScreenerPreset = 'ALL' | 'GAINERS' | 'STRONG_BID' | 'THIN_ASK' | 'LIMITS' | 'MAINFORCE_BULL';
type RadarFilter = 'ALL' | 'GOLDEN_PIT' | 'BREAKOUT_MARKUP' | 'ACCUM' | 'BOLL_SQUEEZE' | 'MACD_BULL' | 'HIGH_RISK';

const CAP_TIER_CN: Record<string, string> = {
  MICRO: '微盘',
  SMALL: '小盘',
  MID: '中盘',
  MEGA: '大盘',
};

const BOARD_CN: Record<string, string> = {
  MAIN: '主板',
  CHINEXT: '创业板',
  STAR: '科创板',
  BSE: '北交所',
  ST: 'ST',
};

function heatmapTileBg(avgPct: number): { bg: string; border: string; text: string } {
  if (avgPct >= 2.0) return { bg: '#d91c2b', border: '#b81421', text: '#ffffff' };
  if (avgPct >= 0.6) return { bg: '#ff4d4f', border: '#e6393b', text: '#ffffff' };
  if (avgPct > 0.02) return { bg: '#fff1f0', border: '#ffccc7', text: '#cf1322' };
  if (avgPct <= -2.0) return { bg: '#007a50', border: '#00613f', text: '#ffffff' };
  if (avgPct <= -0.6) return { bg: '#00a870', border: '#008c5c', text: '#ffffff' };
  if (avgPct < -0.02) return { bg: '#edfbf5', border: '#b7ebcf', text: '#007a50' };
  return { bg: '#f5f6f8', border: '#e5e7eb', text: '#444444' };
}

export const MarketBoard: React.FC<Props> = ({ watchlist, initialTab, onNavigateView, onOpenStock, onNotify }) => {
  const [marketTab, setMarketTab] = useState<MarketTab>(initialTab || 'watchlist');

  useEffect(() => {
    if (initialTab) setMarketTab(initialTab);
  }, [initialTab]);
  const [boardFilter, setBoardFilter] = useState<'ALL' | 'MAIN' | 'CHINEXT' | 'STAR' | 'ST'>('ALL');
  const [sectorFilter, setSectorFilter] = useState<string>('ALL');
  const [preset, setPreset] = useState<ScreenerPreset>('ALL');
  const [kw, setKw] = useState('');
  const [remoteHits, setRemoteHits] = useState<SearchResult[]>([]);
  const [sortKey, setSortKey] = useState<'change_pct' | 'last_price' | 'best_ask_lots' | 'weibi_pct' | 'total_turnover'>('change_pct');
  const [sortDesc, setSortDesc] = useState(true);

  // Real-time market intelligence panels
  const [hotRank, setHotRank] = useState<HotRankResponse | null>(null);
  const [hotLoading, setHotLoading] = useState(false);
  const [hydrating, setHydrating] = useState(false);
  const [hydrateTiers, setHydrateTiers] = useState<string[]>(['MICRO', 'SMALL', 'MID']);
  const [hydrateLimit, setHydrateLimit] = useState(5);
  const [hydrateReceipt, setHydrateReceipt] = useState<HydrateHotStocksResponse | null>(null);

  const [sectorFlows, setSectorFlows] = useState<SectorFlowsResponse | null>(null);
  const [flowBoardType, setFlowBoardType] = useState<'INDUSTRY' | 'CONCEPT'>('INDUSTRY');
  const [flowLoading, setFlowLoading] = useState(false);

  const [contagion, setContagion] = useState<SectorContagionResponse | null>(null);
  const [contagionLoading, setContagionLoading] = useState(false);

  // Real-time Main-Force K-Line Pattern & Institutional Signal Scanner
  const [klineAudit, setKlineAudit] = useState<MarketKlineAuditResponse | null>(null);
  const [mainline, setMainline] = useState<MarketMainlineResponse | null>(null);
  const [radarLoading, setRadarLoading] = useState(false);
  const [radarSimBusy, setRadarSimBusy] = useState(false);
  const [radarFilter, setRadarFilter] = useState<RadarFilter>('ALL');
  const [radarSort, setRadarSort] = useState<'craft_desc' | 'pnl_desc' | 'pnl_asc' | 'boll_asc'>('craft_desc');

  // Real-time Simulation Market Sentiment, 7-bin Histogram & Advance-Decline Line (ADL)
  const [simBreadth, setSimBreadth] = useState<SimMarketBreadthResponse | null>(null);
  const [poolRealism, setPoolRealism] = useState<{ score: number; grade: string } | null>(null);
  const [poolHealBusy, setPoolHealBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    const loadSimBreadth = () => {
      api
        .getSimMarketBreadth()
        .then((res) => {
          if (alive) setSimBreadth(res);
        })
        .catch(() => {});
    };
    const loadPoolRealism = () => {
      api
        .getRealismScorecard(false)
        .then((sc) => {
          if (alive) setPoolRealism({ score: sc.overall_score, grade: sc.grade });
        })
        .catch(() => {});
    };
    loadSimBreadth();
    loadPoolRealism();
    const timer = setInterval(loadSimBreadth, 5000);
    const rTimer = setInterval(loadPoolRealism, 20000);
    return () => {
      alive = false;
      clearInterval(timer);
      clearInterval(rTimer);
    };
  }, []);

  // Institutional Multi-Factor Server Screener (POST /api/v1/market/screener)
  const [scrRes, setScrRes] = useState<ScreenerResponse | null>(null);
  const [scrLoading, setScrLoading] = useState(false);
  const [scrMinChg, setScrMinChg] = useState('');
  const [scrMaxChg, setScrMaxChg] = useState('');
  const [scrMinObi, setScrMinObi] = useState('');
  const [scrMaxSpr, setScrMaxSpr] = useState('');
  const [scrOnlyLu, setScrOnlyLu] = useState(false);
  const [scrTiers, setScrTiers] = useState<string[]>([]);
  const [scrSort, setScrSort] = useState<
    'change_pct' | 'obi_l5' | 'vpin_score' | 'band_1pct_rmb' | 'turnover_amount' | 'turnover_rate' | 'volume_ratio' | 'market_cap_yi' | 'pe_ttm'
  >('obi_l5');

  const runServerScreener = async (
    sortOverride?: typeof scrSort,
    overrides?: { minChg?: string; maxChg?: string; minObi?: string; maxSpr?: string; onlyLu?: boolean; tiers?: string[] },
  ) => {
    setScrLoading(true);
    try {
      const payload: Parameters<typeof api.runMarketScreener>[0] = {
        sort_by: sortOverride ?? scrSort,
        descending: true,
        limit: 50,
      };
      const effChg = overrides?.minChg !== undefined ? overrides.minChg : scrMinChg;
      const effMaxChg = overrides?.maxChg !== undefined ? overrides.maxChg : scrMaxChg;
      const effObi = overrides?.minObi !== undefined ? overrides.minObi : scrMinObi;
      const effSpr = overrides?.maxSpr !== undefined ? overrides.maxSpr : scrMaxSpr;
      const effOnlyLu = overrides?.onlyLu !== undefined ? overrides.onlyLu : scrOnlyLu;
      const effTiers = overrides?.tiers !== undefined ? overrides.tiers : scrTiers;
      if (effChg.trim() !== '') payload.min_change_pct = parseFloat(effChg);
      if (effMaxChg.trim() !== '') payload.max_change_pct = parseFloat(effMaxChg);
      if (effObi.trim() !== '') payload.min_obi_l5 = parseFloat(effObi);
      if (effSpr.trim() !== '') payload.max_spread_bps = parseFloat(effSpr);
      if (effOnlyLu) payload.only_limit_up = true;
      if (effTiers.length > 0) payload.cap_tiers = effTiers;
      const res = await api.runMarketScreener(payload);
      setScrRes(res);
    } catch (e: any) {
      onNotify?.(`多因子选股器执行失败：${e?.message || e}`, 'err');
    } finally {
      setScrLoading(false);
    }
  };

  const loadHotRank = async () => {
    setHotLoading(true);
    try {
      const res = await api.getHotRank(50);
      setHotRank(res);
    } catch (e: any) {
      onNotify?.(`人气热榜加载失败：${e?.message || e}`, 'err');
    } finally {
      setHotLoading(false);
    }
  };

  const loadSectorFlows = async (bt: 'INDUSTRY' | 'CONCEPT' = flowBoardType) => {
    setFlowLoading(true);
    try {
      const res = await api.getSectorFlows(bt, 15);
      setSectorFlows(res);
    } catch (e: any) {
      onNotify?.(`板块资金流加载失败：${e?.message || e}`, 'err');
    } finally {
      setFlowLoading(false);
    }
  };

  const loadContagion = async () => {
    setContagionLoading(true);
    try {
      const res = await api.getSectorContagion();
      setContagion(res);
    } catch (e: any) {
      onNotify?.(`龙头传导雷达加载失败：${e?.message || e}`, 'err');
    } finally {
      setContagionLoading(false);
    }
  };

  const loadKlineRadar = async () => {
    setRadarLoading(true);
    try {
      const [aud, ml] = await Promise.all([api.getMarketKlineAudit(), api.getMainlineRotation()]);
      setKlineAudit(aud);
      setMainline(ml);
    } catch (e: any) {
      onNotify?.(`主力形态选股雷达加载失败：${e?.message || e}`, 'err');
    } finally {
      setRadarLoading(false);
    }
  };

  useEffect(() => {
    if (marketTab === 'kline_radar') loadKlineRadar();
    if (marketTab === 'screener' && !scrRes) runServerScreener();
    if (marketTab === 'hotrank' && !hotRank) loadHotRank();
    if (marketTab === 'sectorflows' && !sectorFlows) loadSectorFlows(flowBoardType);
    if (marketTab === 'contagion') loadContagion();
  }, [marketTab]);

  useEffect(() => {
    const q = kw.trim();
    if (!q) {
      setRemoteHits([]);
      return;
    }
    const t = setTimeout(() => {
      api
        .searchStocks(q)
        .then((res) => setRemoteHits(res.results || []))
        .catch(() => setRemoteHits([]));
    }, 200);
    return () => clearTimeout(t);
  }, [kw]);

  const toggleSort = (k: typeof sortKey) => {
    if (sortKey === k) setSortDesc((v) => !v);
    else {
      setSortKey(k);
      setSortDesc(true);
    }
  };

  // Compute live Sector Heatmap buckets
  const sectors = useMemo(() => {
    const map = new Map<string, WatchlistItem[]>();
    for (const w of watchlist) {
      const sec = w.sector || '综合';
      const arr = map.get(sec) || [];
      arr.push(w);
      map.set(sec, arr);
    }
    return Array.from(map.entries())
      .map(([name, items]) => {
        const avgPct = items.reduce((s, x) => s + x.change_pct, 0) / Math.max(1, items.length);
        const totalTurn = items.reduce((s, x) => s + x.total_turnover, 0);
        const leader = items.slice().sort((a, b) => b.change_pct - a.change_pct)[0];
        return { name, count: items.length, avgPct, totalTurn, leader };
      })
      .sort((a, b) => b.avgPct - a.avgPct);
  }, [watchlist]);

  const rows = useMemo(() => {
    const q = kw.trim().toLowerCase();
    return watchlist
      .filter((w) => {
        if (boardFilter === 'ALL') return true;
        if (boardFilter === 'ST') {
          return w.board === 'ST' || w.name.toUpperCase().includes('ST') || w.limit_pct <= 0.06;
        }
        return w.board === boardFilter;
      })
      .filter((w) => sectorFilter === 'ALL' || (w.sector || '综合') === sectorFilter)
      .filter((w) => {
        if (preset === 'GAINERS') return w.change_pct > 0;
        if (preset === 'STRONG_BID') return w.weibi_pct >= 15;
        if (preset === 'THIN_ASK') return w.best_ask_lots <= 50;
        if (preset === 'LIMITS') return w.is_limit_up || w.is_limit_down || Math.abs(w.change_pct) >= w.limit_pct * 80;
        if (preset === 'MAINFORCE_BULL') {
          return ['GOLDEN_PIT_SHAKEOUT', 'BREAKOUT_RETEST', 'TREND_MARKUP'].includes(w.campaign_stage || '');
        }
        return true;
      })
      .filter((w) => {
        if (!q) return true;
        return (
          w.code.includes(q) ||
          w.symbol.toLowerCase().includes(q) ||
          w.name.toLowerCase().includes(q) ||
          (w.sector || '').toLowerCase().includes(q)
        );
      })
      .slice()
      .sort((a, b) => {
        const diff = a[sortKey] - b[sortKey];
        return sortDesc ? -diff : diff;
      });
  }, [watchlist, boardFilter, sectorFilter, preset, kw, sortKey, sortDesc]);

  const toggleTier = (tier: string) => {
    setHydrateTiers((prev) => (prev.includes(tier) ? prev.filter((x) => x !== tier) : [...prev, tier]));
  };

  const handleHydrateHot = async () => {
    setHydrating(true);
    try {
      const res = await api.hydrateHotStocks({
        limit: hydrateLimit,
        cap_tiers: hydrateTiers.length > 0 ? hydrateTiers : ['MICRO', 'SMALL', 'MID'],
        add_to_watchlist: true,
      });
      setHydrateReceipt(res);
      onNotify?.(res.summary || `已从同花顺人气热榜装载 ${res.hydrated_count} 只活跃股进入自选仿真池`, 'ok');
    } catch (e: any) {
      onNotify?.(`热榜装载失败：${e?.message || e}`, 'err');
    } finally {
      setHydrating(false);
    }
  };

  return (
    <div className="portal-page">
      <div className="portal-grid wide-board">
        <nav className="portal-left-rail">
          <button className="portal-rail-link" onClick={() => onNavigateView('home')}>
            首页
          </button>
          <button className="portal-rail-link active" onClick={() => onNavigateView('market')}>
            行情
          </button>
          <button className="portal-rail-link" onClick={() => onNavigateView('trade')}>
            交易
          </button>
        </nav>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
          {/* Top Intelligence Mode Switcher */}
          <section className="jqka-card" style={{ padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {(
              [
                ['watchlist', `📊 自选行情 & 热力图 (${watchlist.length})`],
                ['kline_radar', '🔍 主力K线形态雷达'],
                ['screener', '🎯 机构多因子选股器'],
                ['hotrank', '🔥 同花顺人气热榜 & 一键入池'],
                ['sectorflows', '💰 全市场板块资金流向'],
                ['contagion', '⚡ 板块龙头传导雷达'],
              ] as Array<[MarketTab, string]>
            ).map(([k, lbl]) => (
              <button
                key={k}
                className={`concept-tab ${marketTab === k ? 'active' : ''}`}
                style={{ fontWeight: marketTab === k ? 700 : 500, fontSize: 13 }}
                onClick={() => setMarketTab(k)}
              >
                {lbl}
              </button>
            ))}
            <span className="muted" style={{ marginLeft: 'auto', fontSize: 11.5 }}>
              直连新浪/同花顺实时全市场行情与仿真传导内核 · 点击任意标的直达仿真五档盘口
            </span>
          </section>

          {/* TAB 1: WATCHLIST HEATMAP + SCREENER */}
          {marketTab === 'watchlist' && (
            <>
              {/* Card 0: Live Simulation Market Sentiment Thermometer, 7-Bin Return Histogram & ADL Sparkline */}
              {simBreadth && (() => {
                const sb = simBreadth;
                const totCnt = Math.max(1, sb.total_count);
                const upPct = (sb.up_count / totCnt) * 100;
                const flPct = (sb.flat_count / totCnt) * 100;
                const dnPct = Math.max(0, 100 - upPct - flPct);
                const maxB = Math.max(1, ...sb.buckets.map((b) => b.count));
                const sentCol = sb.sentiment_score >= 62 ? '#ff2436' : sb.sentiment_score <= 38 ? '#009c67' : '#d97706';
                const pts = sb.adl_history || [];
                const adlVals = pts.map((p) => p.adl);
                const adlMax = Math.max(2, ...adlVals, 0);
                const adlMin = Math.min(-2, ...adlVals, 0);
                const adlSpan = Math.max(1, adlMax - adlMin);
                const W = 190;
                const H = 64;
                const zeroY = 8 + ((adlMax - 0) / adlSpan) * (H - 16);
                const poly = pts
                  .map((p, i) => {
                    const x = pts.length <= 1 ? W / 2 : 8 + (i / (pts.length - 1)) * (W - 16);
                    const y = 8 + ((adlMax - p.adl) / adlSpan) * (H - 16);
                    return `${x.toFixed(1)},${y.toFixed(1)}`;
                  })
                  .join(' ');
                return (
                  <section className="jqka-card" style={{ padding: '12px 16px', marginBottom: 10 }}>
                    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(250px, 1.25fr) minmax(240px, 1.15fr) minmax(195px, 0.85fr)', gap: 14, alignItems: 'center' }}>
                      {/* Left: Sentiment Thermometer & Breadth Strip */}
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <b style={{ fontSize: 13.5, color: '#1f1f1f' }}>🌡️ 全市场情绪温度计 (D{sb.trading_day})</b>
                          <span
                            className="mono"
                            style={{
                              fontSize: 12,
                              fontWeight: 800,
                              color: '#fff',
                              background: sentCol,
                              padding: '1px 7px',
                              borderRadius: 10,
                            }}
                          >
                            {sb.sentiment_score.toFixed(0)}分 · {sb.sentiment_label}
                          </span>
                        </div>
                        <div style={{ display: 'flex', height: 8, borderRadius: 4, overflow: 'hidden', background: '#f0f0f0' }}>
                          <div style={{ width: `${upPct}%`, background: '#ff2436' }} title={`上涨 ${sb.up_count} 家`} />
                          <div style={{ width: `${flPct}%`, background: '#b8bcc4' }} title={`平盘 ${sb.flat_count} 家`} />
                          <div style={{ width: `${dnPct}%`, background: '#009c67' }} title={`下跌 ${sb.down_count} 家`} />
                        </div>
                        <div className="mono" style={{ display: 'flex', gap: 10, fontSize: 11.5, flexWrap: 'wrap' }}>
                          <span className="up">涨 <b>{sb.up_count}</b></span>
                          <span className="muted">平 {sb.flat_count}</span>
                          <span className="down">跌 <b>{sb.down_count}</b></span>
                          <span className="up">涨停 {sb.limit_up_count}</span>
                          <span className="down">跌停 {sb.limit_down_count}</span>
                          <span className="muted">中位数 <b className={sb.median_change_pct >= 0 ? 'up' : 'down'}>{sb.median_change_pct >= 0 ? '+' : ''}{sb.median_change_pct.toFixed(2)}%</b></span>
                        </div>
                        <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', fontSize: 11.5 }}>
                          {sb.active_mainline_sector && (
                            <button
                              className="ctrl-btn"
                              style={{ height: 22, padding: '0 8px', fontSize: 11, background: '#fff1f0', borderColor: '#ffccc7', color: '#cf1322' }}
                              onClick={() => setSectorFilter(sectorFilter === sb.active_mainline_sector ? 'ALL' : sb.active_mainline_sector)}
                              title="点击按当前市场主线板块筛选成分股"
                            >
                              主线「{sb.active_mainline_sector}」· {sb.mainline_leader_name || '--'}
                            </button>
                          )}
                          <span className="muted mono">
                            成交 {sb.total_turnover_yi.toFixed(1)}亿 · 炸板率 {sb.broken_board_rate_pct.toFixed(0)}%
                          </span>
                          {poolRealism && (
                            <button
                              className="ctrl-btn"
                              disabled={poolHealBusy}
                              style={{
                                height: 22,
                                padding: '0 7px',
                                fontSize: 10.5,
                                fontWeight: 700,
                                background: poolRealism.score >= 85 ? '#f6ffed' : '#e6f4ff',
                                borderColor: poolRealism.score >= 85 ? '#b7eb8f' : '#91caff',
                                color: poolRealism.score >= 85 ? '#389e0d' : '#0958d9',
                              }}
                              title="点击一键用最新实盘盘口与逐笔数据校准全池拟真引擎"
                              onClick={async () => {
                                setPoolHealBusy(true);
                                try {
                                  await api.healSimRealism();
                                  const sc = await api.getRealismScorecard(false);
                                  setPoolRealism({ score: sc.overall_score, grade: sc.grade });
                                  onNotify?.(`全池实盘一键校准完成：6支柱综合 ${sc.overall_score.toFixed(1)}/100 (${sc.grade})`, 'ok');
                                } catch (e: any) {
                                  onNotify?.(`全池校准失败：${e?.message || e}`, 'err');
                                } finally {
                                  setPoolHealBusy(false);
                                }
                              }}
                            >
                              {poolHealBusy ? '校准中...' : `🎯 实盘拟真 ${poolRealism.score.toFixed(1)}(${poolRealism.grade}) ⚡校准`}
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Middle: 7-Bin Return Distribution Histogram */}
                      <div>
                        <div style={{ fontSize: 11.5, color: '#666', marginBottom: 4, display: 'flex', justifyContent: 'space-between' }}>
                          <span>📊 涨跌幅分布直方图（共 {sb.total_count} 只）</span>
                          <span className="mono">{sb.mainline_phase_cn}</span>
                        </div>
                        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${Math.max(1, sb.buckets.length)}, 1fr)`, gap: 4, alignItems: 'end', height: 64 }}>
                          {sb.buckets.map((b) => {
                            const hPct = Math.max(8, Math.round((b.count / maxB) * 100));
                            const barCol = b.tone === 'up' ? '#ff4d4f' : b.tone === 'down' ? '#00a870' : '#9ca3af';
                            return (
                              <div key={b.label} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', height: '100%', justifyContent: 'flex-end', gap: 2 }}>
                                <span className="mono" style={{ fontSize: 10, fontWeight: 700, color: barCol }}>{b.count}</span>
                                <div style={{ width: '78%', height: `${Math.round(hPct * 0.56)}%`, minHeight: b.count > 0 ? 4 : 2, background: barCol, borderRadius: '3px 3px 0 0', opacity: b.count > 0 ? 0.92 : 0.2 }} />
                                <span style={{ fontSize: 9.5, color: '#666', whiteSpace: 'nowrap' }}>{b.label}</span>
                              </div>
                            );
                          })}
                        </div>
                      </div>

                      {/* Right: Cumulative Advance-Decline Line (腾落指数 ADL) */}
                      <div style={{ borderLeft: '1px solid #f0f0f0', paddingLeft: 12 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 2 }}>
                          <span style={{ fontSize: 11.5, color: '#666' }}>📈 腾落指数 (ADL)</span>
                          <b className={`mono ${sb.adl_current >= 0 ? 'up' : 'down'}`} style={{ fontSize: 12.5 }}>
                            {sb.adl_current >= 0 ? '+' : ''}{sb.adl_current}
                          </b>
                        </div>
                        <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', background: '#fafafa', borderRadius: 6, border: '1px solid #f0f0f0' }}>
                          <line x1={6} y1={zeroY} x2={W - 6} y2={zeroY} stroke="#d4d8df" strokeDasharray="3,3" strokeWidth={1} />
                          {pts.length >= 2 ? (
                            <polyline fill="none" stroke={sb.adl_current >= 0 ? '#ff2436' : '#009c67'} strokeWidth={2} points={poly} />
                          ) : (
                            <circle cx={W / 2} cy={zeroY} r={3.5} fill={sb.adl_current >= 0 ? '#ff2436' : '#009c67'} />
                          )}
                          {pts.map((p, i) => {
                            const x = pts.length <= 1 ? W / 2 : 8 + (i / (pts.length - 1)) * (W - 16);
                            const y = 8 + ((adlMax - p.adl) / adlSpan) * (H - 16);
                            return (
                              <circle key={`${p.day}-${i}`} cx={x} cy={y} r={i === pts.length - 1 ? 3 : 2} fill={p.adl >= 0 ? '#ff2436' : '#009c67'}>
                                <title>{`${p.label}: ADL=${p.adl >= 0 ? '+' : ''}${p.adl} (涨${p.up_count}/跌${p.down_count})`}</title>
                              </circle>
                            );
                          })}
                        </svg>
                        <div className="muted mono" style={{ fontSize: 10, marginTop: 2, display: 'flex', justifyContent: 'space-between' }}>
                          <span>对冲：{sb.defensive_counter_sector || '--'}</span>
                          <span>{pts.length} 交易日</span>
                        </div>
                      </div>
                    </div>
                  </section>
                );
              })()}

              {/* Card 1: Live Sector Heatmap (板块热力图) */}
              <section className="jqka-card" style={{ padding: '14px 16px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Flame size={16} color="#ff2436" />
                    <b style={{ fontSize: 15, color: '#1f1f1f' }}>A股实时板块热力图</b>
                    <span className="muted" style={{ fontSize: 11.5 }}>
                      点击板块色块可快速过滤成分股 · 板块龙头脉冲实时传导
                    </span>
                  </div>
                  {sectorFilter !== 'ALL' && (
                    <button className="ctrl-btn" onClick={() => setSectorFilter('ALL')}>
                      清除板块筛选 ({sectorFilter})
                    </button>
                  )}
                </div>

                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: `repeat(${Math.min(5, Math.max(3, sectors.length))}, minmax(0, 1fr))`,
                    gap: 10,
                  }}
                >
                  {sectors.map((sec) => {
                    const st = heatmapTileBg(sec.avgPct);
                    const selected = sectorFilter === sec.name;
                    return (
                      <button
                        key={sec.name}
                        onClick={() => setSectorFilter(selected ? 'ALL' : sec.name)}
                        style={{
                          textAlign: 'left',
                          padding: '10px 12px',
                          borderRadius: 8,
                          background: st.bg,
                          border: selected ? '2px solid #1677ff' : `1px solid ${st.border}`,
                          color: st.text,
                          cursor: 'pointer',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: 4,
                          boxShadow: selected ? '0 0 0 2px rgba(22,119,255,0.18)' : undefined,
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <b style={{ fontSize: 13.5 }}>{sec.name}</b>
                          <span className="mono" style={{ fontSize: 11, opacity: 0.85 }}>{sec.count}只</span>
                        </div>
                        <div className="mono" style={{ fontSize: 17, fontWeight: 800 }}>
                          {sec.avgPct >= 0 ? '+' : ''}
                          {sec.avgPct.toFixed(2)}%
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, opacity: 0.9 }} className="mono">
                          <span>领涨 {sec.leader?.name}</span>
                          <span>
                            {sec.leader ? `${sec.leader.change_pct >= 0 ? '+' : ''}${sec.leader.change_pct.toFixed(2)}%` : '--'}
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>

              {/* Card 2: Multi-Factor Screener & Full Market Quote Table */}
              <section className="jqka-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
                  <div className="concept-tabs" style={{ marginBottom: 0, borderBottom: 'none', paddingBottom: 0 }}>
                    {(
                      [
                        ['ALL', `自选监控池 (${watchlist.length})`],
                        ['MAIN', '沪深主板 ±10%'],
                        ['CHINEXT', '创业板 ±20%'],
                        ['STAR', '科创板 ±20%'],
                        ['ST', 'ST/风险警示'],
                      ] as const
                    ).map(([k, label]) => (
                      <button
                        key={k}
                        className={`concept-tab ${boardFilter === k ? 'active' : ''}`}
                        onClick={() => setBoardFilter(k)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                      <Search size={13} color="#888" style={{ position: 'absolute', left: 9, pointerEvents: 'none' }} />
                      <input
                        className="ticket-input"
                        style={{ width: 220, height: 28, paddingLeft: 28, fontSize: 12 }}
                        placeholder="筛选监控池，或搜全A股代码/名称直达..."
                        value={kw}
                        onChange={(e) => setKw(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && kw.trim()) {
                            if (rows.length > 0) onOpenStock(rows[0].symbol);
                            else if (remoteHits.length > 0) onOpenStock(remoteHits[0].symbol);
                            else if (/^\d{6}$/.test(kw.trim())) onOpenStock(kw.trim());
                          }
                        }}
                      />
                    </div>
                    <button
                      className="ctrl-btn"
                      style={{ height: 28, padding: '0 8px', fontSize: 11, whiteSpace: 'nowrap' }}
                      title="导出当前筛选监控池的实时行情快照为 CSV 文件"
                      onClick={() => {
                        const header = '代码,名称,板块,行业,现价,涨跌幅%,委比%,成交额(万),卖一(手),买一(手)';
                        const lines = rows.map(
                          (r) =>
                            `${r.symbol},${r.name},${r.board},${r.sector || ''},${r.last_price.toFixed(2)},${r.change_pct.toFixed(2)},${r.weibi_pct.toFixed(1)},${(r.total_turnover / 10000).toFixed(1)},${r.best_ask_lots},${r.best_bid_lots}`,
                        );
                        const blob = new Blob(['\ufeff' + [header, ...lines].join('\n')], { type: 'text/csv;charset=utf-8;' });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = `ths_market_board_${new Date().toISOString().slice(0, 10)}.csv`;
                        a.click();
                        URL.revokeObjectURL(url);
                        onNotify?.(`已导出 ${rows.length} 只标的行情 CSV 快照`, 'ok');
                      }}
                    >
                      💾 导出CSV
                    </button>
                  </div>
                </div>

                {/* Live Full-Market A-Share Search Matches when typing a non-watchlist stock */}
                {kw.trim() && remoteHits.filter((h) => !watchlist.some((w) => w.symbol === h.symbol)).length > 0 && (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      flexWrap: 'wrap',
                      marginBottom: 10,
                      padding: '6px 10px',
                      background: '#fffaf5',
                      border: '1px solid #ffd8bf',
                      borderRadius: 6,
                      fontSize: 11.5,
                    }}
                  >
                    <span style={{ color: '#c75300', fontWeight: 700 }}>全市场匹配（点击直接加入并开盘口）：</span>
                    {remoteHits
                      .filter((h) => !watchlist.some((w) => w.symbol === h.symbol))
                      .slice(0, 6)
                      .map((h) => (
                        <button
                          key={h.symbol}
                          className="ctrl-btn"
                          style={{ height: 23, fontSize: 11.5 }}
                          onClick={() => onOpenStock(h.symbol)}
                        >
                          <Plus size={11} color="#ff2436" />
                          <b>{h.name}</b>
                          <span className="mono muted">{h.code}</span>
                        </button>
                      ))}
                  </div>
                )}

                {/* Condition Screener Chips */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginBottom: 12, padding: '7px 10px', background: '#f8f9fb', borderRadius: 6 }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11.5, color: '#555', fontWeight: 600 }}>
                    <SlidersHorizontal size={12} /> 条件选股器：
                  </span>
                  {(
                    [
                      ['ALL', '全部标的'],
                      ['GAINERS', '红盘上涨 (>0%)'],
                      ['STRONG_BID', '强势买压 (委比≥+15%)'],
                      ['THIN_ASK', '低卖量稀薄盘口 (卖一≤50手)'],
                      ['LIMITS', '涨跌停/临近封板'],
                      ['MAINFORCE_BULL', '🎯 黄金坑/突破主升'],
                    ] as Array<[ScreenerPreset, string]>
                  ).map(([k, lbl]) => (
                    <button
                      key={k}
                      className={`fin-seg-btn ${preset === k ? 'active' : ''}`}
                      onClick={() => setPreset(k)}
                    >
                      {lbl}
                    </button>
                  ))}
                  <span className="muted mono" style={{ marginLeft: 'auto', fontSize: 11.5 }}>
                    命中 {rows.length} / {watchlist.length} 只
                  </span>
                </div>

                <div style={{ overflowX: 'auto' }}>
                  <table className="data-table mono" style={{ fontSize: 13 }}>
                    <thead>
                      <tr>
                        <th>代码</th>
                        <th>证券名称</th>
                        <th>板块 / 主力阶段</th>
                        <th style={{ cursor: 'pointer' }} onClick={() => toggleSort('last_price')}>
                          最新价 <ArrowUpDown size={11} />
                        </th>
                        <th style={{ cursor: 'pointer' }} onClick={() => toggleSort('change_pct')}>
                          涨跌幅 <ArrowUpDown size={11} />
                        </th>
                        <th>涨跌额</th>
                        <th style={{ cursor: 'pointer' }} onClick={() => toggleSort('best_ask_lots')}>
                          卖一挂单 <ArrowUpDown size={11} />
                        </th>
                        <th>买一挂单</th>
                        <th style={{ cursor: 'pointer' }} onClick={() => toggleSort('weibi_pct')}>
                          委比 <ArrowUpDown size={11} />
                        </th>
                        <th>成交量(手)</th>
                        <th style={{ cursor: 'pointer' }} onClick={() => toggleSort('total_turnover')}>
                          成交额 <ArrowUpDown size={11} />
                        </th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.length === 0 ? (
                        <tr>
                          <td colSpan={12} style={{ textAlign: 'center', padding: 28, color: '#999' }}>
                            当前筛选条件下暂无匹配标的，请放宽条件或顶部搜索任意 A 股代码加入自选
                          </td>
                        </tr>
                      ) : (
                        rows.map((w) => {
                          const cls = priceColorClass(w.last_price, w.prev_close);
                          return (
                            <tr key={w.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(w.symbol)}>
                              <td className="muted" style={{ padding: '10px 10px' }}>{w.code}</td>
                              <td style={{ fontWeight: 700, color: '#1f1f1f' }}>
                                {w.name}{' '}
                                {w.is_limit_up && <span className="tag-mini tag-up">涨停</span>}
                                {w.is_limit_down && <span className="tag-mini tag-down">跌停</span>}
                              </td>
                              <td title={w.active_setup_cn ? `高阶多日剧本：${w.active_setup_cn}` : w.campaign_stage_cn}>
                                <span className="tag-mini tag-board">{w.sector || '综合'}</span>{' '}
                                {w.campaign_stage_cn ? (
                                  <span
                                    className="tag-mini"
                                    style={{
                                      background:
                                        w.campaign_stage === 'TREND_MARKUP' || w.campaign_stage === 'BREAKOUT_RETEST'
                                          ? '#fff1f0'
                                          : w.campaign_stage === 'GOLDEN_PIT_SHAKEOUT'
                                            ? '#f9f0ff'
                                            : w.campaign_stage === 'HIGH_DISTRIBUTION' || w.campaign_stage === 'DOWNTREND_REPAIR'
                                              ? '#edfbf5'
                                              : '#f5f6f8',
                                      color:
                                        w.campaign_stage === 'TREND_MARKUP' || w.campaign_stage === 'BREAKOUT_RETEST'
                                          ? '#cf1322'
                                          : w.campaign_stage === 'GOLDEN_PIT_SHAKEOUT'
                                            ? '#722ed1'
                                            : w.campaign_stage === 'HIGH_DISTRIBUTION' || w.campaign_stage === 'DOWNTREND_REPAIR'
                                              ? '#007a50'
                                              : '#555',
                                      border: '1px solid #eee',
                                    }}
                                  >
                                    {w.campaign_stage_cn.replace('破位挖', '').replace('沿均线', '')}
                                  </span>
                                ) : (
                                  <span className="muted" style={{ fontSize: 11 }}>{BOARD_CN[w.board] || w.board}</span>
                                )}
                              </td>
                              <td className={cls} style={{ fontWeight: 700 }}>{fmtNum(w.last_price)}</td>
                              <td className={cls} style={{ fontWeight: 700 }}>
                                {w.change_pct >= 0 ? '+' : ''}
                                {w.change_pct.toFixed(2)}%
                              </td>
                              <td className={cls}>
                                {w.change >= 0 ? '+' : ''}
                                {fmtNum(w.change)}
                              </td>
                              <td className="down" style={{ fontWeight: 600 }}>
                                {w.best_ask_lots === 0 ? '封板(0手)' : `${fmtLots(w.best_ask_lots)}手`}
                              </td>
                              <td className="up" style={{ fontWeight: 600 }}>
                                {w.best_bid_lots === 0 ? '封死(0手)' : `${fmtLots(w.best_bid_lots)}手`}
                              </td>
                              <td className={w.weibi_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 600 }}>
                                {w.weibi_pct >= 0 ? '+' : ''}
                                {w.weibi_pct.toFixed(1)}%
                              </td>
                              <td>{fmtLots(w.total_volume_lots)}</td>
                              <td>{fmtMoney(w.total_turnover)}</td>
                              <td>
                                <button
                                  className="ctrl-btn danger"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onOpenStock(w.symbol);
                                  }}
                                >
                                  盘口交易
                                </button>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}

          {/* TAB 1.5: INSTITUTIONAL MULTI-FACTOR SERVER SCREENER */}
          {marketTab === 'screener' && (
            <section className="jqka-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <SlidersHorizontal size={16} color="#1677ff" />
                  <b style={{ fontSize: 15 }}>机构级盘口微结构 · 流动性多因子条件选股器</b>
                  <span className="muted mono" style={{ fontSize: 11.5 }}>
                    覆盖 {scrRes?.universe_size || watchlist.length} 股 · 命中 {scrRes?.matched_count ?? '--'} 只
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  {(scrRes?.hits || []).length > 0 && (
                    <button
                      className="ctrl-btn"
                      style={{ height: 28, padding: '0 9px', fontSize: 11.5 }}
                      onClick={() => {
                        const hits = scrRes?.hits || [];
                        const hdr = '代码,名称,市值分层,现价,涨跌幅%,换手率%,量比,OBI_L5%,VPIN%,价差bp,1%盘口容量(元),买五(元),卖五(元),流通市值(亿),PE_TTM';
                        const lines = hits.map(
                          (h) =>
                            `${h.symbol},${h.name},${CAP_TIER_CN[h.cap_tier] || h.cap_tier},${h.last_price.toFixed(2)},${h.change_pct.toFixed(2)},${(h.turnover_rate ?? 0).toFixed(2)},${(h.volume_ratio ?? 0).toFixed(2)},${(h.obi_l5 * 100).toFixed(1)},${(h.vpin_score * 100).toFixed(1)},${h.spread_bps.toFixed(1)},${h.band_1pct_rmb.toFixed(0)},${h.bid_top5_rmb.toFixed(0)},${h.ask_top5_rmb.toFixed(0)},${h.float_cap_yi.toFixed(1)},${h.pe_ttm.toFixed(2)}`,
                        );
                        const blob = new Blob(['\ufeff' + [hdr, ...lines].join('\n')], { type: 'text/csv;charset=utf-8;' });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = `ths_factor_screener_${new Date().toISOString().slice(0, 10)}.csv`;
                        a.click();
                        URL.revokeObjectURL(url);
                        onNotify?.(`已导出 ${hits.length} 条多因子选股结果 CSV`, 'ok');
                      }}
                    >
                      💾 导出CSV
                    </button>
                  )}
                  <button className="ctrl-btn danger" style={{ height: 28, fontWeight: 700 }} disabled={scrLoading} onClick={() => runServerScreener()}>
                    {scrLoading ? '扫描中...' : '立即执行服务端选股'}
                  </button>
                </div>
              </div>
              {/* 4 One-Click Institutional Factor Presets */}
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', marginBottom: 8 }}>
                <span className="muted" style={{ fontSize: 11.5, fontWeight: 600 }}>⚡ 快捷策略模板：</span>
                {[
                  { lbl: '🔥 强买压吸筹 (OBI≥+10%)', minChg: '', minObi: '0.1', maxSpr: '25', tiers: [] as string[], sort: 'obi_l5' as const },
                  { lbl: '💎 机构大容低差 (价差≤15bp)', minChg: '', minObi: '', maxSpr: '15', tiers: ['MID', 'MEGA'], sort: 'band_1pct_rmb' as const },
                  { lbl: '🚀 小微盘活跃异动', minChg: '0', minObi: '', maxSpr: '', tiers: ['MICRO', 'SMALL'], sort: 'change_pct' as const },
                  { lbl: '⚠️ 高毒性流预警 (VPIN↓)', minChg: '', minObi: '', maxSpr: '', tiers: [] as string[], sort: 'vpin_score' as const },
                  { lbl: '🔄 清空筛选', minChg: '', minObi: '', maxSpr: '', tiers: [] as string[], sort: 'obi_l5' as const },
                ].map((pr) => (
                  <button
                    key={pr.lbl}
                    className="fin-seg-btn"
                    style={{ fontSize: 11, padding: '2px 8px' }}
                    onClick={() => {
                      setScrMinChg(pr.minChg);
                      setScrMaxChg('');
                      setScrMinObi(pr.minObi);
                      setScrMaxSpr(pr.maxSpr);
                      setScrOnlyLu(false);
                      setScrTiers(pr.tiers);
                      setScrSort(pr.sort);
                      runServerScreener(pr.sort, { minChg: pr.minChg, maxChg: '', minObi: pr.minObi, maxSpr: pr.maxSpr, onlyLu: false, tiers: pr.tiers });
                    }}
                  >
                    {pr.lbl}
                  </button>
                ))}
              </div>
              <div className="mono" style={{ display: 'flex', gap: 7, flexWrap: 'wrap', alignItems: 'center', padding: '8px 10px', background: '#f8f9fb', borderRadius: 6, marginBottom: 10, fontSize: 11.5 }}>
                <span>涨幅</span>
                <input className="ticket-input mono" style={{ width: 46, height: 24 }} placeholder="-10" value={scrMinChg} onChange={(e) => setScrMinChg(e.target.value)} />
                <span>~</span>
                <input className="ticket-input mono" style={{ width: 46, height: 24 }} placeholder="+20" value={scrMaxChg} onChange={(e) => setScrMaxChg(e.target.value)} />
                <span>% · OBI≥</span>
                <input className="ticket-input mono" style={{ width: 48, height: 24 }} placeholder="-1.0" value={scrMinObi} onChange={(e) => setScrMinObi(e.target.value)} />
                <span>· 价差≤</span>
                <input className="ticket-input mono" style={{ width: 46, height: 24 }} placeholder="30" value={scrMaxSpr} onChange={(e) => setScrMaxSpr(e.target.value)} />
                <span>bp · 分层</span>
                {(['MICRO', 'SMALL', 'MID', 'MEGA'] as const).map((t) => (
                  <label key={t} style={{ display: 'inline-flex', alignItems: 'center', gap: 3, cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      checked={scrTiers.includes(t)}
                      onChange={() => setScrTiers((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]))}
                    />
                    <span>{CAP_TIER_CN[t] || t}</span>
                  </label>
                ))}
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 3, cursor: 'pointer', color: '#cf1322', fontWeight: 700 }}>
                  <input
                    type="checkbox"
                    checked={scrOnlyLu}
                    onChange={(e) => {
                      const next = e.target.checked;
                      setScrOnlyLu(next);
                      runServerScreener(undefined, { onlyLu: next });
                    }}
                  />
                  <span>仅看涨停</span>
                </label>
                <span>排序</span>
                <select
                  className="ctrl-select"
                  style={{ height: 24, width: 'auto', fontSize: 11.5 }}
                  value={scrSort}
                  onChange={(e) => {
                    const v = e.target.value as typeof scrSort;
                    setScrSort(v);
                    runServerScreener(v);
                  }}
                >
                  <option value="obi_l5">盘口买压 OBI_L5</option>
                  <option value="vpin_score">毒性流 VPIN</option>
                  <option value="band_1pct_rmb">1%盘口容量</option>
                  <option value="change_pct">实时涨跌幅</option>
                  <option value="turnover_amount">成交额</option>
                  <option value="turnover_rate">换手率</option>
                  <option value="volume_ratio">量比</option>
                  <option value="market_cap_yi">总市值</option>
                  <option value="pe_ttm">市盈率 PE-TTM</option>
                </select>
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table mono" style={{ fontSize: 12 }}>
                  <thead>
                    <tr>
                      <th>标的(分层)</th>
                      <th>现价 / 涨幅</th>
                      <th>盘口 OBI(L5)</th>
                      <th>毒性流 VPIN</th>
                      <th>买卖价差</th>
                      <th>1%冲击容量</th>
                      <th>买五 / 卖五</th>
                      <th style={scrSort === 'turnover_rate' || scrSort === 'volume_ratio' ? { color: '#1677ff' } : undefined}>换手 / 量比</th>
                      <th>流通市值 / PE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(scrRes?.hits || []).map((h) => (
                      <tr key={h.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(h.symbol)}>
                        <td>
                          <b>{h.name}</b> <span className="muted">{h.code}</span> <span className="tag-mini tag-board">{CAP_TIER_CN[h.cap_tier] || h.cap_tier}</span>
                        </td>
                        <td className={h.change_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          ¥{fmtNum(h.last_price)} ({h.change_pct >= 0 ? '+' : ''}{h.change_pct.toFixed(2)}%)
                        </td>
                        <td className={h.obi_l5 >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                            <span style={{ minWidth: 48 }}>{h.obi_l5 >= 0 ? '+' : ''}{(h.obi_l5 * 100).toFixed(1)}%</span>
                            <div style={{ width: 44, height: 5, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', position: 'relative' }}>
                              <div
                                style={{
                                  position: 'absolute',
                                  left: h.obi_l5 >= 0 ? '50%' : `${Math.max(0, 50 - Math.abs(h.obi_l5) * 50)}%`,
                                  width: `${Math.min(50, Math.abs(h.obi_l5) * 50)}%`,
                                  height: '100%',
                                  background: h.obi_l5 >= 0 ? '#ff2436' : '#009c67',
                                }}
                              />
                            </div>
                          </div>
                        </td>
                        <td style={{ color: h.vpin_score >= 0.65 ? '#cf1322' : '#444', fontWeight: h.vpin_score >= 0.65 ? 700 : 400 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                            <span style={{ minWidth: 38 }}>{(h.vpin_score * 100).toFixed(1)}%</span>
                            <div style={{ width: 38, height: 5, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden' }}>
                              <div
                                style={{
                                  width: `${Math.min(100, h.vpin_score * 100)}%`,
                                  height: '100%',
                                  background: h.vpin_score >= 0.65 ? '#cf1322' : h.vpin_score >= 0.45 ? '#fa8c16' : '#1677ff',
                                }}
                              />
                            </div>
                          </div>
                        </td>
                        <td>{h.spread_bps.toFixed(1)}bp</td>
                        <td><b>{fmtMoney(h.band_1pct_rmb)}</b></td>
                        <td>{fmtMoney(h.bid_top5_rmb)} / {fmtMoney(h.ask_top5_rmb)}</td>
                        <td style={{ whiteSpace: 'nowrap' }}>
                          <span style={{ fontWeight: scrSort === 'turnover_rate' ? 800 : 600, color: scrSort === 'turnover_rate' ? '#1677ff' : '#222' }}>
                            {(h.turnover_rate ?? 0).toFixed(2)}%
                          </span>
                          <span className="muted"> · </span>
                          <span style={{ fontWeight: scrSort === 'volume_ratio' ? 800 : 500, color: scrSort === 'volume_ratio' ? '#cf1322' : (h.volume_ratio ?? 0) >= 2 ? '#d46b08' : '#666' }}>
                            比{(h.volume_ratio ?? 0).toFixed(1)}
                          </span>
                        </td>
                        <td className="muted">{h.float_cap_yi.toFixed(0)}亿 · PE {h.pe_ttm > 0 ? h.pe_ttm.toFixed(1) : '--'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* TAB 2: THS REAL-TIME HOT RANK + ONE-CLICK SMALL/MID-CAP HYDRATION */}
          {marketTab === 'hotrank' && (
            <section className="jqka-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Flame size={16} color="#ff2436" />
                  <b style={{ fontSize: 15 }}>同花顺实时人气热榜 Top 50</b>
                  <span className="muted" style={{ fontSize: 11.5 }}>{hotRank?.source || '实时抓取'}</span>
                </div>
                <button className="ctrl-btn" onClick={loadHotRank} disabled={hotLoading}>
                  <RefreshCw size={12} /> {hotLoading ? '刷新中...' : '刷新热榜'}
                </button>
              </div>

              {/* Hydrate Active Small/Mid-Cap Stocks into Watchlist Bar */}
              <div
                className="mono"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  flexWrap: 'wrap',
                  padding: '8px 12px',
                  marginBottom: 12,
                  borderRadius: 8,
                  background: '#fff7e6',
                  border: '1px solid #ffd591',
                  fontSize: 12,
                }}
              >
                <b style={{ color: '#d46b08' }}>🧬 热榜中小盘真实量能 DNA 批量装载：</b>
                {(['MICRO', 'SMALL', 'MID', 'MEGA'] as const).map((tier) => (
                  <label key={tier} style={{ display: 'inline-flex', alignItems: 'center', gap: 3, cursor: 'pointer' }}>
                    <input type="checkbox" checked={hydrateTiers.includes(tier)} onChange={() => toggleTier(tier)} />
                    <span>{tier === 'MICRO' ? '微盘' : tier === 'SMALL' ? '小盘' : tier === 'MID' ? '中盘' : '大盘'}</span>
                  </label>
                ))}
                <select
                  className="ctrl-select"
                  style={{ height: 24, fontSize: 11.5, width: 'auto' }}
                  value={hydrateLimit}
                  onChange={(e) => setHydrateLimit(Number(e.target.value))}
                >
                  <option value={3}>装载 3 只</option>
                  <option value={5}>装载 5 只</option>
                  <option value={8}>装载 8 只</option>
                </select>
                <button className="ctrl-btn danger" style={{ height: 26, fontWeight: 700 }} disabled={hydrating} onClick={handleHydrateHot}>
                  <Zap size={12} /> {hydrating ? '抓取真实逐笔 DNA 中...' : '一键批量标定并入自选池'}
                </button>
              </div>

              {hydrateReceipt && (
                <div className="mono" style={{ marginBottom: 12, padding: '8px 12px', borderRadius: 6, background: '#f6ffed', border: '1px solid #b7eb8f', fontSize: 11.5 }}>
                  <b>✅ 已装载标定 {hydrateReceipt.hydrated_count} 只热门股（扫描 {hydrateReceipt.scanned_hot_count} 只）：</b> {hydrateReceipt.summary}
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
                    {hydrateReceipt.items.map((it) => (
                      <button
                        key={it.symbol}
                        className="ctrl-btn"
                        style={{ height: 24, fontSize: 11 }}
                        onClick={() => onOpenStock(it.symbol)}
                      >
                        <b>{it.name}</b> ({CAP_TIER_CN[it.cap_tier] || it.cap_tier} · {it.float_cap_yi.toFixed(0)}亿 · {it.real_trades_per_min.toFixed(0)}笔/分 · 1%容¥{(it.band_1pct_rmb / 1e4).toFixed(0)}万)
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ overflowX: 'auto' }}>
                <table className="data-table mono" style={{ fontSize: 12.5 }}>
                  <thead>
                    <tr>
                      <th>排名</th>
                      <th>代码</th>
                      <th>证券名称</th>
                      <th>人气热度</th>
                      <th>涨跌幅</th>
                      <th>人气标签</th>
                      <th>核心概念</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {!hotRank || hotRank.items.length === 0 ? (
                      <tr>
                        <td colSpan={8} style={{ textAlign: 'center', padding: 24, color: '#999' }}>
                          {hotLoading ? '正在拉取同花顺实时人气热榜...' : '暂无热榜数据，点击右上角刷新'}
                        </td>
                      </tr>
                    ) : (
                      hotRank.items.map((it) => (
                        <tr key={it.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(it.symbol)}>
                          <td style={{ fontWeight: 800, color: it.rank <= 3 ? '#ff2436' : it.rank <= 10 ? '#fa8c16' : '#666' }}>
                            #{it.rank}
                          </td>
                          <td className="muted">{it.code}</td>
                          <td style={{ fontWeight: 700, color: '#1f1f1f' }}>{it.name}</td>
                          <td style={{ color: '#d4380d', fontWeight: 600 }}>{(it.hot_score / 10000).toFixed(1)}万</td>
                          <td className={it.change_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                            {it.change_pct >= 0 ? '+' : ''}
                            {it.change_pct.toFixed(2)}%
                          </td>
                          <td>
                            {it.popularity_tag ? <span className="tag-mini tag-up">{it.popularity_tag}</span> : <span className="muted">--</span>}
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                              {(it.concept_tags || []).slice(0, 3).map((tag) => (
                                <span key={tag} className="tag-mini tag-board">{tag}</span>
                              ))}
                            </div>
                          </td>
                          <td>
                            <button
                              className="ctrl-btn danger"
                              onClick={(e) => {
                                e.stopPropagation();
                                onOpenStock(it.symbol);
                              }}
                            >
                              加入并交易
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* TAB 3: FULL-MARKET SECTOR CAPITAL FLOWS */}
          {marketTab === 'sectorflows' && (
            <section className="jqka-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <TrendingUp size={16} color="#ff2436" />
                  <b style={{ fontSize: 15 }}>全市场主力资金板块流向排行</b>
                  <span className="muted" style={{ fontSize: 11.5 }}>{sectorFlows?.source || '新浪财经实时资金流'}</span>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  {(['INDUSTRY', 'CONCEPT'] as const).map((bt) => (
                    <button
                      key={bt}
                      className={`fin-seg-btn ${flowBoardType === bt ? 'active' : ''}`}
                      onClick={() => {
                        setFlowBoardType(bt);
                        loadSectorFlows(bt);
                      }}
                    >
                      {bt === 'INDUSTRY' ? '行业板块' : '概念题材'}
                    </button>
                  ))}
                  <button className="ctrl-btn" onClick={() => loadSectorFlows(flowBoardType)} disabled={flowLoading}>
                    <RefreshCw size={12} /> {flowLoading ? '刷新中...' : '刷新'}
                  </button>
                </div>
              </div>

              {/* Butterfly Diverging Capital Flow Comparison Chart (Top 8 Inflows vs Top 8 Outflows) */}
              {(() => {
                const topIn = (sectorFlows?.top_inflows || []).slice(0, 8);
                const topOut = (sectorFlows?.top_outflows || []).slice(0, 8);
                if (topIn.length === 0 && topOut.length === 0) return null;
                const maxAbs = Math.max(
                  1,
                  ...topIn.map((x) => Math.abs(x.net_flow_rmb)),
                  ...topOut.map((x) => Math.abs(x.net_flow_rmb)),
                );
                const sumIn = (sectorFlows?.top_inflows || []).reduce((acc, x) => acc + Math.max(0, x.net_flow_rmb), 0);
                const sumOut = (sectorFlows?.top_outflows || []).reduce((acc, x) => acc + Math.min(0, x.net_flow_rmb), 0);
                const netBal = sumIn + sumOut;
                const rows = Math.max(topIn.length, topOut.length);
                return (
                  <div
                    style={{
                      border: '1px solid #e6eaf2',
                      borderRadius: 10,
                      padding: '10px 12px',
                      marginBottom: 14,
                      background: 'linear-gradient(180deg, #fafcff 0%, #ffffff 100%)',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        flexWrap: 'wrap',
                        gap: 8,
                        marginBottom: 8,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
                        <b>📊 主力资金净流向蝴蝶对比图 (Top 8 吸金 vs 失血)</b>
                        <span className="muted" style={{ fontSize: 11 }}>
                          {flowBoardType === 'INDUSTRY' ? '申万/全市场行业板块' : '热门题材概念板块'}
                        </span>
                      </div>
                      <div className="mono" style={{ display: 'flex', gap: 12, fontSize: 11.5, flexWrap: 'wrap' }}>
                        <span>
                          Top15净流入 <b className="up">+{fmtMoney(sumIn)}</b>
                        </span>
                        <span>
                          Top15净流出 <b className="down">{fmtMoney(sumOut)}</b>
                        </span>
                        <span>
                          资金净差{' '}
                          <b className={netBal >= 0 ? 'up' : 'down'}>
                            {netBal >= 0 ? '+' : ''}
                            {fmtMoney(netBal)}
                          </b>
                        </span>
                      </div>
                    </div>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                      {Array.from({ length: rows }).map((_, idx) => {
                        const inf = topIn[idx];
                        const outf = topOut[idx];
                        const inPct = inf ? Math.max(6, Math.round((Math.abs(inf.net_flow_rmb) / maxAbs) * 100)) : 0;
                        const outPct = outf ? Math.max(6, Math.round((Math.abs(outf.net_flow_rmb) / maxAbs) * 100)) : 0;
                        return (
                          <div
                            key={idx}
                            style={{
                              display: 'grid',
                              gridTemplateColumns: '1fr 2px 1fr',
                              gap: 10,
                              alignItems: 'center',
                              fontSize: 11.5,
                            }}
                          >
                            {/* Left: Inflow row (bar grows leftward from center spine) */}
                            <div style={{ display: 'grid', gridTemplateColumns: '108px 1fr 78px', gap: 6, alignItems: 'center', minWidth: 0 }}>
                              {inf ? (
                                <>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0 }}>
                                    <span
                                      style={{
                                        fontWeight: 700,
                                        color: '#1f2329',
                                        overflow: 'hidden',
                                        textOverflow: 'ellipsis',
                                        whiteSpace: 'nowrap',
                                      }}
                                      title={`${inf.name} (${inf.change_pct >= 0 ? '+' : ''}${inf.change_pct.toFixed(2)}%)`}
                                    >
                                      {inf.name}
                                    </span>
                                    {inf.lead_symbol && (
                                      <button
                                        type="button"
                                        onClick={() => onOpenStock(inf.lead_symbol)}
                                        style={{
                                          border: '1px solid #ffccc7',
                                          background: '#fff1f0',
                                          color: '#cf1322',
                                          borderRadius: 4,
                                          padding: '0 4px',
                                          fontSize: 10,
                                          cursor: 'pointer',
                                          flexShrink: 0,
                                          maxWidth: 52,
                                          overflow: 'hidden',
                                          textOverflow: 'ellipsis',
                                          whiteSpace: 'nowrap',
                                        }}
                                        title={`点击跳转领涨龙头：${inf.lead_name}`}
                                      >
                                        {inf.lead_name}
                                      </button>
                                    )}
                                  </div>
                                  <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', height: 15, background: '#fff5f5', borderRadius: 4, overflow: 'hidden' }}>
                                    <div
                                      style={{
                                        width: `${inPct}%`,
                                        height: '100%',
                                        background: 'linear-gradient(270deg, #ff391a 0%, #ff7875 100%)',
                                        borderRadius: '4px 0 0 4px',
                                      }}
                                    />
                                  </div>
                                  <div className="mono up" style={{ textAlign: 'right', fontWeight: 700, fontSize: 11, whiteSpace: 'nowrap' }}>
                                    +{fmtMoney(inf.net_flow_rmb)}
                                  </div>
                                </>
                              ) : (
                                <div />
                              )}
                            </div>

                            {/* Center Spine */}
                            <div style={{ height: 18, background: '#d9dfe8', borderRadius: 1 }} />

                            {/* Right: Outflow row (bar grows rightward from center spine) */}
                            <div style={{ display: 'grid', gridTemplateColumns: '78px 1fr 108px', gap: 6, alignItems: 'center', minWidth: 0 }}>
                              {outf ? (
                                <>
                                  <div className="mono down" style={{ textAlign: 'left', fontWeight: 700, fontSize: 11, whiteSpace: 'nowrap' }}>
                                    {fmtMoney(outf.net_flow_rmb)}
                                  </div>
                                  <div style={{ display: 'flex', justifyContent: 'flex-start', alignItems: 'center', height: 15, background: '#f2fcf7', borderRadius: 4, overflow: 'hidden' }}>
                                    <div
                                      style={{
                                        width: `${outPct}%`,
                                        height: '100%',
                                        background: 'linear-gradient(90deg, #009c67 0%, #52c41a 100%)',
                                        borderRadius: '0 4px 4px 0',
                                      }}
                                    />
                                  </div>
                                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 4, minWidth: 0 }}>
                                    {outf.lead_symbol && (
                                      <button
                                        type="button"
                                        onClick={() => onOpenStock(outf.lead_symbol)}
                                        style={{
                                          border: '1px solid #b7ebcf',
                                          background: '#edfbf5',
                                          color: '#007a50',
                                          borderRadius: 4,
                                          padding: '0 4px',
                                          fontSize: 10,
                                          cursor: 'pointer',
                                          flexShrink: 0,
                                          maxWidth: 52,
                                          overflow: 'hidden',
                                          textOverflow: 'ellipsis',
                                          whiteSpace: 'nowrap',
                                        }}
                                        title={`点击查看相关标的：${outf.lead_name}`}
                                      >
                                        {outf.lead_name}
                                      </button>
                                    )}
                                    <span
                                      style={{
                                        fontWeight: 700,
                                        color: '#1f2329',
                                        overflow: 'hidden',
                                        textOverflow: 'ellipsis',
                                        whiteSpace: 'nowrap',
                                      }}
                                      title={`${outf.name} (${outf.change_pct >= 0 ? '+' : ''}${outf.change_pct.toFixed(2)}%)`}
                                    >
                                      {outf.name}
                                    </span>
                                  </div>
                                </>
                              ) : (
                                <div />
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
                {/* Top Inflows */}
                <div style={{ border: '1px solid #ffccc7', borderRadius: 8, padding: 10, background: '#fffaf9' }}>
                  <div style={{ fontWeight: 700, color: '#cf1322', marginBottom: 8, fontSize: 13.5 }}>🔴 主力净流入 Top 15</div>
                  <table className="data-table mono" style={{ fontSize: 12 }}>
                    <thead>
                      <tr>
                        <th>板块</th>
                        <th>涨幅</th>
                        <th>主力净额</th>
                        <th>净占比</th>
                        <th>领涨龙头</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(sectorFlows?.top_inflows || []).map((s) => (
                        <tr key={s.category}>
                          <td style={{ fontWeight: 700 }}>{s.name}</td>
                          <td className={s.change_pct >= 0 ? 'up' : 'down'}>
                            {s.change_pct >= 0 ? '+' : ''}{s.change_pct.toFixed(2)}%
                          </td>
                          <td className="up" style={{ fontWeight: 700 }}>+{fmtMoney(s.net_flow_rmb)}</td>
                          <td className="up">{s.net_ratio_pct.toFixed(2)}%</td>
                          <td>
                            {s.lead_symbol ? (
                              <button className="ctrl-btn" style={{ height: 22, fontSize: 11 }} onClick={() => onOpenStock(s.lead_symbol)}>
                                {s.lead_name} <span className={s.lead_change_pct >= 0 ? 'up' : 'down'}>{s.lead_change_pct >= 0 ? '+' : ''}{s.lead_change_pct.toFixed(1)}%</span>
                              </button>
                            ) : (
                              '--'
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Top Outflows */}
                <div style={{ border: '1px solid #b7ebcf', borderRadius: 8, padding: 10, background: '#f6fffa' }}>
                  <div style={{ fontWeight: 700, color: '#007a50', marginBottom: 8, fontSize: 13.5 }}>🟢 主力净流出 Top 15</div>
                  <table className="data-table mono" style={{ fontSize: 12 }}>
                    <thead>
                      <tr>
                        <th>板块</th>
                        <th>涨幅</th>
                        <th>主力净额</th>
                        <th>净占比</th>
                        <th>相关标的</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(sectorFlows?.top_outflows || []).map((s) => (
                        <tr key={s.category}>
                          <td style={{ fontWeight: 700 }}>{s.name}</td>
                          <td className={s.change_pct >= 0 ? 'up' : 'down'}>
                            {s.change_pct >= 0 ? '+' : ''}{s.change_pct.toFixed(2)}%
                          </td>
                          <td className="down" style={{ fontWeight: 700 }}>{fmtMoney(s.net_flow_rmb)}</td>
                          <td className="down">{s.net_ratio_pct.toFixed(2)}%</td>
                          <td>
                            {s.lead_symbol ? (
                              <button className="ctrl-btn" style={{ height: 22, fontSize: 11 }} onClick={() => onOpenStock(s.lead_symbol)}>
                                {s.lead_name} <span className={s.lead_change_pct >= 0 ? 'up' : 'down'}>{s.lead_change_pct >= 0 ? '+' : ''}{s.lead_change_pct.toFixed(1)}%</span>
                              </button>
                            ) : (
                              '--'
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}

          {/* TAB 4: LIVE SECTOR & CONCEPT LEADER CONTAGION RADAR */}
          {marketTab === 'contagion' && (
            <section className="jqka-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Radar size={16} color="#722ed1" />
                  <b style={{ fontSize: 15 }}>实时板块 / 概念龙头传导共振雷达</b>
                  <span className="muted" style={{ fontSize: 11.5 }}>{contagion?.summary || '实时监测龙头拉升/封板/炸板向同板块中小盘溢出效应'}</span>
                </div>
                <button className="ctrl-btn" onClick={loadContagion} disabled={contagionLoading}>
                  <RefreshCw size={12} /> {contagionLoading ? '扫描中...' : '重新扫描'}
                </button>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.2fr', gap: 14 }}>
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 10 }}>
                  <div style={{ fontWeight: 700, marginBottom: 8, fontSize: 13 }}>👑 活跃板块龙头 ({contagion?.active_leaders.length || 0})</div>
                  {(contagion?.active_leaders || []).length === 0 ? (
                    <div className="muted" style={{ padding: 16, textAlign: 'center', fontSize: 12 }}>当前暂无强脉冲龙头，可推进交易日或在交易界面触发拉涨停观察传导</div>
                  ) : (
                    <table className="data-table mono" style={{ fontSize: 12 }}>
                      <thead>
                        <tr>
                          <th>龙头</th>
                          <th>方向/板态</th>
                          <th>涨跌幅</th>
                          <th>曝光度</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(contagion?.active_leaders || []).map((ld) => (
                          <tr key={ld.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(ld.symbol)}>
                            <td>
                              <b>{ld.name}</b> <span className="muted">{ld.symbol.slice(2)}</span>
                              <div style={{ fontSize: 10, color: '#666' }}>{ld.sector} · {(ld.concept_tags || []).slice(0, 2).join('/')}</div>
                            </td>
                            <td>
                              <span className={`tag-mini ${ld.direction === 'BULL_LEADER' ? 'tag-up' : 'tag-down'}`}>
                                {ld.is_limit_up ? '封板龙头' : ld.direction === 'BULL_LEADER' ? '领涨先锋' : '核按钮拖累'}
                              </span>
                            </td>
                            <td className={ld.change_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                              {ld.change_pct >= 0 ? '+' : ''}{ld.change_pct.toFixed(2)}%
                            </td>
                            <td style={{ fontWeight: 700, color: '#d4380d' }}>{ld.attention_score.toFixed(0)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 10 }}>
                  <div style={{ fontWeight: 700, marginBottom: 8, fontSize: 13 }}>⚡ 受传导共振跟风标的 ({contagion?.peer_resonances.length || 0})</div>
                  {(contagion?.peer_resonances || []).length === 0 ? (
                    <div className="muted" style={{ padding: 16, textAlign: 'center', fontSize: 12 }}>当前监控池内暂无显著跨股传导溢出，点击人气热榜装载同概念中小盘即可触发联动</div>
                  ) : (
                    <table className="data-table mono" style={{ fontSize: 12 }}>
                      <thead>
                        <tr>
                          <th>跟风标的</th>
                          <th>传导源 / 共享纽带</th>
                          <th>曝光增益</th>
                          <th>漂移溢出</th>
                          <th>散户入场</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(contagion?.peer_resonances || []).map((p) => (
                          <tr key={`${p.symbol}-${p.leader_symbol}`} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(p.symbol)}>
                            <td>
                              <b>{p.name}</b> <span className="tag-mini tag-board">{CAP_TIER_CN[p.cap_tier] || p.cap_tier}</span>
                            </td>
                            <td>
                              <b>{p.leader_name}</b> → <span style={{ color: '#722ed1' }}>{p.shared_link}</span>
                            </td>
                            <td className="up">+{p.attention_boost.toFixed(1)}</td>
                            <td className={p.drift_boost_bps >= 0 ? 'up' : 'down'}>
                              {p.drift_boost_bps >= 0 ? '+' : ''}{p.drift_boost_bps.toFixed(1)}bp
                            </td>
                            <td style={{ fontWeight: 700, color: '#fa541c' }}>{p.retail_entry_rate_mult.toFixed(2)}x</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* TAB 6: MAIN-FORCE K-LINE PATTERN & INSTITUTIONAL SIGNAL SCANNER */}
          {marketTab === 'kline_radar' && (() => {
            const items = klineAudit?.items || [];
            const matchFilter = (it: (typeof items)[number], f: RadarFilter) => {
              if (f === 'GOLDEN_PIT') return it.stage === 'GOLDEN_PIT_SHAKEOUT';
              if (f === 'BREAKOUT_MARKUP') return it.stage === 'BREAKOUT_RETEST' || it.stage === 'TREND_MARKUP';
              if (f === 'ACCUM') return it.stage === 'BOX_ACCUMULATION';
              if (f === 'BOLL_SQUEEZE') return it.boll_bandwidth_pct > 0 && it.boll_bandwidth_pct <= 10.5;
              if (f === 'MACD_BULL') return ['GOLDEN_CROSS', 'REFUSE_DEATH_CROSS', 'BOTTOM_DIVERGENCE'].includes(it.macd_signal);
              if (f === 'HIGH_RISK') return it.stage === 'HIGH_DISTRIBUTION' || it.macd_signal === 'TOP_DIVERGENCE';
              return true;
            };
            const filtered = items
              .filter((it) => matchFilter(it, radarFilter))
              .slice()
              .sort((a, b) => {
                if (radarSort === 'pnl_desc') return b.main_force_pnl_pct - a.main_force_pnl_pct;
                if (radarSort === 'pnl_asc') return a.main_force_pnl_pct - b.main_force_pnl_pct;
                if (radarSort === 'boll_asc') {
                  const ba = a.boll_bandwidth_pct > 0 ? a.boll_bandwidth_pct : 999;
                  const bb = b.boll_bandwidth_pct > 0 ? b.boll_bandwidth_pct : 999;
                  return ba - bb;
                }
                return b.kline_craftsmanship_score - a.kline_craftsmanship_score;
              });
            const macdLabel = (sig: string) =>
              sig === 'REFUSE_DEATH_CROSS'
                ? '🔥 拒绝死叉'
                : sig === 'GOLDEN_CROSS'
                  ? '✨ 金叉'
                  : sig === 'BOTTOM_DIVERGENCE'
                    ? '💎 底背离'
                    : sig === 'TOP_DIVERGENCE'
                      ? '⚠️ 顶背离'
                      : sig === 'BULL_ZONE'
                        ? '零轴上多头'
                        : sig === 'BEAR_ZONE'
                          ? '零轴下空头'
                          : '中性';
            return (
              <section className="jqka-card" style={{ padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 14, display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span>🔍 主力 K 线形态与多日周期选股雷达</span>
                      {klineAudit && (
                        <span className="tag-mini tag-up mono">
                          D{klineAudit.trading_day} · 平均工艺 {klineAudit.avg_kline_craftsmanship_score.toFixed(1)}/100
                        </span>
                      )}
                    </div>
                    {mainline && (
                      <div style={{ fontSize: 11.5, color: '#555', marginTop: 3 }}>
                        当前主线：<b style={{ color: '#cf1322' }}>{mainline.active_mainline_sector}</b>（{mainline.mainline_phase_cn} · 第 {mainline.day_in_theme}/{mainline.theme_duration} 日）
                        {' · '}领涨龙头：
                        <button
                          onClick={() => onOpenStock(mainline.mainline_leader_symbol)}
                          style={{ border: 'none', background: 'transparent', color: '#1677ff', fontWeight: 700, cursor: 'pointer', padding: 0, textDecoration: 'underline' }}
                        >
                          {mainline.mainline_leader_name}
                        </button>
                        {' · '}防御跷跷板：<b>{mainline.defensive_counter_sector}</b>
                      </div>
                    )}
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      className="toolbar-btn primary"
                      disabled={radarSimBusy}
                      onClick={async () => {
                        setRadarSimBusy(true);
                        try {
                          const r = await api.simulateDays(5, [], true);
                          onNotify?.(r.summary || `全市场已同步推进 +5 日（当前 D${r.trading_day_after}）`, 'ok');
                          await loadKlineRadar();
                        } catch (e: any) {
                          onNotify?.(`多日推演失败：${e?.message || e}`, 'err');
                        } finally {
                          setRadarSimBusy(false);
                        }
                      }}
                    >
                      {radarSimBusy ? '推演中...' : '⏩ 全市场 +5日演进'}
                    </button>
                    <button className="toolbar-btn" onClick={loadKlineRadar} disabled={radarLoading}>
                      <RefreshCw size={12} /> {radarLoading ? '扫描中...' : '刷新雷达'}
                    </button>
                  </div>
                </div>

                {/* 6-Stage Main-Force Cycle Ecology Stacked Bar + MA Alignment Breadth */}
                {klineAudit && items.length > 0 && (() => {
                  const sd = klineAudit.stage_distribution || {};
                  const maDist = klineAudit.ma_alignment_distribution || {};
                  const tot = Math.max(1, items.length);
                  const stages: Array<{ key: string; label: string; color: string }> = [
                    { key: 'TREND_MARKUP', label: '均线主升', color: '#ff2436' },
                    { key: 'BREAKOUT_RETEST', label: '突破回踩', color: '#fa541c' },
                    { key: 'GOLDEN_PIT_SHAKEOUT', label: '黄金坑', color: '#722ed1' },
                    { key: 'BOX_ACCUMULATION', label: '箱体吸筹', color: '#1677ff' },
                    { key: 'HIGH_DISTRIBUTION', label: '高位派发', color: '#faad14' },
                    { key: 'DOWNTREND_REPAIR', label: '下跌修复', color: '#009c67' },
                  ];
                  const bullPct = Math.round(((maDist.BULL_ALIGNED || 0) / tot) * 100);
                  const bearPct = Math.round(((maDist.BEAR_ALIGNED || 0) / tot) * 100);
                  return (
                    <div
                      style={{
                        padding: '8px 10px',
                        marginBottom: 10,
                        borderRadius: 7,
                        background: '#fafbfc',
                        border: '1px solid #eceef2',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, fontSize: 11 }}>
                        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
                          <b style={{ color: '#222' }}>🧭 全池主力周期生态 ({items.length}股)：</b>
                          {stages.map((st) => {
                            const c = sd[st.key] || 0;
                            return (
                              <span key={st.key} style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                                <i style={{ width: 8, height: 8, borderRadius: 2, background: st.color, display: 'inline-block' }} />
                                <span style={{ color: '#555' }}>{st.label}</span>
                                <b style={{ color: st.color }}>{c}</b>
                              </span>
                            );
                          })}
                        </div>
                        <span className="muted">
                          均线多头 <b className="up">{maDist.BULL_ALIGNED || 0}只({bullPct}%)</b> · 粘合 <b>{maDist.CONVERGING || 0}</b> · 空头 <b className="down">{maDist.BEAR_ALIGNED || 0}只({bearPct}%)</b>
                        </span>
                      </div>
                      <div style={{ display: 'flex', height: 8, borderRadius: 4, overflow: 'hidden', background: '#eaeef4' }}>
                        {stages.map((st) => {
                          const c = sd[st.key] || 0;
                          if (c <= 0) return null;
                          return (
                            <div
                              key={st.key}
                              style={{ width: `${(c / tot) * 100}%`, background: st.color }}
                              title={`${st.label}: ${c} 只 (${((c / tot) * 100).toFixed(1)}%)`}
                            />
                          );
                        })}
                      </div>
                    </div>
                  );
                })()}

                  {/* 7 Institutional Pattern Strategy Filter Chips + Sort Switcher */}
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
                  {(
                    [
                      ['ALL', '全部标的'],
                      ['GOLDEN_PIT', '💎 破位黄金坑'],
                      ['BREAKOUT_MARKUP', '🚀 突破回踩/主升'],
                      ['ACCUM', '🧱 缩量箱体吸筹'],
                      ['BOLL_SQUEEZE', '⚡ 布林收口 ≤10.5%'],
                      ['MACD_BULL', '🎯 MACD金叉/拒死/底背'],
                      ['HIGH_RISK', '⚠️ 高位派发/顶背离'],
                    ] as Array<[RadarFilter, string]>
                  ).map(([fk, flbl]) => {
                    const cnt = items.filter((it) => matchFilter(it, fk)).length;
                    const active = radarFilter === fk;
                    return (
                      <button
                        key={fk}
                        className={`concept-tab ${active ? 'active' : ''}`}
                        style={{ fontSize: 12, padding: '3px 9px' }}
                        onClick={() => setRadarFilter(fk)}
                      >
                        {flbl} <span className="mono" style={{ opacity: 0.78 }}>({cnt})</span>
                      </button>
                    );
                  })}
                  <div style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11.5 }}>
                    <span className="muted">排序：</span>
                    {(
                      [
                        ['craft_desc', '工艺↓'],
                        ['boll_asc', '布林收口↑'],
                        ['pnl_desc', '浮盈↓'],
                        ['pnl_asc', '超跌↑'],
                      ] as const
                    ).map(([sk, slbl]) => (
                      <button
                        key={sk}
                        className={`fin-seg-btn ${radarSort === sk ? 'active' : ''}`}
                        style={{ padding: '2px 6px', fontSize: 11 }}
                        onClick={() => setRadarSort(sk)}
                      >
                        {slbl}
                      </button>
                    ))}
                  </div>
                </div>

                {filtered.length === 0 ? (
                  <div className="muted" style={{ padding: 26, textAlign: 'center', fontSize: 12.5 }}>
                    {radarLoading ? '正在扫描全市场主力 K 线结构与 MACD/BOLL 形态...' : '当前策略条件暂无命中标的，可切换筛选条件或点击「全市场 +5日演进」观察周期轮动'}
                  </div>
                ) : (
                  <div style={{ overflowX: 'auto' }}>
                    <table className="data-table mono" style={{ fontSize: 11.5, width: '100%', tableLayout: 'auto' }}>
                      <thead>
                        <tr>
                          <th style={{ padding: '6px 6px' }}>标的</th>
                          <th style={{ padding: '6px 5px' }}>现价</th>
                          <th style={{ padding: '6px 5px' }}>主力阶段</th>
                          <th style={{ padding: '6px 6px' }}>高阶剧本 / 今日画线</th>
                          <th style={{ padding: '6px 5px' }}>MACD</th>
                          <th style={{ padding: '6px 5px' }}>BOLL</th>
                          <th style={{ padding: '6px 5px' }}>主力成本/浮盈</th>
                          <th style={{ padding: '6px 5px' }}>工艺</th>
                          <th style={{ padding: '6px 5px', textAlign: 'right' }}>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filtered.map((it) => {
                          const stageColor =
                            it.stage === 'TREND_MARKUP' || it.stage === 'BREAKOUT_RETEST'
                              ? '#cf1322'
                              : it.stage === 'GOLDEN_PIT_SHAKEOUT'
                                ? '#d46b08'
                                : it.stage === 'HIGH_DISTRIBUTION' || it.stage === 'DOWNTREND_REPAIR'
                                  ? '#00875a'
                                  : '#1d4ed8';
                          return (
                            <tr key={it.symbol} style={{ cursor: 'pointer' }} onClick={() => onOpenStock(it.symbol)}>
                              <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>
                                <b>{it.name}</b> <span className="muted">{it.symbol.slice(2)}</span>{' '}
                                <span className="tag-mini tag-board">{CAP_TIER_CN[it.cap_tier] || it.cap_tier}</span>
                              </td>
                              <td style={{ padding: '6px 5px', fontWeight: 700, whiteSpace: 'nowrap' }}>{fmtNum(it.last_price)}</td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                <span
                                  style={{
                                    display: 'inline-block',
                                    padding: '1px 5px',
                                    borderRadius: 4,
                                    fontSize: 10.5,
                                    fontWeight: 700,
                                    color: stageColor,
                                    background: `${stageColor}14`,
                                    border: `1px solid ${stageColor}33`,
                                  }}
                                >
                                  {it.stage_cn} {it.day_in_stage}/{it.stage_duration}d
                                </span>
                              </td>
                              <td style={{ padding: '6px 6px', fontFamily: '-apple-system, "Microsoft YaHei", sans-serif', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                <span style={{ fontWeight: it.active_setup !== 'NONE' ? 700 : 500, color: it.active_setup !== 'NONE' ? '#6d28d9' : '#333' }}>
                                  {it.active_setup !== 'NONE' ? `🎯 ${it.active_setup_cn}` : it.today_script_cn}
                                </span>
                                {it.closing_defense_ma > 0 && (
                                  <span className="muted" style={{ fontSize: 10, marginLeft: 4 }}>
                                    护¥{it.closing_defense_ma.toFixed(2)}
                                  </span>
                                )}
                              </td>
                              <td style={{ padding: '6px 5px', fontFamily: '-apple-system, "Microsoft YaHei", sans-serif', fontWeight: 600, whiteSpace: 'nowrap' }}>
                                {macdLabel(it.macd_signal)}
                              </td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap', color: it.boll_bandwidth_pct > 0 && it.boll_bandwidth_pct <= 10.5 ? '#d4380d' : '#444', fontWeight: it.boll_bandwidth_pct <= 10.5 ? 700 : 500 }}>
                                {it.boll_bandwidth_pct > 0 ? `${it.boll_bandwidth_pct.toFixed(1)}%` : '--'}
                              </td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                ¥{it.main_force_cost.toFixed(2)}{' '}
                                <span className={it.main_force_pnl_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                                  {it.main_force_pnl_pct >= 0 ? '+' : ''}{it.main_force_pnl_pct.toFixed(1)}%
                                </span>
                              </td>
                              <td style={{ padding: '6px 5px', fontWeight: 700, whiteSpace: 'nowrap', color: it.kline_craftsmanship_score >= 90 ? '#cf1322' : '#1677ff' }}>
                                {it.kline_craftsmanship_score.toFixed(1)}
                              </td>
                              <td style={{ padding: '6px 5px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                <button
                                  className="toolbar-btn"
                                  style={{ padding: '2px 7px', fontSize: 11 }}
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    onOpenStock(it.symbol);
                                  }}
                                >
                                  看日K
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            );
          })()}
        </div>
      </div>
    </div>
  );
};
