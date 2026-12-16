import React, { useEffect, useRef, useState } from 'react';
import { Bot, Check, Copy, Download, ExternalLink, LineChart, Play, RotateCcw, Square, Swords, XCircle, Zap } from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  AccountSnapshot,
  AlgoTaskRecord,
  ArenaHistoryResponse,
  ArenaStatusResponse,
  CashFlowItem,
  ExecutionQualityResponse,
  ExecutionSimResponse,
  FillRecord,
  ModelLogItem,
  OrderRecord,
  PortfolioAttributionResponse,
  Side,
  TradingJournalResponse,
} from '../types';

export type DockTab = 'positions' | 'orders' | 'fills' | 'cashflows' | 'algo' | 'analytics' | 'model';

interface Props {
  activeSymbol: string;
  activePrice?: number;
  activeTab?: DockTab;
  onTabChange?: (tab: DockTab) => void;
  account: AccountSnapshot | null;
  orders: OrderRecord[];
  fills: FillRecord[];
  cashFlows: CashFlowItem[];
  algoTasks?: AlgoTaskRecord[];
  arena?: ArenaStatusResponse | null;
  modelLogs: ModelLogItem[];
  demoBotEnabled: boolean;
  onSelectSymbol: (sym: string) => void;
  onInspectKline?: (sym: string) => void;
  onInspectFill?: (fill: FillRecord, order?: OrderRecord) => void;
  focusedFillId?: string | null;
  onQuickSell: (sym: string, availQty: number, price: number, side: Side) => void;
  onCancelOrder: (orderId: string) => void;
  onCancelAll: () => void;
  onCancelAlgoTask?: (taskId: string) => void;
  onToggleArenaBot?: (botId: string, enabled: boolean) => void;
  onResetArena?: () => void;
  onStepArena?: () => void;
  onConfigureArenaBot?: (
    botId: string,
    patch: { aggressiveness?: number; max_position_pct?: number; focus_symbol?: string },
  ) => void;
  onNotify?: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onToggleDemoBot: (enabled: boolean) => void;
  onRefreshCashFlows: () => void;
}

const STATUS_MAP: Record<string, { label: string; cls: string }> = {
  NEW: { label: '已报', cls: 'st-open' },
  OPEN: { label: '排队中', cls: 'st-open' },
  PARTIALLY_FILLED: { label: '部成排队', cls: 'st-partial' },
  FILLED: { label: '已成', cls: 'st-filled' },
  CANCELLED: { label: '已撤', cls: 'st-cancelled' },
  REJECTED: { label: '废单', cls: 'st-rejected' },
};

export const BottomBlotter: React.FC<Props> = ({
  activeSymbol,
  activePrice = 0,
  activeTab,
  onTabChange,
  account,
  orders,
  fills,
  cashFlows,
  algoTasks = [],
  arena = null,
  modelLogs,
  demoBotEnabled,
  onSelectSymbol,
  onInspectKline,
  onInspectFill,
  focusedFillId = null,
  onQuickSell,
  onCancelOrder,
  onCancelAll,
  onCancelAlgoTask,
  onToggleArenaBot,
  onResetArena,
  onStepArena,
  onConfigureArenaBot,
  onNotify,
  onToggleDemoBot,
  onRefreshCashFlows,
}) => {
  const [internalTab, setInternalTab] = useState<DockTab>('positions');
  const [modelSubTab, setModelSubTab] = useState<'arena' | 'curve' | 'logs' | 'code'>('arena');
  const [curveHoverIdx, setCurveHoverIdx] = useState<number | null>(null);
  const [analyticsSubTab, setAnalyticsSubTab] = useState<'overview' | 'journal' | 'tca' | 'attribution'>('overview');
  const [arenaHistory, setArenaHistory] = useState<ArenaHistoryResponse | null>(null);
  const [journalData, setJournalData] = useState<TradingJournalResponse | null>(null);
  const [execQuality, setExecQuality] = useState<ExecutionQualityResponse | null>(null);
  const [portAttr, setPortAttr] = useState<PortfolioAttributionResponse | null>(null);
  const [editingOrderId, setEditingOrderId] = useState<string | null>(null);
  const [editPriceStr, setEditPriceStr] = useState('');
  const [editQtyStr, setEditQtyStr] = useState('');
  const [replacingOrder, setReplacingOrder] = useState(false);
  const [confirmFlattenAll, setConfirmFlattenAll] = useState(false);
  const [flatteningAll, setFlatteningAll] = useState(false);
  const [algoKind, setAlgoKind] = useState<
    'CONDITIONAL' | 'OCO' | 'TWAP' | 'POV' | 'TRAILING_STOP' | 'VWAP' | 'GRID' | 'SNIPER' | 'BOARD_SNIPER' | 'SIM_SCHEDULE'
  >('CONDITIONAL');
  const [simHorizonStr, setSimHorizonStr] = useState('30');
  const [simUrgency, setSimUrgency] = useState<'PASSIVE' | 'BALANCED' | 'URGENT'>('BALANCED');
  const [simResult, setSimResult] = useState<ExecutionSimResponse | null>(null);
  const [simRunning, setSimRunning] = useState(false);
  const [algoSide, setAlgoSide] = useState<Side>('BUY');
  const [trigOp, setTrigOp] = useState<'GTE' | 'LTE'>('GTE');
  const [trigPriceStr, setTrigPriceStr] = useState('');
  const [ocoTpStr, setOcoTpStr] = useState('');
  const [ocoSlStr, setOcoSlStr] = useState('');
  const [algoQtyStr, setAlgoQtyStr] = useState('1000');
  const [twapSlicesStr, setTwapSlicesStr] = useState('5');
  const [twapIntStr, setTwapIntStr] = useState('3');
  const [povRateStr, setPovRateStr] = useState('15');
  const [povMaxLotsStr, setPovMaxLotsStr] = useState('30');
  const [trailPctStr, setTrailPctStr] = useState('2.0');
  const [vwapProfile, setVwapProfile] = useState<'ASHARE_U' | 'FRONT_LOADED' | 'BACK_LOADED'>('ASHARE_U');
  const [gridLowStr, setGridLowStr] = useState('');
  const [gridHighStr, setGridHighStr] = useState('');
  const [gridLevelsStr, setGridLevelsStr] = useState('6');
  const [sniperPriceStr, setSniperPriceStr] = useState('');
  const [boardMode, setBoardMode] = useState<'SWEEP_BOARD' | 'RESEAL_SNIPER'>('SWEEP_BOARD');
  const [boardMaxAskStr, setBoardMaxAskStr] = useState('800');
  const [submittingAlgo, setSubmittingAlgo] = useState(false);
  const [eqHoverIdx, setEqHoverIdx] = useState<number | null>(null);

  const tab = activeTab ?? internalTab;
  const isStarActive = activeSymbol.startsWith('sh688') || activeSymbol.startsWith('sh689');
  const syncedAlgoSymRef = useRef<string>('');

  // Auto-sync algo price inputs ONCE per symbol switch ONLY after the new symbol's real quote arrives (zero 1-stock lag!)
  useEffect(() => {
    if (syncedAlgoSymRef.current !== activeSymbol) {
      if (activePrice > 0) {
        setTrigPriceStr((activePrice * 1.01).toFixed(2));
        setOcoTpStr((activePrice * 1.03).toFixed(2));
        setOcoSlStr((activePrice * 0.97).toFixed(2));
        setGridLowStr((activePrice * 0.96).toFixed(2));
        setGridHighStr((activePrice * 1.04).toFixed(2));
        setSniperPriceStr(activePrice.toFixed(2));
        setSimResult(null);
        syncedAlgoSymRef.current = activeSymbol;
      } else {
        // Clear immediately while new stock quote is in-flight so stale price from prior stock never flashes
        setTrigPriceStr('');
        setOcoTpStr('');
        setOcoSlStr('');
        setGridLowStr('');
        setGridHighStr('');
        setSniperPriceStr('');
        setSimResult(null);
      }
      if (isStarActive) {
        setAlgoQtyStr((prev) => {
          const n = parseInt(prev, 10) || 0;
          return n < 200 ? '200' : prev;
        });
      }
    }
  }, [activeSymbol, activePrice, isStarActive]);

  useEffect(() => {
    if (tab !== 'model' || modelSubTab !== 'curve') return;
    let alive = true;
    api
      .getArenaHistory()
      .then((res) => {
        if (alive) setArenaHistory(res);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [tab, modelSubTab, arena, account?.trading_day]);

  useEffect(() => {
    if (tab !== 'analytics') return;
    let alive = true;
    if (analyticsSubTab === 'journal') {
      api
        .getTradingJournal()
        .then((res) => {
          if (alive) setJournalData(res);
        })
        .catch(() => {});
    } else if (analyticsSubTab === 'tca') {
      api
        .getExecutionQuality()
        .then((res) => {
          if (alive) setExecQuality(res);
        })
        .catch(() => {});
    } else if (analyticsSubTab === 'attribution') {
      api
        .getPortfolioAttribution()
        .then((res) => {
          if (alive) setPortAttr(res);
        })
        .catch(() => {});
    }
    return () => {
      alive = false;
    };
  }, [tab, analyticsSubTab, fills.length, account?.trading_day, account?.positions?.length]);

  const handleConfirmReplace = async (order: OrderRecord) => {
    const px = Number(editPriceStr);
    const qty = Number(editQtyStr);
    if (!Number.isFinite(px) || px <= 0) {
      onNotify?.('请输入有效的新委托价格', 'warn');
      return;
    }
    setReplacingOrder(true);
    try {
      const isStarOrd = order.symbol.startsWith('sh688') || order.symbol.startsWith('sh689');
      const nextQty = Number.isFinite(qty)
        ? isStarOrd
          ? qty >= 200
            ? Math.floor(qty)
            : undefined
          : qty >= 100
            ? Math.floor(qty / 100) * 100
            : undefined
        : undefined;
      const rec = await api.replaceOrder(order.order_id, px, nextQty);
      setEditingOrderId(null);
      onNotify?.(
        `原子改单成功：${rec.name} 新报 @ ¥${fmtNum(rec.price)} × ${rec.quantity}股 (${rec.status})`,
        'ok',
      );
    } catch (e: any) {
      onNotify?.(`改单失败：${e?.message || e}`, 'err');
    } finally {
      setReplacingOrder(false);
    }
  };

  const setTab = (next: DockTab) => {
    setInternalTab(next);
    onTabChange?.(next);
  };

  const activeAlgoCount = algoTasks.filter((t) => t.status === 'ACTIVE').length;

  const handleSubmitAlgo = async () => {
    const qty = Math.max(0, parseInt(algoQtyStr, 10) || 0);
    const isBuyAlgo = algoKind === 'GRID' || algoKind === 'BOARD_SNIPER' || (algoKind !== 'OCO' && algoSide === 'BUY');
    if (isBuyAlgo) {
      if (isStarActive && qty < 200) {
        onNotify?.('科创板买入算法单至少 200 股（可 1 股递增）', 'err');
        return;
      }
      if (!isStarActive && qty < 100) {
        onNotify?.('买入算法单至少 100 股（1手）', 'err');
        return;
      }
    } else if (qty < 1) {
      onNotify?.('卖出算法单股数须大于 0', 'err');
      return;
    }
    setSubmittingAlgo(true);
    try {
      if (algoKind === 'CONDITIONAL') {
        const tp = parseFloat(trigPriceStr) || activePrice;
        if (!tp || tp <= 0) {
          onNotify?.('请输入有效触发价格', 'err');
          return;
        }
        const rec = await api.createConditionalOrder({
          symbol: activeSymbol,
          side: algoSide,
          trigger_op: trigOp,
          trigger_price: tp,
          quantity: qty,
          order_type: 'BEST_5_IOC',
        });
        onNotify?.(`条件单已启动 (${rec.task_id})：${rec.note}`, 'ok');
      } else if (algoKind === 'OCO') {
        const tp = parseFloat(ocoTpStr) || (activePrice > 0 ? +(activePrice * 1.03).toFixed(2) : 0);
        const sl = parseFloat(ocoSlStr) || (activePrice > 0 ? +(activePrice * 0.97).toFixed(2) : 0);
        if (!tp || !sl || tp <= sl) {
          onNotify?.('OCO 止盈价必须严格高于止损价', 'err');
          return;
        }
        const res = await api.createOcoOrder({
          symbol: activeSymbol,
          quantity: qty,
          take_profit_price: tp,
          stop_loss_price: sl,
          order_type: 'BEST_5_IOC',
        });
        onNotify?.(`OCO 双向止盈止损已启动（止盈 ≥¥${tp.toFixed(2)} / 止损 ≤¥${sl.toFixed(2)}，共 ${res.tasks.length} 条联动单）`, 'ok');
      } else if (algoKind === 'POV') {
        const rate = Math.max(2, Math.min(50, parseFloat(povRateStr) || 15));
        const maxL = Math.max(1, parseInt(povMaxLotsStr, 10) || 30);
        const rec = await api.createPovOrder({
          symbol: activeSymbol,
          side: algoSide,
          total_quantity: qty,
          participation_rate_pct: rate,
          max_slice_lots: maxL,
          order_type: 'BEST_5_IOC',
        });
        onNotify?.(`POV 跟量拆单已启动 (${rec.task_id})：${rec.note}`, 'ok');
      } else if (algoKind === 'TRAILING_STOP') {
        const tp = Math.max(0.2, Math.min(20, parseFloat(trailPctStr) || 2.0));
        const rec = await api.createTrailingStopOrder({
          symbol: activeSymbol,
          side: algoSide,
          quantity: qty,
          trail_pct: tp,
        });
        onNotify?.(`移动追踪止损已启动 (${rec.task_id})：回撤 ${tp}% 自动触发`, 'ok');
      } else if (algoKind === 'VWAP') {
        const sl = Math.max(2, parseInt(twapSlicesStr, 10) || 6);
        const iv = Math.max(0.5, parseFloat(twapIntStr) || 3);
        const rec = await api.createVwapOrder({
          symbol: activeSymbol,
          side: algoSide,
          total_quantity: qty,
          slices: sl,
          interval_sec: iv,
          profile: vwapProfile,
        });
        onNotify?.(`VWAP 量能曲线拆单已启动 (${rec.task_id})：${vwapProfile}`, 'ok');
      } else if (algoKind === 'GRID') {
        const lo = parseFloat(gridLowStr) || (activePrice > 0 ? +(activePrice * 0.96).toFixed(2) : 0);
        const hi = parseFloat(gridHighStr) || (activePrice > 0 ? +(activePrice * 1.04).toFixed(2) : 0);
        const lvls = Math.max(3, Math.min(30, parseInt(gridLevelsStr, 10) || 6));
        if (!lo || !hi || hi <= lo) {
          onNotify?.('网格上沿价必须高于下沿价', 'err');
          return;
        }
        const rec = await api.createGridOrder({
          symbol: activeSymbol,
          lower_price: lo,
          upper_price: hi,
          grid_levels: lvls,
          shares_per_grid: qty,
        });
        onNotify?.(`震荡网格已启动 (${rec.task_id})：¥${lo.toFixed(2)}~¥${hi.toFixed(2)} (${lvls}格)`, 'ok');
      } else if (algoKind === 'SNIPER') {
        const lp = parseFloat(sniperPriceStr) || activePrice;
        if (!lp || lp <= 0) {
          onNotify?.('请输入有效狙击限价', 'err');
          return;
        }
        const rec = await api.createSniperOrder({
          symbol: activeSymbol,
          side: algoSide,
          total_quantity: qty,
          limit_price: lp,
          max_slice_lots: Math.max(1, parseInt(povMaxLotsStr, 10) || 30),
        });
        onNotify?.(`隐身盘口狙击单已启动 (${rec.task_id})：限价 ¥${lp.toFixed(2)}`, 'ok');
      } else if (algoKind === 'BOARD_SNIPER') {
        const maxAsk = Math.max(10, parseInt(boardMaxAskStr, 10) || 800);
        const rec = await api.createBoardSniperOrder({
          symbol: activeSymbol,
          mode: boardMode,
          quantity: qty,
          max_ask_lots_to_fire: maxAsk,
        });
        onNotify?.(`游资打板狙击已就绪 (${rec.task_id})：${boardMode === 'SWEEP_BOARD' ? '扫板封停' : '炸板回封'}`, 'ok');
      } else if (algoKind === 'SIM_SCHEDULE') {
        setSimRunning(true);
        try {
          const res = await api.simulateExecutionSchedule({
            symbol: activeSymbol,
            side: algoSide,
            quantity: qty,
            horizon_minutes: Math.max(1, Math.min(240, parseFloat(simHorizonStr) || 30)),
            slices: Math.max(2, Math.min(40, parseInt(twapSlicesStr, 10) || 10)),
            urgency: simUrgency,
          });
          setSimResult(res);
          onNotify?.(`Almgren-Chriss 冲击测算完成：推荐 ${res.recommended_strategy}`, 'ok');
        } finally {
          setSimRunning(false);
        }
      } else {
        const sl = Math.max(2, parseInt(twapSlicesStr, 10) || 5);
        const iv = Math.max(0.5, parseFloat(twapIntStr) || 3);
        const rec = await api.createTwapOrder({
          symbol: activeSymbol,
          side: algoSide,
          total_quantity: qty,
          slices: sl,
          interval_sec: iv,
          order_type: 'BEST_5_IOC',
        });
        onNotify?.(`TWAP 智能拆单已启动 (${rec.task_id})：${rec.note}`, 'ok');
      }
    } catch (e: any) {
      onNotify?.(`创建失败：${e?.message || e}`, 'err');
    } finally {
      setSubmittingAlgo(false);
    }
  };

  const [codeTab, setCodeTab] = useState<'python' | 'curl' | 'llm'>('python');
  const [copied, setCopied] = useState(false);
  const [agentPreview, setAgentPreview] = useState<string>('');
  const [agentPreviewLoading, setAgentPreviewLoading] = useState(false);
  const [execToolName, setExecToolName] = useState<string>('get_microstructure_analytics');
  const [execToolArgs, setExecToolArgs] = useState<string>('');

  const openOrdersCount = orders.filter((o) => o.status === 'OPEN' || o.status === 'PARTIALLY_FILLED').length;
  const positions = account?.positions || [];
  const baseUrl = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8765';

  const snippets: Record<'python' | 'curl' | 'llm', string> = {
    python: `from sdk.sim_client import ThsSimClient

with ThsSimClient("${baseUrl}", model_id="my-alpha-model") as sim:
    obs = sim.get_observation("${activeSymbol}")
    pv = sim.preview_order("${activeSymbol}", "BUY", 1000, order_type="BEST_5_IOC")
    if pv["immediate_fill_qty"] >= 500:
        sim.place_order("${activeSymbol}", "BUY", 500, order_type="LIMIT_IOC",
                        price=obs["orderbook"]["asks"][0]["price"], reason="卖一量充足")`,
    curl: `# 1. 获取模型观测（十档买卖量 + T+1持仓 + 排队手数）
curl ${baseUrl}/api/v1/agent/observation/${activeSymbol}

# 2. 通过模型交易口下单（严格受买量/卖量限制）
curl -X POST ${baseUrl}/api/v1/orders -H "Content-Type: application/json" \\
  -d '{"symbol":"${activeSymbol}","side":"BUY","order_type":"BEST_5_IOC","quantity":1000,"source":"MODEL:my-bot"}'`,
    llm: `GET  ${baseUrl}/api/v1/agent/tools       # 获取 OpenAI/Gemini Tool Schema
POST ${baseUrl}/api/v1/agent/execute     # 直接转发大模型 tool_call:
{"model_id":"gemini-trader","tool_name":"place_order",
 "arguments":{"symbol":"${activeSymbol}","side":"BUY","quantity":500,"order_type":"LIMIT"}}`,
  };

  const copyCode = () => {
    navigator.clipboard?.writeText(snippets[codeTab]);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="blotter-panel">
      <div className="dock-tabs-bar">
        <div className="dock-tabs">
          <button
            className={`dock-tab ${tab === 'positions' ? 'active' : ''}`}
            onClick={() => setTab('positions')}
          >
            持仓 <span className="badge-cnt mono">{positions.length}</span>
          </button>
          <button
            className={`dock-tab ${tab === 'orders' ? 'active' : ''}`}
            onClick={() => setTab('orders')}
            title="当日委托与盘口队列排队位置"
          >
            委托{' '}
            <span
              className="badge-cnt mono"
              style={openOrdersCount > 0 ? { background: '#fff1f0', color: '#ff2436', fontWeight: 700 } : {}}
            >
              {openOrdersCount}/{orders.length}
            </span>
          </button>
          <button
            className={`dock-tab ${tab === 'fills' ? 'active' : ''}`}
            onClick={() => setTab('fills')}
          >
            成交 <span className="badge-cnt mono">{fills.length}</span>
          </button>
          <button
            className={`dock-tab ${tab === 'cashflows' ? 'active' : ''}`}
            onClick={() => {
              setTab('cashflows');
              onRefreshCashFlows();
            }}
            title="账户资金流水与费用明细"
          >
            资金
          </button>
          <button
            className={`dock-tab ${tab === 'algo' ? 'active' : ''}`}
            onClick={() => {
              setTab('algo');
              if (!trigPriceStr && activePrice > 0) setTrigPriceStr((activePrice * 1.01).toFixed(2));
            }}
            title="价格条件单 / OCO 止盈止损联动 / TWAP 定时拆单 / POV 跟量算法"
          >
            <Zap size={12} />
            条件/算法
            {activeAlgoCount > 0 && (
              <span className="badge-cnt mono" style={{ background: '#fff4e6', color: '#d95a00', fontWeight: 700 }}>
                {activeAlgoCount}
              </span>
            )}
          </button>
          <button
            className={`dock-tab ${tab === 'analytics' ? 'active' : ''}`}
            onClick={() => setTab('analytics')}
          >
            <LineChart size={12} />
            业绩复盘
          </button>
          <button
            className={`dock-tab ${tab === 'model' ? 'active' : ''}`}
            onClick={() => setTab('model')}
          >
            <Bot size={12} />
            AI竞技场
            {demoBotEnabled && (
              <span className="badge-cnt" style={{ background: '#e6f7ee', color: '#009c67', fontWeight: 700 }}>
                运行
              </span>
            )}
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
          {tab === 'orders' && openOrdersCount > 0 && (
            <button className="ctrl-btn danger" onClick={onCancelAll}>
              <XCircle size={12} /> 全部撤单
            </button>
          )}
          {tab === 'fills' && (
            <a
              href={api.exportFillsCsvUrl()}
              download="ths_sim_fills.csv"
              className="ctrl-btn"
              style={{ height: 22, padding: '0 7px', fontSize: 11, textDecoration: 'none' }}
              title="从服务端导出全部成交明细 CSV (含多日仿真日期、滑点、佣金与印花税)"
            >
              <Download size={11} /> 导出CSV
            </a>
          )}
          {tab === 'cashflows' && (
            <a
              href={api.exportCashflowsCsvUrl()}
              download="ths_sim_cashflows.csv"
              className="ctrl-btn"
              style={{ height: 22, padding: '0 7px', fontSize: 11, textDecoration: 'none' }}
              title="从服务端导出账户资金流水 CSV"
            >
              <Download size={11} /> 导出流水
            </a>
          )}
          {tab === 'analytics' && (
            <a
              href={api.exportJournalCsvUrl()}
              download="ths_sim_journal.csv"
              className="ctrl-btn"
              style={{ height: 22, padding: '0 7px', fontSize: 11, textDecoration: 'none' }}
              title="从服务端导出 FIFO 闭环交易复盘日志 CSV"
            >
              <Download size={11} /> 导出日志
            </a>
          )}
        </div>
      </div>

      {/* TAB 1: POSITIONS (Compact 6-column zero-overflow layout + Live Risk/Utilization Strip & Trailing-Stop/OCO) */}
      {tab === 'positions' && (
        <div className="blotter-scroll">
          {positions.length > 0 && account && (() => {
            const totalMv = positions.reduce((acc, p) => acc + (p.market_value || 0), 0);
            const totalPnl = positions.reduce((acc, p) => acc + (p.unrealized_pnl || 0), 0);
            const totalQtyAll = positions.reduce((acc, p) => acc + (p.total_qty || 0), 0);
            const availQtyAll = positions.reduce((acc, p) => acc + (p.available_qty || 0), 0);
            const utilPct = account.total_equity > 0 ? (totalMv / account.total_equity) * 100 : 0;
            const unlockPct = totalQtyAll > 0 ? (availQtyAll / totalQtyAll) * 100 : 0;
            const sellableLegs = positions.filter((p) => p.available_qty >= 100);
            return (
              <div
                className="mono"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 6,
                  padding: '5px 8px',
                  background: '#f8fafc',
                  borderBottom: '1px solid #edf0f5',
                  fontSize: 10.5,
                  flexWrap: 'wrap',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <span>
                    仓位 <b style={{ color: utilPct >= 80 ? '#cf1322' : '#1f2329' }}>{utilPct.toFixed(1)}%</b>
                  </span>
                  <span>
                    可卖解锁 <b style={{ color: unlockPct > 0 ? '#008758' : '#d46b08' }}>{unlockPct.toFixed(0)}%</b>
                  </span>
                  <span>
                    浮盈{' '}
                    <b className={totalPnl >= 0 ? 'up' : 'down'}>
                      {totalPnl >= 0 ? '+' : ''}
                      {fmtMoney(totalPnl)}
                    </b>
                  </span>
                </div>
                {sellableLegs.length > 0 && (
                  <button
                    className={`ctrl-btn ${confirmFlattenAll ? 'danger' : ''}`}
                    style={{ height: 21, padding: '0 7px', fontSize: 10.5, fontWeight: 700 }}
                    disabled={flatteningAll}
                    onClick={async () => {
                      if (!confirmFlattenAll) {
                        setConfirmFlattenAll(true);
                        setTimeout(() => setConfirmFlattenAll(false), 4500);
                        return;
                      }
                      setFlatteningAll(true);
                      setConfirmFlattenAll(false);
                      try {
                        const res = await api.placeBasketOrder({
                          legs: sellableLegs.map((p) => ({
                            symbol: p.symbol,
                            side: 'SELL',
                            quantity: p.available_qty,
                            order_type: 'BEST_5_IOC',
                          })),
                          dry_run: false,
                          atomic_precheck: false,
                          reason: '持仓栏一键清仓可卖',
                        });
                        onNotify?.(
                          `⚡ 一键清仓已执行：受理 ${res.accepted_legs}/${res.total_legs} 只可卖持仓 · 加权滑点 ${res.weighted_slippage_bps.toFixed(1)}bp`,
                          'ok',
                        );
                      } catch (e: any) {
                        onNotify?.(`一键清仓失败：${e?.message || e}`, 'err');
                      } finally {
                        setFlatteningAll(false);
                      }
                    }}
                    title="二次确认后，将全部 T+1 已解锁可卖持仓按五档即成剩撤一篮子卖出"
                  >
                    {flatteningAll ? '清仓中...' : confirmFlattenAll ? '确认清仓可卖?' : `⚡清仓可卖(${sellableLegs.length})`}
                  </button>
                )}
              </div>
            );
          })()}
          <table className="data-table mono">
            <thead>
              <tr>
                <th>标的</th>
                <th>持仓/可卖</th>
                <th>成本/现价</th>
                <th>市值</th>
                <th>盈亏</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {positions.length === 0 ? (
                <tr>
                  <td colSpan={6} style={{ textAlign: 'center', padding: 22, color: '#888888' }}>
                    <span>当前无持仓 — 可在左侧直接闪电买入，或点击进入：</span>
                    <button
                      style={{ border: 'none', background: 'transparent', color: '#1677ff', fontWeight: 600, cursor: 'pointer', textDecoration: 'underline', marginLeft: 6 }}
                      onClick={() => setTab('algo')}
                    >
                      条件/OCO/TWAP/POV算法单
                    </button>
                    <button
                      style={{ border: 'none', background: 'transparent', color: '#ff2436', fontWeight: 600, cursor: 'pointer', textDecoration: 'underline', marginLeft: 10 }}
                      onClick={() => setTab('model')}
                    >
                      AI 多策略竞技场
                    </button>
                  </td>
                </tr>
              ) : (
                positions.map((p) => {
                  const pnlCls = p.unrealized_pnl > 0 ? 'up' : p.unrealized_pnl < 0 ? 'down' : 'flat';
                  return (
                    <tr
                      key={p.symbol}
                      onClick={() => onSelectSymbol(p.symbol)}
                      style={{ cursor: 'pointer' }}
                      title={`${p.name}(${p.symbol.slice(2)}) · 总持仓 ${p.total_qty}股 / 可卖 ${p.available_qty}股 / 今买锁 ${p.today_bought_qty}股`}
                    >
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <b style={{ color: '#222222' }}>{p.name}</b>
                        <div className="muted" style={{ fontSize: 10 }}>{p.symbol.slice(2)}</div>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <div>{p.total_qty}</div>
                        <div style={{ fontSize: 10 }}>
                          <span className={p.available_qty > 0 ? 'down' : 'muted'} style={{ fontWeight: 700 }}>
                            可{p.available_qty}
                          </span>
                          {p.today_bought_qty > 0 && (
                            <span className="gold" style={{ marginLeft: 4 }}>锁{p.today_bought_qty}</span>
                          )}
                        </div>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <div className="muted" style={{ fontSize: 10.5 }}>{fmtNum(p.avg_cost)}</div>
                        <div style={{ fontWeight: 700 }}>{fmtNum(p.last_price)}</div>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>{fmtMoney(p.market_value)}</td>
                      <td className={pnlCls} style={{ fontWeight: 700, whiteSpace: 'nowrap' }}>
                        <div>
                          {p.unrealized_pnl >= 0 ? '+' : ''}
                          {Math.abs(p.unrealized_pnl) >= 10000
                            ? `${(p.unrealized_pnl / 10000).toFixed(2)}万`
                            : p.unrealized_pnl.toFixed(0)}
                        </div>
                        <div style={{ fontSize: 10.5 }}>
                          {p.unrealized_pnl_pct >= 0 ? '+' : ''}
                          {p.unrealized_pnl_pct.toFixed(2)}%
                        </div>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                          {(() => {
                            const isStarPos = p.symbol.startsWith('sh688') || p.symbol.startsWith('sh689');
                            const canHalf = isStarPos ? p.available_qty >= 400 : p.available_qty >= 200;
                            const halfQty = isStarPos
                              ? Math.floor(p.available_qty / 2)
                              : Math.floor(p.available_qty / 200) * 100;
                            return canHalf ? (
                              <button
                                className="ctrl-btn"
                                style={{ height: 21, padding: '0 5px', fontSize: 10.5, color: '#ad6800', borderColor: '#ffd591', background: '#fffbe6' }}
                                title={`先卖一半落袋为安（卖出 ${halfQty}股）`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  if (halfQty > 0) onQuickSell(p.symbol, halfQty, p.last_price, 'SELL');
                                }}
                              >
                                减半
                              </button>
                            ) : null;
                          })()}
                          <button
                            className="ctrl-btn success"
                            style={{ height: 21, padding: '0 6px', fontSize: 10.5 }}
                            disabled={p.available_qty <= 0}
                            onClick={(e) => {
                              e.stopPropagation();
                              onQuickSell(p.symbol, p.available_qty, p.last_price, 'SELL');
                            }}
                          >
                            {p.available_qty > 0 ? '平仓' : 'T+1锁'}
                          </button>
                          <button
                            className="ctrl-btn"
                            style={{ height: 21, padding: '0 5px', fontSize: 10.5, color: '#1677ff', borderColor: '#91caff', background: '#e6f4ff' }}
                            title="一键跳转至「条件/算法 -> OCO」为该持仓预填 +8%止盈 / -3%止损保护单"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectSymbol(p.symbol);
                              setAlgoKind('OCO');
                              setAlgoQtyStr(String(p.total_qty));
                              if (p.last_price > 0) {
                                setOcoTpStr((p.last_price * 1.08).toFixed(2));
                                setOcoSlStr((p.last_price * 0.97).toFixed(2));
                              }
                              setTab('algo');
                            }}
                          >
                            OCO
                          </button>
                          <button
                            className="ctrl-btn"
                            style={{ height: 21, padding: '0 5px', fontSize: 10.5, color: '#722ed1', borderColor: '#d3adf7', background: '#f9f0ff' }}
                            title="一键跳转至「条件/算法 -> 移动止损」为该持仓预填 2.0% 回撤移动止盈止损单"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectSymbol(p.symbol);
                              setAlgoKind('TRAILING_STOP');
                              setAlgoSide('SELL');
                              setAlgoQtyStr(String(p.total_qty));
                              setTrailPctStr('2.0');
                              setTab('algo');
                            }}
                          >
                            追踪
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 2: ORDERS & LIVE FIFO QUEUE (Compact 8-column zero-overflow layout so 改单/撤单 never clip!) */}
      {tab === 'orders' && (
        <div className="blotter-scroll">
          <table className="data-table mono">
            <thead>
              <tr>
                <th>时间</th>
                <th>标的</th>
                <th>买卖/方式</th>
                <th>委/均价</th>
                <th>成/委</th>
                <th>状态/队列</th>
                <th>滑点</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {orders.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: 26, color: '#999999' }}>
                    暂无委托记录
                  </td>
                </tr>
              ) : (
                orders.map((o) => {
                  const st = STATUS_MAP[o.status] || { label: o.status, cls: 'st-cancelled' };
                  const isActive = o.status === 'OPEN' || o.status === 'PARTIALLY_FILLED';
                  return (
                    <tr
                      key={o.order_id}
                      title={`${o.source === 'HUMAN' ? '人工委托' : o.source} · ${o.reject_reason || o.liquidity_note || '常规委托'}`}
                    >
                      <td className="muted" style={{ whiteSpace: 'nowrap' }}>{o.time_str}</td>
                      <td style={{ color: '#222222', fontWeight: 600, whiteSpace: 'nowrap' }}>
                        {o.source !== 'HUMAN' && <span style={{ marginRight: 2 }}>🤖</span>}
                        {o.name}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <span className={o.side === 'BUY' ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          {o.side === 'BUY' ? '买' : '卖'}
                        </span>{' '}
                        <span className="muted" style={{ fontSize: 10 }}>
                          {o.order_type === 'LIMIT' ? '限价' : o.order_type.replace('BEST_5_', '五档')}
                        </span>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <div>{fmtNum(o.price)}</div>
                        {o.avg_fill_price > 0 && (
                          <div className="muted" style={{ fontSize: 10 }}>均{fmtNum(o.avg_fill_price)}</div>
                        )}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <b>{o.filled_quantity}</b>/{o.quantity}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <span className={`status-pill ${st.cls}`}>
                          {o.status === 'CANCELLED' && o.filled_quantity > 0 ? '部成撤' : st.label}
                        </span>
                        {isActive && (
                          <div style={{ marginTop: 2 }}>
                            <span className="queue-pill">前{Math.floor(o.queue_ahead / 100)}手</span>
                          </div>
                        )}
                      </td>
                      <td className={o.slippage_bps > 0 ? 'up' : o.slippage_bps < 0 ? 'down' : 'muted'} style={{ whiteSpace: 'nowrap' }}>
                        {o.filled_quantity > 0 ? `${o.slippage_bps >= 0 ? '+' : ''}${o.slippage_bps.toFixed(1)}bp` : '--'}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        {isActive ? (
                          editingOrderId === o.order_id ? (
                            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                              <input
                                type="number"
                                step="0.01"
                                value={editPriceStr}
                                onChange={(e) => setEditPriceStr(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') handleConfirmReplace(o);
                                  if (e.key === 'Escape') setEditingOrderId(null);
                                }}
                                style={{ width: 56, height: 21, fontSize: 11, padding: '0 4px', border: '1px solid #1677ff', borderRadius: 3 }}
                                title="新委托价"
                              />
                              <input
                                type="number"
                                step="100"
                                value={editQtyStr}
                                onChange={(e) => setEditQtyStr(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') handleConfirmReplace(o);
                                  if (e.key === 'Escape') setEditingOrderId(null);
                                }}
                                style={{ width: 52, height: 21, fontSize: 11, padding: '0 4px', border: '1px solid #d9d9d9', borderRadius: 3 }}
                                title="新股数(100股整数倍)"
                              />
                              <button
                                className="ctrl-btn success"
                                style={{ height: 21, padding: '0 5px', fontSize: 10.5 }}
                                disabled={replacingOrder}
                                onClick={() => handleConfirmReplace(o)}
                              >
                                {replacingOrder ? '...' : '确认'}
                              </button>
                              <button
                                className="ctrl-btn"
                                style={{ height: 21, padding: '0 4px', fontSize: 10.5 }}
                                onClick={() => setEditingOrderId(null)}
                              >
                                ×
                              </button>
                            </div>
                          ) : (
                            <div style={{ display: 'inline-flex', gap: 3 }}>
                              {o.order_type === 'LIMIT' && (
                                <button
                                  className="ctrl-btn"
                                  style={{ height: 21, padding: '0 5px', fontSize: 10.5, color: '#1677ff', borderColor: '#91caff' }}
                                  onClick={() => {
                                    setEditingOrderId(o.order_id);
                                    setEditPriceStr(o.price ? o.price.toFixed(2) : '');
                                    setEditQtyStr(String(Math.max(100, o.quantity - o.filled_quantity)));
                                  }}
                                  title="原子撤旧报新（支持同价/改价改量）"
                                >
                                  改单
                                </button>
                              )}
                              <button
                                className="ctrl-btn danger"
                                style={{ height: 21, padding: '0 6px', fontSize: 10.5 }}
                                onClick={() => onCancelOrder(o.order_id)}
                              >
                                撤单
                              </button>
                            </div>
                          )
                        ) : (
                          <span
                            style={{ fontSize: 10.5, color: o.reject_reason ? '#ff2436' : '#94a3b8' }}
                            title={o.reject_reason || o.liquidity_note}
                          >
                            {o.reject_reason ? '废单' : '--'}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 3: FILLS (Compact 8-column zero-overflow layout at 646px dock width) */}
      {tab === 'fills' && (
        <div className="blotter-scroll">
          <table className="data-table mono">
            <thead>
              <tr>
                <th>时间</th>
                <th>标的</th>
                <th>买卖/角色</th>
                <th>成交价</th>
                <th>手数</th>
                <th>金额</th>
                <th>总费</th>
                <th>复盘</th>
              </tr>
            </thead>
            <tbody>
              {fills.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: 26, color: '#999999' }}>
                    暂无成交记录
                  </td>
                </tr>
              ) : (
                fills.map((f) => {
                  const parentOrder = orders.find((o) => o.order_id === f.order_id);
                  const isFocused = focusedFillId === f.fill_id;
                  return (
                  <tr
                    key={f.fill_id}
                    onClick={() => onInspectFill?.(f, parentOrder)}
                    style={{
                      cursor: onInspectFill ? 'pointer' : undefined,
                      background: isFocused ? '#fffbeb' : undefined,
                    }}
                    title={`点击定位 ${f.name} 日K复盘 · 来源:${f.source === 'HUMAN' ? '人工' : f.source} · 佣金¥${f.commission.toFixed(2)} 印花税¥${f.stamp_duty.toFixed(2)}`}
                  >
                    <td className="muted" style={{ whiteSpace: 'nowrap' }}>
                      {f.sim_date ? `${f.sim_date.slice(5)} ` : ''}
                      {f.time_str}
                    </td>
                    <td style={{ color: '#222222', fontWeight: 600, whiteSpace: 'nowrap' }}>
                      {f.source !== 'HUMAN' && <span title={f.source} style={{ marginRight: 2 }}>🤖</span>}
                      {f.name}
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <span className={f.side === 'BUY' ? 'up' : 'down'} style={{ fontWeight: 700, marginRight: 4 }}>
                        {f.side === 'BUY' ? '买' : '卖'}
                      </span>
                      <span className={`status-pill ${f.role === 'MAKER' ? 'st-filled' : 'st-partial'}`}>
                        {f.role === 'MAKER' ? '挂单' : '吃单'}
                      </span>
                    </td>
                    <td>{fmtNum(f.price)}</td>
                    <td title={`${f.quantity}股`}>
                      {f.quantity % 100 !== 0 || f.symbol.startsWith('sh688') || f.symbol.startsWith('sh689')
                        ? `${f.quantity}股`
                        : `${f.lots}手`}
                    </td>
                    <td>{f.amount >= 10000 ? `¥${(f.amount / 10000).toFixed(2)}万` : `¥${f.amount.toFixed(0)}`}</td>
                    <td className="gold" title={`佣金 ¥${f.commission.toFixed(2)} + 印花税 ¥${f.stamp_duty.toFixed(2)}`}>
                      ¥{f.total_fee.toFixed(2)}
                    </td>
                    <td>
                      <button
                        className={`ctrl-btn ${isFocused ? 'danger' : ''}`}
                        style={{ height: 20, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap' }}
                        onClick={(ev) => {
                          ev.stopPropagation();
                          onInspectFill?.(f, parentOrder);
                        }}
                      >
                        定位K线
                      </button>
                    </td>
                  </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 4: CASH FLOWS */}
      {tab === 'cashflows' && (
        <div className="blotter-scroll">
          <table className="data-table mono">
            <thead>
              <tr>
                <th>时间</th>
                <th>代码</th>
                <th>类型</th>
                <th>资金变动</th>
                <th>费用</th>
                <th>余额</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              {cashFlows.map((cf) => (
                <tr key={cf.id}>
                  <td className="muted">{cf.time_str}</td>
                  <td>{cf.symbol}</td>
                  <td style={{ color: '#222222', fontWeight: 600 }}>{cf.action}</td>
                  <td className={cf.amount > 0 ? 'up' : cf.amount < 0 ? 'down' : 'muted'} style={{ fontWeight: 700 }}>
                    {cf.amount >= 0 ? '+' : ''}
                    {cf.amount.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}
                  </td>
                  <td className="muted">¥{cf.fee.toFixed(2)}</td>
                  <td>¥{cf.balance_after.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}</td>
                  <td className="muted">{cf.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 4.5: CONDITIONAL STOP/PROFIT & TWAP ALGO SLICING */}
      {tab === 'algo' && (
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
          <div
            style={{
              padding: '5px 8px',
              background: '#fafafa',
              borderBottom: '1px solid #eeeeee',
              display: 'flex',
              flexDirection: 'column',
              gap: 4,
              fontSize: 11,
            }}
          >
            {/* Row 1: 10 Algo Mode Selector Pills + Manual Scan Button (100% unclipped) */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 3, flexWrap: 'wrap' }}>
              {(
                [
                  ['CONDITIONAL', '条件单'],
                  ['OCO', 'OCO'],
                  ['TRAILING_STOP', '移动止损'],
                  ['TWAP', 'TWAP'],
                  ['VWAP', 'VWAP'],
                  ['POV', 'POV'],
                  ['GRID', '网格'],
                  ['SNIPER', '狙击'],
                  ['BOARD_SNIPER', '打板'],
                  ['SIM_SCHEDULE', '📐拆单测算'],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  className={`fin-seg-btn ${algoKind === k ? 'active' : ''}`}
                  style={{ padding: '2px 5px', fontSize: 10.5, whiteSpace: 'nowrap' }}
                  onClick={() => {
                    setAlgoKind(k);
                    if (k === 'OCO' && activePrice > 0) {
                      if (!ocoTpStr) setOcoTpStr((activePrice * 1.03).toFixed(2));
                      if (!ocoSlStr) setOcoSlStr((activePrice * 0.97).toFixed(2));
                    }
                    if (k === 'GRID' && activePrice > 0) {
                      if (!gridLowStr) setGridLowStr((activePrice * 0.96).toFixed(2));
                      if (!gridHighStr) setGridHighStr((activePrice * 1.04).toFixed(2));
                    }
                    if (k === 'SNIPER' && activePrice > 0 && !sniperPriceStr) {
                      setSniperPriceStr(activePrice.toFixed(2));
                    }
                    if (k === 'TRAILING_STOP') setAlgoSide('SELL');
                  }}
                >
                  {lbl}
                </button>
              ))}
              <button
                className="ctrl-btn"
                style={{ height: 21, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap', marginLeft: 2 }}
                title="立即触发一轮条件单/算法单全盘扫描评估 (POST /api/v1/algo/evaluate)"
                onClick={async () => {
                  try {
                    const r = await api.evaluateAlgos();
                    onNotify?.(
                      r.changed
                        ? `⚡ 算法扫描完成：已触发或推进执行（当前共 ${r.tasks.length} 条任务）`
                        : `⚡ 算法扫描完成：暂未达触发条件（当前共 ${r.tasks.length} 条任务）`,
                      r.changed ? 'ok' : 'warn',
                    );
                  } catch (e: any) {
                    onNotify?.(`算法扫描失败：${e?.message || e}`, 'err');
                  }
                }}
              >
                ⚡扫描触发
              </button>
            </div>
            {/* Row 2: Active Algo Parameter Inputs + Submit CTA (always 100% visible, zero right-edge clipping!) */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap' }}>
            {algoKind !== 'OCO' && algoKind !== 'GRID' && algoKind !== 'BOARD_SNIPER' && (
              <select
                className="ctrl-select"
                style={{ height: 24, fontSize: 11, padding: '0 4px', flexShrink: 0, width: 'auto' }}
                value={algoSide}
                onChange={(e) => setAlgoSide(e.target.value as Side)}
              >
                <option value="BUY">买</option>
                <option value="SELL">卖</option>
              </select>
            )}

            {algoKind === 'CONDITIONAL' ? (
              <>
                <select
                  className="ctrl-select"
                  style={{ height: 24, fontSize: 11, padding: '0 4px', flexShrink: 0, width: 'auto' }}
                  value={trigOp}
                  onChange={(e) => setTrigOp(e.target.value as 'GTE' | 'LTE')}
                >
                  <option value="GTE">价≥</option>
                  <option value="LTE">价≤</option>
                </select>
                <input
                  className="ticket-input mono"
                  style={{ width: 68, flex: 'none', height: 24, fontSize: 11.5 }}
                  type="number"
                  step="0.01"
                  placeholder={activePrice > 0 ? activePrice.toFixed(2) : '触发价'}
                  value={trigPriceStr}
                  onChange={(e) => setTrigPriceStr(e.target.value)}
                />
              </>
            ) : algoKind === 'OCO' ? (
              <>
                <span className="up" style={{ fontWeight: 700 }}>盈≥</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 64, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  step="0.01"
                  value={ocoTpStr}
                  onChange={(e) => setOcoTpStr(e.target.value)}
                />
                <span className="down" style={{ fontWeight: 700 }}>损≤</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 64, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  step="0.01"
                  value={ocoSlStr}
                  onChange={(e) => setOcoSlStr(e.target.value)}
                />
              </>
            ) : algoKind === 'POV' ? (
              <>
                <span className="muted">占比</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 42, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  min="2"
                  max="50"
                  value={povRateStr}
                  onChange={(e) => setPovRateStr(e.target.value)}
                />
                <span className="muted">% 单笔≤</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 42, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  min="1"
                  max="500"
                  value={povMaxLotsStr}
                  onChange={(e) => setPovMaxLotsStr(e.target.value)}
                />
                <span className="muted">手</span>
              </>
            ) : algoKind === 'TRAILING_STOP' ? (
              <>
                <span className="muted">回撤</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 46, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  step="0.2"
                  value={trailPctStr}
                  onChange={(e) => setTrailPctStr(e.target.value)}
                />
                <span className="muted">%</span>
              </>
            ) : algoKind === 'VWAP' ? (
              <>
                <select
                  className="ctrl-select"
                  style={{ height: 24, fontSize: 11, padding: '0 4px', width: 'auto' }}
                  value={vwapProfile}
                  onChange={(e) => setVwapProfile(e.target.value as any)}
                >
                  <option value="ASHARE_U">A股U型</option>
                  <option value="FRONT_LOADED">前重</option>
                  <option value="BACK_LOADED">后重</option>
                </select>
                <input
                  className="ticket-input mono"
                  style={{ width: 34, flex: 'none', height: 24, padding: '0 3px', fontSize: 11 }}
                  type="number"
                  value={twapSlicesStr}
                  onChange={(e) => setTwapSlicesStr(e.target.value)}
                />
                <span className="muted">片</span>
              </>
            ) : algoKind === 'GRID' ? (
              <>
                <input
                  className="ticket-input mono"
                  style={{ width: 58, flex: 'none', height: 24, padding: '0 4px', fontSize: 11 }}
                  type="number"
                  step="0.01"
                  placeholder="下沿"
                  value={gridLowStr}
                  onChange={(e) => setGridLowStr(e.target.value)}
                />
                <span className="muted">~</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 58, flex: 'none', height: 24, padding: '0 4px', fontSize: 11 }}
                  type="number"
                  step="0.01"
                  placeholder="上沿"
                  value={gridHighStr}
                  onChange={(e) => setGridHighStr(e.target.value)}
                />
                <input
                  className="ticket-input mono"
                  style={{ width: 34, flex: 'none', height: 24, padding: '0 3px', fontSize: 11 }}
                  type="number"
                  value={gridLevelsStr}
                  onChange={(e) => setGridLevelsStr(e.target.value)}
                />
                <span className="muted">格</span>
              </>
            ) : algoKind === 'SNIPER' ? (
              <>
                <span className="muted">狙击价</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 64, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  step="0.01"
                  value={sniperPriceStr}
                  onChange={(e) => setSniperPriceStr(e.target.value)}
                />
              </>
            ) : algoKind === 'BOARD_SNIPER' ? (
              <>
                <select
                  className="ctrl-select"
                  style={{ height: 24, fontSize: 11, padding: '0 4px', width: 'auto' }}
                  value={boardMode}
                  onChange={(e) => setBoardMode(e.target.value as any)}
                >
                  <option value="SWEEP_BOARD">扫板封停</option>
                  <option value="RESEAL_SNIPER">炸板回封</option>
                </select>
                <span className="muted">卖一≤</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 52, flex: 'none', height: 24, padding: '0 4px', fontSize: 11 }}
                  type="number"
                  value={boardMaxAskStr}
                  onChange={(e) => setBoardMaxAskStr(e.target.value)}
                />
                <span className="muted">手</span>
              </>
            ) : algoKind === 'SIM_SCHEDULE' ? (
              <>
                <span className="muted">窗口</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 42, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  min="1"
                  max="240"
                  value={simHorizonStr}
                  onChange={(e) => setSimHorizonStr(e.target.value)}
                />
                <span className="muted">m</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 34, flex: 'none', height: 24, padding: '0 3px', fontSize: 11 }}
                  type="number"
                  min="2"
                  max="40"
                  value={twapSlicesStr}
                  onChange={(e) => setTwapSlicesStr(e.target.value)}
                />
                <span className="muted">片</span>
                <select
                  className="ctrl-select"
                  style={{ height: 24, fontSize: 11, padding: '0 4px', width: 'auto' }}
                  value={simUrgency}
                  onChange={(e) => setSimUrgency(e.target.value as 'PASSIVE' | 'BALANCED' | 'URGENT')}
                >
                  <option value="PASSIVE">被动省费</option>
                  <option value="BALANCED">均衡AC</option>
                  <option value="URGENT">紧急完成</option>
                </select>
              </>
            ) : (
              <>
                <span className="muted">拆</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 38, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  min="2"
                  max="50"
                  value={twapSlicesStr}
                  onChange={(e) => setTwapSlicesStr(e.target.value)}
                />
                <span className="muted">片/</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 40, flex: 'none', height: 24, padding: '0 4px', fontSize: 11.5 }}
                  type="number"
                  step="0.5"
                  min="0.5"
                  value={twapIntStr}
                  onChange={(e) => setTwapIntStr(e.target.value)}
                />
                <span className="muted">s</span>
              </>
            )}

            <span className="muted" title={isStarActive ? '科创板买入至少200股，可1股递增' : 'A股主板/创业板买入为100股整数倍'}>
              {isStarActive ? '量(科创≥200)' : '量'}
            </span>
            <input
              className="ticket-input mono"
              style={{ width: 62, flex: 'none', height: 24, padding: '0 5px', fontSize: 11.5 }}
              type="number"
              step={isStarActive ? '1' : '100'}
              min={isStarActive && (algoKind === 'GRID' || algoKind === 'BOARD_SNIPER' || (algoKind !== 'OCO' && algoSide === 'BUY')) ? '200' : '1'}
              value={algoQtyStr}
              onChange={(e) => setAlgoQtyStr(e.target.value)}
            />
            <button
              className={`ctrl-btn ${algoKind === 'OCO' || algoKind === 'TRAILING_STOP' || algoSide === 'SELL' ? 'success' : 'danger'}`}
              style={{ height: 24, fontWeight: 700, padding: '0 8px', flexShrink: 0 }}
              disabled={submittingAlgo}
              onClick={handleSubmitAlgo}
            >
              {algoKind === 'CONDITIONAL'
                ? '启用条件单'
                : algoKind === 'OCO'
                  ? '启用OCO'
                  : algoKind === 'TRAILING_STOP'
                    ? '启用移动止损'
                    : algoKind === 'VWAP'
                      ? '启动VWAP'
                      : algoKind === 'GRID'
                        ? '启动网格'
                        : algoKind === 'SNIPER'
                          ? '启动狙击'
                          : algoKind === 'BOARD_SNIPER'
                            ? '启动打板'
                            : algoKind === 'POV'
                              ? '启动POV'
                              : algoKind === 'SIM_SCHEDULE'
                                ? simRunning ? '测算中...' : '测算最优拆单'
                                : '启动TWAP'}
            </button>
            </div>
          </div>

          {algoKind === 'SIM_SCHEDULE' && simResult && (
            <div style={{ padding: '6px 10px', background: '#f8fafc', borderBottom: '1px solid #e2e8f0', fontSize: 11 }} className="mono">
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 4 }}>
                <b style={{ color: '#0958d9' }}>📐 {simResult.name} ({simResult.side === 'BUY' ? '买' : '卖'} {simResult.quantity}股 ≈ {fmtMoney(simResult.order_notional_rmb)})</b>
                <span>占ADV <b>{simResult.order_pct_of_adv.toFixed(2)}%</b></span>
                <span>1%盘口容 <b>{fmtMoney(simResult.band_1pct_rmb)}</b></span>
                <span>日波 <b>{simResult.daily_vol_pct.toFixed(2)}%</b></span>
                <span style={{ color: '#cf1322', fontWeight: 700 }}>★ 推荐: {simResult.recommended_strategy}</span>
              </div>
              <div style={{ color: '#444', marginBottom: 5 }}>{simResult.recommendation_reason}</div>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table mono" style={{ fontSize: 11 }}>
                  <thead>
                    <tr>
                      <th>执行算法</th>
                      <th>预期IS</th>
                      <th>价差/瞬时/永久</th>
                      <th>时机风险σ</th>
                      <th>预估成本</th>
                      <th>时间权重轨迹</th>
                      <th>采纳</th>
                    </tr>
                  </thead>
                  <tbody>
                    {simResult.options.map((opt) => {
                      const isRec = opt.strategy === simResult.recommended_strategy;
                      const maxW = Math.max(0.01, ...(opt.slice_weights || [1]));
                      return (
                        <tr key={opt.strategy} style={isRec ? { background: '#fff7e6' } : undefined}>
                          <td style={{ fontWeight: isRec ? 700 : 500 }}>
                            {isRec ? '★ ' : ''}{opt.label}
                          </td>
                          <td className={opt.expected_is_bps > 15 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                            {opt.expected_is_bps.toFixed(2)}bp
                          </td>
                          <td className="muted">
                            {opt.spread_cost_bps.toFixed(1)}/{opt.temporary_impact_bps.toFixed(1)}/{opt.permanent_impact_bps.toFixed(1)}
                          </td>
                          <td>±{opt.timing_risk_std_bps.toFixed(1)}bp</td>
                          <td style={{ fontWeight: 600 }}>¥{opt.est_total_cost_rmb.toFixed(0)}</td>
                          <td>
                            <div style={{ display: 'inline-flex', alignItems: 'flex-end', gap: 1.5, height: 14 }}>
                              {(opt.slice_weights || []).slice(0, 12).map((w, idx) => (
                                <span
                                  key={idx}
                                  style={{
                                    width: 4,
                                    height: Math.max(2, Math.round((w / maxW) * 14)),
                                    background: isRec ? '#fa541c' : '#1677ff',
                                    borderRadius: 1,
                                    display: 'inline-block',
                                  }}
                                />
                              ))}
                            </div>
                          </td>
                          <td>
                            {opt.strategy !== 'INSTANT_SWEEP' && (
                              <button
                                className="ctrl-btn"
                                style={{ height: 20, fontSize: 10, padding: '0 5px' }}
                                onClick={() => {
                                  if (opt.strategy === 'POV_15') setAlgoKind('POV');
                                  else if (opt.strategy === 'VWAP_ASHARE_U') {
                                    setVwapProfile('ASHARE_U');
                                    setAlgoKind('VWAP');
                                  } else if (opt.strategy === 'ALMGREN_CHRISS_OPT') {
                                    setVwapProfile('FRONT_LOADED');
                                    setAlgoKind('VWAP');
                                  } else {
                                    setAlgoKind('TWAP');
                                  }
                                }}
                              >
                                切至此算法
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="blotter-scroll">
            <table className="data-table mono" style={{ tableLayout: 'fixed', width: '100%', fontSize: 11 }}>
              <colgroup>
                <col style={{ width: 64 }} />
                <col style={{ width: 62 }} />
                <col style={{ width: 148 }} />
                <col style={{ width: 66 }} />
                <col style={{ width: 60 }} />
                <col />
              </colgroup>
              <thead>
                <tr>
                  <th style={{ padding: '4px 3px' }}>类型</th>
                  <th style={{ padding: '4px 3px' }}>标的/时间</th>
                  <th style={{ padding: '4px 4px' }}>触发 / 进度</th>
                  <th style={{ padding: '4px 3px' }}>已成/总量</th>
                  <th style={{ padding: '4px 3px' }}>状态/操作</th>
                  <th style={{ padding: '4px 4px' }}>执行回执</th>
                </tr>
              </thead>
              <tbody>
                {algoTasks.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: 'center', padding: 20, color: '#999' }}>
                      暂无条件单或算法拆单任务 — 支持条件单/OCO/移动止损/TWAP/VWAP/POV/网格/狙击/打板（全兼容科创板≥200股）
                    </td>
                  </tr>
                ) : (
                  algoTasks.map((t) => {
                    const isStarTask = t.symbol.startsWith('sh688') || t.symbol.startsWith('sh689');
                    const useShares = isStarTask || t.total_quantity % 100 !== 0 || t.executed_quantity % 100 !== 0;
                    const qtyText = useShares
                      ? `${t.executed_quantity}/${t.total_quantity}股`
                      : `${t.executed_quantity / 100}/${t.total_quantity / 100}手`;
                    const pctDone = t.total_quantity > 0 ? Math.min(100, (t.executed_quantity / t.total_quantity) * 100) : 0;
                    const showDist =
                      t.status === 'ACTIVE' &&
                      t.symbol === activeSymbol &&
                      activePrice > 0 &&
                      (t.kind === 'CONDITIONAL' || t.kind === 'TRAILING_STOP') &&
                      (t.trigger_price || 0) > 0;
                    const distPct = showDist ? (((t.trigger_price || 0) - activePrice) / activePrice) * 100 : null;
                    const kindLabel =
                      t.kind === 'TWAP'
                        ? 'TWAP'
                        : t.kind === 'VWAP'
                          ? 'VWAP'
                          : t.kind === 'POV'
                            ? 'POV'
                            : t.kind === 'TRAILING_STOP'
                              ? '移止损'
                              : t.kind === 'GRID'
                                ? '网格'
                                : t.kind === 'SNIPER'
                                  ? '狙击'
                                  : t.kind === 'BOARD_SNIPER'
                                    ? '打板'
                                    : t.kind === 'PAIRS_TRIGGER'
                                      ? '配对'
                                      : t.oco_group_id
                                        ? 'OCO'
                                        : '条件单';
                    return (
                    <tr key={t.task_id}>
                      <td style={{ padding: '3px 3px', whiteSpace: 'nowrap' }}>
                        <span className={t.side === 'BUY' ? 'up' : 'down'} style={{ fontWeight: 700, marginRight: 2 }}>
                          {t.side === 'BUY' ? '买' : '卖'}
                        </span>
                        <span className="tag-mini tag-board" style={{ fontSize: 9.5, padding: '0 3px' }}>
                          {kindLabel}
                        </span>
                      </td>
                      <td style={{ padding: '3px 3px', lineHeight: 1.15, overflow: 'hidden' }} title={`${t.name} (${t.symbol}) · ${t.time_str}`}>
                        <div style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.name}</div>
                        <div className="muted" style={{ fontSize: 9.5, whiteSpace: 'nowrap' }}>{t.time_str}</div>
                      </td>
                      <td style={{ padding: '3px 4px', whiteSpace: 'nowrap' }}>
                        {t.kind === 'CONDITIONAL' ? (
                          <span title={`触发条件 ${t.trigger_op === 'GTE' ? '≥' : '≤'} ¥${(t.trigger_price || 0).toFixed(2)}`}>
                            {t.trigger_op === 'GTE' ? '≥' : '≤'}¥{(t.trigger_price || 0).toFixed(2)}
                            {distPct !== null && (
                              <span className={distPct >= 0 ? 'up' : 'down'} style={{ fontSize: 9.5, marginLeft: 3 }}>
                                ({distPct >= 0 ? '+' : ''}{distPct.toFixed(1)}%)
                              </span>
                            )}
                          </span>
                        ) : t.kind === 'TRAILING_STOP' ? (
                          <span title={`回撤 ${(t.trail_pct || 0).toFixed(1)}% · 当前极值 ¥${(t.extreme_price || 0).toFixed(2)} → 触发 ¥${(t.trigger_price || 0).toFixed(2)}`}>
                            撤{(t.trail_pct || 0).toFixed(1)}%·¥{(t.trigger_price || 0).toFixed(2)}
                            {distPct !== null && (
                              <span className={distPct >= 0 ? 'up' : 'down'} style={{ fontSize: 9.5, marginLeft: 2 }}>
                                ({distPct >= 0 ? '+' : ''}{distPct.toFixed(1)}%)
                              </span>
                            )}
                          </span>
                        ) : t.kind === 'GRID' ? (
                          <span title={`网格区间 ¥${(t.grid_lower || 0).toFixed(2)}~¥${(t.grid_upper || 0).toFixed(2)} · 锚点 ¥${(t.grid_anchor_price || 0).toFixed(2)}`}>
                            ¥{(t.grid_lower || 0).toFixed(1)}~{(t.grid_upper || 0).toFixed(1)} ({t.slices_done}/{t.slices_total})
                          </span>
                        ) : t.kind === 'SNIPER' ? (
                          <span title={`隐身狙击限价 ¥${(t.limit_price || 0).toFixed(2)} · 已命中 ${t.slices_done} 次`}>
                            狙击¥{(t.limit_price || 0).toFixed(2)}·{t.slices_done}次
                          </span>
                        ) : t.kind === 'BOARD_SNIPER' ? (
                          <span title={`${t.board_sniper_mode === 'RESEAL_SNIPER' ? '炸板回封' : '涨停扫板'} · 卖一≤${t.board_max_ask_lots || 0}手`}>
                            {t.board_sniper_mode === 'RESEAL_SNIPER' ? '回封' : '扫板'} ≤{t.board_max_ask_lots || 0}手
                          </span>
                        ) : t.kind === 'POV' ? (
                          <span>占比{(t.participation_rate_pct || 15).toFixed(0)}%·{t.slices_done}笔</span>
                        ) : t.kind === 'PAIRS_TRIGGER' ? (
                          <span>比价{t.trigger_op === 'GTE' ? '≥' : '≤'}{(t.trigger_price || 0).toFixed(3)}</span>
                        ) : (
                          <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                            <span>{t.slices_done}/{t.slices_total}片</span>
                            <div style={{ flex: 1, height: 4, background: '#eef1f6', borderRadius: 2, overflow: 'hidden', minWidth: 32 }}>
                              <div style={{ width: `${pctDone}%`, height: '100%', background: t.status === 'COMPLETED' ? '#009c67' : '#1677ff' }} />
                            </div>
                          </div>
                        )}
                      </td>
                      <td style={{ padding: '3px 3px', whiteSpace: 'nowrap' }} title={`已成 ${t.executed_quantity} 股 / 总量 ${t.total_quantity} 股`}>
                        <b>{qtyText}</b>
                      </td>
                      <td style={{ padding: '3px 3px', whiteSpace: 'nowrap' }}>
                        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                          <span
                            className={`status-pill ${
                              t.status === 'ACTIVE'
                                ? 'st-partial'
                                : t.status === 'COMPLETED'
                                  ? 'st-filled'
                                  : t.status === 'FAILED'
                                    ? 'st-rejected'
                                    : 'st-cancelled'
                            }`}
                            style={{ fontSize: 9.5, padding: '0 4px' }}
                          >
                            {t.status === 'ACTIVE' ? '运行' : t.status === 'COMPLETED' ? '完成' : t.status === 'FAILED' ? '失败' : '已撤'}
                          </span>
                          {t.status === 'ACTIVE' && (
                            <button
                              className="ctrl-btn danger"
                              style={{ height: 18, padding: '0 4px', fontSize: 9.5 }}
                              onClick={() => onCancelAlgoTask?.(t.task_id)}
                            >
                              撤
                            </button>
                          )}
                        </div>
                      </td>
                      <td style={{ padding: '3px 4px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={t.last_message || t.note}>
                        {t.last_message || t.note}
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 5: PORTFOLIO EQUITY CURVE & EXECUTION ANALYTICS (业绩复盘) */}
      {tab === 'analytics' && account && (() => {
        const pts = account.equity_curve && account.equity_curve.length > 0
          ? account.equity_curve
          : [{ time_str: '初始', equity: account.initial_cash, pnl_pct: 0 }, { time_str: '当前', equity: account.total_equity, pnl_pct: account.total_pnl_pct }];
        const values = pts.map((p) => p.equity);
        const minV = Math.min(account.initial_cash, ...values);
        const maxV = Math.max(account.initial_cash, ...values);
        const span = Math.max(100, maxV - minV);
        const W = 380;
        const H = 148;
        const pad = 12;
        const xOf = (i: number) => pad + (pts.length <= 1 ? (W - pad * 2) : (i / (pts.length - 1)) * (W - pad * 2));
        const yOf = (v: number) => pad + ((maxV - v) / span) * (H - pad * 2);
        const pathD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.equity).toFixed(1)}`).join(' ');
        const areaD = `${pathD} L${xOf(pts.length - 1).toFixed(1)},${H - pad} L${xOf(0).toFixed(1)},${H - pad} Z`;
        const baseY = yOf(account.initial_cash);
        const isUp = account.total_pnl >= 0;
        const strokeCol = isUp ? '#ff391a' : '#009c67';

        const exportCsv = () => {
          const header = ['仿真日期', '时间', '标的', '名称', '方向', '角色', '成交价', '股数', '成交额', '手续费', '来源'];
          const rows = fills.map((f) => [
            f.sim_date || '',
            f.time_str,
            f.symbol,
            f.name,
            f.side,
            f.role,
            f.price.toFixed(2),
            String(f.quantity),
            f.amount.toFixed(2),
            f.total_fee.toFixed(2),
            f.source,
          ]);
          const csv = '\uFEFF' + [header, ...rows].map((r) => r.join(',')).join('\n');
          const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `ths_sim_fills_D${account.trading_day}.csv`;
          a.click();
          URL.revokeObjectURL(url);
        };

        return (
          <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
            <div
              style={{
                height: 30,
                padding: '0 8px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 4,
                borderBottom: '1px solid #eeeeee',
                background: '#fafafa',
                flexShrink: 0,
              }}
            >
              <div style={{ display: 'flex', gap: 4, alignItems: 'center', flexWrap: 'nowrap' }}>
                <button
                  className={`fin-seg-btn ${analyticsSubTab === 'overview' ? 'active' : ''}`}
                  style={{ whiteSpace: 'nowrap', padding: '2px 7px' }}
                  onClick={() => setAnalyticsSubTab('overview')}
                >
                  净值概览
                </button>
                <button
                  className={`fin-seg-btn ${analyticsSubTab === 'journal' ? 'active' : ''}`}
                  style={{ whiteSpace: 'nowrap', padding: '2px 7px' }}
                  onClick={() => setAnalyticsSubTab('journal')}
                >
                  个股复盘
                </button>
                <button
                  className={`fin-seg-btn ${analyticsSubTab === 'tca' ? 'active' : ''}`}
                  style={{ whiteSpace: 'nowrap', padding: '2px 7px' }}
                  onClick={() => setAnalyticsSubTab('tca')}
                >
                  TCA归因
                </button>
                <button
                  className={`fin-seg-btn ${analyticsSubTab === 'attribution' ? 'active' : ''}`}
                  style={{ whiteSpace: 'nowrap', padding: '2px 7px' }}
                  onClick={() => setAnalyticsSubTab('attribution')}
                >
                  组合敞口
                </button>
              </div>
              <span className="muted mono" style={{ fontSize: 10.5, whiteSpace: 'nowrap', flexShrink: 0 }}>
                D{account.trading_day} · {fills.length}笔
              </span>
            </div>

            {analyticsSubTab === 'overview' && (
              <div style={{ display: 'grid', gridTemplateColumns: '1.15fr 1fr', gap: 10, padding: '8px 12px', flex: 1, minHeight: 0, overflow: 'auto' }}>
                <div style={{ background: '#fafafa', border: '1px solid #eeeeee', borderRadius: 6, padding: '8px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, gap: 6 }}>
                    <b>账户实时净值曲线 (Equity Curve)</b>
                    {(() => {
                      const hPt = eqHoverIdx !== null && pts[eqHoverIdx] ? pts[eqHoverIdx] : null;
                      if (hPt) {
                        const hUp = hPt.pnl_pct >= 0;
                        return (
                          <span className={`mono ${hUp ? 'up' : 'down'}`} style={{ fontWeight: 700, fontSize: 11.5 }}>
                            ⏱ {hPt.time_str} · {fmtMoney(hPt.equity)} ({hUp ? '+' : ''}{hPt.pnl_pct.toFixed(2)}%)
                          </span>
                        );
                      }
                      return (
                        <span className={`mono ${isUp ? 'up' : 'down'}`} style={{ fontWeight: 700 }}>
                          {fmtMoney(account.total_equity)} ({isUp ? '+' : ''}{account.total_pnl_pct.toFixed(2)}%)
                        </span>
                      );
                    })()}
                  </div>
                  <svg
                    viewBox={`0 0 ${W} ${H}`}
                    style={{ width: '100%', height: 132, display: 'block', background: '#fff', borderRadius: 4, border: '1px solid #f0f0f0', cursor: 'crosshair' }}
                    onMouseLeave={() => setEqHoverIdx(null)}
                    onMouseMove={(e) => {
                      if (pts.length <= 1) return;
                      const rect = e.currentTarget.getBoundingClientRect();
                      const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                      const frac = Math.max(0, Math.min(1, (relX - pad) / Math.max(1, W - pad * 2)));
                      const idx = Math.round(frac * (pts.length - 1));
                      setEqHoverIdx(Math.max(0, Math.min(pts.length - 1, idx)));
                    }}
                  >
                    <defs>
                      <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={strokeCol} stopOpacity="0.22" />
                        <stop offset="100%" stopColor={strokeCol} stopOpacity="0.01" />
                      </linearGradient>
                    </defs>
                    <line x1={pad} y1={baseY} x2={W - pad} y2={baseY} stroke="#d0d5dd" strokeDasharray="4 3" strokeWidth="1" />
                    <path d={areaD} fill="url(#eqGrad)" />
                    <path d={pathD} fill="none" stroke={strokeCol} strokeWidth="1.8" />
                    {eqHoverIdx !== null && pts[eqHoverIdx] && (() => {
                      const hx = xOf(eqHoverIdx);
                      const hy = yOf(pts[eqHoverIdx].equity);
                      return (
                        <>
                          <line x1={hx} y1={pad} x2={hx} y2={H - pad} stroke="#8c8c8c" strokeDasharray="3 2" strokeWidth="1" />
                          <circle cx={hx} cy={hy} r="4.5" fill={strokeCol} fillOpacity="0.22" />
                          <circle cx={hx} cy={hy} r="2.6" fill={strokeCol} stroke="#ffffff" strokeWidth="1.2" />
                        </>
                      );
                    })()}
                    <rect x={pad + 1} y={2} width="84" height="13" rx="3" fill="rgba(255,255,255,0.88)" />
                    <text x={pad + 4} y={11.5} fontSize="9.5" fill="#666" fontFamily="Consolas, monospace">高 {fmtMoney(maxV)}</text>
                    <rect x={pad + 1} y={H - 16} width="84" height="13" rx="3" fill="rgba(255,255,255,0.88)" />
                    <text x={pad + 4} y={H - 6.5} fontSize="9.5" fill="#666" fontFamily="Consolas, monospace">低 {fmtMoney(minV)}</text>
                  </svg>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5 }} className="muted mono">
                    <span>起点 {pts[0]?.time_str}</span>
                    <span>采样 {pts.length} 点 · 第 {account.trading_day} 交易日</span>
                    <span>最新 {pts[pts.length - 1]?.time_str}</span>
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 6, justifyContent: 'space-between' }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }} className="mono">
                    <div className="fin-kpi">
                      <span className="fin-k">总盈亏 / 收益率</span>
                      <b className={`fin-v ${isUp ? 'up' : 'down'}`}>
                        {isUp ? '+' : ''}{fmtMoney(account.total_pnl)} ({isUp ? '+' : ''}{account.total_pnl_pct.toFixed(2)}%)
                      </b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">已实现盈亏</span>
                      <b className={`fin-v ${(account.realized_pnl || 0) >= 0 ? 'up' : 'down'}`}>
                        {(account.realized_pnl || 0) >= 0 ? '+' : ''}¥{(account.realized_pnl || 0).toFixed(2)}
                      </b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">平仓胜率 / 笔数</span>
                      <b className="fin-v">{(account.win_rate_pct || 0).toFixed(1)}% ({account.closed_trades || 0}笔)</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">最大回撤 / 盈亏比</span>
                      <b className="fin-v down">-{(account.max_drawdown_pct || 0).toFixed(2)}% / {(account.profit_factor || 0).toFixed(2)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">累计交易费用</span>
                      <b className="fin-v">¥{account.total_fees_paid.toFixed(2)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">累计盘口滑点损耗</span>
                      <b className={`fin-v ${account.total_slippage_cost > 0 ? 'up' : 'down'}`}>
                        ¥{account.total_slippage_cost.toFixed(2)}
                      </b>
                    </div>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <span className="muted" style={{ fontSize: 11 }}>
                      支持一键导出成交明细、FIFO 闭环交易复盘与资金税费流水 CSV
                    </span>
                    <div style={{ display: 'flex', gap: 5 }}>
                      <button className="ctrl-btn" onClick={exportCsv} disabled={fills.length === 0}>
                        <Download size={12} /> 成交 ({fills.length})
                      </button>
                      <a
                        href="/api/v1/account/export/journal.csv"
                        download
                        className="ctrl-btn"
                        style={{ textDecoration: 'none' }}
                        title="下载后端 FIFO 闭环交易回合复盘日志 CSV"
                      >
                        <Download size={12} /> FIFO复盘CSV
                      </a>
                      <a
                        href="/api/v1/account/export/cashflows.csv"
                        download
                        className="ctrl-btn"
                        style={{ textDecoration: 'none' }}
                        title="下载资金与税费流水 CSV"
                      >
                        <Download size={12} /> 流水CSV
                      </a>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {analyticsSubTab === 'journal' && (() => {
              const symMap = new Map<string, {
                symbol: string;
                name: string;
                buyCount: number;
                sellCount: number;
                buyAmt: number;
                buyQty: number;
                sellAmt: number;
                sellQty: number;
                totalFees: number;
                openQty: number;
                unrealizedPnl: number;
                realizedPnl: number;
                closedTrades: number;
                winRate: number | null;
              }>();
              for (const f of fills) {
                let row = symMap.get(f.symbol);
                if (!row) {
                  row = {
                    symbol: f.symbol, name: f.name, buyCount: 0, sellCount: 0,
                    buyAmt: 0, buyQty: 0, sellAmt: 0, sellQty: 0, totalFees: 0,
                    openQty: 0, unrealizedPnl: 0, realizedPnl: 0, closedTrades: 0, winRate: null,
                  };
                  symMap.set(f.symbol, row);
                }
                if (f.side === 'BUY') {
                  row.buyCount += 1;
                  row.buyAmt += f.amount;
                  row.buyQty += f.quantity;
                } else {
                  row.sellCount += 1;
                  row.sellAmt += f.amount;
                  row.sellQty += f.quantity;
                }
                row.totalFees += f.total_fee;
              }
              for (const p of account.positions || []) {
                let row = symMap.get(p.symbol);
                if (!row) {
                  row = {
                    symbol: p.symbol, name: p.name, buyCount: 0, sellCount: 0,
                    buyAmt: 0, buyQty: 0, sellAmt: 0, sellQty: 0, totalFees: 0,
                    openQty: 0, unrealizedPnl: 0, realizedPnl: 0, closedTrades: 0, winRate: null,
                  };
                  symMap.set(p.symbol, row);
                }
                row.openQty = p.total_qty;
                row.unrealizedPnl = p.unrealized_pnl;
              }
              for (const s of journalData?.by_symbol || []) {
                let row = symMap.get(s.symbol);
                if (!row) {
                  row = {
                    symbol: s.symbol, name: s.name, buyCount: 0, sellCount: 0,
                    buyAmt: 0, buyQty: 0, sellAmt: 0, sellQty: 0, totalFees: s.total_fees_rmb,
                    openQty: 0, unrealizedPnl: 0, realizedPnl: 0, closedTrades: 0, winRate: null,
                  };
                  symMap.set(s.symbol, row);
                }
                row.realizedPnl = s.net_pnl_rmb;
                row.closedTrades = s.closed_trades;
                row.winRate = s.win_rate_pct;
              }
              const symRows = Array.from(symMap.values()).sort(
                (a, b) => (b.realizedPnl + b.unrealizedPnl) - (a.realizedPnl + a.unrealizedPnl),
              );
              const jumpKline = (sym: string) => {
                if (onInspectKline) onInspectKline(sym);
                else onSelectSymbol(sym);
              };

              const shortTs = (s: string) => (s.length >= 14 ? s.slice(0, 11) : s.slice(0, 5));

              return (
                <div style={{ padding: '6px 10px', flex: 1, minHeight: 0, overflowY: 'auto', overflowX: 'hidden', display: 'flex', flexDirection: 'column', gap: 7 }} className="mono">
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 5 }}>
                    <div className="fin-kpi" style={{ padding: '4px 6px' }}>
                      <span className="fin-k" style={{ whiteSpace: 'nowrap' }}>FIFO胜率</span>
                      <b className="fin-v" style={{ fontSize: 11.5, whiteSpace: 'nowrap' }}>
                        {(journalData?.win_rate_pct ?? account.win_rate_pct ?? 0).toFixed(1)}% ({journalData?.closed_trades ?? 0}笔)
                      </b>
                    </div>
                    <div className="fin-kpi" style={{ padding: '4px 6px' }}>
                      <span className="fin-k" style={{ whiteSpace: 'nowrap' }}>已实现盈亏</span>
                      <b className={`fin-v ${(journalData?.total_net_pnl_rmb ?? 0) >= 0 ? 'up' : 'down'}`} style={{ fontSize: 11.5, whiteSpace: 'nowrap' }}>
                        {(journalData?.total_net_pnl_rmb ?? 0) >= 0 ? '+' : ''}¥{(journalData?.total_net_pnl_rmb ?? 0).toFixed(2)}
                      </b>
                    </div>
                    <div className="fin-kpi" style={{ padding: '4px 6px' }}>
                      <span className="fin-k" style={{ whiteSpace: 'nowrap' }}>盈亏比/期望</span>
                      <b className="fin-v" style={{ fontSize: 11.5, whiteSpace: 'nowrap' }}>
                        {(journalData?.payoff_ratio ?? 0).toFixed(2)} / ¥{(journalData?.expectancy_rmb ?? 0).toFixed(0)}
                      </b>
                    </div>
                    <div className="fin-kpi" style={{ padding: '4px 6px' }}>
                      <span className="fin-k" style={{ whiteSpace: 'nowrap' }}>连胜 / 连亏</span>
                      <b className="fin-v" style={{ fontSize: 11.5, whiteSpace: 'nowrap' }}>
                        <span className="up">{journalData?.max_consecutive_wins ?? 0}胜</span> / <span className="down">{journalData?.max_consecutive_losses ?? 0}亏</span>
                      </b>
                    </div>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div>
                      <div style={{ fontSize: 10.5, fontWeight: 700, color: '#555', marginBottom: 3 }}>
                        📊 个股盈亏归因（含已实现 + 持仓浮盈）
                      </div>
                      <table className="data-table" style={{ fontSize: 10.5, tableLayout: 'fixed', width: '100%' }}>
                        <colgroup>
                          <col style={{ width: 66 }} />
                          <col style={{ width: 48 }} />
                          <col style={{ width: 112 }} />
                          <col style={{ width: 72 }} />
                          <col style={{ width: 82 }} />
                          <col style={{ width: 52 }} />
                        </colgroup>
                        <thead>
                          <tr>
                            <th style={{ padding: '3px 4px' }}>标的</th>
                            <th style={{ padding: '3px 3px' }}>买/卖</th>
                            <th style={{ padding: '3px 3px' }}>买均→卖均</th>
                            <th style={{ padding: '3px 3px' }}>已实现</th>
                            <th style={{ padding: '3px 3px' }}>净盈亏</th>
                            <th style={{ padding: '3px 4px', textAlign: 'right' }}>复盘</th>
                          </tr>
                        </thead>
                        <tbody>
                          {symRows.length === 0 ? (
                            <tr><td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 10 }}>暂无交易或持仓，下单成交后自动汇总个股盈亏归因</td></tr>
                          ) : (
                            symRows.map((r) => {
                              const avgB = r.buyQty > 0 ? r.buyAmt / r.buyQty : 0;
                              const avgS = r.sellQty > 0 ? r.sellAmt / r.sellQty : 0;
                              const totPnl = r.realizedPnl + r.unrealizedPnl;
                              return (
                                <tr key={r.symbol}>
                                  <td style={{ fontWeight: 600, padding: '4px 5px', whiteSpace: 'nowrap' }} title={`${r.name} ${r.symbol}`}>
                                    {r.name}
                                  </td>
                                  <td style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>
                                    <span className="up">{r.buyCount}B</span>/<span className="down">{r.sellCount}S</span>
                                  </td>
                                  <td className="muted" style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>
                                    {avgB > 0 ? avgB.toFixed(2) : '--'}→{avgS > 0 ? avgS.toFixed(2) : '--'}
                                  </td>
                                  <td className={r.realizedPnl >= 0 ? 'up' : 'down'} style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>
                                    {r.closedTrades > 0 ? `${r.realizedPnl >= 0 ? '+' : ''}¥${r.realizedPnl.toFixed(1)}` : '--'}
                                  </td>
                                  <td className={totPnl >= 0 ? 'up' : 'down'} style={{ fontWeight: 700, padding: '4px 4px', whiteSpace: 'nowrap' }}>
                                    {totPnl >= 0 ? '+' : ''}¥{totPnl.toFixed(2)}
                                  </td>
                                  <td style={{ padding: '3px 4px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                    <button
                                      className="ctrl-btn"
                                      style={{ height: 20, fontSize: 10.5, padding: '0 6px', whiteSpace: 'nowrap' }}
                                      onClick={() => jumpKline(r.symbol)}
                                      title="跳转该股日K查看红B/蓝S买卖打点"
                                    >
                                      看日K
                                    </button>
                                  </td>
                                </tr>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                    </div>

                    <div>
                      <div style={{ fontSize: 10.5, fontWeight: 700, color: '#555', marginBottom: 3 }}>
                        📋 FIFO 闭环交易回合明细（点击直达日K复盘）
                      </div>
                      <table className="data-table" style={{ fontSize: 10.5, tableLayout: 'fixed', width: '100%' }}>
                        <colgroup>
                          <col style={{ width: 102 }} />
                          <col style={{ width: 64 }} />
                          <col style={{ width: 52 }} />
                          <col style={{ width: 104 }} />
                          <col />
                        </colgroup>
                        <thead>
                          <tr>
                            <th style={{ padding: '3px 4px' }}>开→平时间</th>
                            <th style={{ padding: '3px 3px' }}>标的</th>
                            <th style={{ padding: '3px 3px' }}>股/手</th>
                            <th style={{ padding: '3px 3px' }}>买→卖价</th>
                            <th style={{ padding: '3px 4px', textAlign: 'right' }}>净盈亏/率</th>
                          </tr>
                        </thead>
                        <tbody>
                          {!journalData || journalData.trades.length === 0 ? (
                            <tr><td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 10 }}>暂无已平仓 FIFO 回合（买入并次日卖出后自动生成）</td></tr>
                          ) : (
                            journalData.trades.slice(0, 12).map((t) => (
                              <tr key={t.trade_no} onClick={() => jumpKline(t.symbol)} style={{ cursor: 'pointer' }} title={`${t.entry_time} → ${t.exit_time}`}>
                                <td className="muted" style={{ fontSize: 10, padding: '4px 5px', whiteSpace: 'nowrap' }}>
                                  {shortTs(t.entry_time)}→{shortTs(t.exit_time)}
                                </td>
                                <td style={{ fontWeight: 600, padding: '4px 4px', whiteSpace: 'nowrap' }}>{t.name}</td>
                                <td style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>
                                  {t.quantity % 100 !== 0 || t.symbol.startsWith('sh688') || t.symbol.startsWith('sh689')
                                    ? `${t.quantity}股`
                                    : `${Math.max(1, Math.round(t.quantity / 100))}手`}
                                </td>
                                <td style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>{t.entry_price.toFixed(2)}→{t.exit_price.toFixed(2)}</td>
                                <td className={t.net_pnl_rmb >= 0 ? 'up' : 'down'} style={{ fontWeight: 700, padding: '4px 4px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                                  {t.net_pnl_rmb >= 0 ? '+' : ''}¥{t.net_pnl_rmb.toFixed(1)} ({t.net_return_pct >= 0 ? '+' : ''}{t.net_return_pct.toFixed(1)}%)
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              );
            })()}

            {analyticsSubTab === 'tca' && (
              <div style={{ padding: '8px 12px', flex: 1, minHeight: 0, overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }} className="mono">
                {!execQuality ? (
                  <div className="muted" style={{ textAlign: 'center', padding: 24 }}>正在加载机构级 TCA 执行质量报告...</div>
                ) : (
                  <>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(105px, 1fr))', gap: 5 }}>
                      <div className="fin-kpi">
                        <span className="fin-k">TCA 综合评分</span>
                        <b className="fin-v" style={{ color: execQuality.overall_score >= 80 ? '#009c67' : execQuality.overall_score >= 60 ? '#d95a00' : '#ff2436' }}>
                          {execQuality.overall_score.toFixed(1)} / 100
                        </b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">滑点 / 费用拖累</span>
                        <b className="fin-v">{execQuality.weighted_slippage_bps >= 0 ? '+' : ''}{execQuality.weighted_slippage_bps.toFixed(1)} / {execQuality.fee_drag_bps.toFixed(1)}bp</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">Maker 被动占比</span>
                        <b className="fin-v" style={{ color: '#1677ff' }}>{execQuality.maker_fill_ratio_pct.toFixed(1)}%</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">价格改善节省</span>
                        <b className="fin-v up">¥{execQuality.price_improvement_rmb.toFixed(2)}</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">成交额 / 单数</span>
                        <b className="fin-v">{fmtMoney(execQuality.total_notional_rmb)} ({execQuality.total_filled_orders})</b>
                      </div>
                    </div>
                    {execQuality.diagnostics.length > 0 && (
                      <div style={{ fontSize: 11, color: '#555', background: '#f6ffed', border: '1px solid #b7eb8f', borderRadius: 4, padding: '5px 8px' }}>
                        {execQuality.diagnostics.join(' · ')}
                      </div>
                    )}
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>盘股分层</th>
                            <th>单数</th>
                            <th>成交额</th>
                            <th>均滑点</th>
                            <th>Maker%</th>
                          </tr>
                        </thead>
                        <tbody>
                          {execQuality.by_cap_tier.length === 0 ? (
                            <tr><td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 12 }}>暂无成交样本</td></tr>
                          ) : (
                            execQuality.by_cap_tier.map((r) => {
                              const tierCn: Record<string, string> = { MEGA: '大盘', MID: '中盘', SMALL: '小盘', MICRO: '微盘' };
                              return (
                                <tr key={r.bucket}>
                                  <td><b>{tierCn[r.bucket] || r.bucket}</b></td>
                                  <td>{r.orders_count}</td>
                                  <td>{fmtMoney(r.filled_notional_rmb)}</td>
                                  <td className={r.avg_slippage_bps > 15 ? 'up' : 'down'}>{r.avg_slippage_bps >= 0 ? '+' : ''}{r.avg_slippage_bps.toFixed(1)}bp</td>
                                  <td>{r.maker_ratio_pct.toFixed(0)}%</td>
                                </tr>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>委托方式</th>
                            <th>单数</th>
                            <th>成交额</th>
                            <th>均滑点</th>
                            <th>手续费</th>
                          </tr>
                        </thead>
                        <tbody>
                          {execQuality.by_order_type.length === 0 ? (
                            <tr><td colSpan={5} className="muted" style={{ textAlign: 'center', padding: 12 }}>暂无成交样本</td></tr>
                          ) : (
                            execQuality.by_order_type.map((r) => {
                              const ordCn: Record<string, string> = {
                                LIMIT: '普通限价',
                                ICEBERG: '冰山隐藏',
                                BEST_5_IOC: '五档即成剩撤',
                                BEST_5_LIMIT: '五档转限价',
                                MARKET_IOC: '市价全扫',
                                LIMIT_IOC: '限价IOC',
                                LIMIT_FOK: '全成或撤FOK',
                              };
                              return (
                                <tr key={r.bucket}>
                                  <td><b>{ordCn[r.bucket] || r.bucket}</b></td>
                                  <td>{r.orders_count}</td>
                                  <td>{fmtMoney(r.filled_notional_rmb)}</td>
                                  <td className={r.avg_slippage_bps > 15 ? 'up' : 'down'}>{r.avg_slippage_bps >= 0 ? '+' : ''}{r.avg_slippage_bps.toFixed(1)}bp</td>
                                  <td>¥{r.total_fee_rmb.toFixed(1)}</td>
                                </tr>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </div>
            )}

            {analyticsSubTab === 'attribution' && (
              <div style={{ padding: '8px 12px', flex: 1, minHeight: 0, overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }} className="mono">
                {!portAttr ? (
                  <div className="muted" style={{ textAlign: 'center', padding: 24 }}>正在加载组合敞口与流动性归因...</div>
                ) : (
                  <>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(105px, 1fr))', gap: 5 }}>
                      <div className="fin-kpi">
                        <span className="fin-k">总/净敞口占比</span>
                        <b className="fin-v">{portAttr.gross_exposure_pct.toFixed(1)}% / {portAttr.net_exposure_pct.toFixed(1)}%</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">现金仓位占比</span>
                        <b className="fin-v">{portAttr.cash_weight_pct.toFixed(1)}%</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">T+1 锁仓占比</span>
                        <b className="fin-v" style={{ color: portAttr.t1_locked_weight_pct >= 50 ? '#d95a00' : '#333' }}>
                          {portAttr.t1_locked_weight_pct.toFixed(1)}%
                        </b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">10%ADV 变现天数</span>
                        <b className="fin-v">{portAttr.weighted_days_to_liquidate.toFixed(2)} 天</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">集中度 · HHI</span>
                        <b
                          className="fin-v"
                          style={{
                            fontSize: 11,
                            color:
                              portAttr.diversification_grade === '轻仓试水'
                                ? '#1677ff'
                                : (portAttr.effective_positions ?? 0) >= 3
                                  ? '#009c67'
                                  : (portAttr.effective_positions ?? 0) >= 1.8
                                    ? '#d95a00'
                                    : (portAttr.effective_positions ?? 0) > 0
                                      ? '#cf1322'
                                      : '#666',
                          }}
                        >
                          {portAttr.diversification_grade || '空仓'}
                          {(portAttr.effective_positions ?? 0) > 0
                            ? ` · ${(portAttr.effective_positions ?? 0).toFixed(1)}只`
                            : ''}
                        </b>
                      </div>
                    </div>

                    {/* Visual Stacked Capital & Sector / Cap-Tier Exposure Allocation Bar */}
                    {(() => {
                      const SEC_PALETTE = ['#ff4d4f', '#1677ff', '#722ed1', '#fa8c16', '#13c2c2', '#eb2f96'];
                      const TIER_COLORS: Record<string, string> = {
                        MEGA: '#1677ff',
                        MID: '#722ed1',
                        SMALL: '#fa8c16',
                        MICRO: '#ff4d4f',
                      };
                      const TIER_CN: Record<string, string> = {
                        MEGA: '大盘',
                        MID: '中盘',
                        SMALL: '小盘',
                        MICRO: '微盘',
                      };
                      const cashSeg = Math.max(0, portAttr.cash_weight_pct);
                      const secSegs = portAttr.sector_exposures.slice(0, 6).map((s, idx) => ({
                        label: s.label,
                        pct: Math.max(0, s.weight_pct),
                        color: SEC_PALETTE[idx % SEC_PALETTE.length],
                        pnl: s.unrealized_pnl_rmb,
                      }));
                      const totalAlloc = Math.max(100, cashSeg + secSegs.reduce((a, b) => a + b.pct, 0));
                      return (
                        <div style={{ display: 'grid', gridTemplateColumns: '1.45fr 1fr', gap: 8 }}>
                          <div style={{ border: '1px solid #eceef2', borderRadius: 6, padding: '6px 8px', background: '#fafbfc' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10.5, marginBottom: 4 }}>
                              <b style={{ color: '#333' }}>🧩 资金与行业敞口分布</b>
                              <span className="muted">现金 {cashSeg.toFixed(1)}% · 持仓 {portAttr.gross_exposure_pct.toFixed(1)}%</span>
                            </div>
                            <div style={{ display: 'flex', height: 10, borderRadius: 5, overflow: 'hidden', background: '#e5e7eb', gap: 1 }}>
                              {secSegs.map((s) => (
                                <div
                                  key={s.label}
                                  title={`${s.label}: ${s.pct.toFixed(1)}% (浮盈 ${s.pnl >= 0 ? '+' : ''}¥${s.pnl.toFixed(0)})`}
                                  style={{ width: `${(s.pct / totalAlloc) * 100}%`, background: s.color, minWidth: s.pct > 0 ? 3 : 0 }}
                                />
                              ))}
                              {cashSeg > 0 && (
                                <div
                                  title={`可用/冻结现金: ${cashSeg.toFixed(1)}%`}
                                  style={{ width: `${(cashSeg / totalAlloc) * 100}%`, background: '#cbd5e1', minWidth: 3 }}
                                />
                              )}
                            </div>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 5, fontSize: 10 }}>
                              {secSegs.map((s) => (
                                <span key={s.label} style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: '#374151' }}>
                                  <span style={{ width: 7, height: 7, borderRadius: 2, background: s.color, display: 'inline-block' }} />
                                  {s.label} <b>{s.pct.toFixed(1)}%</b>
                                </span>
                              ))}
                              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: '#64748b' }}>
                                <span style={{ width: 7, height: 7, borderRadius: 2, background: '#cbd5e1', display: 'inline-block' }} />
                                现金 <b>{cashSeg.toFixed(1)}%</b>
                              </span>
                            </div>
                          </div>

                          <div style={{ border: '1px solid #eceef2', borderRadius: 6, padding: '6px 8px', background: '#fafbfc' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10.5, marginBottom: 4 }}>
                              <b style={{ color: '#333' }}>🏛️ 盘股分层流动性结构</b>
                              <span className="muted">T+1锁仓 {portAttr.t1_locked_weight_pct.toFixed(0)}%</span>
                            </div>
                            {portAttr.cap_tier_exposures.length === 0 ? (
                              <div className="muted" style={{ fontSize: 10.5, paddingTop: 4 }}>当前空仓（100% 现金高流动性）</div>
                            ) : (
                              <>
                                <div style={{ display: 'flex', height: 10, borderRadius: 5, overflow: 'hidden', background: '#e5e7eb', gap: 1 }}>
                                  {portAttr.cap_tier_exposures.map((t) => {
                                    const totT = Math.max(1, portAttr.cap_tier_exposures.reduce((a, b) => a + b.weight_pct, 0));
                                    return (
                                      <div
                                        key={t.label}
                                        title={`${TIER_CN[t.label] || t.label}: ${t.weight_pct.toFixed(1)}% (${t.count}只)`}
                                        style={{
                                          width: `${(t.weight_pct / totT) * 100}%`,
                                          background: TIER_COLORS[t.label] || '#64748b',
                                          minWidth: t.weight_pct > 0 ? 4 : 0,
                                        }}
                                      />
                                    );
                                  })}
                                </div>
                                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 5, fontSize: 10 }}>
                                  {portAttr.cap_tier_exposures.map((t) => (
                                    <span key={t.label} style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: '#374151' }}>
                                      <span style={{ width: 7, height: 7, borderRadius: 2, background: TIER_COLORS[t.label] || '#64748b', display: 'inline-block' }} />
                                      {TIER_CN[t.label] || t.label} <b>{t.weight_pct.toFixed(1)}%</b>
                                    </span>
                                  ))}
                                </div>
                              </>
                            )}
                          </div>
                        </div>
                      );
                    })()}
                    {portAttr.risk_warnings.length > 0 && (
                      <div style={{ fontSize: 11, color: '#cf1322', background: '#fff1f0', border: '1px solid #ffa39e', borderRadius: 4, padding: '5px 8px' }}>
                        ⚠ {portAttr.risk_warnings.join(' · ')}
                      </div>
                    )}
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>持仓标的</th>
                          <th>行业/分层</th>
                          <th>仓位%</th>
                          <th>T+1锁%</th>
                          <th>10%ADV变现</th>
                          <th>估算退出冲击</th>
                          <th>筹码压/情绪</th>
                        </tr>
                      </thead>
                      <tbody>
                        {portAttr.positions_health.length === 0 ? (
                          <tr><td colSpan={7} className="muted" style={{ textAlign: 'center', padding: 14 }}>当前空仓，建仓后自动计算单票流动性与变现冲击</td></tr>
                        ) : (
                          portAttr.positions_health.map((ph) => {
                            const tierCn: Record<string, string> = { MEGA: '大盘', MID: '中盘', SMALL: '小盘', MICRO: '微盘' };
                            return (
                              <tr key={`${ph.symbol}-${ph.side}`} onClick={() => onSelectSymbol(ph.symbol)} style={{ cursor: 'pointer' }}>
                                <td><b>{ph.name}</b> <span className="muted">{ph.side === 'SHORT' ? '空' : '多'}</span></td>
                                <td>{ph.sector} · {tierCn[ph.cap_tier] || ph.cap_tier}</td>
                                <td>{ph.weight_pct.toFixed(1)}%</td>
                                <td>{ph.t1_locked_pct.toFixed(0)}%</td>
                                <td>{ph.days_to_liquidate_10pct_adv.toFixed(2)}天</td>
                                <td className={ph.est_exit_impact_pct >= 1.0 ? 'up' : 'down'}>{ph.est_exit_impact_pct.toFixed(2)}%</td>
                                <td>压{ph.overhead_chip_pressure.toFixed(2)} · 热度{ph.attention_score.toFixed(0)}</td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </>
                )}
              </div>
            )}
          </div>
        );
      })()}

      {/* TAB 6: MULTI-STRATEGY AI BOT ARENA & MODEL API CONSOLE */}
      {tab === 'model' && (
        <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
          <div
            style={{
              height: 32,
              padding: '0 8px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 6,
              borderBottom: '1px solid #eeeeee',
              background: '#fafafa',
              fontSize: 11,
              overflowX: 'auto',
            }}
          >
            <div style={{ display: 'flex', gap: 3, flexShrink: 0, alignItems: 'center' }}>
              <button
                className={`fin-seg-btn ${modelSubTab === 'arena' ? 'active' : ''}`}
                onClick={() => setModelSubTab('arena')}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 3, whiteSpace: 'nowrap', flexShrink: 0, padding: '2px 6px' }}
              >
                <Swords size={11} /> 多策略竞技
              </button>
              <button
                className={`fin-seg-btn ${modelSubTab === 'curve' ? 'active' : ''}`}
                onClick={() => setModelSubTab('curve')}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 3, whiteSpace: 'nowrap', flexShrink: 0, padding: '2px 6px' }}
              >
                <LineChart size={11} /> 净值曲线
              </button>
              <button
                className={`fin-seg-btn ${modelSubTab === 'logs' ? 'active' : ''}`}
                onClick={() => setModelSubTab('logs')}
                style={{ whiteSpace: 'nowrap', flexShrink: 0, padding: '2px 6px' }}
              >
                日志 ({modelLogs.length})
              </button>
              <button
                className={`fin-seg-btn ${modelSubTab === 'code' ? 'active' : ''}`}
                onClick={() => setModelSubTab('code')}
                style={{ whiteSpace: 'nowrap', flexShrink: 0, padding: '2px 6px' }}
              >
                API接入
              </button>
            </div>
            <div style={{ display: 'flex', gap: 4, alignItems: 'center', flexShrink: 0 }}>
              {modelSubTab === 'arena' || modelSubTab === 'curve' ? (
                <>
                  <button
                    className={`ctrl-btn ${arena?.any_enabled ? 'danger' : 'success'}`}
                    style={{ height: 22, fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap' }}
                    onClick={() =>
                      onToggleArenaBot
                        ? onToggleArenaBot('all', !arena?.any_enabled)
                        : onToggleDemoBot(!demoBotEnabled)
                    }
                  >
                    {arena?.any_enabled ? <Square size={10} /> : <Play size={10} />}
                    {arena?.any_enabled ? '全停' : '全员开战'}
                  </button>
                  {onStepArena && (
                    <button
                      className="ctrl-btn"
                      style={{ height: 22, fontSize: 11, whiteSpace: 'nowrap' }}
                      onClick={onStepArena}
                      title="立即让已启用的 AI 机器人执行一轮真实盘口撮合决策"
                    >
                      <Zap size={10} /> 单步
                    </button>
                  )}
                  {onResetArena && (
                    <button
                      className="ctrl-btn"
                      style={{ height: 22, fontSize: 11, whiteSpace: 'nowrap' }}
                      onClick={onResetArena}
                      title="重置 6 大 AI 策略独立模拟账本至 ¥100万"
                    >
                      <RotateCcw size={10} /> 重置
                    </button>
                  )}
                </>
              ) : (
                <a href="/docs" target="_blank" rel="noreferrer" className="ctrl-btn gold-btn" style={{ textDecoration: 'none', height: 22, fontSize: 11, whiteSpace: 'nowrap' }}>
                  Swagger <ExternalLink size={10} />
                </a>
              )}
            </div>
          </div>

          {modelSubTab === 'arena' && (
            <div className="blotter-scroll">
              <table className="data-table mono" style={{ tableLayout: 'fixed', width: '100%', fontSize: 11 }}>
                <colgroup>
                  <col style={{ width: 20 }} />
                  <col style={{ width: 96 }} />
                  <col style={{ width: 102 }} />
                  <col style={{ width: 62 }} />
                  <col style={{ width: 74 }} />
                  <col style={{ width: 64 }} />
                  <col style={{ width: 106 }} />
                  <col />
                </colgroup>
                <thead>
                  <tr>
                    <th style={{ padding: '4px 3px' }}>#</th>
                    <th style={{ padding: '4px 4px' }}>策略 / 选手</th>
                    <th style={{ padding: '4px 4px' }}>开关 / 参数</th>
                    <th style={{ padding: '4px 4px' }}>总资产</th>
                    <th style={{ padding: '4px 4px' }}>收益率</th>
                    <th style={{ padding: '4px 4px' }}>成交/滑点</th>
                    <th style={{ padding: '4px 4px' }}>持仓</th>
                    <th style={{ padding: '4px 4px' }}>实时信号</th>
                  </tr>
                </thead>
                <tbody>
                  {(arena?.bots || []).length === 0 ? (
                    <tr>
                      <td colSpan={8} style={{ textAlign: 'center', padding: 20, color: '#999' }}>
                        正在加载多策略 AI 竞技场排行榜...
                      </td>
                    </tr>
                  ) : (() => {
                    const botsList = arena?.bots || [];
                    const maxAbsPnl = Math.max(0.25, ...botsList.map((x) => Math.abs(x.total_pnl_pct || 0)));
                    return botsList.map((b, idx) => {
                      const pnlCls = b.total_pnl > 0 ? 'up' : b.total_pnl < 0 ? 'down' : 'flat';
                      const barPct = Math.min(100, (Math.abs(b.total_pnl_pct || 0) / maxAbsPnl) * 100);
                      return (
                        <tr
                          key={b.bot_id}
                          style={b.is_human ? { background: '#f8fbff' } : undefined}
                        >
                          <td style={{ padding: '3px 3px', fontWeight: 700, color: idx === 0 ? '#ff391a' : '#666' }}>
                            {idx + 1}
                          </td>
                          <td style={{ padding: '3px 4px', overflow: 'hidden' }} title={`${b.style_tag} · ${b.description}`}>
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 1, lineHeight: 1.15 }}>
                              <b style={{ color: b.is_human ? '#1677ff' : '#222', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                {b.is_human ? '👤' : '🤖'}
                                {b.name}
                              </b>
                              <span style={{ fontSize: 9.5, color: '#7a8494', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.style_tag}</span>
                            </div>
                          </td>
                          <td style={{ padding: '3px 4px' }}>
                            {b.is_human ? (
                              <span className="tag-mini tag-up">基准</span>
                            ) : (
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}>
                                <button
                                  className={`ctrl-btn ${b.enabled ? 'danger' : 'success'}`}
                                  style={{ height: 19, padding: '0 4px', fontSize: 10 }}
                                  onClick={() => onToggleArenaBot?.(b.bot_id, !b.enabled)}
                                >
                                  {b.enabled ? '停' : '启'}
                                </button>
                                {onConfigureArenaBot && (
                                  <>
                                    <button
                                      className="ctrl-btn"
                                      style={{ height: 19, padding: '0 3px', fontSize: 9.5 }}
                                      title="点击切换下注激进度与交易频率：保守 0.5x → 均衡 1.0x → 激进 1.8x"
                                      onClick={() => {
                                        const cur = b.aggressiveness ?? 1.0;
                                        const nxt = cur < 0.8 ? 1.0 : cur < 1.5 ? 1.8 : 0.5;
                                        onConfigureArenaBot(b.bot_id, { aggressiveness: nxt });
                                      }}
                                    >
                                      {(b.aggressiveness ?? 1.0).toFixed(1)}x
                                    </button>
                                    <button
                                      className="ctrl-btn"
                                      style={{
                                        height: 19,
                                        padding: '0 3px',
                                        fontSize: 9.5,
                                        color: b.focus_symbol ? '#1677ff' : '#666',
                                        borderColor: b.focus_symbol ? '#91caff' : undefined,
                                      }}
                                      title={
                                        b.focus_symbol
                                          ? `已锁定 ${b.focus_symbol}，点击恢复全市场自动扫描`
                                          : `点击锁定当前标的 ${activeSymbol}`
                                      }
                                      onClick={() =>
                                        onConfigureArenaBot(b.bot_id, {
                                          focus_symbol: b.focus_symbol ? '' : activeSymbol,
                                        })
                                      }
                                    >
                                      {b.focus_symbol ? b.focus_symbol.slice(2) : '全池'}
                                    </button>
                                  </>
                                )}
                              </div>
                            )}
                          </td>
                          <td style={{ padding: '3px 4px', fontWeight: 700, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {fmtMoney(b.total_equity)}
                          </td>
                          <td
                            style={{ padding: '3px 4px', whiteSpace: 'nowrap' }}
                            title={`总盈亏 ${b.total_pnl >= 0 ? '+' : ''}¥${b.total_pnl.toFixed(0)} · 最大回撤 -${(b.max_drawdown_pct || 0).toFixed(2)}%`}
                          >
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                              <span className={pnlCls} style={{ fontWeight: 700, lineHeight: 1.1 }}>
                                {b.total_pnl_pct >= 0 ? '+' : ''}
                                {b.total_pnl_pct.toFixed(2)}%
                                {(b.max_drawdown_pct || 0) >= 0.1 && (
                                  <span style={{ fontSize: 9, color: '#8c96a5', fontWeight: 500, marginLeft: 2 }}>
                                    撤{(b.max_drawdown_pct || 0).toFixed(1)}
                                  </span>
                                )}
                              </span>
                              <div style={{ width: 52, height: 3, background: '#eef1f6', borderRadius: 2, overflow: 'hidden' }}>
                                <div
                                  style={{
                                    width: `${Math.max(b.total_pnl_pct !== 0 ? 8 : 0, barPct)}%`,
                                    height: '100%',
                                    background: b.total_pnl_pct >= 0 ? '#ff2436' : '#009c67',
                                    borderRadius: 2,
                                  }}
                                />
                              </div>
                            </div>
                          </td>
                          <td style={{ padding: '3px 4px', whiteSpace: 'nowrap', lineHeight: 1.15 }} title={`成交 ${b.trade_count}笔 · 胜率 ${b.win_rate_pct.toFixed(0)}% · 平均滑点 ${b.avg_slippage_bps.toFixed(1)}bp`}>
                            <div>{b.trade_count}笔·{b.win_rate_pct.toFixed(0)}%</div>
                            <div className={b.avg_slippage_bps > 0 ? 'up' : b.avg_slippage_bps < 0 ? 'down' : 'muted'} style={{ fontSize: 9.5 }}>
                              {b.trade_count > 0 ? `${b.avg_slippage_bps >= 0 ? '+' : ''}${b.avg_slippage_bps.toFixed(1)}bp` : '--'}
                            </div>
                          </td>
                          <td style={{ padding: '3px 4px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={b.holdings_summary}>
                            {b.holdings_summary}
                          </td>
                          <td style={{ padding: '3px 4px', overflow: 'hidden', textOverflow: 'ellipsis', color: '#555', whiteSpace: 'nowrap' }} title={b.last_signal}>
                            {b.last_signal}
                          </td>
                        </tr>
                      );
                    });
                  })()}
                </tbody>
              </table>
            </div>
          )}

          {modelSubTab === 'curve' && (() => {
            const pts = arenaHistory?.points || [];
            const bots = arena?.bots || [];
            const palette: Record<string, string> = {
              human: '#1677ff',
              mainforce_shadow: '#fa541c',
              hot_board_relay: '#ff2436',
              hotmoney_mom: '#eb2f96',
              microprice_mm: '#722ed1',
              lob_mm: '#13c2c2',
              value_meanrev: '#009c67',
            };
            const W = 560;
            const H = 148;
            const padX = 20;
            const padY = 14;
            const allPcts = pts.flatMap((p) => Object.values(p.pnl_pcts || {}));
            const maxP = Math.max(0.5, ...(allPcts.length ? allPcts : [0.5]));
            const minP = Math.min(-0.5, ...(allPcts.length ? allPcts : [-0.5]));
            const span = Math.max(0.2, maxP - minP);
            const xOf = (i: number) =>
              padX + (pts.length <= 1 ? W - padX * 2 : (i / (pts.length - 1)) * (W - padX * 2));
            const yOf = (v: number) => padY + ((maxP - v) / span) * (H - padY * 2);
            const zeroY = yOf(0);
            const activeHoverIdx =
              curveHoverIdx !== null && pts.length > 0
                ? Math.max(0, Math.min(pts.length - 1, curveHoverIdx))
                : null;
            const hoverPt = activeHoverIdx !== null ? pts[activeHoverIdx] : null;
            return (
              <div style={{ padding: '6px 10px', flex: 1, minHeight: 0, overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', fontSize: 11 }} className="mono">
                  {hoverPt && (
                    <span
                      style={{
                        padding: '0 6px',
                        borderRadius: 4,
                        background: '#e6f4ff',
                        border: '1px solid #91caff',
                        color: '#0958d9',
                        fontWeight: 700,
                        fontSize: 10.5,
                      }}
                    >
                      ⏱ {hoverPt.time_str}
                    </span>
                  )}
                  {bots.map((b) => {
                    const col = palette[b.bot_id] || '#555';
                    const val = hoverPt ? (hoverPt.pnl_pcts?.[b.bot_id] ?? 0) : b.total_pnl_pct;
                    return (
                      <span key={b.bot_id} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <i style={{ width: 9, height: 3, borderRadius: 2, background: col, display: 'inline-block' }} />
                        <b style={{ color: b.is_human ? '#1677ff' : '#333' }}>{b.name}</b>
                        <span className={val >= 0 ? 'up' : 'down'}>
                          {val >= 0 ? '+' : ''}{val.toFixed(2)}%
                        </span>
                      </span>
                    );
                  })}
                </div>
                {pts.length === 0 ? (
                  <div className="muted" style={{ textAlign: 'center', padding: 28, fontSize: 12 }}>
                    暂无竞技场历史采样，请点击「全员开战」「单步决策」或「切次日/+5日」生成人机对比净值曲线
                  </div>
                ) : (
                  <svg
                    viewBox={`0 0 ${W} ${H}`}
                    style={{ width: '100%', height: 148, background: '#fff', border: '1px solid #eeeeee', borderRadius: 4, cursor: 'crosshair' }}
                    onMouseMove={(e) => {
                      if (pts.length === 0) return;
                      const rect = e.currentTarget.getBoundingClientRect();
                      const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                      const frac = Math.max(0, Math.min(1, (relX - padX) / Math.max(1, W - padX * 2)));
                      const idx = pts.length <= 1 ? 0 : Math.round(frac * (pts.length - 1));
                      setCurveHoverIdx(idx);
                    }}
                    onMouseLeave={() => setCurveHoverIdx(null)}
                  >
                    <line x1={padX} y1={zeroY} x2={W - padX} y2={zeroY} stroke="#d9d9d9" strokeDasharray="4 3" strokeWidth="1" />
                    {bots.map((b) => {
                      const col = palette[b.bot_id] || '#666';
                      const d = pts
                        .map((pt, i) => {
                          const v = pt.pnl_pcts?.[b.bot_id] ?? 0;
                          return `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`;
                        })
                        .join(' ');
                      return (
                        <path
                          key={b.bot_id}
                          d={d}
                          fill="none"
                          stroke={col}
                          strokeWidth={b.is_human ? 2.4 : 1.5}
                          strokeDasharray={b.is_human ? undefined : b.enabled ? undefined : '3 2'}
                          opacity={b.is_human || b.enabled ? 0.95 : 0.45}
                        />
                      );
                    })}
                    {activeHoverIdx !== null && hoverPt && (
                      <g>
                        <line
                          x1={xOf(activeHoverIdx)}
                          y1={padY}
                          x2={xOf(activeHoverIdx)}
                          y2={H - padY}
                          stroke="#1677ff"
                          strokeDasharray="3 2"
                          strokeWidth="1"
                          opacity="0.7"
                        />
                        {bots.map((b) => {
                          const col = palette[b.bot_id] || '#666';
                          const v = hoverPt.pnl_pcts?.[b.bot_id] ?? 0;
                          return (
                            <circle
                              key={`dot-${b.bot_id}`}
                              cx={xOf(activeHoverIdx)}
                              cy={yOf(v)}
                              r={b.is_human ? 3.5 : 2.6}
                              fill="#ffffff"
                              stroke={col}
                              strokeWidth="1.8"
                            />
                          );
                        })}
                      </g>
                    )}
                    <text x={padX + 2} y={12} fontSize="9.5" fill="#777" fontFamily="Consolas, monospace">
                      高 {maxP >= 0 ? '+' : ''}{maxP.toFixed(2)}%
                    </text>
                    <text x={padX + 2} y={H - 4} fontSize="9.5" fill="#777" fontFamily="Consolas, monospace">
                      低 {minP >= 0 ? '+' : ''}{minP.toFixed(2)}%
                    </text>
                    <text x={W - 140} y={H - 4} fontSize="9.5" fill="#888" fontFamily="Consolas, monospace">
                      {pts[0]?.time_str} → {pts[pts.length - 1]?.time_str} ({pts.length}点)
                    </text>
                  </svg>
                )}
              </div>
            );
          })()}

          {modelSubTab === 'logs' && (
            <div className="blotter-scroll">
              <table className="data-table mono" style={{ tableLayout: 'fixed', width: '100%', fontSize: 11 }}>
                <colgroup>
                  <col style={{ width: 56 }} />
                  <col style={{ width: 92 }} />
                  <col style={{ width: 32 }} />
                  <col style={{ width: 52 }} />
                  <col style={{ width: 76 }} />
                  <col style={{ width: 50 }} />
                  <col />
                </colgroup>
                <thead>
                  <tr>
                    <th style={{ padding: '4px 4px' }}>时间</th>
                    <th style={{ padding: '4px 4px' }}>模型</th>
                    <th style={{ padding: '4px 3px' }}>方向</th>
                    <th style={{ padding: '4px 4px' }}>标的</th>
                    <th style={{ padding: '4px 4px' }}>成/委</th>
                    <th style={{ padding: '4px 4px' }}>滑点</th>
                    <th style={{ padding: '4px 4px' }}>真实撮合回执</th>
                  </tr>
                </thead>
                <tbody>
                  {modelLogs.length === 0 ? (
                    <tr>
                      <td colSpan={7} style={{ textAlign: 'center', padding: 20, color: '#999' }}>
                        等待 AI 竞技场或外部模型下单...（点击上方「全员开战」体验真实有限流动性多策略博弈）
                      </td>
                    </tr>
                  ) : (
                    modelLogs.map((m) => {
                      const useShares =
                        m.symbol.startsWith('sh688') ||
                        m.symbol.startsWith('sh689') ||
                        m.requested_qty % 100 !== 0 ||
                        m.filled_qty % 100 !== 0;
                      const qtyText = useShares
                        ? `${m.filled_qty}/${m.requested_qty}股`
                        : `${m.filled_qty / 100}/${m.requested_qty / 100}手`;
                      const isBuy = m.action.includes('BUY');
                      const isSell = m.action.includes('SELL');
                      const actLabel = isBuy ? '买' : isSell ? '卖' : m.action;
                      const srcShort = m.source.replace('MODEL:', '');
                      return (
                      <tr key={m.id}>
                        <td className="muted" style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>{m.time_str}</td>
                        <td className="blue" style={{ padding: '4px 4px', fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={m.source}>
                          {srcShort}
                        </td>
                        <td style={{ padding: '4px 3px', fontWeight: 700 }} className={isBuy ? 'up' : isSell ? 'down' : 'muted'} title={m.action}>
                          {actLabel}
                        </td>
                        <td style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>{m.symbol.slice(2)}</td>
                        <td style={{ padding: '4px 4px', whiteSpace: 'nowrap' }} title={`成交 ${m.filled_qty} 股 / 委托 ${m.requested_qty} 股`}>{qtyText}</td>
                        <td className={m.slippage_bps > 0 ? 'up' : m.slippage_bps < 0 ? 'down' : 'muted'} style={{ padding: '4px 4px', whiteSpace: 'nowrap' }}>
                          {m.filled_qty > 0 ? `${m.slippage_bps >= 0 ? '+' : ''}${m.slippage_bps.toFixed(1)}bp` : '--'}
                        </td>
                        <td style={{ padding: '4px 4px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={m.detail}>
                          {m.detail}
                        </td>
                      </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          )}

          {modelSubTab === 'code' && (
            <div style={{ padding: 8, display: 'flex', flexDirection: 'column', gap: 6, flex: 1, minHeight: 0 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'nowrap', gap: 3, overflowX: 'auto' }}>
                <div style={{ display: 'flex', gap: 3, flexWrap: 'nowrap', alignItems: 'center' }}>
                  {(['python', 'curl', 'llm'] as const).map((k) => (
                    <button
                      key={k}
                      className={`ctrl-btn ${codeTab === k ? 'danger' : ''}`}
                      style={{ height: 22, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap' }}
                      onClick={() => {
                        setCodeTab(k);
                        setAgentPreview('');
                      }}
                    >
                      {k === 'python' ? 'Python' : k === 'curl' ? 'REST' : 'LLM'}
                    </button>
                  ))}
                  <button
                    className="ctrl-btn"
                    style={{ height: 22, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap', color: '#1677ff', borderColor: '#91caff', background: '#f0f7ff' }}
                    disabled={agentPreviewLoading}
                    onClick={async () => {
                      setAgentPreviewLoading(true);
                      try {
                        const obs = await api.getAgentObservation(activeSymbol);
                        setAgentPreview(JSON.stringify(obs, null, 2));
                      } catch (e: any) {
                        setAgentPreview(`Error: ${e?.message || e}`);
                      } finally {
                        setAgentPreviewLoading(false);
                      }
                    }}
                    title="实时拉取当前标的的标准化 AI Agent Observation JSON"
                  >
                    🔬 Obs
                  </button>
                  <button
                    className="ctrl-btn"
                    style={{ height: 22, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap', color: '#722ed1', borderColor: '#d3adf7', background: '#f9f0ff' }}
                    disabled={agentPreviewLoading}
                    onClick={async () => {
                      setAgentPreviewLoading(true);
                      try {
                        const res = await api.getAgentTools();
                        const names = (res.tools || []).map((t: any) => t?.function?.name || t?.name);
                        setAgentPreview(`// 共注册 ${names.length} 个 OpenAI / Gemini Function-Calling 工具：\n${JSON.stringify(names, null, 2)}`);
                      } catch (e: any) {
                        setAgentPreview(`Error: ${e?.message || e}`);
                      } finally {
                        setAgentPreviewLoading(false);
                      }
                    }}
                    title="查看全部可用的大模型标准工具 Schema 列表"
                  >
                    🛠️ 工具
                  </button>
                  <button
                    className="ctrl-btn"
                    style={{ height: 22, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap', color: '#08979c', borderColor: '#87e8de', background: '#e6fffb' }}
                    disabled={agentPreviewLoading}
                    onClick={async () => {
                      setAgentPreviewLoading(true);
                      try {
                        const res = await api.getAgentLogs();
                        const rows = (res.logs || []).slice(0, 20);
                        setAgentPreview(
                          `// GET /api/v1/agent/logs — 最近 ${rows.length} 条 AI / 篮子 / 算法委托审计日志（DemoBot: ${res.demo_bot_enabled ? 'ON' : 'OFF'}）\n` +
                            JSON.stringify(rows, null, 2),
                        );
                      } catch (e: any) {
                        setAgentPreview(`Error: ${e?.message || e}`);
                      } finally {
                        setAgentPreviewLoading(false);
                      }
                    }}
                    title="实时拉取 AI Agent 与篮子委托审计日志流 (GET /api/v1/agent/logs)"
                  >
                    📜 日志
                  </button>
                </div>
                <button className="ctrl-btn" style={{ height: 22, padding: '0 6px', fontSize: 10.5, whiteSpace: 'nowrap', flexShrink: 0 }} onClick={copyCode}>
                  {copied ? <Check size={11} className="down" /> : <Copy size={11} />}
                  {copied ? '已复制' : '复制'}
                </button>
              </div>
              {/* Live Interactive Agent Tool Sandbox (/api/v1/agent/execute) */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'nowrap', background: '#f8f9fc', border: '1px solid #e6ebf5', borderRadius: 5, padding: '3px 6px' }}>
                <span style={{ fontSize: 10.5, fontWeight: 700, color: '#0958d9', whiteSpace: 'nowrap' }}>⚡ 现场调工具</span>
                <select
                  value={execToolName}
                  onChange={(e) => {
                    const tn = e.target.value;
                    setExecToolName(tn);
                    if (tn === 'get_market_breadth') setExecToolArgs('{"limit": 8}');
                    else if (tn === 'get_sector_flows') setExecToolArgs('{"board_type": "industry", "limit": 8}');
                    else if (tn === 'get_account_tca' || tn === 'get_margin_account') setExecToolArgs('{}');
                    else if (tn === 'get_capital_flow') setExecToolArgs(`{"symbol": "${activeSymbol}", "days": 5}`);
                    else setExecToolArgs(`{"symbol": "${activeSymbol}"}`);
                  }}
                  style={{ height: 22, fontSize: 10.5, border: '1px solid #d9dfe8', borderRadius: 4, padding: '0 4px', background: '#fff', color: '#222', maxWidth: 165 }}
                >
                  <option value="get_microstructure_analytics">盘口微观诊断 (microstructure)</option>
                  <option value="get_quant_factors">多因子量化信号 (quant_factors)</option>
                  <option value="get_company_financials">F10企业财报 (financials)</option>
                  <option value="get_margin_and_lhb">两融与龙虎榜 (margin_lhb)</option>
                  <option value="get_capital_flow">主力资金流向 (capital_flow)</option>
                  <option value="get_abnormal_monitor">异动监管雷达 (abnormal)</option>
                  <option value="get_market_breadth">全市场涨跌广度 (breadth)</option>
                  <option value="get_sector_flows">板块资金轮动 (sector_flows)</option>
                  <option value="get_account_tca">账户TCA滑点复盘 (tca)</option>
                </select>
                <input
                  value={execToolArgs || `{"symbol": "${activeSymbol}"}`}
                  onChange={(e) => setExecToolArgs(e.target.value)}
                  className="mono"
                  placeholder={`{"symbol": "${activeSymbol}"}`}
                  style={{ flex: 1, minWidth: 90, height: 22, fontSize: 10.5, border: '1px solid #d9dfe8', borderRadius: 4, padding: '0 6px', background: '#fff', color: '#333' }}
                />
                <button
                  className="ctrl-btn"
                  style={{ color: '#fff', background: '#1677ff', borderColor: '#1677ff', fontWeight: 700, whiteSpace: 'nowrap' }}
                  disabled={agentPreviewLoading}
                  onClick={async () => {
                    setAgentPreviewLoading(true);
                    const t0 = performance.now();
                    try {
                      const rawArgs = (execToolArgs || `{"symbol": "${activeSymbol}"}`).trim();
                      const parsed = rawArgs ? JSON.parse(rawArgs) : {};
                      const res = await api.executeAgentTool('web_console', execToolName, parsed);
                      const ms = Math.round(performance.now() - t0);
                      setAgentPreview(`// POST /api/v1/agent/execute -> ${execToolName} (${ms} ms)\n${JSON.stringify(res, null, 2)}`);
                    } catch (e: any) {
                      setAgentPreview(`// 执行失败: ${e?.message || e}`);
                    } finally {
                      setAgentPreviewLoading(false);
                    }
                  }}
                  title="实时调用 POST /api/v1/agent/execute 执行大模型工具"
                >
                  ▶ 执行
                </button>
              </div>
              <div className="code-block" style={{ flex: 1, overflowY: 'auto' }}>
                {agentPreview || snippets[codeTab]}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
