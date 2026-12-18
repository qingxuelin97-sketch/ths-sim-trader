"""Step 2 features: 实盘模式 (real quotes, T+1, no double fills), AI 主力 hidden unless the
sandbox is on, rule cards with sources (A shares and US), the shared /api/x dispatcher and
F10 for any stock of the whole market."""
import pytest

from simcore import api as API
from simcore import rules as R
from simcore.book import BUY
from simcore.engine import SimEngine
from simcore.live import LiveDesk, parse_qt


def _eng(symbols=("sz000001",)):
    return SimEngine(seed=7, load_state=False, state_file=None, symbols=list(symbols), whole_market=False)


def _qt(sym, name, last, pc, bids, asks, t, up, dn):
    """One 腾讯行情 line (fields as qt.gtimg.cn returns them; volumes in lots)."""
    p = ["0"] * 50
    p[0], p[1], p[2], p[3], p[4], p[5] = "51", name, sym[2:], f"{last:.2f}", f"{pc:.2f}", f"{pc:.2f}"
    for i, (px, lots) in enumerate(bids):
        p[9 + 2 * i], p[10 + 2 * i] = f"{px:.2f}", str(lots)
    for i, (px, lots) in enumerate(asks):
        p[19 + 2 * i], p[20 + 2 * i] = f"{px:.2f}", str(lots)
    p[30], p[32], p[33], p[34], p[37] = t, "0.50", f"{last:.2f}", f"{last:.2f}", "1000"
    p[47], p[48] = f"{up:.2f}", f"{dn:.2f}"
    return f'v_{sym}="{"~".join(p)}";'


def test_parse_tencent_quote_line():
    q = parse_qt(_qt("sz000001", "平安银行", 10.0, 9.95, [(9.99, 30)], [(10.00, 50), (10.01, 100)],
                     "20261218100000", 10.95, 8.96))["sz000001"]
    assert q["name"] == "平安银行" and q["prev_close"] == 9.95
    assert q["asks"] == [(10.00, 5000), (10.01, 10000)] and q["bids"] == [(9.99, 3000)]
    assert (q["up"], q["dn"]) == (10.95, 8.96)


def test_live_fills_against_real_book_without_double_counting_and_keeps_t1():
    desk = LiveDesk(_eng())
    day1 = _qt("sz000001", "平安银行", 10.0, 9.95, [(9.99, 30)], [(10.00, 50), (10.01, 100)],
               "20261218100000", 10.95, 8.96)
    desk.ingest(day1)
    r = desk.place("sz000001", "BUY", 10.01, 8000)
    assert r["ok"] and r["order"]["status"] == "已成"
    assert r["order"]["filled"] == 8000 and abs(r["order"]["avg_price"] - (5000 * 10.00 + 3000 * 10.01) / 8000) < 1e-3
    # same quote snapshot: the 5,000 at 10.00 and 3,000 at 10.01 are already used up by us
    r2 = desk.place("sz000001", "BUY", 10.01, 10000)
    assert r2["ok"] and r2["order"]["filled"] == 7000 and r2["order"]["status"] == "部成"
    frozen = desk.account.frozen_cash
    assert frozen > 0
    # T+1: shares bought today cannot be sold today
    r3 = desk.place("sz000001", "SELL", 9.99, 1000)
    assert not r3["ok"] and "次日方可卖出" in r3["err"]
    # next real trading day: the unfilled rest is cancelled at the close and its cash released;
    # yesterday's shares become sellable and sell into the real bid
    day2 = _qt("sz000001", "平安银行", 10.1, 10.0, [(10.10, 200)], [(10.11, 80)], "20261221094000", 11.0, 9.0)
    desk.ingest(day2)
    assert desk.orders[r2["order"]["oid"]]["status"] == "部撤(收盘)"
    assert desk.account.frozen_cash == 0.0
    assert desk.account.h("sz000001").sellable == 15000
    r4 = desk.place("sz000001", "SELL", 10.10, 15000)
    assert r4["ok"] and r4["order"]["status"] == "已成" and desk.account.h("sz000001").total == 0


def test_live_rejects_bad_prices_and_waits_outside_session():
    desk = LiveDesk(_eng())
    desk.ingest(_qt("sz000001", "平安银行", 10.0, 9.95, [(9.99, 30)], [(10.00, 50)], "20261218100000", 10.95, 8.96))
    assert "涨跌停" in desk.place("sz000001", "BUY", 11.50, 100)["err"]
    assert "0.01" in desk.place("sz000001", "BUY", 10.005, 100)["err"]
    assert not desk.place("sz000001", "BUY", 10.00, 150)["ok"]          # 主板买入须为 100 股整数倍
    # after the close an order is accepted but rests until a later in-session quote crosses it
    desk.ingest(_qt("sz000001", "平安银行", 10.0, 9.95, [(9.99, 30)], [(10.00, 50)], "20261218160000", 10.95, 8.96))
    r = desk.place("sz000001", "BUY", 10.00, 100)
    assert r["ok"] and r["order"]["status"] == "已报" and r["order"]["filled"] == 0
    assert desk.cancel(r["order"]["oid"])["ok"] and desk.account.frozen_cash == 0.0


def test_main_force_is_hidden_unless_the_sandbox_is_on():
    eng = _eng()
    v = API.call(eng, "mainforce", {})
    assert v["sandbox"] is False and "campaigns" not in v and "log" not in v
    with pytest.raises(ValueError):
        API.call(eng, "sandbox", {"action": "force_stage", "symbol": "sz000001", "stage": "TREND_MARKUP"})
    API.call(eng, "sandbox", {"action": "enable"})
    v = API.call(eng, "sandbox", {"action": "force_stage", "symbol": "sz000001", "stage": "TREND_MARKUP"})
    assert v["sandbox"] and v["campaigns"][0]["stage"] == "TREND_MARKUP"
    assert any(a.cls == "M" for a in eng.markets["sz000001"].agents)
    API.call(eng, "sandbox", {"action": "disable"})
    assert "campaigns" not in API.call(eng, "mainforce", {})


def test_main_force_cannot_see_the_user_and_stays_below_the_stake_line():
    eng = _eng()
    API.call(eng, "sandbox", {"action": "enable"})
    API.call(eng, "sandbox", {"action": "force_stage", "symbol": "sz000001", "stage": "BOX_ACCUMULATION"})
    eng.run_until(R.T_0930 + 3600)
    c = eng.mainforce.campaigns["sz000001"]
    total = eng.total_shares("sz000001")
    assert c["shares"] <= total * 0.05            # never crosses the 5% 举牌 line
    # the agent is an ordinary account: limited cash, T+1 on today's buys
    agent = next(a for a in eng.markets["sz000001"].agents if a.cls == "M")
    h = agent.acct.h("sz000001")
    assert h.sellable <= h.old and agent.acct.cash >= -1e-6


def test_rule_card_items_carry_a_source_and_usage():
    eng = _eng(("sz000001", "sh688981"))
    card = API.call(eng, "rulecard", {"symbol": "sz000001"})
    assert card["ok"] and card["groups"][0]["title"].startswith("当前股票")
    items = [x for g in card["groups"] for x in g["items"]]
    assert items and all(x["source"] and x["kind"] in card["legend"] for x in items)
    titles = " ".join(x["title"] for x in items)
    assert "举牌" in titles and "短线交易" not in titles          # 短线交易 applies to 5% holders only
    assert "风险警示股当日买入上限" not in titles                    # ST cap only shows on ST stocks
    m = eng.markets["sz000001"]
    m.spec.board = "ST"
    st = API.call(eng, "rulecard", {"symbol": "sz000001"})
    cap = next(x for x in st["groups"][0]["items"] if x["key"] == "st_cap")
    assert cap["limit"] == "500,000 股" and cap["usage"] == 0.0
    m.spec.board = "MAIN"
    # once the person holds 5%, the 短线交易 rule appears with the 举牌 ban
    eng.total_shares = lambda sym: 1_000_000
    eng.prof.account.h(m.sym).new += 52_000
    eng.regulator.on_user_fill(eng.prof, m, BUY, 52_000, m.last_or_prev())
    big = API.call(eng, "rulecard", {"symbol": "sz000001"})
    keys = {x["key"]: x for x in big["groups"][0]["items"]}
    assert "short_swing" in keys and keys["stake"]["status"] == "breach"
    # a market maker's card shows its STAR obligation only for an eligible stock
    API.call(eng, "role_switch", {"role_id": "market_maker", "tier": 0})
    star = API.call(eng, "rulecard", {"symbol": "sh688981"})
    assert any("做市" in x["title"] for g in star["groups"] for x in g["items"])


def test_rule_card_for_a_us_stock_uses_luld_and_mwcb():
    eng = _eng(("sz000001", "usNVDA"))
    card = API.call(eng, "rulecard", {"symbol": "usNVDA"})
    stock = " ".join(x["title"] + x["rule"] for x in card["groups"][0]["items"])
    assert "LULD" in stock and ("熔断" in stock or "MWCB" in stock)
    assert "涨跌停" not in " ".join(x["title"] for x in card["groups"][0]["items"])


def test_api_dispatcher_methods_and_errors():
    eng = _eng()
    prof = API.call(eng, "profiles", {})
    assert prof["active"] == eng.active_role and len(prof["catalog"]) == 6
    assert isinstance(API.call(eng, "lhb", {}), dict)
    assert "stakes" in API.call(eng, "disclosures", {})
    assert API.call(eng, "orders_all", {}) == []
    with pytest.raises(ValueError):
        API.call(eng, "no_such_method", {})
    with pytest.raises(ValueError):
        API.call(eng, "rulecard", {"symbol": "sz999999"})


def test_f10_for_any_stock_of_the_whole_market():
    from simcore import universe as U
    for sym in ("sz002415", "sh688981", "bj920799"):
        f = U.load_f10(sym)
        assert f.get("holders_count", 0) > 0
        assert len(f.get("top_float_holders") or []) >= 5
        assert all(h["name"] for h in f["top_float_holders"])


def test_main_force_tactics_place_real_orders_and_clean_up():
    eng = _eng(("sz000721",))
    sym = "sz000721"
    with pytest.raises(ValueError):          # the director needs the sandbox
        API.call(eng, "sandbox", {"action": "tactic", "symbol": sym, "tactic": "SUPPORT_DISTRIBUTE"})
    API.call(eng, "sandbox", {"action": "enable"})
    API.call(eng, "sandbox", {"action": "start", "symbol": sym})
    eng.run_until(R.T_0930 + 600)
    v = API.call(eng, "sandbox", {"action": "tactic", "symbol": sym, "tactic": "SUPPORT_DISTRIBUTE"})
    assert v["campaigns"][0]["play"].startswith("托单派发")
    ag = next(a for a in eng.markets[sym].agents if a.cls == "M")
    walls = [o for o in ag.live.values() if o.tag == "wall"]
    assert walls and walls[0].side == BUY                    # a real bid wall in the book
    # switching tactics pulls the old wall; after the play ends nothing is left behind
    API.call(eng, "sandbox", {"action": "tactic", "symbol": sym, "tactic": "SHAKEOUT_STOP_HUNT"})
    assert not [o for o in ag.live.values() if o.tag == "wall" and o.side == BUY]
    eng.run_until(eng.t + 700)
    assert ag.play is None and not [o for o in ag.live.values() if o.tag in ("wall", "ice")]
    msgs = [n["msg"] for n in eng.mainforce.notes]
    assert any(x.startswith("盘口战术结束") for x in msgs) and any(x.startswith("盘口战术切换") for x in msgs)


def test_radar_spots_a_wall_and_a_pulled_wall_from_public_data_only():
    import json
    eng = _eng(("sz000721",))
    sym = "sz000721"
    assert eng.select_role("main_force", tier=1, reset=True)["ok"]       # 2000万 personal account
    eng.run_until(R.T_0930 + 900)
    m = eng.markets[sym]
    bid = m.book.best_bid()
    import statistics
    med = statistics.median(q for _, q, _ in m.book.depth(BUY, 10))
    med5 = statistics.median(q for _, q, _ in m.book.depth(BUY, 5))
    qty = int(max(med * 6, med5 * 4, 330_000 / (bid / 100.0))) // 100 * 100 + 100
    assert qty * bid / 100.0 < eng.user.free_cash, "test needs a book whose median level fits the account"
    r = eng.place_order(sym, "BUY", "LIMIT", (bid - 3) / 100.0, qty)
    assert r["ok"], r
    rd = API.call(eng, "radar", {"symbol": sym})
    assert any(w["side"] == "买" and abs(w["price"] - (bid - 3) / 100.0) < 1e-6 for w in rd["walls"])
    assert eng.cancel_order(r["order"]["oid"])["ok"]
    eng.run_until(eng.t + 3)
    rd = API.call(eng, "radar", {"symbol": sym})
    assert any(e["kind"] == "闪撤" for e in rd["events"])
    # nothing about who placed which order
    txt = json.dumps(rd, ensure_ascii=False)
    for leak in ("U.MF", "owner", "\"cls\"", "aid", "主力账户"):
        assert leak not in txt


def test_hunter_scores_the_whole_market_from_public_signals():
    eng = SimEngine(seed=5, load_state=False, state_file=None, symbols=["sz000001"], whole_market=True)
    eng.run_until(R.T_0930 + 45 * 60)
    h = API.call(eng, "hunter", {"limit": 30})
    rows = h["rows"]
    assert rows and len(rows) <= 30
    assert all(r["signals"] for r in rows)
    assert [r["score"] for r in rows] == sorted((r["score"] for r in rows), reverse=True)
    assert any(not r["full_sim"] for r in rows)              # not only the fully simulated stocks


def test_estimated_lhb_seats_are_one_consistent_set_ranked_by_amount():
    eng = _eng()
    for pct in (9.9, -9.9):
        b, s = eng.regulator._synthetic_seats("sz002001", 3e8, pct)
        assert len(b) == 5 and len(s) == 5
        assert [x["buy"] for x in b] == sorted((x["buy"] for x in b), reverse=True)
        assert [x["sell"] for x in s] == sorted((x["sell"] for x in s), reverse=True)
        for x in b:                       # a seat on both lists is the same seat with the same amounts
            for y in s:
                if x["seat"] == y["seat"] and x["seat"] != "机构专用":
                    assert (x["buy"], x["sell"], x["net"]) == (y["buy"], y["sell"], y["net"])


def test_public_fund_quick_deploy_meets_80_percent_and_ten_ten_with_few_default_stocks():
    from simcore import browser
    eng = SimEngine(seed=3, load_state=False, state_file=None, whole_market=True,
                    symbols=[s for s in browser.BROWSER_SEED])            # the web build's default set
    eng.run_until(R.T_0930 + 60)
    assert eng.select_role("public_fund", tier=0, quick_deploy=True)["ok"]
    card = API.call(eng, "rulecard", {})
    items = {x["key"]: x for g in card["groups"] for x in g["items"]}
    assert items["equity_floor"]["status"] != "breach", items["equity_floor"]
    held = [s for s, h in eng.user.holdings.items() if h.total > 0]
    assert len(held) >= 9                                     # 80% under the 10% single-stock cap


def test_role_accounts_lhb_main_force_and_live_survive_a_restart(tmp_path):
    f = tmp_path / "state.json"
    eng = SimEngine(seed=9, load_state=False, state_file=f, symbols=["sz000001", "sz000721"], whole_market=False)
    eng.run_until(R.T_0930 + 120)
    m = eng.markets["sz000001"]
    assert eng.place_order("sz000001", "BUY", "LIMIT", m.book.best_ask() / 100.0, 1000)["ok"]
    eng.run_until(eng.t + 10)
    held = eng.user.h("sz000001").total
    assert eng.select_role("private_hedge", tier=0)["ok"]
    API.call(eng, "sandbox", {"action": "enable"})
    API.call(eng, "sandbox", {"action": "start", "symbol": "sz000721"})
    eng.live.ingest(_qt("sz000001", "平安银行", 10.0, 9.95, [(9.99, 30)], [(10.00, 50)], "20261218100000", 10.95, 8.96))
    assert eng.live.place("sz000001", "BUY", 10.00, 1000)["ok"]
    eng.run_until(R.DAY_END)                                 # close: 龙虎榜 is built
    n_lhb = len(eng.regulator.lhb_hist)
    eng.save()
    eng2 = SimEngine(seed=9, load_state=True, state_file=f, symbols=["sz000001", "sz000721"], whole_market=False)
    assert set(eng2.profiles) == {"main_force", "private_hedge"} and eng2.active_role == "private_hedge"
    assert eng2.profiles["main_force"].account.h("sz000001").total == held
    assert len(eng2.regulator.lhb_hist) == n_lhb
    assert "sz000721" in eng2.mainforce.campaigns and eng2.mainforce.sandbox_on
    assert eng2.live.account.h("sz000001").total == 1000
