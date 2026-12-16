import React, { useState } from 'react';
import { fmtMoney } from '../api';
import type { SimulateDaysResponse, SimulateDaysSymbolSummary } from '../types';

interface MultiDayDebriefModalProps {
  data: SimulateDaysResponse;
  busy: boolean;
  activeSymbol: string;
  onStepDays: (days: number) => void;
  onSelectSymbol: (sym: string) => void;
  onClose: () => void;
}

export const MultiDayDebriefModal: React.FC<MultiDayDebriefModalProps> = ({
  data,
  busy,
  activeSymbol,
  onStepDays,
  onSelectSymbol,
  onClose,
}) => {
  const sorted = [...(data.items || [])].sort((a, b) => b.total_return_pct - a.total_return_pct);
  const topGainers = sorted.slice(0, 6);
  const topLosers = [...sorted].reverse().slice(0, 6);
  const eqBefore = data.account_equity_before ?? 0;
  const eqAfter = data.account_equity_after ?? 0;
  const eqRet = data.account_return_pct ?? 0;
  const benchRet = data.benchmark_return_pct ?? 0;
  const maxDd = data.max_drawdown_pct ?? 0;
  const eqCurve = data.equity_curve || [];
  const alphaRet = +(eqRet - benchRet).toFixed(2);
  const triggered = data.triggered_algos || [];
  const catalysts = data.corporate_catalysts || [];
  const transitions = data.stage_transitions || [];
  const totalLuHits = data.total_limit_up_hits ?? sorted.reduce((s, x) => s + (x.limit_up_days || 0), 0);
  const totalLdHits = data.total_limit_down_hits ?? sorted.reduce((s, x) => s + (x.limit_down_days || 0), 0);
  const shiftedCount = sorted.filter((x) => x.stage_before_cn && x.stage_before_cn !== x.stage_after_cn).length || transitions.length;
  const upCnt = sorted.filter((x) => x.total_return_pct > 0.05).length;
  const dnCnt = sorted.filter((x) => x.total_return_pct < -0.05).length;

  const [heatTab, setHeatTab] = useState<'sector' | 'tier'>('sector');
  const [poolFilter, setPoolFilter] = useState<'ALL' | 'LU' | 'SHIFT' | 'BULL_SETUP'>('ALL');
  const [showFullPool, setShowFullPool] = useState(false);

  const renderRow = (it: SimulateDaysSymbolSummary) => {
    const isCur = it.symbol === activeSymbol;
    const isUp = it.total_return_pct >= 0;
    const lu = it.limit_up_days || 0;
    const ld = it.limit_down_days || 0;
    return (
      <button
        key={it.symbol}
        type="button"
        onClick={() => onSelectSymbol(it.symbol)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 4,
          padding: '3.5px 5px',
          borderRadius: 4,
          border: isCur ? '1px solid #ffccc7' : '1px solid transparent',
          background: isCur ? '#fff7f7' : 'transparent',
          cursor: 'pointer',
          textAlign: 'left',
          fontSize: 10.5,
          minWidth: 0,
        }}
        title={`点击立即切至 ${it.name} 日K 复盘主力画线（板块：${it.sector || '综合'} · 形态：${it.detected_patterns.join(' / ') || '稳步推进'}）`}
      >
        <div style={{ minWidth: 0, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          <span style={{ fontWeight: 700, color: '#222' }}>{it.name}</span>{' '}
          {lu > 0 && (
            <span style={{ fontSize: 9, padding: '0 3px', borderRadius: 3, background: '#ff2436', color: '#fff', fontWeight: 700, marginRight: 2 }}>
              {lu}板
            </span>
          )}
          {ld > 0 && (
            <span style={{ fontSize: 9, padding: '0 3px', borderRadius: 3, background: '#009c67', color: '#fff', fontWeight: 700, marginRight: 2 }}>
              {ld}跌
            </span>
          )}
          <span style={{ fontSize: 9.5, color: '#888' }}>{it.stage_after_cn}</span>
        </div>
        <span className={`mono ${isUp ? 'up' : 'down'}`} style={{ fontWeight: 700, flexShrink: 0 }}>
          {isUp ? '+' : ''}
          {it.total_return_pct.toFixed(1)}%
        </span>
      </button>
    );
  };

  return (
    <div
      style={{
        position: 'fixed',
        top: 50,
        right: 4,
        width: 396,
        maxWidth: 'calc(100vw - 16px)',
        maxHeight: 'calc(100vh - 88px)',
        background: '#ffffff',
        border: '1px solid #d4d9e3',
        borderRadius: 10,
        boxShadow: '0 14px 36px rgba(0, 0, 0, 0.18)',
        zIndex: 98,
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
          padding: '8px 12px',
          background: 'linear-gradient(90deg, #fff5f5 0%, #f7faff 100%)',
          borderBottom: '1px solid #eceef2',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontWeight: 800, fontSize: 13, color: '#cf1322' }}>
            ⏩ 多日推演战报 (D{data.trading_day_before ?? Math.max(1, data.trading_day_after - data.days_simulated)} → D{data.trading_day_after})
          </span>
          <span
            style={{
              background: '#fff1f0',
              border: '1px solid #ffa39e',
              color: '#cf1322',
              borderRadius: 10,
              padding: '0 6px',
              fontSize: 10.5,
              fontWeight: 700,
            }}
          >
            +{data.days_simulated}日 · {data.symbols_count}股
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button
            type="button"
            onClick={() => {
              const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
              const url = URL.createObjectURL(blob);
              const a = document.createElement('a');
              a.href = url;
              a.download = `multiday_debrief_D${data.trading_day_before ?? 1}_D${data.trading_day_after}.json`;
              a.click();
              URL.revokeObjectURL(url);
            }}
            style={{
              border: '1px solid #d9dfe8',
              background: '#ffffff',
              color: '#444',
              borderRadius: 4,
              padding: '1px 6px',
              fontSize: 10,
              fontWeight: 600,
              cursor: 'pointer',
            }}
            title="导出本次多日推演完整战报 JSON（含净值曲线、催化公告与全股明细）"
          >
            💾 导出
          </button>
          <button
            type="button"
            onClick={onClose}
            style={{ border: 'none', background: 'transparent', color: '#666', fontSize: 14, fontWeight: 700, cursor: 'pointer' }}
          >
            ✕
          </button>
        </div>
      </div>

      {/* Scrollable Body */}
      <div style={{ flex: 1, overflowY: 'auto', padding: '9px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
        {/* 4-Metric KPI Strip */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6 }} className="mono">
          <div style={{ background: '#f8f9fc', border: '1px solid #ebedf2', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 10, color: '#888' }}>期间账户净值变化</div>
            <div style={{ fontSize: 12.5, fontWeight: 700, color: '#222', marginTop: 1 }}>
              {eqAfter > 0 ? fmtMoney(eqAfter) : '--'}{' '}
              <span className={eqRet >= 0 ? 'up' : 'down'}>
                ({eqRet >= 0 ? '+' : ''}
                {eqRet.toFixed(2)}%)
              </span>
            </div>
            {eqBefore > 0 && <div style={{ fontSize: 9.5, color: '#999' }}>原 {fmtMoney(eqBefore)}</div>}
          </div>

          <div style={{ background: '#f8f9fc', border: '1px solid #ebedf2', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 10, color: '#888' }}>当前市场主线轮动</div>
            <div style={{ fontSize: 12, fontWeight: 700, color: '#1677ff', marginTop: 1 }}>
              {data.mainline_sector || '均衡轮动'}
            </div>
            <div style={{ fontSize: 9.5, color: '#666' }}>{data.mainline_phase_cn || '多板块分化'}</div>
          </div>

          <div style={{ background: '#f8f9fc', border: '1px solid #ebedf2', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 10, color: '#888' }}>主力K线做盘工艺</div>
            <div style={{ fontSize: 13, fontWeight: 800, color: '#008758', marginTop: 1 }}>
              {data.avg_kline_craftsmanship_score.toFixed(1)} <span style={{ fontSize: 10, fontWeight: 500 }}>/100</span>
            </div>
            <div style={{ fontSize: 9.5, color: '#666' }}>全市场五阶段剧本</div>
          </div>
        </div>

        {/* Multi-Day Market Breadth & Limit-Board Ecology Summary Strip */}
        <div
          className="mono"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 6,
            padding: '5px 8px',
            background: '#fffaf9',
            border: '1px solid #ffe4de',
            borderRadius: 6,
            fontSize: 10.5,
          }}
        >
          <span>
            涨跌比 <b className="up">{upCnt}涨</b> / <b className="down">{dnCnt}跌</b>
          </span>
          <span>
            🔥 涨停 <b className="up">{totalLuHits}</b> 次 · ❄️ 跌停 <b className="down">{totalLdHits}</b> 次
          </span>
          <span>
            🔄 切阶段 <b>{shiftedCount}</b> 股
          </span>
        </div>

        {/* Multi-Day Account Equity Curve vs Watchlist Benchmark SVG Chart */}
        {eqCurve.length >= 2 && (() => {
          const W = 356;
          const H = 82;
          const pL = 34;
          const pR = 10;
          const pT = 10;
          const pB = 18;
          const cW = W - pL - pR;
          const cH = H - pT - pB;
          const allVals = eqCurve.flatMap((pt) => [pt.equity_pct, pt.benchmark_pct, 0]);
          const rawMax = Math.max(...allVals);
          const rawMin = Math.min(...allVals);
          const span = Math.max(1.2, (rawMax - rawMin) * 1.18);
          const yMax = rawMax + (span - (rawMax - rawMin)) * 0.5;
          const yMin = yMax - span;
          const xOf = (idx: number) => pL + (cW * idx) / Math.max(1, eqCurve.length - 1);
          const yOf = (v: number) => pT + ((yMax - v) / Math.max(0.01, yMax - yMin)) * cH;
          const eqPts = eqCurve.map((pt, i) => `${xOf(i).toFixed(1)},${yOf(pt.equity_pct).toFixed(1)}`).join(' ');
          const bmPts = eqCurve.map((pt, i) => `${xOf(i).toFixed(1)},${yOf(pt.benchmark_pct).toFixed(1)}`).join(' ');
          const y0 = yOf(0);
          const eqColor = eqRet >= 0 ? '#ff2436' : '#009c67';
          const eqFill = eqRet >= 0 ? 'rgba(255,36,54,0.10)' : 'rgba(0,156,103,0.10)';
          const areaPath = `M ${xOf(0).toFixed(1)},${y0.toFixed(1)} ` +
            eqCurve.map((pt, i) => `L ${xOf(i).toFixed(1)},${yOf(pt.equity_pct).toFixed(1)}`).join(' ') +
            ` L ${xOf(eqCurve.length - 1).toFixed(1)},${y0.toFixed(1)} Z`;
          return (
            <div style={{ background: '#fcfdff', border: '1px solid #e6ebf5', borderRadius: 6, padding: '6px 8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 3, fontSize: 10 }}>
                <span style={{ fontWeight: 700, color: '#262626' }}>
                  📈 推演净值曲线 <span style={{ fontWeight: 400, color: '#722ed1' }}>vs 池基准</span>
                </span>
                <div className="mono" style={{ display: 'flex', gap: 7, fontSize: 10 }}>
                  <span style={{ color: '#722ed1' }}>
                    基准 {benchRet >= 0 ? '+' : ''}{benchRet.toFixed(2)}%
                  </span>
                  <span style={{ color: alphaRet >= 0 ? '#cf1322' : '#008758', fontWeight: 700 }}>
                    Alpha {alphaRet >= 0 ? '+' : ''}{alphaRet.toFixed(2)}%
                  </span>
                  <span style={{ color: '#666' }}>
                    回撤 -{maxDd.toFixed(2)}%
                  </span>
                </div>
              </div>
              <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', overflow: 'visible' }}>
                {/* Zero baseline */}
                <line x1={pL} y1={y0} x2={W - pR} y2={y0} stroke="#d9dfe8" strokeDasharray="3,2" strokeWidth="1" />
                {/* Y-axis min/max labels */}
                <text x={pL - 4} y={pT + 4} textAnchor="end" fontSize="8.5" fill="#8c8c8c" className="mono">
                  {yMax >= 0 ? '+' : ''}{yMax.toFixed(1)}%
                </text>
                <text x={pL - 4} y={pT + cH + 2} textAnchor="end" fontSize="8.5" fill="#8c8c8c" className="mono">
                  {yMin >= 0 ? '+' : ''}{yMin.toFixed(1)}%
                </text>
                {/* Equity area + Benchmark dashed line + Account solid curve */}
                <path d={areaPath} fill={eqFill} />
                <polyline fill="none" stroke="#722ed1" strokeWidth="1.4" strokeDasharray="4,2" points={bmPts} />
                <polyline fill="none" stroke={eqColor} strokeWidth="1.9" points={eqPts} />
                {/* Endpoint dots */}
                <circle
                  cx={xOf(eqCurve.length - 1)}
                  cy={yOf(eqCurve[eqCurve.length - 1].benchmark_pct)}
                  r="2.4"
                  fill="#722ed1"
                />
                <circle
                  cx={xOf(eqCurve.length - 1)}
                  cy={yOf(eqCurve[eqCurve.length - 1].equity_pct)}
                  r="2.8"
                  fill={eqColor}
                />
                {/* X-axis start/mid/end day ticks */}
                <text x={pL} y={H - 3} textAnchor="start" fontSize="8.5" fill="#8c8c8c" className="mono">
                  D{eqCurve[0].day}
                </text>
                {eqCurve.length >= 4 && (
                  <text x={xOf(Math.floor(eqCurve.length / 2))} y={H - 3} textAnchor="middle" fontSize="8.5" fill="#8c8c8c" className="mono">
                    D{eqCurve[Math.floor(eqCurve.length / 2)].day}
                  </text>
                )}
                <text x={W - pR} y={H - 3} textAnchor="end" fontSize="8.5" fill="#595959" fontWeight="700" className="mono">
                  D{eqCurve[eqCurve.length - 1].day}
                </text>
              </svg>
            </div>
          );
        })()}

        {/* Triggered OCO / Conditional Orders During Multi-Day Fast-Forward */}
        {triggered.length > 0 && (
          <div style={{ background: '#fffbe6', border: '1px solid #ffe58f', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#ad6800', marginBottom: 4 }}>
              🎯 推演期间自动触发 {triggered.length} 笔 OCO / 条件止盈止损单
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
              {triggered.map((tr) => (
                <button
                  key={`${tr.task_id}_${tr.trading_day}`}
                  type="button"
                  onClick={() => onSelectSymbol(tr.symbol)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 6,
                    border: 'none',
                    background: 'rgba(255,255,255,0.75)',
                    borderRadius: 4,
                    padding: '3px 6px',
                    cursor: 'pointer',
                    fontSize: 10.5,
                    textAlign: 'left',
                  }}
                >
                  <span>
                    <b style={{ color: '#cf1322' }}>[{tr.kind}]</b> <b>{tr.name}</b> {tr.side === 'SELL' ? '卖' : '买'}{' '}
                    {tr.symbol.startsWith('sh688') || tr.symbol.startsWith('sh689') || tr.filled_qty % 100 !== 0
                      ? `${tr.filled_qty}股`
                      : `${Math.floor(tr.filled_qty / 100)}手`}{' '}
                    @ <b className="mono">¥{tr.fill_price.toFixed(2)}</b>
                  </span>
                  <span style={{ color: '#888', fontSize: 10 }}>D{tr.trading_day}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Organic Multi-Day Corporate Catalysts & Gap Announcements */}
        {catalysts.length > 0 && (
          <div style={{ background: '#f5f3ff', border: '1px solid #ddd6fe', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#5b21b6', marginBottom: 4 }}>
              📰 期间突发公告与业绩催化 ({catalysts.length} 条 · 点看跳空日K)
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
              {catalysts.slice(0, 6).map((cat, idx) => {
                const isBull = cat.direction === 'BULL';
                const isBear = cat.direction === 'BEAR';
                const tagBg = isBull ? '#ff2436' : isBear ? '#009c67' : '#2563eb';
                return (
                  <button
                    key={`${cat.symbol}_${cat.trading_day}_${idx}`}
                    type="button"
                    onClick={() => onSelectSymbol(cat.symbol)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 6,
                      border: 'none',
                      background: 'rgba(255,255,255,0.86)',
                      borderRadius: 4,
                      padding: '3.5px 6px',
                      cursor: 'pointer',
                      fontSize: 10.5,
                      textAlign: 'left',
                      minWidth: 0,
                    }}
                    title={cat.headline}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0, flex: 1, overflow: 'hidden' }}>
                      <span
                        style={{
                          padding: '0.5px 4px',
                          borderRadius: 3,
                          background: tagBg,
                          color: '#fff',
                          fontSize: 9.5,
                          fontWeight: 700,
                          flexShrink: 0,
                        }}
                      >
                        {cat.event_tag}
                      </span>
                      <b style={{ color: '#1f2937', flexShrink: 0 }}>{cat.name}</b>
                      <span style={{ color: '#6b7280', fontSize: 10, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        缺口 {cat.gap_pct >= 0 ? '+' : ''}{cat.gap_pct.toFixed(1)}% · 量 {cat.volume_mult.toFixed(1)}x
                      </span>
                    </div>
                    <span className={`mono ${cat.day_return_pct >= 0 ? 'up' : 'down'}`} style={{ fontWeight: 700, flexShrink: 0 }}>
                      {cat.day_return_pct >= 0 ? '+' : ''}
                      {cat.day_return_pct.toFixed(1)}% · D{cat.trading_day}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Sector Rotation vs Cap-Tier Relative Return Heatmap (行业板块轮动 ↔ 市值风格切换) */}
        {sorted.length >= 2 && (() => {
          const TIER_CN: Record<string, string> = { MEGA: '大盘权重', MID: '中盘成长', SMALL: '小盘活跃', MICRO: '微盘题材' };
          const hasSector = sorted.some((x) => !!(x.sector && x.sector.trim()));
          const useSector = heatTab === 'sector' && hasSector;
          const groups = new Map<string, { label: string; sum: number; cnt: number; lu: number; leader: SimulateDaysSymbolSummary }>();
          for (const it of sorted) {
            const key = useSector ? (it.sector || '综合') : (it.cap_tier || 'MID');
            const lbl = useSector ? key : (TIER_CN[key] || key);
            const g = groups.get(key);
            if (!g) {
              groups.set(key, { label: lbl, sum: it.total_return_pct, cnt: 1, lu: it.limit_up_days || 0, leader: it });
            } else {
              g.sum += it.total_return_pct;
              g.cnt += 1;
              g.lu += it.limit_up_days || 0;
              if (it.total_return_pct > g.leader.total_return_pct) g.leader = it;
            }
          }
          const rows = Array.from(groups.entries())
            .map(([k, v]) => ({ key: k, label: v.label, avg: v.sum / Math.max(1, v.cnt), cnt: v.cnt, lu: v.lu, leader: v.leader }))
            .sort((a, b) => b.avg - a.avg)
            .slice(0, useSector ? 8 : 6);
          const maxAbs = Math.max(2.0, ...rows.map((r) => Math.abs(r.avg)));
          return (
            <div style={{ background: '#fafbfe', border: '1px solid #e8ecf4', borderRadius: 6, padding: '6px 8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4, gap: 6 }}>
                <span style={{ fontSize: 10.5, fontWeight: 700, color: '#333' }}>
                  🔥 {useSector ? '行业板块轮动热力' : '市值风格分化热力'}
                </span>
                {hasSector && (
                  <div style={{ display: 'flex', gap: 3 }}>
                    <button
                      type="button"
                      onClick={() => setHeatTab('sector')}
                      style={{
                        border: heatTab === 'sector' ? '1px solid #ff4d4f' : '1px solid #d9dfe8',
                        background: heatTab === 'sector' ? '#fff1f0' : '#fff',
                        color: heatTab === 'sector' ? '#cf1322' : '#666',
                        borderRadius: 4,
                        padding: '0 5px',
                        fontSize: 9.5,
                        fontWeight: 700,
                        cursor: 'pointer',
                      }}
                    >
                      板块轮动
                    </button>
                    <button
                      type="button"
                      onClick={() => setHeatTab('tier')}
                      style={{
                        border: heatTab === 'tier' ? '1px solid #ff4d4f' : '1px solid #d9dfe8',
                        background: heatTab === 'tier' ? '#fff1f0' : '#fff',
                        color: heatTab === 'tier' ? '#cf1322' : '#666',
                        borderRadius: 4,
                        padding: '0 5px',
                        fontSize: 9.5,
                        fontWeight: 700,
                        cursor: 'pointer',
                      }}
                    >
                      市值风格
                    </button>
                  </div>
                )}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                {rows.map((r) => {
                  const isUp = r.avg >= 0;
                  const pctW = Math.min(100, (Math.abs(r.avg) / maxAbs) * 100);
                  return (
                    <button
                      key={r.key}
                      type="button"
                      onClick={() => onSelectSymbol(r.leader.symbol)}
                      style={{
                        display: 'grid',
                        gridTemplateColumns: '76px 1fr 48px',
                        alignItems: 'center',
                        gap: 6,
                        border: 'none',
                        background: 'transparent',
                        padding: '1.5px 2px',
                        cursor: 'pointer',
                        textAlign: 'left',
                      }}
                      title={`点击跳转 ${r.label} 领涨龙头 ${r.leader.name} (${r.leader.total_return_pct >= 0 ? '+' : ''}${r.leader.total_return_pct.toFixed(1)}%)`}
                    >
                      <span style={{ fontSize: 10, fontWeight: 600, color: '#444', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {r.label}({r.cnt}){r.lu > 0 ? '🔥' : ''}
                      </span>
                      <div style={{ height: 8, background: '#eef1f6', borderRadius: 4, overflow: 'hidden' }}>
                        <div
                          style={{
                            height: '100%',
                            width: `${Math.max(6, pctW)}%`,
                            background: isUp ? 'linear-gradient(90deg, #ff7875, #ff2436)' : 'linear-gradient(90deg, #52c41a, #009c67)',
                            borderRadius: 4,
                          }}
                        />
                      </div>
                      <span className={`mono ${isUp ? 'up' : 'down'}`} style={{ fontSize: 10.5, fontWeight: 700, textAlign: 'right' }}>
                        {isUp ? '+' : ''}
                        {r.avg.toFixed(1)}%
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })()}

        {/* Side-by-Side Top Gainers vs Top Losers (Clickable -> Jumps to 日K!) */}
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 6 }}>
          <div style={{ minWidth: 0, overflow: 'hidden', border: '1px solid #ffecec', borderRadius: 6, padding: '5px 5px', background: '#fffafa' }}>
            <div style={{ fontSize: 10.5, fontWeight: 700, color: '#cf1322', marginBottom: 3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>📈 领涨龙头 (点看日K)</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>{topGainers.map(renderRow)}</div>
          </div>
          <div style={{ minWidth: 0, overflow: 'hidden', border: '1px solid #e6f7ee', borderRadius: 6, padding: '5px 5px', background: '#fafffc' }}>
            <div style={{ fontSize: 10.5, fontWeight: 700, color: '#008758', marginBottom: 3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>📉 领跌回调 (点看日K)</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>{topLosers.map(renderRow)}</div>
          </div>
        </div>

        {/* Main-Force Stage Transitions */}
        {transitions.length > 0 && (
          <div style={{ background: '#f7f9fc', border: '1px solid #e6ebf2', borderRadius: 6, padding: '6px 8px' }}>
            <div style={{ fontSize: 10.5, fontWeight: 700, color: '#333', marginBottom: 4 }}>
              🔄 主力剧本阶段切换 ({shiftedCount} 股)
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {transitions.slice(0, 8).map((line) => {
                const m = line.match(/\(([a-z]{2}\d{6})\)/);
                const sym = m ? m[1] : '';
                const clean = line.replace(/\([a-z]{2}\d{6}\)/, '');
                return (
                  <button
                    key={line}
                    type="button"
                    onClick={() => sym && onSelectSymbol(sym)}
                    style={{
                      border: '1px solid #d6e4ff',
                      background: '#f0f5ff',
                      color: '#1d39c4',
                      borderRadius: 4,
                      fontSize: 10,
                      padding: '1.5px 6px',
                      cursor: sym ? 'pointer' : 'default',
                    }}
                  >
                    {clean}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Expandable Full-Pool All-Stock Multi-Day Main-Force Breakdown */}
        {sorted.length > 0 && (() => {
          const filteredPool = sorted.filter((it) => {
            if (poolFilter === 'LU') return (it.limit_up_days || 0) > 0;
            if (poolFilter === 'SHIFT') return !!(it.stage_before_cn && it.stage_before_cn !== it.stage_after_cn);
            if (poolFilter === 'BULL_SETUP') {
              return ['GOLDEN_PIT_SHAKEOUT', 'BREAKOUT_RETEST', 'TREND_MARKUP'].includes(it.stage_after);
            }
            return true;
          });
          return (
            <div style={{ background: '#fafbfc', border: '1px solid #e6ebf2', borderRadius: 6, padding: '6px 8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <button
                  type="button"
                  onClick={() => setShowFullPool((v) => !v)}
                  style={{
                    border: 'none',
                    background: 'transparent',
                    padding: 0,
                    cursor: 'pointer',
                    fontSize: 10.5,
                    fontWeight: 700,
                    color: '#1d39c4',
                  }}
                >
                  📋 全池 {sorted.length} 股多日K线复盘 ({showFullPool ? '收起 ▲' : '展开 ▼'})
                </button>
                <span className="muted mono" style={{ fontSize: 9.5 }}>
                  工艺均值 {data.avg_kline_craftsmanship_score.toFixed(1)}
                </span>
              </div>
              {showFullPool && (
                <div style={{ marginTop: 6 }}>
                  <div style={{ display: 'flex', gap: 3, flexWrap: 'wrap', marginBottom: 5 }}>
                    {(
                      [
                        ['ALL', `全部(${sorted.length})`],
                        ['LU', `🔥涨停(${sorted.filter((x) => (x.limit_up_days || 0) > 0).length})`],
                        ['SHIFT', `🔄变盘(${sorted.filter((x) => x.stage_before_cn && x.stage_before_cn !== x.stage_after_cn).length})`],
                        ['BULL_SETUP', `🚀多头(${sorted.filter((x) => ['GOLDEN_PIT_SHAKEOUT', 'BREAKOUT_RETEST', 'TREND_MARKUP'].includes(x.stage_after)).length})`],
                      ] as const
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setPoolFilter(k)}
                        style={{
                          border: poolFilter === k ? '1px solid #1677ff' : '1px solid #d9dfe8',
                          background: poolFilter === k ? '#e6f4ff' : '#fff',
                          color: poolFilter === k ? '#1d39c4' : '#555',
                          borderRadius: 4,
                          padding: '1px 5px',
                          fontSize: 9.5,
                          fontWeight: 700,
                          cursor: 'pointer',
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <div style={{ maxHeight: 165, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {filteredPool.length === 0 ? (
                      <div className="muted" style={{ fontSize: 10.5, textAlign: 'center', padding: 6 }}>暂无匹配标的</div>
                    ) : (
                      filteredPool.map((it) => {
                        const up = it.total_return_pct >= 0;
                        const shifted = !!(it.stage_before_cn && it.stage_before_cn !== it.stage_after_cn);
                        return (
                          <button
                            key={it.symbol}
                            type="button"
                            onClick={() => onSelectSymbol(it.symbol)}
                            className="mono"
                            style={{
                              width: '100%',
                              display: 'grid',
                              gridTemplateColumns: 'minmax(0, 1.1fr) minmax(0, 1.15fr) 34px 48px',
                              alignItems: 'center',
                              gap: 4,
                              padding: '3px 5px',
                              border: 'none',
                              borderBottom: '1px solid #f0f2f5',
                              background: it.symbol === activeSymbol ? '#fff5f5' : '#fff',
                              cursor: 'pointer',
                              textAlign: 'left',
                              fontSize: 10,
                            }}
                            title={`点击查看 ${it.name} 日K · 板块:${it.sector || '综合'} · 形态:${it.detected_patterns.join('/') || '稳步推进'}`}
                          >
                            <span style={{ fontWeight: 700, color: '#1f2329', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {it.name}{(it.limit_up_days || 0) > 0 ? `🔥${it.limit_up_days}` : ''}
                            </span>
                            <span style={{ color: shifted ? '#1d39c4' : '#666', fontSize: 9.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {shifted ? `${it.stage_before_cn}→${it.stage_after_cn}` : it.stage_after_cn}
                            </span>
                            <span style={{ color: '#008758', textAlign: 'right' }}>{it.kline_craftsmanship_score.toFixed(0)}</span>
                            <span className={up ? 'up' : 'down'} style={{ fontWeight: 700, textAlign: 'right' }}>
                              {up ? '+' : ''}{it.total_return_pct.toFixed(1)}%
                            </span>
                          </button>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })()}
      </div>

      {/* Bottom Continuous Replay Stepper */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 6,
          padding: '7px 12px',
          background: '#fafafa',
          borderTop: '1px solid #eceef2',
        }}
      >
        <span style={{ fontSize: 10.5, color: '#666' }}>继续逐日/波段推演演练：</span>
        <div style={{ display: 'flex', gap: 5 }}>
          {[1, 5, 10, 20].map((d) => (
            <button
              key={d}
              type="button"
              disabled={busy}
              onClick={() => onStepDays(d)}
              style={{
                border: d === 5 ? '1px solid #ff4d4f' : '1px solid #d9dde5',
                background: d === 5 ? '#ff2436' : '#ffffff',
                color: d === 5 ? '#ffffff' : '#333333',
                borderRadius: 5,
                padding: '3px 9px',
                fontSize: 11,
                fontWeight: 700,
                cursor: busy ? 'wait' : 'pointer',
                opacity: busy ? 0.6 : 1,
              }}
            >
              {busy ? '...' : `+${d}日`}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
