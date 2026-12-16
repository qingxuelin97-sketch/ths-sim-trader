import React, { useEffect, useState } from 'react';
import { api, fmtMoney } from '../api';
import type { OrderRecord, Side, SmartOrderSizeResponse } from '../types';

interface SmartSizerPopoverProps {
  symbol: string;
  stockName: string;
  side: Side;
  useMargin?: boolean;
  onApplyQty: (qty: number, summaryMsg: string) => void;
  onOrderSubmitted: (order: OrderRecord) => void;
  onOpenAlgoTab?: () => void;
  onNotify: (msg: string, level: 'ok' | 'err' | 'warn') => void;
  onClose: () => void;
}

const CONSTRAINT_CN: Record<string, string> = {
  RISK_BUDGET: '风险预算主导',
  CASH_LIMIT: '可用资金上限',
  POSITION_T1_LIMIT: 'T+1可卖持仓上限',
  BOOK_DEPTH_CAP: '五档深度35%保护',
  SLIPPAGE_CAP: '滑点上限保护',
  BOARD_MIN_LOT: '板块最小申报单位',
};

export const SmartSizerPopover: React.FC<SmartSizerPopoverProps> = ({
  symbol,
  stockName,
  side,
  useMargin = false,
  onApplyQty,
  onOrderSubmitted,
  onOpenAlgoTab,
  onNotify,
  onClose,
}) => {
  const [riskPct, setRiskPct] = useState<number>(2.0);
  const [stopLossPct, setStopLossPct] = useState<number>(3.0);
  const [takeProfitPct, setTakeProfitPct] = useState<number>(8.0);
  const [maxSlipBps, setMaxSlipBps] = useState<number>(25.0);
  const [result, setResult] = useState<SmartOrderSizeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [executingOco, setExecutingOco] = useState(false);

  const effMargin = Boolean(useMargin && side === 'BUY');

  useEffect(() => {
    let alive = true;
    const t = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await api.smartOrderSize({
          symbol,
          side,
          risk_budget_pct: riskPct,
          stop_loss_pct: stopLossPct,
          take_profit_pct: takeProfitPct,
          max_slippage_bps: maxSlipBps,
          max_book_participation_pct: 35.0,
          use_margin: effMargin,
          source_mode: 'AUTO',
        });
        if (alive) setResult(res);
      } catch {
        /* ignore transient fetch */
      } finally {
        if (alive) setLoading(false);
      }
    }, 120);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [symbol, side, riskPct, stopLossPct, takeProfitPct, maxSlipBps, effMargin]);

  const isStarBoard = symbol.startsWith('sh688') || symbol.startsWith('sh689') || result?.board === 'STAR';
  const isOddLotClear =
    side === 'SELL' &&
    Boolean(result && result.recommended_quantity > 0) &&
    (isStarBoard ? (result?.recommended_quantity ?? 0) < 200 : (result?.recommended_quantity ?? 0) % 100 !== 0);
  const fmtUnit = (q: number) => (isStarBoard || q % 100 !== 0 ? `${q}股` : `${Math.floor(q / 100)}手`);
  const marginActive = Boolean(effMargin && result?.margin_buying_power_applied);

  const rr = result?.risk_reward_ratio ?? +(takeProfitPct / Math.max(0.1, stopLossPct)).toFixed(2);
  const rrColor = rr >= 2.0 ? '#008758' : rr >= 1.2 ? '#ad6800' : '#cf1322';
  const rrBg = rr >= 2.0 ? '#f6ffed' : rr >= 1.2 ? '#fff7e6' : '#fff1f0';
  const rrBorder = rr >= 2.0 ? '#b7eb8f' : rr >= 1.2 ? '#ffd591' : '#ffa39e';
  const rrTag = rr >= 2.0 ? '优选' : rr >= 1.2 ? '均衡' : '偏低';

  const handleApply = () => {
    if (!result || result.recommended_quantity <= 0) return;
    onApplyQty(
      result.recommended_quantity,
      `智能算仓${marginActive ? '(⚡融资口径)' : ''}已填入 ${result.recommended_quantity}股（¥${(result.recommended_notional_rmb / 10000).toFixed(1)}万 · 盈亏比 ${rr.toFixed(2)}:1 · 预计滑点 ${result.expected_slippage_bps.toFixed(1)}bp）`,
    );
    onClose();
  };

  const handleBuyAndOco = async () => {
    if (!result || result.recommended_quantity <= 0 || side !== 'BUY' || executingOco) return;
    setExecutingOco(true);
    try {
      const order = await api.placeOrder({
        symbol,
        side: 'BUY',
        order_type: 'BEST_5_IOC',
        quantity: result.recommended_quantity,
        use_margin: marginActive || undefined,
        source: 'HUMAN',
      });
      onOrderSubmitted(order);
      if (order.status === 'REJECTED') {
        onNotify(`一键建仓被拒：${order.reject_reason}`, 'err');
        return;
      }
      const qtyForOco = order.filled_quantity > 0 ? order.filled_quantity : result.recommended_quantity;
      const tp = result.take_profit_price || +(result.ref_price * (1 + takeProfitPct / 100)).toFixed(2);
      const sl = result.stop_loss_price || +(result.ref_price * (1 - stopLossPct / 100)).toFixed(2);
      await api.createOcoOrder({
        symbol,
        quantity: qtyForOco,
        take_profit_price: tp,
        stop_loss_price: sl,
        order_type: 'MARKET_IOC',
        note: `智能算仓自动OCO(${marginActive ? '融资/' : ''}风险${riskPct}% / 盈亏比${rr.toFixed(2)}:1)`,
      });
      onNotify(
        `⚡ 已执行${marginActive ? '融资' : ''}买入 ${fmtUnit(qtyForOco)}并挂 OCO 双向单（止盈 ¥${tp.toFixed(2)} / 止损 ¥${sl.toFixed(2)}）`,
        'ok',
      );
      if (onOpenAlgoTab) onOpenAlgoTab();
      onClose();
    } catch (e: any) {
      onNotify(`一键买入+OCO失败：${e?.message || e}`, 'err');
    } finally {
      setExecutingOco(false);
    }
  };

  const pillBtn = (active: boolean): React.CSSProperties => ({
    border: active ? '1px solid #1677ff' : '1px solid #e4e7ed',
    background: active ? '#e6f4ff' : '#f7f8fa',
    color: active ? '#1677ff' : '#555',
    borderRadius: 4,
    padding: '1.5px 6px',
    fontSize: 10.5,
    fontWeight: active ? 700 : 500,
    cursor: 'pointer',
  });

  return (
    <div
      style={{
        position: 'fixed',
        left: 56,
        bottom: 36,
        width: 382,
        maxWidth: 'calc(100vw - 72px)',
        background: '#ffffff',
        border: '1px solid #d4d9e3',
        borderRadius: 8,
        boxShadow: '0 10px 30px rgba(0, 0, 0, 0.18)',
        zIndex: 96,
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
      }}
    >
      {/* Header */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '7px 10px',
          background: '#f7faff',
          borderBottom: '1px solid #e6eefc',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 5, minWidth: 0, flexWrap: 'wrap' }}>
          <span style={{ fontWeight: 700, fontSize: 12, color: '#1d39c4' }}>🎯 智能算仓 · 止损盈亏比风控舱</span>
          <span style={{ fontSize: 10.5, color: '#666', fontWeight: 600 }}>
            {stockName} ({side === 'BUY' ? '买' : '卖'})
          </span>
          {marginActive && (
            <span
              className="mono"
              style={{
                fontSize: 9.5,
                fontWeight: 700,
                padding: '0.5px 5px',
                borderRadius: 4,
                background: '#f9f0ff',
                color: '#722ed1',
                border: '1px solid #d3adf7',
              }}
              title="本次可用资金已计入两融融资购买力"
            >
              ⚡融资口径
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          style={{ border: 'none', background: 'transparent', color: '#888', fontSize: 13, fontWeight: 700, cursor: 'pointer' }}
        >
          ✕
        </button>
      </div>

      {/* Controls */}
      <div style={{ padding: '8px 10px', display: 'flex', flexDirection: 'column', gap: 6, fontSize: 11 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ color: '#666', width: 78, flexShrink: 0 }}>单笔风控预算</span>
          <div style={{ display: 'flex', gap: 4, flex: 1 }}>
            {[0.5, 1.0, 2.0, 3.0, 5.0].map((v) => (
              <button key={v} type="button" style={pillBtn(riskPct === v)} onClick={() => setRiskPct(v)}>
                {v}%
              </button>
            ))}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ color: '#666', width: 78, flexShrink: 0 }}>计划止损幅度</span>
          <div style={{ display: 'flex', gap: 4, flex: 1, alignItems: 'center' }}>
            {[2.0, 3.0, 5.0, 8.0].map((v) => (
              <button key={v} type="button" style={pillBtn(stopLossPct === v)} onClick={() => setStopLossPct(v)}>
                -{v}%
              </button>
            ))}
            {result?.stop_loss_price ? (
              <span className="mono down" style={{ marginLeft: 'auto', fontSize: 10.5, fontWeight: 700 }}>
                ¥{result.stop_loss_price.toFixed(2)}
              </span>
            ) : null}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ color: '#666', width: 78, flexShrink: 0 }}>目标止盈幅度</span>
          <div style={{ display: 'flex', gap: 4, flex: 1, alignItems: 'center' }}>
            {[5.0, 8.0, 12.0, 20.0].map((v) => (
              <button key={v} type="button" style={pillBtn(takeProfitPct === v)} onClick={() => setTakeProfitPct(v)}>
                +{v}%
              </button>
            ))}
            {result?.take_profit_price ? (
              <span className="mono up" style={{ marginLeft: 'auto', fontSize: 10.5, fontWeight: 700 }}>
                ¥{result.take_profit_price.toFixed(2)}
              </span>
            ) : null}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ color: '#666', width: 78, flexShrink: 0 }}>扫盘滑点上限</span>
          <div style={{ display: 'flex', gap: 4, flex: 1, alignItems: 'center' }}>
            {[10, 25, 50].map((v) => (
              <button key={v} type="button" style={pillBtn(maxSlipBps === v)} onClick={() => setMaxSlipBps(v)}>
                ≤{v}bp
              </button>
            ))}
            <span
              className="mono"
              style={{
                marginLeft: 'auto',
                padding: '1px 6px',
                borderRadius: 4,
                fontSize: 10.5,
                fontWeight: 700,
                background: rrBg,
                color: rrColor,
                border: `1px solid ${rrBorder}`,
              }}
            >
              盈亏比 {rr.toFixed(2)}:1 ({rrTag})
            </span>
          </div>
        </div>

        {/* Live 4-Constraint Calculation Summary Box */}
        <div
          style={{
            marginTop: 2,
            padding: '7px 8px',
            borderRadius: 6,
            background: '#f8f9fc',
            border: '1px solid #e6e9f0',
            display: 'flex',
            flexDirection: 'column',
            gap: 4,
          }}
        >
          {loading && !result ? (
            <div style={{ color: '#888', textAlign: 'center', padding: 6 }}>正在按实盘/仿真五档深度二分测算...</div>
          ) : result ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                <span style={{ color: '#555' }}>
                  建议仓位：
                  <b className="mono" style={{ fontSize: 13.5, color: '#1677ff' }}>
                    {result.recommended_quantity}股
                  </b>{' '}
                  <span className="mono muted">
                    {isOddLotClear
                      ? '(全清零股)'
                      : isStarBoard
                        ? '(科创板≥200+1股)'
                        : `(${Math.floor(result.recommended_quantity / 100)}手)`}
                  </span>
                </span>
                <span className="mono" style={{ fontWeight: 700, color: '#222' }}>
                  约 {fmtMoney(result.recommended_notional_rmb)}
                </span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5 }} className="mono">
                <span className="down">
                  最大预亏: <b>-{fmtMoney(result.max_loss_rmb ?? 0)}</b>
                </span>
                <span className="up">
                  目标预盈: <b>+{fmtMoney(result.target_profit_rmb ?? 0)}</b>
                </span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: '#666' }} className="mono">
                <span>
                  预计滑点 <b>{result.expected_slippage_bps.toFixed(1)}bp</b> · 占五档 <b>{result.book_participation_pct.toFixed(1)}%</b>
                </span>
                <span style={{ color: '#ad6800', fontWeight: 600 }}>
                  {CONSTRAINT_CN[result.binding_constraint] || result.binding_constraint}
                </span>
              </div>

              <div style={{ fontSize: 10, color: '#555' }}>
                推荐算法：<b style={{ color: '#1677ff' }}>{result.recommended_algo}</b>
                {result.suggested_slices > 1 ? `（建议拆 ${result.suggested_slices} 片降冲击）` : '（当前盘口深度充足，可一次直发）'}
              </div>

              {result.warnings.length > 0 && (
                <div style={{ fontSize: 10, color: '#ad6800', background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 4, padding: '3px 6px', lineHeight: 1.3 }}>
                  ⚠ {result.warnings[0]}
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>

      {/* Action Footer */}
      <div
        style={{
          display: 'flex',
          gap: 6,
          padding: '6px 10px 8px',
          borderTop: '1px solid #f0f1f4',
          background: '#fafafa',
        }}
      >
        <button
          type="button"
          disabled={!result || result.recommended_quantity <= 0}
          onClick={handleApply}
          style={{
            flex: 1,
            height: 28,
            borderRadius: 5,
            border: '1px solid #91caff',
            background: '#e6f4ff',
            color: '#1677ff',
            fontWeight: 700,
            fontSize: 11.5,
            cursor: 'pointer',
          }}
        >
          ✓ 填入股数 ({result ? fmtUnit(result.recommended_quantity) : '--'})
        </button>
        {side === 'BUY' && (
          <button
            type="button"
            disabled={!result || result.recommended_quantity <= 0 || executingOco}
            onClick={handleBuyAndOco}
            style={{
              flex: 1.25,
              height: 28,
              borderRadius: 5,
              border: 'none',
              background: marginActive ? 'linear-gradient(90deg, #722ed1, #cf1322)' : '#ff2436',
              color: '#ffffff',
              fontWeight: 700,
              fontSize: 11.5,
              cursor: 'pointer',
              opacity: executingOco ? 0.6 : 1,
            }}
            title={
              marginActive
                ? '立即按融资口径推荐安全股数市价扫五档融资买入，并自动下达 OCO 双向止盈止损保护单'
                : '立即按推荐安全股数市价扫五档买入，并自动下达 OCO 双向止盈止损保护单'
            }
          >
            {executingOco ? '执行中...' : marginActive ? '⚡ 融资买入并挂OCO' : '⚡ 买入并自动挂OCO'}
          </button>
        )}
      </div>
    </div>
  );
};
