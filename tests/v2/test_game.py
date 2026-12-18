"""Game layer: reviews with consequences, quarterly targets, achievements, random events, and the
control contest after 举牌 (thresholds from 公司法 / 证券法 / 收购管理办法 / 治理准则); plus the retail
pacing that makes the tape match the real 3-second feed."""
import datetime as dt
import statistics

import pytest

from simcore import api, control
from simcore import evidence as ev
from simcore import rules as R
from simcore.control import ControlBook

SYM = "sz000721"


def _fund(engine_factory):
    e = engine_factory((SYM,))
    e.select_role("public_fund", tier=0)
    e.jump_to_open(5)
    return e


def _force(c, monkeypatch, **x):
    base = {"ret": 0.0, "bench": 0.0, "alpha": 0.0, "abs_alpha": 0.0, "max_dd": 0.0, "breaches": 0.0,
            "reg": 0.0, "nav": 1.0, "stock_pct": 85.0, "net_flow": 0.0, "coverage": 0.0, "mood": 70.0}
    base.update(x)
    monkeypatch.setattr(c, "_metrics", lambda p: dict(base))


def _stake(e, sym, pct):
    e.prof.account.h(sym).old = int(e.total_shares(sym) * pct)


# ---------------------------------------------------------------- career: reviews and consequences
def test_committee_tightens_authorisation_and_orders_respect_it(engine_factory, monkeypatch):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    _force(c, monkeypatch, alpha=-6.0, max_dd=12.0)
    c._review("month")
    assert c.reviews[-1]["grade"] in ("警告", "不合格") and c.auth["single_pct"] < 10.0
    m = e.markets[SYM]
    px = m.book.best_ask() / 100
    qty = int(c._equity() * (c.auth["single_pct"] + 1.0) / 100 / px) // 100 * 100
    r = e.place_order(SYM, "BUY", "LIMIT", px, qty)
    assert not r["ok"] and "投委会授权" in r["err"]


def test_two_good_quarters_promote_and_unlock_tools(engine_factory, monkeypatch):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    _force(c, monkeypatch, alpha=5.0, ret=6.0)
    assert not e.prof.role.has_tool("index_futures")
    cash0 = e.prof.account.cash
    c._review("quarter")
    c._review("quarter")
    assert e.prof.role.tier_index == 1 and e.prof.role.has_tool("index_futures")
    assert e.prof.account.cash > cash0                    # new money raised; the bonus is the manager's own
    assert "promoted" in c.achievements and c.bonus_total > 0


def test_failing_quarter_dismisses_and_rehire_keeps_the_record(engine_factory, monkeypatch):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    c.unlock("first_fill")
    _force(c, monkeypatch, alpha=-10.0, max_dd=20.0, breaches=2.0, reg=1.0)
    c._review("quarter")
    assert c.status == "dismissed"
    m = e.markets[SYM]
    r = e.place_order(SYM, "BUY", "LIMIT", m.book.best_ask() / 100, 100)
    assert not r["ok"] and "解聘" in r["err"]
    snap = api.call(e, "career", {"action": "rehire"})
    assert snap["status"] == "active" and snap["generation"] == 2 and snap["tier"] == 0
    assert any(a["key"] == "first_fill" and a["unlocked"] for a in snap["achievements"])


def test_quarter_targets_settle_at_the_board(engine_factory, monkeypatch):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    _force(c, monkeypatch, alpha=3.0, ret=3.0, max_dd=1.0, stock_pct=85.0)
    c._review("quarter")
    rec = c.reviews[-1]
    assert rec["targets"] and all(t["done"] for t in rec["targets"]) and "q_targets" in c.achievements


def test_unanswered_inquiry_letter_becomes_a_measure(engine_factory):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    c._ev_letter()
    replied = c.events[-1]
    assert c.respond(replied["id"], "reply")["ok"] and replied["status"] == "done"
    assert "reply_letter" in c.achievements
    c._ev_letter()
    ignored = c.events[-1]
    assert ignored["status"] == "open" and ignored["fiction"]
    lvl0 = e.regulator.level_of(e.prof.owner)
    ignored["due_day"] = e.day_index
    c._resolve_events()
    assert ignored["status"] == "done" and e.regulator.level_of(e.prof.owner) > lvl0


def test_redemption_event_is_paid_out_of_cash(engine_factory):
    e = _fund(engine_factory)
    c = e.prof.get_career()
    c._ev_redeem()
    evt = c.events[-1]
    amt = evt["data"]["amount"]
    cash0, shares0 = e.prof.account.cash, e.prof.funding.total_shares
    evt["due_day"] = e.day_index
    c._resolve_events()
    assert e.prof.account.cash == pytest.approx(cash0 - amt, rel=1e-9)
    assert e.prof.funding.total_shares < shares0 and evt["status"] == "done"


def test_t1_refusal_names_the_rule_and_unlocks_the_lesson(engine_factory):
    e = engine_factory((SYM,))
    e.jump_to_open(5)
    m = e.markets[SYM]
    assert e.place_order(SYM, "BUY", "LIMIT", m.book.best_ask() / 100, 1000)["ok"]
    r = e.place_order(SYM, "SELL", "LIMIT", m.book.best_bid() / 100, 1000)
    assert not r["ok"] and ("T+1" in r["err"] or "次日" in r["err"])
    c = e.prof.get_career()
    assert "t1_lesson" in c.achievements and "first_fill" in c.achievements


# ---------------------------------------------------------------- control of a listed company
def test_shareholder_rights_follow_the_legal_thresholds(engine_factory):
    e = engine_factory((SYM,))
    e.jump_to_open(5)
    book = e.get_control()
    c = book.company(SYM)
    mt = c["meetings"][0]
    _stake(e, SYM, 0.005)
    with pytest.raises(ValueError, match="不足 1%"):
        api.call(e, "control", {"action": "propose", "symbol": SYM, "meeting": mt["id"], "seats": 2})
    _stake(e, SYM, 0.02)
    api.call(e, "control", {"action": "propose", "symbol": SYM, "meeting": mt["id"], "seats": 2})
    assert any(a["by"] == "你" for a in mt["agenda"])
    late = dict(mt, id="Mlate", date=control._add_days(e.date, 5), agenda=[])
    c["meetings"].append(late)
    with pytest.raises(ValueError, match="不足 10 日"):
        api.call(e, "control", {"action": "propose", "symbol": SYM, "meeting": "Mlate", "seats": 1})
    with pytest.raises(ValueError, match="不足 10%"):
        api.call(e, "control", {"action": "request_egm", "symbol": SYM, "seats": 3})
    _stake(e, SYM, 0.12)
    api.call(e, "control", {"action": "request_egm", "symbol": SYM, "seats": 3})
    with pytest.raises(ValueError, match="一百一十四"):
        api.call(e, "control", {"action": "self_convene", "symbol": SYM, "seats": 3})


def test_refused_request_self_convened_meeting_and_control(engine_factory, monkeypatch):
    e = engine_factory((SYM,))
    e.jump_to_open(5)
    book = e.get_control()
    monkeypatch.setattr(book.rng, "random", lambda: 0.99)   # board and supervisors refuse; no allies
    book.company(SYM)
    _stake(e, SYM, 0.45)
    api.call(e, "control", {"action": "request_egm", "symbol": SYM, "seats": 5})
    c = book.companies[SYM]
    for _ in range(2):                                     # board, then supervisors: 10 days each
        c["requests"][-1]["reply_by"] = e.date
        book._requests(c)
    assert c["requests"][-1]["status"] == "董事会、监事会均未召集"
    c["hold10_since"] = control._add_days(e.date, -89)
    with pytest.raises(ValueError, match="90"):
        api.call(e, "control", {"action": "self_convene", "symbol": SYM, "seats": 5})
    c["hold10_since"] = control._add_days(e.date, -91)
    api.call(e, "control", {"action": "self_convene", "symbol": SYM, "seats": 5})
    mt = [x for x in c["meetings"] if x["kind"] == "临时股东会"][-1]
    assert (dt.date.fromisoformat(mt["date"]) - dt.date.fromisoformat(e.date)).days >= 15
    mt["date"] = e.date
    book._hold(c, mt)
    assert mt["result"]["items"][0]["passed"] and c["board"]["non"]["user"] == 5
    assert c["control"] == "user" and c["lock_until"] > e.date
    assert "control" in e.prof.get_career().achievements
    m = e.markets[SYM]
    r = e.place_order(SYM, "SELL", "LIMIT", m.book.best_bid() / 100, 100)
    assert not r["ok"] and "七十五" in r["err"]


def test_thirty_percent_needs_an_offer_and_frozen_shares_do_not_vote(engine_factory):
    e = engine_factory((SYM,))
    e.jump_to_open(5)
    book = e.get_control()
    _stake(e, SYM, 0.2999)
    m = e.markets[SYM]
    r = e.place_order(SYM, "BUY", "LIMIT", m.book.best_ask() / 100, 100_000)
    assert not r["ok"] and "要约" in r["err"]
    e.regulator.stakes[SYM] = {"ratio": 0.3, "ban_until": -1, "touched": 5,
                               "events": [{"date": e.date, "side": "增持", "excess_shares": 1_000_000}]}
    assert book.frozen(SYM) == 1_000_000 and book.votes_user(SYM) == book.holding(SYM) - 1_000_000
    e.regulator.stakes[SYM]["events"][0]["date"] = control._add_months(e.date, -37)
    assert book.frozen(SYM) == 0                           # 36 months later the votes come back
    assert ControlBook._cumulative_seats(0.30, 6) == 2 and ControlBook._cumulative_seats(0.51, 6) == 3


def test_tender_offer_price_floor_size_and_settlement(engine_factory):
    e = engine_factory((SYM,), cash=5e9)
    e.jump_to_open(5)
    book = e.get_control()
    book.company(SYM)
    book.buys[SYM] = [[e.date, 9.0]]
    with pytest.raises(ValueError, match="三十五"):
        api.call(e, "control", {"action": "tender", "symbol": SYM, "pct": 0.05, "price": 8.0})
    with pytest.raises(ValueError, match="二十五"):
        api.call(e, "control", {"action": "tender", "symbol": SYM, "pct": 0.03, "price": 9.5})
    api.call(e, "control", {"action": "tender", "symbol": SYM, "pct": 0.05, "price": 9.5})
    c = book.companies[SYM]
    o = c["offers"][-1]
    assert o["end"] >= control._add_days(e.date, 30)
    before = book.holding(SYM)
    o["end"] = e.date
    book._settle_offer(c, o)
    assert o["accepted"] > 0 and book.holding(SYM) - before == o["accepted"] and c["lock_until"]


def test_career_and_control_survive_a_checkpoint(tmp_path):
    from simcore.engine import SimEngine
    path = tmp_path / "s.json"
    e = SimEngine(seed=3, symbols=[SYM], state_file=path, load_state=False)
    e.jump_to_open(5)
    c = e.prof.get_career()
    c.unlock("first_fill")
    c._ev_letter()
    e.get_control().company(SYM)
    e.save()
    r = SimEngine(state_file=path)
    c2 = r.prof.get_career()
    assert "first_fill" in c2.achievements and c2.events[-1]["kind"] == "letter"
    assert SYM in r.get_control().companies
    assert c2.prof is r.prof and r.get_control().eng is r


# ---------------------------------------------------------------- tape realism
def test_pacing_targets_follow_the_real_tape():
    assert ev.retail_split("sz002024", 2.3e7, True) == 0.5          # ST: rarely trades
    assert ev.retail_split("sh600797", 3.6e8, False) > 1.5          # real 14.6 prints a minute
    assert ev.target_prints_per_min("sz999998", 1e8, True) < ev.target_prints_per_min("sz999999", 1e8, False)


def test_prints_are_three_second_snapshots(engine_factory):
    e = engine_factory(("sh600797",))
    e.jump_to_open(0)
    e.run_until(R.T_0930 + 600)
    m = e.markets["sh600797"]
    slots = [p[0] for p in m.prints if p[0] >= 0]
    assert len(slots) == len(set(slots))
    assert 5.0 < len(slots) / 10.0 <= 20.0                          # real: 14.6 a minute


def test_browser_accounts_rest_orders_of_real_account_size(engine_factory, monkeypatch):
    import simcore.browser as browser
    from simcore.engine import SimEngine
    from simcore.retail import RetailPopulation

    def biggest_retail_order(e, sym):
        m = e.markets[sym]
        r = next(a for a in m.agents if isinstance(a, RetailPopulation))
        return max((o.rem for o in r.live.values()), default=0), r

    local = engine_factory(("sz000001",))
    local.jump_to_open(0)
    local.run_until(R.T_0930 + 300)
    big_local, _ = biggest_retail_order(local, "sz000001")

    orig = SimEngine._build_agents

    def as_browser(self, m):
        monkeypatch.setattr(browser, "in_browser", lambda: True)
        try:
            return orig(self, m)
        finally:
            monkeypatch.setattr(browser, "in_browser", lambda: False)
    monkeypatch.setattr(SimEngine, "_build_agents", as_browser)
    web = engine_factory(("sz000001",))
    web.jump_to_open(0)
    web.run_until(R.T_0930 + 300)
    big_web, pop = biggest_retail_order(web, "sz000001")
    assert pop.scale > 5
    assert big_web <= 3 * max(big_local, 100)


def test_print_rate_for_a_stock_without_a_tape_sample(engine_factory):
    e = engine_factory(("sh600519",))
    sym = next(s for s in ("sz002415", "sh601318", "sz000063") if s not in ev.PRINTS_PER_MIN)
    m = e.ensure_l1(sym)
    st = m.spec.board == "ST"
    assert m.print_rate == pytest.approx(ev.target_prints_per_min(
        sym, m.spec.adv_shares * m.prev_close / 100.0 * m.fx_rate, st))
