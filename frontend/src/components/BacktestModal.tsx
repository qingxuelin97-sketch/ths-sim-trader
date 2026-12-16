import React, { useEffect, useState } from 'react';
import { Download, FlaskConical, Play, Sparkles, X } from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  BacktestOptimizeResponse,
  BacktestResponse,
  BacktestStrategy,
  MonteCarloResponse,
  PortfolioBacktestResponse,
  WalkForwardResponse,
} from '../types';

export type BacktestLabMode = 'single' | 'compare' | 'optimize' | 'walkforward' | 'montecarlo' | 'portfolio';
type LabMode = BacktestLabMode;

const STRAT_COLORS: Record<BacktestStrategy, string> = {
  MA_CROSS: '#ff391a',
  MACD_CROSS: '#1677ff',
  KDJ_OVERSOLD: '#722ed1',
  BOLL_MEANREV: '#009c67',
  RSI_MEANREV: '#fa8c16',
  VOLUME_BREAKOUT: '#eb2f96',
};

interface Props {
  symbol: string;
  stockName: string;
  initialLabMode?: BacktestLabMode;
  onClose: () => void;
}

const STRATEGIES: Array<{ id: BacktestStrategy; label: string; desc: string }> = [
  { id: 'MA_CROSS', label: '双均线趋势', desc: 'MA5上穿MA20金叉全仓整手买入，死叉严格T+1卖出' },
  { id: 'MACD_CROSS', label: 'MACD 金叉', desc: 'DIF上穿DEA动能转强介入，死叉离场' },
  { id: 'KDJ_OVERSOLD', label: 'KDJ 超卖', desc: '低位J<42金叉潜伏，高位超买/死叉止盈' },
  { id: 'BOLL_MEANREV', label: '布林均值回归', desc: '跌破下轨后企稳反弹买入，触及上轨兑现' },
  { id: 'RSI_MEANREV', label: 'RSI 超卖反转', desc: 'RSI低位钝化反抽买入，高位超买获利了结' },
  { id: 'VOLUME_BREAKOUT', label: '放量突破', desc: '成交量放大叠加突破近20日高点强势追击' },
];

export const BacktestModal: React.FC<Props> = ({ symbol, stockName, initialLabMode, onClose }) => {
  const [labMode, setLabMode] = useState<LabMode>(initialLabMode || 'single');
  const [strategy, setStrategy] = useState<BacktestStrategy>('MA_CROSS');
  const [period, setPeriod] = useState<'1d' | '60m' | '30m'>('1d');
  const [slippageBps, setSlippageBps] = useState('5');
  const [initialCash, setInitialCash] = useState<number>(1_000_000);
  const [volImpactEnabled, setVolImpactEnabled] = useState<boolean>(false);
  const [maxPovStr, setMaxPovStr] = useState<string>('15');
  const [stopLossStr, setStopLossStr] = useState('');
  const [takeProfitStr, setTakeProfitStr] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [singleHoverIdx, setSingleHoverIdx] = useState<number | null>(null);
  const [portHoverIdx, setPortHoverIdx] = useState<number | null>(null);
  const [compareResults, setCompareResults] = useState<Array<{ id: BacktestStrategy; label: string; res: BacktestResponse }>>([]);
  const [optResult, setOptResult] = useState<BacktestOptimizeResponse | null>(null);
  const [wfResult, setWfResult] = useState<WalkForwardResponse | null>(null);
  const [mcResult, setMcResult] = useState<MonteCarloResponse | null>(null);
  const [mcHoverStep, setMcHoverStep] = useState<number | null>(null);
  const [customParams, setCustomParams] = useState<Record<string, number> | null>(null);
  const [portSymbolsStr, setPortSymbolsStr] = useState(() => {
    const base = [symbol, 'sh600519', 'sz300750', 'sh600036'];
    return Array.from(new Set(base)).slice(0, 4).join(',');
  });
  const [portResult, setPortResult] = useState<PortfolioBacktestResponse | null>(null);

  useEffect(() => {
    const base = [symbol, 'sh600519', 'sz300750', 'sh600036'];
    setPortSymbolsStr(Array.from(new Set(base)).slice(0, 4).join(','));
    setSingleHoverIdx(null);
    setPortHoverIdx(null);
  }, [symbol]);

  const runCurrent = async (
    mode = labMode,
    strat = strategy,
    per = period,
    overrideParams: Record<string, number> | null | undefined = undefined,
    overrides?: {
      sl?: string;
      tp?: string;
      cash?: number;
      impact?: boolean;
      maxPov?: string;
      portSyms?: string;
    },
  ) => {
    setLoading(true);
    setError('');
    const slip = Math.max(0, parseFloat(slippageBps) || 5);
    const sl = parseFloat(overrides?.sl !== undefined ? overrides.sl : stopLossStr);
    const tp = parseFloat(overrides?.tp !== undefined ? overrides.tp : takeProfitStr);
    const effCash = overrides?.cash ?? initialCash;
    const effImpact = overrides?.impact ?? volImpactEnabled;
    const effMaxPov = Math.max(1, Math.min(100, parseFloat(overrides?.maxPov ?? maxPovStr) || 15));
    const effParams = overrideParams === undefined ? customParams : overrideParams;
    const effPortStr = overrides?.portSyms ?? portSymbolsStr;
    try {
      if (mode === 'single') {
        const res = await api.runBacktest({
          symbol,
          strategy: strat,
          period: per,
          initial_cash: effCash,
          slippage_bps: slip,
          stop_loss_pct: Number.isFinite(sl) && sl > 0 ? sl : undefined,
          take_profit_pct: Number.isFinite(tp) && tp > 0 ? tp : undefined,
          volume_impact_enabled: effImpact,
          max_bar_participation_pct: effMaxPov,
          params: effParams || undefined,
        });
        setSingleHoverIdx(null);
        setResult(res);
      } else if (mode === 'compare') {
        const all = await Promise.all(
          STRATEGIES.map(async (st) => {
            const res = await api.runBacktest({
              symbol,
              strategy: st.id,
              period: per,
              initial_cash: effCash,
              slippage_bps: slip,
              stop_loss_pct: Number.isFinite(sl) && sl > 0 ? sl : undefined,
              take_profit_pct: Number.isFinite(tp) && tp > 0 ? tp : undefined,
              volume_impact_enabled: effImpact,
              max_bar_participation_pct: effMaxPov,
            });
            return { id: st.id, label: st.label, res };
          }),
        );
        all.sort((a, b) => b.res.total_return_pct - a.res.total_return_pct);
        setCompareResults(all);
      } else if (mode === 'optimize') {
        const res = await api.optimizeBacktest({
          symbol,
          strategy: strat,
          period: per,
          slippage_bps: slip,
          metric: 'sharpe_ratio',
          top_n: 8,
        });
        setOptResult(res);
      } else if (mode === 'walkforward') {
        const res = await api.runWalkForward({
          symbol,
          strategy: strat,
          period: per,
          slippage_bps: slip,
          folds: 3,
          metric: 'sharpe_ratio',
        });
        setWfResult(res);
      } else if (mode === 'montecarlo') {
        const res = await api.runMonteCarlo({
          symbol,
          strategy: strat,
          period: per,
          slippage_bps: slip,
          simulations: 500,
          ruin_threshold_pct: 20,
        });
        setMcResult(res);
      } else {
        const syms = effPortStr
          .split(/[,，\s]+/)
          .map((s) => s.trim())
          .filter(Boolean);
        if (syms.length < 2) {
          throw new Error('组合回测至少需要 2 只股票代码（逗号分隔）');
        }
        const res = await api.runPortfolioBacktest({
          symbols: syms,
          strategy: strat,
          period: per,
          initial_cash: effCash,
          slippage_bps: slip,
          stop_loss_pct: Number.isFinite(sl) && sl > 0 ? sl : undefined,
          take_profit_pct: Number.isFinite(tp) && tp > 0 ? tp : undefined,
          volume_impact_enabled: effImpact,
          max_bar_participation_pct: effMaxPov,
        });
        setPortHoverIdx(null);
        setPortResult(res);
      }
    } catch (e: any) {
      setError(e?.message || '历史回测执行失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runCurrent(labMode, strategy, period);
  }, [symbol, labMode]);

  return (
    <div className="f10-modal-backdrop" onClick={onClose}>
      <div className="f10-modal" style={{ maxWidth: 1020 }} onClick={(e) => e.stopPropagation()}>
        <div className="f10-modal-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <FlaskConical size={18} color="#ff2436" />
            <b style={{ fontSize: 16.5, color: '#1f1f1f' }}>
              {stockName} ({symbol.slice(2)}) · 机构级历史 K 线量化回测与检验实验室
            </b>
            <span className="tag-mini tag-board">严格 A 股 T+1 · 6大策略 · 寻优/WFO/蒙特卡洛</span>
          </div>
          <button className="drawer-close-btn" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        {/* 6 Lab Mode Tabs */}
        <div style={{ display: 'flex', gap: 6, padding: '8px 18px', borderBottom: '1px solid #f0f0f0', background: '#fff', flexWrap: 'wrap' }}>
          {[
            { id: 'single' as LabMode, label: '单股策略回测' },
            { id: 'compare' as LabMode, label: '🏆 六策略横向PK' },
            { id: 'optimize' as LabMode, label: '参数网格寻优 (Top8)' },
            { id: 'walkforward' as LabMode, label: 'Walk-Forward 样本外' },
            { id: 'montecarlo' as LabMode, label: '蒙特卡洛 500次分布' },
            { id: 'portfolio' as LabMode, label: '多股组合回测 (相关性对齐)' },
          ].map((m) => (
            <button
              key={m.id}
              onClick={() => setLabMode(m.id)}
              style={{
                height: 30,
                padding: '0 12px',
                borderRadius: 6,
                border: labMode === m.id ? '1px solid #ff2436' : '1px solid #e5e7eb',
                background: labMode === m.id ? '#fff1f0' : '#fff',
                color: labMode === m.id ? '#ff2436' : '#444',
                fontWeight: labMode === m.id ? 700 : 500,
                fontSize: 12,
                cursor: 'pointer',
              }}
            >
              {m.label}
            </button>
          ))}
        </div>

        {/* Strategy Controls Bar */}
        <div
          style={{
            padding: '8px 18px',
            background: '#fafafa',
            borderBottom: '1px solid #eeeeee',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
            {STRATEGIES.map((s) => (
              <button
                key={s.id}
                className={`fin-seg-btn ${strategy === s.id ? 'active' : ''}`}
                title={s.desc}
                onClick={() => {
                  setStrategy(s.id);
                  setCustomParams(null);
                  runCurrent(labMode, s.id, period, null);
                }}
              >
                {s.label}
              </button>
            ))}
          </div>

          <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 6, fontSize: 11.5, flexWrap: 'wrap' }}>
            <select
              className="ctrl-select"
              style={{ height: 26, fontSize: 11.5, width: 'auto', whiteSpace: 'nowrap' }}
              value={period}
              onChange={(e) => {
                const p = e.target.value as '1d' | '60m' | '30m';
                setPeriod(p);
                runCurrent(labMode, strategy, p);
              }}
            >
              <option value="1d">日K (前复权)</option>
              <option value="60m">60分钟 K线</option>
              <option value="30m">30分钟 K线</option>
            </select>
            {labMode === 'single' && customParams && (
              <span
                className="mono"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 5,
                  padding: '2px 7px',
                  borderRadius: 5,
                  background: '#fff7e6',
                  border: '1px solid #ffd591',
                  color: '#ad4e00',
                  fontSize: 11,
                  fontWeight: 700,
                }}
              >
                🎯 寻优参数: {Object.entries(customParams).map(([k, v]) => `${k}=${v}`).join(', ')}
                <button
                  type="button"
                  style={{ border: 'none', background: 'transparent', color: '#cf1322', cursor: 'pointer', fontWeight: 800, padding: 0 }}
                  title="恢复默认策略参数"
                  onClick={() => {
                    setCustomParams(null);
                    runCurrent('single', strategy, period, null);
                  }}
                >
                  ×
                </button>
              </span>
            )}
            {(labMode === 'single' || labMode === 'compare') && (
              <>
                <span className="muted">止损%</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 42, height: 26, flex: 'none' }}
                  type="number"
                  placeholder="--"
                  value={stopLossStr}
                  onChange={(e) => setStopLossStr(e.target.value)}
                />
                <span className="muted">止盈%</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 42, height: 26, flex: 'none' }}
                  type="number"
                  placeholder="--"
                  value={takeProfitStr}
                  onChange={(e) => setTakeProfitStr(e.target.value)}
                />
                <div style={{ display: 'inline-flex', gap: 3 }}>
                  {[
                    { label: '稳健-5/+12', sl: '5', tp: '12' },
                    { label: '趋势-8/+20', sl: '8', tp: '20' },
                    { label: '清零', sl: '', tp: '' },
                  ].map((pr) => (
                    <button
                      key={pr.label}
                      className="ctrl-btn"
                      style={{ height: 24, padding: '0 6px', fontSize: 10.5 }}
                      onClick={() => {
                        setStopLossStr(pr.sl);
                        setTakeProfitStr(pr.tp);
                        runCurrent(labMode, strategy, period, undefined, { sl: pr.sl, tp: pr.tp });
                      }}
                      title="一键填入风控止损/止盈比例并立即重算"
                    >
                      {pr.label}
                    </button>
                  ))}
                </div>
              </>
            )}
            {(labMode === 'single' || labMode === 'compare' || labMode === 'portfolio') && (
              <>
                <select
                  className="ctrl-select mono"
                  style={{ height: 26, fontSize: 11, width: 'auto', whiteSpace: 'nowrap' }}
                  value={initialCash}
                  onChange={(e) => {
                    const nextC = Number(e.target.value) || 1_000_000;
                    setInitialCash(nextC);
                    runCurrent(labMode, strategy, period, undefined, { cash: nextC });
                  }}
                  title="回测初始本金规模（大资金开启 √POV 冲击可检验流动性容量）"
                >
                  <option value={200000}>本金 20万</option>
                  <option value={1000000}>本金 100万</option>
                  <option value={5000000}>本金 500万</option>
                  <option value={20000000}>本金 2000万</option>
                </select>
                <label
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 3,
                    padding: '2px 7px',
                    borderRadius: 5,
                    border: volImpactEnabled ? '1px solid #91caff' : '1px solid #dcdfe6',
                    background: volImpactEnabled ? '#e6f4ff' : '#fff',
                    color: volImpactEnabled ? '#0958d9' : '#555',
                    fontSize: 11,
                    fontWeight: volImpactEnabled ? 700 : 500,
                    cursor: 'pointer',
                    userSelect: 'none',
                    whiteSpace: 'nowrap',
                  }}
                  title="开启 Almgren-Chriss 量能占比平方根冲击滑点模型 (bps × √POV) 与单根 K 线成交量参与率上限"
                >
                  <input
                    type="checkbox"
                    checked={volImpactEnabled}
                    onChange={(e) => {
                      const nextOn = e.target.checked;
                      setVolImpactEnabled(nextOn);
                      runCurrent(labMode, strategy, period, undefined, { impact: nextOn });
                    }}
                    style={{ margin: 0 }}
                  />
                  🌊 √POV冲击
                </label>
                {volImpactEnabled && (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 2, whiteSpace: 'nowrap' }}>
                    <span className="muted" style={{ fontSize: 10.5 }}>限</span>
                    <input
                      className="ticket-input mono"
                      style={{ width: 48, height: 26, flex: 'none', fontSize: 11, padding: '0 4px' }}
                      type="number"
                      min="1"
                      max="100"
                      value={maxPovStr}
                      onChange={(e) => setMaxPovStr(e.target.value)}
                      title="单根K线最大允许成交量参与率上限(%)"
                    />
                    <span className="muted" style={{ fontSize: 10.5 }}>%</span>
                  </span>
                )}
              </>
            )}
            {labMode === 'portfolio' && (
              <>
                <span className="muted" style={{ whiteSpace: 'nowrap' }}>组合代码</span>
                <input
                  className="ticket-input mono"
                  style={{ width: 215, height: 26, flex: 'none', fontSize: 11 }}
                  value={portSymbolsStr}
                  onChange={(e) => setPortSymbolsStr(e.target.value)}
                  placeholder="sh600519,sz300750,sh600036"
                  title="逗号分隔 2-15 只股票代码"
                />
                <div style={{ display: 'inline-flex', gap: 3 }}>
                  {[
                    { lbl: '💎蓝筹', syms: 'sh600519,sz300750,sh600036,sz002594' },
                    { lbl: '⚡硬科技', syms: 'sh688981,sh688256,sz300750,sz002475' },
                    { lbl: '🏦防御', syms: 'sh601398,sh600036,sh600519,sz000001' },
                  ].map((pre) => (
                    <button
                      key={pre.lbl}
                      className="ctrl-btn"
                      style={{ height: 24, padding: '0 6px', fontSize: 10.5 }}
                      onClick={() => {
                        setPortSymbolsStr(pre.syms);
                        runCurrent('portfolio', strategy, period, undefined, { portSyms: pre.syms });
                      }}
                    >
                      {pre.lbl}
                    </button>
                  ))}
                </div>
              </>
            )}
            <span className="muted" style={{ whiteSpace: 'nowrap' }}>滑点</span>
            <input
              className="ticket-input mono"
              style={{ width: 48, height: 26, flex: 'none', padding: '0 4px' }}
              type="number"
              min="0"
              max="50"
              value={slippageBps}
              onChange={(e) => setSlippageBps(e.target.value)}
            />
            <span className="muted" style={{ whiteSpace: 'nowrap' }}>bp</span>
            <button
              className="ctrl-btn danger"
              style={{ height: 26, fontWeight: 700, whiteSpace: 'nowrap' }}
              disabled={loading}
              onClick={() => runCurrent(labMode, strategy, period)}
            >
              <Play size={11} /> {loading ? '运算中...' : '立即运行'}
            </button>
          </div>
        </div>

        <div className="f10-modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {error && (
            <div style={{ padding: 14, color: '#ff2436', background: '#fff2f0', borderRadius: 6, fontSize: 12.5 }}>
              {error}
            </div>
          )}

          {/* ==================== MODE 1: SINGLE BACKTEST ==================== */}
          {labMode === 'single' && result && (() => {
            const pts = result.curve;
            const vals = pts.flatMap((p) => [p.strategy_equity, p.benchmark_equity]);
            const minV = Math.min(...vals);
            const maxV = Math.max(...vals);
            const span = Math.max(1000, maxV - minV);
            const W = 900;
            const H = 190;
            const padX = 14;
            const padY = 18;
            const xOf = (i: number) => padX + (i / Math.max(1, pts.length - 1)) * (W - padX * 2);
            const yOf = (v: number) => padY + ((maxV - v) / span) * (H - padY * 2);
            const stratPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.strategy_equity).toFixed(1)}`).join(' ');
            const benchPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.benchmark_equity).toFixed(1)}`).join(' ');
            const stratUp = result.total_return_pct >= 0;
            // Compute Underwater Drawdown Curve (%) + Calmar ratio cleanly from equity curve
            let runPeak = pts[0]?.strategy_equity || 1;
            let worstDd = 0;
            let worstIdx = 0;
            const ddSeries = pts.map((p, i) => {
              if (p.strategy_equity > runPeak) runPeak = p.strategy_equity;
              const dd = runPeak > 0 ? ((p.strategy_equity - runPeak) / runPeak) * 100 : 0;
              if (dd < worstDd) {
                worstDd = dd;
                worstIdx = i;
              }
              return dd;
            });
            const ddFloor = Math.min(-2, worstDd * 1.15);
            const ddH = 68;
            const ddPadT = 8;
            const ddPadB = 14;
            const yDd = (v: number) => ddPadT + (Math.abs(v) / Math.max(0.5, Math.abs(ddFloor))) * (ddH - ddPadT - ddPadB);
            const ddLine = ddSeries.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yDd(v).toFixed(1)}`).join(' ');
            const ddArea =
              pts.length >= 2
                ? `${ddLine} L${xOf(pts.length - 1).toFixed(1)},${ddPadT} L${xOf(0).toFixed(1)},${ddPadT} Z`
                : '';
            const calmar = result.max_drawdown_pct > 0.05 ? result.annualized_return_pct / result.max_drawdown_pct : 0;
            const exportBacktestCsv = () => {
              const header = ['买入日期', '买入价', '卖出日期', '卖出价', '股数', '净盈亏(元)', '收益率(%)', '持仓K线数', '触发信号'];
              const rows = result.trades.map((tr) => [
                tr.entry_date,
                tr.entry_price.toFixed(2),
                tr.exit_date,
                tr.exit_price.toFixed(2),
                String(tr.quantity),
                tr.pnl.toFixed(2),
                tr.pnl_pct.toFixed(2),
                String(tr.holding_bars),
                `"${String(tr.reason || '').replace(/"/g, '""')}"`,
              ]);
              const csv = '\uFEFF' + [header.join(','), ...rows.map((r) => r.join(','))].join('\n');
              const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
              const url = URL.createObjectURL(blob);
              const a = document.createElement('a');
              a.href = url;
              a.download = `backtest_${symbol}_${strategy}_${period}.csv`;
              a.click();
              URL.revokeObjectURL(url);
            };

            return (
              <>
                <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: 'repeat(6, 1fr)', gap: 8 }}>
                  <div className="fin-kpi">
                    <span className="fin-k">策略累计收益</span>
                    <b className={`fin-v ${stratUp ? 'up' : 'down'}`} style={{ fontSize: 15 }}>
                      {stratUp ? '+' : ''}{result.total_return_pct.toFixed(2)}%
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">买入持有基准</span>
                    <b className={`fin-v ${result.benchmark_return_pct >= 0 ? 'up' : 'down'}`} style={{ fontSize: 15 }}>
                      {result.benchmark_return_pct >= 0 ? '+' : ''}{result.benchmark_return_pct.toFixed(2)}%
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">超额收益 Alpha</span>
                    <b className={`fin-v ${result.alpha_pct >= 0 ? 'up' : 'down'}`} style={{ fontSize: 15 }}>
                      {result.alpha_pct >= 0 ? '+' : ''}{result.alpha_pct.toFixed(2)}%
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">最大回撤 / Calmar</span>
                    <b className="fin-v down" style={{ fontSize: 14 }}>
                      -{result.max_drawdown_pct.toFixed(2)}% <span className="muted" style={{ fontSize: 11 }}>/ {calmar.toFixed(2)}</span>
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">夏普 / Sortino / 胜率</span>
                    <b className="fin-v" style={{ fontSize: 13 }}>
                      {result.sharpe_ratio.toFixed(2)} / {(result.sortino_ratio ?? 0).toFixed(2)} / {result.win_rate_pct.toFixed(0)}%
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">盈亏比 PF / 费用</span>
                    <b className="fin-v" style={{ fontSize: 13 }}>
                      {(result.profit_factor ?? 0).toFixed(2)} · ¥{result.total_fees_paid.toFixed(0)}
                    </b>
                  </div>
                </div>

                {/* Almgren-Chriss Liquidity Impact Strip (when enabled) + Institutional Diagnostics */}
                {(volImpactEnabled || (result.total_impact_cost_rmb ?? 0) > 0) && (
                  <div
                    className="mono"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: 10,
                      padding: '6px 12px',
                      borderRadius: 6,
                      background: '#f0f7ff',
                      border: '1px solid #bae0ff',
                      fontSize: 11.5,
                      color: '#0958d9',
                    }}
                  >
                    <span>
                      <b>🌊 Almgren-Chriss √POV 流动性冲击检验</b>（初始本金 {fmtMoney(result.initial_cash)}）
                    </span>
                    <span>
                      均冲击滑点 <b style={{ color: '#cf1322' }}>+{(result.avg_impact_slippage_bps ?? 0).toFixed(2)}bp</b> · 冲击成本损耗{' '}
                      <b style={{ color: '#cf1322' }}>¥{(result.total_impact_cost_rmb ?? 0).toLocaleString('zh-CN', { maximumFractionDigits: 0 })}</b> · 单K峰值量能占比{' '}
                      <b>{(result.max_bar_participation_pct_seen ?? 0).toFixed(2)}%</b> · 均持仓 <b>{(result.avg_holding_bars ?? 0).toFixed(1)}根</b>
                    </span>
                  </div>
                )}

                <div className="fin-card" style={{ margin: 0 }}>
                  <div className="fin-card-head" style={{ flexWrap: 'wrap', gap: 6 }}>
                    <b>{result.strategy_name} · 净值曲线 vs 买入持有基准 ({result.start_date} ~ {result.end_date} · {result.bars_count}根K线)</b>
                    {singleHoverIdx !== null && pts[singleHoverIdx] ? (() => {
                      const hp = pts[singleHoverIdx];
                      const hRet = ((hp.strategy_equity / Math.max(1, result.initial_cash)) - 1) * 100;
                      const bRet = ((hp.benchmark_equity / Math.max(1, result.initial_cash)) - 1) * 100;
                      const hDd = ddSeries[singleHoverIdx] ?? 0;
                      return (
                        <div className="mono" style={{ display: 'flex', gap: 10, fontSize: 11, background: '#fff7e6', border: '1px solid #ffd591', borderRadius: 4, padding: '1px 8px' }}>
                          <b>📅 {hp.date}</b>
                          <span>收 ¥{fmtNum(hp.close)}</span>
                          <span className={hRet >= 0 ? 'up' : 'down'}><b>策略 {fmtMoney(hp.strategy_equity)} ({hRet >= 0 ? '+' : ''}{hRet.toFixed(1)}%)</b></span>
                          <span className="muted">基准 {bRet >= 0 ? '+' : ''}{bRet.toFixed(1)}%</span>
                          <span className="down">回撤 {hDd.toFixed(1)}%</span>
                        </div>
                      );
                    })() : (
                      <div style={{ display: 'flex', gap: 12, fontSize: 11 }}>
                        <span style={{ color: '#ff391a', fontWeight: 700 }}>━━ 策略净值</span>
                        <span style={{ color: '#8c95a6' }}>┅┅ 买入持有基准</span>
                        <span style={{ color: '#ff391a' }}>● 买点</span>
                        <span style={{ color: '#009c67' }}>● 卖点</span>
                      </div>
                    )}
                  </div>
                  <svg
                    viewBox={`0 0 ${W} ${H}`}
                    style={{ width: '100%', height: 190, display: 'block', background: '#fff', borderRadius: 4, border: '1px solid #f0f0f0', cursor: 'crosshair' }}
                    onMouseLeave={() => setSingleHoverIdx(null)}
                    onMouseMove={(e) => {
                      if (pts.length < 2) return;
                      const rect = e.currentTarget.getBoundingClientRect();
                      const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                      const frac = Math.max(0, Math.min(1, (relX - padX) / Math.max(1, W - padX * 2)));
                      setSingleHoverIdx(Math.round(frac * (pts.length - 1)));
                    }}
                  >
                    <path d={benchPath} fill="none" stroke="#9aa3b2" strokeWidth="1.4" strokeDasharray="4 3" />
                    <path d={stratPath} fill="none" stroke="#ff391a" strokeWidth="2" />
                    {pts.map((p, i) =>
                      p.signal ? (
                        <circle
                          key={i}
                          cx={xOf(i)}
                          cy={yOf(p.strategy_equity)}
                          r="3.8"
                          fill={p.signal === 'BUY' ? '#ff391a' : '#009c67'}
                          stroke="#fff"
                          strokeWidth="1"
                        />
                      ) : null,
                    )}
                    {singleHoverIdx !== null && pts[singleHoverIdx] && (
                      <g>
                        <line x1={xOf(singleHoverIdx)} y1={padY} x2={xOf(singleHoverIdx)} y2={H - padY} stroke="#1677ff" strokeDasharray="3 2" strokeWidth="1" opacity="0.75" />
                        <circle cx={xOf(singleHoverIdx)} cy={yOf(pts[singleHoverIdx].benchmark_equity)} r="3" fill="#fff" stroke="#8c95a6" strokeWidth="1.5" />
                        <circle cx={xOf(singleHoverIdx)} cy={yOf(pts[singleHoverIdx].strategy_equity)} r="4" fill="#fff" stroke="#ff391a" strokeWidth="2" />
                      </g>
                    )}
                    <text x={padX + 2} y={13} fontSize="10" fill="#666" fontFamily="Consolas, monospace">高 {fmtMoney(maxV)}</text>
                    <text x={padX + 2} y={H - 4} fontSize="10" fill="#666" fontFamily="Consolas, monospace">低 {fmtMoney(minV)}</text>
                  </svg>
                  {/* Underwater Drawdown Curve Sub-Chart */}
                  <div style={{ marginTop: 8 }}>
                    <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 10.5, color: '#64748b', marginBottom: 3 }}>
                      <span>📉 策略水下回撤曲线 (Underwater Drawdown)</span>
                      <span>
                        最深回撤 <b className="down">{worstDd.toFixed(2)}%</b> ({pts[worstIdx]?.date || '--'}) · Calmar <b>{calmar.toFixed(2)}</b>
                      </span>
                    </div>
                    <svg viewBox={`0 0 ${W} ${ddH}`} style={{ width: '100%', height: ddH, display: 'block', background: '#fffafa', borderRadius: 4, border: '1px solid #ffe4e6' }}>
                      <line x1={padX} y1={ddPadT} x2={W - padX} y2={ddPadT} stroke="#cbd5e1" strokeWidth="1" />
                      {ddArea && <path d={ddArea} fill="rgba(255, 57, 26, 0.16)" />}
                      {ddLine && <path d={ddLine} fill="none" stroke="#cf1322" strokeWidth="1.4" />}
                      {worstDd < -0.1 && (
                        <circle cx={xOf(worstIdx)} cy={yDd(worstDd)} r="3.5" fill="#cf1322" stroke="#fff" strokeWidth="1">
                          <title>{`最深回撤 ${worstDd.toFixed(2)}% @ ${pts[worstIdx]?.date || ''}`}</title>
                        </circle>
                      )}
                      {singleHoverIdx !== null && ddSeries[singleHoverIdx] !== undefined && (
                        <g>
                          <line x1={xOf(singleHoverIdx)} y1={ddPadT} x2={xOf(singleHoverIdx)} y2={ddH - ddPadB} stroke="#1677ff" strokeDasharray="3 2" strokeWidth="1" opacity="0.7" />
                          <circle cx={xOf(singleHoverIdx)} cy={yDd(ddSeries[singleHoverIdx])} r="3" fill="#fff" stroke="#cf1322" strokeWidth="1.6" />
                        </g>
                      )}
                      <text x={padX + 2} y={ddH - 3} fontSize="9.5" fill="#cf1322" fontFamily="Consolas, monospace">
                        {ddFloor.toFixed(1)}%
                      </text>
                      <text x={W - padX - 2} y={ddH - 3} textAnchor="end" fontSize="9.5" fill="#94a3b8" fontFamily="Consolas, monospace">
                        0.0% 基准线
                      </text>
                    </svg>
                  </div>
                </div>

                <div className="fin-card" style={{ margin: 0 }}>
                  <div className="fin-card-head">
                    <b>历史回测逐笔平仓记录 ({result.total_trades} 笔)</b>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <span className="muted mono" style={{ fontSize: 11 }}>年化约 {result.annualized_return_pct >= 0 ? '+' : ''}{result.annualized_return_pct.toFixed(1)}% · Calmar {calmar.toFixed(2)}</span>
                      {result.trades.length > 0 && (
                        <button
                          className="ctrl-btn"
                          style={{ height: 22, padding: '0 8px', fontSize: 11 }}
                          onClick={exportBacktestCsv}
                          title="导出本次回测全部逐笔平仓交易记录 CSV"
                        >
                          <Download size={11} /> 导出CSV
                        </button>
                      )}
                    </div>
                  </div>
                  {result.trades.length === 0 ? (
                    <div className="muted" style={{ padding: 14, textAlign: 'center', fontSize: 12 }}>
                      该回测区间内暂未形成完整开平仓回合（可切换其他策略或分钟级周期）
                    </div>
                  ) : (
                    <div style={{ maxHeight: 180, overflowY: 'auto' }}>
                      <table className="data-table mono">
                        <thead>
                          <tr>
                            <th>买入日期</th>
                            <th>买入价</th>
                            <th>卖出日期</th>
                            <th>卖出价</th>
                            <th>股数</th>
                            <th>净盈亏</th>
                            <th>收益率</th>
                            <th>持仓周期</th>
                            <th>触发信号</th>
                          </tr>
                        </thead>
                        <tbody>
                          {result.trades.map((tr, i) => (
                            <tr key={i}>
                              <td className="muted">{tr.entry_date}</td>
                              <td>{fmtNum(tr.entry_price)}</td>
                              <td className="muted">{tr.exit_date}</td>
                              <td>{fmtNum(tr.exit_price)}</td>
                              <td>{tr.quantity}</td>
                              <td className={tr.pnl >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                                {tr.pnl >= 0 ? '+' : ''}{fmtMoney(tr.pnl)}
                              </td>
                              <td className={tr.pnl_pct >= 0 ? 'up' : 'down'}>
                                {tr.pnl_pct >= 0 ? '+' : ''}{tr.pnl_pct.toFixed(2)}%
                              </td>
                              <td className="muted">{tr.holding_bars}根</td>
                              <td
                                style={{ maxWidth: 230, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                                title={tr.reason}
                              >
                                {tr.reason}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </>
            );
          })()}

          {/* ==================== MODE 1B: 6-STRATEGY BATTLE ARENA (横向PK) ==================== */}
          {labMode === 'compare' && compareResults.length > 0 && (() => {
            const refCurve = compareResults[0].res.curve;
            const allVals = [
              ...refCurve.map((p) => p.benchmark_equity),
              ...compareResults.flatMap((c) => c.res.curve.map((p) => p.strategy_equity)),
            ];
            const minV = Math.min(...allVals);
            const maxV = Math.max(...allVals);
            const span = Math.max(1000, maxV - minV);
            const W = 900;
            const H = 205;
            const padX = 14;
            const padY = 18;
            const xOf = (i: number, n: number) => padX + (i / Math.max(1, n - 1)) * (W - padX * 2);
            const yOf = (v: number) => padY + ((maxV - v) / span) * (H - padY * 2);
            const benchPath = refCurve
              .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i, refCurve.length).toFixed(1)},${yOf(p.benchmark_equity).toFixed(1)}`)
              .join(' ');
            const winner = compareResults[0];
            return (
              <>
                <div className="fin-card" style={{ margin: 0 }}>
                  <div className="fin-card-head" style={{ flexWrap: 'wrap', gap: 6 }}>
                    <b>
                      🏆 6大经典策略同区间净值PK ({winner.res.start_date} ~ {winner.res.end_date} · 冠军：
                      <span className={winner.res.total_return_pct >= 0 ? 'up' : 'down'}>
                        {winner.label} {winner.res.total_return_pct >= 0 ? '+' : ''}
                        {winner.res.total_return_pct.toFixed(2)}%
                      </span>
                      )
                    </b>
                    <div style={{ display: 'flex', gap: 10, fontSize: 10.5, flexWrap: 'wrap' }}>
                      {compareResults.map((c) => (
                        <span key={c.id} style={{ color: STRAT_COLORS[c.id], fontWeight: 700 }}>
                          ━━ {c.label}
                        </span>
                      ))}
                      <span style={{ color: '#8c95a6' }}>┅┅ 买入持有</span>
                    </div>
                  </div>
                  <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: H, display: 'block', background: '#fff', borderRadius: 4, border: '1px solid #f0f0f0' }}>
                    <path d={benchPath} fill="none" stroke="#9aa3b2" strokeWidth="1.4" strokeDasharray="4 3" />
                    {compareResults.map((c, rank) => {
                      const d = c.res.curve
                        .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i, c.res.curve.length).toFixed(1)},${yOf(p.strategy_equity).toFixed(1)}`)
                        .join(' ');
                      return (
                        <path
                          key={c.id}
                          d={d}
                          fill="none"
                          stroke={STRAT_COLORS[c.id]}
                          strokeWidth={rank === 0 ? 2.4 : 1.5}
                          opacity={rank === 0 ? 1 : 0.82}
                        />
                      );
                    })}
                    <text x={padX + 2} y={13} fontSize="10" fill="#666" fontFamily="Consolas, monospace">高 {fmtMoney(maxV)}</text>
                    <text x={padX + 2} y={H - 4} fontSize="10" fill="#666" fontFamily="Consolas, monospace">低 {fmtMoney(minV)}</text>
                  </svg>
                </div>

                <div className="fin-card" style={{ margin: 0 }}>
                  <div className="fin-card-head">
                    <b>全策略风险收益横向排行榜（严格同参数 / A股 T+1 / 含真实佣金印花税滑点）</b>
                    <span className="muted mono" style={{ fontSize: 11 }}>
                      基准买入持有：{winner.res.benchmark_return_pct >= 0 ? '+' : ''}
                      {winner.res.benchmark_return_pct.toFixed(2)}%
                    </span>
                  </div>
                  <table className="data-table mono">
                    <thead>
                      <tr>
                        <th>排名</th>
                        <th>策略名称</th>
                        <th>累计收益</th>
                        <th>超额Alpha</th>
                        <th>最大回撤</th>
                        <th>夏普比率</th>
                        <th>Calmar</th>
                        <th>胜率 / 笔数</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {compareResults.map((c, idx) => {
                        const cal = c.res.max_drawdown_pct > 0.05 ? c.res.annualized_return_pct / c.res.max_drawdown_pct : 0;
                        return (
                          <tr key={c.id}>
                            <td style={{ fontWeight: 800, color: idx === 0 ? '#d46b08' : '#64748b' }}>
                              {idx === 0 ? '🥇 #1' : idx === 1 ? '🥈 #2' : idx === 2 ? '🥉 #3' : `#${idx + 1}`}
                            </td>
                            <td>
                              <span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: '50%', background: STRAT_COLORS[c.id], marginRight: 6 }} />
                              <b>{c.label}</b>
                            </td>
                            <td className={c.res.total_return_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                              {c.res.total_return_pct >= 0 ? '+' : ''}{c.res.total_return_pct.toFixed(2)}%
                            </td>
                            <td className={c.res.alpha_pct >= 0 ? 'up' : 'down'}>
                              {c.res.alpha_pct >= 0 ? '+' : ''}{c.res.alpha_pct.toFixed(2)}%
                            </td>
                            <td className="down">-{c.res.max_drawdown_pct.toFixed(2)}%</td>
                            <td>{c.res.sharpe_ratio.toFixed(2)}</td>
                            <td>{cal.toFixed(2)}</td>
                            <td className="muted">{c.res.win_rate_pct.toFixed(0)}% ({c.res.total_trades}笔)</td>
                            <td>
                              <button
                                className="ctrl-btn"
                                style={{ height: 22, padding: '0 8px', fontSize: 11 }}
                                onClick={() => {
                                  setStrategy(c.id);
                                  setResult(c.res);
                                  setLabMode('single');
                                }}
                              >
                                详情 →
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            );
          })()}

          {/* ==================== MODE 2: PARAMETER GRID OPTIMIZER ==================== */}
          {labMode === 'optimize' && optResult && (
            <div className="fin-card" style={{ margin: 0 }}>
              <div className="fin-card-head">
                <b>
                  <Sparkles size={13} color="#ff2436" style={{ marginRight: 4, verticalAlign: -2 }} />
                  网格寻优结果（共测试 {optResult.combinations_tested} 组参数 · 按 {optResult.metric} 降序排名）
                </b>
                <span className="mono up" style={{ fontWeight: 700 }}>
                  最优参数：{JSON.stringify(optResult.best_params)} (得分 {optResult.best_score.toFixed(2)})
                </span>
              </div>
              <table className="data-table mono">
                <thead>
                  <tr>
                    <th>排名</th>
                    <th>参数组合</th>
                    <th>累计收益</th>
                    <th>超额Alpha</th>
                    <th>夏普比率</th>
                    <th>索提诺/卡玛</th>
                    <th>最大回撤</th>
                    <th>胜率</th>
                    <th>交易次数</th>
                    <th>应用参数</th>
                  </tr>
                </thead>
                <tbody>
                  {optResult.candidates.map((c) => (
                    <tr key={c.rank}>
                      <td style={{ fontWeight: 700 }}>#{c.rank}</td>
                      <td>{Object.entries(c.params).map(([k, v]) => `${k}=${v}`).join(', ')}</td>
                      <td className={c.total_return_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                        {c.total_return_pct >= 0 ? '+' : ''}{c.total_return_pct.toFixed(2)}%
                      </td>
                      <td className={c.alpha_pct >= 0 ? 'up' : 'down'}>
                        {c.alpha_pct >= 0 ? '+' : ''}{c.alpha_pct.toFixed(2)}%
                      </td>
                      <td style={{ fontWeight: 700 }}>{c.sharpe_ratio.toFixed(2)}</td>
                      <td>{c.sortino_ratio.toFixed(2)} / {c.calmar_ratio.toFixed(2)}</td>
                      <td className="down">-{c.max_drawdown_pct.toFixed(2)}%</td>
                      <td>{c.win_rate_pct.toFixed(0)}%</td>
                      <td>{c.total_trades}</td>
                      <td>
                        <button
                          type="button"
                          className={`ctrl-btn ${c.rank === 1 ? 'danger' : ''}`}
                          style={{ height: 22, padding: '0 7px', fontSize: 10.5 }}
                          onClick={() => {
                            const nextParams = { ...c.params };
                            setCustomParams(nextParams);
                            setLabMode('single');
                            runCurrent('single', strategy, period, nextParams);
                          }}
                        >
                          ⚡回测
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* ==================== MODE 3: WALK-FORWARD OOS VALIDATION ==================== */}
          {labMode === 'walkforward' && wfResult && (
            <>
              <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: 'repeat(5, 1fr)', gap: 8 }}>
                <div className="fin-kpi">
                  <span className="fin-k">样本内均值收益</span>
                  <b className={`fin-v ${wfResult.is_avg_return_pct >= 0 ? 'up' : 'down'}`}>
                    {wfResult.is_avg_return_pct >= 0 ? '+' : ''}{wfResult.is_avg_return_pct.toFixed(2)}%
                  </b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">样本外复利收益(OOS)</span>
                  <b className={`fin-v ${wfResult.oos_compounded_return_pct >= 0 ? 'up' : 'down'}`}>
                    {wfResult.oos_compounded_return_pct >= 0 ? '+' : ''}{wfResult.oos_compounded_return_pct.toFixed(2)}%
                  </b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">样本外平均夏普</span>
                  <b className="fin-v">{wfResult.oos_avg_sharpe.toFixed(2)}</b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">Walk-Forward 效率</span>
                  <b className="fin-v">{wfResult.walk_forward_efficiency.toFixed(2)}</b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">过拟合评估</span>
                  <b className="fin-v" style={{ fontSize: 13 }}>{wfResult.overfit_risk_label}</b>
                </div>
              </div>
              {/* Walk-Forward IS vs OOS Grouped Return Bar Chart SVG */}
              {wfResult.folds.length > 0 && (() => {
                const folds = wfResult.folds;
                const W = 940;
                const H = 165;
                const pL = 44;
                const pR = 16;
                const pT = 18;
                const pB = 26;
                const cW = W - pL - pR;
                const cH = H - pT - pB;
                const allR = folds.flatMap((f) => [f.is_return_pct, f.oos_return_pct, 0]);
                const maxAbs = Math.max(4, ...allR.map((v) => Math.abs(v))) * 1.15;
                const yOf = (v: number) => pT + ((maxAbs - v) / (2 * maxAbs)) * cH;
                const y0 = yOf(0);
                const slotW = cW / Math.max(1, folds.length);
                const barW = Math.min(34, slotW * 0.24);
                return (
                  <div className="fin-card" style={{ margin: 0, padding: '8px 12px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, marginBottom: 4 }}>
                      <b>📊 滚动样本内 (IS) vs 样本外盲测 (OOS) 收益率对比（识别过拟合衰减）</b>
                      <span className="muted mono" style={{ fontSize: 11 }}>
                        <span style={{ color: '#1677ff', fontWeight: 700 }}>■ 样本内 IS</span> · <span style={{ color: '#ff2436', fontWeight: 700 }}>■ 样本外 OOS(正)</span> · <span style={{ color: '#009c67', fontWeight: 700 }}>■ 样本外 OOS(负)</span>
                      </span>
                    </div>
                    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 165, display: 'block', background: '#fafcff', borderRadius: 6, border: '1px solid #eef2f8' }}>
                      {[-maxAbs * 0.75, 0, maxAbs * 0.75].map((tv, idx) => (
                        <g key={idx}>
                          <line x1={pL} y1={yOf(tv)} x2={W - pR} y2={yOf(tv)} stroke={tv === 0 ? '#94a3b8' : '#e8edf5'} strokeWidth={tv === 0 ? 1.2 : 0.8} strokeDasharray={tv === 0 ? undefined : '4,4'} />
                          <text x={pL - 6} y={yOf(tv) + 3.5} textAnchor="end" fontSize={10} fill="#777">
                            {tv >= 0 ? '+' : ''}{tv.toFixed(0)}%
                          </text>
                        </g>
                      ))}
                      {folds.map((f, i) => {
                        const cx = pL + (i + 0.5) * slotW;
                        const yIs = yOf(f.is_return_pct);
                        const yOos = yOf(f.oos_return_pct);
                        const isTop = Math.min(y0, yIs);
                        const isH = Math.max(2, Math.abs(yIs - y0));
                        const oosTop = Math.min(y0, yOos);
                        const oosH = Math.max(2, Math.abs(yOos - y0));
                        const oosCol = f.oos_return_pct >= 0 ? '#ff2436' : '#009c67';
                        return (
                          <g key={f.fold}>
                            <rect x={cx - barW - 3} y={isTop} width={barW} height={isH} rx={3} fill="#1677ff" fillOpacity={0.82} />
                            <text x={cx - barW / 2 - 3} y={f.is_return_pct >= 0 ? isTop - 3 : isTop + isH + 10} textAnchor="middle" fontSize={9.5} fill="#1d39c4" fontWeight={700}>
                              {f.is_return_pct >= 0 ? '+' : ''}{f.is_return_pct.toFixed(1)}%
                            </text>
                            <rect x={cx + 3} y={oosTop} width={barW} height={oosH} rx={3} fill={oosCol} fillOpacity={0.88} />
                            <text x={cx + barW / 2 + 3} y={f.oos_return_pct >= 0 ? oosTop - 3 : oosTop + oosH + 10} textAnchor="middle" fontSize={9.5} fill={oosCol} fontWeight={700}>
                              {f.oos_return_pct >= 0 ? '+' : ''}{f.oos_return_pct.toFixed(1)}%
                            </text>
                            <text x={cx} y={H - 7} textAnchor="middle" fontSize={10.5} fill="#444" fontWeight={700}>
                              Fold {f.fold} ({f.test_start.slice(5)}~{f.test_end.slice(5)})
                            </text>
                          </g>
                        );
                      })}
                    </svg>
                  </div>
                );
              })()}
              <div className="fin-card" style={{ margin: 0 }}>
                <div className="fin-card-head">
                  <b>滚动样本内训练 → 样本外盲测 ({wfResult.folds_completed} 折)</b>
                </div>
                <table className="data-table mono">
                  <thead>
                    <tr>
                      <th>折次</th>
                      <th>训练集区间</th>
                      <th>盲测集区间</th>
                      <th>入选最优参数</th>
                      <th>样本内收益/夏普</th>
                      <th>样本外收益/夏普</th>
                      <th>样本外回撤</th>
                      <th>盲测交易</th>
                    </tr>
                  </thead>
                  <tbody>
                    {wfResult.folds.map((f) => (
                      <tr key={f.fold}>
                        <td>Fold {f.fold}</td>
                        <td className="muted">{f.train_start} ~ {f.train_end}</td>
                        <td className="muted">{f.test_start} ~ {f.test_end}</td>
                        <td>{Object.entries(f.selected_params).map(([k, v]) => `${k}=${v}`).join(', ')}</td>
                        <td>{f.is_return_pct.toFixed(2)}% / {f.is_sharpe.toFixed(2)}</td>
                        <td className={f.oos_return_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                          {f.oos_return_pct >= 0 ? '+' : ''}{f.oos_return_pct.toFixed(2)}% / {f.oos_sharpe.toFixed(2)}
                        </td>
                        <td className="down">-{f.oos_max_drawdown_pct.toFixed(2)}%</td>
                        <td>{f.oos_trades}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {/* ==================== MODE 4: MONTE CARLO BOOTSTRAP ==================== */}
          {labMode === 'montecarlo' && mcResult && (
            <>
              <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: 'repeat(5, 1fr)', gap: 8 }}>
                <div className="fin-kpi">
                  <span className="fin-k">盈利概率</span>
                  <b className="fin-v up" style={{ fontSize: 16 }}>{mcResult.prob_profit_pct.toFixed(1)}%</b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">P50 中位终值</span>
                  <b className="fin-v">{fmtMoney(mcResult.p50_terminal_equity)} ({mcResult.p50_return_pct >= 0 ? '+' : ''}{mcResult.p50_return_pct.toFixed(1)}%)</b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">P05 悲观 / P95 乐观</span>
                  <b className="fin-v">
                    {mcResult.p05_return_pct >= 0 ? '+' : ''}{mcResult.p05_return_pct.toFixed(1)}% / {mcResult.p95_return_pct >= 0 ? '+' : ''}{mcResult.p95_return_pct.toFixed(1)}%
                  </b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">P50 / P95 最大回撤</span>
                  <b className="fin-v down">-{mcResult.p50_max_drawdown_pct.toFixed(1)}% / -{mcResult.p95_max_drawdown_pct.toFixed(1)}%</b>
                </div>
                <div className="fin-kpi">
                  <span className="fin-k">深亏(&gt;{mcResult.ruin_threshold_pct}%)风险</span>
                  <b className={`fin-v ${mcResult.prob_ruin_pct > 10 ? 'up' : 'down'}`}>{mcResult.prob_ruin_pct.toFixed(1)}%</b>
                </div>
              </div>
              {/* Dual Institutional Monte Carlo Charts: Confidence Fan Cone + Terminal Return Distribution Histogram */}
              <div style={{ display: 'grid', gridTemplateColumns: '1.15fr 1fr', gap: 10 }}>
                {/* Left: Monte Carlo Equity Fan Cone SVG */}
                {(() => {
                  const fp = mcResult.fan_percentiles || {};
                  const p05 = fp.p05 || [];
                  const p25 = fp.p25 || [];
                  const p50 = fp.p50 || [];
                  const p75 = fp.p75 || [];
                  const p95 = fp.p95 || [];
                  const nPts = p50.length;
                  const W = 500;
                  const H = 205;
                  const pL = 52;
                  const pR = 14;
                  const pT = 16;
                  const pB = 26;
                  const cW = W - pL - pR;
                  const cH = H - pT - pB;
                  const ruinEq = mcResult.initial_cash * (1 - mcResult.ruin_threshold_pct / 100);
                  const allVals = [...p05, ...p95, mcResult.initial_cash, ruinEq];
                  const minV = Math.min(...allVals) * 0.98;
                  const maxV = Math.max(...allVals) * 1.02;
                  const span = Math.max(1000, maxV - minV);
                  const xOf = (i: number) => pL + (nPts <= 1 ? cW / 2 : (i / (nPts - 1)) * cW);
                  const yOf = (v: number) => pT + ((maxV - v) / span) * cH;
                  const bandPath = (hi: number[], lo: number[]) => {
                    if (hi.length < 2 || lo.length < 2) return '';
                    const top = hi.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
                    const bot = [...lo].reverse().map((v, k) => `L${xOf(lo.length - 1 - k).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
                    return `${top} ${bot} Z`;
                  };
                  const linePath = (arr: number[]) => arr.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
                  const actIdx = mcHoverStep !== null && mcHoverStep < nPts ? mcHoverStep : nPts - 1;
                  return (
                    <div className="fin-card" style={{ margin: 0, padding: '8px 10px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5, marginBottom: 4 }}>
                        <b>🌊 蒙特卡洛置信扇形锥 (P05–P95 / P25–P75 / P50)</b>
                        {nPts > 0 && actIdx >= 0 && (
                          <span className="mono muted" style={{ fontSize: 10.5 }}>
                            Step {actIdx}/{nPts - 1} · P50 <b style={{ color: '#ff2436' }}>{fmtMoney(p50[actIdx])}</b>
                          </span>
                        )}
                      </div>
                      {nPts >= 2 ? (
                        <svg
                          viewBox={`0 0 ${W} ${H}`}
                          style={{ width: '100%', height: 205, display: 'block', background: '#fafcff', borderRadius: 6, border: '1px solid #eef2f8', cursor: 'crosshair' }}
                          onMouseLeave={() => setMcHoverStep(null)}
                          onMouseMove={(e) => {
                            const rect = e.currentTarget.getBoundingClientRect();
                            const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                            const frac = Math.max(0, Math.min(1, (relX - pL) / Math.max(1, cW)));
                            setMcHoverStep(Math.round(frac * (nPts - 1)));
                          }}
                        >
                          {/* Y grid */}
                          {[maxV, (maxV + minV) / 2, minV].map((tv, i) => (
                            <g key={i}>
                              <line x1={pL} y1={yOf(tv)} x2={W - pR} y2={yOf(tv)} stroke="#eaeff6" strokeWidth={0.8} />
                              <text x={pL - 5} y={yOf(tv) + 3.5} textAnchor="end" fontSize={9.5} fill="#888">
                                {(tv / 1e4).toFixed(0)}万
                              </text>
                            </g>
                          ))}
                          {/* Outer 90% confidence cone (P05..P95) */}
                          <path d={bandPath(p95, p05)} fill="#1677ff" fillOpacity={0.12} />
                          {/* Inner 50% IQR cone (P25..P75) */}
                          {p25.length === nPts && p75.length === nPts && (
                            <path d={bandPath(p75, p25)} fill="#1677ff" fillOpacity={0.24} />
                          )}
                          {/* Initial cash baseline & ruin line */}
                          <line x1={pL} y1={yOf(mcResult.initial_cash)} x2={W - pR} y2={yOf(mcResult.initial_cash)} stroke="#94a3b8" strokeDasharray="4,3" strokeWidth={1} />
                          <line x1={pL} y1={yOf(ruinEq)} x2={W - pR} y2={yOf(ruinEq)} stroke="#cf1322" strokeDasharray="3,3" strokeWidth={1} strokeOpacity={0.75} />
                          <text x={W - pR - 2} y={yOf(ruinEq) - 3} textAnchor="end" fontSize={9} fill="#cf1322">
                            深亏线 (-{mcResult.ruin_threshold_pct}%)
                          </text>
                          {/* P05, P95 edge strokes & P50 median line */}
                          <path d={linePath(p95)} fill="none" stroke="#1677ff" strokeWidth={1.1} strokeOpacity={0.6} />
                          <path d={linePath(p05)} fill="none" stroke="#009c67" strokeWidth={1.1} strokeOpacity={0.65} />
                          <path d={linePath(p50)} fill="none" stroke="#ff2436" strokeWidth={2.2} />
                          {/* Hover crosshair */}
                          {actIdx >= 0 && (
                            <>
                              <line x1={xOf(actIdx)} y1={pT} x2={xOf(actIdx)} y2={pT + cH} stroke="#64748b" strokeDasharray="3,2" strokeWidth={1} />
                              <circle cx={xOf(actIdx)} cy={yOf(p50[actIdx])} r={3.5} fill="#ff2436" stroke="#fff" strokeWidth={1.2} />
                            </>
                          )}
                          <text x={pL} y={H - 7} fontSize={9.5} fill="#777">初始</text>
                          <text x={pL + cW / 2} y={H - 7} textAnchor="middle" fontSize={9.5} fill="#777">重采样路径进度 ({mcResult.sample_count} 步)</text>
                          <text x={W - pR} y={H - 7} textAnchor="end" fontSize={9.5} fill="#777">终点</text>
                        </svg>
                      ) : (
                        <div className="muted" style={{ padding: 24, textAlign: 'center', fontSize: 12 }}>暂无扇形路径数据</div>
                      )}
                      {nPts > 0 && actIdx >= 0 && (
                        <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, marginTop: 5, color: '#555' }}>
                          <span>P05: <b className="down">{fmtMoney(p05[actIdx])}</b></span>
                          {p25[actIdx] !== undefined && <span>P25: <b>{fmtMoney(p25[actIdx])}</b></span>}
                          <span>P50: <b className="up">{fmtMoney(p50[actIdx])}</b></span>
                          {p75[actIdx] !== undefined && <span>P75: <b>{fmtMoney(p75[actIdx])}</b></span>}
                          <span>P95: <b style={{ color: '#1677ff' }}>{fmtMoney(p95[actIdx])}</b></span>
                        </div>
                      )}
                    </div>
                  );
                })()}

                {/* Right: Terminal Return Distribution Histogram SVG */}
                {(() => {
                  const bins = mcResult.return_histogram || [];
                  const W = 440;
                  const H = 205;
                  const pL = 34;
                  const pR = 14;
                  const pT = 18;
                  const pB = 26;
                  const cW = W - pL - pR;
                  const cH = H - pT - pB;
                  const maxProb = Math.max(5, ...bins.map((b) => b.prob_pct)) * 1.18;
                  const slotW = cW / Math.max(1, bins.length);
                  const loMin = bins.length > 0 ? bins[0].bin_low_pct : -10;
                  const hiMax = bins.length > 0 ? bins[bins.length - 1].bin_high_pct : 10;
                  const xPct = (pct: number) => pL + ((pct - loMin) / Math.max(0.1, hiMax - loMin)) * cW;
                  return (
                    <div className="fin-card" style={{ margin: 0, padding: '8px 10px' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5, marginBottom: 4 }}>
                        <b>📊 {mcResult.simulations}次终点收益率分布直方图</b>
                        <span className="mono muted" style={{ fontSize: 10.5 }}>
                          原基线 <b style={{ color: '#1677ff' }}>{mcResult.baseline_return_pct >= 0 ? '+' : ''}{mcResult.baseline_return_pct.toFixed(1)}%</b>
                        </span>
                      </div>
                      {bins.length > 0 ? (
                        <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 205, display: 'block', background: '#fafcff', borderRadius: 6, border: '1px solid #eef2f8' }}>
                          {[maxProb * 0.85, maxProb * 0.45, 0].map((tv, i) => {
                            const y = pT + cH - (tv / maxProb) * cH;
                            return (
                              <g key={i}>
                                <line x1={pL} y1={y} x2={W - pR} y2={y} stroke="#eaeff6" strokeWidth={0.8} />
                                <text x={pL - 4} y={y + 3} textAnchor="end" fontSize={9.5} fill="#888">
                                  {tv.toFixed(0)}%
                                </text>
                              </g>
                            );
                          })}
                          {bins.map((b, i) => {
                            const bh = (b.prob_pct / maxProb) * cH;
                            const bx = pL + i * slotW + 1.5;
                            const bw = Math.max(4, slotW - 3);
                            const by = pT + cH - bh;
                            const col = b.bin_mid_pct >= 0 ? '#ff391a' : '#009c67';
                            return (
                              <g key={i}>
                                <rect x={bx} y={by} width={bw} height={Math.max(1, bh)} rx={2} fill={col} fillOpacity={0.78}>
                                  <title>{`${b.bin_low_pct.toFixed(1)}% ~ ${b.bin_high_pct.toFixed(1)}%: ${b.count}次 (${b.prob_pct.toFixed(1)}%)`}</title>
                                </rect>
                              </g>
                            );
                          })}
                          {/* 0% Break-even marker */}
                          {loMin < 0 && hiMax > 0 && (
                            <>
                              <line x1={xPct(0)} y1={pT} x2={xPct(0)} y2={pT + cH} stroke="#475569" strokeDasharray="3,3" strokeWidth={1.1} />
                              <text x={xPct(0)} y={pT - 4} textAnchor="middle" fontSize={9} fill="#475569" fontWeight={700}>0%</text>
                            </>
                          )}
                          {/* Baseline backtest return marker */}
                          {mcResult.baseline_return_pct >= loMin && mcResult.baseline_return_pct <= hiMax && (
                            <>
                              <line x1={xPct(mcResult.baseline_return_pct)} y1={pT} x2={xPct(mcResult.baseline_return_pct)} y2={pT + cH} stroke="#1677ff" strokeWidth={1.6} />
                              <circle cx={xPct(mcResult.baseline_return_pct)} cy={pT + 6} r={3} fill="#1677ff" />
                            </>
                          )}
                          <text x={pL} y={H - 7} fontSize={9.5} fill="#777">{loMin.toFixed(0)}%</text>
                          <text x={pL + cW / 2} y={H - 7} textAnchor="middle" fontSize={9.5} fill="#777">{((loMin + hiMax) / 2).toFixed(0)}%</text>
                          <text x={W - pR} y={H - 7} textAnchor="end" fontSize={9.5} fill="#777">
                            {hiMax >= 0 ? '+' : ''}{hiMax.toFixed(0)}%
                          </text>
                        </svg>
                      ) : (
                        <div className="muted" style={{ padding: 24, textAlign: 'center', fontSize: 12 }}>暂无直方图数据</div>
                      )}
                      <div className="mono muted" style={{ fontSize: 10.5, marginTop: 5, display: 'flex', justifyContent: 'space-between' }}>
                        <span>样本源: {mcResult.resampling_basis} ({mcResult.sample_count})</span>
                        <span>原回撤 -{mcResult.baseline_max_drawdown_pct.toFixed(1)}%</span>
                      </div>
                    </div>
                  );
                })()}
              </div>
            </>
          )}

          {/* ==================== MODE 5: MULTI-STOCK PORTFOLIO BACKTEST ==================== */}
          {labMode === 'portfolio' && portResult && (() => {
            const pts = portResult.curve || [];
            const W = 940;
            const H = 175;
            const pad = 16;
            const eqVals = pts.map((p) => p.strategy_equity);
            const bmVals = pts.map((p) => p.benchmark_equity);
            const allV = [...eqVals, ...bmVals, portResult.initial_cash];
            const minV = Math.min(...allV);
            const maxV = Math.max(...allV);
            const span = Math.max(100, maxV - minV);
            const xOf = (i: number) => pad + (pts.length <= 1 ? W - pad * 2 : (i / (pts.length - 1)) * (W - pad * 2));
            const yOf = (v: number) => pad + ((maxV - v) / span) * (H - pad * 2);
            const eqPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.strategy_equity).toFixed(1)}`).join(' ');
            const bmPath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(p.benchmark_equity).toFixed(1)}`).join(' ');
            return (
              <>
                <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: 'repeat(6, 1fr)', gap: 8 }}>
                  <div className="fin-kpi">
                    <span className="fin-k">组合总收益 / 终值</span>
                    <b className={`fin-v ${portResult.total_return_pct >= 0 ? 'up' : 'down'}`}>
                      {portResult.total_return_pct >= 0 ? '+' : ''}{portResult.total_return_pct.toFixed(2)}% ({fmtMoney(portResult.final_equity)})
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">等权基准 / Alpha</span>
                    <b className={`fin-v ${portResult.alpha_pct >= 0 ? 'up' : 'down'}`}>
                      {portResult.benchmark_return_pct >= 0 ? '+' : ''}{portResult.benchmark_return_pct.toFixed(1)}% / {portResult.alpha_pct >= 0 ? '+' : ''}{portResult.alpha_pct.toFixed(2)}%
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">年化收益</span>
                    <b className="fin-v">{portResult.annualized_return_pct >= 0 ? '+' : ''}{portResult.annualized_return_pct.toFixed(1)}%</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">组合最大回撤</span>
                    <b className="fin-v down">-{portResult.max_drawdown_pct.toFixed(2)}%</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">Sharpe / Sortino</span>
                    <b className="fin-v">{portResult.sharpe_ratio.toFixed(2)} / {portResult.sortino_ratio.toFixed(2)}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">公共对齐K线</span>
                    <b className="fin-v">{portResult.aligned_bars} 根 ({portResult.start_date}~{portResult.end_date})</b>
                  </div>
                </div>

                {pts.length >= 2 && (
                  <div className="fin-card" style={{ margin: 0, padding: 10 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, fontSize: 12, marginBottom: 4 }}>
                      <b>组合净值曲线（红线） vs 等权买入持有基准（灰虚线）</b>
                      {portHoverIdx !== null && pts[portHoverIdx] ? (() => {
                        const hp = pts[portHoverIdx];
                        const pRet = ((hp.strategy_equity / Math.max(1, portResult.initial_cash)) - 1) * 100;
                        const bRet = ((hp.benchmark_equity / Math.max(1, portResult.initial_cash)) - 1) * 100;
                        return (
                          <span className="mono" style={{ fontSize: 11, background: '#fff7e6', border: '1px solid #ffd591', borderRadius: 4, padding: '1px 7px' }}>
                            📅 <b>{hp.date}</b> · 组合 <b className={pRet >= 0 ? 'up' : 'down'}>{fmtMoney(hp.strategy_equity)} ({pRet >= 0 ? '+' : ''}{pRet.toFixed(1)}%)</b> · 基准 {bRet >= 0 ? '+' : ''}{bRet.toFixed(1)}%
                          </span>
                        );
                      })() : (
                        <span className="muted mono" style={{ fontSize: 11 }}>
                          累计费用 ¥{portResult.total_fees_paid.toFixed(2)}
                          {(portResult.total_impact_cost_rmb ?? 0) > 0 && ` · 冲击成本 ¥${(portResult.total_impact_cost_rmb ?? 0).toFixed(0)}`}
                          {' '}· Calmar {portResult.calmar_ratio.toFixed(2)}
                        </span>
                      )}
                    </div>
                    <svg
                      viewBox={`0 0 ${W} ${H}`}
                      style={{ width: '100%', height: 175, display: 'block', background: '#fff', border: '1px solid #f0f0f0', borderRadius: 4, cursor: 'crosshair' }}
                      onMouseLeave={() => setPortHoverIdx(null)}
                      onMouseMove={(e) => {
                        const rect = e.currentTarget.getBoundingClientRect();
                        const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
                        const frac = Math.max(0, Math.min(1, (relX - pad) / Math.max(1, W - pad * 2)));
                        setPortHoverIdx(Math.round(frac * (pts.length - 1)));
                      }}
                    >
                      <path d={bmPath} fill="none" stroke="#999" strokeDasharray="4 3" strokeWidth="1.4" />
                      <path d={eqPath} fill="none" stroke="#ff2436" strokeWidth="2.0" />
                      {portHoverIdx !== null && pts[portHoverIdx] && (
                        <g>
                          <line x1={xOf(portHoverIdx)} y1={pad} x2={xOf(portHoverIdx)} y2={H - pad} stroke="#1677ff" strokeDasharray="3 2" strokeWidth="1" opacity="0.75" />
                          <circle cx={xOf(portHoverIdx)} cy={yOf(pts[portHoverIdx].benchmark_equity)} r="3" fill="#fff" stroke="#888" strokeWidth="1.5" />
                          <circle cx={xOf(portHoverIdx)} cy={yOf(pts[portHoverIdx].strategy_equity)} r="4" fill="#fff" stroke="#ff2436" strokeWidth="2" />
                        </g>
                      )}
                      <text x={pad + 2} y={13} fontSize="10" fill="#666" fontFamily="Consolas, monospace">高 {fmtMoney(maxV)}</text>
                      <text x={pad + 2} y={H - 4} fontSize="10" fill="#666" fontFamily="Consolas, monospace">低 {fmtMoney(minV)}</text>
                    </svg>
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: '1.35fr 1fr', gap: 10, alignItems: 'start' }}>
                  <div className="fin-card" style={{ margin: 0, padding: 10 }}>
                    <b style={{ fontSize: 12.5 }}>各子仓业绩明细</b>
                    <div style={{ overflowX: 'auto', marginTop: 6 }}>
                      <table className="data-table mono" style={{ fontSize: 11 }}>
                        <thead>
                          <tr>
                            <th>标的</th>
                            <th>权重</th>
                            <th>分配</th>
                            <th>终值</th>
                            <th>策略</th>
                            <th>回撤</th>
                            <th>夏普</th>
                            <th>笔</th>
                          </tr>
                        </thead>
                        <tbody>
                          {portResult.sleeves.map((sl) => (
                            <tr key={sl.symbol}>
                              <td style={{ whiteSpace: 'nowrap' }}><b>{sl.name}</b> <span className="muted">{sl.symbol.slice(2)}</span></td>
                              <td>{sl.weight_pct.toFixed(0)}%</td>
                              <td>{fmtMoney(sl.allocated_cash)}</td>
                              <td>{fmtMoney(sl.final_equity)}</td>
                              <td className={sl.total_return_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                                {sl.total_return_pct >= 0 ? '+' : ''}{sl.total_return_pct.toFixed(1)}%
                              </td>
                              <td className="down">-{sl.max_drawdown_pct.toFixed(1)}%</td>
                              <td>{sl.sharpe_ratio.toFixed(2)}</td>
                              <td>{sl.total_trades}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Pearson Return Correlation Matrix Heatmap */}
                  {(() => {
                    const cm = portResult.correlation_matrix || {};
                    const syms = portResult.sleeves.map((s) => s.symbol);
                    const nameBySym = Object.fromEntries(portResult.sleeves.map((s) => [s.symbol, s.name]));
                    const offDiag: number[] = [];
                    syms.forEach((s1, i) => {
                      syms.forEach((s2, j) => {
                        if (j > i && cm[s1]?.[s2] !== undefined) offDiag.push(cm[s1][s2]);
                      });
                    });
                    const avgRho = offDiag.length > 0 ? offDiag.reduce((a, b) => a + b, 0) / offDiag.length : 0;
                    const divLabel = avgRho <= 0.25 ? '高度分散' : avgRho <= 0.55 ? '适度分散' : '高同向集中';
                    const divColor = avgRho <= 0.25 ? '#009c67' : avgRho <= 0.55 ? '#1677ff' : '#cf1322';
                    const cellStyle = (v: number, isDiag: boolean): React.CSSProperties => {
                      if (isDiag) return { background: '#f1f5f9', color: '#64748b', fontWeight: 700 };
                      const a = Math.min(0.85, Math.abs(v) * 0.85);
                      if (v >= 0) {
                        return {
                          background: `rgba(255, 36, 54, ${Math.max(0.06, a * 0.65).toFixed(2)})`,
                          color: a > 0.45 ? '#7f1d1d' : '#991b1b',
                          fontWeight: 700,
                        };
                      }
                      return {
                        background: `rgba(0, 156, 103, ${Math.max(0.06, a * 0.65).toFixed(2)})`,
                        color: a > 0.45 ? '#064e3b' : '#065f46',
                        fontWeight: 700,
                      };
                    };
                    return (
                      <div className="fin-card" style={{ margin: 0, padding: 10 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                          <b style={{ fontSize: 12.5 }}>🔥 收益相关性热力矩阵 (Pearson ρ)</b>
                          <span className="mono" style={{ fontSize: 11, fontWeight: 700, color: divColor }}>
                            均 ρ={avgRho >= 0 ? '+' : ''}{avgRho.toFixed(2)} · {divLabel}
                          </span>
                        </div>
                        {syms.length >= 2 ? (
                          <div style={{ overflowX: 'auto' }}>
                            <table className="data-table mono" style={{ fontSize: 10.5, textAlign: 'center' }}>
                              <thead>
                                <tr>
                                  <th style={{ textAlign: 'left', padding: '3px 5px' }}>标的</th>
                                  {syms.map((s) => (
                                    <th key={s} style={{ textAlign: 'center', padding: '3px 4px', whiteSpace: 'nowrap' }} title={`${nameBySym[s]} (${s})`}>
                                      {(nameBySym[s] || s).slice(0, 3)}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {syms.map((s1) => (
                                  <tr key={s1}>
                                    <td style={{ textAlign: 'left', fontWeight: 700, padding: '4px 5px', whiteSpace: 'nowrap' }}>
                                      {(nameBySym[s1] || s1).slice(0, 4)}
                                    </td>
                                    {syms.map((s2) => {
                                      const val = cm[s1]?.[s2] ?? (s1 === s2 ? 1.0 : 0.0);
                                      return (
                                        <td
                                          key={s2}
                                          style={{ ...cellStyle(val, s1 === s2), padding: '4px 4px', borderRadius: 2 }}
                                          title={`${nameBySym[s1]} vs ${nameBySym[s2]}: Pearson ρ = ${val.toFixed(3)}`}
                                        >
                                          {val >= 0 ? '+' : ''}{val.toFixed(2)}
                                        </td>
                                      );
                                    })}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <div className="muted" style={{ fontSize: 11.5, padding: 12 }}>暂无相关性矩阵数据</div>
                        )}
                      </div>
                    );
                  })()}
                </div>
              </>
            );
          })()}
        </div>
      </div>
    </div>
  );
};
