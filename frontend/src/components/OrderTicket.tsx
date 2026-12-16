import React, { useEffect, useState } from 'react';
import { api, fmtMoney, fmtNum } from '../api';
import { SmartSizerPopover } from './SmartSizerPopover';
import type {
  AccountSnapshot,
  OrderBookSnapshot,
  OrderPreviewResponse,
  OrderRecord,
  OrderType,
  Side,
} from '../types';

interface Props {
  symbol: string;
  stockName: string;
  orderbook: OrderBookSnapshot | null;
  account: AccountSnapshot | null;
  pickedPrice: { price: number; side?: Side; seq: number } | null;
  forcedSide?: { side: Side; seq: number } | null;
  onOrderSubmitted: (order: OrderRecord) => void;
  onNotify: (msg: string, level: 'ok' | 'warn' | 'err') => void;
  onOpenAlgoTab?: () => void;
}

const ORDER_TYPE_OPTIONS: Array<{ value: OrderType; label: string }> = [
  { value: 'LIMIT', label: '限价 (吃单+余量排队)' },
  { value: 'ICEBERG', label: '冰山 (隐藏大单·露明盘)' },
  { value: 'BEST_5_IOC', label: '五档即成剩撤 (IOC)' },
  { value: 'BEST_5_LIMIT', label: '五档即成剩转限价' },
  { value: 'MARKET_IOC', label: '全档扫单剩撤' },
  { value: 'LIMIT_IOC', label: '限价即成剩撤' },
  { value: 'LIMIT_FOK', label: '全成或撤 (FOK)' },
];

export const OrderTicket: React.FC<Props> = ({
  symbol,
  stockName,
  orderbook,
  account,
  pickedPrice,
  forcedSide,
  onOrderSubmitted,
  onNotify,
  onOpenAlgoTab,
}) => {
  const [side, setSide] = useState<Side>('BUY');
  const [orderType, setOrderType] = useState<OrderType>('LIMIT');
  const [priceStr, setPriceStr] = useState<string>('');
  const [qtyStr, setQtyStr] = useState<string>('200');
  const [displayQtyStr, setDisplayQtyStr] = useState<string>('200');
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showSmartSizer, setShowSmartSizer] = useState(false);
  const [useMargin, setUseMargin] = useState(false);
  const [stpMode, setStpMode] = useState<'' | 'REJECT_NEW' | 'CANCEL_RESTING' | 'DECREMENT_AND_CANCEL'>('');
  const isStarBoard = symbol.startsWith('sh688') || symbol.startsWith('sh689');
  const isStStock = stockName.toUpperCase().includes('ST');
  const marginAllowedHere = Boolean(account?.margin_enabled) && side === 'BUY' && !isStStock;
  const effUseMargin = useMargin && marginAllowedHere;
  const fmtQtyUnit = (q: number) => (isStarBoard || q % 100 !== 0 ? `${q}股` : `${Math.floor(q / 100)}手`);

  // Automatically disable margin toggle when switching to ST stock, SELL side, or margin disabled
  useEffect(() => {
    if (!marginAllowedHere && useMargin) {
      setUseMargin(false);
    }
  }, [marginAllowedHere, useMargin]);

  // Sync default price once the newly selected symbol arrives OR when prev_close rolls over across trading days (切次日/+5日)
  useEffect(() => {
    if (orderbook && orderbook.symbol === symbol) {
      const defaultP =
        side === 'BUY'
          ? orderbook.asks[0]?.price || orderbook.last_price
          : orderbook.bids[0]?.price || orderbook.last_price;
      setPriceStr(defaultP.toFixed(2));
    }
  }, [symbol, orderbook?.symbol, orderbook?.prev_close]);

  // Auto-bump default buy quantity to >=200 when switching onto a STAR-board stock (sh688/sh689)
  useEffect(() => {
    if (isStarBoard && side === 'BUY') {
      setQtyStr((prev) => {
        const n = parseInt(prev, 10) || 0;
        return n > 0 && n < 200 ? '200' : prev;
      });
    }
  }, [isStarBoard, side]);

  // Apply F1/F2 keyboard side switch
  useEffect(() => {
    if (forcedSide) {
      setSide(forcedSide.side);
      if (orderbook) {
        const p = forcedSide.side === 'BUY' ? orderbook.asks[0]?.price : orderbook.bids[0]?.price;
        if (p) setPriceStr(p.toFixed(2));
      }
    }
  }, [forcedSide]);

  // Apply price picked from clicking the orderbook ladder
  useEffect(() => {
    if (pickedPrice) {
      setPriceStr(pickedPrice.price.toFixed(2));
      if (pickedPrice.side) {
        setSide(pickedPrice.side);
      }
    }
  }, [pickedPrice]);

  const parsedPrice = parseFloat(priceStr);
  const parsedQty = Math.max(0, parseInt(qtyStr, 10) || 0);
  const isMarketType = orderType === 'BEST_5_IOC' || orderType === 'BEST_5_LIMIT' || orderType === 'MARKET_IOC';

  // Live pre-trade liquidity & slippage preview!
  useEffect(() => {
    if (!symbol || parsedQty <= 0) {
      setPreview(null);
      return;
    }
    if (!isMarketType && (!Number.isFinite(parsedPrice) || parsedPrice <= 0)) {
      setPreview(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await api.previewOrder({
          symbol,
          side,
          order_type: orderType,
          price: isMarketType ? undefined : parsedPrice,
          quantity: parsedQty,
          use_margin: effUseMargin || undefined,
        });
        setPreview(res);
      } catch {
        setPreview(null);
      }
    }, 120);
    return () => clearTimeout(timer);
  }, [symbol, side, orderType, priceStr, qtyStr, effUseMargin, orderbook?.timestamp]);

  const pos = account?.positions.find((p) => p.symbol === symbol);
  const availSellShares = pos?.available_qty ?? 0;

  const maxBuyShares = (() => {
    if (!account || !orderbook) return 0;
    const refP = isMarketType
      ? orderbook.asks[0]?.price || orderbook.limit_up
      : parsedPrice > 0
        ? parsedPrice
        : orderbook.last_price;
    if (!refP || refP <= 0) return 0;
    const cashPool = account.available_cash + (effUseMargin ? (account.margin_buying_power || 0) : 0);
    if (isStarBoard) {
      const rawStar = Math.floor(cashPool / (refP * 1.0005));
      return rawStar >= 200 ? rawStar : 0;
    }
    const raw = Math.floor(cashPool / (refP * 1.0005) / 100) * 100;
    return Math.max(0, raw);
  })();

  const setNotionalQty = (rmb: number) => {
    const refP = isMarketType
      ? (side === 'BUY' ? orderbook?.asks[0]?.price : orderbook?.bids[0]?.price) || orderbook?.last_price || 0
      : (Number.isFinite(parsedPrice) && parsedPrice > 0 ? parsedPrice : orderbook?.last_price || 0);
    if (refP <= 0) return;
    const minUnit = isStarBoard ? 200 : 100;
    if (side === 'SELL') {
      if (availSellShares <= 0) {
        setQtyStr('0');
        return;
      }
      if (availSellShares < minUnit) {
        setQtyStr(String(availSellShares)); // Mandatory A-share odd-lot full clearance
        return;
      }
      const rawS = isStarBoard
        ? Math.max(200, Math.floor(rmb / refP))
        : Math.max(100, Math.floor(rmb / (refP * 100)) * 100);
      setQtyStr(String(Math.min(availSellShares, rawS)));
      return;
    }
    const raw = isStarBoard
      ? Math.max(200, Math.floor(rmb / refP))
      : Math.max(100, Math.floor(rmb / (refP * 100)) * 100);
    setQtyStr(String(Math.max(minUnit, raw)));
  };

  const stepPrice = (delta: number) => {
    const base = Number.isFinite(parsedPrice) ? parsedPrice : orderbook?.last_price || 0;
    const nxt = Math.max(
      orderbook?.limit_down || 0.01,
      Math.min(orderbook?.limit_up || 999999, Math.round((base + delta) * 100) / 100),
    );
    setPriceStr(nxt.toFixed(2));
  };

  const setQuickPrice = (kind: 'opp' | 'bid1' | 'ask1' | 'cage' | 'up' | 'down') => {
    if (!orderbook) return;
    let p = orderbook.last_price;
    if (kind === 'opp') {
      p = side === 'BUY' ? orderbook.asks[0]?.price || orderbook.limit_up : orderbook.bids[0]?.price || orderbook.limit_down;
    } else if (kind === 'bid1') {
      p = orderbook.bids[0]?.price || orderbook.last_price;
    } else if (kind === 'ask1') {
      p = orderbook.asks[0]?.price || orderbook.last_price;
    } else if (kind === 'cage') {
      p = side === 'BUY'
        ? (orderbook.buy_cage_max || orderbook.limit_up)
        : (orderbook.sell_cage_min || orderbook.limit_down);
    } else if (kind === 'up') {
      p = orderbook.limit_up;
    } else if (kind === 'down') {
      p = orderbook.limit_down;
    }
    setPriceStr(p.toFixed(2));
  };

  const setFractionQty = (frac: number) => {
    const cap = side === 'BUY' ? maxBuyShares : availSellShares;
    if (cap <= 0) {
      setQtyStr('0');
      return;
    }
    if (frac === 1) {
      setQtyStr(String(cap));
    } else if (isStarBoard) {
      const target = Math.floor(cap * frac);
      const q = side === 'BUY' ? Math.max(200, target) : target >= 200 ? target : cap;
      setQtyStr(String(Math.min(cap, q)));
    } else {
      const q = Math.max(100, Math.floor((cap * frac) / 100) * 100);
      setQtyStr(String(Math.min(cap, q)));
    }
  };

  const setDepthQty = (levels: 1 | 5) => {
    if (!orderbook) return;
    const arr = side === 'BUY' ? orderbook.asks : orderbook.bids;
    const total = arr.slice(0, levels).reduce((acc, l) => acc + l.volume, 0);
    if (total > 0) setQtyStr(String(total));
  };

  const handleSmartSize = () => {
    if (!symbol) return;
    setShowSmartSizer((v) => !v);
  };

  const handleSubmit = async () => {
    if (!symbol || parsedQty <= 0 || submitting) return;
    setSubmitting(true);
    try {
      const order = await api.placeOrder({
        symbol,
        side,
        order_type: orderType,
        price: isMarketType ? undefined : parsedPrice,
        quantity: parsedQty,
        display_quantity: orderType === 'ICEBERG' ? Math.max(100, parseInt(displayQtyStr, 10) || 200) : undefined,
        use_margin: effUseMargin || undefined,
        stp_mode: stpMode || undefined,
        source: 'HUMAN',
      });
      onOrderSubmitted(order);
      if (order.status === 'REJECTED') {
        onNotify(`委托被拒：${order.reject_reason}`, 'err');
      } else if (order.status === 'FILLED') {
        onNotify(
          `${effUseMargin ? '融资买入' : side === 'BUY' ? '买入' : '卖出'}全部成交 ${fmtQtyUnit(order.filled_quantity)} @ 均价¥${order.avg_fill_price.toFixed(2)}（滑点 ${order.slippage_bps >= 0 ? '+' : ''}${order.slippage_bps.toFixed(1)}bp）`,
          'ok',
        );
      } else {
        onNotify(order.liquidity_note || `委托已提交 (${order.status})`, 'warn');
      }
    } catch (err: any) {
      onNotify(`下单异常：${err?.message || err}`, 'err');
    } finally {
      setSubmitting(false);
    }
  };

  const previewClass = !preview
    ? 'preview-box'
    : !preview.can_submit
      ? 'preview-box err'
      : preview.liquidity_warning
        ? 'preview-box warn'
        : 'preview-box';

  return (
    <div className="ticket-panel">
      <div className="ticket-side-tabs">
        <button
          className={`side-tab ${side === 'BUY' ? 'active-buy' : ''}`}
          onClick={() => {
            setSide('BUY');
            if (orderbook?.asks[0]) setPriceStr(orderbook.asks[0].price.toFixed(2));
          }}
        >
          闪电买入 (F1)
        </button>
        <button
          className={`side-tab ${side === 'SELL' ? 'active-sell' : ''}`}
          onClick={() => {
            setSide('SELL');
            if (orderbook?.bids[0]) setPriceStr(orderbook.bids[0].price.toFixed(2));
          }}
        >
          闪电卖出 (F2)
        </button>
      </div>

      <div className="ticket-body">
        <div className="form-row">
          <span className="form-label">证券标的</span>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4 }}>
            <span style={{ fontWeight: 700, color: '#222222', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {stockName} <span className="mono muted">{symbol.slice(2)}</span>
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexShrink: 0 }}>
              {side === 'BUY' && account?.margin_enabled && (
                isStStock ? (
                  <span
                    title="风险警示(ST/*ST)标的依据交易所两融细则禁止融资买入"
                    style={{
                      fontSize: 9.5,
                      fontWeight: 700,
                      padding: '0 4px',
                      borderRadius: 3,
                      background: '#fff1f0',
                      color: '#cf1322',
                      border: '1px solid #ffa39e',
                    }}
                  >
                    ST禁融资
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => setUseMargin((v) => !v)}
                    title={`开启/关闭融资买入（当前可用融资额度 ${fmtMoney(account.margin_buying_power || 0)} · 最高 ${(account.max_leverage || 2).toFixed(1)}x）`}
                    style={{
                      fontSize: 9.5,
                      fontWeight: 700,
                      padding: '1px 5px',
                      borderRadius: 3,
                      cursor: 'pointer',
                      border: effUseMargin ? '1px solid #722ed1' : '1px solid #d9d9d9',
                      background: effUseMargin ? '#f9f0ff' : '#fafafa',
                      color: effUseMargin ? '#722ed1' : '#555',
                    }}
                  >
                    {effUseMargin ? `⚡融资${(account.max_leverage || 2).toFixed(1)}x` : '融资'}
                  </button>
                )
              )}
              <span className="mono muted" style={{ fontSize: 10.5, color: effUseMargin ? '#722ed1' : undefined, fontWeight: effUseMargin ? 700 : 400 }}>
                {side === 'BUY'
                  ? `${effUseMargin ? '融买' : '可买'} ${fmtQtyUnit(maxBuyShares)}`
                  : `可卖 ${fmtQtyUnit(availSellShares)}${pos && pos.today_bought_qty > 0 ? ` (T+1冻${fmtQtyUnit(pos.today_bought_qty)})` : ''}`}
              </span>
            </div>
          </div>
        </div>

        <div className="form-row">
          <span className="form-label">委托方式</span>
          <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
            <select
              className="ctrl-select"
              style={{ flex: 1, minWidth: 0, height: 25, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}
              value={orderType}
              onChange={(e) => setOrderType(e.target.value as OrderType)}
            >
              {ORDER_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <select
              className="ctrl-select"
              style={{ width: 74, flexShrink: 0, height: 25, fontSize: 10.5, padding: '0 3px' }}
              value={stpMode}
              onChange={(e) => setStpMode(e.target.value as any)}
              title="自成交防范(STP)：防止与自己同标的对手方挂单自成交触发交易所对倒监管告警"
            >
              <option value="">STP关</option>
              <option value="REJECT_NEW">STP拒新</option>
              <option value="CANCEL_RESTING">STP撤旧</option>
              <option value="DECREMENT_AND_CANCEL">STP核减</option>
            </select>
          </div>
        </div>

        <div className="form-row">
          <span className="form-label">委托价格</span>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
            <div className="num-stepper">
              <button className="step-btn" disabled={isMarketType} onClick={() => stepPrice(-0.01)}>
                -
              </button>
              <input
                className="ticket-input mono"
                type="number"
                step="0.01"
                disabled={isMarketType}
                value={isMarketType ? '' : priceStr}
                placeholder={isMarketType ? '市价按对手盘实时撮合' : '输入价格'}
                onChange={(e) => setPriceStr(e.target.value)}
              />
              <button className="step-btn" disabled={isMarketType} onClick={() => stepPrice(0.01)}>
                +
              </button>
            </div>
            {!isMarketType && (
              <div className="quick-pills">
                <button className="q-pill" onClick={() => setQuickPrice('opp')}>对手价</button>
                <button className="q-pill" onClick={() => setQuickPrice('bid1')}>买一</button>
                <button className="q-pill" onClick={() => setQuickPrice('ask1')}>卖一</button>
                <button
                  className={`q-pill ${side === 'BUY' ? 'up' : 'down'}`}
                  title={
                    orderbook
                      ? side === 'BUY'
                        ? `2%价格笼子上限扫盘价 ¥${fmtNum(orderbook.buy_cage_max || orderbook.limit_up)}`
                        : `2%价格笼子下限砸盘价 ¥${fmtNum(orderbook.sell_cage_min || orderbook.limit_down)}`
                      : '笼子极限扫盘价'
                  }
                  onClick={() => setQuickPrice('cage')}
                >
                  {side === 'BUY' ? '+2%扫盘' : '-2%砸盘'}
                </button>
                <button
                  className={`q-pill ${side === 'BUY' ? 'up' : 'down'}`}
                  title={
                    orderbook
                      ? side === 'BUY'
                        ? `涨停价 ¥${fmtNum(orderbook.limit_up)}`
                        : `跌停价 ¥${fmtNum(orderbook.limit_down)}`
                      : ''
                  }
                  onClick={() => setQuickPrice(side === 'BUY' ? 'up' : 'down')}
                >
                  {side === 'BUY' ? '涨停' : '跌停'}
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="form-row">
          <span className="form-label">委托股数</span>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
            <div className="num-stepper">
              <button
                className="step-btn"
                onClick={() => {
                  const isOddSell = side === 'SELL' && availSellShares > 0 && availSellShares < (isStarBoard ? 200 : 100);
                  if (isOddSell) {
                    setQtyStr(String(availSellShares));
                    return;
                  }
                  const floor = isStarBoard ? 200 : 100;
                  const delta = isStarBoard ? 10 : 100;
                  setQtyStr(String(Math.max(floor, parsedQty - delta)));
                }}
              >
                -
              </button>
              <input
                className="ticket-input mono"
                type="number"
                step={isStarBoard ? '1' : '100'}
                min={side === 'SELL' ? '1' : isStarBoard ? '200' : '100'}
                value={qtyStr}
                onChange={(e) => setQtyStr(e.target.value)}
              />
              <button
                className="step-btn"
                onClick={() => setQtyStr(String(parsedQty + (isStarBoard ? 10 : 100)))}
              >
                +
              </button>
              <span className="mono muted" style={{ fontSize: 10.5, minWidth: 30, textAlign: 'right', flexShrink: 0 }}>
                {isStarBoard ? `${parsedQty}股` : `${Math.floor(parsedQty / 100)}手`}
              </span>
            </div>
            {orderType === 'ICEBERG' && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                <span className="muted" style={{ fontSize: 10.5, whiteSpace: 'nowrap' }}>明盘显露股数</span>
                <input
                  className="ticket-input mono"
                  style={{ height: 22, fontSize: 11 }}
                  type="number"
                  step="100"
                  min="100"
                  value={displayQtyStr}
                  onChange={(e) => setDisplayQtyStr(e.target.value)}
                />
              </div>
            )}
            <div className="quick-pills">
              <button className="q-pill" onClick={() => setFractionQty(0.25)}>1/4</button>
              <button className="q-pill" onClick={() => setFractionQty(0.5)}>1/2</button>
              <button className="q-pill" onClick={() => setFractionQty(1)}>全仓</button>
              <button className="q-pill gold" onClick={() => setDepthQty(1)}>
                满{side === 'BUY' ? '卖一' : '买一'}
              </button>
              <button className="q-pill gold" onClick={() => setDepthQty(5)}>
                满五档
              </button>
              <button
                className="q-pill"
                style={{ color: '#1677ff', borderColor: '#91caff', background: '#e6f4ff', fontWeight: 700 }}
                onClick={handleSmartSize}
                title="按当前五档深度、2%风控预算与≤25bp滑点上限自动测算不打穿盘口的安全委托股数"
              >
                智能算仓
              </button>
            </div>
            <div className="quick-pills" style={{ marginTop: 1 }}>
              <span className="muted" style={{ fontSize: 10, lineHeight: '20px', marginRight: 2 }}>按额:</span>
              {(
                [
                  [10_000, '¥1万'],
                  [50_000, '¥5万'],
                  [200_000, '¥20万'],
                  [1_000_000, '¥100万'],
                ] as const
              ).map(([amt, lbl]) => (
                <button
                  key={lbl}
                  className="q-pill mono"
                  style={{ fontSize: 10, padding: '0 5px' }}
                  onClick={() => setNotionalQty(amt)}
                  title={`按当前价换算 ${lbl} 对应股数，即时查看盘口吃单与滑点冲击`}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Live Pre-Trade Liquidity & Slippage Box */}
        <div className={previewClass}>
          {!preview ? (
            <div className="muted">输入价格和股数后实时测算对手盘流动性...</div>
          ) : !preview.can_submit ? (
            <div className="up" style={{ fontWeight: 600 }}>
              ⛔ {preview.reject_reason}
            </div>
          ) : (
            <>
              <div className="preview-kv mono">
                <span className="muted">
                  对手盘:{' '}
                  <b style={{ color: preview.available_opposing_qty < parsedQty ? '#d95a00' : '#222222' }}>
                    {fmtQtyUnit(preview.available_opposing_qty)}
                  </b>
                </span>
                <span className="muted">
                  预计成:{' '}
                  <b className={preview.immediate_fill_qty > 0 ? 'up' : 'muted'}>
                    {fmtQtyUnit(preview.immediate_fill_qty)}
                  </b>
                  {preview.unfilled_qty > 0 && (
                    <span className="gold">
                      /余{fmtQtyUnit(preview.unfilled_qty)}
                    </span>
                  )}
                </span>
              </div>
              <div className="preview-kv mono">
                <span className="muted">
                  均价:{' '}
                  <b style={{ color: '#222222' }}>
                    {preview.est_avg_fill_price > 0 ? `¥${preview.est_avg_fill_price.toFixed(2)}` : '--'}
                  </b>
                  {preview.immediate_fill_qty > 0 && (
                    <span style={{ marginLeft: 3 }} className={preview.est_slippage_bps > 5 ? 'up' : 'muted'}>
                      ({preview.est_slippage_bps >= 0 ? '+' : ''}
                      {preview.est_slippage_bps.toFixed(1)}bp)
                    </span>
                  )}
                </span>
                <span className="muted">
                  {fmtMoney(preview.est_amount)} 费¥{preview.est_fee.toFixed(0)}
                </span>
              </div>
              {parsedQty > 0 && (() => {
                const fillPct = Math.max(0, Math.min(100, Math.round((preview.immediate_fill_qty / parsedQty) * 100)));
                const remPct = Math.max(0, 100 - fillPct);
                const barCol = side === 'BUY' ? '#ff391a' : '#009c67';
                return (
                  <div style={{ marginTop: 2, marginBottom: 1 }}>
                    <div className="mono" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9.5, color: '#64748b', marginBottom: 2 }}>
                      <span>即时吃单 <b style={{ color: barCol }}>{fillPct}%</b></span>
                      {remPct > 0 && <span style={{ color: '#d46b08' }}>余量{isMarketType ? '撤单' : '排队'} {remPct}%</span>}
                    </div>
                    <div style={{ height: 4, borderRadius: 2, overflow: 'hidden', display: 'flex', background: '#eef1f5' }}>
                      <div style={{ width: `${fillPct}%`, background: barCol, transition: 'width 0.15s' }} />
                      {remPct > 0 && <div style={{ width: `${remPct}%`, background: '#ffd591' }} />}
                    </div>
                  </div>
                );
              })()}
              {preview.liquidity_warning &&
                !(preview.surveillance_warning && preview.surveillance_risk_level && preview.surveillance_risk_level !== 'SAFE') && (
                  <div className="gold" style={{ fontWeight: 600, fontSize: 10, lineHeight: 1.25 }}>
                    {preview.liquidity_warning}
                  </div>
                )}
              {preview.surveillance_warning && preview.surveillance_risk_level && preview.surveillance_risk_level !== 'SAFE' && (
                <div
                  title={preview.surveillance_warning}
                  style={{
                    marginTop: 1,
                    padding: '2.5px 6px',
                    borderRadius: 4,
                    fontSize: 10,
                    lineHeight: 1.25,
                    background: preview.surveillance_risk_level === 'CAUTION' ? '#fff7e6' : '#fff1f0',
                    border: `1px solid ${preview.surveillance_risk_level === 'CAUTION' ? '#ffd591' : '#ffa39e'}`,
                    color: preview.surveillance_risk_level === 'CAUTION' ? '#ad6800' : '#cf1322',
                    fontWeight: 600,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 5,
                  }}
                >
                  <span style={{ flex: 1, minWidth: 0 }}>{preview.surveillance_warning}</span>
                  {preview.recommend_algo && onOpenAlgoTab && (
                    <button
                      type="button"
                      onClick={onOpenAlgoTab}
                      style={{
                        border: '1px solid #91caff',
                        background: '#e6f4ff',
                        color: '#1677ff',
                        borderRadius: 3,
                        fontSize: 10,
                        fontWeight: 700,
                        padding: '1px 5px',
                        cursor: 'pointer',
                        whiteSpace: 'nowrap',
                        flexShrink: 0,
                      }}
                      title="一键切换至底部「条件/算法」页签，使用 TWAP / 冰山单拆分大单降低冲击"
                    >
                      ⚡ 拆单执行→
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Pinned Footer CTA: ALWAYS visible at bottom of OrderTicket regardless of warning height */}
      <div className="ticket-footer">
        <button
          className={`submit-order-btn ${side === 'BUY' ? 'submit-buy' : 'submit-sell'}`}
          style={effUseMargin ? { background: 'linear-gradient(90deg, #722ed1, #cf1322)' } : undefined}
          disabled={submitting || !preview?.can_submit}
          onClick={handleSubmit}
        >
          {submitting
            ? '撮合提交中...'
            : `${effUseMargin ? '⚡ 融资买入' : side === 'BUY' ? '确认买入' : '确认卖出'} ${stockName} (${fmtQtyUnit(parsedQty)})`}
        </button>
      </div>

      {/* Interactive Stop-Loss / Risk-Reward Smart Position Sizer & 1-Click OCO Bracket Popover */}
      {showSmartSizer && (
        <SmartSizerPopover
          symbol={symbol}
          stockName={stockName}
          side={side}
          useMargin={effUseMargin}
          onApplyQty={(q, msg) => {
            setQtyStr(String(q));
            onNotify(msg, 'ok');
          }}
          onOrderSubmitted={onOrderSubmitted}
          onOpenAlgoTab={onOpenAlgoTab}
          onNotify={onNotify}
          onClose={() => setShowSmartSizer(false)}
        />
      )}
    </div>
  );
};
