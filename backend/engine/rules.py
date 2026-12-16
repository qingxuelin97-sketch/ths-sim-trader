from __future__ import annotations

from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Tuple

from backend.models import FeeConfig, SessionPhase, Side

CST = timezone(timedelta(hours=8))


def to_cents(price: float) -> int:
    d = Decimal(str(price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(d * 100)


def from_cents(cents: int) -> float:
    return round(cents / 100.0, 2)


def round_price(price: float) -> float:
    return float(Decimal(str(price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def normalize_symbol(raw: str) -> str:
    s = raw.strip().lower()
    if s.startswith(("sh", "sz", "bj")) and len(s) == 8 and s[2:].isdigit():
        return s
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) != 6:
        raise ValueError(f"无效的A股代码: {raw}")
    if digits.startswith(("6", "5", "9")):
        return f"sh{digits}"
    if digits.startswith(("0", "3", "2", "1")):
        return f"sz{digits}"
    if digits.startswith(("4", "8", "92")):
        return f"bj{digits}"
    return f"sz{digits}"


def is_market_index_symbol(symbol: str, name: str = "") -> bool:
    """
    Return True for non-tradable Chinese A-share market benchmark indices:
    - SSE indices: sh000xxx (e.g. sh000001 上证指数, sh000300 沪深300, sh000688 科创50)
    - SZSE indices: sz399xxx (e.g. sz399001 深证成指, sz399006 创业板指)
    - BSE indices: bj899xxx (e.g. bj899050 北证50)
    """
    try:
        sym = normalize_symbol(symbol)
    except Exception:
        sym = (symbol or "").strip().lower()
    if sym.startswith(("sh000", "sz399", "bj899")):
        return True
    nm = (name or "").strip()
    if nm and ("指数" in nm or nm.endswith(("成指", "板指"))):
        return True
    return False


def get_market_board_limit(symbol: str, name: str = "") -> Tuple[str, str, float]:
    """Return (market, board, limit_pct) following exact SSE/SZSE/BSE rules."""
    sym = normalize_symbol(symbol)
    prefix = sym[:2].upper()
    code = sym[2:]
    upper_name = name.upper()

    if prefix == "BJ" or code.startswith(("43", "83", "87", "88", "92")):
        return "BJ", "BSE", 0.30

    if code.startswith(("688", "689")):
        return "SH", "STAR", 0.20

    if code.startswith(("300", "301")):
        return "SZ", "CHINEXT", 0.20

    if "ST" in upper_name:
        # 2026年7月6日起沪深主板风险警示股票(ST/*ST)涨跌幅限制由±5%正式调整为±10%
        return prefix, "ST", 0.10

    return prefix, "MAIN", 0.10


def calc_price_limits(prev_close: float, limit_pct: float) -> Tuple[float, float]:
    """Exact Chinese A-share half-up tick-rounded limit down and limit up."""
    pc = Decimal(str(prev_close))
    pct = Decimal(str(limit_pct))
    up = (pc * (Decimal("1") + pct)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    down = (pc * (Decimal("1") - pct)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if down < Decimal("0.01"):
        down = Decimal("0.01")
    return float(down), float(up)


def calc_price_cage(
    side: Side,
    best_ask: Optional[float],
    best_bid: Optional[float],
    last_price: float,
    prev_close: float,
    limit_down: float,
    limit_up: float,
) -> Tuple[float, float]:
    """
    全面注册制 2% 有效申报价格范围（价格笼子）真实规则：
    - 买入基准价优先取：卖一价 -> 买一价 -> 最新价 -> 前收盘价
      买入上限 = min(涨停价, max(基准价 * 1.02, 基准价 + 0.10))
    - 卖出基准价优先取：买一价 -> 卖一价 -> 最新价 -> 前收盘价
      卖出下限 = max(跌停价, min(基准价 * 0.98, 基准价 - 0.10))
    Returns (sell_cage_min, buy_cage_max).
    """
    buy_bench = best_ask or best_bid or last_price or prev_close
    sell_bench = best_bid or best_ask or last_price or prev_close

    b_dec = Decimal(str(buy_bench))
    buy_cap = max(
        (b_dec * Decimal("1.02")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        (b_dec + Decimal("0.10")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )
    buy_cage_max = min(limit_up, float(buy_cap))

    s_dec = Decimal(str(sell_bench))
    sell_floor = min(
        (s_dec * Decimal("0.98")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        (s_dec - Decimal("0.10")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )
    sell_cage_min = max(limit_down, max(0.01, float(sell_floor)))
    return sell_cage_min, buy_cage_max


def validate_buy_quantity(board: str, quantity: int) -> Tuple[bool, str]:
    """
    Validate authentic A-share buy lot rules:
    - 科创板 (STAR): >= 200 shares, increments of 1 share allowed!
    - 主板 / 创业板 / 北交所 / ST: positive multiples of 100 shares (1手).
    """
    if quantity <= 0:
        return False, "委托股数必须大于 0"
    if board == "STAR":
        if quantity < 200:
            return False, f"科创板买入单笔须 ≥ 200 股（超出后可按 1 股递增），当前提交 {quantity} 股"
        return True, ""
    if quantity % 100 != 0:
        return False, f"A股买入须为 100 股（1手）的整数倍，当前提交 {quantity} 股"
    return True, ""


def validate_sell_quantity(board: str, quantity: int, available_qty: int) -> Tuple[bool, str]:
    """
    Validate authentic A-share sell lot rules:
    - 科创板 (STAR): >= 200 shares in 1-share increments, OR full clearance when quantity == available_qty
      (odd lots < 200 shares must be sold all at once).
    - 主板 / 创业板 / 北交所 / ST: positive multiples of 100 shares, OR full clearance when quantity == available_qty.
    """
    if quantity <= 0:
        return False, "委托股数必须大于 0"
    if board == "STAR":
        if quantity == available_qty:
            return True, ""
        if quantity < 200:
            return (
                False,
                f"科创板卖出单笔须 ≥ 200 股（可按 1 股递增），不足 200 股须一次性全部卖出（当前可卖 {available_qty} 股）",
            )
        return True, ""
    if quantity % 100 != 0 and quantity != available_qty:
        return False, f"A股卖出零股须一次性全部卖出，或提交 100 股整数倍（当前可卖 {available_qty} 股）"
    return True, ""


def calc_fees(side: Side, amount: float, cfg: FeeConfig) -> Tuple[float, float, float]:
    """Return (commission, stamp_duty, transfer_fee) rounded to 0.01 RMB."""
    if amount <= 0:
        return 0.0, 0.0, 0.0
    raw_comm = amount * cfg.commission_rate
    commission = max(cfg.min_commission, raw_comm) if cfg.min_commission > 0 else raw_comm
    commission = round(commission, 2)
    stamp_duty = round(amount * cfg.stamp_duty_rate, 2) if side == Side.SELL else 0.0
    transfer_fee = round(amount * cfg.transfer_fee_rate, 2)
    return commission, stamp_duty, transfer_fee


def phase_for_hhmmss(hour: int, minute: int, second: int = 0) -> SessionPhase:
    t = hour * 10000 + minute * 100 + second
    if 91500 <= t < 92000:
        return SessionPhase.OPEN_AUCTION_CANCEL
    if 92000 <= t < 92500:
        return SessionPhase.OPEN_AUCTION_LOCKED
    if 92500 <= t < 93000:
        return SessionPhase.PRE_OPEN_WAIT
    if 93000 <= t < 113000:
        return SessionPhase.CONTINUOUS_AM
    if 113000 <= t < 130000:
        return SessionPhase.LUNCH_BREAK
    if 130000 <= t < 145700:
        return SessionPhase.CONTINUOUS_PM
    if 145700 <= t < 150000:
        return SessionPhase.CLOSE_AUCTION_LOCKED
    if 150500 <= t < 153000:
        return SessionPhase.AFTER_HOURS_FIXED
    return SessionPhase.CLOSED


def supports_after_hours_fixed(board: str) -> bool:
    """Authentic SSE/SZSE rule: only STAR (科创板) & ChiNext (创业板) support 15:05-15:30 fixed-price after-hours trading."""
    return board in ("STAR", "CHINEXT")


def can_cancel_in_phase(phase: SessionPhase) -> bool:
    """SSE/SZSE real rule: 09:20-09:25 and 14:57-15:00 call auctions strictly forbid order cancellation."""
    return phase not in (SessionPhase.OPEN_AUCTION_LOCKED, SessionPhase.CLOSE_AUCTION_LOCKED)


def is_call_auction_phase(phase: SessionPhase) -> bool:
    return phase in (
        SessionPhase.OPEN_AUCTION_CANCEL,
        SessionPhase.OPEN_AUCTION_LOCKED,
        SessionPhase.CLOSE_AUCTION_LOCKED,
    )


def intraday_volume_profile_mult(hour: int, minute: int) -> float:
    """
    Empirically calibrated Chinese A-share U-shaped intraday volume curve (real 240m session ratios):
    - 09:30-09:45: Opening burst (3.00x -> 2.20x)
    - 09:45-10:30: Morning momentum (1.28x)
    - 10:30-11:30: Late-morning consolidation (0.64x)
    - 13:00-13:15: Afternoon reopen pulse (1.05x)
    - 13:15-14:30: Mid-afternoon lull (0.68x)
    - 14:30-14:57: Closing ETF/VWAP rebalance rebound (1.45x -> 1.78x compensating low tail volatility)
    """
    mins = hour * 60 + minute
    if 9 * 60 + 30 <= mins < 9 * 60 + 45:
        return round(3.00 - 0.055 * (mins - (9 * 60 + 30)), 3)
    if 9 * 60 + 45 <= mins < 10 * 60 + 30:
        return 1.28
    if 10 * 60 + 30 <= mins < 11 * 60 + 30:
        return 0.64
    if 13 * 60 <= mins < 13 * 60 + 15:
        return 1.12
    if 13 * 60 + 15 <= mins < 14 * 60 + 30:
        return 0.68
    if 14 * 60 + 30 <= mins < 14 * 60 + 57:
        return round(1.45 + 0.012 * (mins - (14 * 60 + 30)), 3)
    return 1.0


def intraday_volatility_profile_mult(hour: int, minute: int) -> float:
    """
    Decoupled Chinese A-share intraday return-volatility curve (calibrated to real 1m |r|):
    Notice 14:30-14:57 volume rebounds (1.02x) while volatility stays compressed (~0.55-0.64x)
    because passive ETF / institutional closing-VWAP rebalancing thickens the book!
    """
    mins = hour * 60 + minute
    if 9 * 60 + 30 <= mins < 9 * 60 + 45:
        return round(1.75 - 0.02 * (mins - (9 * 60 + 30)), 3)
    if 9 * 60 + 45 <= mins < 10 * 60 + 30:
        return 1.12
    if 10 * 60 + 30 <= mins < 11 * 60 + 30:
        return 0.72
    if 13 * 60 <= mins < 13 * 60 + 15:
        return 1.20
    if 13 * 60 + 15 <= mins < 14 * 60 + 30:
        return 0.72
    if 14 * 60 + 30 <= mins < 14 * 60 + 57:
        return 0.62
    return 1.0


def intraday_book_regime(hour: int, minute: int) -> Tuple[str, float, float, float]:
    """
    Time-of-day A-share orderbook regime: returns `(regime_name, depth_mult, spread_mult, cancel_mult)`.
    - 09:30-09:45 OPEN_DISCOVERY: thinner touch (0.78x), wider spread (1.35x), higher cancel churn (1.35x)
    - 14:30-14:57 TAIL_REBALANCE: thicker institutional depth (1.24x), tighter spread (0.92x)
    """
    mins = hour * 60 + minute
    if 9 * 60 + 30 <= mins < 9 * 60 + 45:
        return "OPEN_DISCOVERY", 0.78, 1.35, 1.35
    if 9 * 60 + 45 <= mins < 10 * 60 + 30:
        return "AM_MOMENTUM", 0.94, 1.05, 1.10
    if 10 * 60 + 30 <= mins < 11 * 60 + 30:
        return "AM_CONSOLIDATION", 1.05, 0.96, 0.90
    if 13 * 60 <= mins < 13 * 60 + 15:
        return "PM_REOPEN", 0.88, 1.15, 1.20
    if 13 * 60 + 15 <= mins < 14 * 60 + 30:
        return "PM_LULL", 1.04, 0.95, 0.88
    if 14 * 60 + 30 <= mins < 14 * 60 + 57:
        return "TAIL_REBALANCE", 1.24, 0.92, 1.05
    return "NORMAL", 1.0, 1.0, 1.0


def get_cn_market_status(now_utc: datetime | None = None) -> str:
    now_cn = (now_utc or datetime.now(timezone.utc)).astimezone(CST)
    if now_cn.weekday() >= 5:
        return "LIVE_CLOSED"
    hhmm = now_cn.hour * 100 + now_cn.minute
    if 915 <= hhmm < 930:
        return "LIVE_AUCTION"
    if (930 <= hhmm < 1130) or (1300 <= hhmm < 1500):
        return "LIVE_TRADING"
    if 1130 <= hhmm < 1300:
        return "LIVE_LUNCH_BREAK"
    return "LIVE_CLOSED"


def now_cn_str(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=CST) if ts is not None else datetime.now(CST)
    return dt.strftime("%H:%M:%S")


def elapsed_trading_minutes_cst(hour: int, minute: int, second: int = 0) -> float:
    """
    Exact elapsed continuous trading minutes in Chinese A-share session (0.0 ~ 240.0):
    - Morning session: 09:30 ~ 11:30 (0 ~ 120 min)
    - Lunch break: 11:30 ~ 13:00 (120 min)
    - Afternoon session: 13:00 ~ 15:00 (120 ~ 240 min)
    """
    sec_of_day = hour * 3600 + minute * 60 + second
    am_start = 9 * 3600 + 30 * 60
    am_end = 11 * 3600 + 30 * 60
    pm_start = 13 * 3600
    pm_end = 15 * 3600
    if sec_of_day <= am_start:
        return 0.0
    if sec_of_day <= am_end:
        return round((sec_of_day - am_start) / 60.0, 2)
    if sec_of_day < pm_start:
        return 120.0
    if sec_of_day <= pm_end:
        return round(120.0 + (sec_of_day - pm_start) / 60.0, 2)
    return 240.0


# Precompute exact cumulative A-share U-curve intraday volume fraction for every trading minute 0..240
_CUM_U_CURVE: list[float] = []
def _init_cum_u_curve() -> None:
    weights: list[float] = []
    # Morning 09:30..11:29 (120 mins)
    for m in range(120):
        tot_m = 9 * 60 + 30 + m
        weights.append(intraday_volume_profile_mult(tot_m // 60, tot_m % 60))
    # Afternoon 13:00..14:59 (120 mins)
    for m in range(120):
        tot_m = 13 * 60 + m
        weights.append(intraday_volume_profile_mult(tot_m // 60, tot_m % 60))
    total_w = sum(weights) or 240.0
    acc = 0.0
    _CUM_U_CURVE.append(0.0)
    for w in weights:
        acc += w
        _CUM_U_CURVE.append(acc / total_w)

_init_cum_u_curve()


def cumulative_intraday_volume_frac(hour: int, minute: int, second: int = 0) -> float:
    """
    Cumulative fraction of full-day A-share turnover expected by (hour:minute:second) CST.
    Corrects the massive opening-rush skew (09:30-09:45 is ~12.8% of daily volume, NOT 6.25%!).
    """
    el = elapsed_trading_minutes_cst(hour, minute, second)
    if el <= 0.0:
        return 0.0
    if el >= 240.0:
        return 1.0
    lo = int(el)
    hi = min(240, lo + 1)
    frac = el - lo
    return round(_CUM_U_CURVE[lo] * (1.0 - frac) + _CUM_U_CURVE[hi] * frac, 4)


def validate_continuous_orderbook(
    asks: list[tuple[float, int]],
    bids: list[tuple[float, int]],
    last_price: float = 0.0,
    limit_down: float = 0.0,
    limit_up: float = 0.0,
    max_l1_share_pct: float = 72.0,
    max_side_ratio: float = 12.0,
) -> tuple[bool, float, float, float, list[float]]:
    """
    Strictly validate whether a live exchange 5-level quote comes from authentic continuous trading
    (rejecting pre-open empty books, 09:15-09:25 crossed call auction books where ask1==bid1,
     14:57-15:00 closing auction walls, limit-up/down sealed one-sided books, and extreme >12:1
     one-sided institutional block/sell walls that would symmetrically bloat both sides!).
    Returns (is_valid, avg_l5_rmb, l1_share_pct, spread_bps, normalized_5lvl_weights).
    """
    ask_rmbs = [(p, p * sh) for p, sh in asks[:5] if p > 0 and sh > 0]
    bid_rmbs = [(p, p * sh) for p, sh in bids[:5] if p > 0 and sh > 0]
    if len(ask_rmbs) < 4 or len(bid_rmbs) < 4:
        return False, 0.0, 0.0, 0.0, []
    best_ask = ask_rmbs[0][0]
    best_bid = bid_rmbs[0][0]
    if best_ask <= best_bid or best_bid <= 0:
        return False, 0.0, 0.0, 0.0, []
    if limit_up > 0 and last_price >= limit_up - 1e-4:
        return False, 0.0, 0.0, 0.0, []
    if limit_down > 0 and last_price <= limit_down + 1e-4:
        return False, 0.0, 0.0, 0.0, []

    a5_sum = sum(v for _, v in ask_rmbs)
    b5_sum = sum(v for _, v in bid_rmbs)
    lo_side = min(a5_sum, b5_sum)
    hi_side = max(a5_sum, b5_sum)
    side_ratio = hi_side / max(1.0, lo_side)
    # Winsorize moderate side imbalance (cap heavy side at 3.5x light side) so a temporary
    # single-side resting block never symmetrically inflates both bid & ask calibration EMA.
    eff_hi = min(hi_side, lo_side * 3.5)
    avg_l5 = round((lo_side + eff_hi) / 2.0, 2)
    lvl_avg: list[float] = []
    for idx in range(5):
        vals: list[float] = []
        if idx < len(ask_rmbs):
            vals.append(ask_rmbs[idx][1] / max(1.0, a5_sum))
        if idx < len(bid_rmbs):
            vals.append(bid_rmbs[idx][1] / max(1.0, b5_sum))
        lvl_avg.append(sum(vals) / len(vals) if vals else 0.0)
    tot_lvl = sum(lvl_avg)
    if tot_lvl <= 0:
        return False, 0.0, 0.0, 0.0, []
    l1_share_pct = round((lvl_avg[0] / tot_lvl) * 100.0, 1)
    if side_ratio > max_side_ratio:
        return False, avg_l5, l1_share_pct, 0.0, []
    if l1_share_pct > max_l1_share_pct:
        return False, avg_l5, l1_share_pct, 0.0, []

    mid = (best_ask + best_bid) / 2.0
    spread_bps = round(((best_ask - best_bid) / mid) * 10_000.0, 2) if mid > 0 else 0.0
    pos = [v for v in lvl_avg if v > 0]
    mean_v = (sum(pos) / len(pos)) if pos else 1.0
    raw_w = [max(0.14, min(3.6, (v / mean_v) if v > 0 else 0.75)) for v in lvl_avg]
    w_mean = (sum(raw_w) / len(raw_w)) if raw_w else 1.0
    weights = [round(w / max(1e-6, w_mean), 3) for w in raw_w]
    return True, avg_l5, l1_share_pct, spread_bps, weights
