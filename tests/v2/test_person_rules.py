"""Step 2: one person, six role accounts — independent accounts, merged (关联账户)
surveillance, 5% 举牌, 短线交易, 老鼠仓, ST cap merged, 龙虎榜."""
from simcore import evidence as ev
from simcore import rules as R
from simcore.book import BUY, SELL
from simcore.engine import SimEngine


def _eng(symbols=("sz000001",), whole_market=False):
    return SimEngine(seed=11, load_state=False, state_file=None, symbols=list(symbols),
                     whole_market=whole_market)


def test_switching_role_keeps_each_account():
    eng = _eng()
    eng.run_until(R.T_0930 + 30)
    mf = eng.user
    assert mf.aid == "U.MF"
    m = eng.markets["sz000001"]
    ask = m.book.best_ask()
    r = eng.place_order("sz000001", "BUY", "LIMIT", ask / 100.0, 1000)
    assert r["ok"]
    eng.run_until(eng.t + 5)
    held_mf = eng.user.h("sz000001").total
    r = eng.select_role("public_fund", tier=0)
    assert r["ok"] and r["reopened"] and eng.user.aid == "U.PF"
    assert eng.user.cash == 50_000_000.0
    # back to the personal account: position and fills are still there
    r = eng.select_role("main_force")
    assert r["ok"] and not r["reopened"]
    assert eng.user is mf and eng.user.h("sz000001").total == held_mf
    assert set(eng.profiles) == {"main_force", "public_fund"}


def test_st_daily_cap_is_merged_across_role_accounts():
    eng = _eng()
    m = eng.markets["sz000001"]
    m.spec.board = "ST"
    reg = eng.regulator
    reg._m("U.MF", m.sym).st_buy_today = 400_000
    # another role account of the same person shares the 50万股 cap
    msg = reg.pre_trade(m, "U.PF", "U", BUY, 200_000)
    assert msg and "50万股" in msg and "合并" in msg
    assert reg.pre_trade(m, "U.PF", "U", BUY, 100_000) is None


def test_five_percent_stake_triggers_trading_ban_and_announcement():
    eng = _eng()
    eng.run_until(R.T_0930 + 30)
    m = eng.markets["sz000001"]
    eng.total_shares = lambda sym: 1_000_000          # small company: 5% = 50,000 shares
    prof = eng.prof
    h = prof.account.h(m.sym)
    h.new += 52_000
    eng.regulator.on_user_fill(prof, m, BUY, 52_000, m.last_or_prev())
    st = eng.regulator.stake_info(m.sym)
    assert st["ratio_pct"] >= 5.0 and st["ban_active"]
    msg = eng.regulator.pre_trade(m, "U.PF", "U", BUY, 100)        # every account of the person
    assert msg and "第六十三条" in msg
    assert any(a["kind"].endswith("权益变动报告书") for a in eng.regulator.announcements)
    # overshoot beyond 5% is 超比例买入
    assert any(c["kind"].startswith("超比例买入") for c in eng.regulator.cases)
    eng.day_index += ev.STAKE_FIRST_BAN_DAYS
    assert eng.regulator.pre_trade(m, "U.MF", "U", BUY, 100) is None


def test_one_percent_steps_above_five_percent_need_notice_without_ban():
    eng = _eng()
    m = eng.markets["sz000001"]
    eng.total_shares = lambda sym: 1_000_000
    prof = eng.prof
    prof.account.h(m.sym).old = 55_000
    eng.regulator.stakes[m.sym] = {"ratio": 0.055, "ban_until": -1, "touched": 5, "events": []}
    prof.account.h(m.sym).old += 6_000
    eng.regulator.on_user_fill(prof, m, BUY, 6_000, m.last_or_prev())
    st = eng.regulator.stakes[m.sym]
    assert st["events"][-1]["touched"] == 6 and st["ban_until"] == -1


def test_short_swing_gain_goes_to_the_company():
    eng = _eng()
    m = eng.markets["sz000001"]
    eng.total_shares = lambda sym: 1_000_000
    prof = eng.prof
    acct = prof.account
    acct.h(m.sym).old = 60_000                       # already a 5%+ holder
    eng.regulator.stakes[m.sym] = {"ratio": 0.06, "ban_until": -1, "touched": 5, "events": []}
    acct.h(m.sym).old += 1_000
    eng.regulator.on_user_fill(prof, m, BUY, 1_000, 1000)          # buy @10.00
    eng.date = "2027-01-20"
    cash0 = acct.cash
    acct.h(m.sym).old -= 1_000
    eng.regulator.on_user_fill(prof, m, SELL, 1_000, 1200)         # sell @12.00 within 6 months
    assert abs((cash0 - acct.cash) - 2_000.0) < 1.0                 # (12-10)*1000 returned to the company
    assert any(c["kind"] == "短线交易" for c in eng.regulator.cases)


def test_personal_account_front_running_product_is_flagged():
    eng = _eng()
    eng.run_until(R.T_0930 + 60)
    m = eng.markets["sz000001"]
    eng.select_role("public_fund", tier=1)
    pf = eng.profiles["public_fund"]
    mf = eng.profiles["main_force"]
    reg = eng.regulator
    mf.account.h(m.sym).new += 20_000
    reg.on_user_fill(mf, m, BUY, 20_000, 1000)                      # personal buys first
    eng.t += 120
    pf.account.h(m.sym).new += 400_000
    reg.on_user_fill(pf, m, BUY, 400_000, 1010)                     # then the fund buys 400万+
    assert any(c["kind"] == "趋同交易（老鼠仓嫌疑）" for c in reg.cases)
    eng.day_index += 1
    cash0 = mf.account.cash
    reg.on_user_fill(mf, m, SELL, 20_000, 1060)                     # personal exits at a profit
    case = next(c for c in reg.cases if c["kind"] == "利用未公开信息交易（老鼠仓）")
    assert "没收" in case["measure"] and mf.account.cash < cash0


def test_cross_account_trades_count_as_wash_trading():
    from simcore.book import Fill, Order
    eng = _eng()
    eng.run_until(R.T_0930 + 60)
    m = eng.markets["sz000001"]
    eng.select_role("public_fund", tier=1)
    reg = eng.regulator
    px = m.last_or_prev()
    qty = max(80_000, int(m.volume * 0.2) // 100 * 100)
    f = Fill(px, qty, Order(1, "U.PF", "U", BUY, px, qty, m.t), Order(2, "U.MF", "U", SELL, px, qty, m.t), BUY, m.t)
    m.volume += qty
    reg.on_fill(m, f)
    assert reg._m("U", m.sym).cross_qty == qty
    case = next(c for c in reg.cases if c["kind"] == "关联账户之间交易（对倒）")
    assert case["owner"] == "U" and "第三十三条" in case["basis"]
    # the regular matching engine lets two different role accounts trade with each other (no STP)
    from simcore.book import LimitOrderBook
    b = LimitOrderBook()
    b.rest(Order(5, "U.MF", "U", SELL, 1000, 500, 1.0))
    fills = b.match(Order(6, "U.PF", "U", BUY, 1000, 500, 2.0), 1000, 2.0, stp_cancels=[])
    assert len(fills) == 1 and fills[0].qty == 500


def test_lhb_is_built_for_the_whole_market():
    eng = _eng(symbols=("sz000001", "sh600519"), whole_market=True)
    if eng.l0 is None:
        return
    eng.run_until(R.T_1457)
    bench = {i["symbol"]: i["last"] / i["prev_close"] - 1.0 for i in eng.index_state}
    entries = eng.regulator._build_lhb(bench)
    assert isinstance(entries, list)
    for e in entries:
        assert e["reasons"] and len(e["buy_seats"]) <= 5 and len(e["sell_seats"]) <= 5
        rule = ev.LHB_RULES[e["board"]]
        assert any(abs(e["dev_pct"]) >= rule[0] * 100 - 1e-6 or e["amp_pct"] >= rule[2] * 100 - 1e-6 or
                   e["turnover_pct"] >= rule[3] * 100 - 1e-6 or "异常波动" in r for r in e["reasons"])
