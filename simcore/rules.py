"""A-share exchange rules used by the simulator (prices are integer cents)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from . import evidence as ev

BUY, SELL = 1, -1

# --- boards ---------------------------------------------------------------

LIMIT_PCT = {"MAIN": 0.10, "ST": 0.10, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30, "US": 0.99}
BOARD_CN = {"MAIN": "主板", "ST": "风险警示", "STAR": "科创板", "CHINEXT": "创业板", "BSE": "北交所", "US": "美股"}
USD_CNY_FX = 7.25
US_TICKERS = {"NVDA", "AAPL", "TSLA", "MSFT", "AMZN", "META", "GOOGL", "SPY", "QQQ", "SPX", "NDX"}


def is_us_symbol(symbol: str) -> bool:
    return symbol.lower().startswith("us") and len(symbol) >= 3 and symbol[2:].isalpha()


def classify(symbol: str, name: str = "") -> tuple[str, str]:
    """Return (exchange, board) for a normalised symbol such as 'sh600519', 'bj920799', or 'usNVDA'."""
    if is_us_symbol(symbol):
        return "US", "US"
    ex = symbol[:2].upper()
    code = symbol[2:]
    if ex == "BJ" or code.startswith(("43", "83", "87", "88", "92")):
        return "BJ", "BSE"
    if code.startswith(("688", "689")):
        return "SH", "STAR"
    if code.startswith(("300", "301")):
        return "SZ", "CHINEXT"
    if "ST" in name.upper():
        return ex, "ST"
    return ex, "MAIN"


def normalize_symbol(raw: str) -> str:
    s = raw.strip()
    lo = s.lower()
    if lo.startswith("us") and len(s) >= 3 and s[2:].isalpha():
        return "us" + s[2:].upper()
    if s.isalpha() and 1 <= len(s) <= 5 and s.upper() in US_TICKERS:
        return "us" + s.upper()
    if lo[:2] in ("sh", "sz", "bj") and len(lo) == 8 and lo[2:].isdigit():
        return lo
    digits = "".join(ch for ch in lo if ch.isdigit())
    if len(digits) != 6:
        raise ValueError(f"无效的股票代码: {raw}")
    if digits.startswith(("6", "9")) and not digits.startswith("92"):
        return "sh" + digits
    if digits.startswith(("4", "8", "92")):
        return "bj" + digits
    return "sz" + digits


def _round_cents(x: Decimal) -> int:
    return int((x * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# --- US: Limit Up-Limit Down & market-wide circuit breakers ([US-LULD]) ------------------
# Tier 1 = S&P 500 / Russell 1000 members and certain ETPs; every US ticker simulated here is Tier 1.
US_TIER1 = {"NVDA", "AAPL", "TSLA", "MSFT", "AMZN", "META", "GOOGL", "SPY", "QQQ"}
LULD_REF_WINDOW = 300.0          # reference price = average price over the preceding 5 minutes
LULD_LIMIT_STATE_SEC = 15.0      # limit state not cleared within 15 s → trading pause
LULD_PAUSE_SEC = 300.0           # 5-minute trading pause
MWCB_LEVELS = ((0.07, 900.0), (0.13, 900.0), (0.20, None))   # S&P 500 decline → halt (None = rest of day)


def luld_pct(ticker: str, ref_usd: float, t: float) -> float:
    """LULD percentage band (Amendment 18, 2020-): no doubling at the open; in the last 25 minutes
    doubled only for Tier 1 and for Tier 2 with a reference price ≤ $3.00."""
    tier1 = ticker.upper() in US_TIER1
    if ref_usd > 3.0:
        pct = 0.05 if tier1 else 0.10
    elif ref_usd >= 0.75:
        pct = 0.20
    else:
        pct = min(0.75, 0.15 / max(0.01, ref_usd))
    if t >= T_1500 - 25 * 60 and (tier1 or ref_usd <= 3.0):
        pct *= 2.0
    return pct


def price_limits(prev_close_c: int, board: str) -> tuple[int, int]:
    """(跌停, 涨停) in cents.  US equities have no daily limit: this is only the opening LULD band
    (Tier 1, 5% around the previous close); during the session the band follows the 5-minute
    reference price (StockMarket._luld_update)."""
    if board == "US":
        pct = 0.05 if prev_close_c > 300 else 0.20
        return max(1, int(round(prev_close_c * (1 - pct)))), max(prev_close_c + 1, int(round(prev_close_c * (1 + pct))))
    pc = Decimal(prev_close_c) / 100
    pct = Decimal(str(LIMIT_PCT[board]))
    up = _round_cents(pc * (1 + pct))
    dn = max(1, _round_cents(pc * (1 - pct)))
    return dn, up


def pump_move_threshold(board: str) -> float:
    """拉抬打压 3 分钟涨跌幅阈值，按涨跌幅比例由科创板 4% 折算（见 evidence）。"""
    if board == "US":
        return 0.08
    return ev.PUMP_MOVE_STAR * LIMIT_PCT[board] / LIMIT_PCT["STAR"]


def close_auction_move_threshold(board: str) -> float:
    if board == "US":
        return 0.06
    return ev.CLOSE_AUCTION_MOVE_STAR * LIMIT_PCT[board] / LIMIT_PCT["STAR"]


def open_auction_move_threshold(board: str) -> float:
    if board == "US":
        return 0.10
    return ev.OPEN_AUCTION_MOVE_STAR * LIMIT_PCT[board] / LIMIT_PCT["STAR"]


# --- price cage (有效申报价格范围) -------------------------------------------

def price_cage(side: int, board: str, best_bid: Optional[int], best_ask: Optional[int],
               last: Optional[int], prev_close: int) -> tuple[int, int]:
    """Return allowed [lo, hi] (cents) for a limit order in continuous trading.

    主板/创业板/科创板：±2% 或 ±10 ticks；北交所 ±5%；美股没有价格笼子（只受 LULD 价格带约束）。
    """
    if board == "US":
        return 1, 10 ** 12
    pct = Decimal("0.05") if board == "BSE" else Decimal("0.02")
    if side == BUY:
        bench = best_ask or best_bid or last or prev_close
        hi = max(_round_cents(Decimal(bench) / 100 * (1 + pct)), bench + 10)
        return 1, hi
    bench = best_bid or best_ask or last or prev_close
    lo = min(_round_cents(Decimal(bench) / 100 * (1 - pct)), bench - 10)
    return max(1, lo), 10 ** 12


# --- lots -----------------------------------------------------------------

def max_order_qty(board: str, exchange: str, is_market: bool) -> int:
    if board == "STAR":
        return 50_000 if is_market else 100_000
    if board == "CHINEXT":
        return 150_000 if is_market else 300_000
    return 1_000_000


def validate_qty(board: str, exchange: str, side: int, qty: int, sellable: int,
                 is_market: bool) -> Optional[str]:
    """Return an error message or None.  Mirrors the lot rules of each board (incl. US 1-share odd-lot)."""
    if qty <= 0:
        return "委托数量必须大于0"
    if qty > max_order_qty(board, exchange, is_market):
        return f"单笔申报超过上限 {max_order_qty(board, exchange, is_market)} 股"
    if board == "US":
        if side == SELL and qty > sellable:
            return f"可卖数量不足（当前可卖 {sellable} 股，美股支持 T+0 当日回转）"
        return None
    if side == BUY:
        if board == "STAR":
            if qty < 200:
                return "科创板单笔买入不得少于200股（超出部分可按1股递增）"
            return None
        if board == "BSE":
            if qty < 100:
                return "北交所单笔买入不得少于100股（超出部分可按1股递增）"
            return None
        if qty % 100:
            return "买入数量必须为100股的整数倍"
        return None
    # sell
    if qty > sellable:
        return f"可卖数量不足（可卖 {sellable} 股，当日买入次日方可卖出）"
    min_lot = 200 if board == "STAR" else 100
    if board in ("STAR", "BSE"):
        if qty < min_lot and qty != sellable:
            return f"单笔卖出不得少于{min_lot}股（余额不足时须一次性卖出）"
        return None
    # 主板/创业板：100 股整数倍；不足 100 股的零股部分须一次性卖出
    if qty % 100 and qty % 100 != sellable % 100:
        return "卖出数量须为100股整数倍，零股须一次性卖出"
    return None


# --- order types ----------------------------------------------------------

ORDER_TYPES = {
    "LIMIT": "限价委托",
    "CP_BEST": "对手方最优价格",
    "OWN_BEST": "本方最优价格",
    "IOC": "即时成交剩余撤销",
    "B5_IOC": "最优五档即时成交剩余撤销",
    "B5_TL": "最优五档即时成交剩余转限价",
    "FOK": "全额成交或撤销",
}


def allowed_order_types(exchange: str) -> list[str]:
    if exchange == "SH":
        return ["LIMIT", "CP_BEST", "OWN_BEST", "B5_IOC", "B5_TL"]
    if exchange == "SZ":
        return ["LIMIT", "CP_BEST", "OWN_BEST", "IOC", "B5_IOC", "FOK"]
    if exchange == "US":
        return ["LIMIT", "CP_BEST", "IOC", "FOK"]
    return ["LIMIT", "CP_BEST", "OWN_BEST", "B5_IOC", "B5_TL"]


# --- fees -----------------------------------------------------------------

@dataclass
class Fees:
    commission_rate: float = 0.00025
    commission_min: float = 5.0
    stamp_rate_sell: float = 0.0005      # 2023-08-28 起减半征收
    transfer_rate: float = 0.00001       # 过户费 十万分之一（双向）

    def calc(self, side: int, amount: float, is_us: bool = False) -> tuple[float, float, float]:
        if is_us:
            comm = max(1.0, round(amount * 0.0002, 2)) if amount > 0 else 0.0
            sec_fee = round(amount * 0.0000278, 2) if side == SELL else 0.0
            return comm, sec_fee, 0.0
        comm = max(self.commission_min, round(amount * self.commission_rate, 2)) if amount > 0 else 0.0
        stamp = round(amount * self.stamp_rate_sell, 2) if side == SELL else 0.0
        transfer = round(amount * self.transfer_rate, 2)
        return comm, stamp, transfer


# --- sessions (seconds from 09:15:00) ---------------------------------------

T_0915 = 0
T_0920 = 5 * 60
T_0925 = 10 * 60
T_0930 = 15 * 60
T_1130 = T_0930 + 120 * 60
T_1300 = T_1130            # lunch break is skipped on the sim clock
T_1457 = T_1300 + 117 * 60
T_1500 = T_1457 + 3 * 60
DAY_END = T_1500


def phase(t: float) -> str:
    if t < T_0920:
        return "OPEN_AUCTION"           # 可申报、可撤单
    if t < T_0925:
        return "OPEN_AUCTION_NC"        # 可申报、不可撤单
    if t < T_0930:
        return "PRE_OPEN"               # 9:25-9:30 交易所不处理申报（券商代为排队）
    if t < T_1457:
        return "CONTINUOUS"
    if t < T_1500:
        return "CLOSE_AUCTION"          # 可申报、不可撤单
    return "CLOSED"


PHASE_CN = {
    "OPEN_AUCTION": "集合竞价", "OPEN_AUCTION_NC": "集合竞价(不可撤)", "PRE_OPEN": "竞价结束待开盘",
    "CONTINUOUS": "连续竞价", "CLOSE_AUCTION": "收盘集合竞价", "CLOSED": "已收盘",
}


def clock_str(t: float) -> str:
    """Wall-clock string for sim seconds since 09:15 (lunch break skipped)."""
    t = max(0.0, min(t, DAY_END))
    if t < T_1130:
        base = 9 * 3600 + 15 * 60 + t
    else:
        base = 13 * 3600 + (t - T_1300)
    s = int(base)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def slot5(t: float) -> Optional[int]:
    """5-minute slot 0..47 of the trading session (sim clock skips lunch); None before 09:30.

    Slot 0 = 09:30–09:35 … 23 = 11:25–11:30, 24 = 13:00–13:05 … 47 = 14:55–15:00 (incl. 收盘集合竞价).
    """
    if t < T_0930:
        return None
    return max(0, min(47, int((t - T_0930) // 300)))


def minute_index(t: float) -> int:
    """Index into the 241-point THS 分时 axis.

    0 = 09:30 (opening auction print), 1 = 09:31 bar (09:30:00-09:30:59), …,
    120 = 11:30, 121 = 13:01, …, 240 = 15:00 (includes the closing auction).
    """
    if t < T_0930:
        return 0
    m = int((t - T_0930) // 60) + 1
    return max(0, min(240, m))


# --- intraday behavioural session regimes -----------------------------------

T_1015 = T_0930 + 45 * 60
T_1415 = T_1300 + 75 * 60

SESSION_REGIMES = {
    "AUCTION":     {"cn": "竞价定调期", "watch": 0.85, "herd": 0.80, "react": 1.00, "hes_add":  0.00, "hot": 1.00},
    "OPEN_PRIME":  {"cn": "早盘黄金博弈期", "watch": 1.00, "herd": 1.35, "react": 0.65, "hes_add": -0.10, "hot": 1.50},
    "MIDDAY_LULL": {"cn": "午盘冷清分化期", "watch": 0.32, "herd": 0.30, "react": 3.00, "hes_add":  0.20, "hot": 0.30},
    "CLOSE_FOCUS": {"cn": "尾盘再聚焦期", "watch": 0.82, "herd": 1.15, "react": 0.80, "hes_add": -0.05, "hot": 1.30},
    "CLOSED":      {"cn": "已收盘", "watch": 0.00, "herd": 0.00, "react": 1.00, "hes_add":  0.00, "hot": 0.00},
}


def session_regime(t: float) -> tuple[str, dict]:
    """Return (regime_key, params) reflecting realistic A-share attention rhythm across the day."""
    if t < T_0930:
        return "AUCTION", SESSION_REGIMES["AUCTION"]
    if t < T_1015:
        return "OPEN_PRIME", SESSION_REGIMES["OPEN_PRIME"]
    if t < T_1415:
        return "MIDDAY_LULL", SESSION_REGIMES["MIDDAY_LULL"]
    if t < DAY_END:
        return "CLOSE_FOCUS", SESSION_REGIMES["CLOSE_FOCUS"]
    return "CLOSED", SESSION_REGIMES["CLOSED"]

