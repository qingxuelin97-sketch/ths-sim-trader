import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Award,
  FastForward,
  Flame,
  Gauge,
  Radio,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Video,
  Wrench,
  X,
} from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  AccountTcaResponse,
  AlphaRankResponse,
  AuditEventRecord,
  BasketOrderResponse,
  CircuitBreakerStatusResponse,
  ComplianceReportResponse,
  CorporateActionPreviewResponse,
  CorrelationFidelityResponse,
  CorrelationMatrixResponse,
  EmotionCycleResponse,
  FidelityHistoryResponse,
  ImpactMatrixResponse,
  IntradayRegimeProfileResponse,
  LiveMarketWindResponse,
  LiveOrderbookRadarResponse,
  MarginLiquidationResponse,
  MarketKlineAuditResponse,
  MarketMainlineResponse,
  MarketTacticalScannerResponse,
  OrbScannerResponse,
  OrderbookFidelityResponse,
  PairsAnalyzeResponse,
  PortfolioOptimizeResponse,
  PortfolioStressTestResponse,
  RealismHistoryResponse,
  RealismScorecardResponse,
  RebalanceResponse,
  RecordingSessionSummary,
  RecordingStatusResponse,
  RrgResponse,
  SecurityStatusResponse,
  ShortlineRadarResponse,
  SimCalibrationReportResponse,
  StreakLadderResponse,
  StylizedFactsResponse,
  SubAccountsListResponse,
  SurveillanceStatusResponse,
  SystemMetricsResponse,
  TapeFidelityResponse,
  TradingJournalResponse,
  WebhookDeliveryRecord,
  WebhookRecord,
} from '../types';

export type ProLabTab = 'kline-audit' | 'realism' | 'radar' | 'risk' | 'replay' | 'quant';

export type ProLabQuantSub = 'alpha' | 'rrg' | 'orb' | 'pairs' | 'streak' | 'journal' | 'optimizer' | 'corrmat';

const PRO_TIER_CN: Record<string, string> = {
  MEGA: '大盘',
  MID: '中盘',
  SMALL: '小盘',
  MICRO: '微盘',
};

const PRO_BOARD_CN: Record<string, string> = {
  MAIN: '主板',
  CHINEXT: '创业板',
  STAR: '科创板',
  BSE: '北交所',
  ST: 'ST风险',
};

const PRO_SEV_CN: Record<string, string> = {
  INFO: '信息',
  WARN: '警告',
  CRITICAL: '严重',
};

const PRO_AUDIT_EVENT_CN: Record<string, string> = {
  ORDER_SUBMITTED: '委托提交',
  ORDER_FILLED: '委托成交',
  ORDER_REJECTED: '委托拒单',
  ORDER_CANCELED: '委托撤单',
  RISK_BREACH: '风控护栏拦截',
  STP_TRIGGERED: '自成交防范',
  STP_PREVENTED: '自成交防范',
  ALERT_TRIGGERED: '预警触发',
  CIRCUIT_BREAKER_TRIPPED: '风控熔断触发',
  CIRCUIT_BREAKER_UPDATED: '熔断护栏更新',
  MARGIN_LIQUIDATION: '两融强平执行',
  MARGIN_WARNING: '两融担保预警',
  SHORT_SELL_EXECUTED: '融券卖出成交',
  BUY_TO_COVER_EXECUTED: '买券还券平仓',
  EXCHANGE_SURVEILLANCE: '交易所异常监控',
  SURVEILLANCE_ALERT: '交易所异常监控',
  PORTFOLIO_REBALANCED: '组合再平衡',
  SIM_CATALYST_INJECTED: '突发催化剂注入',
  LIVE_CALIBRATION_SYNC: '实盘DNA同步',
  CORPORATE_ACTION: '分红除权处理',
  PAIRS_ALGO_TRIGGERED: '配对套利触发',
  BOARD_SNIPER_FIRED: '打板抢筹触发',
};

const PRO_TCA_SOURCE_CN: Record<string, string> = {
  HUMAN: '人工下单',
  API: '模型API',
  TWAP: 'TWAP算法',
  VWAP: 'VWAP算法',
  POV: 'POV跟量',
  ALGO: '算法拆单',
  BOT: 'AI竞技场',
  ARENA: 'AI竞技场',
  SNIPER: '打板抢筹',
  PAIRS: '配对套利',
  OCO: 'OCO止盈止损',
  CONDITIONAL: '条件单',
};

interface Props {
  initialTab?: ProLabTab;
  initialQuantSub?: ProLabQuantSub;
  activeSymbol: string;
  activeStockName: string;
  onSelectSymbol: (sym: string) => void;
  onSimulateDaysDone: (days: number, tradingDayAfter: number, summary: string) => void;
  onNotify: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onClose: () => void;
}

const GRADE_COLOR: Record<string, string> = {
  S: '#ff2436',
  A: '#fa541c',
  B: '#1677ff',
  C: '#d46b08',
  D: '#666',
};

export const ProLabModal: React.FC<Props> = ({
  initialTab = 'kline-audit',
  initialQuantSub,
  activeSymbol,
  activeStockName,
  onSelectSymbol,
  onSimulateDaysDone,
  onNotify,
  onClose,
}) => {
  const [tab, setTab] = useState<ProLabTab>(initialTab);
  const [loading, setLoading] = useState(false);

  // Tab 1: Market K-Line Audit & Mainline Rotation
  const [audit, setAudit] = useState<MarketKlineAuditResponse | null>(null);
  const [mainline, setMainline] = useState<MarketMainlineResponse | null>(null);
  const [simBusy, setSimBusy] = useState<number | null>(null);
  const [stageFilter, setStageFilter] = useState<string>('ALL');
  const [maFilter, setMaFilter] = useState<string>('ALL');
  const [auditSetupOnly, setAuditSetupOnly] = useState<boolean>(false);
  const [auditSearch, setAuditSearch] = useState<string>('');
  const [directingSym, setDirectingSym] = useState<string | null>(null);

  // Tab 2: 6-Pillar Realism Scorecard, Auto-Heal, L2, Tape, Stylized Facts, PCA Corr & Intraday Regime
  const [scorecard, setScorecard] = useState<RealismScorecardResponse | null>(null);
  const [history, setHistory] = useState<RealismHistoryResponse | null>(null);
  const [obFidelity, setObFidelity] = useState<OrderbookFidelityResponse | null>(null);
  const [tapeFidelity, setTapeFidelity] = useState<TapeFidelityResponse | null>(null);
  const [stylizedFacts, setStylizedFacts] = useState<StylizedFactsResponse | null>(null);
  const [corrFidelity, setCorrFidelity] = useState<CorrelationFidelityResponse | null>(null);
  const [regimeProfile, setRegimeProfile] = useState<IntradayRegimeProfileResponse | null>(null);
  const [liveWind, setLiveWind] = useState<LiveMarketWindResponse | null>(null);
  const [liveRadar, setLiveRadar] = useState<LiveOrderbookRadarResponse | null>(null);
  const [calibReport, setCalibReport] = useState<SimCalibrationReportResponse | null>(null);
  const [fidHist, setFidHist] = useState<FidelityHistoryResponse | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [healing, setHealing] = useState(false);
  const [healingSym, setHealingSym] = useState<string | null>(null);
  const [realismSub, setRealismSub] = useState<'pillars' | 'l2' | 'tape' | 'facts' | 'corr' | 'regime' | 'live_radar' | 'calib' | 'history'>('pillars');
  const [histHoverIdx, setHistHoverIdx] = useState<number | null>(null);
  const [histShowPillars, setHistShowPillars] = useState<boolean>(false);
  const [corrPairMode, setCorrPairMode] = useState<'pos' | 'seesaw'>('pos');
  const [liveRadarFilter, setLiveRadarFilter] = useState<'ALL' | 'BULL' | 'BEAR' | 'STRONG'>('ALL');
  const [calibTierFilter, setCalibTierFilter] = useState<'ALL' | 'MEGA' | 'MID' | 'SMALL' | 'MICRO'>('ALL');

  // Tab 3: Shortline Radar, Emotion Cycle, Tactical Scanner & Impact Matrix
  const [radar, setRadar] = useState<ShortlineRadarResponse | null>(null);
  const [emotion, setEmotion] = useState<EmotionCycleResponse | null>(null);
  const [tacticalScan, setTacticalScan] = useState<MarketTacticalScannerResponse | null>(null);
  const [scanFilter, setScanFilter] = useState<'ALL' | 'DIV' | 'WALL' | 'MARGIN'>('ALL');
  const [impactMatrix, setImpactMatrix] = useState<ImpactMatrixResponse | null>(null);
  const [impactOrderWan, setImpactOrderWan] = useState('100');
  const [impactTierFilter, setImpactTierFilter] = useState<'ALL' | 'MICRO' | 'SMALL' | 'MID' | 'MEGA'>('ALL');
  const [impactBusy, setImpactBusy] = useState(false);

  // Tab 4: Surveillance, Stress Test, Circuit Breaker, TCA, Sub-Accounts, Compliance & Audit Stream
  const [surv, setSurv] = useState<SurveillanceStatusResponse | null>(null);
  const [stress, setStress] = useState<PortfolioStressTestResponse | null>(null);
  const [customShockPct, setCustomShockPct] = useState<number>(-8.5);
  const [stressBusy, setStressBusy] = useState<boolean>(false);
  const [tca, setTca] = useState<AccountTcaResponse | null>(null);
  const [tcaAttrTab, setTcaAttrTab] = useState<'symbol' | 'source'>('symbol');
  const [breaker, setBreaker] = useState<CircuitBreakerStatusResponse | null>(null);
  const [subAccounts, setSubAccounts] = useState<SubAccountsListResponse | null>(null);
  const [newAcctLabel, setNewAcctLabel] = useState('');
  const [newAcctCashWan, setNewAcctCashWan] = useState('100');
  const [compliance, setCompliance] = useState<ComplianceReportResponse | null>(null);
  const [auditEvents, setAuditEvents] = useState<AuditEventRecord[]>([]);
  const [auditSev, setAuditSev] = useState<string>('');
  const [auditQuery, setAuditQuery] = useState<string>('');
  const [liqRes, setLiqRes] = useState<MarginLiquidationResponse | null>(null);
  const [liqBusy, setLiqBusy] = useState(false);

  // Tab 5: Replay Recorder, Live Recorder, Corporate Actions, Webhooks & Engine Telemetry
  const [recStatus, setRecStatus] = useState<RecordingStatusResponse | null>(null);
  const [recSessions, setRecSessions] = useState<RecordingSessionSummary[]>([]);
  const [replaySid, setReplaySid] = useState<string | null>(null);
  const [replayIdx, setReplayIdx] = useState<number>(0);
  const [replayTotal, setReplayTotal] = useState<number>(0);
  const [replayFrame, setReplayFrame] = useState<any | null>(null);
  const [replayPlaying, setReplayPlaying] = useState<boolean>(false);
  const [replaySpeedMs, setReplaySpeedMs] = useState<number>(500);
  const [webhooks, setWebhooks] = useState<WebhookRecord[]>([]);
  const [whDeliveries, setWhDeliveries] = useState<WebhookDeliveryRecord[]>([]);
  const [sysMetrics, setSysMetrics] = useState<SystemMetricsResponse | null>(null);
  const [secStatus, setSecStatus] = useState<SecurityStatusResponse | null>(null);
  const [newWhUrl, setNewWhUrl] = useState('');
  const [newWhNote, setNewWhNote] = useState('');
  const [corpCash, setCorpCash] = useState('10');
  const [corpBonus, setCorpBonus] = useState('0');
  const [corpPeriod, setCorpPeriod] = useState<'UNDER_1M' | '1M_TO_1Y' | 'OVER_1Y'>('1M_TO_1Y');
  const [corpPreview, setCorpPreview] = useState<CorporateActionPreviewResponse | null>(null);

  // Tab 6: Quant Research Lab (Alpha Rank / RRG / ORB / Pairs / Streak Ladder / FIFO Journal / Markowitz Optimizer / Corr Matrix)
  const [quantSub, setQuantSub] = useState<ProLabQuantSub>(initialQuantSub || 'alpha');
  const [corrMat, setCorrMat] = useState<CorrelationMatrixResponse | null>(null);
  const [optObj, setOptObj] = useState<'RISK_PARITY' | 'MAX_SHARPE' | 'MIN_VOLATILITY' | 'MAX_DIVERSIFICATION'>('RISK_PARITY');
  const [optData, setOptData] = useState<PortfolioOptimizeResponse | null>(null);
  const [frontierHoverIdx, setFrontierHoverIdx] = useState<number | null>(null);
  const [basketBudgetWan, setBasketBudgetWan] = useState('50');
  const [basketRes, setBasketRes] = useState<BasketOrderResponse | null>(null);
  const [rebalancePreview, setRebalancePreview] = useState<{
    title: string;
    targetWeights: Record<string, number>;
    liquidateUnlisted: boolean;
    res: RebalanceResponse;
  } | null>(null);
  const [rebalanceBusy, setRebalanceBusy] = useState(false);
  const [alphaPreset, setAlphaPreset] = useState<'BALANCED_ALPHA' | 'MOMENTUM_LEADER' | 'LOW_VOL_DEFENSIVE' | 'MICROSTRUCTURE_FLOW'>('BALANCED_ALPHA');
  const [alphaData, setAlphaData] = useState<AlphaRankResponse | null>(null);
  const [rrgData, setRrgData] = useState<RrgResponse | null>(null);
  const [rrgHoverSym, setRrgHoverSym] = useState<string | null>(null);
  const [rrgQuadFilter, setRrgQuadFilter] = useState<'ALL' | 'LEADING' | 'WEAKENING' | 'LAGGING' | 'IMPROVING'>('ALL');
  const [orbData, setOrbData] = useState<OrbScannerResponse | null>(null);
  const [orbFilter, setOrbFilter] = useState<'ALL' | 'BREAKOUT' | 'BREAKDOWN' | 'RECLAIM'>('ALL');
  const [streakData, setStreakData] = useState<StreakLadderResponse | null>(null);
  const [journalData, setJournalData] = useState<TradingJournalResponse | null>(null);
  const [journalFilter, setJournalFilter] = useState<'ALL' | 'WIN' | 'LOSS'>('ALL');
  const [journalHoverIdx, setJournalHoverIdx] = useState<number | null>(null);
  const [pairSymA, setPairSymA] = useState('sh600519');
  const [pairSymB, setPairSymB] = useState('sz000858');
  const [pairsData, setPairsData] = useState<PairsAnalyzeResponse | null>(null);
  const [pairsBusy, setPairsBusy] = useState(false);
  const [hoveredPairIdx, setHoveredPairIdx] = useState<number | null>(null);
  const [hoveredCorrPair, setHoveredCorrPair] = useState<{ a: string; b: string; corr: number } | null>(null);
  const [pairOp, setPairOp] = useState<'LTE' | 'GTE'>('LTE');
  const [pairRatioStr, setPairRatioStr] = useState('10.0');
  const [pairAction, setPairAction] = useState<'BUY_A_SELL_B' | 'SELL_A_BUY_B' | 'BUY_A_ONLY' | 'BUY_B_ONLY'>('BUY_A_SELL_B');
  const [pairQtyA, setPairQtyA] = useState('100');
  const [pairQtyB, setPairQtyB] = useState('1000');

  const isStarSym = (sym: string) => {
    const s = sym.trim().toLowerCase();
    return s.startsWith('sh688') || s.startsWith('sh689') || s.startsWith('688') || s.startsWith('689');
  };

  const fmtSharesBySym = (sym: string, qty: number) => {
    if (qty <= 0) return '0股';
    return isStarSym(sym) || qty % 100 !== 0 ? `${qty}股` : `${qty / 100}手`;
  };

  const runRebalancePreview = async (
    title: string,
    targetWeights: Record<string, number>,
    liquidateUnlisted = false,
  ) => {
    setRebalanceBusy(true);
    try {
      const res = await api.rebalancePortfolio(targetWeights, true, {
        weighting_mode: 'CUSTOM',
        liquidate_unlisted: liquidateUnlisted,
      });
      setRebalancePreview({ title, targetWeights, liquidateUnlisted, res });
      const activeLegs = res.legs.filter((l) => l.action !== 'HOLD').length;
      onNotify(
        `${title} 预演完成（${res.weighting_mode}）：计划 ${activeLegs} 笔（先卖 ${fmtMoney(res.total_sell_rmb)} / 后买 ${fmtMoney(res.total_buy_rmb)}）`,
        'ok',
      );
    } catch (e: any) {
      onNotify(`${title} 调仓预演失败：${e?.message || e}`, 'err');
    } finally {
      setRebalanceBusy(false);
    }
  };

  const executeRebalancePreview = async () => {
    if (!rebalancePreview) return;
    setRebalanceBusy(true);
    try {
      const res = await api.rebalancePortfolio(rebalancePreview.targetWeights, false, {
        weighting_mode: 'CUSTOM',
        liquidate_unlisted: rebalancePreview.liquidateUnlisted,
      });
      setRebalancePreview((prev) => (prev ? { ...prev, res } : null));
      onNotify(
        `${rebalancePreview.title} 已执行：成交 ${res.executed_legs} 笔（卖 ${fmtMoney(res.total_sell_rmb)} / 买 ${fmtMoney(res.total_buy_rmb)}）`,
        res.executed_legs > 0 ? 'ok' : 'warn',
      );
    } catch (e: any) {
      onNotify(`调仓执行失败：${e?.message || e}`, 'err');
    } finally {
      setRebalanceBusy(false);
    }
  };

  const jumpToPairsAnalysis = async (sa: string, sb: string) => {
    const a = sa.trim();
    const b = sb.trim();
    if (!a || !b || a === b) return;
    setPairSymA(a);
    setPairSymB(b);
    // Enforce SSE STAR >=200 share minimum when switching to STAR pairs (e.g. 中芯×寒武纪)
    setPairQtyA((prev) => {
      const n = parseInt(prev, 10) || 100;
      return isStarSym(a) ? String(Math.max(200, n)) : String(Math.max(100, Math.round(n / 100) * 100));
    });
    setPairQtyB((prev) => {
      const n = parseInt(prev, 10) || 100;
      return isStarSym(b) ? String(Math.max(200, n)) : String(Math.max(100, Math.round(n / 100) * 100));
    });
    setQuantSub('pairs');
    setHoveredPairIdx(null);
    setPairsBusy(true);
    try {
      const res = await api.analyzePairs(a, b, 60);
      setPairsData(res);
      const lastPt = res.series && res.series.length > 0 ? res.series[res.series.length - 1] : null;
      if (lastPt && lastPt.price_b > 0) {
        setPairRatioStr((lastPt.price_a / lastPt.price_b).toFixed(2));
      }
      onNotify(`已完成 ${res.name_a} × ${res.name_b} 协整配对诊断 (r=${res.pearson_corr.toFixed(2)}, Z=${res.current_zscore.toFixed(2)})`, 'ok');
    } catch (e: any) {
      onNotify(`配对分析失败：${e?.message || e}`, 'err');
    } finally {
      setPairsBusy(false);
    }
  };

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    if (initialQuantSub) setQuantSub(initialQuantSub);
  }, [initialQuantSub]);

  useEffect(() => {
    if (!open || tab !== 'replay' || !replayPlaying || !replaySid) return;
    if (replayTotal <= 1 || replayIdx >= replayTotal - 1) {
      setReplayPlaying(false);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const nextIdx = Math.min(replayTotal - 1, replayIdx + 1);
        const r = await api.stepReplaySession(replaySid, nextIdx);
        setReplayIdx(nextIdx);
        setReplayTotal(r.total_frames ?? replayTotal);
        if (r.frame) setReplayFrame(r.frame);
        if (nextIdx >= (r.total_frames ?? replayTotal) - 1) {
          setReplayPlaying(false);
        }
      } catch {
        setReplayPlaying(false);
      }
    }, replaySpeedMs);
    return () => window.clearTimeout(timer);
  }, [open, tab, replayPlaying, replaySid, replayIdx, replayTotal, replaySpeedMs]);

  const seekReplayFrame = async (sid: string, idx: number, knownTotal?: number) => {
    try {
      const clamped = Math.max(0, knownTotal ? Math.min(knownTotal - 1, idx) : idx);
      const r = await api.stepReplaySession(sid, clamped);
      setReplaySid(sid);
      setReplayIdx(Math.max(0, (r.cursor ?? clamped + 1) - 1));
      setReplayTotal(r.total_frames ?? knownTotal ?? 1);
      setReplayFrame(r.frame ?? null);
    } catch (e: any) {
      onNotify(`回放加载失败：${e?.message || e}`, 'err');
      setReplayPlaying(false);
    }
  };

  const loadTab = useCallback(
    async (targetTab: ProLabTab, forceLive = false) => {
      setLoading(true);
      try {
        if (targetTab === 'kline-audit') {
          const [a, m] = await Promise.all([api.getMarketKlineAudit(), api.getMainlineRotation()]);
          setAudit(a);
          setMainline(m);
        } else if (targetTab === 'realism') {
          const [sc, hist, ob, tp, sf, cf, rp, lw, lr, crp, fh] = await Promise.all([
            api.getRealismScorecard(forceLive),
            api.getRealismHistory(false),
            api.getOrderbookFidelity(forceLive),
            api.getTapeFidelity(forceLive),
            api.getStylizedFacts(forceLive),
            api.getCorrelationFidelity(forceLive),
            api.getIntradayRegimeProfile(forceLive),
            api.getLiveWind().catch(() => null),
            api.getLiveOrderbookRadar(15).catch(() => null),
            api.getCalibrationReport().catch(() => null),
            api.getFidelityHistory().catch(() => null),
          ]);
          setScorecard(sc);
          setHistory(hist);
          setObFidelity(ob);
          setTapeFidelity(tp);
          setStylizedFacts(sf);
          setCorrFidelity(cf);
          setRegimeProfile(rp);
          setLiveWind(lw);
          setLiveRadar(lr);
          setCalibReport(crp);
          setFidHist(fh);
        } else if (targetTab === 'radar') {
          const [rd, em, sc] = await Promise.all([
            api.getShortlineRadar(undefined, 80),
            api.getEmotionCycle(),
            api.getMarketTacticalScanner(60),
          ]);
          setRadar(rd);
          setEmotion(em);
          setTacticalScan(sc);
          if (!impactMatrix) {
            const mx = await api.computeImpactMatrix(1_000_000, false);
            setImpactMatrix(mx);
          }
        } else if (targetTab === 'risk') {
          const [s, st, tc, cb, sa, cr, ae] = await Promise.all([
            api.getSurveillance(),
            api.runStressTest(),
            api.getAccountTca(),
            api.getCircuitBreaker(),
            api.getSubAccountsLeaderboard(),
            api.getComplianceReport(),
            api.listAuditEvents(40, auditSev || undefined),
          ]);
          setSurv(s);
          setStress(st);
          setTca(tc);
          setBreaker(cb);
          setSubAccounts(sa);
          setCompliance(cr);
          setAuditEvents(ae.events || []);
        } else if (targetTab === 'replay') {
          const [st, ls, wh, dl, mt, sec] = await Promise.all([
            api.getReplayStatus(),
            api.listReplaySessions(),
            api.listWebhooks().catch(() => ({ webhooks: [] })),
            api.listWebhookDeliveries(20).catch(() => ({ deliveries: [] })),
            api.getSystemMetrics().catch(() => null),
            api.getSecurityStatus().catch(() => null),
          ]);
          setRecStatus(st);
          setRecSessions(ls.sessions || []);
          setWebhooks(wh.webhooks || []);
          setWhDeliveries(dl.deliveries || []);
          setSysMetrics(mt);
          setSecStatus(sec);
        } else if (targetTab === 'quant') {
          const [al, rr, or, sk, jn, po, cm] = await Promise.all([
            api.getAlphaRank(alphaPreset, 5),
            api.getRrg(80),
            api.getOrbScanner(),
            api.getStreakLadder(),
            api.getTradingJournal(),
            api.optimizePortfolio(optObj),
            api.getCorrelationMatrix(60).catch(() => null),
          ]);
          setAlphaData(al);
          setRrgData(rr);
          setOrbData(or);
          setStreakData(sk);
          setJournalData(jn);
          setOptData(po);
          setCorrMat(cm);
        }
      } catch (e: any) {
        onNotify(`读取数据失败：${e?.message || e}`, 'err');
      } finally {
        setLoading(false);
      }
    },
    [impactMatrix, onNotify],
  );

  useEffect(() => {
    loadTab(tab, false);
  }, [tab]);

  const handleSimAll = async (days: number) => {
    setSimBusy(days);
    try {
      const res = await api.simulateDays(days, [], true);
      onSimulateDaysDone(days, res.trading_day_after, res.summary);
      await loadTab('kline-audit', false);
    } catch (e: any) {
      onNotify(`多日推演失败：${e?.message || e}`, 'err');
    } finally {
      setSimBusy(null);
    }
  };

  const handleHealRealism = async () => {
    setHealing(true);
    try {
      const res = await api.healSimRealism();
      setScorecard(res.scorecard_after);
      const hist = await api.getRealismHistory(false);
      setHistory(hist);
      await loadTab('realism', false);
      onNotify(
        `闭环自愈完成：拟真度 ${res.score_before.toFixed(1)} → ${res.score_after.toFixed(1)} 分 (${res.scorecard_after.grade}级)`,
        'ok',
      );
    } catch (e: any) {
      onNotify(`一键自愈失败：${e?.message || e}`, 'err');
    } finally {
      setHealing(false);
    }
  };

  const handleHealSingleStock = async (sym: string, name: string) => {
    setHealingSym(sym);
    try {
      await api.healSingleStockRealism(sym);
      await loadTab('realism', false);
      onNotify(`已用最新实盘盘口与逐笔 DNA 单独重校准「${name}」`, 'ok');
    } catch (e: any) {
      onNotify(`单股校准失败：${e?.message || e}`, 'err');
    } finally {
      setHealingSym(null);
    }
  };

  const handleRunWatchdog = async () => {
    setHealing(true);
    try {
      const hist = await api.getRealismHistory(true);
      setHistory(hist);
      const sc = await api.getRealismScorecard(false);
      setScorecard(sc);
      onNotify(`后台漂移巡检完成：最新综合拟真度 ${hist.latest_overall_score.toFixed(1)} 分`, 'ok');
    } catch (e: any) {
      onNotify(`巡检失败：${e?.message || e}`, 'err');
    } finally {
      setHealing(false);
    }
  };

  const handleRunImpactMatrix = async (overrideWan?: number) => {
    const wanVal = overrideWan !== undefined ? overrideWan : (parseFloat(impactOrderWan) || 100);
    if (overrideWan !== undefined) setImpactOrderWan(String(overrideWan));
    const rmb = Math.max(50_000, wanVal * 10_000);
    setImpactBusy(true);
    try {
      const mx = await api.computeImpactMatrix(rmb, false);
      setImpactMatrix(mx);
      onNotify(`已测算跨盘股 ¥${(rmb / 10000).toFixed(0)}万 大单真实冲击矩阵 (${mx.rows.length}只)`, 'ok');
    } catch (e: any) {
      onNotify(`测算失败：${e?.message || e}`, 'err');
    } finally {
      setImpactBusy(false);
    }
  };

  useEffect(() => {
    if (tab !== 'replay') return;
    let alive = true;
    const t = window.setTimeout(() => {
      api
        .previewCorporateAction({
          symbol: activeSymbol,
          cash_per_10_shares: Math.max(0, parseFloat(corpCash) || 0),
          bonus_per_10_shares: Math.max(0, parseFloat(corpBonus) || 0),
          holding_period: corpPeriod,
        })
        .then((res) => {
          if (alive) setCorpPreview(res);
        })
        .catch(() => {
          if (alive) setCorpPreview(null);
        });
    }, 120);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [tab, activeSymbol, corpCash, corpBonus, corpPeriod]);

  const handleApplyCorpAction = async () => {
    try {
      const res = await api.applyCorporateAction({
        symbol: activeSymbol,
        cash_per_10_shares: parseFloat(corpCash) || 0,
        bonus_per_10_shares: parseFloat(corpBonus) || 0,
        holding_period: corpPeriod,
      });
      onNotify(res.note || res.message || `已执行 ${activeStockName} 除权除息结算`, 'ok');
    } catch (e: any) {
      onNotify(`除权除息失败：${e?.message || e}`, 'err');
    }
  };

  const handleDirectStockStage = async (sym: string, stockName: string, nextStage: string) => {
    setDirectingSym(sym);
    try {
      const updated = await api.setKlineCampaignStage(sym, nextStage);
      setAudit((prev) => {
        if (!prev) return prev;
        const nextItems = prev.items.map((x) => (x.symbol === sym ? updated : x));
        const nextStageDist: Record<string, number> = {};
        const nextMaDist: Record<string, number> = {};
        for (const x of nextItems) {
          nextStageDist[x.stage] = (nextStageDist[x.stage] || 0) + 1;
          nextMaDist[x.ma_alignment] = (nextMaDist[x.ma_alignment] || 0) + 1;
        }
        return {
          ...prev,
          items: nextItems,
          stage_distribution: nextStageDist,
          ma_alignment_distribution: nextMaDist,
          active_setups_count: nextItems.filter((x) => x.active_setup !== 'NONE').length,
        };
      });
      onNotify(`🎬 主力导演台：${stockName} 已切至【${updated.stage_cn}】（今日剧本：${updated.today_script_cn}）`, 'ok');
    } catch (e: any) {
      onNotify(`切换阶段失败：${e?.message || e}`, 'err');
    } finally {
      setDirectingSym(null);
    }
  };

  const filteredAuditItems =
    audit?.items.filter((it) => {
      if (stageFilter !== 'ALL' && it.stage !== stageFilter) return false;
      if (maFilter !== 'ALL' && it.ma_alignment !== maFilter) return false;
      if (auditSetupOnly && it.active_setup === 'NONE') return false;
      const q = auditSearch.trim().toLowerCase();
      if (q) {
        const hay = `${it.name} ${it.symbol} ${it.stage_cn} ${it.active_setup_cn} ${it.board}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    }) || [];

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.48)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 320,
      }}
      onClick={onClose}
    >
      <div
        style={{
          width: 1120,
          maxWidth: '96vw',
          height: '88vh',
          background: '#ffffff',
          borderRadius: 12,
          border: '1px solid #e5e7eb',
          boxShadow: '0 22px 60px rgba(0,0,0,0.24)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Modal Header */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: '12px 18px',
            borderBottom: '1px solid #eceef2',
            background: '#fafbfc',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Flame size={19} color="#ff2436" />
            <b style={{ fontSize: 16, color: '#1f1f1f' }}>同花顺拟真盘 · 主力 / 实盘拟真 / 监管 专业控制台</b>
            <span className="muted" style={{ fontSize: 12 }}>
              全后端核心引擎可视化直达入口
            </span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button
              className="ctrl-btn"
              style={{ height: 28 }}
              onClick={() => loadTab(tab, tab === 'realism')}
              disabled={loading}
            >
              <RefreshCw size={12} className={loading ? 'spin' : ''} />
              {loading ? '刷新中...' : tab === 'realism' ? '拉取实盘对照' : '刷新数据'}
            </button>
            <button className="drawer-close-btn" onClick={onClose}>
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div
          style={{
            display: 'flex',
            gap: 6,
            padding: '8px 18px',
            borderBottom: '1px solid #f0f0f0',
            background: '#fff',
            flexWrap: 'wrap',
          }}
        >
          {[
            { id: 'kline-audit' as ProLabTab, icon: <Award size={14} />, label: `${audit ? `${audit.symbols_count}股` : '全市场'}主力K线审计 & 主线轮动` },
            { id: 'realism' as ProLabTab, icon: <Gauge size={14} />, label: '6支柱实盘拟真评分 & 一键自愈' },
            { id: 'radar' as ProLabTab, icon: <Radio size={14} />, label: '短线精灵 · 情绪周期 · ¥100万冲击矩阵' },
            { id: 'risk' as ProLabTab, icon: <ShieldAlert size={14} />, label: '交易所监管 · 组合压测 · TCA归因' },
            { id: 'quant' as ProLabTab, icon: <Sparkles size={14} />, label: '量化投研 (Alpha/RRG/配对/ORB/连板/复盘)' },
            { id: 'replay' as ProLabTab, icon: <Video size={14} />, label: '盘口录制回放 & 除权除息演练' },
          ].map((item) => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                height: 32,
                padding: '0 13px',
                borderRadius: 6,
                border: tab === item.id ? '1px solid #ff2436' : '1px solid #e5e7eb',
                background: tab === item.id ? '#fff1f0' : '#ffffff',
                color: tab === item.id ? '#ff2436' : '#333',
                fontWeight: tab === item.id ? 700 : 500,
                fontSize: 12.5,
                cursor: 'pointer',
              }}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>

        {/* Body Content */}
        <div style={{ flex: 1, overflowY: 'auto', padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* ==================== TAB 1: MARKET K-LINE AUDIT & MAINLINE ROTATION ==================== */}
          {tab === 'kline-audit' && (
            <>
              {/* Mainline Banner + Multi-Day Simulation Buttons */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: '1.5fr 1fr',
                  gap: 12,
                }}
              >
                <div style={{ border: '1px solid #ffe0db', background: '#fffaf8', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <b style={{ fontSize: 14, color: '#cf1322' }}>
                      🔥 当前 A 股领涨主线：{mainline?.active_mainline_sector || '--'}
                    </b>
                    <span className="tag-mini" style={{ background: '#ff2436', color: '#fff', fontWeight: 700 }}>
                      {mainline?.mainline_phase_cn || '--'} (第{mainline?.day_in_theme || 1}/{mainline?.theme_duration || 5}日)
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: '#444', lineHeight: 1.6 }}>
                    <div>
                      领涨龙头：
                      {mainline?.mainline_leader_symbol ? (
                        <button
                          style={{
                            border: 'none',
                            background: '#fff1f0',
                            color: '#ff2436',
                            fontWeight: 700,
                            padding: '1px 7px',
                            borderRadius: 4,
                            cursor: 'pointer',
                            marginLeft: 4,
                          }}
                          onClick={() => {
                            onSelectSymbol(mainline.mainline_leader_symbol);
                            onClose();
                          }}
                        >
                          {mainline.mainline_leader_name || mainline.mainline_leader_symbol} ({mainline.mainline_leader_symbol.slice(2)}) 点击看K线 →
                        </button>
                      ) : (
                        '--'
                      )}
                      <span style={{ marginLeft: 12, color: '#666' }}>
                        防御跷跷板板块：<b>{mainline?.defensive_counter_sector || '--'}</b>
                      </span>
                    </div>
                    <div className="muted" style={{ fontSize: 11.5, marginTop: 3 }}>
                      {mainline?.summary}
                    </div>
                  </div>
                </div>

                <div style={{ border: '1px solid #eaeaea', background: '#fafafa', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                    <b style={{ fontSize: 13.5 }}>全市场同步多日推演</b>
                    <span className="mono" style={{ fontSize: 12 }}>
                      平均做盘工艺 <b className="up">{audit?.avg_kline_craftsmanship_score.toFixed(1) || '--'}</b>/100
                    </span>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6 }}>
                    {[5, 10, 20, 30].map((d) => (
                      <button
                        key={d}
                        className={`ctrl-btn ${d === 10 || d === 20 ? 'danger' : ''}`}
                        style={{ justifyContent: 'center', height: 32, fontWeight: 700 }}
                        disabled={simBusy !== null}
                        onClick={() => handleSimAll(d)}
                      >
                        <FastForward size={12} />
                        {simBusy === d ? '推演中' : `+${d}日`}
                      </button>
                    ))}
                  </div>
                  <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
                    点击任意行立即跳转至该股 K 线图表，验证多日主力画线、MA5/10/20 与 5/15/30/60 分连续线。
                  </div>
                </div>
              </div>

              {/* 6-Stage Main-Force Lifecycle Stacked Pipeline + Interactive Cards & Filters */}
              {audit && (() => {
                const STAGE_META: Array<{ key: string; label: string; short: string; color: string; bg: string; border: string }> = [
                  { key: 'BOX_ACCUMULATION', label: '箱体缩量吸筹', short: '箱体吸筹', color: '#1677ff', bg: '#f0f7ff', border: '#bae0ff' },
                  { key: 'GOLDEN_PIT_SHAKEOUT', label: '破位黄金坑洗盘', short: '黄金坑', color: '#d46b08', bg: '#fffbe6', border: '#ffe58f' },
                  { key: 'BREAKOUT_RETEST', label: '放量突破回踩', short: '突破回踩', color: '#722ed1', bg: '#f9f0ff', border: '#d3adf7' },
                  { key: 'TREND_MARKUP', label: '沿均线主升画线', short: '主升画线', color: '#cf1322', bg: '#fff1f0', border: '#ffa39e' },
                  { key: 'HIGH_DISTRIBUTION', label: '高位滞涨派发', short: '高位派发', color: '#c41d7f', bg: '#fff0f6', border: '#ffadd2' },
                  { key: 'DOWNTREND_REPAIR', label: '阴跌筑底修复', short: '下跌修复', color: '#009c67', bg: '#f6ffed', border: '#b7eb8f' },
                ];
                const MA_LABELS: Array<{ key: string; label: string; color: string }> = [
                  { key: 'BULL_ALIGNED', label: '多头排列', color: '#cf1322' },
                  { key: 'CONVERGING', label: '均线粘合', color: '#722ed1' },
                  { key: 'MIXED', label: '震荡交织', color: '#475569' },
                  { key: 'BEAR_ALIGNED', label: '空头排列', color: '#009c67' },
                ];
                const totalN = Math.max(1, audit.symbols_count);
                const maDist = audit.ma_alignment_distribution || {};
                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: '10px 12px', background: '#ffffff' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 7 }}>
                      <b style={{ fontSize: 12.5, color: '#1e293b' }}>
                        🎬 全市场 {audit.symbols_count} 股主力操盘生命周期分布（威科夫 6 阶段 · 点击阶段卡或下方导演下拉框随时调档）
                      </b>
                      <div style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
                        <button
                          className={`q-pill ${stageFilter === 'ALL' && maFilter === 'ALL' && !auditSetupOnly && !auditSearch ? 'active' : ''}`}
                          style={{ fontSize: 11, height: 22 }}
                          onClick={() => {
                            setStageFilter('ALL');
                            setMaFilter('ALL');
                            setAuditSetupOnly(false);
                            setAuditSearch('');
                          }}
                        >
                          重置筛选 ({audit.symbols_count})
                        </button>
                        <button
                          className={`q-pill ${auditSetupOnly ? 'active' : ''}`}
                          style={{ fontSize: 11, height: 22 }}
                          onClick={() => setAuditSetupOnly((v) => !v)}
                        >
                          ✨ 仅看高阶组合剧本 ({audit.active_setups_count})
                        </button>
                      </div>
                    </div>

                    {/* Stacked Proportional 6-Stage Horizontal Pipeline Bar */}
                    <div style={{ display: 'flex', height: 10, borderRadius: 5, overflow: 'hidden', background: '#f1f5f9', marginBottom: 8, gap: 1 }}>
                      {STAGE_META.map((st) => {
                        const cnt = audit.stage_distribution[st.key] || 0;
                        if (cnt <= 0) return null;
                        const pct = (cnt / totalN) * 100;
                        const dim = stageFilter !== 'ALL' && stageFilter !== st.key;
                        return (
                          <div
                            key={st.key}
                            onClick={() => setStageFilter(stageFilter === st.key ? 'ALL' : st.key)}
                            title={`${st.label}: ${cnt} 只 (${pct.toFixed(1)}%) — 点击筛选`}
                            style={{
                              width: `${pct}%`,
                              background: st.color,
                              opacity: dim ? 0.25 : 0.9,
                              cursor: 'pointer',
                              transition: 'opacity 0.15s ease',
                            }}
                          />
                        );
                      })}
                    </div>

                    {/* 6 Interactive Stage Distribution Cards */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(6, minmax(0, 1fr))', gap: 6, marginBottom: 8 }}>
                      {STAGE_META.map((st) => {
                        const cnt = audit.stage_distribution[st.key] || 0;
                        const pct = (cnt / totalN) * 100;
                        const active = stageFilter === st.key;
                        return (
                          <div
                            key={st.key}
                            onClick={() => setStageFilter(active ? 'ALL' : st.key)}
                            style={{
                              border: `1px solid ${active ? st.color : st.border}`,
                              background: st.bg,
                              borderRadius: 6,
                              padding: '5px 7px',
                              cursor: 'pointer',
                              boxShadow: active ? `0 0 0 1px ${st.color}` : 'none',
                            }}
                          >
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                              <span style={{ fontSize: 11, fontWeight: 700, color: st.color }}>{st.short}</span>
                              <b className="mono" style={{ fontSize: 12.5, color: st.color }}>{cnt}</b>
                            </div>
                            <div className="mono" style={{ fontSize: 10, color: '#64748b', marginTop: 1 }}>
                              占比 {pct.toFixed(0)}%
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {/* MA Alignment Breadth Chips + Search Input */}
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
                      <div style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
                        <span className="muted" style={{ fontSize: 11 }}>均线广度：</span>
                        {MA_LABELS.map((m) => {
                          const cnt = maDist[m.key] ?? audit.items.filter((x) => x.ma_alignment === m.key).length;
                          const isAct = maFilter === m.key;
                          return (
                            <button
                              key={m.key}
                              className={`q-pill ${isAct ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 22, padding: '0 7px' }}
                              onClick={() => setMaFilter(isAct ? 'ALL' : m.key)}
                            >
                              <span style={{ color: isAct ? undefined : m.color, fontWeight: 700 }}>{m.label}</span> ({cnt})
                            </button>
                          );
                        })}
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <input
                          className="ticket-input"
                          style={{ width: 176, height: 24, fontSize: 11.5 }}
                          placeholder="搜索股票/代码/画线形态..."
                          value={auditSearch}
                          onChange={(e) => setAuditSearch(e.target.value)}
                        />
                        <span className="mono muted" style={{ fontSize: 11 }}>
                          显示 <b>{filteredAuditItems.length}</b>/{audit.symbols_count}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {/* Full-Pool Craftsmanship & Inline Stage Director Table */}
              <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                      <th style={{ padding: '8px 10px' }}>标的</th>
                      <th style={{ padding: '8px 6px' }}>板块/分层</th>
                      <th style={{ padding: '8px 6px' }}>现价</th>
                      <th style={{ padding: '8px 6px' }}>主力阶段 · 导演调档</th>
                      <th style={{ padding: '8px 6px' }}>均线结构</th>
                      <th style={{ padding: '8px 6px' }}>MACD / BOLL</th>
                      <th style={{ padding: '8px 6px' }}>高阶画线形态</th>
                      <th style={{ padding: '8px 8px', textAlign: 'right' }}>工艺分</th>
                    </tr>
                  </thead>
                  <tbody className="mono">
                    {filteredAuditItems.map((it) => {
                      const maBadge =
                        it.ma_alignment === 'BULL_ALIGNED'
                          ? { txt: '多头排列', bg: '#fff1f0', fg: '#cf1322' }
                          : it.ma_alignment === 'CONVERGING'
                            ? { txt: '均线粘合', bg: '#f9f0ff', fg: '#722ed1' }
                            : it.ma_alignment === 'BEAR_ALIGNED'
                              ? { txt: '空头排列', bg: '#f6ffed', fg: '#009c67' }
                              : { txt: '震荡交织', bg: '#f3f4f6', fg: '#4b5563' };
                      return (
                        <tr
                          key={it.symbol}
                          onClick={() => {
                            onSelectSymbol(it.symbol);
                            onClose();
                          }}
                          style={{
                            borderBottom: '1px solid #f2f2f2',
                            cursor: 'pointer',
                            background: it.symbol === activeSymbol ? '#fff7f7' : '#fff',
                          }}
                        >
                          <td style={{ padding: '7px 10px', whiteSpace: 'nowrap' }}>
                            <b style={{ color: '#222' }}>{it.name}</b>{' '}
                            <span className="muted" style={{ fontSize: 11 }}>{it.symbol.slice(2)}</span>
                          </td>
                          <td style={{ padding: '7px 6px', fontSize: 11, color: '#666', whiteSpace: 'nowrap' }}>
                            {PRO_BOARD_CN[it.board] || it.board} · {PRO_TIER_CN[it.cap_tier] || it.cap_tier}
                          </td>
                          <td style={{ padding: '7px 6px', fontWeight: 700, whiteSpace: 'nowrap' }}>¥{fmtNum(it.last_price)}</td>
                          <td
                            style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}
                            onClick={(e) => e.stopPropagation()}
                            title="直接切换该股主力多日K线操盘剧本，随后点上方 +5日/+10日 即可推演"
                          >
                            <select
                              className="ctrl-select"
                              style={{ height: 24, fontSize: 11, fontWeight: 600, width: 'auto', minWidth: 132 }}
                              value={it.stage}
                              disabled={directingSym === it.symbol}
                              onChange={(e) => handleDirectStockStage(it.symbol, it.name, e.target.value)}
                            >
                              <option value="BOX_ACCUMULATION">箱体吸筹 ({it.stage === 'BOX_ACCUMULATION' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                              <option value="GOLDEN_PIT_SHAKEOUT">黄金坑洗盘 ({it.stage === 'GOLDEN_PIT_SHAKEOUT' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                              <option value="BREAKOUT_RETEST">突破回踩 ({it.stage === 'BREAKOUT_RETEST' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                              <option value="TREND_MARKUP">沿均线主升 ({it.stage === 'TREND_MARKUP' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                              <option value="HIGH_DISTRIBUTION">高位派发 ({it.stage === 'HIGH_DISTRIBUTION' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                              <option value="DOWNTREND_REPAIR">下跌修复 ({it.stage === 'DOWNTREND_REPAIR' ? `D${it.day_in_stage}/${it.stage_duration}` : '切入'})</option>
                            </select>
                          </td>
                          <td style={{ padding: '7px 6px', whiteSpace: 'nowrap' }}>
                            <span style={{ fontSize: 10.5, fontWeight: 700, padding: '2px 6px', borderRadius: 4, background: maBadge.bg, color: maBadge.fg }}>
                              {maBadge.txt}
                            </span>
                          </td>
                          <td style={{ padding: '7px 6px', fontSize: 11, whiteSpace: 'nowrap' }}>
                            <span className={it.macd_hist >= 0 ? 'up' : 'down'}>{it.macd_signal}</span>
                            <span className="muted"> · BW {it.boll_bandwidth_pct.toFixed(1)}%</span>
                          </td>
                          <td style={{ padding: '7px 6px', color: it.active_setup !== 'NONE' ? '#722ed1' : '#64748b', fontWeight: it.active_setup !== 'NONE' ? 700 : 400 }}>
                            {it.active_setup_cn}
                          </td>
                          <td style={{ padding: '7px 8px', textAlign: 'right', fontWeight: 800 }} className="up">
                            {it.kline_craftsmanship_score.toFixed(1)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {/* ==================== TAB 2: 6-PILLAR REALISM SCORECARD & SELF-HEALER ==================== */}
          {tab === 'realism' && (
            <>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  border: '1px solid #eaeaea',
                  borderRadius: 8,
                  padding: 14,
                  background: '#fafbfc',
                  flexWrap: 'wrap',
                  gap: 12,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                  <div
                    className="mono"
                    style={{
                      width: 68,
                      height: 68,
                      borderRadius: 12,
                      background: '#fff',
                      border: `2px solid ${GRADE_COLOR[scorecard?.grade || 'B']}`,
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <span style={{ fontSize: 22, fontWeight: 800, color: GRADE_COLOR[scorecard?.grade || 'B'] }}>
                      {scorecard ? scorecard.overall_score.toFixed(1) : '--'}
                    </span>
                    <span style={{ fontSize: 11, fontWeight: 700, color: GRADE_COLOR[scorecard?.grade || 'B'] }}>
                      {scorecard?.grade || '-'} 级
                    </span>
                  </div>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 700 }}>
                      6 支柱实盘拟真度综合评分卡
                      <span className="muted" style={{ fontSize: 12, fontWeight: 400, marginLeft: 8 }}>
                        评估标的 {scorecard?.symbols_evaluated || 0} 只 · {scorecard?.cst_time}
                      </span>
                    </div>
                    <div style={{ fontSize: 12, color: '#555', marginTop: 4 }}>{scorecard?.summary || '正在计算...'}</div>
                    {history && (
                      <div className="muted mono" style={{ fontSize: 11, marginTop: 3 }}>
                        后台闭环巡检：{history.auto_heal_enabled ? '开启中' : '已关闭'} · 触发阈值 &lt;{history.drift_threshold_score}分 · 累计自动自愈 {history.total_auto_heals} 次 · 会话均分 {history.avg_session_score.toFixed(1)}
                      </div>
                    )}
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    className="ctrl-btn danger"
                    style={{ height: 32, fontWeight: 700 }}
                    disabled={healing}
                    onClick={handleHealRealism}
                  >
                    <Wrench size={13} />
                    {healing ? '标定中...' : '一键实盘自愈对齐'}
                  </button>
                  <button
                    className="ctrl-btn"
                    style={{ height: 32 }}
                    disabled={healing}
                    onClick={handleRunWatchdog}
                  >
                    <Activity size={13} />
                    立即后台漂移巡检
                  </button>
                  {history && (
                    <button
                      className="ctrl-btn"
                      style={{ height: 32 }}
                      onClick={async () => {
                        const res = await api.configureRealismAutoHeal({ enabled: !history.auto_heal_enabled });
                        setHistory(res);
                        onNotify(res.auto_heal_enabled ? '已开启后台自动漂移自愈' : '已暂停后台自动自愈', 'ok');
                      }}
                    >
                      自动自愈：{history.auto_heal_enabled ? '开' : '关'}
                    </button>
                  )}
                </div>
              </div>

              {/* Live Wind Sync & Real-Market DNA Calibration Bar */}
              <div
                className="mono"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  flexWrap: 'wrap',
                  padding: '7px 10px',
                  borderRadius: 7,
                  background: '#f5f9ff',
                  border: '1px solid #bae0ff',
                  fontSize: 11.5,
                }}
              >
                <b style={{ color: '#0958d9' }}>🌊 实盘抄盘与风口同步：</b>
                {liveWind && (
                  <span>
                    风口 <b>{liveWind.market_wind_regime}</b> (指数 {liveWind.index_composite_chg_pct >= 0 ? '+' : ''}{liveWind.index_composite_chg_pct.toFixed(2)}% · 涨停{liveWind.live_limit_up_count}/跌停{liveWind.live_limit_down_count})
                  </span>
                )}
                <button
                  className={`ctrl-btn ${liveWind?.mirror_live_wind ? 'danger' : ''}`}
                  style={{ height: 24, fontSize: 11 }}
                  disabled={syncBusy}
                  onClick={async () => {
                    setSyncBusy(true);
                    try {
                      const res = await api.syncLiveWind({ mirror_live_wind: !(liveWind?.mirror_live_wind ?? true), refresh_now: true });
                      setLiveWind(res);
                      onNotify(res.mirror_live_wind ? '已开启实盘大盘/板块风口实时映射' : '已切换为独立纯仿真风口', 'ok');
                    } catch (e: any) {
                      onNotify(`风口切换失败：${e?.message || e}`, 'err');
                    } finally {
                      setSyncBusy(false);
                    }
                  }}
                >
                  风口映射:{liveWind?.mirror_live_wind ? '开' : '关'}
                </button>
                <button
                  className={`ctrl-btn ${liveWind?.live_shadow_enabled ? 'danger' : ''}`}
                  style={{ height: 24, fontSize: 11 }}
                  disabled={syncBusy}
                  onClick={async () => {
                    setSyncBusy(true);
                    try {
                      const res = await api.syncLiveWind({ live_shadow_enabled: !(liveWind?.live_shadow_enabled ?? false), refresh_now: true });
                      setLiveWind(res);
                      onNotify(res.live_shadow_enabled ? '已开启实盘影子公允价值跟踪' : '已关闭实盘影子跟踪', 'ok');
                    } catch (e: any) {
                      onNotify(`影子跟踪切换失败：${e?.message || e}`, 'err');
                    } finally {
                      setSyncBusy(false);
                    }
                  }}
                >
                  影子跟踪:{liveWind?.live_shadow_enabled ? '开' : '关'}
                </button>
                <button
                  className="ctrl-btn"
                  style={{ height: 24, fontSize: 11 }}
                  disabled={syncBusy}
                  onClick={async () => {
                    setSyncBusy(true);
                    try {
                      const res = await api.syncLiveIntraday();
                      onNotify(res.summary || '今日实盘分时已无损同步至拟真盘', 'ok');
                      await loadTab('realism', false);
                    } catch (e: any) {
                      onNotify(`同步分时失败：${e?.message || e}`, 'err');
                    } finally {
                      setSyncBusy(false);
                    }
                  }}
                >
                  📥 同步今日实盘分时
                </button>
                <button
                  className="ctrl-btn"
                  style={{ height: 24, fontSize: 11 }}
                  disabled={syncBusy}
                  onClick={async () => {
                    setSyncBusy(true);
                    try {
                      await Promise.all([api.calibrateFromLive(), api.calibrateCorrelations()]);
                      onNotify('已完成全池实盘盘口深度/逐笔DNA与跨股PCA相关性重标定', 'ok');
                      await loadTab('realism', false);
                    } catch (e: any) {
                      onNotify(`全池重标定失败：${e?.message || e}`, 'err');
                    } finally {
                      setSyncBusy(false);
                    }
                  }}
                >
                  🎛️ 全池DNA+PCA重标定
                </button>
              </div>

              {/* Sub-switcher */}
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {[
                  { id: 'pillars' as const, label: '六大拟真支柱诊断' },
                  { id: 'l2' as const, label: `L2五档 & OFI (${obFidelity?.items.length || 0})` },
                  { id: 'tape' as const, label: `逐笔微结构 (${tapeFidelity?.items.length || 0})` },
                  { id: 'facts' as const, label: `1m典型事实 (${stylizedFacts?.avg_fidelity_score?.toFixed(0) || '--'})` },
                  {
                    id: 'corr' as const,
                    label: `跨股PCA联动 (${
                      corrFidelity
                        ? corrFidelity.aligned_sim_minutes < 8 && corrFidelity.fidelity_score === 0
                          ? `积累${corrFidelity.aligned_sim_minutes}/8m`
                          : corrFidelity.fidelity_score.toFixed(0)
                        : '--'
                    })`,
                  },
                  { id: 'regime' as const, label: `日内U型曲线 (${regimeProfile?.regime_fidelity_score?.toFixed(0) || '--'})` },
                  { id: 'live_radar' as const, label: `实盘五档雷达 (${liveRadar?.scanned_count || 0})` },
                  { id: 'calib' as const, label: `标定对照 (${calibReport?.calibrated_count || 0})` },
                  { id: 'history' as const, label: `巡检历史 (${history?.points.length || 0})` },
                ].map((s) => (
                  <button
                    key={s.id}
                    className={`ctrl-btn ${realismSub === s.id ? 'danger' : ''}`}
                    onClick={() => setRealismSub(s.id)}
                  >
                    {s.label}
                  </button>
                ))}
              </div>

              {realismSub === 'pillars' && scorecard && (() => {
                const PILLAR_SHORT: Record<
                  string,
                  { short: string; sub: 'pillars' | 'l2' | 'tape' | 'facts' | 'corr' | 'regime' | 'live_radar' | 'calib' | 'history' }
                > = {
                  L2_ORDERBOOK: { short: 'L2盘口', sub: 'l2' },
                  STYLIZED_FACTS: { short: '1m事实', sub: 'facts' },
                  TAPE_MICROSTRUCTURE: { short: '逐笔微结构', sub: 'tape' },
                  CROSS_STOCK_CORR: { short: '跨股PCA', sub: 'corr' },
                  INTRADAY_REGIME: { short: '时段U型', sub: 'regime' },
                  EXCHANGE_INTEGRITY: { short: '交易所制度', sub: 'calib' },
                };
                const ps = scorecard.pillars.slice(0, 6);
                const cx = 148;
                const cy = 122;
                const R = 78;
                const angleOf = (i: number) => (-Math.PI / 2) + (i * 2 * Math.PI) / Math.max(3, ps.length);
                const ptAt = (i: number, frac: number) => {
                  const a = angleOf(i);
                  return { x: cx + Math.cos(a) * R * frac, y: cy + Math.sin(a) * R * frac };
                };
                const ringPath = (frac: number) =>
                  ps.map((_, i) => {
                    const p = ptAt(i, frac);
                    return `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`;
                  }).join(' ') + ' Z';
                const dataPath =
                  ps.map((p, i) => {
                    const q = ptAt(i, Math.max(0.08, Math.min(1, p.score / 100)));
                    return `${i === 0 ? 'M' : 'L'}${q.x.toFixed(1)},${q.y.toFixed(1)}`;
                  }).join(' ') + ' Z';
                const overallCol = scorecard.overall_score >= 85 ? '#009c67' : scorecard.overall_score >= 70 ? '#1677ff' : '#ff2436';

                return (
                  <div style={{ display: 'grid', gridTemplateColumns: '296px minmax(0, 1fr)', gap: 12, alignItems: 'start' }}>
                    {/* Left: Institutional 6-Axis Hexagonal Realism Radar SVG */}
                    <div
                      style={{
                        border: '1px solid #e6eaf2',
                        borderRadius: 10,
                        padding: '10px 10px 8px',
                        background: 'linear-gradient(180deg, #fafcff 0%, #ffffff 100%)',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                        <b style={{ fontSize: 12.5, color: '#1f2329' }}>🕸️ 六支柱拟真度雷达图</b>
                        <span className="muted mono" style={{ fontSize: 10 }}>虚环=85分优良线</span>
                      </div>
                      <svg viewBox="0 0 296 244" style={{ width: '100%', height: 224, display: 'block' }}>
                        {/* Concentric hexagonal grid rings */}
                        {[0.4, 0.6, 1.0].map((f) => (
                          <path key={f} d={ringPath(f)} fill="none" stroke="#e5e9f2" strokeWidth="1" />
                        ))}
                        {/* 85-point EXCELLENT benchmark threshold hexagon */}
                        <path d={ringPath(0.85)} fill="none" stroke="#009c67" strokeOpacity="0.45" strokeDasharray="3 3" strokeWidth="1.2" />
                        {/* Radial spokes */}
                        {ps.map((p, i) => {
                          const end = ptAt(i, 1.0);
                          return (
                            <line
                              key={p.pillar}
                              x1={cx}
                              y1={cy}
                              x2={end.x.toFixed(1)}
                              y2={end.y.toFixed(1)}
                              stroke="#e5e9f2"
                              strokeWidth="1"
                            />
                          );
                        })}
                        {/* Filled data polygon */}
                        <path d={dataPath} fill={overallCol} fillOpacity="0.18" stroke={overallCol} strokeWidth="2.2" />
                        {/* Interactive clickable vertices & labels */}
                        {ps.map((p, i) => {
                          const v = ptAt(i, Math.max(0.08, Math.min(1, p.score / 100)));
                          const lbl = ptAt(i, 1.24);
                          const info = PILLAR_SHORT[p.pillar] || { short: p.label_cn.slice(0, 5), sub: 'pillars' as const };
                          const col = p.score >= 85 ? '#009c67' : p.score >= 70 ? '#1677ff' : '#ff2436';
                          const anchor = Math.abs(lbl.x - cx) < 12 ? 'middle' : lbl.x > cx ? 'start' : 'end';
                          const lx = anchor === 'start' ? lbl.x - 4 : anchor === 'end' ? lbl.x + 4 : lbl.x;
                          return (
                            <g
                              key={p.pillar}
                              style={{ cursor: 'pointer' }}
                              onClick={() => setRealismSub(info.sub)}
                            >
                              <circle cx={v.x.toFixed(1)} cy={v.y.toFixed(1)} r="4.2" fill={col} stroke="#ffffff" strokeWidth="1.4" />
                              <text
                                x={lx.toFixed(1)}
                                y={(lbl.y - 1).toFixed(1)}
                                textAnchor={anchor}
                                fontSize="10.5"
                                fontWeight="700"
                                fill="#1f2329"
                              >
                                {info.short}
                              </text>
                              <text
                                x={lx.toFixed(1)}
                                y={(lbl.y + 11).toFixed(1)}
                                textAnchor={anchor}
                                fontSize="10"
                                fontWeight="700"
                                fontFamily="Consolas, monospace"
                                fill={col}
                              >
                                {p.score.toFixed(1)}
                              </text>
                            </g>
                          );
                        })}
                        {/* Center Overall Score Pill */}
                        <circle cx={cx} cy={cy} r="23" fill="#ffffff" fillOpacity="0.92" stroke="#e5e9f2" strokeWidth="1" />
                        <text x={cx} y={cy - 1} textAnchor="middle" fontSize="13.5" fontWeight="800" fontFamily="Consolas, monospace" fill={overallCol}>
                          {scorecard.overall_score.toFixed(1)}
                        </text>
                        <text x={cx} y={cy + 12} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#666">
                          {scorecard.grade}级综合
                        </text>
                      </svg>
                      <div className="muted" style={{ fontSize: 10.5, textAlign: 'center', marginTop: 2 }}>
                        点击雷达顶点或右侧支柱卡片，一键下钻实盘对比明细
                      </div>
                    </div>

                    {/* Right: 2x3 Clickable Pillar Breakdown Cards */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 9 }}>
                      {scorecard.pillars.map((p) => {
                        const info = PILLAR_SHORT[p.pillar];
                        const col = p.score >= 85 ? '#009c67' : p.score >= 70 ? '#1677ff' : '#ff2436';
                        return (
                          <div
                            key={p.pillar}
                            onClick={() => info && setRealismSub(info.sub)}
                            style={{
                              border: '1px solid #eaeaea',
                              borderRadius: 8,
                              padding: '10px 12px',
                              background: '#fff',
                              cursor: info ? 'pointer' : 'default',
                            }}
                          >
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, marginBottom: 5 }}>
                              <b style={{ fontSize: 12.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.label_cn}</b>
                              <span className="mono" style={{ fontWeight: 800, fontSize: 14.5, color: col, flexShrink: 0 }}>
                                {p.score.toFixed(1)}
                              </span>
                            </div>
                            <div style={{ height: 5, background: '#f0f0f0', borderRadius: 3, overflow: 'hidden', marginBottom: 6 }}>
                              <div style={{ width: `${Math.min(100, p.score)}%`, height: '100%', background: col }} />
                            </div>
                            <div style={{ fontSize: 11, color: '#555', lineHeight: 1.45 }}>{p.diagnosis}</div>
                            {info && (
                              <div style={{ fontSize: 10.5, color: '#1677ff', fontWeight: 600, marginTop: 4, textAlign: 'right' }}>
                                查看 {info.short} 明细 →
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'l2' && obFidelity && (() => {
                const obItems = obFidelity.items || [];
                const excOb = obItems.filter((x) => x.fidelity_score >= 85).length;
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 5-Card L2 Microstructure Telemetry KPI Bar */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>L2 综合拟真分</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: obFidelity.avg_fidelity_score >= 85 ? '#009c67' : '#1677ff', marginTop: 2 }}>
                          {obFidelity.avg_fidelity_score.toFixed(1)} <span style={{ fontSize: 10.5, color: '#666', fontWeight: 600 }}>({excOb}/{obItems.length} 优)</span>
                        </div>
                      </div>
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>OFI→微价预测相关</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#ff2436', marginTop: 2 }}>
                          {obFidelity.avg_ofi_return_corr >= 0 ? '+' : ''}{obFidelity.avg_ofi_return_corr.toFixed(3)}
                        </div>
                      </div>
                      <div style={{ background: '#faf8ff', border: '1px solid #e0d4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#531dab' }}>平均报撤成比 OTR</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#722ed1', marginTop: 2 }}>
                          {obFidelity.avg_order_to_trade_ratio.toFixed(2)}x
                        </div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>零异常空盘率</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#009c67', marginTop: 2 }}>
                          {obFidelity.zero_empty_books_pct.toFixed(1)}%
                        </div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #e5e7eb', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#555' }}>实盘连续五档对照</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#222', marginTop: 2 }}>
                          {obFidelity.live_compared_count} / {obFidelity.symbols_count} 股
                        </div>
                      </div>
                    </div>

                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '7px 8px' }}>标的</th>
                            <th style={{ padding: '7px 5px' }}>价差(实/拟bp)</th>
                            <th style={{ padding: '7px 5px' }}>五档金额(实/拟)</th>
                            <th style={{ padding: '7px 5px' }}>深度比(Sim/Live)</th>
                            <th style={{ padding: '7px 5px' }}>L1占比(实/拟)</th>
                            <th style={{ padding: '7px 5px' }}>OFI相关</th>
                            <th style={{ padding: '7px 5px' }}>OTR/空盘</th>
                            <th style={{ padding: '7px 6px', textAlign: 'right' }}>拟真分</th>
                            <th style={{ padding: '7px 6px', textAlign: 'right' }}>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {obItems.map((it) => {
                            const drOk = it.depth_ratio >= 0.55 && it.depth_ratio <= 1.75;
                            const drPct = Math.max(8, Math.min(100, (Math.min(it.depth_ratio, 2.2) / 2.2) * 100));
                            return (
                              <tr key={it.symbol} style={{ borderBottom: '1px solid #f2f2f2' }}>
                                <td style={{ padding: '6px 8px', whiteSpace: 'nowrap' }}>
                                  <button
                                    style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#1677ff', fontSize: 11.5 }}
                                    onClick={() => {
                                      onSelectSymbol(it.symbol);
                                      onClose();
                                    }}
                                    title="点击切至该股盘口看盘"
                                  >
                                    {it.name}
                                  </button>{' '}
                                  <span className="muted" style={{ fontSize: 10 }}>{PRO_TIER_CN[it.cap_tier] || it.cap_tier}</span>
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                  {it.live_spread_bps.toFixed(1)} / <b>{it.sim_spread_bps.toFixed(1)}</b>
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                  {fmtMoney(it.live_top5_rmb)} / {fmtMoney(it.sim_top5_rmb)}
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                                    <span style={{ fontWeight: 700, minWidth: 38, color: drOk ? '#009c67' : '#d46b08' }}>
                                      {it.has_live_continuous ? `${it.depth_ratio.toFixed(2)}x` : '非对称墙'}
                                    </span>
                                    {it.has_live_continuous && (
                                      <div style={{ width: 42, height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', position: 'relative' }}>
                                        <div style={{ width: `${drPct}%`, height: '100%', background: drOk ? '#009c67' : '#fa8c16', borderRadius: 3 }} />
                                      </div>
                                    )}
                                  </div>
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                  {it.live_l1_share_pct.toFixed(0)}% / <b>{it.sim_l1_share_pct.toFixed(0)}%</b>
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap', fontWeight: 700 }} className={it.sim_ofi_return_corr > 0.15 ? 'up' : 'muted'}>
                                  {it.sim_ofi_return_corr >= 0 ? '+' : ''}{it.sim_ofi_return_corr.toFixed(2)}
                                </td>
                                <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                  {it.sim_order_to_trade_ratio.toFixed(1)}x /{' '}
                                  <span style={{ color: it.sim_empty_book_steps === 0 ? '#009c67' : '#cf1322', fontWeight: 700 }}>{it.sim_empty_book_steps}</span>
                                </td>
                                <td
                                  style={{
                                    padding: '6px 6px',
                                    textAlign: 'right',
                                    fontWeight: 700,
                                    color: it.fidelity_score >= 85 ? '#009c67' : it.fidelity_score >= 70 ? '#1677ff' : '#cf1322',
                                  }}
                                >
                                  {it.fidelity_score.toFixed(1)}
                                </td>
                                <td style={{ padding: '6px 6px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                  <button
                                    className={`ctrl-btn ${it.fidelity_score < 75 ? 'danger' : ''}`}
                                    style={{ height: 22, padding: '0 7px', fontSize: 10.5 }}
                                    disabled={healingSym === it.symbol}
                                    onClick={() => handleHealSingleStock(it.symbol, it.name)}
                                    title="用最新实盘盘口与逐笔数据单独重校准此股"
                                  >
                                    {healingSym === it.symbol ? '校准中' : '⚡校准'}
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'tape' && tapeFidelity && (() => {
                const tpItems = tapeFidelity.items || [];
                const excTp = tpItems.filter((x) => x.tape_fidelity_score >= 85).length;
                const avgBuyErr =
                  tpItems.length > 0
                    ? tpItems.reduce((a, b) => a + Math.abs(b.sim_outer_buy_pct - b.live_outer_buy_pct), 0) / tpItems.length
                    : 0;
                const avgAcfErr =
                  tpItems.length > 0
                    ? tpItems.reduce((a, b) => a + Math.abs(b.sim_sign_acf1 - b.live_sign_acf1), 0) / tpItems.length
                    : 0;
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 4-Card Tape Microstructure KPI Bar */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>平均逐笔拟真分</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: tapeFidelity.avg_tape_fidelity_score >= 85 ? '#009c67' : '#ff2436', marginTop: 2 }}>
                          {tapeFidelity.avg_tape_fidelity_score.toFixed(1)} / 100
                        </div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>优良达标 (≥85分)</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#009c67', marginTop: 2 }}>
                          {excTp} / {tpItems.length} 股
                        </div>
                      </div>
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>外盘主动买均差</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>
                          {avgBuyErr.toFixed(1)}%
                        </div>
                      </div>
                      <div style={{ background: '#faf8ff', border: '1px solid #e0d4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#531dab' }}>连击持续性 ACF1 均差</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#722ed1', marginTop: 2 }}>
                          {avgAcfErr.toFixed(3)}
                        </div>
                      </div>
                    </div>

                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '7px 8px' }}>标的 (样本)</th>
                            <th style={{ padding: '7px 6px' }}>外盘主动买(实/拟)</th>
                            <th style={{ padding: '7px 6px' }}>中位手数(实/拟)</th>
                            <th style={{ padding: '7px 6px' }}>P90手数(实/拟)</th>
                            <th style={{ padding: '7px 6px' }}>大单占比(实/拟)</th>
                            <th style={{ padding: '7px 6px' }}>方向连击ACF1(实/拟)</th>
                            <th style={{ padding: '7px 6px', textAlign: 'right' }}>逐笔分</th>
                            <th style={{ padding: '7px 6px', textAlign: 'right' }}>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {tpItems.map((it) => {
                            const buyW = Math.max(5, Math.min(95, it.sim_outer_buy_pct));
                            return (
                              <tr key={it.symbol} style={{ borderBottom: '1px solid #f2f2f2' }}>
                                <td style={{ padding: '6px 8px', whiteSpace: 'nowrap' }}>
                                  <button
                                    style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#1677ff', fontSize: 11.5 }}
                                    onClick={() => {
                                      onSelectSymbol(it.symbol);
                                      onClose();
                                    }}
                                    title="点击切至该股盘口看盘"
                                  >
                                    {it.name}
                                  </button>{' '}
                                  <span className="muted" style={{ fontSize: 10 }}>({it.sim_ticks_count}笔)</span>
                                </td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                                    <span>{it.live_outer_buy_pct.toFixed(0)}% / <b>{it.sim_outer_buy_pct.toFixed(0)}%</b></span>
                                    <div style={{ width: 38, height: 6, background: '#009c67', borderRadius: 3, overflow: 'hidden', display: 'flex' }}>
                                      <div style={{ width: `${buyW}%`, height: '100%', background: '#ff391a' }} />
                                    </div>
                                  </div>
                                </td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>{it.live_median_lots} / <b>{it.sim_median_lots}</b></td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>{it.live_p90_lots} / <b>{it.sim_p90_lots}</b></td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>{it.live_big_order_share_pct.toFixed(0)}% / <b>{it.sim_big_order_share_pct.toFixed(0)}%</b></td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>
                                  {it.live_sign_acf1 >= 0 ? '+' : ''}{it.live_sign_acf1.toFixed(2)} /{' '}
                                  <b style={{ color: Math.abs(it.sim_sign_acf1 - it.live_sign_acf1) <= 0.12 ? '#009c67' : '#d46b08' }}>
                                    {it.sim_sign_acf1 >= 0 ? '+' : ''}{it.sim_sign_acf1.toFixed(2)}
                                  </b>
                                </td>
                                <td
                                  style={{
                                    padding: '6px 6px',
                                    textAlign: 'right',
                                    fontWeight: 700,
                                    color: it.tape_fidelity_score >= 85 ? '#009c67' : it.tape_fidelity_score >= 70 ? '#1677ff' : '#cf1322',
                                  }}
                                >
                                  {it.tape_fidelity_score.toFixed(1)}
                                </td>
                                <td style={{ padding: '6px 6px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                  <button
                                    className={`ctrl-btn ${it.tape_fidelity_score < 75 ? 'danger' : ''}`}
                                    style={{ height: 22, padding: '0 7px', fontSize: 10.5 }}
                                    disabled={healingSym === it.symbol}
                                    onClick={() => handleHealSingleStock(it.symbol, it.name)}
                                    title="用最新实盘逐笔分位重校准此股"
                                  >
                                    {healingSym === it.symbol ? '校准中' : '⚡校准'}
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'facts' && stylizedFacts && (() => {
                const items = stylizedFacts.items || [];
                const validItems = items.filter((x) => (x.sim?.n_minutes || 0) >= 8);
                const avgSc = validItems.length > 0 ? validItems.reduce((a, b) => a + b.fidelity_score, 0) / validItems.length : 0;
                const excN = validItems.filter((x) => x.fidelity_score >= 85).length;
                const avgSigErr =
                  validItems.length > 0
                    ? validItems.reduce((a, b) => a + Math.abs((b.sim?.sigma_1m_bps || 0) - (b.live?.sigma_1m_bps || 0)), 0) / validItems.length
                    : 0;
                const chipMeta: Array<[string, string]> = [
                  ['sigma', '波'],
                  ['kurtosis', '尾'],
                  ['vol_cluster', '聚'],
                  ['zero_ret', '平'],
                  ['acf1', '自'],
                  ['jumps', '跳'],
                  ['vol_absret', '量'],
                  ['vol_burst', '脉'],
                ];
                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                    <div style={{ padding: '8px 12px', background: '#fafbfc', borderBottom: '1px solid #eaeaea', fontSize: 12, color: '#555', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
                      <span>{stylizedFacts.summary}</span>
                      <div className="mono" style={{ display: 'flex', gap: 8, fontSize: 11 }}>
                        <span>均分 <b style={{ color: avgSc >= 85 ? '#009c67' : '#1677ff' }}>{avgSc.toFixed(1)}</b></span>
                        <span>优良(≥85) <b style={{ color: '#009c67' }}>{excN}/{validItems.length}</b></span>
                        <span>1m波动均差 <b>{avgSigErr.toFixed(1)}bp</b></span>
                      </div>
                    </div>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '7px 10px' }}>标的</th>
                          <th style={{ padding: '7px 5px' }}>1m波动(实/拟bp)</th>
                          <th style={{ padding: '7px 5px' }}>峰度(实/拟)</th>
                          <th style={{ padding: '7px 5px' }}>平盘%(实/拟)</th>
                          <th style={{ padding: '7px 5px' }}>8维子项热力 (波/尾/聚/平/自/跳/量/脉)</th>
                          <th style={{ padding: '7px 8px', textAlign: 'right' }}>拟真分</th>
                          <th style={{ padding: '7px 8px', textAlign: 'right' }}>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {items.map((it) => {
                          const bd = it.fidelity_breakdown || {};
                          return (
                            <tr key={it.symbol} style={{ borderBottom: '1px solid #f2f2f2' }} title={it.diagnosis}>
                              <td style={{ padding: '6px 10px', whiteSpace: 'nowrap' }}>
                                <button
                                  style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#1677ff', fontSize: 12 }}
                                  onClick={() => {
                                    onSelectSymbol(it.symbol);
                                    onClose();
                                  }}
                                  title="点击切至该股盘口看盘"
                                >
                                  {it.name}
                                </button>{' '}
                                <span className="muted" style={{ fontSize: 10 }}>{PRO_TIER_CN[it.cap_tier] || it.cap_tier}</span>
                              </td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                {it.live.sigma_1m_bps.toFixed(1)} / <b>{it.sim.sigma_1m_bps.toFixed(1)}</b>
                              </td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                {it.live.excess_kurtosis.toFixed(1)} / {it.sim.excess_kurtosis.toFixed(1)}
                              </td>
                              <td style={{ padding: '6px 5px', whiteSpace: 'nowrap' }}>
                                {it.live.zero_ret_pct.toFixed(0)}% / {it.sim.zero_ret_pct.toFixed(0)}%
                              </td>
                              <td style={{ padding: '6px 5px' }}>
                                <div style={{ display: 'flex', gap: 3, flexWrap: 'nowrap' }}>
                                  {chipMeta.map(([k, lbl]) => {
                                    const v = bd[k];
                                    if (v === undefined) return null;
                                    const bg = v >= 85 ? '#f6ffed' : v >= 65 ? '#e6f4ff' : v >= 40 ? '#fff7e6' : '#fff1f0';
                                    const fg = v >= 85 ? '#009c67' : v >= 65 ? '#1677ff' : v >= 40 ? '#d46b08' : '#cf1322';
                                    return (
                                      <span
                                        key={k}
                                        title={`${k}: ${v.toFixed(1)}/100`}
                                        style={{
                                          fontSize: 10,
                                          fontWeight: 700,
                                          padding: '1px 4px',
                                          borderRadius: 3,
                                          background: bg,
                                          color: fg,
                                          border: `1px solid ${fg}33`,
                                        }}
                                      >
                                        {lbl}{Math.round(v)}
                                      </span>
                                    );
                                  })}
                                </div>
                              </td>
                              <td
                                style={{
                                  padding: '6px 8px',
                                  textAlign: 'right',
                                  fontWeight: 700,
                                  color: it.fidelity_score >= 85 ? '#009c67' : it.fidelity_score >= 70 ? '#1677ff' : '#cf1322',
                                }}
                              >
                                {it.fidelity_score.toFixed(1)}
                              </td>
                              <td style={{ padding: '6px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                <button
                                  className={`ctrl-btn ${it.fidelity_score > 0 && it.fidelity_score < 75 ? 'danger' : ''}`}
                                  style={{ height: 22, padding: '0 7px', fontSize: 10.5 }}
                                  disabled={healingSym === it.symbol}
                                  onClick={() => handleHealSingleStock(it.symbol, it.name)}
                                  title="用最新实盘1m典型事实重校准此股"
                                >
                                  {healingSym === it.symbol ? '校准中' : '⚡校准'}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                );
              })()}

              {realismSub === 'corr' && corrFidelity && (() => {
                const pcaSumPct = (corrFidelity.explained_var_ratios || []).reduce((a, b) => a + b, 0) * 100;
                const warmingUp = (corrFidelity.aligned_sim_minutes || 0) < 8;
                const activePairs =
                  corrPairMode === 'pos'
                    ? corrFidelity.top_positive_pairs || []
                    : corrFidelity.top_seesaw_pairs || [];
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 4-Card Cross-Stock PCA & Co-Movement KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>跨股联动拟真分 ({corrFidelity.factor_source})</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: warmingUp ? '#d46b08' : corrFidelity.fidelity_score >= 85 ? '#009c67' : '#1677ff', marginTop: 2 }}>
                          {warmingUp ? '暖机累积中' : `${corrFidelity.fidelity_score.toFixed(1)} / 100`}
                          <span style={{ fontSize: 10, color: '#666', fontWeight: 600, marginLeft: 5 }}>
                            ({corrFidelity.aligned_sim_minutes}m)
                          </span>
                        </div>
                      </div>
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>同板块均值 (实盘 / 拟真)</div>
                        <div style={{ fontSize: 14.5, fontWeight: 800, color: '#ff2436', marginTop: 3 }}>
                          {corrFidelity.live_avg_same_sector_corr >= 0 ? '+' : ''}{corrFidelity.live_avg_same_sector_corr.toFixed(3)}{' '}
                          <span style={{ color: '#999', fontWeight: 400 }}>/</span>{' '}
                          <span style={{ color: '#1677ff' }}>
                            {warmingUp ? '--' : `${corrFidelity.sim_avg_same_sector_corr >= 0 ? '+' : ''}${corrFidelity.sim_avg_same_sector_corr.toFixed(3)}`}
                          </span>
                        </div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>跨板块均值 (实盘 / 拟真)</div>
                        <div style={{ fontSize: 14.5, fontWeight: 800, color: '#009c67', marginTop: 3 }}>
                          {corrFidelity.live_avg_cross_sector_corr >= 0 ? '+' : ''}{corrFidelity.live_avg_cross_sector_corr.toFixed(3)}{' '}
                          <span style={{ color: '#999', fontWeight: 400 }}>/</span>{' '}
                          <span style={{ color: '#1677ff' }}>
                            {warmingUp ? '--' : `${corrFidelity.sim_avg_cross_sector_corr >= 0 ? '+' : ''}${corrFidelity.sim_avg_cross_sector_corr.toFixed(3)}`}
                          </span>
                        </div>
                      </div>
                      <div style={{ background: '#faf8ff', border: '1px solid #e0d4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#531dab' }}>矩阵 MAE · 前3PC方差解释</div>
                        <div style={{ fontSize: 14.5, fontWeight: 800, color: '#722ed1', marginTop: 3 }}>
                          {warmingUp ? '--' : corrFidelity.matrix_mae.toFixed(3)} · {pcaSumPct.toFixed(1)}%
                        </div>
                      </div>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                      {/* Left: Co-Movement & Seesaw Negative Correlation Pairs */}
                      <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                        <div style={{ padding: '6px 10px', background: '#f7f8fa', borderBottom: '1px solid #eaeaea', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                          <b style={{ fontSize: 12 }}>
                            {corrPairMode === 'pos' ? '🔥 最强同向共振股票对' : '⚖️ A股跷跷板负相关股票对'}
                          </b>
                          <div style={{ display: 'flex', gap: 4 }}>
                            <button
                              type="button"
                              className={`q-pill ${corrPairMode === 'pos' ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 20, padding: '0 6px' }}
                              onClick={() => setCorrPairMode('pos')}
                            >
                              同向共振 ({(corrFidelity.top_positive_pairs || []).length})
                            </button>
                            <button
                              type="button"
                              className={`q-pill ${corrPairMode === 'seesaw' ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 20, padding: '0 6px' }}
                              onClick={() => setCorrPairMode('seesaw')}
                            >
                              跷跷板 ({(corrFidelity.top_seesaw_pairs || []).length})
                            </button>
                          </div>
                        </div>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                          <thead>
                            <tr style={{ borderBottom: '1px solid #eee', color: '#666', textAlign: 'left' }}>
                              <th style={{ padding: '5px 8px' }}>股票对</th>
                              <th style={{ padding: '5px 5px' }}>实盘r</th>
                              <th style={{ padding: '5px 5px' }}>拟真r</th>
                              <th style={{ padding: '5px 6px' }}>对比条</th>
                              <th style={{ padding: '5px 6px', textAlign: 'right' }}>误差</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activePairs.map((p) => {
                              const liveW = Math.min(100, Math.abs(p.live_corr) * 100);
                              const simW = Math.min(100, Math.abs(p.sim_corr) * 100);
                              return (
                                <tr key={`${corrPairMode}-${p.symbol_a}-${p.symbol_b}`} style={{ borderBottom: '1px solid #f5f5f5' }}>
                                  <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}>
                                    <b>{p.name_a}</b> × <b>{p.name_b}</b>{' '}
                                    {p.same_sector && <span className="tag-mini tag-up" style={{ fontSize: 9.5 }}>同板</span>}
                                  </td>
                                  <td style={{ padding: '5px 5px', fontWeight: 700 }} className={p.live_corr >= 0 ? 'up' : 'down'}>
                                    {p.live_corr >= 0 ? '+' : ''}{p.live_corr.toFixed(2)}
                                  </td>
                                  <td style={{ padding: '5px 5px', fontWeight: 700 }} className={warmingUp ? 'muted' : p.sim_corr >= 0 ? 'up' : 'down'}>
                                    {warmingUp ? '--' : `${p.sim_corr >= 0 ? '+' : ''}${p.sim_corr.toFixed(2)}`}
                                  </td>
                                  <td style={{ padding: '5px 6px' }}>
                                    <div style={{ display: 'flex', flexDirection: 'column', gap: 2, width: 54 }}>
                                      <div style={{ height: 4, background: '#f0f2f5', borderRadius: 2, overflow: 'hidden' }}>
                                        <div style={{ width: `${liveW}%`, height: '100%', background: p.live_corr >= 0 ? '#ff391a' : '#009c67' }} />
                                      </div>
                                      <div style={{ height: 4, background: '#f0f2f5', borderRadius: 2, overflow: 'hidden' }}>
                                        <div style={{ width: `${warmingUp ? 0 : simW}%`, height: '100%', background: '#1677ff' }} />
                                      </div>
                                    </div>
                                  </td>
                                  <td style={{ padding: '5px 6px', textAlign: 'right' }} className="muted">
                                    {warmingUp ? '--' : p.abs_diff.toFixed(2)}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      {/* Right: Multi-Factor PCA Loadings & Systematic R² */}
                      <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                        <div style={{ padding: '6px 10px', background: '#f7f8fa', borderBottom: '1px solid #eaeaea', fontSize: 12, fontWeight: 700, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span>🧬 多因子 PCA 载荷与系统性方差 R²</span>
                          <span className="muted mono" style={{ fontSize: 10.5, fontWeight: 500 }}>
                            PC1/2/3: {(corrFidelity.explained_var_ratios || []).map((v) => `${(v * 100).toFixed(0)}%`).join(' / ')}
                          </span>
                        </div>
                        <div style={{ maxHeight: 270, overflowY: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                            <thead>
                              <tr style={{ borderBottom: '1px solid #eee', color: '#666', textAlign: 'left', position: 'sticky', top: 0, background: '#fff' }}>
                                <th style={{ padding: '5px 8px' }}>标的</th>
                                <th style={{ padding: '5px 5px' }}>PC1市场</th>
                                <th style={{ padding: '5px 5px' }}>PC2风格</th>
                                <th style={{ padding: '5px 5px' }}>板块载荷</th>
                                <th style={{ padding: '5px 6px' }}>系统R²</th>
                              </tr>
                            </thead>
                            <tbody>
                              {corrFidelity.factor_loadings.slice(0, 14).map((f) => {
                                const r2Pct = Math.min(100, Math.round(f.systematic_r2 * 100));
                                return (
                                  <tr key={f.symbol} style={{ borderBottom: '1px solid #f5f5f5' }}>
                                    <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}>
                                      <b>{f.name}</b> <span className="muted" style={{ fontSize: 10 }}>{f.sector}</span>
                                    </td>
                                    <td style={{ padding: '5px 5px', fontWeight: 700 }} className={f.pc1_loading >= 0 ? 'up' : 'down'}>
                                      {f.pc1_loading >= 0 ? '+' : ''}{f.pc1_loading.toFixed(2)}
                                    </td>
                                    <td style={{ padding: '5px 5px' }} className={f.pc2_loading >= 0 ? 'up' : 'down'}>
                                      {f.pc2_loading >= 0 ? '+' : ''}{f.pc2_loading.toFixed(2)}
                                    </td>
                                    <td style={{ padding: '5px 5px', color: '#531dab', fontWeight: 600 }}>{f.sector_loading.toFixed(2)}</td>
                                    <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>
                                      <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                                        <span style={{ fontWeight: 700, minWidth: 28 }}>{r2Pct}%</span>
                                        <div style={{ width: 42, height: 5, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden' }}>
                                          <div style={{ width: `${r2Pct}%`, height: '100%', background: '#722ed1', borderRadius: 3 }} />
                                        </div>
                                      </div>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'regime' && regimeProfile && (() => {
                const bks = regimeProfile.buckets || [];
                const maxV = Math.max(2.5, ...bks.flatMap((b) => [b.live_volume_mult, b.sim_volume_mult])) * 1.12;
                const maxS = Math.max(2.0, ...bks.flatMap((b) => [b.live_volatility_mult, b.sim_volatility_mult])) * 1.12;
                const renderUCurveSvg = (
                  title: string,
                  mae: number,
                  kind: 'vol' | 'sigma',
                  maxY: number,
                  simColor: string,
                ) => {
                  const W = 460;
                  const H = 165;
                  const padL = 34;
                  const padR = 14;
                  const padT = 18;
                  const padB = 26;
                  const pw = W - padL - padR;
                  const ph = H - padT - padB;
                  const yOf = (v: number) => padT + ph - (Math.max(0, v) / maxY) * ph;
                  const yOne = yOf(1.0);
                  const slotW = pw / Math.max(1, bks.length);
                  const barW = Math.min(20, slotW * 0.28);
                  const livePts: string[] = [];
                  const simPts: string[] = [];
                  return (
                    <div style={{ border: '1px solid #eceef2', borderRadius: 6, background: '#fff', padding: '8px 10px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4, fontSize: 11.5 }}>
                        <b style={{ color: '#1e293b' }}>{title}</b>
                        <span className="mono" style={{ fontSize: 10.5, color: mae <= 0.12 ? '#009c67' : mae <= 0.22 ? '#d46b08' : '#cf1322', fontWeight: 700 }}>
                          曲线 MAE = {mae.toFixed(3)}
                        </span>
                      </div>
                      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 165, display: 'block' }}>
                        {/* 1.0x Neutral Baseline */}
                        <line x1={padL} y1={yOne} x2={W - padR} y2={yOne} stroke="#94a3b8" strokeWidth="1" strokeDasharray="3,3" />
                        <text x={padL - 4} y={yOne + 3} textAnchor="end" fontSize="9" fill="#64748b">1.0x</text>
                        <text x={padL - 4} y={padT + 6} textAnchor="end" fontSize="9" fill="#94a3b8">{maxY.toFixed(1)}x</text>
                        <text x={padL - 4} y={padT + ph + 3} textAnchor="end" fontSize="9" fill="#94a3b8">0</text>
                        {/* Paired Bars */}
                        {bks.map((b, i) => {
                          const lv = kind === 'vol' ? b.live_volume_mult : b.live_volatility_mult;
                          const sv = kind === 'vol' ? b.sim_volume_mult : b.sim_volatility_mult;
                          const cx = padL + slotW * (i + 0.5);
                          const yL = yOf(lv);
                          const yS = yOf(sv);
                          if (lv > 0) livePts.push(`${(cx - barW * 0.55).toFixed(1)},${yL.toFixed(1)}`);
                          if (sv > 0) simPts.push(`${(cx + barW * 0.55).toFixed(1)},${yS.toFixed(1)}`);
                          return (
                            <g key={b.bucket}>
                              <rect
                                x={(cx - barW - 1.5).toFixed(1)}
                                y={yL.toFixed(1)}
                                width={barW.toFixed(1)}
                                height={Math.max(1, padT + ph - yL).toFixed(1)}
                                fill="#cbd5e1"
                                rx="2"
                              />
                              {sv > 0 ? (
                                <rect
                                  x={(cx + 1.5).toFixed(1)}
                                  y={yS.toFixed(1)}
                                  width={barW.toFixed(1)}
                                  height={Math.max(1, padT + ph - yS).toFixed(1)}
                                  fill={simColor}
                                  fillOpacity="0.86"
                                  rx="2"
                                />
                              ) : (
                                <text x={(cx + barW * 0.55).toFixed(1)} y={(padT + ph - 4).toFixed(1)} textAnchor="middle" fontSize="8.5" fill="#94a3b8">待开</text>
                              )}
                              <text x={cx.toFixed(1)} y={H - 8} textAnchor="middle" fontSize="8.8" fill="#475569">
                                {b.bucket.replace('-0', '-').replace(':00', '')}
                              </text>
                            </g>
                          );
                        })}
                        {/* Smooth U-Curve Overlays */}
                        {livePts.length >= 2 && (
                          <polyline fill="none" stroke="#64748b" strokeWidth="1.5" strokeDasharray="3,2" points={livePts.join(' ')} />
                        )}
                        {simPts.length >= 2 && (
                          <polyline fill="none" stroke={simColor} strokeWidth="2" points={simPts.join(' ')} />
                        )}
                      </svg>
                      <div className="mono" style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, fontSize: 10, color: '#64748b', marginTop: 2 }}>
                        <span><span style={{ display: 'inline-block', width: 8, height: 8, background: '#cbd5e1', borderRadius: 2, marginRight: 3 }} />实盘基准</span>
                        <span><span style={{ display: 'inline-block', width: 8, height: 8, background: simColor, borderRadius: 2, marginRight: 3 }} />拟真实测</span>
                      </div>
                    </div>
                  );
                };
                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                    <div style={{ padding: '8px 12px', background: '#fafbfc', borderBottom: '1px solid #eaeaea', fontSize: 12, color: '#444', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }} className="mono">
                      <span>{regimeProfile.summary}</span>
                      <span style={{ fontWeight: 700, color: '#0958d9' }}>
                        午休跳空：实盘 {regimeProfile.live_mean_lunch_gap_bps.toFixed(1)}bp vs 拟真 {regimeProfile.sim_mean_lunch_gap_bps.toFixed(1)}bp
                      </span>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, padding: 10, background: '#fcfcfd', borderBottom: '1px solid #eef0f4' }}>
                      {renderUCurveSvg('📊 全天 6 时段成交量 U 型曲线 (实盘 vs 拟真)', regimeProfile.volume_curve_mae, 'vol', maxV, '#1677ff')}
                      {renderUCurveSvg('🌊 全天 6 时段波动率解耦 U 型曲线 (实盘 vs 拟真)', regimeProfile.volatility_curve_mae, 'sigma', maxS, '#fa541c')}
                    </div>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '7px 10px' }}>A股交易时段</th>
                          <th style={{ padding: '7px 6px' }}>成交量倍率(实盘)</th>
                          <th style={{ padding: '7px 6px' }}>成交量倍率(拟真)</th>
                          <th style={{ padding: '7px 6px' }}>波动率倍率(实盘)</th>
                          <th style={{ padding: '7px 6px' }}>波动率倍率(拟真)</th>
                          <th style={{ padding: '7px 8px', textAlign: 'right' }}>样本分钟(实/拟)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {bks.map((b) => (
                          <tr key={b.bucket} style={{ borderBottom: '1px solid #f2f2f2' }}>
                            <td style={{ padding: '6px 10px', fontWeight: 700 }}>{b.bucket}</td>
                            <td style={{ padding: '6px 6px' }}>{b.live_volume_mult.toFixed(2)}x</td>
                            <td style={{ padding: '6px 6px', color: '#1677ff', fontWeight: 600 }}>{b.sim_volume_mult.toFixed(2)}x</td>
                            <td style={{ padding: '6px 6px' }}>{b.live_volatility_mult.toFixed(2)}x</td>
                            <td style={{ padding: '6px 6px', color: '#fa541c', fontWeight: 600 }}>{b.sim_volatility_mult.toFixed(2)}x</td>
                            <td style={{ padding: '6px 8px', textAlign: 'right' }} className="muted">{b.live_bars} / {b.sim_bars}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                );
              })()}

              {realismSub === 'live_radar' && liveRadar && (() => {
                const rawList = liveRadar.all_items.length > 0 ? liveRadar.all_items : [...liveRadar.top_bull_imbalance, ...liveRadar.top_bear_imbalance];
                const bullCnt = rawList.filter((x) => x.obi_l5 > 0.05).length;
                const bearCnt = rawList.filter((x) => x.obi_l5 < -0.05).length;
                const strongCnt = rawList.filter((x) => Math.abs(x.obi_l5) >= 0.35 || x.whale_bid_wall_rmb > 0 || x.whale_ask_wall_rmb > 0).length;
                const filteredList = rawList.filter((it) => {
                  if (liveRadarFilter === 'BULL') return it.obi_l5 > 0.05;
                  if (liveRadarFilter === 'BEAR') return it.obi_l5 < -0.05;
                  if (liveRadarFilter === 'STRONG') return Math.abs(it.obi_l5) >= 0.35 || it.whale_bid_wall_rmb > 0 || it.whale_ask_wall_rmb > 0;
                  return true;
                });
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 4-Card Live OBI Scanner KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>实盘五档扫描标的</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>
                          {liveRadar.scanned_count} 股 <span style={{ fontSize: 10, color: '#666', fontWeight: 500 }}>{liveRadar.cst_time}</span>
                        </div>
                      </div>
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>买盘占优 (OBI &gt; +5%)</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#ff2436', marginTop: 2 }}>{bullCnt} 股</div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>卖盘占优 (OBI &lt; -5%)</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#009c67', marginTop: 2 }}>{bearCnt} 股</div>
                      </div>
                      <div style={{ background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#ad6800' }}>强失衡 / 大单压托墙</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#d46b08', marginTop: 2 }}>{strongCnt} 股</div>
                      </div>
                    </div>

                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <div style={{ padding: '7px 10px', background: '#fafbfc', borderBottom: '1px solid #eaeaea', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <span className="mono" style={{ fontSize: 11.5, color: '#444' }}>
                          📡 真实 A 股全池实盘五档失衡与主力大单墙雷达
                        </span>
                        <div style={{ display: 'flex', gap: 5 }}>
                          {(
                            [
                              ['ALL', `全部 (${rawList.length})`],
                              ['BULL', `买盘占优 (${bullCnt})`],
                              ['BEAR', `卖盘占优 (${bearCnt})`],
                              ['STRONG', `强失衡/大单墙 (${strongCnt})`],
                            ] as const
                          ).map(([k, lbl]) => (
                            <button
                              key={k}
                              type="button"
                              className={`q-pill ${liveRadarFilter === k ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 21, padding: '0 7px' }}
                              onClick={() => setLiveRadarFilter(k)}
                            >
                              {lbl}
                            </button>
                          ))}
                        </div>
                      </div>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '6px 8px' }}>标的(分层)</th>
                            <th style={{ padding: '6px' }}>实盘价 / 涨幅</th>
                            <th style={{ padding: '6px' }}>五档OBI失衡</th>
                            <th style={{ padding: '6px' }}>买五 / 卖五金额</th>
                            <th style={{ padding: '6px' }}>信号标签</th>
                            <th style={{ padding: '6px' }}>盘口异动说明</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredList.slice(0, 18).map((it) => {
                            const obiAbs = Math.min(100, Math.abs(it.obi_l5) * 100);
                            return (
                              <tr
                                key={it.symbol}
                                style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                                onClick={() => {
                                  onSelectSymbol(it.symbol);
                                  onClose();
                                }}
                              >
                                <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}><b>{it.name}</b> <span className="muted" style={{ fontSize: 10 }}>{PRO_TIER_CN[it.cap_tier] || it.cap_tier}</span></td>
                                <td className={it.change_pct >= 0 ? 'up' : 'down'} style={{ padding: '5px 6px', fontWeight: 700, whiteSpace: 'nowrap' }}>
                                  ¥{fmtNum(it.last_price)} ({it.change_pct >= 0 ? '+' : ''}{it.change_pct.toFixed(2)}%)
                                </td>
                                <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                                    <span className={it.obi_l5 >= 0 ? 'up' : 'down'} style={{ fontWeight: 700, minWidth: 38 }}>
                                      {it.obi_l5 >= 0 ? '+' : ''}{(it.obi_l5 * 100).toFixed(0)}%
                                    </span>
                                    <div style={{ width: 48, height: 6, background: '#f0f2f5', borderRadius: 3, display: 'flex', overflow: 'hidden' }}>
                                      <div style={{ width: '50%', display: 'flex', justifyContent: 'flex-end' }}>
                                        {it.obi_l5 < 0 && <div style={{ width: `${obiAbs}%`, height: '100%', background: '#009c67' }} />}
                                      </div>
                                      <div style={{ width: 1, background: '#cbd5e1' }} />
                                      <div style={{ width: '50%', display: 'flex', justifyContent: 'flex-start' }}>
                                        {it.obi_l5 > 0 && <div style={{ width: `${obiAbs}%`, height: '100%', background: '#ff391a' }} />}
                                      </div>
                                    </div>
                                  </div>
                                </td>
                                <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>{fmtMoney(it.bid5_rmb)} / {fmtMoney(it.ask5_rmb)}</td>
                                <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}><span className={`tag-mini ${it.obi_l5 >= 0 ? 'tag-up' : 'tag-down'}`}>{it.signal_tag}</span></td>
                                <td className="muted" style={{ padding: '5px 6px' }}>{it.detail}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'calib' && calibReport && (() => {
                const allCal = calibReport.items || [];
                const tierCounts: Record<string, number> = {
                  ALL: allCal.length,
                  MEGA: allCal.filter((x) => x.cap_tier === 'MEGA').length,
                  MID: allCal.filter((x) => x.cap_tier === 'MID').length,
                  SMALL: allCal.filter((x) => x.cap_tier === 'SMALL').length,
                  MICRO: allCal.filter((x) => x.cap_tier === 'MICRO').length,
                };
                const filteredCal = calibTierFilter === 'ALL' ? allCal : allCal.filter((x) => x.cap_tier === calibTierFilter);
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 4-Card Full-Pool DNA Calibration KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>全池实盘 DNA 标定股数</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>
                          {calibReport.calibrated_count} 股
                        </div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>五档深度拟合度</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: calibReport.avg_depth_fidelity_pct >= 80 ? '#009c67' : '#d46b08', marginTop: 2 }}>
                          {calibReport.avg_depth_fidelity_pct.toFixed(1)}%
                        </div>
                      </div>
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>逐笔频次 (TPM) 拟合度</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#ff2436', marginTop: 2 }}>
                          {calibReport.avg_tpm_fidelity_pct.toFixed(1)}%
                        </div>
                      </div>
                      <div style={{ background: '#faf8ff', border: '1px solid #e0d4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#531dab' }}>连续五档样本 / 热榜联动</div>
                        <div style={{ fontSize: 15.5, fontWeight: 800, color: '#722ed1', marginTop: 2 }}>
                          {calibReport.continuous_book_samples} 股 · 🔥{calibReport.hot_stocks_synced}
                        </div>
                      </div>
                    </div>

                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <div style={{ padding: '7px 10px', background: '#fafbfc', borderBottom: '1px solid #eaeaea', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <span className="mono" style={{ fontSize: 11.5, color: '#444' }}>
                          🎛️ 全池实盘 DNA 标定明细（点击标的直达盘口）
                        </span>
                        <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                          {(['ALL', 'MEGA', 'MID', 'SMALL', 'MICRO'] as const).map((tk) => (
                            <button
                              key={tk}
                              type="button"
                              className={`q-pill ${calibTierFilter === tk ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 21, padding: '0 7px' }}
                              onClick={() => setCalibTierFilter(tk)}
                            >
                              {tk === 'ALL' ? '全部' : PRO_TIER_CN[tk] || tk} ({tierCounts[tk]})
                            </button>
                          ))}
                        </div>
                      </div>
                      {fidHist && fidHist.points.length > 0 && (() => {
                        const pts = fidHist.points.slice(-30);
                        const W = 540;
                        const H = 64;
                        const xy = (v: number, i: number) => {
                          const x = pts.length <= 1 ? W / 2 : 10 + (i / (pts.length - 1)) * (W - 20);
                          const y = 8 + ((100 - Math.max(0, Math.min(100, v))) / 100) * (H - 16);
                          return `${x.toFixed(1)},${y.toFixed(1)}`;
                        };
                        const dLine = pts.map((p, i) => xy(p.avg_depth_fidelity_pct, i)).join(' ');
                        const tLine = pts.map((p, i) => xy(p.avg_tpm_fidelity_pct, i)).join(' ');
                        return (
                          <div style={{ padding: '8px 12px', background: '#fff', borderBottom: '1px solid #efefef', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                            <div style={{ fontSize: 11.5 }} className="mono">
                              <b>📈 标定拟合度历史轨迹 ({fidHist.samples_count} 次采样)</b>
                              <div className="muted" style={{ marginTop: 2 }}>
                                时段均值深度 <b style={{ color: '#1677ff' }}>{fidHist.avg_session_depth_fidelity_pct.toFixed(1)}%</b> · 最新频次 <b style={{ color: '#ff2436' }}>{fidHist.latest_tpm_fidelity_pct.toFixed(1)}%</b> · 实盘炸板率 <b>{fidHist.live_broken_rate_pct.toFixed(1)}%</b>
                              </div>
                            </div>
                            <svg width={260} height={54} viewBox={`0 0 ${W} ${H}`} style={{ background: '#fafafa', borderRadius: 6, border: '1px solid #f0f0f0' }}>
                              <line x1={8} y1={8 + 0.2 * (H - 16)} x2={W - 8} y2={8 + 0.2 * (H - 16)} stroke="#e5e7eb" strokeDasharray="4,4" />
                              {pts.length >= 2 ? (
                                <>
                                  <polyline fill="none" stroke="#1677ff" strokeWidth={2.2} points={dLine} />
                                  <polyline fill="none" stroke="#ff2436" strokeWidth={2.2} points={tLine} />
                                </>
                              ) : (
                                <>
                                  <circle cx={W / 2 - 12} cy={8 + ((100 - pts[0].avg_depth_fidelity_pct) / 100) * (H - 16)} r={4} fill="#1677ff" />
                                  <circle cx={W / 2 + 12} cy={8 + ((100 - pts[0].avg_tpm_fidelity_pct) / 100) * (H - 16)} r={4} fill="#ff2436" />
                                </>
                              )}
                            </svg>
                          </div>
                        );
                      })()}
                      <div style={{ maxHeight: 330, overflowY: 'auto' }}>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }} className="mono">
                          <thead>
                            <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666', position: 'sticky', top: 0 }}>
                              <th style={{ padding: '6px 8px' }}>标的(分层)</th>
                              <th style={{ padding: '6px 5px' }}>实盘/仿真价</th>
                              <th style={{ padding: '6px 5px' }}>20日ADV</th>
                              <th style={{ padding: '6px 5px' }}>五档金额(实/拟)</th>
                              <th style={{ padding: '6px 5px' }}>深度比</th>
                              <th style={{ padding: '6px 5px' }}>价差(bp)</th>
                              <th style={{ padding: '6px 5px' }}>频次TPM(实/拟)</th>
                              <th style={{ padding: '6px 5px' }}>散户/热榜</th>
                              <th style={{ padding: '6px 6px' }}>标定状态</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredCal.map((it) => {
                              const ratio = it.l5_ratio_sim_to_live;
                              const ratioOk = ratio !== null && ratio !== undefined && ratio >= 0.5 && ratio <= 1.8;
                              const ratioPct = ratio !== null && ratio !== undefined ? Math.max(8, Math.min(100, (Math.min(ratio, 2.2) / 2.2) * 100)) : 0;
                              return (
                                <tr
                                  key={it.symbol}
                                  style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                                  onClick={() => {
                                    onSelectSymbol(it.symbol);
                                    onClose();
                                  }}
                                >
                                  <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}>
                                    <b>{it.name}</b> <span className="muted" style={{ fontSize: 9.5 }}>{PRO_TIER_CN[it.cap_tier] || it.cap_tier}</span>
                                  </td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>¥{fmtNum(it.live_price)} / ¥{fmtNum(it.sim_price)}</td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>{(it.adv_20d_wan / 10000).toFixed(2)}亿</td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>{fmtMoney(it.live_l5_rmb)} / {fmtMoney(it.sim_l5_rmb)}</td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>
                                    {ratio !== null && ratio !== undefined && Number.isFinite(ratio) ? (
                                      <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                                        <span style={{ fontWeight: 700, minWidth: 34, color: ratioOk ? '#009c67' : '#d46b08' }}>
                                          {ratio.toFixed(2)}x
                                        </span>
                                        <div style={{ width: 32, height: 5, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden' }}>
                                          <div style={{ width: `${ratioPct}%`, height: '100%', background: ratioOk ? '#009c67' : '#fa8c16' }} />
                                        </div>
                                      </div>
                                    ) : (
                                      <span className="muted">基线标定</span>
                                    )}
                                  </td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>{it.live_spread_bps.toFixed(1)}/{it.sim_spread_bps.toFixed(1)}</td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>
                                    {it.live_trades_per_min.toFixed(1)} / <b>{it.sim_effective_tpm.toFixed(1)}</b>
                                  </td>
                                  <td style={{ padding: '5px 5px', whiteSpace: 'nowrap' }}>
                                    {it.live_retail_share_pct.toFixed(0)}%
                                    {it.ths_hot_rank != null && <span style={{ marginLeft: 3, color: '#cf1322', fontWeight: 700 }}>🔥#{it.ths_hot_rank}</span>}
                                  </td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>
                                    <span
                                      className="tag-mini"
                                      style={{
                                        background: it.book_valid_continuous ? '#e6f7ee' : '#f5f5f5',
                                        color: it.book_valid_continuous ? '#007a50' : '#666',
                                        fontSize: 9.5,
                                      }}
                                    >
                                      {it.book_valid_continuous ? '连续对齐' : 'ADV/缓存'}
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {realismSub === 'history' && history && (() => {
                const pts = history.points || [];
                const scores = pts.map((p) => p.overall_score);
                const maxSc = scores.length > 0 ? Math.max(...scores) : 0;
                const minSc = scores.length > 0 ? Math.min(...scores) : 0;
                const PILLAR_META: Array<[string, string, string]> = [
                  ['L2_ORDERBOOK', 'L2', '#1677ff'],
                  ['STYLIZED_FACTS', '事', '#722ed1'],
                  ['TAPE_MICROSTRUCTURE', '逐', '#fa541c'],
                  ['CROSS_STOCK_CORR', '联', '#13c2c2'],
                  ['INTRADAY_REGIME', 'U', '#faad14'],
                  ['EXCHANGE_INTEGRITY', '制', '#009c67'],
                ];
                const W = 980;
                const H = 190;
                const pL = 38;
                const pR = 20;
                const pT = 18;
                const pB = 26;
                const cW = W - pL - pR;
                const cH = H - pT - pB;
                const yMin = Math.max(40, Math.floor((Math.min(minSc || 70, history.drift_threshold_score || 78) - 6) / 5) * 5);
                const yMax = 102;
                const xOf = (i: number) => pL + (pts.length <= 1 ? cW / 2 : (i / (pts.length - 1)) * cW);
                const yOf = (v: number) => pT + ((yMax - Math.max(yMin, Math.min(yMax, v))) / Math.max(1, yMax - yMin)) * cH;
                const overallPoly = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.overall_score).toFixed(1)}`).join(' ');
                const areaPath =
                  pts.length >= 2
                    ? `M ${xOf(0).toFixed(1)},${(pT + cH).toFixed(1)} ` +
                      pts.map((p, i) => `L ${xOf(i).toFixed(1)},${yOf(p.overall_score).toFixed(1)}`).join(' ') +
                      ` L ${xOf(pts.length - 1).toFixed(1)},${(pT + cH).toFixed(1)} Z`
                    : '';
                const activeIdx = histHoverIdx !== null && histHoverIdx < pts.length ? histHoverIdx : pts.length > 0 ? pts.length - 1 : null;
                const activePt = activeIdx !== null ? pts[activeIdx] : null;
                const yTicks = [100, 90, 85, history.drift_threshold_score || 78, yMin].filter((v, idx, arr) => v >= yMin && v <= 100 && arr.indexOf(v) === idx);

                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 5-Card History Telemetry KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(0, 1fr))', gap: 8 }} className="mono">
                      <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#cf1322' }}>最新综合拟真分</div>
                        <div style={{ fontSize: 16, fontWeight: 800, color: '#ff2436', marginTop: 2 }}>
                          {history.latest_overall_score.toFixed(1)}{' '}
                          <span style={{ fontSize: 11, fontWeight: 700 }}>{pts.length > 0 ? `${pts[pts.length - 1].grade}级` : ''}</span>
                        </div>
                      </div>
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#1d39c4' }}>会话平均分 ({history.samples_count}次)</div>
                        <div style={{ fontSize: 16, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>{history.avg_session_score.toFixed(1)}</div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#007a50' }}>区间峰值 / 低谷</div>
                        <div style={{ fontSize: 14.5, fontWeight: 800, color: '#009c67', marginTop: 3 }}>
                          {maxSc.toFixed(1)} <span style={{ color: '#999', fontWeight: 400 }}>/</span>{' '}
                          <span style={{ color: minSc < history.drift_threshold_score ? '#cf1322' : '#555' }}>{minSc.toFixed(1)}</span>
                        </div>
                      </div>
                      <div style={{ background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#ad6800' }}>累计自动自愈</div>
                        <div style={{ fontSize: 16, fontWeight: 800, color: '#d46b08', marginTop: 2 }}>{history.total_auto_heals} 次</div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #e5e7eb', borderRadius: 8, padding: '7px 10px' }}>
                        <div style={{ fontSize: 10.5, color: '#555' }}>巡检周期 / 漂移阈值</div>
                        <div style={{ fontSize: 14, fontWeight: 800, color: '#222', marginTop: 3 }}>
                          {Math.round(history.interval_sec)}s · &lt;{history.drift_threshold_score.toFixed(0)}分
                        </div>
                      </div>
                    </div>

                    {/* Interactive Multi-Check Fidelity Trend SVG */}
                    {pts.length > 0 && (
                      <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: '10px 12px', background: '#fff' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <b style={{ fontSize: 12.5, color: '#222' }}>📈 6支柱综合拟真度历史趋势 &amp; 自愈事件时间轴</b>
                            <span className="muted mono" style={{ fontSize: 11 }}>
                              红线=总分 · 绿虚线=85分S级优良线 · 橙虚线={history.drift_threshold_score.toFixed(0)}分自愈线 · ◆=触发自愈
                            </span>
                          </div>
                          <button
                            type="button"
                            className={`q-pill ${histShowPillars ? 'active' : ''}`}
                            style={{ fontSize: 11, height: 22 }}
                            onClick={() => setHistShowPillars((v) => !v)}
                          >
                            {histShowPillars ? '✓ 隐藏6支柱分线' : '＋ 叠加6支柱分线'}
                          </button>
                        </div>

                        <svg
                          viewBox={`0 0 ${W} ${H}`}
                          style={{ width: '100%', height: 190, display: 'block', background: '#fafcff', borderRadius: 6, border: '1px solid #eef2f8' }}
                          onMouseLeave={() => setHistHoverIdx(null)}
                        >
                          <defs>
                            <linearGradient id="realismHistAreaGrad" x1="0" y1="0" x2="0" y2="1">
                              <stop offset="0%" stopColor="#ff2436" stopOpacity="0.20" />
                              <stop offset="100%" stopColor="#ff2436" stopOpacity="0.01" />
                            </linearGradient>
                          </defs>
                          {/* Horizontal grid & threshold lines */}
                          {yTicks.map((tv) => {
                            const y = yOf(tv);
                            const isExcellent = Math.abs(tv - 85) < 0.1;
                            const isDrift = Math.abs(tv - history.drift_threshold_score) < 0.1;
                            return (
                              <g key={`yt-${tv}`}>
                                <line
                                  x1={pL}
                                  y1={y}
                                  x2={W - pR}
                                  y2={y}
                                  stroke={isExcellent ? '#009c67' : isDrift ? '#fa8c16' : '#e8edf5'}
                                  strokeWidth={isExcellent || isDrift ? 1.15 : 0.8}
                                  strokeDasharray={isExcellent || isDrift ? '5,4' : undefined}
                                />
                                <text x={pL - 5} y={y + 3.5} textAnchor="end" fontSize={10} fill={isExcellent ? '#009c67' : isDrift ? '#d46b08' : '#888'}>
                                  {Math.round(tv)}
                                </text>
                              </g>
                            );
                          })}
                          {/* Optional 6-Pillar overlay trajectories */}
                          {histShowPillars && pts.length >= 2 && PILLAR_META.map(([pk, , col]) => {
                            const linePts = pts
                              .map((p, i) => {
                                const val = p.pillar_scores?.[pk];
                                return val !== undefined ? `${xOf(i).toFixed(1)},${yOf(val).toFixed(1)}` : null;
                              })
                              .filter(Boolean)
                              .join(' ');
                            return linePts ? (
                              <polyline key={pk} fill="none" stroke={col} strokeWidth={1.3} strokeOpacity={0.72} points={linePts} />
                            ) : null;
                          })}
                          {/* Main Overall Score Area & Polyline */}
                          {areaPath && <path d={areaPath} fill="url(#realismHistAreaGrad)" />}
                          {pts.length >= 2 && <polyline fill="none" stroke="#ff2436" strokeWidth={2.4} strokeLinejoin="round" points={overallPoly} />}
                          {/* Active hover vertical guideline */}
                          {activeIdx !== null && (
                            <line
                              x1={xOf(activeIdx)}
                              y1={pT}
                              x2={xOf(activeIdx)}
                              y2={pT + cH}
                              stroke="#1677ff"
                              strokeWidth={1}
                              strokeDasharray="3,3"
                            />
                          )}
                          {/* Data points + auto-heal diamonds + hover hit zones */}
                          {pts.map((p, i) => {
                            const cx = xOf(i);
                            const cy = yOf(p.overall_score);
                            const isAct = activeIdx === i;
                            return (
                              <g key={`hp-${i}`} style={{ cursor: 'pointer' }} onMouseEnter={() => setHistHoverIdx(i)}>
                                <rect
                                  x={cx - Math.max(8, cW / Math.max(2, pts.length * 2))}
                                  y={pT}
                                  width={Math.max(16, cW / Math.max(1, pts.length))}
                                  height={cH}
                                  fill="transparent"
                                />
                                {p.auto_healed ? (
                                  <polygon
                                    points={`${cx},${cy - 6} ${cx + 6},${cy} ${cx},${cy + 6} ${cx - 6},${cy}`}
                                    fill="#faad14"
                                    stroke="#ad6800"
                                    strokeWidth={1.4}
                                  />
                                ) : (
                                  <circle
                                    cx={cx}
                                    cy={cy}
                                    r={isAct ? 4.5 : 2.8}
                                    fill={p.overall_score >= 85 ? '#ff2436' : '#1677ff'}
                                    stroke="#fff"
                                    strokeWidth={1.2}
                                  />
                                )}
                              </g>
                            );
                          })}
                          {/* X-axis timestamp ticks (first / quarter / mid / three-quarter / last) */}
                          {Array.from(new Set([0, Math.floor(pts.length * 0.25), Math.floor(pts.length * 0.5), Math.floor(pts.length * 0.75), pts.length - 1]))
                            .filter((i) => i >= 0 && i < pts.length)
                            .map((i) => (
                              <text key={`xt-${i}`} x={xOf(i)} y={H - 7} textAnchor="middle" fontSize={10} fill="#777">
                                {pts[i].cst_time}
                              </text>
                            ))}
                        </svg>

                        {/* Hover / Latest Selected Snapshot 6-Pillar Readout Strip */}
                        {activePt && (
                          <div
                            className="mono"
                            style={{
                              marginTop: 7,
                              padding: '6px 10px',
                              background: '#f8fafc',
                              border: '1px solid #e6edf5',
                              borderRadius: 6,
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              flexWrap: 'wrap',
                              gap: 8,
                              fontSize: 11,
                            }}
                          >
                            <span>
                              <b>⏱ {activePt.cst_time}</b> · 总分{' '}
                              <b style={{ color: activePt.overall_score >= 85 ? '#ff2436' : '#1677ff' }}>
                                {activePt.overall_score.toFixed(1)} ({activePt.grade}级)
                              </b>
                              {activePt.auto_healed && <span style={{ marginLeft: 6, color: '#d46b08', fontWeight: 700 }}>◆ 已触发自动自愈</span>}
                            </span>
                            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', alignItems: 'center' }}>
                              {PILLAR_META.map(([pk, lbl, col]) => {
                                const val = activePt.pillar_scores?.[pk];
                                if (val === undefined) return null;
                                return (
                                  <span
                                    key={pk}
                                    style={{
                                      padding: '1px 5px',
                                      borderRadius: 3,
                                      fontSize: 10.5,
                                      fontWeight: 700,
                                      background: `${col}14`,
                                      color: col,
                                      border: `1px solid ${col}33`,
                                    }}
                                  >
                                    {lbl}:{val.toFixed(0)}
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Detailed Audit History Table with 6-Pillar Compact Badges */}
                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '7px 10px' }}>巡检时间</th>
                            <th style={{ padding: '7px 6px' }}>综合分 / 评级</th>
                            <th style={{ padding: '7px 6px' }}>6支柱快照 (L2/事/逐/联/U/制)</th>
                            <th style={{ padding: '7px 6px' }}>自愈状态</th>
                            <th style={{ padding: '7px 6px' }}>漂移与说明</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pts.length === 0 ? (
                            <tr>
                              <td colSpan={5} style={{ padding: 14, textAlign: 'center', color: '#888' }}>
                                暂无巡检历史，点击上方「立即后台漂移巡检」生成第一条快照。
                              </td>
                            </tr>
                          ) : (
                            [...pts].reverse().map((pt, idx) => (
                              <tr key={idx} style={{ borderBottom: '1px solid #f2f2f2', background: pt.auto_healed ? '#fffdf5' : undefined }}>
                                <td style={{ padding: '6px 10px', whiteSpace: 'nowrap' }}>{pt.cst_time}</td>
                                <td style={{ padding: '6px 6px', fontWeight: 700, whiteSpace: 'nowrap', color: pt.overall_score >= 85 ? '#ff2436' : '#1677ff' }}>
                                  {pt.overall_score.toFixed(1)} ({pt.grade}级)
                                </td>
                                <td style={{ padding: '6px 6px' }}>
                                  <div style={{ display: 'flex', gap: 3, flexWrap: 'nowrap' }}>
                                    {PILLAR_META.map(([pk, lbl]) => {
                                      const v = pt.pillar_scores?.[pk];
                                      if (v === undefined) return null;
                                      const fg = v >= 85 ? '#009c67' : v >= 70 ? '#1677ff' : '#cf1322';
                                      const bg = v >= 85 ? '#e6f7ee' : v >= 70 ? '#e6f4ff' : '#fff1f0';
                                      return (
                                        <span
                                          key={pk}
                                          style={{
                                            fontSize: 10,
                                            fontWeight: 700,
                                            padding: '1px 4px',
                                            borderRadius: 3,
                                            background: bg,
                                            color: fg,
                                            border: `1px solid ${fg}30`,
                                          }}
                                        >
                                          {lbl}{Math.round(v)}
                                        </span>
                                      );
                                    })}
                                  </div>
                                </td>
                                <td style={{ padding: '6px 6px', whiteSpace: 'nowrap' }}>
                                  {pt.auto_healed ? <span style={{ color: '#d46b08', fontWeight: 700 }}>◆ 自动修复</span> : <span className="down">✓ 监控正常</span>}
                                </td>
                                <td style={{ padding: '6px 6px', color: '#555' }}>
                                  <span>{pt.trigger_reason || '周期巡检'}</span>
                                  {pt.drifted_depth_symbols && pt.drifted_depth_symbols.length > 0 && (
                                    <span className="muted" style={{ marginLeft: 6, fontSize: 10.5 }}>
                                      [漂移:{pt.drifted_depth_symbols.slice(0, 3).join(',')}]
                                    </span>
                                  )}
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}
            </>
          )}

          {/* ==================== TAB 3: SHORTLINE RADAR, EMOTION CYCLE & IMPACT MATRIX ==================== */}
          {tab === 'radar' && (
            <>
              {emotion && (
                <div style={{ border: '1px solid #ffe0db', background: '#fffaf8', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                    <div>
                      <b style={{ fontSize: 14, color: '#cf1322' }}>
                        🌡️ A 股短线情绪周期：{emotion.cycle_cn} ({emotion.emotion_score.toFixed(0)}分)
                      </b>
                      <span className="mono" style={{ marginLeft: 12, fontSize: 12 }}>
                        实盘涨停 <b className="up">{emotion.live_limit_up_count}</b> / 跌停 <b className="down">{emotion.live_limit_down_count}</b> · 最高连板 <b>{emotion.live_max_streak}板</b> · 封板成功率 <b>{emotion.sim_seal_success_rate_pct.toFixed(0)}%</b> · 建议仓位上限 <b>{emotion.suggested_position_cap_pct.toFixed(0)}%</b>
                      </span>
                    </div>
                  </div>
                  <div style={{ fontSize: 12, color: '#555', marginTop: 4 }}>{emotion.strategy_playbook || emotion.summary}</div>
                </div>
              )}

              {/* Full-Pool 26-Stock Main-Force Tactical, CVD Divergence & Margin Crowding Scanner */}
              {tacticalScan && (
                <div style={{ border: '1px solid #d9d0ff', background: '#faf8ff', borderRadius: 8, padding: 10 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
                    <div>
                      <b style={{ fontSize: 13, color: '#531dab' }}>
                        🎯 全池 {tacticalScan.symbols_scanned} 股主力盘口战术 · CVD 背离 · 两融拥挤度扫描台
                      </b>
                      <span className="mono" style={{ marginLeft: 10, fontSize: 11.5, color: '#555' }}>
                        战术 <b>{tacticalScan.active_playbooks_count}</b> · 底背离 <b className="up">{tacticalScan.bullish_absorption_count}</b> · 顶背离 <b className="down">{tacticalScan.bearish_distribution_count}</b> · 假墙/冰山 <b>{tacticalScan.spoof_or_iceberg_count}</b> · 两融热 <b style={{ color: '#d46b08' }}>{tacticalScan.crowded_margin_count}</b>
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 5 }}>
                      {(
                        [
                          ['ALL', '全部'],
                          ['DIV', 'CVD背离'],
                          ['WALL', '战术/假墙/冰山'],
                          ['MARGIN', '两融偏热'],
                        ] as const
                      ).map(([k, lbl]) => (
                        <button
                          key={k}
                          className={`q-pill ${scanFilter === k ? 'active' : ''}`}
                          style={{ fontSize: 11 }}
                          onClick={() => setScanFilter(k)}
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div style={{ maxHeight: 220, overflowY: 'auto', background: '#fff', borderRadius: 6, border: '1px solid #ede9fe' }}>
                    <table className="blotter-table" style={{ fontSize: 11.5 }}>
                      <thead>
                        <tr>
                          <th>标的</th>
                          <th>现价/涨幅</th>
                          <th>主力战术 / CVD背离</th>
                          <th>机构CVD</th>
                          <th>两融拥挤</th>
                          <th>异动标签</th>
                        </tr>
                      </thead>
                      <tbody>
                        {tacticalScan.items
                          .filter((it) => {
                            if (scanFilter === 'DIV') return it.cvd_divergence === 'BULLISH_ABSORPTION' || it.cvd_divergence === 'BEARISH_DISTRIBUTION';
                            if (scanFilter === 'WALL') return it.active_tactical_play !== 'NONE' || it.spoof_wall_active || !!it.iceberg_active_side;
                            if (scanFilter === 'MARGIN') return it.margin_crowding_score >= 48;
                            return true;
                          })
                          .slice(0, 14)
                          .map((it) => (
                            <tr
                              key={it.symbol}
                              style={{ cursor: 'pointer' }}
                              onClick={() => {
                                onSelectSymbol(it.symbol);
                                onClose();
                              }}
                              title="点击切换至该股 K 线与盘口"
                            >
                              <td>
                                <b>{it.name}</b> <span className="muted mono">{it.symbol.slice(2)}</span>
                              </td>
                              <td className={`mono ${it.change_pct >= 0 ? 'up' : 'down'}`}>
                                ¥{it.last_price.toFixed(2)} ({it.change_pct >= 0 ? '+' : ''}{it.change_pct.toFixed(2)}%)
                              </td>
                              <td>
                                <span
                                  style={{
                                    color:
                                      it.cvd_divergence === 'BULLISH_ABSORPTION'
                                        ? '#cf1322'
                                        : it.cvd_divergence === 'BEARISH_DISTRIBUTION'
                                          ? '#009c67'
                                          : '#555',
                                    fontWeight: it.cvd_divergence !== 'NEUTRAL' ? 700 : 400,
                                  }}
                                >
                                  {it.active_tactical_play !== 'NONE' ? `${it.tactical_play_cn} · ` : ''}{it.cvd_divergence_cn}
                                </span>
                              </td>
                              <td className={`mono ${it.inst_cvd_rmb >= 0 ? 'up' : 'down'}`}>
                                {it.inst_cvd_rmb >= 0 ? '+' : ''}{(it.inst_cvd_rmb / 1e4).toFixed(1)}万
                              </td>
                              <td className="mono">
                                <span
                                  style={{
                                    color: it.margin_crowding_score >= 72 ? '#cf1322' : it.margin_crowding_score >= 48 ? '#d46b08' : '#666',
                                    fontWeight: it.margin_crowding_score >= 48 ? 700 : 400,
                                  }}
                                >
                                  {it.margin_crowding_score.toFixed(0)} · {it.margin_crowding_label}
                                </span>
                              </td>
                              <td>
                                <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                                  {it.signal_tags.length > 0 ? (
                                    it.signal_tags.map((tg, idx) => (
                                      <span
                                        key={idx}
                                        style={{
                                          padding: '1px 5px',
                                          borderRadius: 3,
                                          fontSize: 10.5,
                                          background: '#f3e8ff',
                                          color: '#6b21a8',
                                          fontWeight: 600,
                                        }}
                                      >
                                        {tg}
                                      </span>
                                    ))
                                  ) : (
                                    <span className="muted">常态均衡</span>
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.6fr', gap: 12 }}>
                {/* Shortline Radar */}
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 10 }}>
                  <b style={{ fontSize: 13, display: 'block', marginBottom: 8 }}>
                    ⚡ 全市场短线精灵实时异动流 ({radar?.events.length || 0})
                  </b>
                  <div style={{ maxHeight: 460, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 5 }}>
                    {radar && radar.events.length > 0 ? (
                      radar.events.map((ev) => (
                        <div
                          key={ev.event_id}
                          onClick={() => {
                            onSelectSymbol(ev.symbol);
                            onClose();
                          }}
                          style={{
                            padding: '6px 8px',
                            borderRadius: 5,
                            background: '#fafafa',
                            border: '1px solid #f0f0f0',
                            cursor: 'pointer',
                            fontSize: 11.5,
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between' }} className="mono">
                            <span>
                              <b className={ev.direction === 'BULL' ? 'up' : ev.direction === 'BEAR' ? 'down' : ''}>
                                [{ev.label_cn}]
                              </b>{' '}
                              <b>{ev.name}</b> ¥{fmtNum(ev.price)} ({ev.change_pct >= 0 ? '+' : ''}{ev.change_pct.toFixed(2)}%)
                            </span>
                            <span className="muted">{ev.time_str}</span>
                          </div>
                          <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{ev.detail}</div>
                        </div>
                      ))
                    ) : (
                      <div className="muted" style={{ padding: 14, textAlign: 'center' }}>
                        等待盘面异动事件（火箭发射/大笔扫货/登榜被看见/封板/炸板/监管）...
                      </div>
                    )}
                  </div>
                </div>

                {/* Cross-Cap Impact Matrix */}
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 10 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
                    <b style={{ fontSize: 13 }}>💥 跨盘股大单真实冲击对比矩阵 (分层抽样)</b>
                    <div style={{ display: 'flex', gap: 4, alignItems: 'center', flexWrap: 'wrap' }}>
                      {[20, 100, 300, 1000].map((wan) => {
                        const activePreset = Math.round((impactMatrix?.order_rmb || 0) / 10_000) === wan;
                        return (
                          <button
                            key={wan}
                            className={`q-pill ${activePreset ? 'active' : ''}`}
                            style={{ fontSize: 10.5, padding: '1px 6px', height: 22 }}
                            disabled={impactBusy}
                            onClick={() => handleRunImpactMatrix(wan)}
                          >
                            ¥{wan}万
                          </button>
                        );
                      })}
                      <input
                        className="ticket-input mono"
                        style={{ width: 58, height: 22, fontSize: 11 }}
                        type="number"
                        value={impactOrderWan}
                        onChange={(e) => setImpactOrderWan(e.target.value)}
                      />
                      <span style={{ fontSize: 11 }}>万</span>
                      <button className="ctrl-btn danger" style={{ height: 22, fontSize: 11, padding: '0 8px' }} disabled={impactBusy} onClick={() => handleRunImpactMatrix()}>
                        {impactBusy ? '测算中' : '测算'}
                      </button>
                    </div>
                  </div>

                  {/* Tier-Stratified Slippage & Depth Comparison Cards */}
                  {impactMatrix?.tier_summary && impactMatrix.tier_summary.length > 0 && (() => {
                    const tiers = impactMatrix.tier_summary;
                    const maxSlip = Math.max(20, ...tiers.flatMap((t) => [t.avg_buy_slippage_bps, t.avg_sell_slippage_bps]));
                    const tierMeta: Record<string, { bg: string; border: string; badgeBg: string; badgeFg: string }> = {
                      MICRO: { bg: '#fff5f5', border: '#ffd6d6', badgeBg: '#ffebe9', badgeFg: '#cf1322' },
                      SMALL: { bg: '#fffaf0', border: '#ffe4b5', badgeBg: '#fff1d6', badgeFg: '#d46b08' },
                      MID: { bg: '#f4f8ff', border: '#d6e4ff', badgeBg: '#e6f0ff', badgeFg: '#1677ff' },
                      MEGA: { bg: '#f6f8fa', border: '#e5e7eb', badgeBg: '#eaeef2', badgeFg: '#374151' },
                    };
                    return (
                      <div style={{ marginBottom: 8 }}>
                        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${tiers.length}, minmax(0, 1fr))`, gap: 6, marginBottom: 6 }}>
                          {tiers.map((t) => {
                            const st = tierMeta[t.cap_tier] || tierMeta.MEGA;
                            const isSel = impactTierFilter === t.cap_tier;
                            const buyW = Math.min(100, (t.avg_buy_slippage_bps / maxSlip) * 100);
                            const sellW = Math.min(100, (t.avg_sell_slippage_bps / maxSlip) * 100);
                            return (
                              <div
                                key={t.cap_tier}
                                onClick={() => setImpactTierFilter(isSel ? 'ALL' : (t.cap_tier as 'MICRO' | 'SMALL' | 'MID' | 'MEGA'))}
                                title="点击按该盘股分层筛选下方明细"
                                style={{
                                  border: `1px solid ${isSel ? st.badgeFg : st.border}`,
                                  background: st.bg,
                                  borderRadius: 6,
                                  padding: '6px 7px',
                                  cursor: 'pointer',
                                  boxShadow: isSel ? `0 0 0 1px ${st.badgeFg}` : 'none',
                                }}
                              >
                                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
                                  <span style={{ fontSize: 10.5, fontWeight: 700, padding: '1px 5px', borderRadius: 3, background: st.badgeBg, color: st.badgeFg }}>
                                    {t.tier_label_cn} ({t.stock_count})
                                  </span>
                                  {t.exhaustion_count > 0 && (
                                    <span style={{ fontSize: 9.5, fontWeight: 700, color: '#cf1322', background: '#ffe4e6', padding: '0 4px', borderRadius: 3 }}>
                                      击穿{t.exhaustion_count}
                                    </span>
                                  )}
                                </div>
                                <div className="mono" style={{ fontSize: 10, color: '#555', marginBottom: 4 }}>
                                  1%容量 <b>{fmtMoney(t.avg_band_1pct_rmb)}</b>
                                </div>
                                <div className="mono" style={{ fontSize: 10, display: 'flex', justifyContent: 'space-between', color: '#cf1322' }}>
                                  <span>买扫 {t.avg_buy_slippage_bps.toFixed(1)}bp</span>
                                  <span>{t.avg_buy_fill_pct.toFixed(0)}%</span>
                                </div>
                                <div style={{ height: 4, background: '#f0f0f0', borderRadius: 2, overflow: 'hidden', marginBottom: 3 }}>
                                  <div style={{ width: `${Math.max(buyW, t.avg_buy_slippage_bps > 0 ? 4 : 0)}%`, height: '100%', background: '#e53935' }} />
                                </div>
                                <div className="mono" style={{ fontSize: 10, display: 'flex', justifyContent: 'space-between', color: '#009c67' }}>
                                  <span>卖砸 {t.avg_sell_slippage_bps.toFixed(1)}bp</span>
                                  <span>{t.avg_sell_fill_pct.toFixed(0)}%</span>
                                </div>
                                <div style={{ height: 4, background: '#f0f0f0', borderRadius: 2, overflow: 'hidden' }}>
                                  <div style={{ width: `${Math.max(sellW, t.avg_sell_slippage_bps > 0 ? 4 : 0)}%`, height: '100%', background: '#00a870' }} />
                                </div>
                              </div>
                            );
                          })}
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, background: '#f8fafc', border: '1px solid #e5e7eb', borderRadius: 5, padding: '4px 8px', fontSize: 11, color: '#475569' }}>
                          <span style={{ flex: 1, minWidth: 220 }}>{impactMatrix.summary}</span>
                          <div style={{ display: 'flex', gap: 3 }}>
                            {(['ALL', 'MICRO', 'SMALL', 'MID', 'MEGA'] as const).map((tk) => (
                              <button
                                key={tk}
                                className={`q-pill ${impactTierFilter === tk ? 'active' : ''}`}
                                style={{ fontSize: 10, padding: '0 5px', height: 20 }}
                                onClick={() => setImpactTierFilter(tk)}
                              >
                                {tk === 'ALL' ? '全分层' : PRO_TIER_CN[tk] || tk}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    );
                  })()}

                  <div style={{ maxHeight: 280, overflowY: 'auto' }}>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '5px 6px' }}>标的(分层)</th>
                          <th style={{ padding: '5px 6px' }}>1%容量 / ADV</th>
                          <th style={{ padding: '5px 6px' }}>买五 / 卖五</th>
                          <th style={{ padding: '5px 6px' }}>买入滑点</th>
                          <th style={{ padding: '5px 6px' }}>卖出滑点</th>
                          <th style={{ padding: '5px 6px' }}>散户入场</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(impactMatrix?.rows || [])
                          .filter((r) => impactTierFilter === 'ALL' || r.cap_tier === impactTierFilter)
                          .map((r) => {
                            const tierColor =
                              r.cap_tier === 'MICRO'
                                ? { bg: '#ffebe9', fg: '#cf1322' }
                                : r.cap_tier === 'SMALL'
                                  ? { bg: '#fff1d6', fg: '#d46b08' }
                                  : r.cap_tier === 'MID'
                                    ? { bg: '#e6f0ff', fg: '#1677ff' }
                                    : { bg: '#eaeef2', fg: '#4b5563' };
                            return (
                              <tr
                                key={r.symbol}
                                style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                                onClick={() => {
                                  onSelectSymbol(r.symbol);
                                  onClose();
                                }}
                                title="点击跳转至该股盘口实测"
                              >
                                <td style={{ padding: '5px 6px' }}>
                                  <b>{r.name}</b>{' '}
                                  <span style={{ fontSize: 9.5, fontWeight: 700, padding: '1px 4px', borderRadius: 3, background: tierColor.bg, color: tierColor.fg }}>
                                    {PRO_TIER_CN[r.cap_tier] || r.cap_tier}
                                  </span>
                                </td>
                                <td style={{ padding: '5px 6px' }}>
                                  <b>{fmtMoney(r.band_1pct_rmb)}</b> <span className="muted">/ {fmtMoney(r.adv_20d_rmb)}</span>
                                </td>
                                <td style={{ padding: '5px 6px' }}>{fmtMoney(r.bid5_rmb)} / {fmtMoney(r.ask5_rmb)}</td>
                                <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }} className={r.buy_exhausts_book ? 'up' : ''}>
                                  {r.buy_slippage_bps.toFixed(1)}bp ({r.buy_fill_pct.toFixed(0)}%)
                                  {r.buy_exhausts_book && <span style={{ marginLeft: 3, fontSize: 9.5, fontWeight: 700, color: '#cf1322' }}>击穿</span>}
                                </td>
                                <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }} className={r.sell_exhausts_book ? 'down' : ''}>
                                  {r.sell_slippage_bps.toFixed(1)}bp ({r.sell_fill_pct.toFixed(0)}%)
                                  {r.sell_exhausts_book && <span style={{ marginLeft: 3, fontSize: 9.5, fontWeight: 700, color: '#009c67' }}>击穿</span>}
                                </td>
                                <td style={{ padding: '5px 6px' }}>{r.retail_entry_rate_mult.toFixed(2)}x</td>
                              </tr>
                            );
                          })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </>
          )}

          {/* ==================== TAB 4: SURVEILLANCE, STRESS TEST & TCA ==================== */}
          {tab === 'risk' && (
            <>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                {/* Surveillance Summary + 4-Tier Gauge + 7-Rule SSE/SZSE Red-Line Matrix */}
                {(() => {
                  const rScore = Number(surv?.risk_score ?? 0);
                  const rColor = rScore >= 75 ? '#cf1322' : rScore >= 50 ? '#fa541c' : rScore >= 25 ? '#d46b08' : '#009c67';
                  const ruleMeta: Array<{ code: string; short: string; tip: string }> = [
                    { code: 'PULL_UP_DUMP', short: '拉抬打压', tip: surv?.strict_mode ? '扫穿≥3档或拉砸≥1.2%' : '扫穿≥4档或连续拉砸≥2.0%' },
                    { code: 'SPOOFING_CANCEL', short: '闪撤幌骗', tip: '大额可见压托单快速撤销诱多/诱空' },
                    { code: 'LIMIT_SEAL_CANCEL', short: '涨跌停撤封', tip: '涨跌停价大额排板后频繁撤销' },
                    { code: 'HIGH_FREQ_STORM', short: '高频风暴', tip: '60s 异常高频报单或频繁撤单' },
                    { code: 'TAIL_MANIPULATION', short: '尾盘拉抬', tip: '14:50–15:00 大额主动扫单影响收盘价' },
                    { code: 'SELF_TRADE_WASH', short: '对倒自成交', tip: '同账户反向自成交触发 STP 拦截' },
                    { code: 'DOMINANT_FLOW', short: '大比例控盘', tip: '单股成交占比过高疑似坐庄操控' },
                  ];
                  const hitMap = surv?.rule_hit_counts || {};
                  const latestViol = surv?.recent_violations?.[0];
                  return (
                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <b style={{ fontSize: 13.5 }}>🏛️ 沪深交易所 7 大操盘监控 &amp; 四级处罚</b>
                        <span
                          className="mono"
                          style={{
                            padding: '1px 7px',
                            borderRadius: 4,
                            fontSize: 11,
                            fontWeight: 700,
                            color: rColor,
                            background: rScore >= 50 ? '#fff1f0' : rScore >= 25 ? '#fff7e6' : '#e6f7ee',
                          }}
                        >
                          {rScore.toFixed(1)}/100 · {surv?.enforcement_label || '正常交易状态'}
                        </span>
                      </div>

                      {/* 4-Tier Exchange Sanction Risk Gauge */}
                      <div>
                        <div style={{ position: 'relative', height: 8, background: '#f0f2f5', borderRadius: 4, overflow: 'hidden', marginBottom: 3 }}>
                          <div style={{ width: `${Math.min(100, rScore)}%`, height: '100%', background: rColor, transition: 'width 0.25s' }} />
                          {[25, 50, 75, 95].map((mk) => (
                            <div key={mk} style={{ position: 'absolute', left: `${mk}%`, top: 0, bottom: 0, width: 1, background: 'rgba(255,255,255,0.9)' }} />
                          ))}
                        </div>
                        <div className="mono muted" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9.5 }}>
                          <span>0正常</span>
                          <span>25口头</span>
                          <span>50书面</span>
                          <span>75停买</span>
                          <span>95稽查</span>
                        </div>
                      </div>

                      {/* Live 60s Window Counters + Quick Surveillance Toggles */}
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, fontSize: 11 }} className="mono">
                        <div style={{ display: 'flex', gap: 8 }}>
                          <span style={{ background: '#f8f9fb', padding: '2px 7px', borderRadius: 4, border: '1px solid #edf0f5' }}>
                            近60s报单 <b>{surv?.orders_last_60s ?? 0}</b>
                          </span>
                          <span style={{ background: '#f8f9fb', padding: '2px 7px', borderRadius: 4, border: '1px solid #edf0f5' }}>
                            近60s撤单 <b>{surv?.cancels_last_60s ?? 0}</b>
                          </span>
                          <span style={{ background: '#f8f9fb', padding: '2px 7px', borderRadius: 4, border: '1px solid #edf0f5' }}>
                            累计触警 <b>{surv?.total_violations_count ?? surv?.recent_violations?.length ?? 0}</b>
                          </span>
                        </div>
                        {surv && (
                          <div style={{ display: 'flex', gap: 4 }}>
                            <button
                              type="button"
                              className={`q-pill ${surv.strict_mode ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 21, padding: '0 6px' }}
                              onClick={async () => {
                                const s = await api.configureSurveillance({ strict_mode: !surv.strict_mode });
                                setSurv(s);
                                onNotify(s.strict_mode ? '已切换至严打监管模式' : '已切换至标准监管模式', 'ok');
                              }}
                            >
                              {surv.strict_mode ? '🔥严打:开' : '严打:关'}
                            </button>
                            <button
                              type="button"
                              className={`q-pill ${surv.enabled ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 21, padding: '0 6px' }}
                              onClick={async () => {
                                const s = await api.configureSurveillance({ enabled: !surv.enabled });
                                setSurv(s);
                                onNotify(s.enabled ? '已开启交易所实时监管' : '已关闭实时监管', 'warn');
                              }}
                            >
                              {surv.enabled ? '🛡️监控:开' : '监控:关'}
                            </button>
                          </div>
                        )}
                      </div>

                      {/* 7-Rule SSE/SZSE Red-Line Status Chips */}
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }} className="mono">
                        {ruleMeta.map((rm) => {
                          const cnt = hitMap[rm.code] ?? (surv?.recent_violations?.filter((v) => v.rule_code === rm.code).length || 0);
                          return (
                            <span
                              key={rm.code}
                              title={`${rm.short}（${rm.tip}）`}
                              style={{
                                fontSize: 10.5,
                                fontWeight: 700,
                                padding: '2px 6px',
                                borderRadius: 4,
                                background: cnt > 0 ? '#fff1f0' : '#f6fffa',
                                color: cnt > 0 ? '#cf1322' : '#007a50',
                                border: `1px solid ${cnt > 0 ? '#ffa39e' : '#b7ebcf'}`,
                              }}
                            >
                              {rm.short} {cnt > 0 ? `×${cnt}` : '✓'}
                            </span>
                          );
                        })}
                      </div>

                      {latestViol && (
                        <div style={{ fontSize: 10.5, padding: '4px 7px', borderRadius: 5, background: '#fff7e6', border: '1px solid #ffd591', color: '#ad4e00' }} className="mono">
                          ⚠️ 最近触警 [{latestViol.time_str}] {latestViol.rule_cn} ({latestViol.name})：+{latestViol.points_added.toFixed(0)}分
                        </div>
                      )}

                      <div style={{ display: 'flex', gap: 8, marginTop: 'auto' }}>
                        <button
                          className="ctrl-btn danger"
                          style={{ height: 26, fontSize: 11.5 }}
                          onClick={async () => {
                            const s = await api.configureSurveillance({ acknowledge_and_reset: true });
                            setSurv(s);
                            onNotify('监管风险分已清零并解除限制', 'ok');
                          }}
                        >
                          提交整改申诉(清零)
                        </button>
                        {breaker && (
                          <button
                            className={`ctrl-btn ${breaker.kill_switch_active ? 'success' : ''}`}
                            style={{ height: 26, fontSize: 11.5 }}
                            onClick={async () => {
                              const cb = await api.configureCircuitBreaker({
                                kill_switch_active: !breaker.kill_switch_active,
                                reset_trip: breaker.kill_switch_active,
                              });
                              setBreaker(cb);
                              onNotify(cb.kill_switch_active ? '全局 Kill-Switch 已熔断' : 'Kill-Switch 已解除', 'warn');
                            }}
                          >
                            {breaker.kill_switch_active ? '解除 Kill-Switch' : '激活紧急熔断 Kill-Switch'}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })()}

                {/* Institutional TCA Execution Cost Decomposition & Symbol/Source Attribution */}
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <b style={{ fontSize: 13.5 }}>📊 机构级 TCA 实施缺口与成本归因</b>
                    {tca && (
                      <span className="mono" style={{ fontSize: 11, fontWeight: 700, color: '#1d39c4' }}>
                        总成本 IS {Number(tca.total_implementation_shortfall_bps ?? 0).toFixed(2)} bps · 改善 {tca.price_improved_orders}笔
                      </span>
                    )}
                  </div>
                  {tca ? (() => {
                    const makerP = Math.max(0, Math.min(100, Number(tca.maker_ratio_pct ?? 0)));
                    const takerP = Math.max(0, Math.min(100 - makerP, Number(tca.taker_ratio_pct ?? 0)));
                    const aucP = Math.max(0, 100 - makerP - takerP);
                    const slipCost = Math.max(0, Number(tca.total_slippage_cost_rmb ?? 0));
                    const feeCost = Math.max(0, Number(tca.total_fees_rmb ?? 0));
                    const totCost = Math.max(0.01, slipCost + feeCost);
                    const slipShare = Math.round((slipCost / totCost) * 100);
                    const attrRows = tcaAttrTab === 'symbol' ? tca.by_symbol || [] : tca.by_source || [];
                    return (
                      <>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, fontSize: 11.5 }} className="mono">
                          <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                            <div className="muted" style={{ fontSize: 10 }}>滑点 / 税费拖累</div>
                            <b>{Number(tca.vwap_slippage_bps ?? 0).toFixed(2)} / {Number(tca.fee_drag_bps ?? 0).toFixed(2)} bp</b>
                          </div>
                          <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                            <div className="muted" style={{ fontSize: 10 }}>成交总额 / 笔数</div>
                            <b>{fmtMoney(tca.total_filled_notional)} ({tca.filled_orders}笔)</b>
                          </div>
                          <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                            <div className="muted" style={{ fontSize: 10 }}>滑点元 / 税费元</div>
                            <b>{fmtMoney(tca.total_slippage_cost_rmb)} / {fmtMoney(tca.total_fees_rmb)}</b>
                          </div>
                        </div>

                        {/* Maker/Taker Role Split & Slippage-vs-Fee Cost Decomposition Bars */}
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, fontSize: 10.5 }} className="mono">
                          <div>
                            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                              <span style={{ color: '#007a50' }}>Maker {makerP.toFixed(0)}%</span>
                              <span style={{ color: '#cf1322' }}>Taker {takerP.toFixed(0)}%</span>
                            </div>
                            <div style={{ height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', display: 'flex' }}>
                              <div style={{ width: `${makerP}%`, background: '#009c67' }} />
                              <div style={{ width: `${takerP}%`, background: '#ff4d4f' }} />
                              {aucP > 0 && <div style={{ width: `${aucP}%`, background: '#faad14' }} />}
                            </div>
                          </div>
                          <div>
                            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                              <span style={{ color: '#d46b08' }}>滑点占 {slipShare}%</span>
                              <span style={{ color: '#1d39c4' }}>税费占 {100 - slipShare}%</span>
                            </div>
                            <div style={{ height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', display: 'flex' }}>
                              <div style={{ width: `${slipShare}%`, background: '#fa8c16' }} />
                              <div style={{ width: `${100 - slipShare}%`, background: '#1677ff' }} />
                            </div>
                          </div>
                        </div>

                        {/* Interactive By-Symbol / By-Source TCA Attribution Mini-Table */}
                        <div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                            <span style={{ fontSize: 11, fontWeight: 700, color: '#444' }}>执行成本明细拆解</span>
                            <div style={{ display: 'flex', gap: 4 }}>
                              <button
                                type="button"
                                className={`q-pill ${tcaAttrTab === 'symbol' ? 'active' : ''}`}
                                style={{ fontSize: 10, height: 19, padding: '0 6px' }}
                                onClick={() => setTcaAttrTab('symbol')}
                              >
                                按标的 ({(tca.by_symbol || []).length})
                              </button>
                              <button
                                type="button"
                                className={`q-pill ${tcaAttrTab === 'source' ? 'active' : ''}`}
                                style={{ fontSize: 10, height: 19, padding: '0 6px' }}
                                onClick={() => setTcaAttrTab('source')}
                              >
                                按来源 ({(tca.by_source || []).length})
                              </button>
                            </div>
                          </div>
                          {attrRows.length === 0 ? (
                            <div className="muted" style={{ fontSize: 11, textAlign: 'center', padding: 6 }}>暂无已成交 TCA 归因记录</div>
                          ) : (
                            <div style={{ maxHeight: 92, overflowY: 'auto', border: '1px solid #f0f0f0', borderRadius: 5 }}>
                              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 10.5 }} className="mono">
                                <thead>
                                  <tr style={{ background: '#fafafa', borderBottom: '1px solid #eee', color: '#666', textAlign: 'left' }}>
                                    <th style={{ padding: '3px 6px' }}>{tcaAttrTab === 'symbol' ? '标的' : '来源'}</th>
                                    <th style={{ padding: '3px 4px' }}>成交额</th>
                                    <th style={{ padding: '3px 4px' }}>滑点bp</th>
                                    <th style={{ padding: '3px 4px' }}>税费</th>
                                    <th style={{ padding: '3px 6px', textAlign: 'right' }}>总成本</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {attrRows.slice(0, 6).map((row) => (
                                    <tr key={row.key} style={{ borderBottom: '1px solid #f5f5f5' }}>
                                      <td style={{ padding: '3px 6px', fontWeight: 700, whiteSpace: 'nowrap' }}>
                                        {tcaAttrTab === 'source' ? (PRO_TCA_SOURCE_CN[row.key] || row.key) : row.key} ({row.order_count})
                                      </td>
                                      <td style={{ padding: '3px 4px', whiteSpace: 'nowrap' }}>{fmtMoney(row.filled_notional)}</td>
                                      <td style={{ padding: '3px 4px', whiteSpace: 'nowrap' }} className={row.vwap_slippage_bps > 0 ? 'up' : 'down'}>
                                        {row.vwap_slippage_bps >= 0 ? '+' : ''}{row.vwap_slippage_bps.toFixed(1)}
                                      </td>
                                      <td style={{ padding: '3px 4px', whiteSpace: 'nowrap' }} className="muted">{fmtMoney(row.fees_rmb)}</td>
                                      <td style={{ padding: '3px 6px', textAlign: 'right', fontWeight: 700, whiteSpace: 'nowrap' }}>{row.total_cost_bps.toFixed(1)}bp</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                      </>
                    );
                  })() : (
                    <div className="muted">加载 TCA 数据...</div>
                  )}
                </div>
              </div>

              {/* Institutional VaR / CVaR / Extreme Crash Stress Test & Custom Shock Waterfall */}
              {stress && (() => {
                const scList = (stress.scenarios || []).slice().sort((a, b) => a.market_shock_pct - b.market_shock_pct);
                const maxAbsPnl = Math.max(1000, ...scList.map((s) => Math.abs(s.projected_pnl_rmb || 0)));
                const liveBeta = Number(stress.portfolio_beta_csi300 ?? 1.0);
                const customStockMove = Math.max(-10, Math.min(10, customShockPct * Math.max(0.3, liveBeta)));
                const estCustomPnl = (stress.gross_exposure_rmb || 0) * (customStockMove / 100);
                const estCustomEq = Math.max(0, (stress.net_equity || 0) + estCustomPnl);
                const estCustomPct = stress.net_equity > 0 ? (estCustomPnl / stress.net_equity) * 100 : 0;

                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 10, padding: 12, background: '#fff' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                      <b style={{ fontSize: 13.5 }}>💥 组合 VaR / CVaR 尾部风险与极端股灾情景压力测试</b>
                      <span className="muted mono" style={{ fontSize: 11 }}>
                        净资产 {fmtMoney(stress.net_equity)} · 风险敞口 {fmtMoney(stress.gross_exposure_rmb)} ({Number(stress.gross_exposure_pct ?? 0).toFixed(1)}%)
                      </span>
                    </div>

                    {/* 6-Card Institutional Tail-Risk KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(6, minmax(0, 1fr))', gap: 6, marginBottom: 10 }} className="mono">
                      <div style={{ background: '#fafbfc', border: '1px solid #eceef2', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#6b7280' }}>组合沪深300 Beta</div>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1f2329', marginTop: 2 }}>{liveBeta.toFixed(2)}</div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #eceef2', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#6b7280' }}>年化波动率</div>
                        <div style={{ fontSize: 13.5, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>{Number(stress.portfolio_vol_ann_pct ?? 0).toFixed(1)}%</div>
                      </div>
                      <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#007a50' }}>1日 VaR (95%)</div>
                        <div className="down" style={{ fontSize: 12.5, fontWeight: 800, marginTop: 2 }}>
                          -{fmtMoney(Math.abs(stress.var_95_1d_rmb ?? 0))} ({Number(stress.var_95_1d_pct ?? 0).toFixed(2)}%)
                        </div>
                      </div>
                      <div style={{ background: '#fff7e6', border: '1px solid #ffd591', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#ad4e00' }}>1日 CVaR 期望损失</div>
                        <div style={{ fontSize: 12.5, fontWeight: 800, color: '#d46b08', marginTop: 2 }}>
                          -{fmtMoney(Math.abs(stress.cvar_95_1d_rmb ?? 0))} ({Number(stress.cvar_95_1d_pct ?? 0).toFixed(2)}%)
                        </div>
                      </div>
                      <div style={{ background: '#fff1f0', border: '1px solid #ffa39e', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#cf1322' }}>1日 VaR (99%极端)</div>
                        <div style={{ fontSize: 12.5, fontWeight: 800, color: '#cf1322', marginTop: 2 }}>
                          -{fmtMoney(Math.abs(stress.var_99_1d_rmb ?? 0))} ({Number(stress.var_99_1d_pct ?? 0).toFixed(2)}%)
                        </div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #eceef2', borderRadius: 6, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10, color: '#6b7280' }}>瞬时清仓滑点 / 死盘</div>
                        <div style={{ fontSize: 12, fontWeight: 800, color: '#1f2329', marginTop: 2 }}>
                          {fmtMoney(stress.instant_liquidation_slippage_rmb)} / {fmtMoney(stress.unfillable_illiquid_rmb || 0)}
                        </div>
                      </div>
                    </div>

                    {/* Interactive Custom Market Shock Simulator Slider + Server Re-Run */}
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 10,
                        flexWrap: 'wrap',
                        padding: '7px 10px',
                        marginBottom: 10,
                        borderRadius: 8,
                        background: 'linear-gradient(90deg, #f8faff 0%, #fffaf9 100%)',
                        border: '1px solid #e6eaf2',
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <b style={{ fontSize: 11.5, color: '#1f2329' }}>🎚️ 自定义大盘冲击沙盘</b>
                        <input
                          type="range"
                          min={-10}
                          max={10}
                          step={0.5}
                          value={customShockPct}
                          onChange={(e) => setCustomShockPct(parseFloat(e.target.value))}
                          style={{ width: 150, accentColor: customShockPct < 0 ? '#009c67' : '#ff2436', cursor: 'pointer' }}
                        />
                        <span className={`mono ${customShockPct >= 0 ? 'up' : 'down'}`} style={{ fontWeight: 800, fontSize: 12, minWidth: 48 }}>
                          {customShockPct >= 0 ? '+' : ''}{customShockPct.toFixed(1)}%
                        </span>
                      </div>
                      <div className="mono" style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 11.5, flexWrap: 'wrap' }}>
                        <span>
                          预估组合盈亏:{' '}
                          <b className={estCustomPnl >= 0 ? 'up' : 'down'}>
                            {estCustomPnl >= 0 ? '+' : ''}{fmtMoney(estCustomPnl)} ({estCustomPct >= 0 ? '+' : ''}{estCustomPct.toFixed(2)}%)
                          </b>
                        </span>
                        <span>
                          冲击后权益: <b>{fmtMoney(estCustomEq)}</b>
                        </span>
                        <button
                          type="button"
                          className="ctrl-btn danger"
                          style={{ height: 24, fontSize: 11, fontWeight: 700 }}
                          disabled={stressBusy}
                          onClick={async () => {
                            setStressBusy(true);
                            try {
                              const uniq = Array.from(new Set([-10.0, -7.0, customShockPct, -3.0, 5.0])).sort((a, b) => a - b);
                              const fresh = await api.runStressTest(uniq);
                              setStress(fresh);
                              onNotify(`已按大盘 ${customShockPct >= 0 ? '+' : ''}${customShockPct.toFixed(1)}% 冲击完成全仓精确压力测试`, 'ok');
                            } catch (e: any) {
                              onNotify(`压测重算失败：${e?.message || e}`, 'err');
                            } finally {
                              setStressBusy(false);
                            }
                          }}
                        >
                          {stressBusy ? '重算中...' : '按此冲击服务端精算'}
                        </button>
                      </div>
                    </div>

                    {/* Visual Diverging Crash-Impact Waterfall Bar Chart */}
                    <div style={{ border: '1px solid #edf0f5', borderRadius: 8, padding: '8px 10px', marginBottom: 10, background: '#fafcff' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, fontSize: 11.5 }}>
                        <b style={{ color: '#333' }}>📉 极端行情情景盈亏冲击对比图（严格按主板 ±10% / 双创 ±20% 涨跌停截断）</b>
                        <span className="muted mono" style={{ fontSize: 10.5 }}>绿向左=净值回撤 · 红向右=普涨弹性</span>
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                        {scList.map((sc) => {
                          const pnl = Number(sc.projected_pnl_rmb ?? 0);
                          const pct = Number(sc.projected_pnl_pct ?? 0);
                          const barPct = Math.max(4, Math.min(100, Math.round((Math.abs(pnl) / maxAbsPnl) * 100)));
                          const isNeg = pnl < 0;
                          return (
                            <div
                              key={`${sc.scenario_name}_${sc.market_shock_pct}`}
                              style={{ display: 'grid', gridTemplateColumns: '175px 1fr 2px 1fr 145px', gap: 8, alignItems: 'center', fontSize: 11.5 }}
                            >
                              <div style={{ fontWeight: 600, color: '#1f2329', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                {sc.scenario_name}
                              </div>
                              {/* Left: Drawdown bar (grows leftward from center zero spine) */}
                              <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', height: 14, background: '#f2fcf7', borderRadius: 3, overflow: 'hidden' }}>
                                {isNeg && (
                                  <div
                                    style={{
                                      width: `${barPct}%`,
                                      height: '100%',
                                      background: sc.triggers_margin_call
                                        ? 'linear-gradient(270deg, #cf1322 0%, #ff4d4f 100%)'
                                        : 'linear-gradient(270deg, #008758 0%, #389e0d 100%)',
                                      borderRadius: '3px 0 0 3px',
                                    }}
                                  />
                                )}
                              </div>
                              <div style={{ height: 16, background: '#cbd5e1', borderRadius: 1 }} />
                              {/* Right: Rally bar (grows rightward from center zero spine) */}
                              <div style={{ display: 'flex', justifyContent: 'flex-start', alignItems: 'center', height: 14, background: '#fff5f5', borderRadius: 3, overflow: 'hidden' }}>
                                {!isNeg && pnl > 0 && (
                                  <div
                                    style={{
                                      width: `${barPct}%`,
                                      height: '100%',
                                      background: 'linear-gradient(90deg, #ff391a 0%, #ff7875 100%)',
                                      borderRadius: '0 3px 3px 0',
                                    }}
                                  />
                                )}
                              </div>
                              <div className="mono" style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: 700, fontSize: 11 }}>
                                <span className={pnl >= 0 ? 'up' : 'down'}>
                                  {pnl >= 0 ? '+' : ''}{fmtMoney(pnl)} ({pct >= 0 ? '+' : ''}{pct.toFixed(2)}%)
                                </span>
                                {sc.triggers_margin_call && <span style={{ marginLeft: 4, color: '#cf1322' }}>🚨</span>}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '6px 10px' }}>情景名称</th>
                          <th style={{ padding: '6px' }}>大盘冲击</th>
                          <th style={{ padding: '6px' }}>预计盈亏</th>
                          <th style={{ padding: '6px' }}>冲击后净资产</th>
                          <th style={{ padding: '6px' }}>维持担保比例</th>
                          <th style={{ padding: '6px' }}>强平预警</th>
                        </tr>
                      </thead>
                      <tbody>
                        {scList.map((sc) => (
                          <tr key={`${sc.scenario_name}_${sc.market_shock_pct}`} style={{ borderBottom: '1px solid #f2f2f2' }}>
                            <td style={{ padding: '6px 10px', fontWeight: 600 }}>{sc.scenario_name}</td>
                            <td style={{ padding: '6px' }} className={(sc.market_shock_pct ?? 0) >= 0 ? 'up' : 'down'}>
                              {(sc.market_shock_pct ?? 0) >= 0 ? '+' : ''}{Number(sc.market_shock_pct ?? 0).toFixed(1)}%
                            </td>
                            <td style={{ padding: '6px' }} className={(sc.projected_pnl_rmb ?? 0) >= 0 ? 'up' : 'down'}>
                              {(sc.projected_pnl_rmb ?? 0) >= 0 ? '+' : ''}{fmtMoney(sc.projected_pnl_rmb)} ({Number(sc.projected_pnl_pct ?? 0).toFixed(2)}%)
                            </td>
                            <td style={{ padding: '6px' }}>{fmtMoney(sc.projected_net_equity)}</td>
                            <td style={{ padding: '6px' }}>
                              {sc.projected_maintenance_ratio_pct != null ? `${Number(sc.projected_maintenance_ratio_pct).toFixed(1)}%` : '无融资'}
                            </td>
                            <td style={{ padding: '6px' }}>
                              {sc.triggers_margin_call ? <b className="up">🚨 触发追保/强平</b> : <span className="down">安全</span>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                );
              })()}

              {/* Multi-Account Isolated Sub-Portfolios & Leaderboard */}
              {subAccounts && (() => {
                const totalAllEq = subAccounts.accounts.reduce((s, a) => s + (a.total_equity || 0), 0);
                const maxAbsRet = Math.max(5, ...subAccounts.accounts.map((a) => Math.abs(a.total_pnl_pct || 0)));
                return (
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <b style={{ fontSize: 13.5 }}>🏦 多子账户隔离账本与收益排行榜</b>
                      <span className="mono muted" style={{ fontSize: 11 }}>
                        共 {subAccounts.accounts.length} 户 · 合计资产 <b>{fmtMoney(totalAllEq)}</b> · 活跃 <b>{subAccounts.active_account_id}</b>
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                      <input
                        className="ticket-input"
                        style={{ width: 120, height: 24, fontSize: 11.5 }}
                        placeholder="新子账户名称"
                        value={newAcctLabel}
                        onChange={(e) => setNewAcctLabel(e.target.value)}
                      />
                      <input
                        className="ticket-input mono"
                        style={{ width: 58, height: 24, fontSize: 11.5 }}
                        type="number"
                        value={newAcctCashWan}
                        onChange={(e) => setNewAcctCashWan(e.target.value)}
                        title="初始资金（万元）"
                      />
                      <span className="muted" style={{ fontSize: 11 }}>万</span>
                      <button
                        className="ctrl-btn danger"
                        style={{ height: 24, fontSize: 11 }}
                        onClick={async () => {
                          const lbl = newAcctLabel.trim() || `子组合${subAccounts.accounts.length + 1}`;
                          const id = `sub_${Date.now().toString(36).slice(-5)}`;
                          const cash = Math.max(10_000, (parseFloat(newAcctCashWan) || 100) * 10_000);
                          try {
                            await api.createSubAccount(id, lbl, cash, false);
                            const fresh = await api.getSubAccountsLeaderboard();
                            setSubAccounts(fresh);
                            setNewAcctLabel('');
                            onNotify(`已新建隔离模拟子账户【${lbl}】（初始 ${fmtMoney(cash)}）`, 'ok');
                          } catch (e: any) {
                            onNotify(`创建子账户失败：${e?.message || e}`, 'err');
                          }
                        }}
                      >
                        新建子账户
                      </button>
                    </div>
                  </div>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
                    <thead>
                      <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                        <th style={{ padding: '6px 8px' }}>账户</th>
                        <th style={{ padding: '6px' }}>总资产 (占比)</th>
                        <th style={{ padding: '6px', minWidth: 150 }}>收益率对比</th>
                        <th style={{ padding: '6px' }}>最大回撤</th>
                        <th style={{ padding: '6px' }}>胜率 / 成交</th>
                        <th style={{ padding: '6px', textAlign: 'right' }}>切换</th>
                      </tr>
                    </thead>
                    <tbody>
                      {subAccounts.accounts.map((acc, idx) => {
                        const eqShare = totalAllEq > 0 ? (acc.total_equity / totalAllEq) * 100 : 100;
                        const retBarW = Math.min(100, Math.round((Math.abs(acc.total_pnl_pct) / maxAbsRet) * 100));
                        return (
                        <tr key={acc.account_id} style={{ borderBottom: '1px solid #f2f2f2', background: acc.is_active ? '#fff7f7' : '#fff' }}>
                          <td style={{ padding: '6px 8px' }}>
                            <span style={{ display: 'inline-block', minWidth: 18, color: idx === 0 ? '#d46b08' : '#888', fontWeight: 700 }}>#{idx + 1}</span>
                            <b>{acc.label}</b> <span className="muted">({acc.account_id})</span>
                          </td>
                          <td style={{ padding: '6px', whiteSpace: 'nowrap' }}>
                            <b>{fmtMoney(acc.total_equity)}</b> <span className="muted" style={{ fontSize: 10.5 }}>({eqShare.toFixed(0)}%)</span>
                          </td>
                          <td style={{ padding: '6px' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <div style={{ flex: 1, height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden' }}>
                                <div
                                  style={{
                                    width: `${Math.max(acc.total_pnl_pct === 0 ? 0 : 6, retBarW)}%`,
                                    height: '100%',
                                    background: acc.total_pnl_pct >= 0 ? '#ff4d4f' : '#009c67',
                                    borderRadius: 3,
                                  }}
                                />
                              </div>
                              <span style={{ fontWeight: 700, minWidth: 52, textAlign: 'right' }} className={acc.total_pnl_pct >= 0 ? 'up' : 'down'}>
                                {acc.total_pnl_pct >= 0 ? '+' : ''}{acc.total_pnl_pct.toFixed(2)}%
                              </span>
                            </div>
                          </td>
                          <td style={{ padding: '6px' }} className="down">-{acc.max_drawdown_pct.toFixed(2)}%</td>
                          <td style={{ padding: '6px' }}>{acc.win_rate_pct.toFixed(0)}% · {acc.trade_count}笔</td>
                          <td style={{ padding: '6px', textAlign: 'right' }}>
                            {acc.is_active ? (
                              <span className="tag-mini tag-up">当前活跃</span>
                            ) : (
                              <button
                                className="ctrl-btn"
                                style={{ height: 22, fontSize: 11 }}
                                onClick={async () => {
                                  await api.activateSubAccount(acc.account_id);
                                  const fresh = await api.getSubAccountsLeaderboard();
                                  setSubAccounts(fresh);
                                  onNotify(`已切换活跃交易账本至【${acc.label}】`, 'ok');
                                }}
                              >
                                切换激活
                              </button>
                            )}
                          </td>
                        </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                );
              })()}

              {/* Compliance Reconciliation + Tax/Fee Decomposition + Margin Liquidation Precheck */}
              {compliance && (() => {
                const totFee = Math.max(0.01, compliance.total_trade_fees_rmb || 0);
                const commPct = compliance.total_trade_fees_rmb > 0 ? Math.round((compliance.total_commission_rmb / totFee) * 100) : 0;
                const stampPct = compliance.total_trade_fees_rmb > 0 ? Math.round((compliance.total_stamp_duty_rmb / totFee) * 100) : 0;
                const transPct = compliance.total_trade_fees_rmb > 0 ? Math.max(0, 100 - commPct - stampPct) : 0;
                const totNotional = Math.max(0.01, (compliance.buy_notional_rmb || 0) + (compliance.sell_notional_rmb || 0));
                const buyShare = compliance.total_turnover_rmb > 0 ? Math.round((compliance.buy_notional_rmb / totNotional) * 100) : 50;
                const symFees = compliance.by_symbol_fees || [];
                return (
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <b style={{ fontSize: 13.5 }}>📋 税费对账与程序化合规审计报告</b>
                      <span
                        className={`tag-mini ${compliance.compliance_status === 'COMPLIANT' ? 'tag-down' : 'tag-up'}`}
                        style={{ padding: '2px 7px', fontWeight: 700 }}
                      >
                        {compliance.compliance_status === 'COMPLIANT'
                          ? '✅ 合规正常'
                          : compliance.compliance_status === 'ATTENTION_HIGH_CANCEL_RATIO'
                            ? '⚠️ 撤单率偏高'
                            : '🚨 风控/两融预警'}
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <a
                        href="/api/v1/account/export/fills.csv"
                        download="ths_sim_fills.csv"
                        className="ctrl-btn"
                        style={{ height: 24, fontSize: 11, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                      >
                        ⬇ 成交明细 CSV
                      </a>
                      <a
                        href="/api/v1/account/export/cashflows.csv"
                        download="ths_sim_cashflows.csv"
                        className="ctrl-btn"
                        style={{ height: 24, fontSize: 11, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                      >
                        ⬇ 资金流水 CSV
                      </a>
                      <button
                        className="ctrl-btn"
                        style={{ height: 24, fontSize: 11 }}
                        disabled={liqBusy}
                        onClick={async () => {
                          setLiqBusy(true);
                          try {
                            const r = await api.checkMarginLiquidation({ threshold_pct: 130, target_ratio_pct: 150, dry_run: true });
                            setLiqRes(r);
                            onNotify(r.message, r.triggered ? 'warn' : 'ok');
                          } catch (e: any) {
                            onNotify(`强平预检失败：${e?.message || e}`, 'err');
                          } finally {
                            setLiqBusy(false);
                          }
                        }}
                      >
                        两融 130% 强平预检
                      </button>
                      <button
                        className="ctrl-btn danger"
                        style={{ height: 24, fontSize: 11 }}
                        disabled={liqBusy}
                        onClick={async () => {
                          setLiqBusy(true);
                          try {
                            const r = await api.checkMarginLiquidation({ threshold_pct: 130, target_ratio_pct: 150, dry_run: false });
                            setLiqRes(r);
                            onNotify(r.message, r.triggered ? 'warn' : 'ok');
                          } catch (e: any) {
                            onNotify(`强平执行失败：${e?.message || e}`, 'err');
                          } finally {
                            setLiqBusy(false);
                          }
                        }}
                      >
                        触发实盘强平
                      </button>
                    </div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, fontSize: 11.5 }} className="mono">
                    <div style={{ background: '#f8f9fb', padding: '6px 8px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>总成交额 / 综合费率</div>
                      <b>{fmtMoney(compliance.total_turnover_rmb)} · {compliance.effective_fee_bps.toFixed(1)}bp</b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '6px 8px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>佣金 / 印花税 / 过户费</div>
                      <b>¥{compliance.total_commission_rmb.toFixed(1)} / ¥{compliance.total_stamp_duty_rmb.toFixed(1)} / ¥{compliance.total_transfer_fee_rmb.toFixed(1)}</b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '6px 8px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>未成撤单率 / 报成比 OTR</div>
                      <b>{compliance.cancel_to_order_ratio_pct.toFixed(1)}% · {compliance.order_to_trade_ratio.toFixed(2)}x</b>
                      <div className="muted" style={{ fontSize: 9.5 }}>成{compliance.orders_filled}/撤{compliance.orders_cancelled}/拒{compliance.orders_rejected} (共{compliance.orders_total})</div>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '6px 8px', borderRadius: 5, border: '1px solid #edf0f5' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>STP防对倒 / 风控拦截</div>
                      <b>{compliance.stp_prevented_count}次 / {compliance.risk_reject_count}次</b>
                      <div className="muted" style={{ fontSize: 9.5 }}>红利税 ¥{compliance.dividend_tax_paid_rmb.toFixed(0)} · 费拖累 {compliance.fee_drag_on_initial_pct.toFixed(3)}%</div>
                    </div>
                  </div>

                  {/* Visual A-Share Tax/Fee Split Bar + Buy/Sell Turnover Balance Bar */}
                  {compliance.total_turnover_rmb > 0 && (
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 8, fontSize: 10.5 }} className="mono">
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                          <span style={{ color: '#1d39c4' }}>佣金 {commPct}%</span>
                          <span style={{ color: '#cf1322' }}>印花税 {stampPct}%</span>
                          <span style={{ color: '#722ed1' }}>过户 {transPct}%</span>
                        </div>
                        <div style={{ height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', display: 'flex' }}>
                          <div style={{ width: `${commPct}%`, background: '#1677ff' }} />
                          <div style={{ width: `${stampPct}%`, background: '#ff4d4f' }} />
                          <div style={{ width: `${transPct}%`, background: '#722ed1' }} />
                        </div>
                      </div>
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                          <span className="up">买入 {fmtMoney(compliance.buy_notional_rmb)} ({buyShare}%)</span>
                          <span className="down">卖出 {fmtMoney(compliance.sell_notional_rmb)} ({100 - buyShare}%)</span>
                        </div>
                        <div style={{ height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden', display: 'flex' }}>
                          <div style={{ width: `${buyShare}%`, background: '#ff4d4f' }} />
                          <div style={{ width: `${100 - buyShare}%`, background: '#009c67' }} />
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Per-Symbol Tax & Fee Reconciliation Table */}
                  {symFees.length > 0 && (
                    <div style={{ marginTop: 9, border: '1px solid #eef0f5', borderRadius: 6, overflow: 'hidden' }}>
                      <div style={{ padding: '4px 8px', background: '#fafbfc', borderBottom: '1px solid #eef0f5', fontSize: 11, fontWeight: 700, color: '#444' }}>
                        📊 按标的税费对账明细 ({symFees.length} 只 · 合计 ¥{compliance.total_trade_fees_rmb.toFixed(2)})
                      </div>
                      <div style={{ maxHeight: 130, overflowY: 'auto' }}>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }} className="mono">
                          <thead>
                            <tr style={{ background: '#fcfcfd', borderBottom: '1px solid #eee', color: '#666', textAlign: 'left' }}>
                              <th style={{ padding: '4px 8px' }}>标的</th>
                              <th style={{ padding: '4px 6px' }}>成交笔</th>
                              <th style={{ padding: '4px 6px' }}>成交额</th>
                              <th style={{ padding: '4px 6px' }}>佣金</th>
                              <th style={{ padding: '4px 6px' }}>印花税</th>
                              <th style={{ padding: '4px 6px' }}>过户费</th>
                              <th style={{ padding: '4px 6px', textAlign: 'right' }}>合计费用</th>
                              <th style={{ padding: '4px 8px', textAlign: 'right' }}>综合费率</th>
                            </tr>
                          </thead>
                          <tbody>
                            {symFees.map((sf) => {
                              const bps = sf.turnover_rmb > 0 ? (sf.total_fee_rmb / sf.turnover_rmb) * 10000 : 0;
                              return (
                                <tr
                                  key={sf.symbol}
                                  style={{ borderBottom: '1px solid #f4f4f4', cursor: 'pointer' }}
                                  onClick={() => {
                                    onSelectSymbol(sf.symbol);
                                    onClose();
                                  }}
                                >
                                  <td style={{ padding: '4px 8px', whiteSpace: 'nowrap' }}>
                                    <b style={{ color: '#1677ff' }}>{sf.name}</b> <span className="muted">{sf.symbol.slice(2)}</span>
                                  </td>
                                  <td style={{ padding: '4px 6px' }}>{sf.fills_count}</td>
                                  <td style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>{fmtMoney(sf.turnover_rmb)}</td>
                                  <td style={{ padding: '4px 6px' }}>¥{sf.commission_rmb.toFixed(2)}</td>
                                  <td style={{ padding: '4px 6px' }} className={sf.stamp_duty_rmb > 0 ? 'up' : 'muted'}>¥{sf.stamp_duty_rmb.toFixed(2)}</td>
                                  <td style={{ padding: '4px 6px' }} className="muted">¥{sf.transfer_fee_rmb.toFixed(2)}</td>
                                  <td style={{ padding: '4px 6px', textAlign: 'right', fontWeight: 700 }}>¥{sf.total_fee_rmb.toFixed(2)}</td>
                                  <td style={{ padding: '4px 8px', textAlign: 'right' }} className="muted">{bps.toFixed(1)}bp</td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {liqRes && (
                    <div
                      className="mono"
                      style={{
                        marginTop: 8,
                        padding: '6px 10px',
                        borderRadius: 6,
                        fontSize: 11.5,
                        background: liqRes.triggered ? '#fff2f0' : '#f6ffed',
                        border: `1px solid ${liqRes.triggered ? '#ffccc7' : '#b7eb8f'}`,
                      }}
                    >
                      <b>{liqRes.dry_run ? '【强平预演】' : '【强平回执】'}</b> {liqRes.message}
                      {liqRes.debt_before_rmb > 0 && (
                        <span> · 负债 {fmtMoney(liqRes.debt_before_rmb)} → {fmtMoney(liqRes.debt_after_rmb)}（偿还 {fmtMoney(liqRes.repaid_rmb)}）</span>
                      )}
                    </div>
                  )}
                  {compliance.compliance_notes.length > 0 && (
                    <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
                      {compliance.compliance_notes.join(' · ')}
                    </div>
                  )}
                </div>
                );
              })()}

              {/* Structured Audit Events Stream */}
              {(() => {
                const q = auditQuery.trim().toLowerCase();
                const visAudit = q
                  ? auditEvents.filter(
                      (ev) =>
                        (ev.symbol || '').toLowerCase().includes(q) ||
                        (ev.event_type || '').toLowerCase().includes(q) ||
                        (PRO_AUDIT_EVENT_CN[ev.event_type] || '').toLowerCase().includes(q) ||
                        (ev.summary || '').toLowerCase().includes(q),
                    )
                  : auditEvents;
                return (
              <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 6 }}>
                  <b style={{ fontSize: 13.5 }}>📜 全链路执行与风控审计日志流 ({visAudit.length}/{auditEvents.length})</b>
                  <div style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
                    <input
                      className="ticket-input"
                      style={{ width: 145, height: 23, fontSize: 11 }}
                      placeholder="搜代码/类型/摘要..."
                      value={auditQuery}
                      onChange={(e) => setAuditQuery(e.target.value)}
                    />
                    {([['', '全部'], ['INFO', '信息'], ['WARN', '警告'], ['CRITICAL', '严重']] as const).map(([sv, lbl]) => (
                      <button
                        key={sv || 'ALL'}
                        className={`fin-seg-btn ${auditSev === sv ? 'active' : ''}`}
                        onClick={async () => {
                          setAuditSev(sv);
                          const res = await api.listAuditEvents(40, sv || undefined);
                          setAuditEvents(res.events || []);
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                    <a
                      href="/api/v1/account/export/audit.csv"
                      download="ths_sim_audit.csv"
                      className="ctrl-btn"
                      style={{ height: 23, fontSize: 10.5, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                    >
                      ⬇ 导出审计 CSV
                    </a>
                  </div>
                </div>
                <div style={{ maxHeight: 190, overflowY: 'auto' }}>
                  {visAudit.length === 0 ? (
                    <div className="muted" style={{ padding: 12, textAlign: 'center', fontSize: 12 }}>暂无匹配的审计事件记录，下单/撤单/触发风控或两融操作后自动写入</div>
                  ) : (
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>时间</th>
                          <th style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>级别</th>
                          <th style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>事件类型</th>
                          <th style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>标的</th>
                          <th style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>摘要</th>
                        </tr>
                      </thead>
                      <tbody>
                        {visAudit.map((ev) => (
                          <tr key={ev.event_id} style={{ borderBottom: '1px solid #f2f2f2' }}>
                            <td className="muted" style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>{ev.time_str}</td>
                            <td style={{ padding: '4px 6px', fontWeight: 700, whiteSpace: 'nowrap' }}>
                              <span
                                style={{
                                  padding: '1px 5px',
                                  borderRadius: 4,
                                  fontSize: 10,
                                  background: ev.severity === 'CRITICAL' ? '#fff1f0' : ev.severity === 'WARN' ? '#fff7e6' : '#f0f5ff',
                                  color: ev.severity === 'CRITICAL' ? '#cf1322' : ev.severity === 'WARN' ? '#d46b08' : '#1d39c4',
                                }}
                              >
                                {PRO_SEV_CN[ev.severity] || ev.severity}
                              </span>
                            </td>
                            <td style={{ padding: '4px 6px', whiteSpace: 'nowrap' }} title={ev.event_type}>
                              {PRO_AUDIT_EVENT_CN[ev.event_type] || ev.event_type}
                            </td>
                            <td style={{ padding: '4px 6px', whiteSpace: 'nowrap' }}>{ev.symbol || '--'}</td>
                            <td style={{ padding: '4px 6px' }}>{ev.summary}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
                );
              })()}
            </>
          )}

          {/* ==================== TAB 6: QUANT RESEARCH LAB ==================== */}
          {tab === 'quant' && (
            <>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {[
                  { id: 'alpha' as const, label: '多因子 Alpha 排行' },
                  { id: 'rrg' as const, label: 'RRG 相对旋转象限' },
                  { id: 'orb' as const, label: '早盘 ORB 突破扫描' },
                  { id: 'pairs' as const, label: '双股协整配对套利' },
                  { id: 'streak' as const, label: '全市场连板天梯' },
                  { id: 'journal' as const, label: 'FIFO 闭环交易复盘' },
                  { id: 'optimizer' as const, label: '马科维茨组合优化 & 调仓' },
                  { id: 'corrmat' as const, label: '日线相关性矩阵' },
                ].map((s) => (
                  <button
                    key={s.id}
                    className={`ctrl-btn ${quantSub === s.id ? 'danger' : ''}`}
                    onClick={() => setQuantSub(s.id)}
                  >
                    {s.label}
                  </button>
                ))}
              </div>

              {/* Shared Interactive Rebalance Plan Preview Drawer (Alpha / RRG / Markowitz Optimizer) */}
              {rebalancePreview && (quantSub === 'alpha' || quantSub === 'rrg' || quantSub === 'optimizer') && (() => {
                const rp = rebalancePreview.res;
                const sellLegs = rp.legs.filter((l) => l.action === 'SELL');
                const buyLegs = rp.legs.filter((l) => l.action === 'BUY');
                const holdLegs = rp.legs.filter((l) => l.action === 'HOLD');
                const netCashFlow = rp.total_sell_rmb - rp.total_buy_rmb;
                return (
                  <div
                    className="mono"
                    style={{
                      border: '1px solid #91caff',
                      background: 'linear-gradient(180deg, #f0f7ff 0%, #ffffff 100%)',
                      borderRadius: 8,
                      padding: '9px 12px',
                      marginBottom: 2,
                      fontSize: 11.5,
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <b style={{ color: '#0958d9', fontSize: 12.5 }}>
                          ⚖️ {rebalancePreview.title} · {rp.dry_run ? '调仓预演计划' : '实盘执行回执'} ({rp.weighting_mode})
                        </b>
                        <span className="muted" style={{ fontSize: 11 }}>
                          先卖 <b className="down">{sellLegs.length}笔 ({fmtMoney(rp.total_sell_rmb)})</b> → 后买{' '}
                          <b className="up">{buyLegs.length}笔 ({fmtMoney(rp.total_buy_rmb)})</b>
                          {holdLegs.length > 0 ? ` · 维持/跳过 ${holdLegs.length}笔` : ''}
                          {' · '}净现金流 <b className={netCashFlow >= 0 ? 'up' : 'down'}>{netCashFlow >= 0 ? '+' : ''}{fmtMoney(netCashFlow)}</b>
                        </span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 3, fontSize: 11, color: '#475569', cursor: 'pointer' }}>
                          <input
                            type="checkbox"
                            checked={rebalancePreview.liquidateUnlisted}
                            disabled={rebalanceBusy}
                            onChange={(e) =>
                              runRebalancePreview(rebalancePreview.title, rebalancePreview.targetWeights, e.target.checked)
                            }
                          />
                          清仓非目标持仓
                        </label>
                        {rp.dry_run && (
                          <button
                            type="button"
                            className="ctrl-btn danger"
                            style={{ height: 22, fontSize: 11, fontWeight: 700 }}
                            disabled={rebalanceBusy || (sellLegs.length === 0 && buyLegs.length === 0)}
                            onClick={executeRebalancePreview}
                          >
                            {rebalanceBusy ? '执行中...' : '⚡ 确认按先卖后买执行'}
                          </button>
                        )}
                        <button
                          type="button"
                          className="ctrl-btn"
                          style={{ height: 22, fontSize: 11 }}
                          onClick={() => setRebalancePreview(null)}
                        >
                          收起
                        </button>
                      </div>
                    </div>
                    <div style={{ maxHeight: 195, overflowY: 'auto', border: '1px solid #e6edf5', borderRadius: 6, background: '#fff' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
                        <thead>
                          <tr style={{ background: '#f7f9fc', borderBottom: '1px solid #e6edf5', textAlign: 'left', color: '#64748b' }}>
                            <th style={{ padding: '4px 7px' }}>标的</th>
                            <th style={{ padding: '4px 5px' }}>动作</th>
                            <th style={{ padding: '4px 5px' }}>权重变化 (偏离)</th>
                            <th style={{ padding: '4px 5px' }}>计划股数</th>
                            <th style={{ padding: '4px 5px' }}>参考价 / 预估额</th>
                            <th style={{ padding: '4px 7px' }}>A股合规与执行状态</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rp.legs.map((lg) => {
                            const actBadge =
                              lg.action === 'SELL'
                                ? { txt: '先卖', bg: '#edfbf5', col: '#007a50', bd: '#b7ebcf' }
                                : lg.action === 'BUY'
                                  ? { txt: '后买', bg: '#fff1f0', col: '#cf1322', bd: '#ffa39e' }
                                  : { txt: '维持', bg: '#f5f6f8', col: '#64748b', bd: '#e2e8f0' };
                            const stCol =
                              lg.status === 'BLOCKED_T1'
                                ? '#d46b08'
                                : lg.status === 'REJECTED'
                                  ? '#cf1322'
                                  : lg.status === 'EXECUTED'
                                    ? '#009c67'
                                    : '#475569';
                            return (
                              <tr key={lg.symbol} style={{ borderBottom: '1px solid #f2f4f7' }}>
                                <td style={{ padding: '4px 7px', whiteSpace: 'nowrap' }}>
                                  <b>{lg.name}</b> <span className="muted">{lg.symbol.slice(2)}</span>
                                  {isStarSym(lg.symbol) && (
                                    <span style={{ marginLeft: 3, fontSize: 9.5, padding: '0 3px', borderRadius: 3, background: '#f0f5ff', color: '#1d39c4' }}>
                                      科创
                                    </span>
                                  )}
                                </td>
                                <td style={{ padding: '4px 5px', whiteSpace: 'nowrap' }}>
                                  <span style={{ padding: '1px 5px', borderRadius: 3, fontWeight: 700, fontSize: 10.5, background: actBadge.bg, color: actBadge.col, border: `1px solid ${actBadge.bd}` }}>
                                    {actBadge.txt}
                                  </span>
                                </td>
                                <td style={{ padding: '4px 5px', whiteSpace: 'nowrap' }}>
                                  {lg.current_weight_pct.toFixed(1)}% → <b>{lg.target_weight_pct.toFixed(1)}%</b>{' '}
                                  <span className={lg.drift_pct >= 0 ? 'up' : 'down'}>
                                    ({lg.drift_pct >= 0 ? '+' : ''}{lg.drift_pct.toFixed(1)}%)
                                  </span>
                                </td>
                                <td style={{ padding: '4px 5px', whiteSpace: 'nowrap', fontWeight: 700 }}>
                                  {lg.planned_quantity > 0 ? fmtSharesBySym(lg.symbol, lg.planned_quantity) : '--'}
                                </td>
                                <td style={{ padding: '4px 5px', whiteSpace: 'nowrap' }}>
                                  ¥{fmtNum(lg.ref_price)} · {lg.est_notional_rmb > 0 ? fmtMoney(lg.est_notional_rmb) : '--'}
                                </td>
                                <td style={{ padding: '4px 7px', color: stCol }}>
                                  {lg.status === 'BLOCKED_T1' ? '🔒 T+1锁仓 · ' : lg.status === 'EXECUTED' ? '✅ ' : ''}
                                  {lg.message}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {quantSub === 'alpha' && (() => {
                const FACTOR_META: Array<{ key: string; label: string }> = [
                  { key: 'momentum', label: '动量' },
                  { key: 'trend', label: '趋势' },
                  { key: 'meanrev', label: '反转' },
                  { key: 'low_vol', label: '低波' },
                  { key: 'microflow', label: '微观流' },
                  { key: 'liquidity', label: '流动性' },
                ];
                const zCellStyle = (zv: number): React.CSSProperties => {
                  if (zv >= 0.85) return { background: '#ff4d4f', color: '#fff', fontWeight: 700 };
                  if (zv >= 0.25) return { background: '#fff1f0', color: '#cf1322', fontWeight: 600 };
                  if (zv <= -0.85) return { background: '#009c67', color: '#fff', fontWeight: 700 };
                  if (zv <= -0.25) return { background: '#edfbf5', color: '#007a50', fontWeight: 600 };
                  return { background: '#f5f6f8', color: '#555' };
                };
                const ratingBadge = (rt: string) => {
                  if (rt === 'STRONG_BUY') return { txt: '强买', bg: '#fff1f0', col: '#cf1322', bd: '#ffa39e' };
                  if (rt === 'OVERWEIGHT') return { txt: '超配', bg: '#fff7e6', col: '#d46b08', bd: '#ffd591' };
                  if (rt === 'UNDERWEIGHT') return { txt: '低配', bg: '#edfbf5', col: '#007a50', bd: '#b7ebcf' };
                  return { txt: '中性', bg: '#f5f6f8', col: '#555', bd: '#e2e8f0' };
                };
                const topKCount = Object.keys(alphaData?.top_k_rebalance_weights || {}).length;

                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <b style={{ fontSize: 13.5 }}>🏆 横截面六因子 Alpha 暴露热力榜 ({alphaData?.universe_size || 0} 只)</b>
                        {alphaData?.long_short_spread_z !== undefined && (
                          <span
                            className="mono"
                            style={{
                              fontSize: 11,
                              padding: '1px 7px',
                              borderRadius: 10,
                              background: '#fff1f0',
                              color: '#cf1322',
                              border: '1px solid #ffccc7',
                              fontWeight: 700,
                            }}
                          >
                            多空区分度 ΔZ = +{Number(alphaData.long_short_spread_z).toFixed(2)}σ
                          </span>
                        )}
                      </div>
                      <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                        {(
                          [
                            ['BALANCED_ALPHA', '均衡Alpha'],
                            ['MOMENTUM_LEADER', '动量龙头'],
                            ['LOW_VOL_DEFENSIVE', '低波防御'],
                            ['MICROSTRUCTURE_FLOW', '微观资金流'],
                          ] as const
                        ).map(([k, lbl]) => (
                          <button
                            key={k}
                            className={`ctrl-btn ${alphaPreset === k ? 'danger' : ''}`}
                            onClick={async () => {
                              setAlphaPreset(k);
                              const res = await api.getAlphaRank(k, 5);
                              setAlphaData(res);
                            }}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Factor Weights Pill Bar + One-Click Top-K Alpha Rebalance Execution */}
                    {alphaData && (
                      <div
                        className="mono"
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          flexWrap: 'wrap',
                          gap: 8,
                          padding: '6px 10px',
                          marginBottom: 10,
                          borderRadius: 6,
                          background: '#f8faff',
                          border: '1px solid #e6eaf2',
                          fontSize: 11,
                        }}
                      >
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                          <b style={{ color: '#334155' }}>因子权重:</b>
                          {FACTOR_META.map((fm) => {
                            const w = Number(alphaData.weights_used?.[fm.key] ?? 0) * 100;
                            return (
                              <span
                                key={fm.key}
                                style={{
                                  background: w >= 20 ? '#e6f4ff' : '#fff',
                                  color: w >= 20 ? '#0958d9' : '#475569',
                                  border: `1px solid ${w >= 20 ? '#91caff' : '#e2e8f0'}`,
                                  borderRadius: 4,
                                  padding: '1px 5px',
                                  fontWeight: w >= 20 ? 700 : 500,
                                }}
                              >
                                {fm.label} {w.toFixed(0)}%
                              </span>
                            );
                          })}
                        </div>
                        {topKCount > 0 && (
                          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                            <button
                              type="button"
                              className="ctrl-btn"
                              style={{ height: 22, fontSize: 11 }}
                              disabled={rebalanceBusy}
                              onClick={() =>
                                runRebalancePreview(
                                  `Alpha Top-${topKCount} (${alphaPreset})`,
                                  alphaData.top_k_rebalance_weights,
                                  false,
                                )
                              }
                            >
                              预演 Top-{topKCount} 调仓
                            </button>
                            <button
                              type="button"
                              className="ctrl-btn danger"
                              style={{ height: 22, fontSize: 11, fontWeight: 700 }}
                              disabled={rebalanceBusy}
                              onClick={async () => {
                                setRebalanceBusy(true);
                                try {
                                  const r = await api.rebalancePortfolio(alphaData.top_k_rebalance_weights, false, {
                                    weighting_mode: 'CUSTOM',
                                  });
                                  setRebalancePreview({
                                    title: `Alpha Top-${topKCount} (${alphaPreset})`,
                                    targetWeights: alphaData.top_k_rebalance_weights,
                                    liquidateUnlisted: false,
                                    res: r,
                                  });
                                  onNotify(`Top-${topKCount} Alpha 调仓已执行：成交 ${r.executed_legs} 笔，买入 ${fmtMoney(r.total_buy_rmb)}`, 'ok');
                                } catch (e: any) {
                                  onNotify(`Alpha 调仓失败：${e?.message || e}`, 'err');
                                } finally {
                                  setRebalanceBusy(false);
                                }
                              }}
                            >
                              ⚡ 一键按 Top-{topKCount} 建仓
                            </button>
                          </div>
                        )}
                      </div>
                    )}

                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '6px 6px' }}>排名</th>
                          <th style={{ padding: '6px 4px' }}>标的</th>
                          <th style={{ padding: '6px 4px' }}>现价 / 涨幅</th>
                          <th style={{ padding: '6px 4px' }}>综合 Z-Score</th>
                          {FACTOR_META.map((fm) => (
                            <th key={fm.key} style={{ padding: '6px 3px', textAlign: 'center' }}>{fm.label}</th>
                          ))}
                          <th style={{ padding: '6px 6px', textAlign: 'right' }}>评级</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(alphaData?.rankings || []).map((r) => {
                          const rb = ratingBadge(r.rating);
                          const cz = Number(r.composite_z ?? 0);
                          const zBarW = Math.min(100, Math.round((Math.abs(cz) / 1.8) * 100));
                          return (
                            <tr
                              key={r.symbol}
                              style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                              onClick={() => {
                                onSelectSymbol(r.symbol);
                                onClose();
                              }}
                            >
                              <td style={{ padding: '5px 6px', fontWeight: 700, color: r.rank <= 3 ? '#cf1322' : '#555' }}>#{r.rank}</td>
                              <td style={{ padding: '5px 4px', whiteSpace: 'nowrap' }}>
                                <b>{r.name}</b> <span className="muted" style={{ fontSize: 10.5 }}>{r.sector}</span>
                              </td>
                              <td style={{ padding: '5px 4px', whiteSpace: 'nowrap' }}>
                                ¥{fmtNum(r.last_price)}{' '}
                                <span className={r.change_pct >= 0 ? 'up' : 'down'}>
                                  {r.change_pct >= 0 ? '+' : ''}{Number(r.change_pct ?? 0).toFixed(1)}%
                                </span>
                              </td>
                              <td style={{ padding: '5px 4px', minWidth: 96 }}>
                                <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                                  <span style={{ fontWeight: 800, minWidth: 42 }} className={cz >= 0 ? 'up' : 'down'}>
                                    {cz >= 0 ? '+' : ''}{cz.toFixed(2)}
                                  </span>
                                  <div style={{ flex: 1, height: 6, background: '#f0f2f5', borderRadius: 3, overflow: 'hidden' }}>
                                    <div style={{ width: `${zBarW}%`, height: '100%', background: cz >= 0 ? '#ff4d4f' : '#009c67', borderRadius: 3 }} />
                                  </div>
                                </div>
                              </td>
                              {FACTOR_META.map((fm) => {
                                const zv = Number(r.pillar_zscores?.[fm.key] ?? 0);
                                return (
                                  <td key={fm.key} style={{ padding: '4px 3px', textAlign: 'center' }}>
                                    <span
                                      style={{
                                        ...zCellStyle(zv),
                                        display: 'inline-block',
                                        minWidth: 38,
                                        padding: '1px 4px',
                                        borderRadius: 4,
                                        fontSize: 10.5,
                                      }}
                                    >
                                      {zv >= 0 ? '+' : ''}{zv.toFixed(1)}
                                    </span>
                                  </td>
                                );
                              })}
                              <td style={{ padding: '5px 6px', textAlign: 'right' }}>
                                <span
                                  style={{
                                    background: rb.bg,
                                    color: rb.col,
                                    border: `1px solid ${rb.bd}`,
                                    borderRadius: 4,
                                    padding: '1px 6px',
                                    fontSize: 10.5,
                                    fontWeight: 700,
                                  }}
                                >
                                  {rb.txt}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                );
              })()}

              {quantSub === 'rrg' && rrgData && (() => {
                const QUAD_META: Record<
                  'LEADING' | 'WEAKENING' | 'LAGGING' | 'IMPROVING',
                  { label: string; color: string; bg: string; border: string }
                > = {
                  LEADING: { label: '领先 Leading', color: '#cf1322', bg: '#fff1f0', border: '#ffa39e' },
                  WEAKENING: { label: '转弱 Weakening', color: '#d46b08', bg: '#fff7e6', border: '#ffd591' },
                  LAGGING: { label: '滞后 Lagging', color: '#007a50', bg: '#edfbf5', border: '#b7ebcf' },
                  IMPROVING: { label: '改善 Improving', color: '#0958d9', bg: '#e6f4ff', border: '#91caff' },
                };
                const allItems = rrgData.items || [];
                const visItems = rrgQuadFilter === 'ALL' ? allItems : allItems.filter((it) => it.quadrant === rrgQuadFilter);
                const hoverItem = rrgHoverSym ? allItems.find((it) => it.symbol === rrgHoverSym) : null;

                // Symmetric domain centered at (100, 100) encompassing all dots & multi-day comet tails
                let maxDev = 3.2;
                for (const it of allItems) {
                  maxDev = Math.max(maxDev, Math.abs(it.rs_ratio - 100), Math.abs(it.rs_momentum - 100));
                  for (const tp of it.tail || []) {
                    maxDev = Math.max(maxDev, Math.abs(tp.rs_ratio - 100), Math.abs(tp.rs_momentum - 100));
                  }
                }
                const span = Math.min(18, Math.max(3.6, maxDev * 1.18));
                const W = 960;
                const H = 290;
                const padL = 44;
                const padR = 26;
                const padT = 20;
                const padB = 28;
                const plotW = W - padL - padR;
                const plotH = H - padT - padB;
                const xOf = (r: number) => padL + ((r - (100 - span)) / (2 * span)) * plotW;
                const yOf = (m: number) => padT + (((100 + span) - m) / (2 * span)) * plotH;
                const cx = xOf(100);
                const cy = yOf(100);

                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 4-Quadrant RRG Relative Rotation Graph SVG */}
                    <div
                      style={{
                        border: '1px solid #e6eaf2',
                        borderRadius: 10,
                        padding: '10px 12px',
                        background: 'linear-gradient(180deg, #fafcff 0%, #ffffff 100%)',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <b style={{ fontSize: 13.5, color: '#1f2329' }}>🧭 RRG 相对旋转象限图 (JdK RS-Ratio × RS-Momentum)</b>
                          <span className="muted mono" style={{ fontSize: 11 }}>
                            基准 {rrgData.benchmark} · 对齐 {rrgData.aligned_days} 日 · 顺时针轮动彗尾
                          </span>
                        </div>
                        <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className={`fin-seg-btn ${rrgQuadFilter === 'ALL' ? 'active' : ''}`}
                            onClick={() => setRrgQuadFilter('ALL')}
                          >
                            全部 ({allItems.length})
                          </button>
                          {(['LEADING', 'IMPROVING', 'WEAKENING', 'LAGGING'] as const).map((q) => {
                            const m = QUAD_META[q];
                            const cnt = rrgData.quadrant_counts?.[q] ?? allItems.filter((x) => x.quadrant === q).length;
                            const act = rrgQuadFilter === q;
                            return (
                              <button
                                key={q}
                                type="button"
                                onClick={() => setRrgQuadFilter(act ? 'ALL' : q)}
                                style={{
                                  border: `1px solid ${act ? m.color : m.border}`,
                                  background: act ? m.color : m.bg,
                                  color: act ? '#fff' : m.color,
                                  borderRadius: 12,
                                  padding: '2px 8px',
                                  fontSize: 11,
                                  fontWeight: 700,
                                  cursor: 'pointer',
                                }}
                              >
                                {m.label.split(' ')[0]} {cnt}
                              </button>
                            );
                          })}
                          {(() => {
                            const leaders = allItems.filter((x) => x.quadrant === 'LEADING').slice(0, 6);
                            const strongMom = allItems
                              .filter((x) => x.quadrant === 'LEADING' || x.quadrant === 'IMPROVING')
                              .slice(0, 6);
                            const picked = leaders.length >= 2 ? leaders : strongMom;
                            if (picked.length === 0) return null;
                            const isLeadOnly = leaders.length >= 2;
                            const lbl = isLeadOnly
                              ? `⚡ 预演领先象限调仓 (${picked.length})`
                              : `⚡ 预演领先+改善调仓 (${picked.length})`;
                            const titleTxt = isLeadOnly
                              ? `RRG 领先象限 Top-${picked.length}`
                              : `RRG 领先+改善强动量 (${picked.length}只)`;
                            return (
                              <button
                                type="button"
                                className="ctrl-btn danger"
                                style={{ height: 23, fontSize: 11, fontWeight: 700, padding: '0 8px' }}
                                disabled={rebalanceBusy}
                                title={`将 ${picked.map((x) => x.name).join('、')} 等权生成 A 股调仓计划`}
                                onClick={() => {
                                  const w = Number((1 / picked.length).toFixed(4));
                                  const weights: Record<string, number> = {};
                                  for (const ld of picked) weights[ld.symbol] = w;
                                  runRebalancePreview(titleTxt, weights, false);
                                }}
                              >
                                {lbl}
                              </button>
                            );
                          })()}
                        </div>
                      </div>

                      {/* Live hover readout strip */}
                      <div
                        className="mono"
                        style={{
                          minHeight: 20,
                          marginBottom: 6,
                          fontSize: 11.5,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          color: '#555',
                          background: '#f7f9fc',
                          borderRadius: 6,
                          padding: '3px 10px',
                          border: '1px solid #edf0f5',
                        }}
                      >
                        {hoverItem ? (
                          <>
                            <span>
                              <b style={{ color: QUAD_META[hoverItem.quadrant].color }}>{hoverItem.name}</b> ({hoverItem.symbol.slice(2)} · {hoverItem.sector || '综合'})
                              {' · '}象限 <b>{hoverItem.quadrant_cn}</b>
                            </span>
                            <span>
                              RS-Ratio <b>{hoverItem.rs_ratio.toFixed(2)}</b> · RS-Mom <b>{hoverItem.rs_momentum.toFixed(2)}</b> · 20日超额{' '}
                              <b className={hoverItem.relative_return_20d_pct >= 0 ? 'up' : 'down'}>
                                {hoverItem.relative_return_20d_pct >= 0 ? '+' : ''}{hoverItem.relative_return_20d_pct.toFixed(2)}%
                              </b>
                              {hoverItem.heading_deg !== undefined ? ` · 航向 ${hoverItem.heading_deg.toFixed(0)}°` : ''}
                            </span>
                          </>
                        ) : (
                          <>
                            <span>💡 悬停任意标的圆点或下方列表行，高亮多日顺时针轮动轨迹彗尾；点击直达 K 线主图</span>
                            <span>顺时针轮动路径：改善 → 领先 → 转弱 → 滞后</span>
                          </>
                        )}
                      </div>

                      <svg
                        viewBox={`0 0 ${W} ${H}`}
                        style={{ width: '100%', height: 292, display: 'block', background: '#fff', borderRadius: 8, border: '1px solid #e8ecf4' }}
                        onMouseLeave={() => setRrgHoverSym(null)}
                      >
                        {/* 4 Pastel Quadrant Background Fills */}
                        <rect x={padL} y={padT} width={cx - padL} height={cy - padT} fill="#f0f7ff" />
                        <rect x={cx} y={padT} width={W - padR - cx} height={cy - padT} fill="#fff4f3" />
                        <rect x={padL} y={cy} width={cx - padL} height={H - padB - cy} fill="#f1fbf6" />
                        <rect x={cx} y={cy} width={W - padR - cx} height={H - padB - cy} fill="#fffbe8" />

                        {/* Quadrant Corner Watermark Labels */}
                        <text x={padL + 8} y={padT + 15} fontSize="11" fontWeight="700" fill="#0958d9" fillOpacity="0.65">改善 IMPROVING ↗</text>
                        <text x={W - padR - 8} y={padT + 15} textAnchor="end" fontSize="11" fontWeight="700" fill="#cf1322" fillOpacity="0.72">领先 LEADING ★</text>
                        <text x={padL + 8} y={H - padB - 7} fontSize="11" fontWeight="700" fill="#007a50" fillOpacity="0.65">↙ 滞后 LAGGING</text>
                        <text x={W - padR - 8} y={H - padB - 7} textAnchor="end" fontSize="11" fontWeight="700" fill="#d46b08" fillOpacity="0.70">转弱 WEAKENING ↘</text>

                        {/* Center Crosshair Axes at (100, 100) */}
                        <line x1={padL} y1={cy} x2={W - padR} y2={cy} stroke="#94a3b8" strokeDasharray="4 3" strokeWidth="1.2" />
                        <line x1={cx} y1={padT} x2={cx} y2={H - padB} stroke="#94a3b8" strokeDasharray="4 3" strokeWidth="1.2" />

                        {/* Outer Plot Frame & Axis Ticks */}
                        <rect x={padL} y={padT} width={plotW} height={plotH} fill="none" stroke="#dbe2ee" strokeWidth="1" />
                        <text x={padL - 5} y={padT + 5} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{(100 + span).toFixed(0)}</text>
                        <text x={padL - 5} y={cy + 3.5} textAnchor="end" fontSize="9.5" fontWeight="700" fill="#334155" fontFamily="Consolas, monospace">100</text>
                        <text x={padL - 5} y={H - padB} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{(100 - span).toFixed(0)}</text>
                        <text x={padL} y={H - 10} fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{(100 - span).toFixed(0)}</text>
                        <text x={cx} y={H - 10} textAnchor="middle" fontSize="10" fontWeight="700" fill="#334155" fontFamily="Consolas, monospace">JdK RS-Ratio (100)</text>
                        <text x={W - padR} y={H - 10} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{(100 + span).toFixed(0)}</text>

                        {/* Multi-Day Comet Trails + Head Dots + Labels */}
                        {visItems.map((it) => {
                          const qm = QUAD_META[it.quadrant];
                          const isHover = rrgHoverSym === it.symbol;
                          const dimmed = rrgHoverSym !== null && !isHover;
                          const trail = it.tail && it.tail.length >= 2 ? it.tail : [{ date: '', rs_ratio: it.rs_ratio, rs_momentum: it.rs_momentum }];
                          const hx = xOf(it.rs_ratio);
                          const hy = yOf(it.rs_momentum);
                          const ptsStr = trail.map((p) => `${xOf(p.rs_ratio).toFixed(1)},${yOf(p.rs_momentum).toFixed(1)}`).join(' ');
                          const labelRight = hx < W - padR - 56;
                          return (
                            <g
                              key={it.symbol}
                              style={{ cursor: 'pointer', opacity: dimmed ? 0.24 : 1, transition: 'opacity 0.12s ease' }}
                              onMouseEnter={() => setRrgHoverSym(it.symbol)}
                              onClick={() => {
                                onSelectSymbol(it.symbol);
                                onClose();
                              }}
                            >
                              {trail.length >= 2 && (
                                <>
                                  <polyline
                                    points={ptsStr}
                                    fill="none"
                                    stroke={qm.color}
                                    strokeWidth={isHover ? 2.4 : 1.35}
                                    strokeOpacity={isHover ? 0.92 : 0.48}
                                    strokeLinecap="round"
                                    strokeLinejoin="round"
                                  />
                                  {trail.slice(0, -1).map((tp, idx) => (
                                    <circle
                                      key={idx}
                                      cx={xOf(tp.rs_ratio).toFixed(1)}
                                      cy={yOf(tp.rs_momentum).toFixed(1)}
                                      r={isHover ? 2.6 : 1.7}
                                      fill="#ffffff"
                                      stroke={qm.color}
                                      strokeWidth="1.2"
                                      strokeOpacity={0.65}
                                    />
                                  ))}
                                </>
                              )}
                              {isHover && <circle cx={hx.toFixed(1)} cy={hy.toFixed(1)} r="9" fill={qm.color} fillOpacity="0.18" />}
                              <circle
                                cx={hx.toFixed(1)}
                                cy={hy.toFixed(1)}
                                r={isHover ? 5.2 : 4.0}
                                fill={qm.color}
                                stroke="#ffffff"
                                strokeWidth="1.4"
                              />
                              <text
                                x={(labelRight ? hx + 6.5 : hx - 6.5).toFixed(1)}
                                y={(hy + 3.5).toFixed(1)}
                                textAnchor={labelRight ? 'start' : 'end'}
                                fontSize={isHover ? '11' : '9.5'}
                                fontWeight={isHover ? '800' : '600'}
                                fill={isHover ? qm.color : '#1f2329'}
                              >
                                {it.name}
                              </text>
                            </g>
                          );
                        })}
                      </svg>
                    </div>

                    {/* Detailed RRG Table (synced hover with SVG) */}
                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                      <b style={{ fontSize: 13, display: 'block', marginBottom: 8 }}>
                        📋 RRG 相对强弱明细列表（{visItems.length} 只 · 悬停高亮轨迹 / 点击跳转主图）
                      </b>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '6px 8px' }}>标的</th>
                            <th style={{ padding: '6px' }}>板块</th>
                            <th style={{ padding: '6px' }}>所处象限</th>
                            <th style={{ padding: '6px' }}>RS-Ratio</th>
                            <th style={{ padding: '6px' }}>RS-Momentum</th>
                            <th style={{ padding: '6px' }}>20日超额收益</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visItems.map((it) => (
                            <tr
                              key={it.symbol}
                              style={{
                                borderBottom: '1px solid #f2f2f2',
                                cursor: 'pointer',
                                background: rrgHoverSym === it.symbol ? '#fff5f5' : undefined,
                              }}
                              onMouseEnter={() => setRrgHoverSym(it.symbol)}
                              onMouseLeave={() => setRrgHoverSym(null)}
                              onClick={() => {
                                onSelectSymbol(it.symbol);
                                onClose();
                              }}
                            >
                              <td style={{ padding: '6px 8px' }}><b>{it.name}</b></td>
                              <td style={{ padding: '6px', color: '#666' }}>{it.sector}</td>
                              <td style={{ padding: '6px', fontWeight: 700, color: QUAD_META[it.quadrant].color }}>
                                {it.quadrant_cn} ({it.quadrant})
                              </td>
                              <td style={{ padding: '6px' }}>{Number(it.rs_ratio ?? 100).toFixed(2)}</td>
                              <td style={{ padding: '6px' }}>{Number(it.rs_momentum ?? 100).toFixed(2)}</td>
                              <td style={{ padding: '6px' }} className={it.relative_return_20d_pct >= 0 ? 'up' : 'down'}>
                                {it.relative_return_20d_pct >= 0 ? '+' : ''}{Number(it.relative_return_20d_pct ?? 0).toFixed(2)}%
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {quantSub === 'orb' && orbData && (() => {
                const ORB_META: Record<string, { cn: string; bg: string; fg: string; dir: 'UP' | 'DN' | 'MID' }> = {
                  BREAKOUT_ABOVE_ORB30: { cn: '突破30m高点', bg: '#fff1f0', fg: '#cf1322', dir: 'UP' },
                  BREAKOUT_ABOVE_ORB15: { cn: '突破15m高点', bg: '#fff7e6', fg: '#d46b08', dir: 'UP' },
                  INSIDE_RANGE: { cn: '区间震荡蓄势', bg: '#f3f4f6', fg: '#4b5563', dir: 'MID' },
                  BREAKDOWN_BELOW_ORB15: { cn: '跌破15m低点', bg: '#e6fffb', fg: '#08979c', dir: 'DN' },
                  BREAKDOWN_BELOW_ORB30: { cn: '跌破30m低点', bg: '#f6ffed', fg: '#009c67', dir: 'DN' },
                };
                const all = orbData.all_items || [];
                const upN = all.filter((x) => x.orb_state.startsWith('BREAKOUT')).length;
                const dnN = all.filter((x) => x.orb_state.startsWith('BREAKDOWN')).length;
                const recN = all.filter((x) => (x.vwap_reclaim_signal || '').includes('回踩') || (x.vwap_reclaim_signal || '').includes('反抽')).length;
                const visOrb = all.filter((it) => {
                  if (orbFilter === 'BREAKOUT') return it.orb_state.startsWith('BREAKOUT');
                  if (orbFilter === 'BREAKDOWN') return it.orb_state.startsWith('BREAKDOWN');
                  if (orbFilter === 'RECLAIM') return (it.vwap_reclaim_signal || '').includes('回踩') || (it.vwap_reclaim_signal || '').includes('反抽');
                  return true;
                });
                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
                      <b style={{ fontSize: 13.5 }}>🌅 早盘 ORB (15m/30m 开盘区间突破) 与 VWAP 均价线回踩扫描</b>
                      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                        {(
                          [
                            ['ALL', `全部 (${all.length})`],
                            ['BREAKOUT', `🚀 多头突破 (${upN})`],
                            ['BREAKDOWN', `🌊 破位下探 (${dnN})`],
                            ['RECLAIM', `🎯 均价回踩 (${recN})`],
                          ] as const
                        ).map(([k, lbl]) => (
                          <button
                            key={k}
                            className={`q-pill ${orbFilter === k ? 'active' : ''}`}
                            style={{ fontSize: 11, height: 22 }}
                            onClick={() => setOrbFilter(k)}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="muted" style={{ fontSize: 11.5, marginBottom: 8 }}>{orbData.summary}</div>
                    <div style={{ maxHeight: 390, overflowY: 'auto' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '6px 8px' }}>标的</th>
                            <th style={{ padding: '6px' }}>现价 / 涨幅</th>
                            <th style={{ padding: '6px' }}>ORB 突破状态</th>
                            <th style={{ padding: '6px', minWidth: 165 }}>ORB30 区间 &amp; VWAP 相对位置</th>
                            <th style={{ padding: '6px' }}>均价信号</th>
                            <th style={{ padding: '6px', textAlign: 'right' }}>日内强度</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visOrb.map((it) => {
                            const st = ORB_META[it.orb_state] || { cn: it.orb_state, bg: '#f3f4f6', fg: '#4b5563', dir: 'MID' };
                            const lo30 = Math.min(it.orb30_low || it.last_price, it.orb15_low || it.last_price);
                            const hi30 = Math.max(it.orb30_high || it.last_price, it.orb15_high || it.last_price);
                            const minP = Math.min(lo30, it.last_price, it.intraday_vwap || it.last_price);
                            const maxP = Math.max(hi30, it.last_price, it.intraday_vwap || it.last_price);
                            const span = Math.max(0.01, maxP - minP);
                            const pctOf = (p: number) => Math.max(2, Math.min(98, ((p - minP) / span) * 100));
                            const boxL = pctOf(lo30);
                            const boxR = pctOf(hi30);
                            const vwapX = pctOf(it.intraday_vwap || it.last_price);
                            const curX = pctOf(it.last_price);
                            const sc = Number(it.intraday_strength_score ?? 0);
                            return (
                              <tr
                                key={it.symbol}
                                style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                                onClick={() => {
                                  onSelectSymbol(it.symbol);
                                  onClose();
                                }}
                                title={`点击看 ${it.name} 分时图 · ORB30=[¥${fmtNum(lo30)}, ¥${fmtNum(hi30)}] · VWAP=¥${fmtNum(it.intraday_vwap)}`}
                              >
                                <td style={{ padding: '6px 8px', whiteSpace: 'nowrap' }}>
                                  <b>{it.name}</b> <span className="muted" style={{ fontSize: 10 }}>{PRO_TIER_CN[it.cap_tier] || it.cap_tier}</span>
                                </td>
                                <td style={{ padding: '6px', whiteSpace: 'nowrap' }} className={it.change_pct >= 0 ? 'up' : 'down'}>
                                  ¥{fmtNum(it.last_price)} ({it.change_pct >= 0 ? '+' : ''}{Number(it.change_pct ?? 0).toFixed(2)}%)
                                </td>
                                <td style={{ padding: '6px', whiteSpace: 'nowrap' }}>
                                  <span style={{ fontSize: 10.5, fontWeight: 700, padding: '2px 6px', borderRadius: 4, background: st.bg, color: st.fg }}>
                                    {st.cn}
                                  </span>
                                </td>
                                <td style={{ padding: '6px' }}>
                                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9.5, color: '#64748b', marginBottom: 2 }}>
                                    <span>低¥{fmtNum(lo30)}</span>
                                    <span>VWAP {it.dist_to_vwap_pct >= 0 ? '+' : ''}{Number(it.dist_to_vwap_pct ?? 0).toFixed(2)}%</span>
                                    <span>高¥{fmtNum(hi30)}</span>
                                  </div>
                                  <div style={{ position: 'relative', height: 8, background: '#f1f5f9', borderRadius: 4 }}>
                                    {/* ORB30 opening range box */}
                                    <div
                                      style={{
                                        position: 'absolute',
                                        left: `${boxL}%`,
                                        width: `${Math.max(4, boxR - boxL)}%`,
                                        top: 1,
                                        bottom: 1,
                                        background: '#cbd5e1',
                                        borderRadius: 2,
                                      }}
                                    />
                                    {/* VWAP amber marker */}
                                    <div
                                      style={{
                                        position: 'absolute',
                                        left: `calc(${vwapX}% - 1px)`,
                                        top: -1,
                                        bottom: -1,
                                        width: 2,
                                        background: '#f59e0b',
                                      }}
                                    />
                                    {/* Current price dot */}
                                    <div
                                      style={{
                                        position: 'absolute',
                                        left: `calc(${curX}% - 4px)`,
                                        top: 0,
                                        width: 8,
                                        height: 8,
                                        borderRadius: '50%',
                                        background: st.dir === 'UP' ? '#cf1322' : st.dir === 'DN' ? '#009c67' : '#1677ff',
                                        border: '1.5px solid #fff',
                                        boxShadow: '0 1px 2px rgba(0,0,0,0.25)',
                                      }}
                                    />
                                  </div>
                                </td>
                                <td style={{ padding: '6px', fontSize: 11, color: '#334155' }}>{it.vwap_reclaim_signal}</td>
                                <td style={{ padding: '6px', textAlign: 'right', fontWeight: 800, color: sc >= 70 ? '#cf1322' : sc <= 30 ? '#009c67' : '#1e293b' }}>
                                  {sc.toFixed(1)}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {quantSub === 'pairs' && (
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 14 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
                    <b style={{ fontSize: 13.5 }}>🔗 双股协整配对与统计套利诊断 (OLS 对冲 β / 半衰期 / 历史 Z-Score 回归轨迹)</b>
                    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                      {(
                        [
                          ['sh600519', 'sz000858', '茅台×五粮液'],
                          ['sz300750', 'sz002594', '宁德×比亚迪'],
                          ['sh600036', 'sz000001', '招行×平安'],
                          ['sh688981', 'sh688256', '中芯×寒武纪'],
                        ] as const
                      ).map(([sa, sb, lbl]) => (
                        <button
                          key={lbl}
                          className={`q-pill ${pairSymA === sa && pairSymB === sb ? 'active' : ''}`}
                          style={{ fontSize: 10.5, padding: '1px 7px', height: 22 }}
                          disabled={pairsBusy}
                          onClick={() => jumpToPairsAnalysis(sa, sb)}
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 12, flexWrap: 'wrap' }}>
                    <input
                      className="ticket-input mono"
                      style={{ width: 120, height: 28 }}
                      value={pairSymA}
                      onChange={(e) => setPairSymA(e.target.value)}
                      placeholder="标的A如 sh600519"
                    />
                    <span className="muted">vs</span>
                    <input
                      className="ticket-input mono"
                      style={{ width: 120, height: 28 }}
                      value={pairSymB}
                      onChange={(e) => setPairSymB(e.target.value)}
                      placeholder="标的B如 sz000858"
                    />
                    <button
                      className="ctrl-btn danger"
                      style={{ height: 28, fontWeight: 700 }}
                      disabled={pairsBusy}
                      onClick={() => jumpToPairsAnalysis(pairSymA, pairSymB)}
                    >
                      {pairsBusy ? '分析中...' : '运行协整分析'}
                    </button>
                  </div>
                  {pairsData && (
                    <div style={{ background: '#fafafa', padding: 12, borderRadius: 6, fontSize: 12.5, lineHeight: 1.7 }} className="mono">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
                        <div>
                          <b>{pairsData.name_a} ({pairsData.symbol_a}) vs {pairsData.name_b} ({pairsData.symbol_b})</b> · 协整质量：
                          <b className={pairsData.cointegration_quality === 'STRONG' ? 'up' : pairsData.cointegration_quality === 'MODERATE' ? '' : 'muted'}>
                            {pairsData.cointegration_quality}
                          </b>{' '}
                          · 信号：<b>{pairsData.signal}</b>
                        </div>
                        <div style={{ display: 'flex', gap: 6, fontSize: 11 }}>
                          <span style={{ padding: '1px 6px', borderRadius: 4, background: '#e6f4ff', color: '#0958d9', fontWeight: 700 }}>
                            穿越0轴 {pairsData.z_crossing_count ?? 0}次
                          </span>
                          <span style={{ padding: '1px 6px', borderRadius: 4, background: '#fff1f0', color: '#cf1322', fontWeight: 700 }}>
                            峰值偏离 ±{Number(pairsData.max_abs_zscore ?? Math.abs(pairsData.current_zscore)).toFixed(2)}σ
                          </span>
                        </div>
                      </div>
                      <div>
                        对冲系数 β = <b>{Number(pairsData.hedge_ratio_beta ?? 0).toFixed(3)}</b> · 相关系数 r = <b>{Number(pairsData.pearson_corr ?? 0).toFixed(3)}</b> · R² = <b>{Number(pairsData.r_squared ?? 0).toFixed(3)}</b> · 当前 Z-Score = <b>{Number(pairsData.current_zscore ?? 0).toFixed(2)}</b>
                        {pairsData.half_life_days ? ` · 回归半衰期 ${pairsData.half_life_days.toFixed(1)} 日` : ''}
                      </div>

                      {/* 45-Day Historical Spread Z-Score Mean-Reversion Channel SVG */}
                      {pairsData.series && pairsData.series.length >= 5 && (() => {
                        const pts = pairsData.series;
                        const W = 880;
                        const H = 178;
                        const padL = 42;
                        const padR = 22;
                        const padT = 18;
                        const padB = 24;
                        const plotW = W - padL - padR;
                        const plotH = H - padT - padB;
                        const maxZ = Math.max(2.6, Math.ceil((Math.max(...pts.map((p) => Math.abs(p.zscore))) + 0.35) * 2) / 2);
                        const xOf = (i: number) => padL + (i / Math.max(1, pts.length - 1)) * plotW;
                        const yOf = (z: number) => padT + ((maxZ - z) / (2 * maxZ)) * plotH;
                        const yPos2 = yOf(2.0);
                        const yNeg2 = yOf(-2.0);
                        const yPos05 = yOf(0.5);
                        const yNeg05 = yOf(-0.5);
                        const yZero = yOf(0.0);
                        const poly = pts.map((p, i) => `${xOf(i).toFixed(1)},${yOf(p.zscore).toFixed(1)}`).join(' ');
                        const activeIdx = hoveredPairIdx !== null && hoveredPairIdx < pts.length ? hoveredPairIdx : pts.length - 1;
                        const activePt = pts[activeIdx];
                        return (
                          <div style={{ margin: '8px 0', background: '#fff', border: '1px solid #e8ecf2', borderRadius: 6, padding: '8px 10px' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 4, fontSize: 11 }}>
                              <b style={{ color: '#1e293b' }}>📈 近 {pts.length} 交易日价差 Z-Score 均值回归轨迹 (±2σ 开仓 / ±0.5σ 收敛)</b>
                              <span className="mono" style={{ color: '#334155', fontSize: 11 }}>
                                ⏱ <b>{activePt.date}</b> · {pairsData.name_a} ¥{activePt.price_a.toFixed(2)} / {pairsData.name_b} ¥{activePt.price_b.toFixed(2)} · 残差 {activePt.spread.toFixed(4)} ·{' '}
                                <b style={{ color: activePt.zscore >= 2 ? '#009c67' : activePt.zscore <= -2 ? '#cf1322' : '#1677ff' }}>
                                  Z = {activePt.zscore >= 0 ? '+' : ''}{activePt.zscore.toFixed(2)}σ
                                </b>
                              </span>
                            </div>
                            <svg
                              viewBox={`0 0 ${W} ${H}`}
                              style={{ width: '100%', height: 178, display: 'block', cursor: 'crosshair' }}
                              onMouseLeave={() => setHoveredPairIdx(null)}
                              onMouseMove={(e) => {
                                const rect = e.currentTarget.getBoundingClientRect();
                                const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                                const frac = Math.max(0, Math.min(1, (relX - padL) / plotW));
                                setHoveredPairIdx(Math.round(frac * (pts.length - 1)));
                              }}
                            >
                              {/* Upper >= +2σ Short-A/Long-B Zone */}
                              <rect x={padL} y={padT} width={plotW} height={Math.max(0, yPos2 - padT)} fill="rgba(0,168,112,0.08)" />
                              {/* Center ±0.5σ Convergence Zone */}
                              <rect x={padL} y={yPos05} width={plotW} height={Math.max(0, yNeg05 - yPos05)} fill="rgba(22,119,255,0.05)" />
                              {/* Lower <= -2σ Long-A/Short-B Zone */}
                              <rect x={padL} y={yNeg2} width={plotW} height={Math.max(0, padT + plotH - yNeg2)} fill="rgba(207,19,34,0.08)" />

                              {/* Horizontal Reference Guides */}
                              <line x1={padL} y1={yPos2} x2={W - padR} y2={yPos2} stroke="#00a870" strokeWidth="1" strokeDasharray="4,3" />
                              <line x1={padL} y1={yPos05} x2={W - padR} y2={yPos05} stroke="#93c5fd" strokeWidth="0.9" strokeDasharray="2,3" />
                              <line x1={padL} y1={yZero} x2={W - padR} y2={yZero} stroke="#64748b" strokeWidth="1.1" />
                              <line x1={padL} y1={yNeg05} x2={W - padR} y2={yNeg05} stroke="#93c5fd" strokeWidth="0.9" strokeDasharray="2,3" />
                              <line x1={padL} y1={yNeg2} x2={W - padR} y2={yNeg2} stroke="#cf1322" strokeWidth="1" strokeDasharray="4,3" />

                              {/* Y-axis labels */}
                              <text x={padL - 5} y={yPos2 + 3} textAnchor="end" fontSize="9.5" fill="#009c67">+2σ</text>
                              <text x={padL - 5} y={yZero + 3} textAnchor="end" fontSize="9.5" fill="#475569">0.0</text>
                              <text x={padL - 5} y={yNeg2 + 3} textAnchor="end" fontSize="9.5" fill="#cf1322">-2σ</text>

                              {/* Z-Score Polyline */}
                              <polyline fill="none" stroke="#1677ff" strokeWidth="2" points={poly} />

                              {/* Signal Excursion Dots (|Z| >= 2.0) */}
                              {pts.map((pt, i) =>
                                Math.abs(pt.zscore) >= 2.0 ? (
                                  <circle
                                    key={pt.date}
                                    cx={xOf(i)}
                                    cy={yOf(pt.zscore)}
                                    r="3.2"
                                    fill={pt.zscore <= -2.0 ? '#cf1322' : '#009c67'}
                                    stroke="#fff"
                                    strokeWidth="1"
                                  />
                                ) : null
                              )}

                              {/* Active Hover Crosshair & Highlight Dot */}
                              <line x1={xOf(activeIdx)} y1={padT} x2={xOf(activeIdx)} y2={padT + plotH} stroke="#94a3b8" strokeWidth="1" strokeDasharray="3,2" />
                              <circle
                                cx={xOf(activeIdx)}
                                cy={yOf(activePt.zscore)}
                                r="4.6"
                                fill={activePt.zscore <= -2 ? '#cf1322' : activePt.zscore >= 2 ? '#009c67' : '#1677ff'}
                                stroke="#fff"
                                strokeWidth="1.8"
                              />

                              {/* X-axis Date Ticks */}
                              {[0, Math.floor(pts.length / 2), pts.length - 1].map((idx) => (
                                <text
                                  key={idx}
                                  x={xOf(idx)}
                                  y={H - 6}
                                  textAnchor={idx === 0 ? 'start' : idx === pts.length - 1 ? 'end' : 'middle'}
                                  fontSize="9.5"
                                  fill="#64748b"
                                >
                                  {pts[idx].date}
                                </text>
                              ))}
                            </svg>
                          </div>
                        );
                      })()}
                      {/* Visual Spread Z-Score Gauge Bar (-3σ .. 0 .. +3σ) */}
                      {(() => {
                        const z = Number(pairsData.current_zscore ?? 0);
                        const clamped = Math.max(-3, Math.min(3, z));
                        const pct = ((clamped + 3) / 6) * 100;
                        const zColor = Math.abs(z) >= 1.5 ? '#cf1322' : Math.abs(z) >= 0.8 ? '#d46b08' : '#1677ff';
                        return (
                          <div style={{ margin: '8px 0 6px', padding: '6px 10px', background: '#fff', border: '1px solid #eef0f4', borderRadius: 6 }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: '#64748b', marginBottom: 4 }}>
                              <span>-3σ（强烈做多A / 做空B）</span>
                              <span style={{ color: zColor, fontWeight: 700 }}>价差偏离 Z = {z >= 0 ? '+' : ''}{z.toFixed(2)}σ</span>
                              <span>+3σ（强烈做空A / 做多B）</span>
                            </div>
                            <div style={{ position: 'relative', height: 8, borderRadius: 4, background: 'linear-gradient(90deg, #ffccc7 0%, #f0f5ff 35%, #f8fafc 50%, #f0f5ff 65%, #b7ebcf 100%)', border: '1px solid #e2e8f0' }}>
                              <div style={{ position: 'absolute', left: '50%', top: 0, bottom: 0, width: 1, background: '#94a3b8' }} />
                              <div style={{ position: 'absolute', left: '25%', top: 0, bottom: 0, width: 1, background: 'rgba(207,19,34,0.35)' }} />
                              <div style={{ position: 'absolute', left: '75%', top: 0, bottom: 0, width: 1, background: 'rgba(0,168,84,0.35)' }} />
                              <div
                                style={{
                                  position: 'absolute',
                                  left: `calc(${pct.toFixed(1)}% - 5px)`,
                                  top: -2,
                                  width: 10,
                                  height: 10,
                                  borderRadius: '50%',
                                  background: zColor,
                                  border: '2px solid #ffffff',
                                  boxShadow: '0 1px 4px rgba(0,0,0,0.28)',
                                }}
                              />
                            </div>
                          </div>
                        );
                      })()}
                      <div className="muted" style={{ fontSize: 12 }}>{pairsData.summary}</div>
                      <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px dashed #d9d9d9', display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', fontSize: 11.5 }}>
                        <b style={{ color: '#0958d9' }}>🤖 双股配对自动触发单 / 立即执行：</b>
                        <span>比价(A/B)</span>
                        <select className="ctrl-select" style={{ height: 24, width: 'auto', fontSize: 11 }} value={pairOp} onChange={(e) => setPairOp(e.target.value as 'LTE' | 'GTE')}>
                          <option value="LTE">≤</option>
                          <option value="GTE">≥</option>
                        </select>
                        <input
                          className="ticket-input mono"
                          style={{ width: 78, flex: 'none', height: 24, padding: '0 6px', fontSize: 11.5 }}
                          type="number"
                          step="0.01"
                          value={pairRatioStr}
                          onChange={(e) => setPairRatioStr(e.target.value)}
                        />
                        <select className="ctrl-select" style={{ height: 24, width: 'auto', fontSize: 11 }} value={pairAction} onChange={(e) => setPairAction(e.target.value as any)}>
                          <option value="BUY_A_SELL_B">买A卖B</option>
                          <option value="SELL_A_BUY_B">卖A买B</option>
                          <option value="BUY_A_ONLY">仅买A</option>
                          <option value="BUY_B_ONLY">仅买B</option>
                        </select>
                        {(() => {
                          const starA = isStarSym(pairsData.symbol_a);
                          const starB = isStarSym(pairsData.symbol_b);
                          const lastPt = pairsData.series && pairsData.series.length > 0 ? pairsData.series[pairsData.series.length - 1] : null;
                          const normQty = (raw: string, isStar: boolean) => {
                            const n = parseInt(raw, 10) || (isStar ? 200 : 100);
                            return isStar ? Math.max(200, n) : Math.max(100, Math.round(n / 100) * 100);
                          };
                          return (
                            <>
                              <span title={starA ? '标的A为科创板：单笔须≥200股，可1股递增' : '100股整数倍'}>
                                A股数{starA ? '(科创≥200)' : ''}
                              </span>
                              <input
                                className="ticket-input mono"
                                style={{ width: 78, flex: 'none', height: 24, padding: '0 6px', fontSize: 11.5 }}
                                type="number"
                                step={starA ? '1' : '100'}
                                min={starA ? '200' : '100'}
                                value={pairQtyA}
                                onChange={(e) => setPairQtyA(e.target.value)}
                              />
                              <span title={starB ? '标的B为科创板：单笔须≥200股，可1股递增' : '100股整数倍'}>
                                B股数{starB ? '(科创≥200)' : ''}
                              </span>
                              <input
                                className="ticket-input mono"
                                style={{ width: 78, flex: 'none', height: 24, padding: '0 6px', fontSize: 11.5 }}
                                type="number"
                                step={starB ? '1' : '100'}
                                min={starB ? '200' : '100'}
                                value={pairQtyB}
                                onChange={(e) => setPairQtyB(e.target.value)}
                              />
                              {lastPt && lastPt.price_a > 0 && lastPt.price_b > 0 && (
                                <button
                                  type="button"
                                  className="ctrl-btn"
                                  style={{ height: 24, fontSize: 10.5, padding: '0 6px' }}
                                  title="按当前 A 腿市值 × |β| 自动推算等风险中性 B 腿合规股数（自动遵守科创板≥200股）"
                                  onClick={() => {
                                    const qa = normQty(pairQtyA, starA);
                                    const beta = Math.max(0.25, Math.min(3.0, Math.abs(pairsData.hedge_ratio_beta || 1.0)));
                                    const targetBVal = qa * lastPt.price_a * beta;
                                    const rawB = Math.round(targetBVal / lastPt.price_b);
                                    const qb = starB ? Math.max(200, rawB) : Math.max(100, Math.round(rawB / 100) * 100);
                                    setPairQtyA(String(qa));
                                    setPairQtyB(String(qb));
                                    onNotify(
                                      `已按 |β|=${beta.toFixed(2)} 自动匹配双腿：A=${fmtSharesBySym(pairsData.symbol_a, qa)} / B=${fmtSharesBySym(pairsData.symbol_b, qb)}`,
                                      'ok',
                                    );
                                  }}
                                >
                                  ⚖️ 等值β算股
                                </button>
                              )}
                              <button
                                className="ctrl-btn danger"
                                style={{ height: 24, fontSize: 11, fontWeight: 700 }}
                                onClick={async () => {
                                  try {
                                    const qa = pairAction === 'BUY_B_ONLY' ? 0 : normQty(pairQtyA, starA);
                                    const qb = pairAction === 'BUY_A_ONLY' ? 0 : normQty(pairQtyB, starB);
                                    const rec = await api.createPairsAlgo({
                                      symbol_a: pairsData.symbol_a,
                                      symbol_b: pairsData.symbol_b,
                                      trigger_ratio_op: pairOp,
                                      trigger_ratio: Math.max(0.0001, parseFloat(pairRatioStr) || 1.0),
                                      action_on_trigger: pairAction,
                                      qty_a: qa,
                                      qty_b: qb,
                                      note: `配对套利(${pairsData.cointegration_quality}, Z=${Number(pairsData.current_zscore ?? 0).toFixed(2)})`,
                                    });
                                    onNotify(`配对套利自动单已启动 (${rec.task_id})：${rec.note}`, 'ok');
                                  } catch (e: any) {
                                    onNotify(`配对自动单创建失败：${e?.message || e}`, 'err');
                                  }
                                }}
                              >
                                挂配对套利单
                              </button>
                              <button
                                className="ctrl-btn"
                                style={{ height: 24, fontSize: 11, fontWeight: 700, background: '#fff7e6', borderColor: '#ffd591', color: '#ad4e00' }}
                                title="按上方所选配对方向与板规合规股数立即先卖后买执行双腿篮子撮合"
                                onClick={async () => {
                                  try {
                                    const qa = normQty(pairQtyA, starA);
                                    const qb = normQty(pairQtyB, starB);
                                    // Put SELL leg first so proceeds are released cleanly before BUY leg!
                                    const legs: Array<{ symbol: string; side: 'BUY' | 'SELL'; quantity: number; order_type: 'BEST_5_IOC' }> = [];
                                    if (pairAction === 'BUY_A_SELL_B') {
                                      legs.push({ symbol: pairsData.symbol_b, side: 'SELL', quantity: qb, order_type: 'BEST_5_IOC' });
                                      legs.push({ symbol: pairsData.symbol_a, side: 'BUY', quantity: qa, order_type: 'BEST_5_IOC' });
                                    } else if (pairAction === 'SELL_A_BUY_B') {
                                      legs.push({ symbol: pairsData.symbol_a, side: 'SELL', quantity: qa, order_type: 'BEST_5_IOC' });
                                      legs.push({ symbol: pairsData.symbol_b, side: 'BUY', quantity: qb, order_type: 'BEST_5_IOC' });
                                    } else if (pairAction === 'BUY_A_ONLY') {
                                      legs.push({ symbol: pairsData.symbol_a, side: 'BUY', quantity: qa, order_type: 'BEST_5_IOC' });
                                    } else {
                                      legs.push({ symbol: pairsData.symbol_b, side: 'BUY', quantity: qb, order_type: 'BEST_5_IOC' });
                                    }
                                    const resp = await api.placeBasketOrder({ legs });
                                    const filledN = resp.results.filter((x) => (x.filled_qty || 0) > 0).length;
                                    const rejMsgs = resp.results.filter((x) => x.status === 'REJECTED').map((x) => x.message).join('；');
                                    onNotify(
                                      `配对即时篮子执行完成：成功成交 ${filledN}/${legs.length} 腿（${pairsData.name_a}/${pairsData.name_b}）${rejMsgs ? ` · ${rejMsgs}` : ''}`,
                                      filledN > 0 ? 'ok' : 'warn',
                                    );
                                  } catch (e: any) {
                                    onNotify(`配对即时下单失败：${e?.message || e}`, 'err');
                                  }
                                }}
                              >
                                ⚡ 按当前方向立即下单
                              </button>
                            </>
                          );
                        })()}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {quantSub === 'streak' && streakData && (
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 6 }}>
                    <div>
                      <b style={{ fontSize: 13.5 }}>🔥 全市场实盘连板天梯与炸板生态 ({streakData.trade_date})</b>
                      {streakData.source && (
                        <span className="muted" style={{ fontSize: 11, marginLeft: 8 }}>数据源：{streakData.source}</span>
                      )}
                    </div>
                    <span style={{ fontSize: 11.5, fontWeight: 700, padding: '2px 8px', borderRadius: 4, background: '#fff1f0', color: '#cf1322' }}>
                      {streakData.relay_ecology_label}
                    </span>
                  </div>

                  {/* 4 Institutional Ecology KPI Cards */}
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8, marginBottom: 10 }} className="mono">
                    <div style={{ border: '1px solid #ffd6d6', background: '#fff5f5', borderRadius: 6, padding: '7px 10px' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>全市场涨停封板</div>
                      <div style={{ fontSize: 18, fontWeight: 800, color: '#cf1322' }}>{streakData.sealed_limit_up_count} <span style={{ fontSize: 11, fontWeight: 500 }}>家</span></div>
                    </div>
                    <div style={{ border: '1px solid #ffe58f', background: '#fffbe6', borderRadius: 6, padding: '7px 10px' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>盘中炸板 / 封板成功率</div>
                      <div style={{ fontSize: 16, fontWeight: 800, color: '#d46b08' }}>
                        {streakData.broken_board_count}家 <span style={{ fontSize: 11.5, color: '#009c67' }}>({streakData.seal_success_rate_pct.toFixed(1)}%)</span>
                      </div>
                    </div>
                    <div style={{ border: '1px solid #b7eb8f', background: '#f6ffed', borderRadius: 6, padding: '7px 10px' }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>全市场跌停家数</div>
                      <div style={{ fontSize: 18, fontWeight: 800, color: '#009c67' }}>{streakData.limit_down_count} <span style={{ fontSize: 11, fontWeight: 500 }}>家</span></div>
                    </div>
                    <div
                      style={{
                        border: '1px solid #ffd8bf',
                        background: 'linear-gradient(135deg, #fff7e6 0%, #fff1f0 100%)',
                        borderRadius: 6,
                        padding: '7px 10px',
                        cursor: streakData.space_dragon ? 'pointer' : 'default',
                      }}
                      onClick={() => {
                        if (streakData.space_dragon) {
                          onSelectSymbol(streakData.space_dragon.symbol);
                          onClose();
                        }
                      }}
                      title={streakData.space_dragon ? `点击跳转空间总龙头 ${streakData.space_dragon.name}` : undefined}
                    >
                      <div className="muted" style={{ fontSize: 10.5 }}>👑 市场空间总龙头 ({streakData.max_streak}连板)</div>
                      <div style={{ fontSize: 14, fontWeight: 800, color: '#cf1322', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {streakData.space_dragon ? `${streakData.space_dragon.name} +${streakData.space_dragon.change_pct.toFixed(1)}%` : '--'}
                      </div>
                    </div>
                  </div>

                  {/* Dominant Themes / Board Structure Strip */}
                  {streakData.dominant_themes.length > 0 && (
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
                      {streakData.dominant_themes.slice(0, 8).map((th) => (
                        <span key={th.theme} className="tag-mini" style={{ background: '#fff1f0', color: '#cf1322', padding: '3px 8px', border: '1px solid #ffccc7' }}>
                          <b>{th.theme}</b> · {th.limit_up_count}板{th.broken_count > 0 ? `/炸${th.broken_count}` : ''} · 龙头 {th.lead_name}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Descending Streak Ladder Pyramid */}
                  {streakData.tiers.length > 0 ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 7, marginBottom: 10 }}>
                      {streakData.tiers.map((tier) => {
                        const isTop = tier.streak === streakData.max_streak && tier.streak >= 2;
                        const tierBg = isTop ? '#fff5f5' : tier.streak >= 2 ? '#fffaf0' : '#fafafa';
                        const tierBorder = isTop ? '#ffa39e' : tier.streak >= 2 ? '#ffe58f' : '#eceef2';
                        return (
                          <div
                            key={tier.streak}
                            style={{
                              background: tierBg,
                              border: `1px solid ${tierBorder}`,
                              padding: '8px 10px',
                              borderRadius: 6,
                              display: 'grid',
                              gridTemplateColumns: '96px 1fr',
                              gap: 10,
                              alignItems: 'center',
                            }}
                          >
                            <div className="mono">
                              <div style={{ fontSize: 13, fontWeight: 800, color: isTop ? '#cf1322' : tier.streak >= 2 ? '#d46b08' : '#334155' }}>
                                {isTop ? '👑 ' : ''}{tier.label}
                              </div>
                              <div className="muted" style={{ fontSize: 10.5 }}>{tier.count} 只封板</div>
                            </div>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                              {tier.stocks.slice(0, 14).map((st) => (
                                <button
                                  key={st.symbol}
                                  className="ctrl-btn"
                                  style={{ height: 24, fontSize: 11, padding: '0 7px', background: '#fff' }}
                                  onClick={() => {
                                    onSelectSymbol(st.symbol);
                                    onClose();
                                  }}
                                  title={`${st.name} (${st.symbol}) · ¥${st.price.toFixed(2)} (+${st.change_pct.toFixed(2)}%) · 换手 ${st.turnover_rate_pct.toFixed(1)}% · 成交 ${st.turnover_yi.toFixed(2)}亿`}
                                >
                                  <b>{st.name}</b>
                                  <span className="up mono" style={{ marginLeft: 4, fontSize: 10.5 }}>+{st.change_pct.toFixed(1)}%</span>
                                  {st.turnover_rate_pct > 0 && (
                                    <span className="muted mono" style={{ marginLeft: 3, fontSize: 10 }}>换{st.turnover_rate_pct.toFixed(0)}%</span>
                                  )}
                                </button>
                              ))}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="muted" style={{ padding: 14, textAlign: 'center' }}>{streakData.summary}</div>
                  )}

                  {/* Broken-Board Risk Warning Strip */}
                  {streakData.broken_samples && streakData.broken_samples.length > 0 && (
                    <div style={{ border: '1px dashed #ffd591', background: '#fffdf5', borderRadius: 6, padding: '7px 10px' }}>
                      <div style={{ fontSize: 11.5, fontWeight: 700, color: '#d46b08', marginBottom: 5 }}>
                        ⚠️ 今日盘中触及涨停后炸板警示池 ({streakData.broken_board_count}家 · 点击查看盘口分歧)
                      </div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                        {streakData.broken_samples.map((bk) => (
                          <button
                            key={bk.symbol}
                            className="ctrl-btn"
                            style={{ height: 22, fontSize: 11, padding: '0 7px', borderColor: '#ffd591', background: '#fff' }}
                            onClick={() => {
                              onSelectSymbol(bk.symbol);
                              onClose();
                            }}
                          >
                            {bk.name} <span className="mono" style={{ marginLeft: 3, color: bk.change_pct >= 0 ? '#d46b08' : '#009c67' }}>{bk.change_pct >= 0 ? '+' : ''}{bk.change_pct.toFixed(1)}%</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {quantSub === 'optimizer' && (
                <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                    <b style={{ fontSize: 13.5 }}>📐 马科维茨 / 风险平价组合优化 (Ledoit-Wolf 协方差压缩)</b>
                    <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                      {(
                        [
                          ['RISK_PARITY', '风险平价'],
                          ['MAX_SHARPE', '最大夏普'],
                          ['MIN_VOLATILITY', '最小波动'],
                          ['MAX_DIVERSIFICATION', '最大分散'],
                        ] as const
                      ).map(([k, lbl]) => (
                        <button
                          key={k}
                          className={`ctrl-btn ${optObj === k ? 'danger' : ''}`}
                          onClick={async () => {
                            setOptObj(k);
                            const res = await api.optimizePortfolio(k);
                            setOptData(res);
                          }}
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                  {optData && (
                    <>
                      <div className="mono" style={{ display: 'flex', gap: 14, fontSize: 12, marginBottom: 10, background: '#f8f9fb', padding: '7px 10px', borderRadius: 6, flexWrap: 'wrap' }}>
                        <span>预期年化 <b className={optData.expected_ann_return_pct >= 0 ? 'up' : 'down'}>{optData.expected_ann_return_pct.toFixed(1)}%</b></span>
                        <span>年化波动 <b>{optData.ann_vol_pct.toFixed(1)}%</b></span>
                        <span>夏普比率 <b>{optData.sharpe_ratio.toFixed(2)}</b></span>
                        <span>分散化比率 <b>{optData.diversification_ratio.toFixed(2)}</b></span>
                        <button
                          className="ctrl-btn"
                          style={{ height: 22, fontSize: 11, marginLeft: 'auto' }}
                          disabled={rebalanceBusy}
                          onClick={() =>
                            runRebalancePreview(
                              `组合优化 (${optObj})`,
                              optData.rebalance_target_weights,
                              false,
                            )
                          }
                        >
                          预演调仓计划
                        </button>
                        <button
                          className="ctrl-btn danger"
                          style={{ height: 22, fontSize: 11, fontWeight: 700 }}
                          disabled={rebalanceBusy}
                          onClick={async () => {
                            setRebalanceBusy(true);
                            try {
                              const r = await api.rebalancePortfolio(optData.rebalance_target_weights, false, {
                                weighting_mode: 'CUSTOM',
                              });
                              setRebalancePreview({
                                title: `组合优化 (${optObj})`,
                                targetWeights: optData.rebalance_target_weights,
                                liquidateUnlisted: false,
                                res: r,
                              });
                              onNotify(`一键组合调仓已执行 (${r.weighting_mode})：成交 ${r.executed_legs} 笔，买入 ${fmtMoney(r.total_buy_rmb)}`, 'ok');
                            } catch (e: any) {
                              onNotify(`组合调仓失败：${e?.message || e}`, 'err');
                            } finally {
                              setRebalanceBusy(false);
                            }
                          }}
                        >
                          一键执行调仓
                        </button>
                      </div>
                      <div className="mono" style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 11.5, marginBottom: 8, background: '#fffaf5', border: '1px solid #ffd8bf', padding: '6px 10px', borderRadius: 6, flexWrap: 'wrap' }}>
                        <b style={{ color: '#d4380d' }}>🧺 一篮子按权建仓</b>
                        <span className="muted">预算</span>
                        <input
                          className="ticket-input mono"
                          style={{ width: 62, height: 22, fontSize: 11.5 }}
                          type="number"
                          value={basketBudgetWan}
                          onChange={(e) => setBasketBudgetWan(e.target.value)}
                        />
                        <span>万元</span>
                        <button
                          className="ctrl-btn"
                          style={{ height: 22, fontSize: 11 }}
                          onClick={async () => {
                            const totalRmb = Math.max(20_000, (parseFloat(basketBudgetWan) || 50) * 10_000);
                            const legs = optData.allocations
                              .filter((a) => a.weight_pct >= 2)
                              .map((a) => ({
                                symbol: a.symbol,
                                side: 'BUY' as const,
                                target_notional_rmb: Math.round((totalRmb * a.weight_pct) / 100),
                                order_type: 'BEST_5_IOC' as const,
                              }));
                            try {
                              const r = await api.placeBasketOrder({ legs, dry_run: true, atomic_precheck: true, reason: `优化组合(${optObj})预演` });
                              setBasketRes(r);
                              onNotify(`一篮子滑点预演完成：${r.accepted_legs}/${r.total_legs} 腿通过，预估总金额 ${fmtMoney(r.total_notional_rmb)}，加权滑点 ${r.weighted_slippage_bps.toFixed(1)}bp`, 'ok');
                            } catch (e: any) {
                              onNotify(`一篮子预演失败：${e?.message || e}`, 'err');
                            }
                          }}
                        >
                          预演全篮滑点 (Dry-Run)
                        </button>
                        <button
                          className="ctrl-btn danger"
                          style={{ height: 22, fontSize: 11, fontWeight: 700 }}
                          onClick={async () => {
                            const totalRmb = Math.max(20_000, (parseFloat(basketBudgetWan) || 50) * 10_000);
                            const legs = optData.allocations
                              .filter((a) => a.weight_pct >= 2)
                              .map((a) => ({
                                symbol: a.symbol,
                                side: 'BUY' as const,
                                target_notional_rmb: Math.round((totalRmb * a.weight_pct) / 100),
                                order_type: 'BEST_5_IOC' as const,
                              }));
                            try {
                              const r = await api.placeBasketOrder({ legs, dry_run: false, atomic_precheck: true, reason: `优化组合(${optObj})一篮子建仓` });
                              setBasketRes(r);
                              onNotify(`一篮子原子建仓完成：成交 ${r.accepted_legs}/${r.total_legs} 腿，实际成交额 ${fmtMoney(r.total_notional_rmb)}`, 'ok');
                            } catch (e: any) {
                              onNotify(`一篮子建仓失败：${e?.message || e}`, 'err');
                            }
                          }}
                        >
                          原子预检一键建仓
                        </button>
                      </div>
                      {basketRes && (
                        <div className="mono" style={{ marginBottom: 8, padding: '6px 10px', borderRadius: 6, background: '#f6ffed', border: '1px solid #b7eb8f', fontSize: 11 }}>
                          <b>{basketRes.dry_run ? '【预演回执】' : '【实盘回执】'}</b> 篮子ID {basketRes.basket_id} · 通过 {basketRes.accepted_legs}/{basketRes.total_legs} 腿 · 金额 {fmtMoney(basketRes.total_notional_rmb)} · 加权滑点 {basketRes.weighted_slippage_bps.toFixed(1)}bp
                          <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                            {basketRes.results.map((lg) => (
                              <span key={lg.symbol} style={{ background: '#fff', border: '1px solid #d9f7be', padding: '1px 6px', borderRadius: 4 }}>
                                {lg.symbol.slice(2)} {lg.resolved_quantity}股 ({lg.status}, {lg.est_or_actual_slippage_bps.toFixed(1)}bp)
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                      {/* Dual Institutional Optimization Charts: Markowitz Efficient Frontier SVG + Weight vs Risk Contribution */}
                      {(() => {
                        const ef = optData.efficient_frontier || [];
                        const allocs = optData.allocations || [];
                        const allVols = [
                          ...ef.map((p) => p.ann_vol_pct),
                          ...allocs.map((a) => a.ann_vol_pct),
                          optData.ann_vol_pct,
                        ];
                        const allRets = [
                          ...ef.map((p) => p.expected_ann_return_pct),
                          ...allocs.map((a) => a.expected_ann_return_pct),
                          optData.expected_ann_return_pct,
                        ];
                        const minV = Math.max(0, Math.min(...allVols) - 3);
                        const maxV = Math.max(minV + 6, Math.max(...allVols) + 3);
                        const minR = Math.min(...allRets) - 5;
                        const maxR = Math.max(minR + 10, Math.max(...allRets) + 5);
                        const W = 470;
                        const H = 205;
                        const pL = 42;
                        const pR = 16;
                        const pT = 16;
                        const pB = 26;
                        const xOf = (v: number) => pL + ((v - minV) / Math.max(1e-6, maxV - minV)) * (W - pL - pR);
                        const yOf = (r: number) => pT + ((maxR - r) / Math.max(1e-6, maxR - minR)) * (H - pT - pB);
                        const efPath = ef.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.ann_vol_pct).toFixed(1)},${yOf(p.expected_ann_return_pct).toFixed(1)}`).join(' ');
                        const hovPt = frontierHoverIdx !== null && ef[frontierHoverIdx] ? ef[frontierHoverIdx] : null;
                        const maxBarPct = Math.max(25, ...allocs.map((a) => Math.max(a.weight_pct, a.risk_contribution_pct)));
                        const eqRiskPct = allocs.length > 0 ? 100 / allocs.length : 0;

                        return (
                          <div style={{ display: 'grid', gridTemplateColumns: '1.15fr 1fr', gap: 10, marginBottom: 10 }}>
                            {/* Left: Markowitz Efficient Frontier Curve SVG */}
                            <div style={{ border: '1px solid #e6eaf2', borderRadius: 8, padding: '8px 10px', background: 'linear-gradient(180deg, #fafcff 0%, #ffffff 100%)' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5, marginBottom: 4, gap: 6 }}>
                                <b style={{ color: '#1f2329' }}>📈 马科维茨有效前沿曲线 (Efficient Frontier)</b>
                                <span className="mono" style={{ fontSize: 10.5, color: hovPt ? '#1677ff' : '#64748b' }}>
                                  {hovPt
                                    ? `前沿点: 波动 ${hovPt.ann_vol_pct.toFixed(1)}% · 收益 ${hovPt.expected_ann_return_pct.toFixed(1)}% · Sharpe ${hovPt.sharpe_ratio.toFixed(2)}`
                                    : `Ledoit-Wolf α=${optData.shrinkage_alpha.toFixed(2)} · 蓝线=有效前沿 · ★=当前最优`}
                                </span>
                              </div>
                              <svg
                                viewBox={`0 0 ${W} ${H}`}
                                style={{ width: '100%', height: 192, display: 'block', background: '#fff', borderRadius: 6, border: '1px solid #edf0f5' }}
                                onMouseLeave={() => setFrontierHoverIdx(null)}
                              >
                                {/* Horizontal 0% return line if visible */}
                                {minR < 0 && maxR > 0 && (
                                  <line x1={pL} y1={yOf(0)} x2={W - pR} y2={yOf(0)} stroke="#cbd5e1" strokeDasharray="3 3" strokeWidth="1" />
                                )}
                                {/* Grid box */}
                                <rect x={pL} y={pT} width={W - pL - pR} height={H - pT - pB} fill="none" stroke="#e2e8f0" strokeWidth="1" />
                                {/* Y & X axis ticks */}
                                <text x={pL - 5} y={pT + 6} textAnchor="end" fontSize="9" fill="#64748b" fontFamily="Consolas, monospace">{maxR.toFixed(0)}%</text>
                                <text x={pL - 5} y={(pT + H - pB) / 2 + 3} textAnchor="end" fontSize="9" fill="#64748b" fontFamily="Consolas, monospace">{((maxR + minR) / 2).toFixed(0)}%</text>
                                <text x={pL - 5} y={H - pB} textAnchor="end" fontSize="9" fill="#64748b" fontFamily="Consolas, monospace">{minR.toFixed(0)}%</text>
                                <text x={pL} y={H - 8} fontSize="9" fill="#64748b" fontFamily="Consolas, monospace">{minV.toFixed(0)}%</text>
                                <text x={(pL + W - pR) / 2} y={H - 8} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#475569" fontFamily="Consolas, monospace">年化波动率 (Risk %)</text>
                                <text x={W - pR} y={H - 8} textAnchor="end" fontSize="9" fill="#64748b" fontFamily="Consolas, monospace">{maxV.toFixed(0)}%</text>

                                {/* Individual stock scatter dots */}
                                {allocs.map((a) => {
                                  const ax = xOf(a.ann_vol_pct);
                                  const ay = yOf(a.expected_ann_return_pct);
                                  const lblLeft = ax > W - pR - 46;
                                  return (
                                    <g key={a.symbol}>
                                      <circle cx={ax.toFixed(1)} cy={ay.toFixed(1)} r="3.2" fill="#94a3b8" fillOpacity="0.72" stroke="#fff" strokeWidth="1" />
                                      <text
                                        x={(lblLeft ? ax - 5 : ax + 5).toFixed(1)}
                                        y={(ay + 3).toFixed(1)}
                                        textAnchor={lblLeft ? 'end' : 'start'}
                                        fontSize="8.8"
                                        fill="#64748b"
                                      >
                                        {a.name}
                                      </text>
                                    </g>
                                  );
                                })}

                                {/* Pareto Efficient Frontier Curve */}
                                {ef.length >= 2 && (
                                  <path d={efPath} fill="none" stroke="#1677ff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
                                )}
                                {ef.map((p, idx) => (
                                  <circle
                                    key={idx}
                                    cx={xOf(p.ann_vol_pct).toFixed(1)}
                                    cy={yOf(p.expected_ann_return_pct).toFixed(1)}
                                    r={frontierHoverIdx === idx ? 4.8 : 2.8}
                                    fill={frontierHoverIdx === idx ? '#1677ff' : '#ffffff'}
                                    stroke="#1677ff"
                                    strokeWidth="1.5"
                                    style={{ cursor: 'pointer' }}
                                    onMouseEnter={() => setFrontierHoverIdx(idx)}
                                  />
                                ))}

                                {/* Selected Optimal Portfolio Highlight Marker */}
                                {(() => {
                                  const ox = xOf(optData.ann_vol_pct);
                                  const oy = yOf(optData.expected_ann_return_pct);
                                  const lblLeft = ox > W - pR - 72;
                                  return (
                                    <g>
                                      <circle cx={ox.toFixed(1)} cy={oy.toFixed(1)} r="9" fill="#ff2436" fillOpacity="0.18" />
                                      <circle cx={ox.toFixed(1)} cy={oy.toFixed(1)} r="4.8" fill="#ff2436" stroke="#ffffff" strokeWidth="1.6" />
                                      <text
                                        x={(lblLeft ? ox - 9 : ox + 9).toFixed(1)}
                                        y={(oy - 4).toFixed(1)}
                                        textAnchor={lblLeft ? 'end' : 'start'}
                                        fontSize="9.8"
                                        fontWeight="800"
                                        fill="#cf1322"
                                      >
                                        ★ 当前最优 ({optData.sharpe_ratio.toFixed(2)})
                                      </text>
                                    </g>
                                  );
                                })()}
                              </svg>
                            </div>

                            {/* Right: Target Weight vs Risk Contribution Paired Bar Chart */}
                            <div style={{ border: '1px solid #e6eaf2', borderRadius: 8, padding: '8px 10px', background: 'linear-gradient(180deg, #fafcff 0%, #ffffff 100%)', display: 'flex', flexDirection: 'column' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5, marginBottom: 6, gap: 6 }}>
                                <b style={{ color: '#1f2329' }}>⚖️ 资金权重 vs 风险贡献对比</b>
                                <span className="mono" style={{ fontSize: 10, color: '#64748b' }}>
                                  <span style={{ color: '#ff391a', fontWeight: 700 }}>■ 权重</span>{' '}
                                  <span style={{ color: '#1677ff', fontWeight: 700 }}>■ 风险贡献</span>
                                  {optObj === 'RISK_PARITY' ? ` · 均险线 ${eqRiskPct.toFixed(1)}%` : ''}
                                </span>
                              </div>
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, flex: 1, justifyContent: 'center' }}>
                                {allocs.slice(0, 7).map((a) => {
                                  const wPct = Math.max(2, Math.min(100, (a.weight_pct / maxBarPct) * 100));
                                  const rPct = Math.max(2, Math.min(100, (a.risk_contribution_pct / maxBarPct) * 100));
                                  return (
                                    <div key={a.symbol} style={{ display: 'grid', gridTemplateColumns: '68px 1fr 78px', gap: 6, alignItems: 'center', fontSize: 11 }}>
                                      <span style={{ fontWeight: 700, color: '#1f2329', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                        {a.name}
                                      </span>
                                      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                                        <div style={{ height: 6, background: '#fff1f0', borderRadius: 3, overflow: 'hidden' }}>
                                          <div style={{ width: `${wPct.toFixed(1)}%`, height: '100%', background: 'linear-gradient(90deg, #ff391a, #ff7875)', borderRadius: 3 }} />
                                        </div>
                                        <div style={{ height: 6, background: '#e6f4ff', borderRadius: 3, overflow: 'hidden' }}>
                                          <div style={{ width: `${rPct.toFixed(1)}%`, height: '100%', background: 'linear-gradient(90deg, #1677ff, #69b1ff)', borderRadius: 3 }} />
                                        </div>
                                      </div>
                                      <div className="mono" style={{ fontSize: 10, textAlign: 'right', whiteSpace: 'nowrap' }}>
                                        <span className="up" style={{ fontWeight: 700 }}>{a.weight_pct.toFixed(1)}%</span>
                                        <span className="muted"> / </span>
                                        <span style={{ color: '#1677ff', fontWeight: 700 }}>{a.risk_contribution_pct.toFixed(1)}%</span>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>
                          </div>
                        );
                      })()}

                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                            <th style={{ padding: '6px 8px' }}>标的</th>
                            <th style={{ padding: '6px' }}>最优目标权重</th>
                            <th style={{ padding: '6px' }}>预期年化</th>
                            <th style={{ padding: '6px' }}>年化波动</th>
                            <th style={{ padding: '6px' }}>风险贡献占比</th>
                          </tr>
                        </thead>
                        <tbody>
                          {optData.allocations.map((a) => (
                            <tr
                              key={a.symbol}
                              style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                              onClick={() => {
                                onSelectSymbol(a.symbol);
                                onClose();
                              }}
                            >
                              <td style={{ padding: '6px 8px' }}><b>{a.name}</b> <span className="muted">{a.symbol.slice(2)}</span></td>
                              <td style={{ padding: '6px', fontWeight: 700 }} className="up">{Number(a.weight_pct ?? 0).toFixed(1)}%</td>
                              <td style={{ padding: '6px' }}>{Number(a.expected_ann_return_pct ?? 0).toFixed(1)}%</td>
                              <td style={{ padding: '6px' }}>{Number(a.ann_vol_pct ?? 0).toFixed(1)}%</td>
                              <td style={{ padding: '6px' }}>{Number(a.risk_contribution_pct ?? 0).toFixed(1)}%</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </>
                  )}
                </div>
              )}

              {quantSub === 'corrmat' && corrMat && (() => {
                const nameOf = (s?: string) => {
                  if (!s) return '--';
                  const found = (corrMat.symbol_stats || []).find((x) => x.symbol === s);
                  return found?.name || s.slice(2);
                };
                const shortName = (s: string) => {
                  const nm = nameOf(s).replace(/\s+/g, '');
                  return nm.length > 4 ? nm.slice(0, 4) : nm;
                };
                const mostA = corrMat.most_correlated_pair?.symbol_a;
                const mostB = corrMat.most_correlated_pair?.symbol_b;
                const leastA = corrMat.least_correlated_pair?.symbol_a;
                const leastB = corrMat.least_correlated_pair?.symbol_b;
                const corrCellBg = (v: number, diag: boolean) => {
                  if (diag) return '#eef1f6';
                  const clamped = Math.max(-1, Math.min(1, v));
                  if (clamped >= 0) {
                    const alpha = Math.min(0.62, Math.pow(clamped, 1.15) * 0.65);
                    return `rgba(229, 57, 53, ${alpha.toFixed(3)})`;
                  }
                  const alpha = Math.min(0.62, Math.pow(-clamped, 1.15) * 0.65);
                  return `rgba(0, 168, 112, ${alpha.toFixed(3)})`;
                };
                return (
                  <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 12 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 6 }}>
                      <b style={{ fontSize: 13.5 }}>🧩 多股历史日线相关性热力矩阵（近 {corrMat.aligned_days} 交易日对齐 · 点击任意配对一键协整诊断）</b>
                      <div className="mono" style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', fontSize: 11 }}>
                        <span>
                          最强共振: <b className="up">{mostA && mostB ? `${nameOf(mostA)}/${nameOf(mostB)}` : '--'}</b> ({corrMat.most_correlated_pair?.corr ?? '--'})
                        </span>
                        {mostA && mostB && (
                          <button
                            className="ctrl-btn danger"
                            style={{ height: 21, fontSize: 10.5, padding: '0 7px' }}
                            onClick={() => jumpToPairsAnalysis(mostA, mostB)}
                          >
                            🔗 协整配对 →
                          </button>
                        )}
                        <span style={{ marginLeft: 4 }}>
                          最佳对冲: <b className="down">{leastA && leastB ? `${nameOf(leastA)}/${nameOf(leastB)}` : '--'}</b> ({corrMat.least_correlated_pair?.corr ?? '--'})
                        </span>
                        {leastA && leastB && (
                          <button
                            className="ctrl-btn"
                            style={{ height: 21, fontSize: 10.5, padding: '0 7px' }}
                            onClick={() => jumpToPairsAnalysis(leastA, leastB)}
                          >
                            🔗 对冲诊断 →
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Dynamic Hover Pair Readout Strip + Color Legend */}
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 8, padding: '5px 10px', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 6, fontSize: 11.5 }}>
                      <span className="mono">
                        {hoveredCorrPair ? (
                          <>
                            🎯 悬停配对：<b>{nameOf(hoveredCorrPair.a)} ({hoveredCorrPair.a.slice(2)})</b> ×{' '}
                            <b>{nameOf(hoveredCorrPair.b)} ({hoveredCorrPair.b.slice(2)})</b> · 相关系数{' '}
                            <b className={hoveredCorrPair.corr >= 0 ? 'up' : 'down'}>
                              r = {hoveredCorrPair.corr >= 0 ? '+' : ''}{hoveredCorrPair.corr.toFixed(3)}
                            </b>{' '}
                            <span className="muted">（点击该格立即跳转协整配对 &amp; Z-Score 回归图）</span>
                          </>
                        ) : (
                          <span className="muted">将鼠标悬停在矩阵单元格上预览两股相关性，点击任意非对角线单元格即可一键进入双股协整配对诊断。</span>
                        )}
                      </span>
                      <div className="mono" style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, color: '#64748b' }}>
                        <span>-1.0 对冲</span>
                        <span style={{ display: 'inline-block', width: 76, height: 8, borderRadius: 4, background: 'linear-gradient(90deg, rgba(0,168,112,0.65) 0%, #ffffff 50%, rgba(229,57,53,0.65) 100%)', border: '1px solid #cbd5e1' }} />
                        <span>+1.0 共振</span>
                      </div>
                    </div>

                    <div style={{ overflowX: 'auto', marginBottom: 10 }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }} className="mono">
                        <thead>
                          <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea' }}>
                            <th style={{ padding: '6px 8px', textAlign: 'left', minWidth: 78 }}>标的</th>
                            {corrMat.symbols.map((s) => (
                              <th
                                key={s}
                                style={{
                                  padding: '6px 4px',
                                  textAlign: 'center',
                                  color: hoveredCorrPair?.b === s ? '#cf1322' : '#334155',
                                  background: hoveredCorrPair?.b === s ? '#fff5f5' : undefined,
                                }}
                                title={`${nameOf(s)} (${s})`}
                              >
                                {shortName(s)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {corrMat.symbols.map((sa) => (
                            <tr key={sa} style={{ borderBottom: '1px solid #f0f0f0' }}>
                              <td
                                style={{
                                  padding: '5px 8px',
                                  fontWeight: 700,
                                  whiteSpace: 'nowrap',
                                  color: hoveredCorrPair?.a === sa ? '#cf1322' : '#1e293b',
                                  background: hoveredCorrPair?.a === sa ? '#fff5f5' : undefined,
                                }}
                                title={`${nameOf(sa)} (${sa})`}
                              >
                                {shortName(sa)}
                              </td>
                              {corrMat.symbols.map((sb) => {
                                const diag = sa === sb;
                                const v = corrMat.correlation_matrix?.[sa]?.[sb] ?? 0;
                                const isHovered = hoveredCorrPair?.a === sa && hoveredCorrPair?.b === sb;
                                const highContrast = !diag && Math.abs(v) >= 0.58;
                                return (
                                  <td
                                    key={sb}
                                    onMouseEnter={() => {
                                      if (!diag) setHoveredCorrPair({ a: sa, b: sb, corr: v });
                                    }}
                                    onMouseLeave={() => setHoveredCorrPair(null)}
                                    onClick={() => {
                                      if (!diag) jumpToPairsAnalysis(sa, sb);
                                    }}
                                    title={diag ? `${nameOf(sa)} 自身相关性 1.00` : `点击诊断 ${nameOf(sa)} × ${nameOf(sb)} (r=${v.toFixed(3)}) 协整配对`}
                                    style={{
                                      padding: '6px 4px',
                                      textAlign: 'center',
                                      background: corrCellBg(v, diag),
                                      color: diag ? '#94a3b8' : highContrast ? '#ffffff' : '#1e293b',
                                      fontWeight: !diag && Math.abs(v) >= 0.35 ? 700 : 400,
                                      cursor: diag ? 'default' : 'pointer',
                                      outline: isHovered ? '2px solid #1677ff' : 'none',
                                      outlineOffset: '-2px',
                                      border: '1px solid #ffffff',
                                      transition: 'outline 0.08s ease',
                                    }}
                                  >
                                    {v.toFixed(2)}
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                      <thead>
                        <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666' }}>
                          <th style={{ padding: '5px 8px' }}>标的</th>
                          <th style={{ padding: '5px' }}>年化收益</th>
                          <th style={{ padding: '5px' }}>年化波动</th>
                          <th style={{ padding: '5px' }}>沪深300 Beta</th>
                          <th style={{ padding: '5px' }}>夏普比率</th>
                          <th style={{ padding: '5px' }}>平均同行相关</th>
                        </tr>
                      </thead>
                      <tbody>
                        {corrMat.symbol_stats.map((st) => (
                          <tr key={st.symbol} style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }} onClick={() => { onSelectSymbol(st.symbol); onClose(); }}>
                            <td style={{ padding: '5px 8px' }}><b>{st.name}</b> <span className="muted">{st.sector}</span></td>
                            <td className={st.ann_return_pct >= 0 ? 'up' : 'down'}>{st.ann_return_pct >= 0 ? '+' : ''}{st.ann_return_pct.toFixed(1)}%</td>
                            <td>{st.ann_vol_pct.toFixed(1)}%</td>
                            <td><b>{st.beta_csi300.toFixed(2)}</b></td>
                            <td>{st.sharpe_ratio.toFixed(2)}</td>
                            <td>{st.avg_peer_corr.toFixed(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                );
              })()}

              {quantSub === 'journal' && journalData && (() => {
                const curve = journalData.cumulative_pnl_curve || [];
                const bySym = journalData.by_symbol || [];
                const maxSymAbs = Math.max(1, ...bySym.map((s) => Math.abs(s.net_pnl_rmb || 0)));
                const filteredTrades = (journalData.trades || []).filter((t) => {
                  if (journalFilter === 'WIN') return t.net_pnl_rmb > 0.01;
                  if (journalFilter === 'LOSS') return t.net_pnl_rmb < -0.01;
                  return true;
                });
                const W = 540;
                const H = 175;
                const pL = 50;
                const pR = 14;
                const pT = 16;
                const pB = 24;
                const cW = W - pL - pR;
                const cH = H - pT - pB;
                const vals = [0, ...curve.map((p) => p.cum_net_pnl_rmb)];
                const minV = Math.min(...vals);
                const maxV = Math.max(...vals);
                const span = Math.max(100, (maxV - minV) * 1.12);
                const loV = minV - span * 0.05;
                const hiV = loV + span;
                const xOf = (i: number) => pL + (curve.length <= 1 ? cW / 2 : (i / (curve.length - 1)) * cW);
                const yOf = (v: number) => pT + ((hiV - v) / span) * cH;
                const y0 = yOf(0);
                const lineD = curve.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.cum_net_pnl_rmb).toFixed(1)}`).join(' ');
                const areaD =
                  curve.length >= 2
                    ? `${lineD} L${xOf(curve.length - 1).toFixed(1)},${y0.toFixed(1)} L${xOf(0).toFixed(1)},${y0.toFixed(1)} Z`
                    : '';
                const actIdx = journalHoverIdx !== null && journalHoverIdx < curve.length ? journalHoverIdx : curve.length > 0 ? curve.length - 1 : null;
                const actPt = actIdx !== null ? curve[actIdx] : null;
                const isUpNet = (journalData.total_net_pnl_rmb || 0) >= 0;

                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {/* 6-Card Institutional Trading Journal KPI Strip */}
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(6, minmax(0, 1fr))', gap: 7 }} className="mono">
                      <div style={{ background: isUpNet ? '#fff5f5' : '#f6fffa', border: `1px solid ${isUpNet ? '#ffd6d6' : '#b7ebcf'}`, borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#666' }}>累计净盈亏 (税费)</div>
                        <div className={isUpNet ? 'up' : 'down'} style={{ fontSize: 14, fontWeight: 800, marginTop: 2 }}>
                          {isUpNet ? '+' : ''}{fmtMoney(journalData.total_net_pnl_rmb)}
                        </div>
                        <div className="muted" style={{ fontSize: 9.5 }}>费 ¥{(journalData.total_fees_rmb || 0).toFixed(0)}</div>
                      </div>
                      <div style={{ background: '#f5f9ff', border: '1px solid #d6e4ff', borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#1d39c4' }}>胜率 / 闭环回合</div>
                        <div style={{ fontSize: 14, fontWeight: 800, color: '#1677ff', marginTop: 2 }}>
                          {Number(journalData.win_rate_pct ?? 0).toFixed(1)}%
                        </div>
                        <div className="muted" style={{ fontSize: 9.5 }}>{journalData.win_trades}胜 / {journalData.loss_trades}负 ({journalData.closed_trades})</div>
                      </div>
                      <div style={{ background: '#faf8ff', border: '1px solid #e0d4ff', borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#531dab' }}>盈亏比 / 利润因子</div>
                        <div style={{ fontSize: 14, fontWeight: 800, color: '#722ed1', marginTop: 2 }}>
                          {Number(journalData.payoff_ratio ?? 0).toFixed(2)} <span style={{ fontSize: 11, color: '#888' }}>/</span> {Number(journalData.profit_factor ?? 0).toFixed(2)}
                        </div>
                        <div className="muted" style={{ fontSize: 9.5 }}>Payoff / PF</div>
                      </div>
                      <div style={{ background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#ad6800' }}>单笔期望 / 最大回撤</div>
                        <div className={(journalData.expectancy_rmb || 0) >= 0 ? 'up' : 'down'} style={{ fontSize: 13.5, fontWeight: 800, marginTop: 2 }}>
                          {(journalData.expectancy_rmb || 0) >= 0 ? '+' : ''}{fmtMoney(journalData.expectancy_rmb)}
                        </div>
                        <div className="down" style={{ fontSize: 9.5 }}>回撤 -{fmtMoney(journalData.max_realized_drawdown_rmb || 0)}</div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #e5e7eb', borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#555' }}>均盈 / 均亏</div>
                        <div style={{ fontSize: 12, fontWeight: 800, marginTop: 3 }}>
                          <span className="up">+{fmtMoney(journalData.avg_win_rmb || 0)}</span>
                        </div>
                        <div className="down" style={{ fontSize: 10.5, fontWeight: 700 }}>{fmtMoney(journalData.avg_loss_rmb || 0)}</div>
                      </div>
                      <div style={{ background: '#fafbfc', border: '1px solid #e5e7eb', borderRadius: 8, padding: '7px 9px' }}>
                        <div style={{ fontSize: 10, color: '#555' }}>连胜 / 连亏极限</div>
                        <div style={{ fontSize: 14, fontWeight: 800, marginTop: 2 }}>
                          <span className="up">{journalData.max_consecutive_wins}连胜</span>{' '}
                          <span style={{ color: '#999', fontWeight: 400 }}>/</span>{' '}
                          <span className="down">{journalData.max_consecutive_losses}连亏</span>
                        </div>
                        <div className="muted" style={{ fontSize: 9.5 }}>均持 {Math.round(journalData.avg_holding_sec || 0)}s</div>
                      </div>
                    </div>

                    {/* Visual Row: Cumulative Realized PnL Equity Curve + Best/Worst & Symbol Attribution */}
                    {curve.length > 0 && (
                      <div style={{ display: 'grid', gridTemplateColumns: '1.25fr 1fr', gap: 10 }}>
                        <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: '8px 10px', background: '#fff' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5, marginBottom: 4 }}>
                            <b>📈 FIFO 累计已实现盈亏曲线 ({curve.length} 回合)</b>
                            {actPt && (
                              <span className="mono" style={{ fontSize: 10.5 }}>
                                #{actPt.trade_no} {actPt.name}{' '}
                                <b className={actPt.trade_pnl_rmb >= 0 ? 'up' : 'down'}>
                                  ({actPt.trade_pnl_rmb >= 0 ? '+' : ''}{fmtMoney(actPt.trade_pnl_rmb)})
                                </b>{' '}
                                → 累计 <b className={actPt.cum_net_pnl_rmb >= 0 ? 'up' : 'down'}>{fmtMoney(actPt.cum_net_pnl_rmb)}</b>
                              </span>
                            )}
                          </div>
                          <svg
                            viewBox={`0 0 ${W} ${H}`}
                            style={{ width: '100%', height: 175, display: 'block', background: '#fafcff', borderRadius: 6, border: '1px solid #eef2f8', cursor: 'crosshair' }}
                            onMouseLeave={() => setJournalHoverIdx(null)}
                            onMouseMove={(e) => {
                              if (curve.length <= 1) return;
                              const rect = e.currentTarget.getBoundingClientRect();
                              const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                              const frac = Math.max(0, Math.min(1, (relX - pL) / Math.max(1, cW)));
                              setJournalHoverIdx(Math.round(frac * (curve.length - 1)));
                            }}
                          >
                            <defs>
                              <linearGradient id="journalPnlGrad" x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor={isUpNet ? '#ff2436' : '#009c67'} stopOpacity="0.22" />
                                <stop offset="100%" stopColor={isUpNet ? '#ff2436' : '#009c67'} stopOpacity="0.02" />
                              </linearGradient>
                            </defs>
                            {[hiV, (hiV + loV) / 2, loV].map((tv, i) => (
                              <g key={i}>
                                <line x1={pL} y1={yOf(tv)} x2={W - pR} y2={yOf(tv)} stroke="#eaeff6" strokeWidth={0.8} />
                                <text x={pL - 5} y={yOf(tv) + 3.5} textAnchor="end" fontSize={9.5} fill="#888">
                                  {fmtMoney(tv)}
                                </text>
                              </g>
                            ))}
                            <line x1={pL} y1={y0} x2={W - pR} y2={y0} stroke="#94a3b8" strokeDasharray="4,3" strokeWidth={1} />
                            {areaD && <path d={areaD} fill="url(#journalPnlGrad)" />}
                            {curve.length >= 2 && <path d={lineD} fill="none" stroke={isUpNet ? '#ff2436' : '#009c67'} strokeWidth={2.1} />}
                            {actIdx !== null && actPt && (
                              <>
                                <line x1={xOf(actIdx)} y1={pT} x2={xOf(actIdx)} y2={pT + cH} stroke="#1677ff" strokeDasharray="3,2" strokeWidth={1} />
                                <circle cx={xOf(actIdx)} cy={yOf(actPt.cum_net_pnl_rmb)} r={3.6} fill={isUpNet ? '#ff2436' : '#009c67'} stroke="#fff" strokeWidth={1.3} />
                              </>
                            )}
                            <text x={pL} y={H - 6} fontSize={9.5} fill="#777">#{curve[0]?.trade_no} ({curve[0]?.exit_time.slice(0, 5)})</text>
                            <text x={W - pR} y={H - 6} textAnchor="end" fontSize={9.5} fill="#777">#{curve[curve.length - 1]?.trade_no} ({curve[curve.length - 1]?.exit_time.slice(0, 5)})</text>
                          </svg>
                        </div>

                        {/* Right: Best/Worst Highlight Cards + Per-Symbol Attribution */}
                        <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: '8px 10px', background: '#fff', display: 'flex', flexDirection: 'column', gap: 7 }}>
                          <b style={{ fontSize: 11.5 }}>🏆 极值战绩 &amp; 按标的盈亏归因 ({bySym.length} 股)</b>
                          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }} className="mono">
                            {journalData.best_trade && (
                              <div style={{ background: '#fff5f5', border: '1px solid #ffd6d6', borderRadius: 6, padding: '5px 7px', fontSize: 10.5 }}>
                                <div style={{ color: '#cf1322', fontWeight: 700 }}>🔥 最佳回合 #{journalData.best_trade.trade_no}</div>
                                <div style={{ fontWeight: 700, marginTop: 2 }}>{journalData.best_trade.name} ({journalData.best_trade.quantity}股)</div>
                                <div className="up" style={{ fontWeight: 800 }}>
                                  +{fmtMoney(journalData.best_trade.net_pnl_rmb)} (+{journalData.best_trade.net_return_pct.toFixed(1)}%)
                                </div>
                              </div>
                            )}
                            {journalData.worst_trade && (
                              <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', borderRadius: 6, padding: '5px 7px', fontSize: 10.5 }}>
                                <div style={{ color: '#007a50', fontWeight: 700 }}>❄️ 最大单亏 #{journalData.worst_trade.trade_no}</div>
                                <div style={{ fontWeight: 700, marginTop: 2 }}>{journalData.worst_trade.name} ({journalData.worst_trade.quantity}股)</div>
                                <div className="down" style={{ fontWeight: 800 }}>
                                  {fmtMoney(journalData.worst_trade.net_pnl_rmb)} ({journalData.worst_trade.net_return_pct.toFixed(1)}%)
                                </div>
                              </div>
                            )}
                          </div>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 112, overflowY: 'auto' }} className="mono">
                            {bySym.slice(0, 6).map((s) => {
                              const wPct = Math.max(6, Math.min(100, (Math.abs(s.net_pnl_rmb) / maxSymAbs) * 100));
                              const up = s.net_pnl_rmb >= 0;
                              return (
                                <div
                                  key={s.symbol}
                                  style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 10.5, cursor: 'pointer', padding: '2px 4px', borderRadius: 4, background: '#fafbfc' }}
                                  onClick={() => {
                                    onSelectSymbol(s.symbol);
                                    onClose();
                                  }}
                                  title="点击切至该股日K查看 B/S 买卖打点"
                                >
                                  <b style={{ minWidth: 56, color: '#1677ff' }}>{s.name}</b>
                                  <span className="muted" style={{ minWidth: 52 }}>{s.closed_trades}笔·{s.win_rate_pct.toFixed(0)}%</span>
                                  <div style={{ flex: 1, height: 6, background: '#eef0f4', borderRadius: 3, overflow: 'hidden' }}>
                                    <div style={{ width: `${wPct}%`, height: '100%', background: up ? '#ff391a' : '#009c67', borderRadius: 3 }} />
                                  </div>
                                  <b className={up ? 'up' : 'down'} style={{ minWidth: 66, textAlign: 'right' }}>
                                    {up ? '+' : ''}{fmtMoney(s.net_pnl_rmb)}
                                  </b>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      </div>
                    )}

                    {/* Filterable FIFO Closed Round-Trip Ledger Table */}
                    <div style={{ border: '1px solid #eaeaea', borderRadius: 8, overflow: 'hidden' }}>
                      <div style={{ padding: '7px 10px', background: '#fafbfc', borderBottom: '1px solid #eaeaea', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <b style={{ fontSize: 12.5 }}>📒 FIFO 闭环交易回合明细 ({filteredTrades.length}/{journalData.closed_trades} 笔)</b>
                        <div style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
                          {(
                            [
                              ['ALL', `全部 (${journalData.closed_trades})`],
                              ['WIN', `盈利 (${journalData.win_trades})`],
                              ['LOSS', `亏损 (${journalData.loss_trades})`],
                            ] as const
                          ).map(([k, lbl]) => (
                            <button
                              key={k}
                              type="button"
                              className={`q-pill ${journalFilter === k ? 'active' : ''}`}
                              style={{ fontSize: 10.5, height: 21, padding: '0 7px' }}
                              onClick={() => setJournalFilter(k)}
                            >
                              {lbl}
                            </button>
                          ))}
                          <a
                            href="/api/v1/account/export/journal.csv"
                            download="trading_journal_fifo.csv"
                            className="ctrl-btn"
                            style={{ height: 22, padding: '0 8px', fontSize: 10.5, textDecoration: 'none' }}
                          >
                            📥 导出 CSV
                          </a>
                        </div>
                      </div>
                      {filteredTrades.length === 0 ? (
                        <div className="muted" style={{ padding: 14, textAlign: 'center', fontSize: 12 }}>
                          暂无匹配的已平仓回合记录。
                        </div>
                      ) : (
                        <div style={{ maxHeight: 270, overflowY: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }} className="mono">
                            <thead>
                              <tr style={{ background: '#f7f8fa', borderBottom: '1px solid #eaeaea', textAlign: 'left', color: '#666', position: 'sticky', top: 0 }}>
                                <th style={{ padding: '6px 8px' }}>#</th>
                                <th style={{ padding: '6px 6px' }}>标的</th>
                                <th style={{ padding: '6px 6px' }}>开仓 → 平仓时间</th>
                                <th style={{ padding: '6px 6px' }}>买/卖价</th>
                                <th style={{ padding: '6px 6px' }}>股数</th>
                                <th style={{ padding: '6px 6px' }}>税费</th>
                                <th style={{ padding: '6px 6px', textAlign: 'right' }}>净盈亏</th>
                                <th style={{ padding: '6px 8px', textAlign: 'right' }}>收益率</th>
                              </tr>
                            </thead>
                            <tbody>
                              {filteredTrades.slice(0, 60).map((t) => (
                                <tr
                                  key={t.trade_no}
                                  style={{ borderBottom: '1px solid #f2f2f2', cursor: 'pointer' }}
                                  onClick={() => {
                                    onSelectSymbol(t.symbol);
                                    onClose();
                                  }}
                                >
                                  <td style={{ padding: '5px 8px' }}>{t.trade_no}</td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}><b style={{ color: '#1677ff' }}>{t.name}</b></td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }} className="muted">{t.entry_time} → {t.exit_time}</td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>¥{fmtNum(t.entry_price)} → ¥{fmtNum(t.exit_price)}</td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }}>{t.quantity}</td>
                                  <td style={{ padding: '5px 6px', whiteSpace: 'nowrap' }} className="muted">¥{t.total_fees_rmb.toFixed(1)}</td>
                                  <td style={{ padding: '5px 6px', textAlign: 'right', fontWeight: 700, whiteSpace: 'nowrap' }} className={t.net_pnl_rmb >= 0 ? 'up' : 'down'}>
                                    {t.net_pnl_rmb >= 0 ? '+' : ''}{fmtMoney(t.net_pnl_rmb)}
                                  </td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right', whiteSpace: 'nowrap' }} className={t.net_return_pct >= 0 ? 'up' : 'down'}>
                                    {t.net_return_pct >= 0 ? '+' : ''}{Number(t.net_return_pct ?? 0).toFixed(2)}%
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })()}
            </>
          )}

          {/* ==================== TAB 5: REPLAY RECORDER & CORPORATE ACTIONS ==================== */}
          {tab === 'replay' && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
              {/* Replay Recorder */}
              <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  <b style={{ fontSize: 14 }}>🎥 盘口录制与逐帧回放引擎</b>
                  <span className="tag-mini" style={{ background: (recStatus?.active || recStatus?.recording) ? '#fff1f0' : '#f5f5f5', color: (recStatus?.active || recStatus?.recording) ? '#ff2436' : '#666', fontWeight: 700 }}>
                    {(recStatus?.active || recStatus?.recording) ? `录制中 (${recStatus?.frame_count || 0}帧 · ${recStatus?.source_mode || recStatus?.mode || 'SIM'})` : '未录制'}
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, marginBottom: 12, flexWrap: 'wrap' }}>
                  {!(recStatus?.active || recStatus?.recording) ? (
                    <>
                      <button
                        className="ctrl-btn danger"
                        style={{ height: 30, fontWeight: 700 }}
                        onClick={async () => {
                          const res = await api.startReplayRecord(activeSymbol, `${activeStockName}仿真盘口录制`);
                          setRecStatus(res);
                          onNotify(`已开始录制 ${activeStockName} 仿真逐帧订单簿快照`, 'ok');
                        }}
                      >
                        录制仿真盘 ({activeStockName})
                      </button>
                      <button
                        className="ctrl-btn"
                        style={{ height: 30, fontWeight: 700 }}
                        onClick={async () => {
                          const res = await api.startLiveRecord(activeSymbol, `${activeStockName}实盘五档直录`);
                          setRecStatus(res);
                          onNotify(`已开启 ${activeStockName} 真实A股实盘五档直录`, 'ok');
                        }}
                      >
                        🔴 直录实盘五档
                      </button>
                    </>
                  ) : (
                    <button
                      className="ctrl-btn success"
                      style={{ height: 30, fontWeight: 700 }}
                      onClick={async () => {
                        if ((recStatus?.source_mode || recStatus?.mode) === 'LIVE') {
                          await api.stopLiveRecord();
                          const freshSt = await api.getReplayStatus();
                          setRecStatus(freshSt);
                        } else {
                          const res = await api.stopReplayRecord();
                          setRecStatus(res);
                        }
                        const ls = await api.listReplaySessions();
                        setRecSessions(ls.sessions || []);
                        onNotify('录制已停止并落盘归档，可随时步进回放', 'ok');
                      }}
                    >
                      停止并保存录制 ({recStatus?.source_mode || recStatus?.mode || 'SIM'})
                    </button>
                  )}
                </div>

                <b style={{ fontSize: 12.5, display: 'block', marginBottom: 6 }}>
                  已保存录制场次 ({recSessions.length})
                </b>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 260, overflowY: 'auto' }}>
                  {recSessions.length === 0 ? (
                    <div className="muted" style={{ fontSize: 12 }}>暂无已录制盘口，点击上方按钮即可开始录制。</div>
                  ) : (
                    recSessions.map((s) => (
                      <div
                        key={s.session_id}
                        style={{
                          padding: '7px 9px',
                          borderRadius: 6,
                          background: '#fafafa',
                          border: '1px solid #eeeeee',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          fontSize: 12,
                        }}
                      >
                        <div className="mono">
                          <b>{s.name || s.symbol || s.symbols?.join(', ') || '多标的'}</b> ({s.frame_count} 帧 · {s.source_mode || s.mode || 'SIM'})
                          <div className="muted" style={{ fontSize: 11 }}>{s.session_id}</div>
                        </div>
                        <button
                          className={`ctrl-btn ${replaySid === s.session_id ? 'danger' : ''}`}
                          style={{ height: 24, fontSize: 11, fontWeight: 700 }}
                          onClick={async () => {
                            setReplayPlaying(false);
                            await seekReplayFrame(s.session_id, 0, s.frame_count);
                            onNotify(`已装载回放场次 ${s.session_id}（共 ${s.frame_count} 帧），可拖动进度条或自动逐帧播放`, 'ok');
                          }}
                        >
                          {replaySid === s.session_id ? '播放中' : '▶ 装载回放'}
                        </button>
                      </div>
                    ))
                  )}
                </div>

                {/* Interactive L2 Orderbook & Tape Replay Theater (逐帧拖动条 + 五档盘口重构 + 逐笔回放) */}
                {replaySid && replayFrame && (
                  <div
                    style={{
                      marginTop: 10,
                      padding: 10,
                      borderRadius: 7,
                      background: '#f8faff',
                      border: '1px solid #d6e4ff',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
                      <div className="mono" style={{ fontSize: 12, fontWeight: 700, color: '#1d39c4' }}>
                        🎞️ L2 逐帧回放剧场 · {replayFrame.name || replayFrame.symbol} ({replayFrame.sim_time_str || '--'}) · 现价{' '}
                        <span style={{ color: '#cf1322' }}>¥{Number(replayFrame.last_price || 0).toFixed(2)}</span>
                      </div>
                      <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                        {[
                          { label: '0.5x', ms: 1000 },
                          { label: '1x', ms: 500 },
                          { label: '2x', ms: 250 },
                        ].map((sp) => (
                          <button
                            key={sp.label}
                            className={`ctrl-btn mono ${replaySpeedMs === sp.ms ? 'danger' : ''}`}
                            style={{ height: 21, padding: '0 6px', fontSize: 10.5 }}
                            onClick={() => setReplaySpeedMs(sp.ms)}
                          >
                            {sp.label}
                          </button>
                        ))}
                        <button
                          className="ctrl-btn"
                          style={{ height: 21, padding: '0 6px', fontSize: 10.5 }}
                          onClick={() => {
                            setReplayPlaying(false);
                            setReplaySid(null);
                            setReplayFrame(null);
                          }}
                        >
                          关闭
                        </button>
                      </div>
                    </div>

                    {/* Transport Controls & Interactive Frame Scrubber */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
                      <button
                        className="ctrl-btn"
                        style={{ height: 24, padding: '0 7px', fontSize: 11 }}
                        onClick={() => {
                          setReplayPlaying(false);
                          seekReplayFrame(replaySid, 0, replayTotal);
                        }}
                        title="回到首帧"
                      >
                        ⏮
                      </button>
                      <button
                        className="ctrl-btn"
                        style={{ height: 24, padding: '0 7px', fontSize: 11 }}
                        disabled={replayIdx <= 0}
                        onClick={() => {
                          setReplayPlaying(false);
                          seekReplayFrame(replaySid, replayIdx - 1, replayTotal);
                        }}
                      >
                        ◀ 上帧
                      </button>
                      <button
                        className={`ctrl-btn ${replayPlaying ? 'danger' : ''}`}
                        style={{ height: 24, padding: '0 10px', fontSize: 11, fontWeight: 700 }}
                        onClick={() => {
                          if (!replayPlaying && replayIdx >= replayTotal - 1) {
                            seekReplayFrame(replaySid, 0, replayTotal).then(() => setReplayPlaying(true));
                          } else {
                            setReplayPlaying((p) => !p);
                          }
                        }}
                      >
                        {replayPlaying ? '⏸ 暂停' : '▶ 自动回放'}
                      </button>
                      <button
                        className="ctrl-btn"
                        style={{ height: 24, padding: '0 7px', fontSize: 11 }}
                        disabled={replayIdx >= replayTotal - 1}
                        onClick={() => {
                          setReplayPlaying(false);
                          seekReplayFrame(replaySid, replayIdx + 1, replayTotal);
                        }}
                      >
                        下帧 ▶
                      </button>
                      <input
                        type="range"
                        min={0}
                        max={Math.max(0, replayTotal - 1)}
                        value={replayIdx}
                        onChange={(e) => {
                          setReplayPlaying(false);
                          seekReplayFrame(replaySid, Number(e.target.value), replayTotal);
                        }}
                        style={{ flex: 1, accentColor: '#ff2436', cursor: 'pointer' }}
                      />
                      <span className="mono" style={{ fontSize: 11, fontWeight: 700, color: '#333', minWidth: 56, textAlign: 'right' }}>
                        {replayIdx + 1}/{Math.max(1, replayTotal)}
                      </span>
                    </div>

                    {/* Side-by-Side Reconstructed 5-Level Orderbook + Frame Tick Tape */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                      <div style={{ background: '#ffffff', border: '1px solid #e6ebf5', borderRadius: 5, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10.5, fontWeight: 700, color: '#333', marginBottom: 4 }}>📊 当帧五档盘口快照</div>
                        {(() => {
                          const asks: [number, number][] = (replayFrame.asks || []).slice(0, 5);
                          const bids: [number, number][] = (replayFrame.bids || []).slice(0, 5);
                          const maxV = Math.max(1, ...asks.map((x) => x[1]), ...bids.map((x) => x[1]));
                          return (
                            <div className="mono" style={{ fontSize: 10.5, display: 'flex', flexDirection: 'column', gap: 1.5 }}>
                              {[...asks].reverse().map((lv, i) => {
                                const rank = asks.length - i;
                                const pct = Math.min(100, (lv[1] / maxV) * 100);
                                return (
                                  <div key={`ra-${rank}`} style={{ position: 'relative', display: 'flex', justifyContent: 'space-between', padding: '1px 4px' }}>
                                    <div style={{ position: 'absolute', right: 0, top: 0, bottom: 0, width: `${pct}%`, background: 'rgba(0,156,103,0.10)', borderRadius: 2 }} />
                                    <span style={{ color: '#888', zIndex: 1 }}>卖{rank}</span>
                                    <span className="down" style={{ fontWeight: 700, zIndex: 1 }}>{Number(lv[0]).toFixed(2)}</span>
                                    <span style={{ color: '#333', zIndex: 1 }}>{Math.round(lv[1] / 100)}手</span>
                                  </div>
                                );
                              })}
                              <div style={{ borderTop: '1px dashed #e5e7eb', margin: '2px 0' }} />
                              {bids.map((lv, i) => {
                                const pct = Math.min(100, (lv[1] / maxV) * 100);
                                return (
                                  <div key={`rb-${i + 1}`} style={{ position: 'relative', display: 'flex', justifyContent: 'space-between', padding: '1px 4px' }}>
                                    <div style={{ position: 'absolute', right: 0, top: 0, bottom: 0, width: `${pct}%`, background: 'rgba(255,36,54,0.10)', borderRadius: 2 }} />
                                    <span style={{ color: '#888', zIndex: 1 }}>买{i + 1}</span>
                                    <span className="up" style={{ fontWeight: 700, zIndex: 1 }}>{Number(lv[0]).toFixed(2)}</span>
                                    <span style={{ color: '#333', zIndex: 1 }}>{Math.round(lv[1] / 100)}手</span>
                                  </div>
                                );
                              })}
                            </div>
                          );
                        })()}
                      </div>
                      <div style={{ background: '#ffffff', border: '1px solid #e6ebf5', borderRadius: 5, padding: '6px 8px' }}>
                        <div style={{ fontSize: 10.5, fontWeight: 700, color: '#333', marginBottom: 4 }}>⚡ 当帧逐笔成交 ({(replayFrame.new_ticks || []).length} 笔)</div>
                        <div className="mono" style={{ fontSize: 10.5, display: 'flex', flexDirection: 'column', gap: 2, maxHeight: 168, overflowY: 'auto' }}>
                          {(!replayFrame.new_ticks || replayFrame.new_ticks.length === 0) ? (
                            <div className="muted" style={{ padding: '12px 0', textAlign: 'center' }}>本帧无新逐笔成交（盘口挂撤变化）</div>
                          ) : (
                            (replayFrame.new_ticks as any[]).slice(-8).reverse().map((tk, idx) => (
                              <div key={idx} style={{ display: 'flex', justifyContent: 'space-between', padding: '1.5px 3px', borderRadius: 2, background: tk.is_big ? '#fff7e6' : 'transparent' }}>
                                <span style={{ color: '#888' }}>{tk.time_str}</span>
                                <span className={tk.side === 'B' ? 'up' : tk.side === 'S' ? 'down' : ''} style={{ fontWeight: 700 }}>
                                  {Number(tk.price).toFixed(2)}
                                </span>
                                <span className={tk.side === 'B' ? 'up' : 'down'}>
                                  {Math.max(1, Math.round((tk.quantity || 0) / 100))}手 {tk.side}
                                </span>
                              </div>
                            ))
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Corporate Actions */}
              <div style={{ border: '1px solid #eaeaea', borderRadius: 8, padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
                  <b style={{ fontSize: 14 }}>
                    💰 A 股除权除息与股息红利税演练 ({activeStockName})
                  </b>
                  <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                    {(
                      [
                        ['稳健高息 10派10', '10', '0'],
                        ['送转扩股 10转5派2', '2', '5'],
                        ['高送转 10转10派5', '5', '10'],
                      ] as const
                    ).map(([lbl, c, b]) => (
                      <button
                        key={lbl}
                        type="button"
                        className={`q-pill ${corpCash === c && corpBonus === b ? 'active' : ''}`}
                        style={{ fontSize: 10.5, height: 21, padding: '0 6px' }}
                        onClick={() => {
                          setCorpCash(c);
                          setCorpBonus(b);
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="muted" style={{ fontSize: 11.5, marginBottom: 10, lineHeight: 1.45 }}>
                  严格执行沪深交易所公式 <code>(现价 - 每股派现) ÷ (1 + 每股送转)</code>，自动前复权历史 K 线并按持股期限扣除 20% / 10% / 0% 股息红利税。
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 9 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                    <div>
                      <label style={{ fontSize: 11.5, color: '#666' }}>每 10 股派现 (元/税前)</label>
                      <input
                        className="ticket-input mono"
                        style={{ height: 30, marginTop: 4 }}
                        type="number"
                        step="0.5"
                        value={corpCash}
                        onChange={(e) => setCorpCash(e.target.value)}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: 11.5, color: '#666' }}>每 10 股送转 (股)</label>
                      <input
                        className="ticket-input mono"
                        style={{ height: 30, marginTop: 4 }}
                        type="number"
                        step="1"
                        value={corpBonus}
                        onChange={(e) => setCorpBonus(e.target.value)}
                      />
                    </div>
                  </div>
                  <div>
                    <label style={{ fontSize: 11.5, color: '#666' }}>持股期限（决定红利税率）</label>
                    <select
                      className="ctrl-select"
                      style={{ width: '100%', height: 30, marginTop: 4 }}
                      value={corpPeriod}
                      onChange={(e) => setCorpPeriod(e.target.value as any)}
                    >
                      <option value="UNDER_1M">1 个月以内（扣 20% 红利税）</option>
                      <option value="1M_TO_1Y">1 个月至 1 年（扣 10% 红利税）</option>
                      <option value="OVER_1Y">超过 1 年（免征红利税）</option>
                    </select>
                  </div>

                  {/* Live A-Share Ex-Rights & Dividend Tax Pre-Calculation Card */}
                  {corpPreview && (
                    <div
                      className="mono"
                      style={{
                        background: corpPreview.has_position ? '#f6fffa' : '#f8faff',
                        border: `1px solid ${corpPreview.has_position ? '#b7ebcf' : '#d6e4ff'}`,
                        borderRadius: 7,
                        padding: '8px 10px',
                        fontSize: 11,
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <b style={{ color: corpPreview.has_position ? '#007a50' : '#1d39c4', fontSize: 11.5 }}>
                          📊 除权除息实时预演 ({corpPreview.has_position ? '真实持仓' : '假设1000股'})
                        </b>
                        <span style={{ color: '#cf1322', fontWeight: 700 }}>
                          股息率 {corpPreview.dividend_yield_pct.toFixed(2)}% · 税率 {corpPreview.tax_rate_pct.toFixed(0)}%
                        </span>
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                        <div style={{ background: '#fff', border: '1px solid #edf0f5', borderRadius: 5, padding: '5px 7px' }}>
                          <div className="muted" style={{ fontSize: 10 }}>除权除息参考价 (缺口)</div>
                          <div style={{ fontWeight: 800, marginTop: 1 }}>
                            ¥{corpPreview.pre_ex_price.toFixed(2)} → <span style={{ color: '#1677ff' }}>¥{corpPreview.ex_ref_price.toFixed(2)}</span>{' '}
                            <span className="down" style={{ fontSize: 10.5 }}>({corpPreview.ex_gap_pct.toFixed(2)}%)</span>
                          </div>
                          <div className="muted" style={{ fontSize: 9.5, marginTop: 1 }}>
                            新涨跌停 ¥{corpPreview.new_limit_down.toFixed(2)} ~ ¥{corpPreview.new_limit_up.toFixed(2)}
                          </div>
                        </div>
                        <div style={{ background: '#fff', border: '1px solid #edf0f5', borderRadius: 5, padding: '5px 7px' }}>
                          <div className="muted" style={{ fontSize: 10 }}>股数变化 / 摊薄成本</div>
                          <div style={{ fontWeight: 800, marginTop: 1 }}>
                            {corpPreview.preview_shares} → <span className="up">{corpPreview.held_shares_after}股</span>
                            {corpPreview.bonus_shares_added > 0 && <span className="up" style={{ fontSize: 10 }}> (+{corpPreview.bonus_shares_added})</span>}
                          </div>
                          <div className="muted" style={{ fontSize: 9.5, marginTop: 1 }}>
                            成本 ¥{corpPreview.avg_cost_before.toFixed(2)} → <b>¥{corpPreview.avg_cost_after.toFixed(2)}</b>
                          </div>
                        </div>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6, color: '#333', fontSize: 10.5 }}>
                        <span>税前派息 <b>¥{corpPreview.gross_dividend_rmb.toFixed(2)}</b></span>
                        <span>扣红利税 <b className="down">-¥{corpPreview.dividend_tax_rmb.toFixed(2)}</b></span>
                        <span>税后实得 <b className="up">+¥{corpPreview.net_dividend_rmb.toFixed(2)}</b></span>
                      </div>
                      {!corpPreview.has_position && (
                        <div style={{ fontSize: 10, color: '#d46b08' }}>
                          提示：{corpPreview.note}
                        </div>
                      )}
                    </div>
                  )}

                  <button
                    className="ctrl-btn danger"
                    style={{ height: 34, justifyContent: 'center', fontWeight: 700 }}
                    onClick={handleApplyCorpAction}
                  >
                    <Sparkles size={13} />
                    对当前持仓 {activeStockName} 执行除权除息
                  </button>
                </div>
              </div>

              {/* Engine Telemetry + Webhook Event Push Console */}
              <div style={{ gridColumn: '1 / -1', border: '1px solid #eaeaea', borderRadius: 8, padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
                  <b style={{ fontSize: 13.5 }}>📡 撮合引擎遥测监控 & Webhook 异步事件推送台</b>
                  {sysMetrics && (
                    <span className="mono muted" style={{ fontSize: 11.5 }}>
                      运行 {Math.floor(sysMetrics.uptime_sec)}s · 撮合步数 <b>{sysMetrics.sim_ticks_processed}</b> · 委托/成交 <b>{sysMetrics.orders_total}/{sysMetrics.fills_total}</b> · STP拦截 <b>{sysMetrics.stp_events_count}</b> · WS连接 <b>{sysMetrics.ws_subscribers}</b> · 投递成功/失败 <b>{sysMetrics.webhook_deliveries_ok}/{sysMetrics.webhook_deliveries_failed}</b>
                    </span>
                  )}
                </div>
                {secStatus && (
                  <div className="mono" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', padding: '6px 10px', background: '#f8fafc', border: '1px solid #e6edf5', borderRadius: 6, marginBottom: 8, fontSize: 11.5 }}>
                    <span>🔒 API Key 鉴权：<b style={{ color: secStatus.auth_enabled ? '#009c67' : '#666' }}>{secStatus.auth_enabled ? `已启用 (${secStatus.configured_keys_count}把)` : '本地开放模式'}</b></span>
                    <span>⚡ 接口限流：<b style={{ color: secStatus.rate_limit_enabled ? '#1677ff' : '#666' }}>{secStatus.rate_limit_enabled ? `${secStatus.rate_limit_rps} rps (突发 ${secStatus.rate_limit_burst})` : '未限流'}</b></span>
                    <span className="muted">累计鉴权拦截 <b>{secStatus.blocked_auth_count}</b> · 限流拦截 <b>{secStatus.blocked_rate_count}</b></span>
                  </div>
                )}
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', marginBottom: 8 }}>
                  <input
                    className="ticket-input mono"
                    style={{ flex: '1 1 240px', height: 28, fontSize: 12 }}
                    placeholder="https://your-bot.example.com/webhook (支持 HMAC-SHA256 签名)"
                    value={newWhUrl}
                    onChange={(e) => setNewWhUrl(e.target.value)}
                  />
                  <input
                    className="ticket-input"
                    style={{ width: 140, height: 28, fontSize: 12 }}
                    placeholder="备注（如飞书/量化机器人）"
                    value={newWhNote}
                    onChange={(e) => setNewWhNote(e.target.value)}
                  />
                  <button
                    className="ctrl-btn danger"
                    style={{ height: 28, fontSize: 11.5, fontWeight: 700 }}
                    onClick={async () => {
                      if (!newWhUrl.trim().startsWith('http')) {
                        onNotify('请输入以 http:// 或 https:// 开头的回调地址', 'err');
                        return;
                      }
                      try {
                        await api.registerWebhook({ url: newWhUrl.trim(), events: ['*'], note: newWhNote.trim() });
                        const wh = await api.listWebhooks();
                        setWebhooks(wh.webhooks || []);
                        setNewWhUrl('');
                        setNewWhNote('');
                        onNotify('Webhook 异步事件订阅注册成功', 'ok');
                      } catch (e: any) {
                        onNotify(`注册失败：${e?.message || e}`, 'err');
                      }
                    }}
                  >
                    注册 Webhook
                  </button>
                </div>
                {webhooks.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 5, marginBottom: 6 }}>
                    {webhooks.map((w) => (
                      <div key={w.webhook_id} className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '5px 8px', background: '#fafafa', border: '1px solid #eee', borderRadius: 5, fontSize: 11.5 }}>
                        <span>
                          <b>{w.url}</b> <span className="muted">({w.events.join(', ')})</span> · 成功 {w.deliveries_ok} / 失败 {w.deliveries_failed} {w.note ? `· ${w.note}` : ''}
                        </span>
                        <button
                          className="ctrl-btn"
                          style={{ height: 22, fontSize: 10.5 }}
                          onClick={async () => {
                            await api.deleteWebhook(w.webhook_id);
                            const wh = await api.listWebhooks();
                            setWebhooks(wh.webhooks || []);
                            onNotify('已删除 Webhook', 'ok');
                          }}
                        >
                          删除
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                {whDeliveries.length > 0 && (
                  <div className="mono muted" style={{ fontSize: 11 }}>
                    最近投递：{whDeliveries.slice(0, 3).map((d) => `${PRO_AUDIT_EVENT_CN[d.event_type] || d.event_type}[HTTP ${d.status_code}, ${d.latency_ms.toFixed(0)}ms]`).join(' · ')}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
