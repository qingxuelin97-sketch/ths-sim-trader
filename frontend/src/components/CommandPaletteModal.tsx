import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Command, CornerDownLeft, Search, X } from 'lucide-react';
import type { WatchlistItem } from '../types';

export type PaletteCategory = 'all' | 'action' | 'stock' | 'lab' | 'trade';

export interface PaletteCommandItem {
  id: string;
  category: Exclude<PaletteCategory, 'all'>;
  title: string;
  subtitle: string;
  keywords: string;
  badge?: string;
  badgeColor?: string;
  shortcut?: string;
  priceText?: string;
  changePct?: number;
  run: () => void;
}

interface CommandPaletteModalProps {
  open: boolean;
  watchlist: WatchlistItem[];
  activeSymbol: string;
  actions: PaletteCommandItem[];
  onSelectSymbol: (sym: string) => void;
  onClose: () => void;
}

const CAT_LABELS: Array<{ id: PaletteCategory; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'action', label: '🔥 高频直达' },
  { id: 'stock', label: '📈 自选标的' },
  { id: 'lab', label: '🔬 拟真与主力' },
  { id: 'trade', label: '⚡ 交易与图表' },
];

export const CommandPaletteModal: React.FC<CommandPaletteModalProps> = ({
  open,
  watchlist,
  activeSymbol,
  actions,
  onSelectSymbol,
  onClose,
}) => {
  const [query, setQuery] = useState('');
  const [cat, setCat] = useState<PaletteCategory>('all');
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setCat('all');
      setCursor(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const allItems = useMemo<PaletteCommandItem[]>(() => {
    const stockItems: PaletteCommandItem[] = watchlist.map((w) => ({
      id: `stk_${w.symbol}`,
      category: 'stock',
      title: `${w.name} (${w.code})`,
      subtitle: `${w.symbol.toUpperCase()} · ${w.board}${w.symbol === activeSymbol ? ' · 当前查看' : ''}`,
      keywords: `${w.name} ${w.code} ${w.symbol} ${w.board} 股票 切换 自选`,
      badge: w.board,
      badgeColor: w.board === 'STAR' ? '#722ed1' : w.board === 'CHINEXT' ? '#fa541c' : w.board === 'ST' ? '#cf1322' : '#1677ff',
      priceText: w.last_price > 0 ? `¥${w.last_price.toFixed(2)}` : '--',
      changePct: w.change_pct,
      run: () => onSelectSymbol(w.symbol),
    }));
    return [...actions, ...stockItems];
  }, [actions, watchlist, activeSymbol, onSelectSymbol]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];
    const base = cat === 'all' ? allItems : allItems.filter((it) => it.category === cat);
    if (!tokens.length) {
      // Show top actions + first 12 watchlist stocks when empty so it feels instant and structured
      return cat === 'all' ? [...actions.slice(0, 14), ...base.filter((b) => b.category === 'stock').slice(0, 10)] : base.slice(0, 30);
    }
    return base
      .filter((it) => {
        const hay = `${it.title} ${it.subtitle} ${it.keywords}`.toLowerCase();
        return tokens.every((t) => hay.includes(t));
      })
      .slice(0, 28);
  }, [allItems, actions, query, cat]);

  useEffect(() => {
    setCursor(0);
  }, [query, cat]);

  useEffect(() => {
    if (!open) return;
    const activeEl = listRef.current?.querySelector(`[data-idx="${cursor}"]`) as HTMLElement | null;
    if (activeEl) {
      activeEl.scrollIntoView({ block: 'nearest' });
    }
  }, [cursor, open]);

  if (!open) return null;

  const execItem = (it: PaletteCommandItem | undefined) => {
    if (!it) return;
    onClose();
    it.run();
  };

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 130,
        background: 'rgba(15, 23, 42, 0.42)',
        backdropFilter: 'blur(2px)',
        display: 'flex',
        alignItems: 'flex-start',
        justifyContent: 'center',
        paddingTop: 72,
      }}
      onClick={onClose}
    >
      <div
        style={{
          width: 620,
          maxWidth: 'calc(100vw - 24px)',
          maxHeight: 'calc(100vh - 130px)',
          background: '#ffffff',
          borderRadius: 12,
          border: '1px solid #d9dfe8',
          boxShadow: '0 22px 60px rgba(15, 23, 42, 0.28)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            setCursor((c) => (filtered.length ? (c + 1) % filtered.length : 0));
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setCursor((c) => (filtered.length ? (c - 1 + filtered.length) % filtered.length : 0));
          } else if (e.key === 'Enter') {
            e.preventDefault();
            execItem(filtered[cursor]);
          } else if (e.key === 'Escape') {
            e.preventDefault();
            onClose();
          }
        }}
      >
        {/* Search Input Row */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '11px 14px',
            borderBottom: '1px solid #eceef2',
            background: 'linear-gradient(90deg, #fffafa 0%, #f8faff 100%)',
          }}
        >
          <Search size={17} color="#ff2436" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="输入股票代码/简称、功能名或指令（如：茅台 / 训练 / +5日 / 实盘 / 筹码 / 回测 / 监管 / CSV）..."
            style={{
              flex: 1,
              border: 'none',
              outline: 'none',
              background: 'transparent',
              fontSize: 13.5,
              color: '#1f2329',
              fontWeight: 500,
            }}
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              style={{ border: 'none', background: 'transparent', cursor: 'pointer', color: '#888', padding: 2, display: 'flex' }}
              title="清空"
            >
              <X size={14} />
            </button>
          )}
          <span
            className="mono"
            style={{
              fontSize: 10.5,
              color: '#666',
              background: '#f2f4f8',
              border: '1px solid #dcdfe6',
              borderRadius: 4,
              padding: '1px 5px',
            }}
          >
            Esc
          </span>
        </div>

        {/* Category Filter Strip */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            padding: '7px 14px',
            borderBottom: '1px solid #f0f2f5',
            background: '#fafbfc',
            overflowX: 'auto',
          }}
        >
          {CAT_LABELS.map((c) => {
            const active = cat === c.id;
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => setCat(c.id)}
                style={{
                  border: active ? '1px solid #ffa39e' : '1px solid #e4e7ed',
                  background: active ? '#fff1f0' : '#ffffff',
                  color: active ? '#cf1322' : '#555',
                  borderRadius: 12,
                  padding: '2px 9px',
                  fontSize: 11,
                  fontWeight: active ? 700 : 500,
                  cursor: 'pointer',
                  whiteSpace: 'nowrap',
                }}
              >
                {c.label}
              </button>
            );
          })}
          <span style={{ marginLeft: 'auto', fontSize: 10.5, color: '#888', whiteSpace: 'nowrap' }}>
            共 {filtered.length} 项直达
          </span>
        </div>

        {/* Results List */}
        <div ref={listRef} style={{ flex: 1, overflowY: 'auto', padding: '6px 8px' }}>
          {filtered.length === 0 ? (
            <div style={{ padding: '28px 12px', textAlign: 'center', color: '#888', fontSize: 12.5 }}>
              未找到匹配「{query}」的个股或功能入口，可试试：<b>训练</b> / <b>实盘</b> / <b>主力</b> / <b>+5日</b> / <b>回测</b> / <b>茅台</b>
            </div>
          ) : (
            filtered.map((it, idx) => {
              const isSel = idx === cursor;
              const isUp = (it.changePct ?? 0) >= 0;
              return (
                <button
                  key={it.id}
                  data-idx={idx}
                  type="button"
                  onMouseEnter={() => setCursor(idx)}
                  onClick={() => execItem(it)}
                  style={{
                    width: '100%',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 10,
                    padding: '7px 10px',
                    borderRadius: 7,
                    border: isSel ? '1px solid #ffd6d6' : '1px solid transparent',
                    background: isSel ? '#fff5f5' : 'transparent',
                    cursor: 'pointer',
                    textAlign: 'left',
                    transition: 'background 0.08s ease',
                  }}
                >
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      {it.badge && (
                        <span
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            padding: '0.5px 5px',
                            borderRadius: 4,
                            background: `${it.badgeColor || '#1677ff'}16`,
                            color: it.badgeColor || '#1677ff',
                            border: `1px solid ${it.badgeColor || '#1677ff'}33`,
                            flexShrink: 0,
                          }}
                        >
                          {it.badge}
                        </span>
                      )}
                      <span style={{ fontWeight: 700, fontSize: 12.5, color: '#1f2329', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {it.title}
                      </span>
                    </div>
                    <div style={{ fontSize: 11, color: '#6b7280', marginTop: 1.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {it.subtitle}
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
                    {it.priceText !== undefined && (
                      <div className="mono" style={{ textAlign: 'right', fontSize: 11.5 }}>
                        <div style={{ fontWeight: 700, color: '#222' }}>{it.priceText}</div>
                        {it.changePct !== undefined && (
                          <div className={isUp ? 'up' : 'down'} style={{ fontSize: 10.5, fontWeight: 700 }}>
                            {isUp ? '+' : ''}
                            {it.changePct.toFixed(2)}%
                          </div>
                        )}
                      </div>
                    )}
                    {it.shortcut && (
                      <span
                        className="mono"
                        style={{
                          fontSize: 10,
                          color: '#555',
                          background: '#f3f4f6',
                          border: '1px solid #d9dfe8',
                          borderRadius: 4,
                          padding: '1px 5px',
                        }}
                      >
                        {it.shortcut}
                      </span>
                    )}
                    {isSel && <CornerDownLeft size={13} color="#ff2436" />}
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Footer Legend */}
        <div
          className="mono"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '6px 14px',
            borderTop: '1px solid #eceef2',
            background: '#fafafa',
            fontSize: 10.5,
            color: '#666',
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <Command size={11} color="#ff2436" /> 同花顺全站快捷键命令面板 · 零伪装真实入口
          </span>
          <span>↑↓ 选择 · Enter 直达 · Ctrl+K 唤起</span>
        </div>
      </div>
    </div>
  );
};
