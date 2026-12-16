import React, { useEffect, useState } from 'react';
import { Building2, Maximize2, RefreshCw, X } from 'lucide-react';
import { api } from '../api';
import type {
  CompanyFinancialsResponse,
  FinancialPeriodItem,
  MarginAndLhbResponse,
  OrderBookSnapshot,
  StockCalendarResponse,
} from '../types';

interface Props {
  symbol: string;
  orderbook: OrderBookSnapshot | null;
  onClose?: () => void;
}

function fmtYi(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '--';
  const abs = Math.abs(val);
  const sign = val < 0 ? '-' : '';
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(digits)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(1)}万`;
  return `${sign}${abs.toFixed(2)}`;
}

function fmtPct(val: number | null | undefined, signed = false): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '--';
  const prefix = signed && val > 0 ? '+' : '';
  return `${prefix}${val.toFixed(2)}%`;
}

function fmtDec(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '--';
  return val.toFixed(digits);
}

function yoyClass(val: number | null | undefined): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return 'muted';
  if (val > 0) return 'up';
  if (val < 0) return 'down';
  return 'flat';
}

const SEG_COLORS = ['#3366ff', '#ff391a', '#f59e0b', '#009c67', '#8b5cf6', '#06b6d4', '#ec4899'];

const RevenueProfitBars: React.FC<{ items: FinancialPeriodItem[]; tall?: boolean }> = ({ items, tall = false }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const ordered = items.slice(0, tall ? 8 : 6).reverse();
  if (ordered.length === 0) {
    return <div className="muted" style={{ padding: 14, textAlign: 'center', fontSize: 12 }}>暂无业绩数据</div>;
  }
  const maxVal = Math.max(
    1,
    ...ordered.map((r) => Math.max(Math.abs(r.revenue || 0), Math.abs(r.net_profit || 0))),
  );
  const barAreaH = tall ? 130 : 88;
  const activeR = hoverIdx !== null && ordered[hoverIdx] ? ordered[hoverIdx] : ordered[ordered.length - 1];

  return (
    <div onMouseLeave={() => setHoverIdx(null)}>
      <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, fontSize: 10.5, marginBottom: 6, flexWrap: 'wrap' }}>
        <span style={{ color: '#444', fontWeight: 700 }}>
          {activeR.report_name}: <span style={{ color: '#3366ff' }}>营收 {fmtYi(activeR.revenue)}</span> ·{' '}
          <span className={yoyClass(activeR.net_profit)}>净利 {fmtYi(activeR.net_profit)}</span>
        </span>
        <div style={{ display: 'flex', gap: 10, fontSize: 10.5 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#555' }}>
            <i style={{ width: 8, height: 8, borderRadius: 2, background: '#3366ff', display: 'inline-block' }} />
            营业总收入
          </span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#555' }}>
            <i style={{ width: 8, height: 8, borderRadius: 2, background: '#ff391a', display: 'inline-block' }} />
            归母净利润
          </span>
        </div>
      </div>
      <div
        className="mono"
        style={{
          display: 'grid',
          gridTemplateColumns: `repeat(${ordered.length}, 1fr)`,
          gap: tall ? 8 : 4,
          alignItems: 'end',
          paddingTop: 10,
        }}
      >
        {ordered.map((r, idx) => {
          const isHov = hoverIdx === idx;
          const revH = Math.max(3, Math.round((Math.abs(r.revenue || 0) / maxVal) * barAreaH));
          const npH = Math.max(3, Math.round((Math.abs(r.net_profit || 0) / maxVal) * barAreaH));
          const shortLbl = r.report_name
            .replace('单季', '')
            .replace('年报', '年')
            .replace('三季报', 'Q3')
            .replace('中报', '中')
            .replace('一季报', 'Q1');
          return (
            <div
              key={r.report_date + r.report_name}
              onMouseEnter={() => setHoverIdx(idx)}
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: 3,
                padding: '3px 2px',
                borderRadius: 5,
                background: isHov ? '#f0f7ff' : 'transparent',
                transition: 'background 0.12s',
                cursor: 'pointer',
              }}
              title={`${r.report_name}\n营收: ${fmtYi(r.revenue)} (${fmtPct(r.revenue_yoy_pct, true)})\n归母净利: ${fmtYi(r.net_profit)} (${fmtPct(r.net_profit_yoy_pct, true)})`}
            >
              <div style={{ display: 'flex', alignItems: 'flex-end', gap: 3, height: barAreaH + 14 }}>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                  <span style={{ fontSize: 9.5, color: '#666', marginBottom: 2 }}>
                    {r.revenue ? (r.revenue / 1e8).toFixed(0) : '--'}
                  </span>
                  <div
                    style={{
                      width: tall ? 16 : 11,
                      height: revH,
                      borderRadius: '3px 3px 0 0',
                      background: '#3366ff',
                    }}
                  />
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                  <span style={{ fontSize: 9.5, color: (r.net_profit || 0) < 0 ? '#009c67' : '#d4380d', marginBottom: 2 }}>
                    {r.net_profit ? (r.net_profit / 1e8).toFixed(0) : '--'}
                  </span>
                  <div
                    style={{
                      width: tall ? 16 : 11,
                      height: npH,
                      borderRadius: '3px 3px 0 0',
                      background: (r.net_profit || 0) < 0 ? '#009c67' : '#ff391a',
                    }}
                  />
                </div>
              </div>
              <div style={{ fontSize: 10, color: '#444', fontWeight: 600, whiteSpace: 'nowrap' }}>{shortLbl}</div>
              <div className={yoyClass(r.net_profit_yoy_pct)} style={{ fontSize: 9.5, whiteSpace: 'nowrap' }}>
                {r.net_profit_yoy_pct !== null && r.net_profit_yoy_pct !== undefined
                  ? `${r.net_profit_yoy_pct >= 0 ? '+' : ''}${r.net_profit_yoy_pct.toFixed(1)}%`
                  : '--'}
              </div>
            </div>
          );
        })}
      </div>
      <div className="muted" style={{ fontSize: 10, textAlign: 'right', marginTop: 4 }}>
        单位：亿元 · 底部百分比为归母净利同比增速
      </div>
    </div>
  );
};

const MarginTrendChart: React.FC<{ items: FinancialPeriodItem[] }> = ({ items }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const ordered = items
    .slice(0, 8)
    .reverse()
    .filter((r) => r.gross_margin_pct !== null || r.net_margin_pct !== null || r.roe_pct !== null);
  if (ordered.length < 2) {
    return <div className="muted" style={{ padding: 18, textAlign: 'center', fontSize: 12 }}>暂无多期盈利能力趋势数据</div>;
  }
  const W = 440;
  const H = 148;
  const pL = 36;
  const pR = 14;
  const pT = 14;
  const pB = 26;
  const cW = W - pL - pR;
  const cH = H - pT - pB;

  const series: Array<{ key: 'gross_margin_pct' | 'net_margin_pct' | 'roe_pct'; label: string; color: string }> = [
    { key: 'gross_margin_pct', label: '毛利率', color: '#f59e0b' },
    { key: 'net_margin_pct', label: '净利率', color: '#3366ff' },
    { key: 'roe_pct', label: '加权ROE', color: '#ff391a' },
  ];
  const allVals = ordered.flatMap((r) =>
    series.map((s) => r[s.key]).filter((v): v is number => v !== null && v !== undefined && Number.isFinite(v)),
  );
  if (allVals.length === 0) {
    return <div className="muted" style={{ padding: 18, textAlign: 'center', fontSize: 12 }}>暂无有效盈利比率</div>;
  }
  const rawMin = Math.min(0, ...allVals);
  const rawMax = Math.max(10, ...allVals);
  const span = Math.max(5, rawMax - rawMin);
  const yMin = rawMin - span * 0.06;
  const yMax = rawMax + span * 0.08;
  const xOf = (i: number) => pL + (ordered.length <= 1 ? cW / 2 : (i / (ordered.length - 1)) * cW);
  const yOf = (v: number) => pT + ((yMax - v) / Math.max(1e-6, yMax - yMin)) * cH;
  const yTicks = [yMax, (yMax + yMin) / 2, yMin];
  const activePt = hoverIdx !== null && ordered[hoverIdx] ? ordered[hoverIdx] : ordered[ordered.length - 1];

  return (
    <div>
      <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, fontSize: 10.5, marginBottom: 4, flexWrap: 'wrap' }}>
        <span style={{ color: '#444', fontWeight: 700 }}>
          {activePt.report_name}
          {hoverIdx !== null ? ' (光标定位)' : ' (最新)'}
        </span>
        <div style={{ display: 'flex', gap: 10 }}>
          {series.map((s) => {
            const v = activePt[s.key];
            return (
              <span key={s.key} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#555' }}>
                <i style={{ width: 9, height: 2.5, borderRadius: 2, background: s.color, display: 'inline-block' }} />
                {s.label}{' '}
                <b style={{ color: s.color }}>
                  {v !== null && v !== undefined && Number.isFinite(v) ? `${v.toFixed(1)}%` : '--'}
                </b>
              </span>
            );
          })}
        </div>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ width: '100%', height: 148, display: 'block', cursor: 'crosshair' }}
        onMouseLeave={() => setHoverIdx(null)}
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const svgX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * W;
          const t = Math.max(0, Math.min(1, (svgX - pL) / Math.max(1, cW)));
          setHoverIdx(Math.round(t * (ordered.length - 1)));
        }}
      >
        {yTicks.map((tv, idx) => {
          const yy = yOf(tv);
          return (
            <g key={idx}>
              <line x1={pL} y1={yy} x2={W - pR} y2={yy} stroke="#eef0f4" strokeDasharray="3 3" strokeWidth="1" />
              <text x={pL - 4} y={yy + 3.5} textAnchor="end" fontSize="9.5" fill="#888" fontFamily="Consolas, monospace">
                {tv.toFixed(0)}%
              </text>
            </g>
          );
        })}
        {yMin < 0 && yMax > 0 && (
          <line x1={pL} y1={yOf(0)} x2={W - pR} y2={yOf(0)} stroke="#d4d9e3" strokeWidth="1" />
        )}
        {hoverIdx !== null && (
          <line
            x1={xOf(hoverIdx)}
            y1={pT}
            x2={xOf(hoverIdx)}
            y2={pT + cH}
            stroke="rgba(22, 119, 255, 0.45)"
            strokeDasharray="3 2"
            strokeWidth="1"
          />
        )}
        {series.map((s) => {
          const pts = ordered
            .map((r, i) => ({ i, r, v: r[s.key] }))
            .filter((p): p is { i: number; r: FinancialPeriodItem; v: number } => p.v !== null && p.v !== undefined && Number.isFinite(p.v));
          if (pts.length === 0) return null;
          const d = pts.map((p, k) => `${k === 0 ? 'M' : 'L'}${xOf(p.i).toFixed(1)},${yOf(p.v).toFixed(1)}`).join(' ');
          return (
            <g key={s.key}>
              {pts.length >= 2 && <path d={d} fill="none" stroke={s.color} strokeWidth="2" />}
              {pts.map((p) => (
                <circle
                  key={`${s.key}-${p.i}`}
                  cx={xOf(p.i)}
                  cy={yOf(p.v)}
                  r={hoverIdx === p.i ? 4.4 : 3}
                  fill={hoverIdx === p.i ? s.color : '#ffffff'}
                  stroke={s.color}
                  strokeWidth="1.8"
                >
                  <title>{`${p.r.report_name} ${s.label}: ${p.v.toFixed(2)}%`}</title>
                </circle>
              ))}
            </g>
          );
        })}
        {ordered.map((r, i) => {
          const shortLbl = r.report_name
            .replace('单季', '')
            .replace('年报', '年')
            .replace('三季报', 'Q3')
            .replace('中报', '中')
            .replace('一季报', 'Q1');
          return (
            <text
              key={r.report_date + r.report_name}
              x={xOf(i)}
              y={H - 6}
              textAnchor="middle"
              fontSize="9.5"
              fontWeight={hoverIdx === i ? 700 : 400}
              fill={hoverIdx === i ? '#1677ff' : '#666'}
              fontFamily="Consolas, monospace"
            >
              {shortLbl}
            </text>
          );
        })}
      </svg>
    </div>
  );
};

const CashflowQualityChart: React.FC<{
  statements: CompanyFinancialsResponse['statements'];
  reports: FinancialPeriodItem[];
}> = ({ statements, reports }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const repByDate = new Map<string, FinancialPeriodItem>();
  reports.forEach((r) => {
    if (r.report_date && !repByDate.has(r.report_date)) repByDate.set(r.report_date, r);
  });
  const rows = statements
    .slice(0, 6)
    .reverse()
    .map((s) => {
      const rep = repByDate.get(s.report_date);
      const ocf = s.operating_cashflow ?? 0;
      const np = rep?.net_profit ?? null;
      const ratio = np && np > 0 ? ocf / np : null;
      return { date: s.report_date, label: s.report_date.slice(2, 7), ocf, np, ratio };
    });
  if (rows.length === 0) {
    return <div className="muted" style={{ padding: 18, textAlign: 'center', fontSize: 12 }}>暂无经营现金流历史明细</div>;
  }
  const maxVal = Math.max(1, ...rows.map((r) => Math.max(Math.abs(r.ocf), Math.abs(r.np || 0))));
  const barAreaH = 104;
  const activeCf = hoverIdx !== null && rows[hoverIdx] ? rows[hoverIdx] : rows[rows.length - 1];
  return (
    <div onMouseLeave={() => setHoverIdx(null)}>
      <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, fontSize: 10.5, marginBottom: 4, flexWrap: 'wrap' }}>
        <span style={{ color: '#444', fontWeight: 700 }}>
          {activeCf.date}: <span style={{ color: activeCf.ocf < 0 ? '#fa541c' : '#009c67' }}>OCF {fmtYi(activeCf.ocf)}</span>
          {activeCf.ratio !== null ? ` · 净现比 ${activeCf.ratio.toFixed(2)}x` : ''}
        </span>
        <div style={{ display: 'flex', gap: 10, fontSize: 10.5 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#555' }}>
            <i style={{ width: 8, height: 8, borderRadius: 2, background: '#009c67', display: 'inline-block' }} />
            经营现金流(OCF)
          </span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#555' }}>
            <i style={{ width: 8, height: 8, borderRadius: 2, background: '#3366ff', display: 'inline-block' }} />
            归母净利润
          </span>
        </div>
      </div>
      <div
        className="mono"
        style={{
          display: 'grid',
          gridTemplateColumns: `repeat(${rows.length}, 1fr)`,
          gap: 6,
          alignItems: 'end',
          paddingTop: 8,
        }}
      >
        {rows.map((r, idx) => {
          const isHov = hoverIdx === idx;
          const ocfH = Math.max(3, Math.round((Math.abs(r.ocf) / maxVal) * barAreaH));
          const npH = r.np !== null ? Math.max(3, Math.round((Math.abs(r.np) / maxVal) * barAreaH)) : 0;
          const ocfColor = r.ocf < 0 ? '#fa541c' : '#009c67';
          const npColor = (r.np || 0) < 0 ? '#94a3b8' : '#3366ff';
          const ratioCls = r.ratio === null ? 'muted' : r.ratio >= 1.0 ? 'up' : r.ratio >= 0.5 ? '' : 'down';
          return (
            <div
              key={r.date}
              onMouseEnter={() => setHoverIdx(idx)}
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: 3,
                padding: '3px 2px',
                borderRadius: 5,
                background: isHov ? '#f0f9f5' : 'transparent',
                transition: 'background 0.12s',
                cursor: 'pointer',
              }}
              title={`${r.date}\n经营现金流净额: ${fmtYi(r.ocf)}\n归母净利润: ${fmtYi(r.np)}\n净现比(OCF/NP): ${r.ratio !== null ? `${r.ratio.toFixed(2)}x` : '--'}`}
            >
              <div style={{ display: 'flex', alignItems: 'flex-end', gap: 3, height: barAreaH + 14 }}>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                  <span style={{ fontSize: 9.5, color: ocfColor, marginBottom: 2 }}>
                    {(r.ocf / 1e8).toFixed(0)}
                  </span>
                  <div style={{ width: 14, height: ocfH, borderRadius: '3px 3px 0 0', background: ocfColor }} />
                </div>
                {r.np !== null && (
                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                    <span style={{ fontSize: 9.5, color: '#555', marginBottom: 2 }}>
                      {(r.np / 1e8).toFixed(0)}
                    </span>
                    <div style={{ width: 14, height: npH, borderRadius: '3px 3px 0 0', background: npColor }} />
                  </div>
                )}
              </div>
              <div style={{ fontSize: 10, color: '#444', fontWeight: 600 }}>{r.label}</div>
              <div className={ratioCls} style={{ fontSize: 9.5, fontWeight: 600 }}>
                {r.ratio !== null ? `${r.ratio.toFixed(2)}x` : '--'}
              </div>
            </div>
          );
        })}
      </div>
      <div className="muted" style={{ fontSize: 10, textAlign: 'right', marginTop: 4 }}>
        单位：亿元 · 底部倍数为当期净现比 (OCF/归母净利)
      </div>
    </div>
  );
};

export const FinancialsPanel: React.FC<Props> = ({ symbol, orderbook, onClose }) => {
  const [data, setData] = useState<CompanyFinancialsResponse | null>(null);
  const [lhbMargin, setLhbMargin] = useState<MarginAndLhbResponse | null>(null);
  const [calendar, setCalendar] = useState<StockCalendarResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [periodMode, setPeriodMode] = useState<'quarter' | 'single' | 'annual'>('quarter');
  const [expanded, setExpanded] = useState(false);
  const [modalTab, setModalTab] = useState<'overview' | 'indicators' | 'statements' | 'dividends' | 'margin_lhb' | 'profile'>('overview');

  const fetchFin = async (sym: string) => {
    setLoading(true);
    setError('');
    try {
      const [res, ml, cal] = await Promise.all([
        api.getFinancials(sym),
        api.getMarginAndLhb(sym).catch(() => null),
        api.getStockCalendar(sym).catch(() => null),
      ]);
      setData(res);
      setLhbMargin(ml);
      setCalendar(cal);
    } catch (e: any) {
      setError(e?.message || '获取企业财务数据失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchFin(symbol);
  }, [symbol]);

  const singleList = data?.single_quarter_reports || [];
  const activeList =
    periodMode === 'annual'
      ? data?.annual_reports || []
      : periodMode === 'single'
        ? singleList
        : data?.reports || [];
  const latest = data?.reports?.[0] || data?.annual_reports?.[0] || null;
  const latestStmt = data?.statements?.[0] || null;
  const health = data?.health_summary || null;
  const dividends = data?.dividends || [];
  const marginList = lhbMargin?.margin_history || [];
  const lhbList = lhbMargin?.dragon_tiger || [];
  const latestMargin = marginList[0] || null;
  const latestLhb = lhbList[0] || null;

  // Prefer live/SIM dynamic valuation from orderbook, fallback to API response
  const livePe = orderbook?.pe_ttm || data?.pe_ttm || 0;
  const livePb = orderbook?.pb || data?.pb || 0;
  const liveMcap = orderbook?.market_cap_yi || data?.market_cap_yi || 0;
  const liveFcap = orderbook?.float_cap_yi || data?.float_cap_yi || 0;

  return (
    <>
      <aside className="right-drawer">
        <div className="drawer-header">
          <span className="drawer-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Building2 size={16} color="#ff2436" /> 财务 F10
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <button
              className="depth-toggle-pill"
              onClick={() => setExpanded(true)}
              title="全屏展开完整 F10 财报对比表"
              style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}
            >
              <Maximize2 size={11} /> 完整F10
            </button>
            <button
              className="drawer-close-btn"
              onClick={() => fetchFin(symbol)}
              title="刷新财务数据"
            >
              <RefreshCw size={13} className={loading ? 'spin' : ''} />
            </button>
            {onClose && (
              <button className="drawer-close-btn" onClick={onClose} title="收起侧栏以全屏看图">
                <X size={16} />
              </button>
            )}
          </div>
        </div>

        <div style={{ flex: 1, overflowY: 'auto', paddingBottom: 14 }}>
          {loading && !data ? (
            <div style={{ padding: 24, textAlign: 'center', color: '#888', fontSize: 12.5 }}>
              正在拉取 {symbol.slice(2)} 真实企业财报数据...
            </div>
          ) : error && !data ? (
            <div style={{ padding: 18, color: '#ff2436', fontSize: 12 }}>
              加载失败：{error}
              <div style={{ marginTop: 8 }}>
                <button className="ctrl-btn" onClick={() => fetchFin(symbol)}>重试</button>
              </div>
            </div>
          ) : data ? (
            <>
              {/* Company Title + Industry + Latest Report Pill */}
              <div style={{ padding: '4px 14px 8px 14px', borderBottom: '1px solid #f0f0f0' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                  <b style={{ fontSize: 13.5, color: '#1f1f1f' }}>{data.profile.org_name || data.name}</b>
                  {data.latest_report_name && (
                    <span className="tag-mini tag-up">{data.latest_report_name}</span>
                  )}
                </div>
                <div className="muted" style={{ fontSize: 11.5, marginTop: 3 }}>
                  {data.profile.industry || data.profile.csrc_industry || 'A股上市公司'}
                  {data.profile.province ? ` · ${data.profile.province}` : ''}
                </div>
              </div>

              {/* 1. Real-Time Valuation & Profitability KPI Grid */}
              <div className="fin-card">
                <div className="fin-card-head">
                  <b>实时估值与盈利核心</b>
                  <span className="muted" style={{ fontSize: 10.5 }}>{data.source}</span>
                </div>
                <div className="fin-kpi-grid mono">
                  <div className="fin-kpi">
                    <span className="fin-k">总市值</span>
                    <b className="fin-v">{liveMcap > 0 ? `${liveMcap.toFixed(1)}亿` : '--'}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">流通市值</span>
                    <b className="fin-v">{liveFcap > 0 ? `${liveFcap.toFixed(1)}亿` : '--'}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">市盈率(TTM)</span>
                    <b
                      className="fin-v"
                      style={livePe <= 0 && ((latest?.eps ?? 0) < 0 || (latest?.net_profit ?? 0) < 0) ? { color: '#d46b08' } : undefined}
                      title={livePe <= 0 && ((latest?.eps ?? 0) < 0 || (latest?.net_profit ?? 0) < 0) ? '最新报告期净利润/EPS为负，市盈率无意义' : undefined}
                    >
                      {livePe > 0 ? livePe.toFixed(2) : (latest?.eps ?? 0) < 0 || (latest?.net_profit ?? 0) < 0 ? '亏损' : '--'}
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">市净率(PB)</span>
                    <b
                      className="fin-v"
                      style={livePb <= 0 && (latest?.bps ?? 0) < 0 ? { color: '#cf1322' } : undefined}
                      title={livePb <= 0 && (latest?.bps ?? 0) < 0 ? `每股净资产为负 (BPS ¥${latest?.bps?.toFixed(2)})，资不抵债风险` : undefined}
                    >
                      {livePb > 0 ? livePb.toFixed(2) : (latest?.bps ?? 0) < 0 ? '资不抵债' : '--'}
                    </b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">ROE(加权)</span>
                    <b className={`fin-v ${yoyClass(latest?.roe_pct)}`}>{fmtPct(latest?.roe_pct)}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">销售毛利率</span>
                    <b className="fin-v">{fmtPct(latest?.gross_margin_pct)}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">销售净利率</span>
                    <b className="fin-v">{fmtPct(latest?.net_margin_pct)}</b>
                  </div>
                  <div className="fin-kpi">
                    <span className="fin-k">资产负债率</span>
                    <b
                      className="fin-v"
                      style={
                        latest?.debt_ratio_pct !== null &&
                        latest?.debt_ratio_pct !== undefined &&
                        latest?.gross_margin_pct !== null &&
                        latest.debt_ratio_pct >= 85
                          ? { color: '#cf1322' }
                          : undefined
                      }
                    >
                      {fmtPct(latest?.debt_ratio_pct)}
                    </b>
                  </div>
                </div>
                {health && (
                  <button
                    type="button"
                    onClick={() => {
                      setModalTab('overview');
                      setExpanded(true);
                    }}
                    className="mono"
                    style={{
                      marginTop: 8,
                      width: '100%',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 6,
                      padding: '6px 9px',
                      borderRadius: 6,
                      border: `1px solid ${health.quality_score >= 80 ? '#b7eb8f' : health.quality_score >= 62 ? '#91caff' : '#ffd591'}`,
                      background: health.quality_score >= 80 ? '#f6ffed' : health.quality_score >= 62 ? '#e6f4ff' : '#fffbe6',
                      cursor: 'pointer',
                      fontSize: 11,
                      color: '#222',
                    }}
                    title="点击展开完整 F10 查看杜邦 ROE 三因子拆解、盈利趋势与现金流含金量"
                  >
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                      <b style={{ color: health.quality_score >= 80 ? '#237804' : health.quality_score >= 62 ? '#0958d9' : '#ad6800' }}>
                        财报质量 {health.quality_score.toFixed(0)}分 ({health.quality_grade})
                      </b>
                      {health.ocf_to_net_profit_ratio !== null && (
                        <span style={{ color: '#555' }}>· 净现比 {health.ocf_to_net_profit_ratio.toFixed(2)}x</span>
                      )}
                    </span>
                    <span style={{ color: '#1677ff', fontWeight: 600 }}>杜邦拆解 →</span>
                  </button>
                )}
              </div>

              {/* 2. Latest Report Headline (Revenue / Net Profit / Deducted / EPS) */}
              {latest && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>{latest.report_name} 业绩速览</b>
                    <span className="muted mono" style={{ fontSize: 10.5 }}>{latest.report_date}</span>
                  </div>
                  <div className="fin-rows mono">
                    <div className="fin-row">
                      <span className="muted">营业总收入</span>
                      <span>
                        <b>{fmtYi(latest.revenue)}</b>{' '}
                        <span className={yoyClass(latest.revenue_yoy_pct)} style={{ fontSize: 11 }}>
                          ({fmtPct(latest.revenue_yoy_pct, true)})
                        </span>
                      </span>
                    </div>
                    <div className="fin-row">
                      <span className="muted">归母净利润</span>
                      <span>
                        <b>{fmtYi(latest.net_profit)}</b>{' '}
                        <span className={yoyClass(latest.net_profit_yoy_pct)} style={{ fontSize: 11 }}>
                          ({fmtPct(latest.net_profit_yoy_pct, true)})
                        </span>
                      </span>
                    </div>
                    <div className="fin-row">
                      <span className="muted">扣非净利润</span>
                      <span>
                        <b>{fmtYi(latest.deducted_net_profit)}</b>{' '}
                        <span className={yoyClass(latest.deducted_net_profit_yoy_pct)} style={{ fontSize: 11 }}>
                          ({fmtPct(latest.deducted_net_profit_yoy_pct, true)})
                        </span>
                      </span>
                    </div>
                    <div className="fin-row">
                      <span className="muted">基本每股收益 / BPS</span>
                      <span>
                        <b>¥{fmtDec(latest.eps)}</b> / ¥{fmtDec(latest.bps)}
                      </span>
                    </div>
                    <div className="fin-row">
                      <span className="muted">每股经营现金流</span>
                      <b className={yoyClass(latest.ocf_per_share)}>¥{fmtDec(latest.ocf_per_share)}</b>
                    </div>
                  </div>
                </div>
              )}

              {/* 3. Dual-Bar Chart (Quarterly vs Annual Switch) */}
              <div className="fin-card">
                <div className="fin-card-head">
                  <b>营收与归母净利趋势</b>
                  <div style={{ display: 'flex', gap: 3 }}>
                    <button
                      className={`fin-seg-btn ${periodMode === 'quarter' ? 'active' : ''}`}
                      onClick={() => setPeriodMode('quarter')}
                    >
                      报告期
                    </button>
                    {singleList.length > 0 && (
                      <button
                        className={`fin-seg-btn ${periodMode === 'single' ? 'active' : ''}`}
                        onClick={() => setPeriodMode('single')}
                      >
                        单季
                      </button>
                    )}
                    <button
                      className={`fin-seg-btn ${periodMode === 'annual' ? 'active' : ''}`}
                      onClick={() => setPeriodMode('annual')}
                    >
                      按年度
                    </button>
                  </div>
                </div>
                <RevenueProfitBars items={activeList} />
              </div>

              {/* 4. Balance Sheet & Cashflow Highlights */}
              {latestStmt && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>资产负债与现金流</b>
                    <span className="muted mono" style={{ fontSize: 10.5 }}>{latestStmt.report_date}</span>
                  </div>
                  <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: '1fr 1fr 1fr' }}>
                    <div className="fin-kpi">
                      <span className="fin-k">总资产</span>
                      <b className="fin-v">{fmtYi(latestStmt.total_assets, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">总负债</span>
                      <b className="fin-v">{fmtYi(latestStmt.total_liabilities, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">净资产</span>
                      <b className="fin-v">{fmtYi(latestStmt.total_equity, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">货币资金</span>
                      <b className="fin-v">{fmtYi(latestStmt.monetary_funds, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">存货</span>
                      <b className="fin-v">{fmtYi(latestStmt.inventory, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">应收账款</span>
                      <b className="fin-v">{fmtYi(latestStmt.accounts_receivable, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">经营现金流</span>
                      <b className={`fin-v ${yoyClass(latestStmt.operating_cashflow)}`}>
                        {fmtYi(latestStmt.operating_cashflow, 1)}
                      </b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">投资现金流</span>
                      <b className="fin-v">{fmtYi(latestStmt.investing_cashflow, 1)}</b>
                    </div>
                    <div className="fin-kpi">
                      <span className="fin-k">筹资现金流</span>
                      <b className="fin-v">{fmtYi(latestStmt.financing_cashflow, 1)}</b>
                    </div>
                  </div>
                </div>
              )}

              {/* 5. Main Business Segments */}
              {data.business_segments.length > 0 && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>主营业务构成</b>
                    <span className="muted" style={{ fontSize: 10.5 }}>收入占比</span>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {data.business_segments.slice(0, 6).map((seg, i) => {
                      const pct = Math.max(0, Math.min(100, seg.ratio_pct || 0));
                      return (
                        <div key={seg.name + i}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 2 }}>
                            <span style={{ color: '#222', fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 160 }}>
                              {seg.name}
                            </span>
                            <span className="mono" style={{ color: '#555' }}>
                              {fmtYi(seg.revenue, 1)} · <b>{pct.toFixed(1)}%</b>
                            </span>
                          </div>
                          <div style={{ height: 5, background: '#eef0f4', borderRadius: 3, overflow: 'hidden' }}>
                            <div
                              style={{
                                width: `${pct}%`,
                                height: '100%',
                                background: SEG_COLORS[i % SEG_COLORS.length],
                                borderRadius: 3,
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* 5.5 Dividend & Bonus Summary */}
              {dividends.length > 0 && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>
                      分红送转
                      {data.dividend_yield_ttm_pct !== null && data.dividend_yield_ttm_pct !== undefined && (
                        <span className="up mono" style={{ marginLeft: 6, fontSize: 11 }}>
                          股息率 {data.dividend_yield_ttm_pct.toFixed(2)}%
                        </span>
                      )}
                    </b>
                    <button
                      style={{ border: 'none', background: 'transparent', color: '#3366ff', fontSize: 11, cursor: 'pointer' }}
                      onClick={() => {
                        setModalTab('dividends');
                        setExpanded(true);
                      }}
                    >
                      全部({dividends.length}) →
                    </button>
                  </div>
                  <div className="fin-rows mono">
                    {dividends.slice(0, 3).map((d, i) => (
                      <div key={d.report_date + i} className="fin-row" style={{ alignItems: 'flex-start', gap: 8 }}>
                        <span className="muted" style={{ flexShrink: 0 }}>{d.report_date.slice(0, 7)}</span>
                        <span style={{ textAlign: 'right', color: '#222', fontSize: 11 }}>
                          <b>{d.plan_profile}</b>
                          {d.ex_dividend_date && <span className="muted"> · 除权 {d.ex_dividend_date}</span>}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 5.6 Real EastMoney Corporate Event Calendar */}
              {calendar && calendar.events.length > 0 && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>📅 公告与除权日历 ({calendar.events.length})</b>
                    <span className="muted" style={{ fontSize: 10.5 }}>{calendar.source}</span>
                  </div>
                  <div className="fin-rows mono">
                    {calendar.events.slice(0, 5).map((ev, i) => (
                      <div key={`${ev.event_date}-${i}`} className="fin-row" style={{ alignItems: 'flex-start', gap: 6 }}>
                        <span className="muted" style={{ flexShrink: 0 }}>{ev.event_date}</span>
                        <span style={{ textAlign: 'right', fontSize: 11, color: '#222' }}>
                          <b className={ev.event_type === 'EX_DIVIDEND' ? 'up' : ''}>{ev.title}</b> · {ev.detail}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 5.5 Margin Financing & Dragon-Tiger Highlights (两融余额 & 龙虎榜席位) */}
              {(latestMargin || latestLhb) && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>两融杠杆与龙虎榜</b>
                    <button
                      style={{ border: 'none', background: 'transparent', color: '#3366ff', fontSize: 11, cursor: 'pointer' }}
                      onClick={() => {
                        setModalTab('margin_lhb');
                        setExpanded(true);
                      }}
                    >
                      查看席位明细 →
                    </button>
                  </div>
                  {latestMargin && (
                    <div className="fin-kpi-grid mono" style={{ marginBottom: latestLhb ? 8 : 0 }}>
                      <div className="fin-kpi">
                        <span className="fin-k">融资余额</span>
                        <b className="fin-v">{fmtYi(latestMargin.rz_balance)}</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">融资净买入</span>
                        <b className={`fin-v ${yoyClass(latestMargin.rz_net)}`}>
                          {latestMargin.rz_net > 0 ? '+' : ''}
                          {fmtYi(latestMargin.rz_net)}
                        </b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">融券余额</span>
                        <b className="fin-v">{fmtYi(latestMargin.rq_balance)}</b>
                      </div>
                      <div className="fin-kpi">
                        <span className="fin-k">融资占流通比</span>
                        <b className="fin-v">{fmtPct(latestMargin.rz_float_ratio_pct)}</b>
                      </div>
                    </div>
                  )}
                  {latestLhb && (
                    <div
                      style={{
                        padding: '6px 8px',
                        borderRadius: 4,
                        background: '#fff7ed',
                        border: '1px solid #fed7aa',
                        fontSize: 11,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                        <b style={{ color: '#c2410c' }}>🐉 龙虎榜 ({latestLhb.trade_date})</b>
                        <b className={`mono ${yoyClass(latestLhb.net_amt)}`}>
                          净买 {latestLhb.net_amt > 0 ? '+' : ''}
                          {fmtYi(latestLhb.net_amt)}
                        </b>
                      </div>
                      <div className="muted" style={{ fontSize: 10.5, lineHeight: 1.4 }}>
                        {latestLhb.explanation || '异动上榜'}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 6. Compact Company Profile */}
              {data.profile.profile && (
                <div className="fin-card">
                  <div className="fin-card-head">
                    <b>公司概况</b>
                    <button
                      style={{ border: 'none', background: 'transparent', color: '#3366ff', fontSize: 11, cursor: 'pointer' }}
                      onClick={() => {
                        setModalTab('profile');
                        setExpanded(true);
                      }}
                    >
                      展开完整 F10 →
                    </button>
                  </div>
                  <div style={{ fontSize: 11.5, color: '#555', lineHeight: 1.55 }} className="mono">
                    {data.profile.chairman && <div>董事长：{data.profile.chairman} · 上市：{data.profile.listing_date || '--'}</div>}
                    {data.profile.employees && <div>员工人数：{data.profile.employees.toLocaleString('zh-CN')} 人</div>}
                  </div>
                  <div
                    style={{
                      marginTop: 6,
                      fontSize: 11.5,
                      color: '#666',
                      lineHeight: 1.55,
                      display: '-webkit-box',
                      WebkitLineClamp: 4,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }}
                  >
                    {data.profile.profile}
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>
      </aside>

      {/* ==================== EXPANDABLE FULL-SCREEN 10JQKA F10 MODAL ==================== */}
      {expanded && data && (
        <div className="f10-modal-backdrop" onClick={() => setExpanded(false)}>
          <div className="f10-modal" onClick={(e) => e.stopPropagation()}>
            <div className="f10-modal-head">
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <Building2 size={18} color="#ff2436" />
                <b style={{ fontSize: 17, color: '#1f1f1f' }}>
                  {data.name} ({data.code}) · 企业财务数据 F10
                </b>
                <span className="tag-mini tag-board">{data.profile.industry || data.profile.security_type}</span>
                {data.latest_report_name && <span className="tag-mini tag-up">{data.latest_report_name}</span>}
              </div>
              <button className="drawer-close-btn" onClick={() => setExpanded(false)}>
                <X size={18} />
              </button>
            </div>

            <div className="f10-modal-tabs">
              {(
                [
                  ['overview', '财务概览与趋势'],
                  ['indicators', '主要财务指标表'],
                  ['statements', '资产负债与现金流表'],
                  ['dividends', `分红送转记录 (${dividends.length})`],
                  ['margin_lhb', `两融/龙虎榜 (${marginList.length}/${lhbList.length})`],
                  ['profile', '主营构成与公司档案'],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  className={`chart-tab ${modalTab === k ? 'active' : ''}`}
                  onClick={() => setModalTab(k)}
                >
                  {lbl}
                </button>
              ))}
              <div style={{ marginLeft: 'auto', display: 'flex', gap: 6, alignItems: 'center' }}>
                <button
                  className={`fin-seg-btn ${periodMode === 'quarter' ? 'active' : ''}`}
                  onClick={() => setPeriodMode('quarter')}
                >
                  按报告期 ({data.reports.length})
                </button>
                {singleList.length > 0 && (
                  <button
                    className={`fin-seg-btn ${periodMode === 'single' ? 'active' : ''}`}
                    onClick={() => setPeriodMode('single')}
                  >
                    单季度 ({singleList.length})
                  </button>
                )}
                <button
                  className={`fin-seg-btn ${periodMode === 'annual' ? 'active' : ''}`}
                  onClick={() => setPeriodMode('annual')}
                >
                  按年度 ({data.annual_reports.length})
                </button>
              </div>
            </div>

            <div className="f10-modal-body">
              {modalTab === 'overview' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '1.15fr 1fr', gap: 16 }}>
                    <div className="fin-card" style={{ margin: 0 }}>
                      <div className="fin-card-head">
                        <b>营收与归母净利润趋势（{periodMode === 'annual' ? '年度' : periodMode === 'single' ? '单季度' : '报告期'}）</b>
                      </div>
                      <RevenueProfitBars items={activeList} tall />
                    </div>
                    <div className="fin-card" style={{ margin: 0 }}>
                      <div className="fin-card-head">
                        <b>实时估值与核心财务比率</b>
                      </div>
                      <div className="fin-kpi-grid mono" style={{ gridTemplateColumns: 'repeat(4, 1fr)', gap: 10 }}>
                        <div className="fin-kpi"><span className="fin-k">总市值</span><b className="fin-v">{liveMcap > 0 ? `${liveMcap.toFixed(1)}亿` : '--'}</b></div>
                        <div className="fin-kpi"><span className="fin-k">流通市值</span><b className="fin-v">{liveFcap > 0 ? `${liveFcap.toFixed(1)}亿` : '--'}</b></div>
                        <div className="fin-kpi">
                          <span className="fin-k">PE(TTM)</span>
                          <b className="fin-v" style={livePe <= 0 && ((latest?.eps ?? 0) < 0 || (latest?.net_profit ?? 0) < 0) ? { color: '#d46b08' } : undefined}>
                            {livePe > 0 ? livePe.toFixed(2) : (latest?.eps ?? 0) < 0 || (latest?.net_profit ?? 0) < 0 ? '亏损' : '--'}
                          </b>
                        </div>
                        <div className="fin-kpi">
                          <span className="fin-k">PB</span>
                          <b className="fin-v" style={livePb <= 0 && (latest?.bps ?? 0) < 0 ? { color: '#cf1322' } : undefined}>
                            {livePb > 0 ? livePb.toFixed(2) : (latest?.bps ?? 0) < 0 ? '资不抵债' : '--'}
                          </b>
                        </div>
                        <div className="fin-kpi"><span className="fin-k">ROE(加权)</span><b className={`fin-v ${yoyClass(latest?.roe_pct)}`}>{fmtPct(latest?.roe_pct)}</b></div>
                        <div className="fin-kpi"><span className="fin-k">毛利率</span><b className="fin-v">{fmtPct(latest?.gross_margin_pct)}</b></div>
                        <div className="fin-kpi"><span className="fin-k">净利率</span><b className="fin-v">{fmtPct(latest?.net_margin_pct)}</b></div>
                        <div className="fin-kpi">
                          <span className="fin-k">资产负债率</span>
                          <b
                            className="fin-v"
                            style={
                              latest?.debt_ratio_pct !== null &&
                              latest?.debt_ratio_pct !== undefined &&
                              latest?.gross_margin_pct !== null &&
                              latest.debt_ratio_pct >= 85
                                ? { color: '#cf1322' }
                                : undefined
                            }
                          >
                            {fmtPct(latest?.debt_ratio_pct)}
                          </b>
                        </div>
                        <div className="fin-kpi"><span className="fin-k">基本EPS</span><b className="fin-v">¥{fmtDec(latest?.eps)}</b></div>
                        <div className="fin-kpi"><span className="fin-k">每股净资产</span><b className="fin-v">¥{fmtDec(latest?.bps)}</b></div>
                        <div className="fin-kpi"><span className="fin-k">每股经营现金</span><b className="fin-v">¥{fmtDec(latest?.ocf_per_share)}</b></div>
                        <div className="fin-kpi"><span className="fin-k">流动/速动比</span><b className="fin-v">{fmtDec(latest?.current_ratio)}/{fmtDec(latest?.quick_ratio)}</b></div>
                      </div>
                    </div>
                  </div>

                  {/* Institutional DuPont ROE Decomposition & Financial Quality Scorecard */}
                  {health && (
                    <div
                      className="fin-card"
                      style={{
                        margin: 0,
                        background: 'linear-gradient(90deg, #fafcff 0%, #fffdf8 100%)',
                        border: '1px solid #e6ebf5',
                      }}
                    >
                      <div className="fin-card-head" style={{ flexWrap: 'wrap', gap: 8 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <b>🏆 机构级财报质量体检与杜邦 ROE 拆解</b>
                          <span
                            className="mono"
                            style={{
                              padding: '1px 8px',
                              borderRadius: 10,
                              fontSize: 11.5,
                              fontWeight: 800,
                              background: health.quality_score >= 80 ? '#f6ffed' : health.quality_score >= 62 ? '#e6f4ff' : '#fff7e6',
                              border: `1px solid ${health.quality_score >= 80 ? '#b7eb8f' : health.quality_score >= 62 ? '#91caff' : '#ffd591'}`,
                              color: health.quality_score >= 80 ? '#237804' : health.quality_score >= 62 ? '#0958d9' : '#ad6800',
                            }}
                          >
                            综合质量 {health.quality_score.toFixed(1)}/100 · {health.quality_grade}
                          </span>
                          {health.highlights.map((h) => (
                            <span
                              key={h}
                              style={{
                                fontSize: 10.5,
                                padding: '1px 6px',
                                borderRadius: 4,
                                background: '#e6f7ee',
                                color: '#007a50',
                                fontWeight: 600,
                              }}
                            >
                              ✓ {h}
                            </span>
                          ))}
                          {health.risk_flags.map((rf) => (
                            <span
                              key={rf}
                              style={{
                                fontSize: 10.5,
                                padding: '1px 6px',
                                borderRadius: 4,
                                background: '#fff1f0',
                                color: '#cf1322',
                                fontWeight: 600,
                              }}
                            >
                              ! {rf}
                            </span>
                          ))}
                        </div>
                        <span className="muted mono" style={{ fontSize: 10.5 }}>
                          口径：{health.report_date || latest?.report_date || '--'}
                        </span>
                      </div>

                      <div
                        className="mono"
                        style={{
                          display: 'grid',
                          gridTemplateColumns: '1fr auto 1fr auto 1fr auto 1.15fr 1fr 1fr',
                          gap: 8,
                          alignItems: 'center',
                          marginTop: 6,
                        }}
                      >
                        <div className="fin-kpi" style={{ background: '#ffffff', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">销售净利率</span>
                          <b className="fin-v" style={{ color: '#3366ff' }}>{fmtPct(health.dupont_net_margin_pct)}</b>
                        </div>
                        <span style={{ fontWeight: 800, color: '#999', fontSize: 14 }}>×</span>
                        <div className="fin-kpi" style={{ background: '#ffffff', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">年化资产周转</span>
                          <b className="fin-v">{health.dupont_asset_turnover !== null ? `${health.dupont_asset_turnover.toFixed(2)}x` : '--'}</b>
                        </div>
                        <span style={{ fontWeight: 800, color: '#999', fontSize: 14 }}>×</span>
                        <div className="fin-kpi" style={{ background: '#ffffff', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">权益乘数</span>
                          <b className="fin-v">{health.dupont_equity_multiplier !== null ? `${health.dupont_equity_multiplier.toFixed(2)}x` : '--'}</b>
                        </div>
                        <span style={{ fontWeight: 800, color: '#999', fontSize: 14 }}>=</span>
                        <div className="fin-kpi" style={{ background: '#fff5f5', border: '1px solid #ffccc7', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">杜邦隐含ROE(年化)</span>
                          <b className={`fin-v ${yoyClass(health.dupont_roe_implied_pct)}`}>{fmtPct(health.dupont_roe_implied_pct)}</b>
                        </div>
                        <div className="fin-kpi" style={{ background: '#ffffff', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">净现比 (OCF/NP)</span>
                          <b
                            className="fin-v"
                            style={{
                              color:
                                health.ocf_to_net_profit_ratio === null
                                  ? '#555'
                                  : health.ocf_to_net_profit_ratio >= 1.0
                                    ? '#009c67'
                                    : health.ocf_to_net_profit_ratio >= 0.5
                                      ? '#d46b08'
                                      : '#cf1322',
                            }}
                          >
                            {health.ocf_to_net_profit_ratio !== null ? `${health.ocf_to_net_profit_ratio.toFixed(2)}x` : '--'}
                          </b>
                        </div>
                        <div className="fin-kpi" style={{ background: '#ffffff', border: '1px solid #edf0f5', borderRadius: 6, padding: '7px 9px' }}>
                          <span className="fin-k">货币资金/总负债</span>
                          <b className="fin-v">
                            {health.cash_to_debt_ratio !== null ? `${(health.cash_to_debt_ratio * 100).toFixed(1)}%` : '--'}
                          </b>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Multi-Period Profitability Margins Trend + OCF vs Net Profit Quality Charts */}
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                    <div className="fin-card" style={{ margin: 0 }}>
                      <div className="fin-card-head">
                        <b>📈 盈利能力趋势（毛利率 / 净利率 / ROE）</b>
                      </div>
                      <MarginTrendChart items={activeList} />
                    </div>
                    <div className="fin-card" style={{ margin: 0 }}>
                      <div className="fin-card-head">
                        <b>💵 现金流含金量（经营现金流 OCF vs 归母净利润）</b>
                      </div>
                      <CashflowQualityChart
                        statements={data.statements}
                        reports={[...data.reports, ...data.annual_reports]}
                      />
                    </div>
                  </div>
                </div>
              )}

              {modalTab === 'indicators' && (
                <div style={{ overflowX: 'auto' }}>
                  <table className="data-table mono">
                    <thead>
                      <tr>
                        <th>财务指标</th>
                        {activeList.slice(0, 8).map((r) => (
                          <th key={r.report_date + r.report_name} style={{ textAlign: 'right' }}>
                            {r.report_name}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(
                        [
                          ['营业总收入', (r: FinancialPeriodItem) => fmtYi(r.revenue)],
                          ['营收同比增长', (r: FinancialPeriodItem) => fmtPct(r.revenue_yoy_pct, true), (r: FinancialPeriodItem) => yoyClass(r.revenue_yoy_pct)],
                          ...(periodMode === 'single'
                            ? ([['营收环比增速', (r: FinancialPeriodItem) => fmtPct(r.revenue_qoq_pct, true), (r: FinancialPeriodItem) => yoyClass(r.revenue_qoq_pct)]] as Array<[string, (r: FinancialPeriodItem) => string, ((r: FinancialPeriodItem) => string)?]>)
                            : []),
                          ['归母净利润', (r: FinancialPeriodItem) => fmtYi(r.net_profit)],
                          ['归母净利同比', (r: FinancialPeriodItem) => fmtPct(r.net_profit_yoy_pct, true), (r: FinancialPeriodItem) => yoyClass(r.net_profit_yoy_pct)],
                          ...(periodMode === 'single'
                            ? ([['归母净利环比', (r: FinancialPeriodItem) => fmtPct(r.net_profit_qoq_pct, true), (r: FinancialPeriodItem) => yoyClass(r.net_profit_qoq_pct)]] as Array<[string, (r: FinancialPeriodItem) => string, ((r: FinancialPeriodItem) => string)?]>)
                            : []),
                          ['扣非净利润', (r: FinancialPeriodItem) => fmtYi(r.deducted_net_profit)],
                          ['扣非净利同比', (r: FinancialPeriodItem) => fmtPct(r.deducted_net_profit_yoy_pct, true), (r: FinancialPeriodItem) => yoyClass(r.deducted_net_profit_yoy_pct)],
                          ['基本每股收益 (EPS)', (r: FinancialPeriodItem) => fmtDec(r.eps)],
                          ['每股净资产 (BPS)', (r: FinancialPeriodItem) => fmtDec(r.bps)],
                          ['每股经营现金流', (r: FinancialPeriodItem) => fmtDec(r.ocf_per_share)],
                          ['加权 ROE', (r: FinancialPeriodItem) => fmtPct(r.roe_pct)],
                          ['销售毛利率', (r: FinancialPeriodItem) => fmtPct(r.gross_margin_pct)],
                          ['销售净利率', (r: FinancialPeriodItem) => fmtPct(r.net_margin_pct)],
                          ['资产负债率', (r: FinancialPeriodItem) => fmtPct(r.debt_ratio_pct)],
                          ['流动比率', (r: FinancialPeriodItem) => fmtDec(r.current_ratio)],
                          ['速动比率', (r: FinancialPeriodItem) => fmtDec(r.quick_ratio)],
                        ] as Array<[string, (r: FinancialPeriodItem) => string, ((r: FinancialPeriodItem) => string)?]>
                      ).map(([label, fn, clsFn]) => (
                        <tr key={label}>
                          <td style={{ fontWeight: 600, color: '#222' }}>{label}</td>
                          {activeList.slice(0, 8).map((r) => (
                            <td
                              key={r.report_date + r.report_name}
                              className={clsFn ? clsFn(r) : ''}
                              style={{ textAlign: 'right', fontWeight: clsFn ? 600 : undefined }}
                            >
                              {fn(r)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {modalTab === 'statements' && (
                <div style={{ overflowX: 'auto' }}>
                  <table className="data-table mono">
                    <thead>
                      <tr>
                        <th>资产负债表 / 现金流量表核心科目</th>
                        {data.statements.map((s) => (
                          <th key={s.report_date} style={{ textAlign: 'right' }}>{s.report_date}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(
                        [
                          ['资产总计', (s) => fmtYi(s.total_assets)],
                          ['负债合计', (s) => fmtYi(s.total_liabilities)],
                          ['所有者权益合计（净资产）', (s) => fmtYi(s.total_equity)],
                          ['货币资金', (s) => fmtYi(s.monetary_funds)],
                          ['存货', (s) => fmtYi(s.inventory)],
                          ['应收账款', (s) => fmtYi(s.accounts_receivable)],
                          ['经营活动现金流净额', (s) => fmtYi(s.operating_cashflow)],
                          ['投资活动现金流净额', (s) => fmtYi(s.investing_cashflow)],
                          ['筹资活动现金流净额', (s) => fmtYi(s.financing_cashflow)],
                          ['现金及等价物净增加额', (s) => fmtYi(s.net_cash_change)],
                        ] as Array<[string, (s: CompanyFinancialsResponse['statements'][number]) => string]>
                      ).map(([label, fn]) => (
                        <tr key={label}>
                          <td style={{ fontWeight: 600, color: '#222' }}>{label}</td>
                          {data.statements.map((s) => (
                            <td key={s.report_date} style={{ textAlign: 'right' }}>{fn(s)}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {modalTab === 'dividends' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {dividends.length === 0 ? (
                    <div className="muted" style={{ padding: 24, textAlign: 'center' }}>暂无历史分红送转记录</div>
                  ) : (
                    <>
                      {(() => {
                        const cashDivs = dividends
                          .filter((d) => d.pretax_bonus_rmb !== null && d.pretax_bonus_rmb !== undefined && d.pretax_bonus_rmb > 0)
                          .slice(0, 10)
                          .reverse();
                        if (cashDivs.length === 0) return null;
                        const maxDiv = Math.max(0.1, ...cashDivs.map((d) => d.pretax_bonus_rmb || 0));
                        const cumDiv = cashDivs.reduce((s, d) => s + (d.pretax_bonus_rmb || 0), 0);
                        return (
                          <div className="fin-card" style={{ margin: 0, background: 'linear-gradient(180deg, #fffaf9 0%, #ffffff 100%)' }}>
                            <div className="fin-card-head">
                              <b>💰 历次每 10 股现金派息走势（税前 · 近 {cashDivs.length} 期）</b>
                              <span className="mono" style={{ fontSize: 11.5, color: '#cf1322', fontWeight: 700 }}>
                                累计每10股派现 ¥{cumDiv.toFixed(2)}
                                {data.dividend_yield_ttm_pct !== null && data.dividend_yield_ttm_pct !== undefined
                                  ? ` · TTM股息率 ${data.dividend_yield_ttm_pct.toFixed(2)}%`
                                  : ''}
                              </span>
                            </div>
                            <div
                              className="mono"
                              style={{
                                display: 'grid',
                                gridTemplateColumns: `repeat(${cashDivs.length}, minmax(0, 1fr))`,
                                gap: 8,
                                alignItems: 'end',
                                paddingTop: 10,
                              }}
                            >
                              {cashDivs.map((d, idx) => {
                                const v = d.pretax_bonus_rmb || 0;
                                const hPx = Math.max(6, Math.round((v / maxDiv) * 84));
                                return (
                                  <div
                                    key={d.report_date + idx}
                                    style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3 }}
                                    title={`${d.report_date}: ${d.plan_profile}`}
                                  >
                                    <span style={{ fontSize: 10, color: '#cf1322', fontWeight: 700 }}>¥{v.toFixed(1)}</span>
                                    <div
                                      style={{
                                        width: '58%',
                                        maxWidth: 34,
                                        height: hPx,
                                        borderRadius: '4px 4px 0 0',
                                        background: 'linear-gradient(180deg, #ff4d4f 0%, #ff7875 100%)',
                                      }}
                                    />
                                    <span className="muted" style={{ fontSize: 9.5, whiteSpace: 'nowrap' }}>
                                      {d.report_date.slice(2, 7)}
                                    </span>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        );
                      })()}
                      <div style={{ overflowX: 'auto' }}>
                        <table className="data-table mono">
                          <thead>
                            <tr>
                              <th>报告期</th>
                              <th>分红送转方案</th>
                              <th style={{ textAlign: 'right' }}>每10股派现(税前)</th>
                              <th>股权登记日</th>
                              <th>除权除息日</th>
                              <th>实施进度</th>
                            </tr>
                          </thead>
                          <tbody>
                            {dividends.map((d, i) => (
                              <tr key={d.report_date + i}>
                                <td style={{ fontWeight: 600 }}>{d.report_date}</td>
                                <td style={{ color: '#222', fontWeight: 600 }}>{d.plan_profile}</td>
                                <td style={{ textAlign: 'right' }} className="up">
                                  {d.pretax_bonus_rmb !== null && d.pretax_bonus_rmb !== undefined ? `¥${d.pretax_bonus_rmb.toFixed(2)}` : '--'}
                                </td>
                                <td className="muted">{d.record_date || '--'}</td>
                                <td className="muted">{d.ex_dividend_date || '--'}</td>
                                <td>
                                  <span className={`tag-mini ${d.progress.includes('实施') ? 'tag-up' : 'tag-board'}`}>
                                    {d.progress || '--'}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                </div>
              )}

              {modalTab === 'margin_lhb' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                  <div className="fin-card" style={{ margin: 0 }}>
                    <div className="fin-card-head">
                      <b>融资融券交易明细（近 {marginList.length} 个交易日）</b>
                      <span className="muted" style={{ fontSize: 11 }}>{lhbMargin?.source || '东方财富两融'}</span>
                    </div>
                    {marginList.length === 0 ? (
                      <div className="muted" style={{ padding: 14, textAlign: 'center' }}>该标的非两融标的或暂无近期融资融券数据</div>
                    ) : (
                      <>
                        {marginList.length >= 2 && (() => {
                          const ordered = marginList.slice(0, 15).reverse();
                          const W = 720;
                          const H = 122;
                          const pL = 56;
                          const pR = 14;
                          const pT = 14;
                          const pB = 22;
                          const cW = W - pL - pR;
                          const cH = H - pT - pB;
                          const bals = ordered.map((m) => m.rz_balance || 0);
                          const minB = Math.min(...bals);
                          const maxB = Math.max(...bals);
                          const bSpan = Math.max(1e6, (maxB - minB) * 1.25);
                          const bLo = minB - bSpan * 0.1;
                          const bHi = bLo + bSpan;
                          const maxNet = Math.max(1e5, ...ordered.map((m) => Math.abs(m.rz_net || 0)));
                          const xOf = (i: number) => pL + (ordered.length <= 1 ? cW / 2 : (i / (ordered.length - 1)) * cW);
                          const yBal = (v: number) => pT + ((bHi - v) / bSpan) * (cH * 0.65);
                          const barBaseY = pT + cH * 0.84;
                          const barMaxH = cH * 0.24;
                          const pathD = ordered.map((m, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yBal(m.rz_balance).toFixed(1)}`).join(' ');
                          const netSum = ordered.reduce((s, m) => s + (m.rz_net || 0), 0);
                          return (
                            <div style={{ marginBottom: 10, padding: '6px 8px', background: '#fafcff', border: '1px solid #e6ebf5', borderRadius: 6 }}>
                              <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, marginBottom: 4 }}>
                                <span>
                                  <b style={{ color: '#1677ff' }}>━━ 融资余额走势</b>{' '}
                                  <span className="muted">({fmtYi(ordered[0].rz_balance)} → {fmtYi(ordered[ordered.length - 1].rz_balance)})</span>
                                </span>
                                <span>
                                  区间累计净买入{' '}
                                  <b className={netSum >= 0 ? 'up' : 'down'}>
                                    {netSum >= 0 ? '+' : ''}{fmtYi(netSum)}
                                  </b>
                                </span>
                              </div>
                              <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 122, display: 'block' }}>
                                <line x1={pL} y1={barBaseY} x2={W - pR} y2={barBaseY} stroke="#e2e8f0" strokeWidth="1" />
                                <text x={pL - 5} y={pT + 4} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">
                                  {fmtYi(bHi, 1)}
                                </text>
                                <text x={pL - 5} y={pT + cH * 0.65} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">
                                  {fmtYi(bLo, 1)}
                                </text>
                                {ordered.map((m, i) => {
                                  const bh = Math.max(2, (Math.abs(m.rz_net || 0) / maxNet) * barMaxH);
                                  const up = (m.rz_net || 0) >= 0;
                                  const bw = Math.max(6, Math.min(20, (cW / Math.max(1, ordered.length)) * 0.45));
                                  return (
                                    <rect
                                      key={`net-${m.date}`}
                                      x={xOf(i) - bw / 2}
                                      y={up ? barBaseY - bh : barBaseY}
                                      width={bw}
                                      height={bh}
                                      rx={1.5}
                                      fill={up ? 'rgba(255,57,26,0.55)' : 'rgba(0,156,103,0.55)'}
                                    >
                                      <title>{`${m.date} 融资净买: ${m.rz_net >= 0 ? '+' : ''}${fmtYi(m.rz_net)}`}</title>
                                    </rect>
                                  );
                                })}
                                <path d={pathD} fill="none" stroke="#1677ff" strokeWidth="2.1" />
                                {ordered.map((m, i) => (
                                  <circle key={`pt-${m.date}`} cx={xOf(i)} cy={yBal(m.rz_balance)} r="2.8" fill="#ffffff" stroke="#1677ff" strokeWidth="1.6">
                                    <title>{`${m.date} 融资余额: ${fmtYi(m.rz_balance)}`}</title>
                                  </circle>
                                ))}
                                <text x={pL} y={H - 4} fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{ordered[0].date.slice(5)}</text>
                                <text x={W - pR} y={H - 4} textAnchor="end" fontSize="9.5" fill="#64748b" fontFamily="Consolas, monospace">{ordered[ordered.length - 1].date.slice(5)}</text>
                              </svg>
                            </div>
                          );
                        })()}
                        <table className="data-table mono">
                          <thead>
                            <tr>
                              <th>交易日期</th>
                              <th style={{ textAlign: 'right' }}>融资余额</th>
                              <th style={{ textAlign: 'right' }}>融资买入额</th>
                              <th style={{ textAlign: 'right' }}>融资净买入</th>
                              <th style={{ textAlign: 'right' }}>融券余额</th>
                              <th style={{ textAlign: 'right' }}>两融余额</th>
                              <th style={{ textAlign: 'right' }}>融资占流通比</th>
                            </tr>
                          </thead>
                          <tbody>
                            {marginList.map((m) => (
                              <tr key={m.date}>
                                <td style={{ fontWeight: 600 }}>{m.date}</td>
                                <td style={{ textAlign: 'right' }}>{fmtYi(m.rz_balance)}</td>
                                <td style={{ textAlign: 'right' }}>{fmtYi(m.rz_buy)}</td>
                                <td className={yoyClass(m.rz_net)} style={{ textAlign: 'right', fontWeight: 700 }}>
                                  {m.rz_net > 0 ? '+' : ''}
                                  {fmtYi(m.rz_net)}
                                </td>
                                <td style={{ textAlign: 'right' }}>{fmtYi(m.rq_balance)}</td>
                                <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmtYi(m.rzrq_balance)}</td>
                                <td style={{ textAlign: 'right' }}>{fmtPct(m.rz_float_ratio_pct)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}
                  </div>

                  <div className="fin-card" style={{ margin: 0 }}>
                    <div className="fin-card-head">
                      <b>🐉 龙虎榜上榜记录与机构/游资营业部席位</b>
                      <span className="muted" style={{ fontSize: 11 }}>
                        {latestLhb ? `最近上榜：${latestLhb.trade_date} · 收盘 ¥${latestLhb.close_price.toFixed(2)} (${fmtPct(latestLhb.change_pct, true)})` : '近期无龙虎榜上榜'}
                      </span>
                    </div>
                    {lhbList.length === 0 ? (
                      <div className="muted" style={{ padding: 14, textAlign: 'center' }}>
                        该标的近期未触发交易所龙虎榜异动披露条件（通常大盘权重股较少登榜，活跃题材/涨跌停连板股可见完整游资与机构席位）
                      </div>
                    ) : (
                      <>
                        {latestLhb && (latestLhb.buy_seats.length > 0 || latestLhb.sell_seats.length > 0) && (
                          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 12 }}>
                            <div>
                              <div style={{ fontSize: 12, fontWeight: 700, color: '#ff2436', marginBottom: 5 }}>
                                买入前五席位 ({latestLhb.trade_date})
                              </div>
                              <table className="data-table mono" style={{ fontSize: 11 }}>
                                <thead>
                                  <tr>
                                    <th>营业部 / 席位</th>
                                    <th style={{ textAlign: 'right' }}>买入</th>
                                    <th style={{ textAlign: 'right' }}>卖出</th>
                                    <th style={{ textAlign: 'right' }}>净额</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {latestLhb.buy_seats.map((s, idx) => (
                                    <tr key={s.dept_name + idx}>
                                      <td style={{ maxWidth: 230, overflow: 'hidden', textOverflow: 'ellipsis' }} title={s.dept_name}>
                                        {s.is_institution && <span className="tag-mini tag-up" style={{ marginRight: 4 }}>机构</span>}
                                        {s.dept_name}
                                      </td>
                                      <td className="up" style={{ textAlign: 'right', fontWeight: 700 }}>{fmtYi(s.buy_amt)}</td>
                                      <td className="down" style={{ textAlign: 'right' }}>{fmtYi(s.sell_amt)}</td>
                                      <td className={yoyClass(s.net_amt)} style={{ textAlign: 'right', fontWeight: 600 }}>{fmtYi(s.net_amt)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            <div>
                              <div style={{ fontSize: 12, fontWeight: 700, color: '#009c67', marginBottom: 5 }}>
                                卖出前五席位 ({latestLhb.trade_date})
                              </div>
                              <table className="data-table mono" style={{ fontSize: 11 }}>
                                <thead>
                                  <tr>
                                    <th>营业部 / 席位</th>
                                    <th style={{ textAlign: 'right' }}>买入</th>
                                    <th style={{ textAlign: 'right' }}>卖出</th>
                                    <th style={{ textAlign: 'right' }}>净额</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {latestLhb.sell_seats.map((s, idx) => (
                                    <tr key={s.dept_name + idx}>
                                      <td style={{ maxWidth: 230, overflow: 'hidden', textOverflow: 'ellipsis' }} title={s.dept_name}>
                                        {s.is_institution && <span className="tag-mini tag-up" style={{ marginRight: 4 }}>机构</span>}
                                        {s.dept_name}
                                      </td>
                                      <td className="up" style={{ textAlign: 'right' }}>{fmtYi(s.buy_amt)}</td>
                                      <td className="down" style={{ textAlign: 'right', fontWeight: 700 }}>{fmtYi(s.sell_amt)}</td>
                                      <td className={yoyClass(s.net_amt)} style={{ textAlign: 'right', fontWeight: 600 }}>{fmtYi(s.net_amt)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>
                        )}
                        <table className="data-table mono">
                          <thead>
                            <tr>
                              <th>上榜日期</th>
                              <th>收盘价 / 涨跌幅</th>
                              <th>上榜原因</th>
                              <th style={{ textAlign: 'right' }}>龙虎榜买入</th>
                              <th style={{ textAlign: 'right' }}>龙虎榜卖出</th>
                              <th style={{ textAlign: 'right' }}>龙虎榜净买</th>
                            </tr>
                          </thead>
                          <tbody>
                            {lhbList.map((r) => (
                              <tr key={r.trade_date}>
                                <td style={{ fontWeight: 600 }}>{r.trade_date}</td>
                                <td className={yoyClass(r.change_pct)}>
                                  ¥{r.close_price.toFixed(2)} ({fmtPct(r.change_pct, true)})
                                </td>
                                <td style={{ fontFamily: 'inherit', maxWidth: 280 }}>{r.explanation || '--'}</td>
                                <td className="up" style={{ textAlign: 'right' }}>{fmtYi(r.buy_amt)}</td>
                                <td className="down" style={{ textAlign: 'right' }}>{fmtYi(r.sell_amt)}</td>
                                <td className={yoyClass(r.net_amt)} style={{ textAlign: 'right', fontWeight: 700 }}>
                                  {r.net_amt > 0 ? '+' : ''}
                                  {fmtYi(r.net_amt)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}
                  </div>
                </div>
              )}

              {modalTab === 'profile' && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.2fr', gap: 16 }}>
                  <div className="fin-card" style={{ margin: 0 }}>
                    <div className="fin-card-head"><b>主营产品/业务收入构成</b></div>
                    {data.business_segments.length === 0 ? (
                      <div className="muted" style={{ padding: 14 }}>暂无主营构成明细</div>
                    ) : (
                      <>
                        <div style={{ marginBottom: 10 }}>
                          <div style={{ height: 10, borderRadius: 5, overflow: 'hidden', display: 'flex', background: '#f0f2f5', marginBottom: 6 }}>
                            {data.business_segments.slice(0, 7).map((seg, i) => (
                              <div
                                key={`segbar-${seg.name}-${i}`}
                                style={{
                                  width: `${Math.max(1, seg.ratio_pct || 0)}%`,
                                  background: SEG_COLORS[i % SEG_COLORS.length],
                                }}
                                title={`${seg.name}: ${fmtPct(seg.ratio_pct)}`}
                              />
                            ))}
                          </div>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 10px', fontSize: 11 }} className="mono">
                            {data.business_segments.slice(0, 7).map((seg, i) => (
                              <span key={`segleg-${seg.name}-${i}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                                <i style={{ width: 8, height: 8, borderRadius: 2, background: SEG_COLORS[i % SEG_COLORS.length], display: 'inline-block' }} />
                                <span>{seg.name}</span>
                                <b className="muted">{fmtPct(seg.ratio_pct)}</b>
                              </span>
                            ))}
                          </div>
                        </div>
                        <table className="data-table mono">
                          <thead>
                            <tr>
                              <th>业务/产品</th>
                              <th style={{ textAlign: 'right' }}>收入</th>
                              <th style={{ textAlign: 'right' }}>占比</th>
                              <th style={{ textAlign: 'right' }}>毛利率</th>
                            </tr>
                          </thead>
                          <tbody>
                            {data.business_segments.map((seg, i) => (
                              <tr key={seg.name + i}>
                                <td style={{ fontWeight: 600 }}>{seg.name}</td>
                                <td style={{ textAlign: 'right' }}>{fmtYi(seg.revenue)}</td>
                                <td style={{ textAlign: 'right' }}>{fmtPct(seg.ratio_pct)}</td>
                                <td style={{ textAlign: 'right' }}>{fmtPct(seg.gross_margin_pct)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}
                  </div>
                  <div className="fin-card" style={{ margin: 0 }}>
                    <div className="fin-card-head"><b>公司档案</b></div>
                    <div className="fin-rows" style={{ fontSize: 12.5 }}>
                      <div className="fin-row"><span className="muted">公司全称</span><b>{data.profile.org_name || '--'}</b></div>
                      <div className="fin-row"><span className="muted">所属行业</span><span>{data.profile.industry || data.profile.csrc_industry || '--'}</span></div>
                      <div className="fin-row"><span className="muted">证券类型</span><span>{data.profile.security_type || '--'}</span></div>
                      <div className="fin-row"><span className="muted">董事长 / 地域</span><span>{data.profile.chairman || '--'} · {data.profile.province || '--'}</span></div>
                      <div className="fin-row"><span className="muted">上市日期 / 员工</span><span className="mono">{data.profile.listing_date || '--'} / {data.profile.employees ? `${data.profile.employees.toLocaleString('zh-CN')}人` : '--'}</span></div>
                    </div>
                    <div style={{ marginTop: 10, fontSize: 12.5, color: '#444', lineHeight: 1.65 }}>
                      <b>公司简介：</b>{data.profile.profile || '--'}
                    </div>
                    {data.profile.business_scope && (
                      <div style={{ marginTop: 8, fontSize: 12, color: '#666', lineHeight: 1.55 }}>
                        <b>经营范围：</b>{data.profile.business_scope}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
};
