import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { RadarAlertItem, RadarAlertsResponse } from '../types';

interface RadarTickerBarProps {
  activeSymbol: string;
  onSelectSymbol: (sym: string) => void;
  onQuickAlert?: (sym: string, name: string) => void;
}

type CategoryKey = 'ALL' | 'BOARD' | 'MOMENTUM' | 'FLOW' | 'COMPLIANCE';

const CATEGORY_TABS: { key: CategoryKey; label: string }[] = [
  { key: 'ALL', label: '全部异动' },
  { key: 'BOARD', label: '封板/炸板' },
  { key: 'MOMENTUM', label: '急拉/急跌' },
  { key: 'FLOW', label: '主力博弈' },
  { key: 'COMPLIANCE', label: '监管' },
];

export const RadarTickerBar: React.FC<RadarTickerBarProps> = ({ activeSymbol, onSelectSymbol, onQuickAlert }) => {
  const [data, setData] = useState<RadarAlertsResponse | null>(null);
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<CategoryKey>('ALL');
  const [cursor, setCursor] = useState(0);
  const [paused, setPaused] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [onlyCurrent, setOnlyCurrent] = useState(false);

  const loadAlerts = useCallback(async (cat: CategoryKey = category) => {
    try {
      const res = await api.getMarketRadarAlerts(36, cat);
      setData(res);
    } catch {
      /* ignore transient poll error */
    }
  }, [category]);

  useEffect(() => {
    loadAlerts(category);
    const id = window.setInterval(() => loadAlerts(category), open ? 2500 : 4000);
    return () => window.clearInterval(id);
  }, [category, open, loadAlerts]);

  // Rotate headline ticker pill every 3.5s so traders passively catch cross-market anomalies
  useEffect(() => {
    const items = data?.items || [];
    if (items.length <= 1 || paused) return;
    const id = window.setInterval(() => {
      setCursor((c) => (c + 1) % items.length);
    }, 3500);
    return () => window.clearInterval(id);
  }, [data?.items?.length, paused]);

  const items: RadarAlertItem[] = data?.items || [];
  const filteredItems = items.filter((it) => {
    if (onlyCurrent && it.symbol !== activeSymbol) return false;
    const q = searchTerm.trim().toLowerCase();
    if (!q) return true;
    return (
      it.name.toLowerCase().includes(q) ||
      it.symbol.toLowerCase().includes(q) ||
      it.tag.toLowerCase().includes(q) ||
      it.message.toLowerCase().includes(q)
    );
  });
  const topAlert = items.length > 0 ? items[cursor % items.length] : null;
  const totalAlerts = data?.total_alerts ?? items.length;

  const badgeStyle = (sev: RadarAlertItem['severity']): React.CSSProperties => {
    if (sev === 'UP') return { background: '#fff1f0', color: '#cf1322', border: '1px solid #ffa39e' };
    if (sev === 'DOWN') return { background: '#f6ffed', color: '#008758', border: '1px solid #b7eb8f' };
    if (sev === 'WARN') return { background: '#fff7e6', color: '#ad6800', border: '1px solid #ffd591' };
    return { background: '#e6f4ff', color: '#1677ff', border: '1px solid #91caff' };
  };

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0, position: 'relative' }}>
      {/* Live Rotating 1-Click Breaking Anomaly Pill */}
      {topAlert && (
        <button
          type="button"
          onClick={() => onSelectSymbol(topAlert.symbol)}
          title={`点击直达 ${topAlert.name}(${topAlert.symbol})：${topAlert.message}`}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 4,
            border: '1px solid #eceef2',
            background: '#fafbfc',
            borderRadius: 4,
            padding: '1px 6px',
            height: 20,
            cursor: 'pointer',
            fontSize: 10.5,
            maxWidth: 148,
            overflow: 'hidden',
            whiteSpace: 'nowrap',
          }}
        >
          <span
            style={{
              ...badgeStyle(topAlert.severity),
              borderRadius: 3,
              padding: '0 3px',
              fontSize: 9.5,
              fontWeight: 700,
              lineHeight: '14px',
              flexShrink: 0,
            }}
          >
            {topAlert.tag}
          </span>
          <span style={{ fontWeight: 700, color: '#222', flexShrink: 0 }}>{topAlert.name}</span>
          <span
            className={topAlert.change_pct >= 0 ? 'up' : 'down'}
            style={{ fontWeight: 700, fontSize: 10, flexShrink: 0 }}
          >
            {topAlert.change_pct >= 0 ? '+' : ''}
            {topAlert.change_pct.toFixed(2)}%
          </span>
          <span
            style={{
              color: '#888',
              fontSize: 10,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            {topAlert.message}
          </span>
        </button>
      )}

      {/* Toggle Floating Full Short-Line Anomaly Radar Panel */}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        title="打开同花顺全自选短线异动雷达（封板/炸板/急拉急跌/主力博弈，点击标的直达分时盘口）"
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 3,
          border: open ? '1px solid #ff4d4f' : '1px solid #ffd591',
          background: open ? '#fff1f0' : '#fffbe6',
          color: open ? '#cf1322' : '#ad6800',
          borderRadius: 4,
          padding: '1px 6px',
          height: 20,
          fontSize: 10.5,
          fontWeight: 700,
          cursor: 'pointer',
          whiteSpace: 'nowrap',
        }}
      >
        <span>⚡ 异动雷达</span>
        <span
          style={{
            background: open ? '#ff2436' : '#fa8c16',
            color: '#fff',
            borderRadius: 8,
            padding: '0 4px',
            fontSize: 9.5,
            lineHeight: '13px',
          }}
        >
          {totalAlerts}
        </span>
        <span style={{ fontSize: 9 }}>{open ? '▼' : '▲'}</span>
      </button>

      {/* Floating Short-Line Radar Drawer (Docked Cleanly Above Bottom Index Bar) */}
      {open && (
        <div
          style={{
            position: 'fixed',
            right: 12,
            bottom: 34,
            width: 496,
            maxWidth: 'calc(100vw - 24px)',
            height: 360,
            background: '#ffffff',
            border: '1px solid #d9dde5',
            borderRadius: 8,
            boxShadow: '0 10px 30px rgba(0, 0, 0, 0.16)',
            zIndex: 95,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            fontFamily: 'inherit',
          }}
        >
          {/* Header */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              padding: '7px 10px',
              background: '#fafafa',
              borderBottom: '1px solid #eceef2',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, overflow: 'hidden' }}>
              <span style={{ fontWeight: 700, fontSize: 12.5, color: '#222', flexShrink: 0 }}>⚡ 全自选短线异动雷达</span>
              <span style={{ fontSize: 10.5, color: '#888', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                扫描 {data?.symbols_scanned ?? 0} 股 · 封板/炸板 {data?.board_count ?? 0} · 急拉跌 {data?.momentum_count ?? 0}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
              <button
                type="button"
                onClick={() => setPaused((p) => !p)}
                title={paused ? '恢复底栏异动轮播' : '暂停底栏异动轮播'}
                style={{
                  border: paused ? '1px solid #ffd591' : '1px solid #dcdfe6',
                  background: paused ? '#fff7e6' : '#fff',
                  color: paused ? '#ad6800' : '#555',
                  borderRadius: 4,
                  fontSize: 10,
                  padding: '1px 5px',
                  cursor: 'pointer',
                }}
              >
                {paused ? '▶ 轮播' : '⏸ 暂停'}
              </button>
              <button
                type="button"
                onClick={() => loadAlerts(category)}
                style={{
                  border: '1px solid #dcdfe6',
                  background: '#fff',
                  color: '#555',
                  borderRadius: 4,
                  fontSize: 10.5,
                  padding: '1px 6px',
                  cursor: 'pointer',
                }}
              >
                刷新
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                style={{
                  border: 'none',
                  background: 'transparent',
                  color: '#888',
                  fontSize: 13,
                  fontWeight: 700,
                  cursor: 'pointer',
                  padding: '0 4px',
                }}
              >
                ✕
              </button>
            </div>
          </div>

          {/* Category Filter Tabs + Quick Search & Active-Stock Filter */}
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 5,
              padding: '5px 10px',
              borderBottom: '1px solid #f0f1f4',
              background: '#ffffff',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
              {CATEGORY_TABS.map((t) => {
                const active = category === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => setCategory(t.key)}
                    style={{
                      border: active ? '1px solid #ff4d4f' : '1px solid #e6e8ec',
                      background: active ? '#fff1f0' : '#f7f8fa',
                      color: active ? '#cf1322' : '#555',
                      borderRadius: 4,
                      fontSize: 11,
                      fontWeight: active ? 700 : 500,
                      padding: '2px 7px',
                      cursor: 'pointer',
                    }}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="搜股名 / 代码 / 异动关键词..."
                style={{
                  flex: 1,
                  minWidth: 0,
                  height: 22,
                  fontSize: 11,
                  padding: '0 7px',
                  border: '1px solid #dcdfe6',
                  borderRadius: 4,
                  outline: 'none',
                  boxSizing: 'border-box',
                }}
              />
              {searchTerm && (
                <button
                  type="button"
                  onClick={() => setSearchTerm('')}
                  style={{ border: 'none', background: 'transparent', color: '#999', fontSize: 11, cursor: 'pointer', padding: '0 2px' }}
                  title="清空筛选"
                >
                  ✕
                </button>
              )}
              <button
                type="button"
                onClick={() => setOnlyCurrent((v) => !v)}
                style={{
                  border: onlyCurrent ? '1px solid #1677ff' : '1px solid #e6e8ec',
                  background: onlyCurrent ? '#e6f4ff' : '#f7f8fa',
                  color: onlyCurrent ? '#1677ff' : '#555',
                  borderRadius: 4,
                  fontSize: 10.5,
                  fontWeight: onlyCurrent ? 700 : 500,
                  padding: '2px 7px',
                  cursor: 'pointer',
                  whiteSpace: 'nowrap',
                  flexShrink: 0,
                }}
              >
                {onlyCurrent ? '✓ 仅当前股' : '仅当前股'}
              </button>
            </div>
          </div>

          {/* Clickable Live Alert Rows */}
          <div style={{ flex: 1, overflowY: 'auto', padding: '4px 6px' }}>
            {filteredItems.length === 0 ? (
              <div style={{ textAlign: 'center', color: '#999', fontSize: 12, padding: '40px 12px' }}>
                {items.length > 0
                  ? '没有匹配当前筛选条件的异动信号，请清空搜索词或取消「仅当前股」'
                  : '当前分类暂无异动信号，切换「全部异动」或点击「拉涨停 / 核按钮」触发实时播报'}
              </div>
            ) : (
              filteredItems.map((it) => {
                const isCur = it.symbol === activeSymbol;
                return (
                  <div
                    key={it.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 4,
                      marginBottom: 2,
                      border: isCur ? '1px solid #ffccc7' : '1px solid transparent',
                      background: isCur ? '#fff7f7' : 'transparent',
                      borderRadius: 5,
                      paddingRight: 4,
                    }}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onSelectSymbol(it.symbol);
                        setOpen(false);
                      }}
                      style={{
                        flex: 1,
                        minWidth: 0,
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                        padding: '5px 6px',
                        border: 'none',
                        background: 'transparent',
                        cursor: 'pointer',
                        textAlign: 'left',
                        fontSize: 11,
                      }}
                    >
                      <span style={{ color: '#999', fontSize: 10, width: 46, flexShrink: 0 }}>{it.time_str.slice(0, 8)}</span>
                      <span
                        style={{
                          ...badgeStyle(it.severity),
                          borderRadius: 3,
                          padding: '0 4px',
                          fontSize: 10,
                          fontWeight: 700,
                          flexShrink: 0,
                          width: 52,
                          textAlign: 'center',
                        }}
                      >
                        {it.tag}
                      </span>
                      <div style={{ width: 68, flexShrink: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        <span style={{ fontWeight: 700, color: '#222' }}>{it.name}</span>
                      </div>
                      <span
                        className={it.change_pct >= 0 ? 'up' : 'down'}
                        style={{ width: 50, flexShrink: 0, fontWeight: 700, textAlign: 'right' }}
                      >
                        {it.change_pct >= 0 ? '+' : ''}
                        {it.change_pct.toFixed(2)}%
                      </span>
                      <span
                        style={{
                          flex: 1,
                          minWidth: 0,
                          color: '#666',
                          fontSize: 10.5,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                        title={it.message}
                      >
                        {it.message}
                      </span>
                    </button>
                    {onQuickAlert && (
                      <button
                        type="button"
                        onClick={() => {
                          onQuickAlert(it.symbol, it.name);
                          setOpen(false);
                        }}
                        title={`打开 ${it.name} 并快速设置服务端预警`}
                        style={{
                          border: '1px solid #ffd591',
                          background: '#fffbe6',
                          color: '#ad6800',
                          borderRadius: 4,
                          fontSize: 10,
                          padding: '1px 4px',
                          cursor: 'pointer',
                          flexShrink: 0,
                        }}
                      >
                        🔔
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};
