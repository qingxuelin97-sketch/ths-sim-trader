"""Exchange rules and the order book of the v2 engine."""
import random

from simcore import rules as R
from simcore.book import BUY, SELL, LimitOrderBook, Order


def test_price_limits_by_board():
    assert R.price_limits(1000, "MAIN") == (900, 1100)
    assert R.price_limits(1000, "ST") == (900, 1100)          # ST ±10% since 2026-07-06
    assert R.price_limits(1000, "STAR") == (800, 1200)
    assert R.price_limits(1000, "CHINEXT") == (800, 1200)
    assert R.price_limits(1000, "BSE") == (700, 1300)
    # half-up rounding to the cent: 9.26 * 1.1 = 10.186 -> 10.19
    assert R.price_limits(926, "MAIN") == (833, 1019)


def test_classify_boards():
    assert R.classify("sh688981")[1] == "STAR"
    assert R.classify("sz300750")[1] == "CHINEXT"
    assert R.classify("sh600519")[1] == "MAIN"
    assert R.classify("sz000001", "*ST某某")[1] == "ST"
    assert R.classify("bj830799")[1] == "BSE"


def test_price_cage_two_percent_or_ten_ticks():
    lo, hi = R.price_cage(BUY, "MAIN", 1000, 1001, 1000, 1000)
    assert hi == 1021                                      # 1001*1.02 = 1021.02 -> 1021 > 1001+10
    lo, hi = R.price_cage(BUY, "MAIN", 300, 301, 300, 300)
    assert hi == 311                                       # low price: +10 ticks dominates
    lo, hi = R.price_cage(SELL, "MAIN", 1000, 1001, 1000, 1000)
    assert lo == 980
    lo, hi = R.price_cage(BUY, "BSE", 1000, 1000, 1000, 1000)
    assert hi == 1050                                      # 北交所 5%


def test_lot_rules():
    v = R.validate_qty
    assert v("MAIN", "SH", BUY, 150, 0, False)             # not a multiple of 100
    assert v("MAIN", "SH", BUY, 200, 0, False) is None
    assert v("STAR", "SH", BUY, 199, 0, False)             # STAR minimum 200
    assert v("STAR", "SH", BUY, 201, 0, False) is None     # then 1-share steps
    assert v("BSE", "BJ", BUY, 101, 0, False) is None
    assert v("MAIN", "SH", SELL, 300, 250, False)          # more than sellable
    assert v("MAIN", "SH", SELL, 250, 250, False) is None  # odd lot sold together
    assert v("MAIN", "SH", SELL, 150, 250, False) is None  # 1 lot + the whole odd lot
    assert v("MAIN", "SH", SELL, 120, 250, False)          # splits the odd lot
    assert v("STAR", "SH", BUY, 100_001, 0, False)         # STAR limit order max 10万股


def test_sessions_and_minute_axis():
    assert R.phase(0) == "OPEN_AUCTION"
    assert R.phase(R.T_0920 + 1) == "OPEN_AUCTION_NC"
    assert R.phase(R.T_0925 + 1) == "PRE_OPEN"
    assert R.phase(R.T_0930) == "CONTINUOUS"
    assert R.phase(R.T_1457 + 1) == "CLOSE_AUCTION"
    assert R.phase(R.T_1500) == "CLOSED"
    assert R.clock_str(R.T_1130 + 60) == "13:01:00"
    assert R.minute_index(R.T_0930 + 1) == 1
    assert R.minute_index(R.T_1500) == 240


def _o(oid, owner, side, price, qty, t=0.0):
    return Order(oid, owner, "R", side, price, qty, t)


def test_price_time_priority_and_partial_fill():
    b = LimitOrderBook()
    b.rest(_o(1, "a", SELL, 1001, 300))
    b.rest(_o(2, "b", SELL, 1000, 200))
    b.rest(_o(3, "c", SELL, 1000, 100))
    inc = _o(4, "d", BUY, 1001, 450)
    fills = b.match(inc, 1001, 1.0)
    assert [(f.price, f.qty, f.sell.owner) for f in fills] == [(1000, 200, "b"), (1000, 100, "c"), (1001, 150, "a")]
    assert inc.rem == 0
    assert b.best_ask() == 1001 and b.qty_at(SELL, 1001) == 150


def test_queue_ahead_and_cancel():
    b = LimitOrderBook()
    for i in range(1, 4):
        b.rest(_o(i, f"x{i}", BUY, 999, 100 * i))
    assert b.queue_ahead(3) == 300
    b.cancel(2)
    assert b.queue_ahead(3) == 100
    assert b.qty_at(BUY, 999) == 400


def test_self_trade_prevention_cancels_resting():
    b = LimitOrderBook()
    b.rest(_o(1, "me", SELL, 1000, 100))
    b.rest(_o(2, "other", SELL, 1000, 100))
    stp = []
    fills = b.match(_o(3, "me", BUY, 1000, 100), 1000, 0.0, stp_cancels=stp)
    assert [r.oid for r in stp] == [1]
    assert len(fills) == 1 and fills[0].sell.owner == "other"


def test_call_auction_maximises_volume_like_bruteforce():
    rng = random.Random(3)
    for _ in range(200):
        b = LimitOrderBook()
        oid = 0
        for _ in range(rng.randrange(2, 30)):
            oid += 1
            b.rest(_o(oid, f"o{oid}", rng.choice([BUY, SELL]), rng.randrange(990, 1011), rng.randrange(1, 9) * 100))
        p, v, _ = b.auction_equilibrium(1000, 900, 1100)
        best = None
        for q in range(990, 1011):
            d = sum(x for bp, x in b.totals[BUY].items() if bp >= q)
            s = sum(x for ap, x in b.totals[SELL].items() if ap <= q)
            if not b.px[BUY] or not b.px[SELL] or not (b.px[SELL][0] <= q <= b.px[BUY][-1]):
                continue
            if q not in b.totals[BUY] and q not in b.totals[SELL]:
                continue
            key = (min(d, s), -abs(d - s), -abs(q - 1000))
            best = max(best, (key, q)) if best else (key, q)
        if best is None:
            assert p is None
        else:
            # same (volume, -imbalance, -distance-to-ref) key; exact ties may pick either price
            d = sum(x for bp, x in b.totals[BUY].items() if bp >= p)
            s = sum(x for ap, x in b.totals[SELL].items() if ap <= p)
            assert (min(d, s), -abs(d - s), -abs(p - 1000)) == best[0] and v == best[0][0]
        if p is not None:
            fills = b.auction_uncross(p, 0.0)
            assert sum(f.qty for f in fills) == v
            assert all(f.price == p for f in fills)
