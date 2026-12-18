"""规则卡：当前身份 × 当前股票适用的每一条约束，带出处与实时用量。

Each item:
  key, title, rule (what it says), source (where it comes from), kind (法律/部门规章/交易所规则/
  监管口径/合同约定/行业惯例/模拟假设), value (now), limit, usage (0..1+, None if not a quota),
  status ok/warn/breach/info, note.
Only rules that apply are listed: e.g. the ST 50万股 cap appears only on ST stocks, the
market-making obligations only on STAR/BSE stocks for the market-maker account.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from . import evidence as ev
from . import rules as R
from .profiles import ACCOUNT_KIND

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

LAW, REG, EXCH, GUIDE, CONTRACT, CUSTOM, ASSUME = "法律", "部门规章", "交易所规则", "监管口径", "合同约定", "行业惯例", "模拟假设"


def _item(key: str, title: str, rule: str, source: str, kind: str, value: str = "", limit: str = "",
          usage: Optional[float] = None, status: str = "info", note: str = "") -> dict[str, Any]:
    if usage is not None and status == "info":
        status = "breach" if usage > 1.0 + 1e-9 else ("warn" if usage >= 0.8 else "ok")
    return {"key": key, "title": title, "rule": rule, "source": source, "kind": kind, "value": value,
            "limit": limit, "usage": None if usage is None else round(max(0.0, usage), 4), "status": status,
            "note": note}


def _mv(eng: "SimEngine", acct, sym: str) -> float:
    h = acct.holdings.get(sym)
    m = eng.markets.get(sym)
    if h is None or h.total <= 0 or m is None:
        return 0.0
    return h.total * m.last_or_prev() / 100.0 * m.fx_rate


def _stock_mv(eng: "SimEngine", acct) -> float:
    return sum(_mv(eng, acct, s) for s in acct.holdings)


# ----------------------------------------------------------------------------- stock rules
def stock_items(eng: "SimEngine", prof: "Profile", sym: str) -> list[dict[str, Any]]:
    m = eng.markets.get(sym)
    if m is None:
        return []
    out: list[dict[str, Any]] = []
    b = m.spec.board
    acct = prof.account
    h = acct.h(sym)
    reg = eng.regulator
    if b == "US":
        lu = getattr(m, "luld", None) or {}
        out.append(_item("luld", "LULD 价格带", "参考价=前5分钟均价；Tier 1 价格>$3 时 ±5%，Tier 2 ±10%；"
                         "触及价格带15秒未恢复则暂停交易5分钟；收盘前25分钟 Tier 1 加倍（2020 起开盘不再加倍）",
                         "LULD 计划第18次修订（SEC 2019 批准）", "交易所规则",
                         value=f"参考价 {lu.get('ref', '-')}，带宽 ±{lu.get('pct', 0.05) * 100:.0f}%",
                         limit=f"[{lu.get('lo', '-')} , {lu.get('hi', '-')}]"))
        out.append(_item("mwcb", "全市场熔断", "标普500较前收跌7%、13%（美东15:25前）暂停15分钟；跌20%全天休市",
                         "SEC 批准的全市场熔断规则（NYSE/Nasdaq Rule 7.12 等）", "交易所规则",
                         value=("已触发 L%d" % eng.mwcb_level) if eng.mwcb_level else "未触发"))
        out.append(_item("us_t0", "T+0 与 1 股起买", "美股当日买入可当日卖出，最小 1 股；结算 T+1",
                         "美国证券市场惯例；SEC T+1 结算（2024-05-28 起）", "交易所规则",
                         value=f"可卖 {h.sellable} 股", note="模拟简化：卖出资金即时可用（实际 T+1 交收）"))
        out.append(_item("pdt", "日内交易（PDT）规则", "FINRA 已取消“模式日内交易者”认定及 2.5 万美元最低权益要求，"
                         "改为日内保证金标准（2026-06-04 生效，过渡期至 2027-10-20）",
                         "FINRA Rule 4210 修订（SEC 2026-04 批准，Regulatory Notice 26-10）", "监管口径",
                         value="不限制日内回转次数"))
        out.append(_item("us_session", "交易时段", "美股常规时段美东 9:30–16:00（北京时间夏令时 21:30–次日 4:00）",
                         "交易所规则", "交易所规则", note="模拟简化：与 A 股共用模拟时钟"))
        return out

    lim = R.LIMIT_PCT.get(b, 0.10)
    out.append(_item("limit", "涨跌幅限制", f"{R.BOARD_CN.get(b, b)}日涨跌幅 ±{lim * 100:.0f}%（以前收盘价为基准）",
                     "沪深北交易所交易规则；主板风险警示股 2026-07-06 起 ±10%", EXCH,
                     value=f"跌停 {m.dn / 100:.2f} / 涨停 {m.up / 100:.2f}"))
    out.append(_item("t1", "T+1 交收", "当日买入的股票下一交易日才能卖出",
                     "证券法第一百零六条（证券交易当日交收后方可…）及交易所交易规则", EXCH,
                     value=f"可卖 {h.sellable} 股，今日买入锁定 {h.new} 股"))
    lot = "200股起、可按1股递增" if b == "STAR" else ("100股起、可按1股递增" if b == "BSE" else "100股的整数倍")
    out.append(_item("lot", "申报数量", f"买入{lot}；单笔限价申报上限 {R.max_order_qty(b, m.spec.exchange, False):,} 股、"
                     f"市价 {R.max_order_qty(b, m.spec.exchange, True):,} 股", "交易所交易规则", EXCH))
    out.append(_item("cage", "价格笼子", "连续竞价限价买入不得高于基准价（卖一）的102%或+10个价位，卖出不得低于基准价（买一）的98%或−10个价位"
                     + ("；北交所为 ±5%" if b == "BSE" else ""), "交易所交易规则（2023 年主板注册制改革后）", EXCH))
    if b == "ST":
        mon = reg._m(prof.owner, sym)
        out.append(_item("st_cap", "风险警示股当日买入上限", "同一投资者当日累计买入单只风险警示股票不超过 50 万股（本人全部身份账户合并）",
                         "沪深交易所交易规则（风险警示股票）", EXCH,
                         value=f"今日已买 {mon.st_buy_today:,} 股", limit="500,000 股",
                         usage=mon.st_buy_today / ev.ST_DAILY_BUY_CAP))
    # 举牌 & 短线交易
    si = reg.stake_info(sym)
    r = si["ratio_pct"] / 100.0
    nxt = si["next_5_pct"] / 100.0
    out.append(_item("stake", "持股 5% 举牌线（一致行动合并）",
                     "本人及一致行动账户合计持股达到 5%：3 日内报告、通知公司并公告，期间不得买卖；之后每触及 5% 刻度同样停止买卖至公告后 3 日；"
                     "5% 以上每触及 1% 刻度次日公告；超比例买入部分 36 个月不得行使表决权",
                     "证券法第六十三条；上市公司收购管理办法第十三条（5% 后每触及 1% 次日通知并公告）；证券期货法律适用意见第19号（刻度标准）", LAW,
                     value=f"合计持股 {si['held']:,} 股（{si['ratio_pct']:.2f}%）",
                     limit=f"下一刻度 {si['next_5_pct']:.0f}%（还差 {si['shares_to_next_5']:,} 股）",
                     usage=(r / nxt) if nxt > 0 else None,
                     status="breach" if si["ban_active"] else "info",
                     note=("举牌禁止买卖期内" if si["ban_active"] else "")))
    if si["is_5pct_holder"]:
        out.append(_item("short_swing", "短线交易（6 个月）", "持股 5% 以上股东 6 个月内买入后卖出、或卖出后买入，所得收益归公司所有",
                         "证券法第四十四条", LAW, value=f"已被收回收益 {si['short_swing_gain']:,.0f} 元",
                         status="warn"))
        out.append(_item("jianchi", "大股东减持", "通过集中竞价买入的股份减持不需预披露（暂行办法第二条），"
                         "但仍须遵守信息披露、短线交易等规定", "上市公司股东减持股份管理暂行办法（2024）", REG))
    # stock surveillance
    rad = reg.deviation_radar(m)
    tier = rad["tier"]
    if rad.get("thr3"):
        u3 = abs(rad["c3"]) / rad["thr3"] if rad["thr3"] else None
        out.append(_item("abn3", "异常波动（3 日偏离值）", f"连续 3 个交易日收盘价涨跌幅偏离值累计达到 ±{rad['thr3']:.0f}%：公司公告，交易所公布 3 日龙虎榜",
                         "沪深交易所交易规则·异常波动", EXCH, value=f"{rad['c3']:+.2f}%", limit=f"±{rad['thr3']:.0f}%",
                         usage=u3))
        s10u, s10d, s30u, s30d = ev.severe_thresholds(b)
        out.append(_item("abn10", "严重异常波动（10 日偏离值）", f"10 个交易日偏离值累计 +{s10u:.0%}/{s10d:.0%}、30 个交易日 +{s30u:.0%}/{s30d:.0%}"
                         + ("、10 日内 3 次同向异常波动" if b in ev.SEVERE_3X_BOARDS else "") + "：公司披露核查公告，无法披露的停牌核查",
                         "北交所口径取自真实龙虎榜上榜原因" if b == "BSE" else "沪深交易所交易规则·严重异常波动", EXCH,
                         value=f"{rad['c10']:+.2f}%（10日内异常波动 {rad.get('abnormal_10d', 0)} 次）",
                         limit=f"+{s10u:.0%}", usage=max(0.0, rad["c10"]) / (s10u * 100.0)))
    if tier.get("level", 0) > 0:
        out.append(_item("stock_measure", "该股当前监管状态", "；".join(tier.get("measures") or [tier.get("cn", "")]),
                         "交易所自律监管", EXCH, value=tier.get("cn", ""), status="warn" if tier["level"] < 3 else "breach",
                         note=tier.get("reason", "")))
    ms = reg.margin_state.get(sym) or {}
    out.append(_item("margin_mon", "融资监控（25%）", "单只标的融资余额达到其流通市值 25% 时次一交易日暂停融资买入，降至 20% 以下恢复",
                     "沪深北交易所融资融券交易实施细则", EXCH,
                     value=f"{ms.get('ratio', ev.MARGIN_BASE_RATIO) * 100:.1f}%（含全市场基线估算 {ev.MARGIN_BASE_RATIO * 100:.0f}%）",
                     limit="25%", usage=ms.get("ratio", ev.MARGIN_BASE_RATIO) / ev.MARGIN_SUSPEND_RATIO,
                     status="breach" if ms.get("suspended") else "info",
                     note="基线为模拟假设：全市场融资余额约占流通市值 2–3%"))
    return out


# ----------------------------------------------------------------------------- person rules
def person_items(eng: "SimEngine", prof: "Profile") -> list[dict[str, Any]]:
    reg = eng.regulator
    out: list[dict[str, Any]] = []
    lvl = reg.level_of("U")
    restricted = [s for (o, s), d in reg.restrict.items() if o == "U" and d >= eng.day_index]
    out.append(_item("acct_measure", "异常交易监管措施（本人合并）", "虚假申报、拉抬打压、维持涨跌停、对倒等：口头警示 → 书面警示 → 重点监控账户 → 限制交易",
                     "上交所科创板股票异常交易实时监控细则 第二十三至四十条", EXCH,
                     value=("无" if lvl < 0 else ev.MEASURES[lvl]) + (f"；限制交易 {len(restricted)} 只" if restricted else ""),
                     status="ok" if lvl < 0 else ("warn" if lvl < 2 else "breach")))
    day_n, sec_n = reg.hft_stats("U")
    out.append(_item("hft_day", "高频交易认定（日）", "单账户单日申报+撤单达到 20,000 笔认定为高频交易，适用差异化监管与收费",
                     "沪深北交易所程序化交易管理实施细则（2025-07-07 施行）", EXCH,
                     value=f"{day_n:,} 笔", limit="20,000 笔", usage=day_n / ev.HFT_PER_DAY))
    out.append(_item("hft_sec", "高频交易认定（秒）", "单账户每秒申报+撤单达到 300 笔认定为高频交易",
                     "沪深北交易所程序化交易管理实施细则", EXCH, value=f"{sec_n} 笔/秒", limit="300 笔/秒",
                     usage=sec_n / ev.HFT_PER_SEC))
    n = len(eng.profiles)
    out.append(_item("linked", "关联账户合并监控", f"本人名下 {n} 个身份账户视为同一投资者：异常交易、ST 买入上限、举牌持股合并计算；"
                     "账户之间互为对手方按对倒处理；个人账户先于本人管理的产品同向交易按老鼠仓线索核查",
                     "证券法第五十四条；异常交易监控细则第三十三条；上市公司收购管理办法第八十三条（一致行动人）", LAW,
                     value="、".join(p.role.role_meta()["short"] for p in eng.profiles.values())))
    return out


# ----------------------------------------------------------------------------- role rules
def role_items(eng: "SimEngine", prof: "Profile", sym: Optional[str]) -> list[dict[str, Any]]:
    rid = prof.role_id
    acct = prof.account
    d = prof.derivatives
    eq = max(1.0, d.total_net_equity())
    out: list[dict[str, Any]] = []
    if rid == "public_fund":
        style = prof.role.public_fund_style
        stock = _stock_mv(eng, acct)
        floor = 0.80 if style == "equity" else 0.60
        out.append(_item("equity_floor", "股票仓位下限",
                         "80% 以上基金资产投资于股票的为股票基金" if style == "equity" else "偏股混合型：基金合同约定股票仓位 60%–95%",
                         "公开募集证券投资基金运作管理办法 第三十条" if style == "equity" else "基金合同（行业惯例）",
                         REG if style == "equity" else CONTRACT,
                         value=f"{stock / eq * 100:.1f}%", limit=f"≥{floor * 100:.0f}%",
                         status="ok" if stock / eq >= floor - 1e-3 else "breach"))
        top_sym, top_w = "", 0.0
        for s in acct.holdings:
            w = _mv(eng, acct, s) / eq
            if w > top_w:
                top_sym, top_w = s, w
        nm = eng.markets[top_sym].spec.name if top_sym in eng.markets else "无"
        out.append(_item("double_ten", "双十（单只基金）", "单只基金持有一家公司证券市值不得超过基金资产净值 10%",
                         "运作管理办法 第三十二条第（一）项", REG, value=f"{top_w * 100:.2f}%（{nm}）", limit="10%",
                         usage=top_w / 0.10))
        etf = eng.profiles.get("etf_manager")
        if sym and sym in eng.markets:
            tot = float(eng.total_shares(sym)) or 1.0
            fl = float(eng.markets[sym].spec.float_shares) or 1.0
            mine = acct.h(sym).total + (etf.account.h(sym).total if etf else 0)
            out.append(_item("double_ten_mgr", "双十（同一管理人全部基金）", "同一基金管理人管理的全部基金持有一家公司发行的证券不得超过该证券的 10%（本人管理的公募+ETF 合并）",
                             "运作管理办法 第三十二条第（二）项", REG, value=f"{mine / tot * 100:.3f}%", limit="10%",
                             usage=mine / tot / 0.10))
            out.append(_item("open_end_15", "开放式基金合计流通股上限", "同一管理人全部开放式基金持有一家上市公司流通股不得超过其流通股本 15%",
                             "公开募集开放式证券投资基金流动性风险管理规定 第十五条", REG,
                             value=f"{mine / fl * 100:.3f}%", limit="15%", usage=mine / fl / 0.15))
        liq = acct.free_cash
        out.append(_item("liq_floor", "现金或一年内政府债券", "开放式基金应保持不低于基金资产净值 5% 的现金或到期日在一年以内的政府债券（逆回购不计入）",
                         "运作管理办法 第二十八条", REG, value=f"{liq / eq * 100:.1f}%", limit="≥5%",
                         status="ok" if liq / eq >= 0.05 else "breach"))
        st_mv = sum(_mv(eng, acct, s) for s in acct.holdings if s in eng.markets and eng.markets[s].spec.board == "ST")
        out.append(_item("no_st", "不投资风险警示股", "多数基金合同及公司投资禁止池排除 ST/*ST 股票", "基金合同/公司内控（行业惯例）", CONTRACT,
                         value=f"{st_mv / eq * 100:.2f}%", status="ok" if st_mv <= 0 else "breach"))
        out.append(_item("qdii", "境外股票", "投资美股须为 QDII 基金并使用外汇额度；普通 A 股基金不能直接买美股",
                         "合格境内机构投资者境外证券投资管理试行办法", REG,
                         note="模拟允许公募账户交易美股，视为 QDII 份额"))
    elif rid == "etf_manager":
        em = d.etf_metrics()
        out.append(_item("etf_dev", "日均跟踪偏离度", "基金合同常见目标：日均跟踪偏离度绝对值不超过 0.2%（目标而非监管红线，超出影响持有人申赎与评价）",
                         "ETF 基金合同（行业惯例）", CONTRACT, value=f"{em.get('daily_dev_pct', 0):+.3f}%", limit="±0.20%",
                         usage=abs(em.get("daily_dev_pct", 0)) / 0.20))
        out.append(_item("etf_te", "年化跟踪误差", "基金合同常见目标：年化跟踪误差不超过 2%", "ETF 基金合同（行业惯例）", CONTRACT,
                         value=f"{em.get('ann_te_pct', 0):.2f}%", limit="2%", usage=em.get("ann_te_pct", 0) / 2.0))
        out.append(_item("pcf", "PCF 现金替代", "申购赎回清单逐只标注：禁止 / 允许 / 必须现金替代；停牌、涨停买不到的成分股可按允许或必须现金替代处理",
                         "交易所 ETF 业务实施细则；基金合同", EXCH,
                         value="开启" if d.pcf_cash_sub else "关闭"))
        out.append(_item("index_exempt", "双十豁免", "完全按指数构成比例投资的基金可不受单只 10% 限制",
                         "运作管理办法 第三十二条第二款", REG, status="ok"))
    elif rid == "quant_manager":
        out.append(_item("prog_report", "程序化交易报告", "投资者应当先向证券公司报告账户、资金规模、策略类型、交易软件等信息，方可进行程序化交易",
                         "证券市场程序化交易管理规定（试行）2024；交易所实施细则", REG,
                         value="已报告" if prof.prog_reported else "未报告（启动策略时自动报告）",
                         status="ok" if prof.prog_reported else "warn"))
        out.append(_item("hft_fee", "高频差异化收费", "被认定为高频交易的账户，交易所按申报、撤单笔数加收流量费、撤单费",
                         "程序化交易管理实施细则；收费标准以交易所公告为准", EXCH,
                         value="已认定" if eng.regulator.is_hft("U") else "未认定",
                         note="2024 征求意见阶段报道为流量费 1 元/笔、撤单费 5 元/笔，正式标准未核实，模拟不扣费"))
        out.append(_item("prog_abn", "程序化异常交易", "瞬时申报速率异常、频繁瞬时撤单、频繁拉抬打压、短时间大额成交",
                         "程序化交易管理实施细则", EXCH))
    elif rid == "private_hedge":
        f = prof.funding
        nav = f.current_nav()
        out.append(_item("nav_lines", "预警线 / 清盘线", "私募产品合同常见设置：预警线 0.85（降仓）、清盘线 0.75（强制清盘）",
                         "私募基金合同（行业惯例，常见 0.8–0.9 / 0.7–0.8）", CONTRACT, value=f"{nav:.4f}", limit="0.85 / 0.75",
                         status="ok" if nav >= 0.85 else ("warn" if nav >= 0.75 else "breach")))
        mr = d.maintenance_ratio()
        out.append(_item("maint", "维持担保比例", "低于券商约定的最低维持担保比例（常见 130%）须追加担保物，逾期强制平仓",
                         "融资融券交易实施细则（2019 起由券商与客户约定）", CONTRACT,
                         value="无负债" if mr is None else f"{mr:.1f}%", limit="≥130%",
                         status="ok" if (mr is None or mr >= 150) else ("warn" if mr >= 130 else "breach")))
        out.append(_item("fin_margin", "融资保证金比例", "融资买入证券保证金最低比例 80%（2026-11-30 起；1-19 至 11-29 为 100%）",
                         "沪深北交易所通知（2026-11-22）", EXCH, value="80%"))
        out.append(_item("sec_lending", "融券限制", "限售股不得出借；转融券业务 2024-07 起暂停；融券保证金比例（私募）不低于 120%",
                         "证监会 2024-07 融券新规；交易所通知", GUIDE,
                         note="模拟中融券按券商自有券源处理"))
        out.append(_item("futures", "股指期货", "IF/IH 合约乘数 300 元/点，IC/IM 200 元/点；T+0；涨跌停 ±10%；套保外的投机持仓受限",
                         "中国金融期货交易所合约规则", EXCH))
    elif rid == "main_force":
        f = prof.funding
        out.append(_item("peizi", "场外配资", "场外配资合同无效；出借、借用证券账户违法；清理整顿中可能被强制平仓",
                         "证券法第五十八条；九民纪要第 86 条", LAW,
                         value=f"配资本金 {f.peizi_principal:,.0f} 元", status="warn" if f.peizi_principal > 0 else "ok",
                         note="模拟保留配资与过桥工具，仅用于体验其风险"))
        own = f.main_force_own_equity()
        own_nav = own / max(1.0, f.own_equity_init) if f.own_equity_init > 0 else 1.0
        out.append(_item("peizi_lines", "配资预警 / 平仓线", "配资方合同常见：劣后净值 0.80 预警、0.65 强平",
                         "配资合同（行业惯例）", CONTRACT, value=f"{own_nav:.3f}", limit="0.80 / 0.65",
                         status="ok" if own_nav >= f.peizi_warn_ratio else ("warn" if own_nav >= f.peizi_liq_ratio else "breach")))
        out.append(_item("lhb", "龙虎榜公开", "主板偏离值 ±7%、振幅 15%、换手率 20%（创业板/科创板 ±15%、30%、30%）各前五只公开买卖前五席位",
                         "沪深交易所公开信息规则", EXCH, note="你的个人席位上榜后，次日散户可能跟风或回避"))
    elif rid == "market_maker":
        mm = prof.role.mm_desk
        out.append(_item("mm_scope", "做市范围", "做市商制度只适用于科创板、北交所做市股票；主板、创业板没有做市义务",
                         "证券公司科创板股票做市交易业务试点规定；北交所股票做市交易业务细则", REG,
                         value="、".join(mm.symbols)))
        out.append(_item("mm_limit_5", "做市持股上限", "做市商持有单只做市股票不得超过其总股本 5%（并受举牌规则约束）",
                         "证券公司科创板股票做市交易业务试点规定（媒体转述）", REG))
        if sym and sym in eng.markets:
            from .roles import MM_AUCTION_PARTICIPATION, MM_CONT_PARTICIPATION, mm_eligible
            m = eng.markets[sym]
            if mm_eligible(m) and sym in mm.symbols:
                met = mm.metrics(sym)
                bse = m.spec.board == "BSE"
                out.append(_item("mm_spread", "最大买卖价差",
                                 ("北交所做市股票：连续竞价双边报价价差不超过 2% 或两个最小价位（取大），集合竞价 3%；"
                                  "买卖双向各自累计申报不少于 1000 股") if bse else
                                 (f"{met['class']}类股票双边报价价差不超过 {met['max_spread_pct']:.1f}%；"
                                  "单边累计报价金额不低于 10 万元才算有效报价"),
                                 "北京证券交易所股票做市交易业务细则（北证公告〔2023〕64号）第十九条" if bse else "上交所业务指南第8号 表1",
                                 EXCH,
                                 value="-" if met["spread_rate"] is None else f"价差率 {met['spread_rate'] * 100:.0f}%（相对上限）",
                                 limit=f"{met['max_spread_pct']:.1f}%",
                                 usage=met["spread_rate"]))
                out.append(_item("mm_cont", "连续竞价参与率", "有效双边报价时间占连续竞价时长（剔除涨跌停）不低于 60%",
                                 "上交所业务指南第8号 表1" if not bse else "科创板口径（北交所比例原文未读到）",
                                 EXCH if not bse else ASSUME, value=f"{met['cont_participation'] * 100:.1f}%",
                                 limit=f"≥{MM_CONT_PARTICIPATION * 100:.0f}%",
                                 status="ok" if met["meets_daily"] else ("warn" if met["samples"] < 20 else "breach")))
                out.append(_item("mm_auction", "集合竞价参与率", "开盘、收盘集合竞价参与率各不低于 80%（有申报即算参与）",
                                 "上交所业务指南第8号 表1", EXCH,
                                 value=f"开盘{'已' if met['open_auction'] else '未'}参与 / 收盘{'已' if met['close_auction'] else '未'}参与",
                                 limit=f"≥{MM_AUCTION_PARTICIPATION * 100:.0f}%"))
                out.append(_item("mm_grade", "月度评价", "按时间加权平均价差率与加权平均参与率（5% 开盘 + 5% 收盘 + 90% 连续竞价）评 A/B/C/D",
                                 "上交所业务指南第8号 表2、表3", EXCH, value=f"今日估算 {met['grade']}",
                                 status="ok" if met["grade"] in ("A", "B") else ("warn" if met["grade"] == "C" else "breach")))
            else:
                out.append(_item("mm_na", "做市义务", "该股不是本账户的做市标的（或不属于做市制度适用板块），按普通交易处理",
                                 "上交所业务指南第8号", EXCH))
    return out


def build(eng: "SimEngine", role_id: Optional[str] = None, sym: Optional[str] = None) -> dict[str, Any]:
    prof = eng.profiles.get(role_id) if role_id else eng.prof
    if prof is None:
        return {"ok": False, "err": "该身份尚未开户"}
    groups = [
        {"title": f"{prof.role.role_meta()['short']}专属规则", "items": role_items(eng, prof, sym)},
        {"title": "本人（关联账户合并）", "items": person_items(eng, prof)},
    ]
    if sym and sym in eng.markets:
        groups.insert(0, {"title": f"当前股票 · {eng.markets[sym].spec.name}", "items": stock_items(eng, prof, sym)})
    all_items = [x for g in groups for x in g["items"]]
    return {
        "ok": True, "role_id": prof.role_id, "account": prof.summary(), "symbol": sym,
        "kind_cn": ACCOUNT_KIND[prof.role_id][1],
        "groups": groups,
        "breach": sum(1 for x in all_items if x["status"] == "breach"),
        "warn": sum(1 for x in all_items if x["status"] == "warn"),
        "legend": {"法律": "全国人大立法", "部门规章": "证监会规章", "交易所规则": "沪深北交易所/中金所/美国交易所业务规则",
                   "监管口径": "监管部门的适用意见、通知", "合同约定": "基金/配资/两融合同，常见数值为示例",
                   "行业惯例": "通行做法", "模拟假设": "公开资料没有具体数值，模拟自定"},
    }
