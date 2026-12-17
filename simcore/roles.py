"""6 Master-Control Roles × 3 Capital Tiers × Compliance Redlines, Market Maker Desk,
and 3-Layer Beginner Guidance System (Contextual Assistant + Interactive Quests + Debrief + Glossary).

100% pure Python stdlib for both FastAPI and Pyodide browser execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .book import BUY, SELL

if TYPE_CHECKING:
    from .engine import SimEngine


# ---------------------------------------------------------------------------
# Role definitions & Capital Tiers
# ---------------------------------------------------------------------------

ROLES: dict[str, dict[str, Any]] = {
    "public_fund": {
        "id": "public_fund",
        "name": "主动公募基金经理",
        "short": "公募经理",
        "badge": "机构·公募",
        "tagline": "严守 80% 股票下限与双十合规红线，用降波资产与股指套保跑赢业绩基准",
        "accent": "#2f81f7",
        "tiers": [
            {"tier": 0, "name": "迷你公募基", "capital": 50_000_000.0,  "label": "5,000万",
             "tools": ["spot_cn", "spot_us", "repo_bond", "cb_sleeve"]},
            {"tier": 1, "name": "中型主力基", "capital": 500_000_000.0, "label": "5亿",
             "tools": ["spot_cn", "spot_us", "repo_bond", "cb_sleeve", "block_trade", "sec_lending", "index_futures"]},
            {"tier": 2, "name": "百亿旗舰基", "capital": 2_000_000_000.0, "label": "20亿旗舰",
             "tools": ["spot_cn", "spot_us", "repo_bond", "cb_sleeve", "block_trade", "sec_lending", "index_futures", "options"]},
        ],
        "redlines": [
            "股票型仓位下限 ≥ 80%（可切换固收+混合型 ≥ 60%）",
            "双十限制：单只个股 ≤ 基金净值 10% 且 ≤ 该股流通股本 10%",
            "现金 + 逆回购流动性底线 ≥ 5% 应对基民赎回",
            "禁止重仓 ST / 重点监控异常股（防风格漂移遭险资赎回）",
        ],
    },
    "etf_manager": {
        "id": "etf_manager",
        "name": "ETF 指数基金管理员",
        "short": "ETF 管理员",
        "badge": "被动·指数",
        "tagline": "死守三级跟踪偏离红线！应对申赎现金拖累、涨停/停牌买不进与 PCF 现金替代",
        "accent": "#1dc982",
        "tiers": [
            {"tier": 0, "name": "主题指数 ETF", "capital": 100_000_000.0,   "label": "1亿",
             "tools": ["spot_cn", "spot_us", "etf_basket", "repo_bond", "index_futures"]},
            {"tier": 1, "name": "宽基主力 ETF", "capital": 1_000_000_000.0, "label": "10亿",
             "tools": ["spot_cn", "spot_us", "etf_basket", "repo_bond", "index_futures", "sec_lending", "block_trade"]},
            {"tier": 2, "name": "百亿旗舰 ETF", "capital": 5_000_000_000.0, "label": "50亿",
             "tools": ["spot_cn", "spot_us", "etf_basket", "repo_bond", "index_futures", "sec_lending", "block_trade", "options"]},
        ],
        "redlines": [
            "日跟踪偏离黄线 ±0.20% / 红线 ±0.35%（年化误差上限 2.0%）",
            "触发红线记入交易所跟踪偏离警告，连续触发引发机构赎回",
            "成分股涨停/停牌无法买入时，启用 PCF 现金替代 + 期货多头补敞口",
        ],
    },
    "quant_manager": {
        "id": "quant_manager",
        "name": "系统化量化管理员",
        "short": "量化管理员",
        "badge": "算法·量化",
        "tagline": "驾驭四段式策略状态机：买入防诱骗、止盈止损、盈利/黑名单锁股、衰减熔断离场",
        "accent": "#00b4d8",
        "tiers": [
            {"tier": 0, "name": "微盘高频团队", "capital": 5_000_000.0,     "label": "500万",
             "tools": ["spot_cn", "spot_us", "quant_engine", "margin_short"]},
            {"tier": 1, "name": "多策略私募量化", "capital": 100_000_000.0, "label": "1亿",
             "tools": ["spot_cn", "spot_us", "quant_engine", "margin_short", "index_futures", "repo_bond"]},
            {"tier": 2, "name": "大型指增量化", "capital": 1_000_000_000.0, "label": "10亿",
             "tools": ["spot_cn", "spot_us", "quant_engine", "margin_short", "index_futures", "options", "sec_lending", "block_trade"]},
        ],
        "redlines": [
            "程序化高频红线：每秒报撤单 < 300 笔，单日总计 < 20,000 笔",
            "自动过滤大额撤单假墙，避免被虚假申报诱多接盘",
            "策略胜率衰减或回撤触线必须自动退场，不可硬扛",
        ],
    },
    "private_hedge": {
        "id": "private_hedge",
        "name": "多空对冲私募经理",
        "short": "对冲私募",
        "badge": "私募·绝对收益",
        "tagline": "手握融资融券、期指对冲与黑天鹅期权；严守 0.85 预警 / 0.75 清盘线，冲击高水位 Carry",
        "accent": "#e09f3e",
        "tiers": [
            {"tier": 0, "name": "初创灵活私募", "capital": 10_000_000.0,   "label": "1,000万",
             "tools": ["spot_cn", "spot_us", "margin_short", "repo_bond", "index_futures"]},
            {"tier": 1, "name": "多策略对冲私募", "capital": 100_000_000.0, "label": "1亿",
             "tools": ["spot_cn", "spot_us", "margin_short", "repo_bond", "cb_sleeve", "index_futures", "options", "quant_engine"]},
            {"tier": 2, "name": "百亿头部私募", "capital": 500_000_000.0,   "label": "5亿",
             "tools": ["spot_cn", "spot_us", "margin_short", "repo_bond", "cb_sleeve", "index_futures", "options", "quant_engine", "block_trade", "sec_lending"]},
        ],
        "redlines": [
            "产品净值 0.85 预警线（触及须压降净敞口至 ≤50%）",
            "产品净值 0.75 硬性清盘止损线",
            "两融维持担保比例 ≥ 130%，高水位以上提取 20% 业绩报酬",
        ],
    },
    "main_force": {
        "id": "main_force",
        "name": "主力 / 游资操盘手",
        "short": "主力/游资",
        "badge": "博弈·主力",
        "tagline": "自有劣后 + 场外配资 + 过桥倒计时！直面跟风博弈散户与五级监管控异动红线",
        "accent": "#f24957",
        "tiers": [
            {"tier": 0, "name": "草根短线客", "capital": 1_000_000.0,    "label": "100万",
             "tools": ["spot_cn", "spot_us", "peizi_bridge"]},
            {"tier": 1, "name": "一线实力游资", "capital": 20_000_000.0,  "label": "2,000万",
             "tools": ["spot_cn", "spot_us", "peizi_bridge", "margin_short"]},
            {"tier": 2, "name": "波段大主力", "capital": 300_000_000.0,  "label": "3亿",
             "tools": ["spot_cn", "spot_us", "peizi_bridge", "margin_short", "block_trade", "index_futures"]},
        ],
        "redlines": [
            "配资日息与过桥资金每天扣血（哪怕个股停牌核查也照扣！）",
            "劣后净值跌破 0.80 预警 / 0.65 触发通道强制砍仓",
            "3日/10日控异动偏离红线：过度拉升将招致小黑屋监控、问询或强制停牌",
            "严禁虚假挂大单诱多：连续撤单会触发监管与场外散户免疫",
        ],
    },
    "market_maker": {
        "id": "market_maker",
        "name": "持牌做市商交易台",
        "short": "做市商",
        "badge": "流动性·做市",
        "tagline": "双边挂单维持 ≥80% 报价覆盖率赚取价差与返佣，实时甄别假墙毒流并用期货对冲净头寸",
        "accent": "#a78bfa",
        "tiers": [
            {"tier": 0, "name": "单票做市台", "capital": 30_000_000.0,   "label": "3,000万",
             "tools": ["spot_cn", "spot_us", "index_futures", "margin_short"]},
            {"tier": 1, "name": "综合做市台", "capital": 300_000_000.0,  "label": "3亿",
             "tools": ["spot_cn", "spot_us", "index_futures", "margin_short", "options", "quant_engine", "sec_lending"]},
            {"tier": 2, "name": "跨境全市场做市", "capital": 1_000_000_000.0, "label": "10亿",
             "tools": ["spot_cn", "spot_us", "index_futures", "margin_short", "options", "quant_engine", "sec_lending", "block_trade"]},
        ],
        "redlines": [
            "义务标的连续双边有效报价覆盖率 ≥ 80%（达标享做市返佣）",
            "单票净敞口不得过度失衡，防止单边行情击穿双边价差",
            "实时监控盘口订单流毒性，假单频发时自动拓宽价差保护",
        ],
    },
}

TOOLS_META: dict[str, dict[str, str]] = {
    "spot_cn":       {"name": "A股/北证现货", "cat": "现货", "desc": "沪深主板、创业板、科创板、北交所30cm、ST 全板交易"},
    "spot_us":       {"name": "美股 T+0 现货", "cat": "现货", "desc": "1股起买、T+0日内回转、无固定涨跌停(LULD熔断)、USD报价"},
    "repo_bond":     {"name": "逆回购 & 债券底仓", "cat": "降波", "desc": "国债逆回购(年化2.4%计入流动性)与高评级债基(年化3.8%降波)"},
    "cb_sleeve":     {"name": "可转债仓位", "cat": "降波", "desc": "下有债底保护、上享约65%正股弹性的进可攻退可守工具"},
    "index_futures": {"name": "股指期货 (IF/IC/IM/ES)", "cat": "对冲/放大", "desc": "做空对冲大盘Beta波动，或做多贴水替代现货补仓"},
    "options":       {"name": "黑天鹅期权 (BS定价)", "cat": "对冲/放大", "desc": "买入看跌期权锁死黑天鹅下行，或卖出备兑看涨增厚权利金"},
    "margin_short":  {"name": "融资融券两融", "cat": "放大/做空", "desc": "融资最高2倍杠杆(6.8%年化)；融券直接做空个股赚下跌收益"},
    "block_trade":   {"name": "大宗交易通道", "cat": "大资金", "desc": "≥200万单笔折价3.5%~4.5%建仓/减持，零盘口冲击"},
    "sec_lending":   {"name": "转融通出借", "cat": "增厚", "desc": "出借底仓股票赚取年化2.8%无风险券息，可随时召回"},
    "etf_basket":    {"name": "ETF 篮子 & PCF替代", "cat": "ETF", "desc": "一键按成分权重配仓，涨停/停牌股自动切入期货替代"},
    "quant_engine":  {"name": "四段式量化引擎", "cat": "量化", "desc": "自动化选股买入、止盈止损、盈利/风险锁股、策略衰减离场"},
    "peizi_bridge":  {"name": "场外配资 & 过桥", "cat": "主力杠杆", "desc": "优先配资与定期过桥资金，附带日息流血与预警/平仓强斩线"},
}

GLOSSARY: list[dict[str, str]] = [
    {"term": "虚假申报 / 诱多假墙", "cat": "微观结构",
     "explain": "在买一/买二挂出巨大买单制造支撑假象但不愿真实成交。本引擎对挂单按存活时长与真实成交确认打折，未吃进的孤立假墙不会抬升价格，还会被量化反向收割并招致散户免疫。"},
    {"term": "四时段盘面节律", "cat": "交易节律",
     "explain": "真实市场并非全天匀速！开盘(9:30-10:30)与尾盘(14:00-14:57)盯盘率高、博弈剧烈；午盘(11:00-14:00)大量资金离场休息，缩量分化，此时强行拉升极易无人接盘。"},
    {"term": "五级个股监管与控异动", "cat": "监管规则",
     "explain": "3日偏离超20%(主板)/30%(双创北证)先发异动公告(Lv.1)；继续狂涨进重点监控小黑屋并暂停融资(Lv.2)→发问询函打压情绪(Lv.3)→强制停牌核查1~3天(Lv.4)→限买(Lv.5)。主力须看准异动余量。"},
    {"term": "公募 80% 仓位底线与双十限制", "cat": "合规红线",
     "explain": "股票型公募基金法规要求股票仓位不得低于80%；单只股票市值不得超基金净值10%且持股不超流通股10%。遇熊市不能空仓，需借助股指期货做空、可转债或看跌期权来降波。"},
    {"term": "ETF 跟踪偏离与 PCF 现金替代", "cat": "ETF运作",
     "explain": "ETF 必须紧贴基准指数(IOPV)。若现金留太多会造成上涨跑输(现金拖累)；若成分股一字涨停或停牌买不进，可开启 PCF 现金替代并用股指期货多头临时补足敞口。"},
    {"term": "四段式量化生命周期", "cat": "量化体系",
     "explain": "专业量化包含四环：1)何时买(防假墙+时段过滤)；2)何时卖(止盈/止损/时间止损)；3)何时锁股(涨停强封盈利锁防卖飞，连亏/监控股黑名单锁防接飞刀)；4)何时离场(胜率衰减/回撤/高频红线自动停机)。"},
    {"term": "LP 负债结构与申赎潮", "cat": "资金博弈",
     "explain": "基金经理的钱来自不同出资人(LP)：险资看重合规和低回撤；银行散户基民追涨杀跌，大跌时集中赎回逼你割肉。表现落后端还有上级/投委会绩效问询施压。"},
    {"term": "主力配资流血与过桥到期", "cat": "主力资金",
     "explain": "游资主力常混用自有劣后资金、优先级配资与过桥借款。利息按天扣血——即便重仓股被强制停牌核查也照扣不误！过桥到期没钱还罚息飙升至30%，劣后跌破0.65会被通道强平。"},
    {"term": "北交所 30cm 与美股 T+0", "cat": "多市场规则",
     "explain": "北交所涨跌幅±30%、100股起买超出部分可1股递增；美股实行 T+0 当日可多次买卖、1股起买、无固定涨跌停(仅LULD熔断带)、美元报价统一按汇率折算人民币净值。"},
]


# ---------------------------------------------------------------------------
# Market Maker Desk (for market_maker role)
# ---------------------------------------------------------------------------

class MarketMakerDesk:
    """Tracks continuous two-sided quoting coverage, spread compliance, toxicity & maker rebates."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.auto_quote: bool = False
        self.symbols: list[str] = ["sh600519", "sz300750", "usNVDA"]
        self.half_spread_bps: float = 18.0   # 0.18% half-spread
        self.quote_value: float = 200_000.0
        self._last_step_t: float = -1e9
        self.total_checks: int = 0
        self.covered_checks: int = 0
        self.rebate_earned: float = 0.0
        self.toxicity_alerts: int = 0

    def reset_day(self) -> None:
        self.total_checks = 0
        self.covered_checks = 0
        self._last_step_t = -1e9

    def coverage_pct(self) -> float:
        if self.total_checks <= 0:
            return 100.0
        return round(self.covered_checks / self.total_checks * 100.0, 1)

    def step(self, dt: float) -> None:
        if R.phase(self.eng.t) != "CONTINUOUS":
            return
        if self.eng.t - self._last_step_t < 20.0:
            return
        self._last_step_t = self.eng.t
        active_syms = [s for s in self.symbols if s in self.eng.markets]
        for s in active_syms:
            m = self.eng.markets[s]
            if m.suspended:
                continue
            self.total_checks += 1
            # Check whether user has resting both bid & ask orders on this symbol
            has_bid = any(o["symbol"] == s and o["side"] == "买入" and o["status"] in ("已报", "部成")
                          for o in self.eng.user_orders.values())
            has_ask = any(o["symbol"] == s and o["side"] == "卖出" and o["status"] in ("已报", "部成")
                          for o in self.eng.user_orders.values())
            if has_bid and has_ask:
                self.covered_checks += 1

            # Auto-quote helper if enabled
            if self.auto_quote:
                # Cancel stale quotes on this symbol first
                for o in list(self.eng.user_orders.values()):
                    if o["symbol"] == s and o["status"] in ("已报", "部成"):
                        self.eng.cancel_order(o["oid"])
                mid_c = m.mid_c()
                tox = abs(m.spoof_pressure())
                if tox > 0.35:
                    self.toxicity_alerts += 1
                # Automatically widen spread when order-flow toxicity is elevated
                eff_bps = self.half_spread_bps * (1.8 if tox > 0.35 else 1.0)
                delta_c = max(1, int(round(mid_c * eff_bps / 10000.0)))
                bid_c = max(m.dn, mid_c - delta_c)
                ask_c = min(m.up, mid_c + delta_c)
                px_cny = (mid_c / 100.0) * m.fx_rate
                raw_q = self.quote_value / max(0.01, px_cny)
                q = max(1, int(raw_q)) if m.is_us else max(100, int(raw_q // 100) * 100)
                if m.spec.board == "STAR" and q < 200:
                    q = 200
                self.eng.place_order(s, "BUY", "LIMIT", bid_c / 100.0, q)
                h = self.eng.user.h(s)
                if h.sellable >= q:
                    self.eng.place_order(s, "SELL", "LIMIT", ask_c / 100.0, q)
                elif m.is_us or "margin_short" in self.eng.role_mgr.unlocked_tools():
                    # If no sellable stock, keep bid covered and allow user to seed base holdings
                    pass

    def on_user_fill(self, symbol: str, amt_cny: float) -> None:
        if symbol in self.symbols and self.eng.role_mgr.role_id == "market_maker":
            reb = amt_cny * 0.00015
            self.rebate_earned += reb
            self.eng.user.cash += reb

    def snapshot(self) -> dict[str, Any]:
        items = []
        net_pos_cny = 0.0
        for s in self.symbols:
            m = self.eng.markets.get(s)
            if not m:
                continue
            h = self.eng.user.h(s)
            val = h.total * (m.last_or_prev() / 100.0) * m.fx_rate
            net_pos_cny += val
            items.append({
                "symbol": s, "name": m.spec.name, "price": round(m.last_or_prev() / 100.0, 2),
                "pos_shares": h.total, "pos_val": round(val, 0),
                "toxicity": round(abs(m.spoof_pressure()) * 100.0, 1),
            })
        return {
            "auto_quote": self.auto_quote,
            "half_spread_bps": self.half_spread_bps,
            "coverage_pct": self.coverage_pct(),
            "target_coverage_pct": 80.0,
            "rebate_earned": round(self.rebate_earned, 2),
            "toxicity_alerts": self.toxicity_alerts,
            "net_pos_cny": round(net_pos_cny, 0),
            "symbols": items,
        }


# ---------------------------------------------------------------------------
# Role Manager + Compliance Engine + 3-Layer Guidance + Daily Debrief
# ---------------------------------------------------------------------------

class RoleManager:
    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.role_id: str = "main_force"
        self.tier_index: int = 0
        self.public_fund_style: str = "equity"   # "equity" (>=80%) | "mixed" (>=60%)
        self.mm_desk = MarketMakerDesk(eng)
        self.guide_enabled: bool = True
        self.dismissed_tips: set[str] = set()
        self.manual_done_quests: set[str] = set()
        self.debriefs: list[dict[str, Any]] = []
        self._switched_role: bool = False
        self._used_deriv: bool = False

    def role_meta(self) -> dict[str, Any]:
        return ROLES[self.role_id]

    def tier_meta(self) -> dict[str, Any]:
        tiers = ROLES[self.role_id]["tiers"]
        return tiers[max(0, min(len(tiers) - 1, self.tier_index))]

    def unlocked_tools(self) -> list[str]:
        return list(self.tier_meta()["tools"])

    def has_tool(self, tool_id: str) -> bool:
        return tool_id in self.tier_meta()["tools"]

    def select_role(self, role_id: str, tier: int = 0, custom_cash: Optional[float] = None,
                    quick_deploy: bool = False) -> dict[str, Any]:
        if role_id not in ROLES:
            return {"ok": False, "err": f"未知主控角色: {role_id}"}
        tiers = ROLES[role_id]["tiers"]
        ti = max(0, min(len(tiers) - 1, int(tier)))
        cap = float(custom_cash) if (custom_cash and custom_cash >= 50_000) else float(tiers[ti]["capital"])

        self.role_id = role_id
        self.tier_index = ti
        self._switched_role = True

        # Reset user account & sub-desks cleanly for the chosen identity
        u = self.eng.user
        # Cancel any resting user orders on market books first
        for o in list(self.eng.user_orders.values()):
            if o["status"] in ("已报", "部成", "暂存"):
                self.eng.cancel_order(o["oid"])
        u.cash = cap
        u.frozen_cash = 0.0
        u.holdings.clear()
        u.realized_pnl = 0.0
        u.fees_paid = 0.0
        self.eng.user_initial = cap
        self.eng.user_orders.clear()
        self.eng.user_fills.clear()
        self.eng.user_preopen.clear()

        # Re-init derivatives, funding, quant, mm_desk
        from .derivatives import DerivativesDesk
        self.eng.derivatives = DerivativesDesk(self.eng)
        self.eng.funding.configure_for_role(role_id, cap)
        self.mm_desk.reset_day()
        self.mm_desk.auto_quote = False
        self.mm_desk.quote_value = max(100_000.0, cap * 0.008)

        # Starter base holdings for market_maker (so two-sided quoting works immediately!)
        if role_id == "market_maker":
            for s in self.mm_desk.symbols:
                m = self.eng.markets.get(s)
                if not m:
                    continue
                px_cny = (m.last_or_prev() / 100.0) * m.fx_rate
                alloc = cap * 0.12
                q = max(1, int(alloc / max(0.01, px_cny))) if m.is_us else max(200, int(alloc / max(0.01, px_cny) // 100) * 100)
                cost = q * px_cny
                if u.free_cash > cost:
                    u.cash -= cost
                    h = u.h(s)
                    h.old = q
                    h.cost = cost

        # Optional quick-deploy starter basket for Public Fund / ETF so compliance starts green
        if quick_deploy and role_id in ("public_fund", "etf_manager"):
            if role_id == "etf_manager":
                self._seed_basket_holdings("ETF_HS300", 0.94, max_single=0.25)
            else:
                self._seed_basket_holdings("ETF_HS300", 0.84, max_single=0.092)
                # Put 8% into repo for liquidity buffer
                self.eng.derivatives.allocate_sleeve("repo", cap * 0.08)

        return {"ok": True, "role_id": role_id, "tier": ti, "capital": cap}

    def _seed_basket_holdings(self, etf_code: str, invest_ratio: float, max_single: float = 0.25) -> None:
        from .derivatives import ETF_BASKETS
        b = ETF_BASKETS.get(etf_code)
        if not b:
            return
        u = self.eng.user
        total_cap = u.cash
        # Re-normalize weights so no stock exceeds max_single * total_cap
        raw = {s: min(w * invest_ratio, max_single) for s, w in b["weights"].items() if s in self.eng.markets}
        rem = max(0.0, invest_ratio - sum(raw.values()))
        if rem > 1e-4:
            # Spread remaining budget across roomier basket stocks
            for _ in range(3):
                room = {s: max(0.0, max_single - v) for s, v in raw.items()}
                tot_room = sum(room.values())
                if tot_room <= 1e-6 or rem <= 1e-6:
                    break
                take = min(rem, tot_room)
                for s, rm in room.items():
                    if rm > 0:
                        raw[s] += take * (rm / tot_room)
                rem -= take
        for s, frac in raw.items():
            m = self.eng.markets.get(s)
            if not m:
                continue
            px_cny = (m.last_or_prev() / 100.0) * m.fx_rate
            raw_q = (total_cap * frac) / max(0.01, px_cny)
            q = int(raw_q) if m.is_us else int(raw_q // 100) * 100
            if q <= 0:
                continue
            cost = q * px_cny
            if u.cash >= cost:
                u.cash -= cost
                h = u.h(s)
                h.old = q
                h.cost = cost

    # ------------------------------------------------------------------ Compliance Engine
    def compliance_snapshot(self) -> dict[str, Any]:
        d = self.eng.derivatives
        f = self.eng.funding
        eq = max(1.0, d.total_net_equity())
        u = self.eng.user
        stock_mv = 0.0
        max_single_nav = 0.0
        max_single_float = 0.0
        max_single_name = ""
        st_or_hot_mv = 0.0
        for s, h in u.holdings.items():
            if h.total <= 0 or s not in self.eng.markets:
                continue
            m = self.eng.markets[s]
            val = h.total * (m.last_or_prev() / 100.0) * m.fx_rate
            stock_mv += val
            w_nav = val / eq * 100.0
            w_flt = (h.total / max(1, m.spec.float_shares)) * 100.0
            if w_nav > max_single_nav:
                max_single_nav = w_nav
                max_single_name = m.spec.name
            if w_flt > max_single_float:
                max_single_float = w_flt
            if m.spec.board == "ST" or self.eng.regulator.stock_tier_level(s) >= 2:
                st_or_hot_mv += val

        stock_pct = stock_mv / eq * 100.0
        liq_pct = (u.free_cash + d.repo_balance) / eq * 100.0
        nav = f.current_nav()
        checks: list[dict[str, Any]] = []
        breach_count = 0
        style_drift = False

        if self.role_id == "public_fund":
            floor = 80.0 if self.public_fund_style == "equity" else 60.0
            ok_floor = stock_pct >= floor - 0.1
            if not ok_floor:
                breach_count += 1
            checks.append({
                "key": "equity_floor", "label": f"股票仓位下限 (≥{floor:.0f}%)",
                "value": f"{stock_pct:.1f}%", "status": "ok" if ok_floor else "breach",
                "hint": "合规" if ok_floor else "低于法规最低仓位！需买入股票或切换固收+风格",
            })
            ok_d10 = max_single_nav <= 10.05 and max_single_float <= 10.0
            if not ok_d10:
                breach_count += 1
            checks.append({
                "key": "double_ten", "label": "双十集中度 (单票≤10%)",
                "value": f"{max_single_nav:.1f}% ({max_single_name or '无'})", "status": "ok" if ok_d10 else "breach",
                "hint": "分散度良好" if ok_d10 else "单票超净值10%合规上限，须减仓分散",
            })
            ok_liq = liq_pct >= 5.0
            if not ok_liq:
                breach_count += 1
            checks.append({
                "key": "liq_floor", "label": "现金+逆回购流动性 (≥5%)",
                "value": f"{liq_pct:.1f}%", "status": "ok" if ok_liq else "warn",
                "hint": "可应对日常赎回" if ok_liq else "流动性偏紧，建议配置逆回购或预留现金",
            })
            if st_or_hot_mv / eq > 0.05:
                style_drift = True
                breach_count += 1
            checks.append({
                "key": "style_drift", "label": "风格纯净度 (严禁重仓ST/小黑屋)",
                "value": f"{st_or_hot_mv / eq * 100:.1f}%", "status": "ok" if not style_drift else "breach",
                "hint": "风格稳健" if not style_drift else "涉嫌风格漂移，险资/FOF满意度将大幅下降",
            })

        elif self.role_id == "etf_manager":
            em = d.etf_metrics()
            al = em.get("alarm_level", 0)
            if al >= 2:
                breach_count += 2
            elif al == 1:
                breach_count += 1
            checks.append({
                "key": "etf_dev", "label": f"日跟踪偏离 (红线±{em.get('te_red', 0.35)}%)",
                "value": f"{em.get('daily_dev_pct', 0):+.3f}%",
                "status": "ok" if al == 0 else ("warn" if al == 1 else "breach"),
                "hint": em.get("alarm_cn", ""),
            })
            checks.append({
                "key": "etf_cov", "label": "篮子覆盖率 (含期货替代)",
                "value": f"{em.get('covered_pct', 0):.1f}%",
                "status": "ok" if em.get("covered_pct", 0) >= 85 else "warn",
                "hint": "一键篮子再平衡可快速消除现金拖累",
            })
            checks.append({
                "key": "etf_warns", "label": "交易所累计跟踪偏离警告",
                "value": f"{em.get('warn_count', 0)} 次",
                "status": "ok" if em.get("warn_count", 0) == 0 else "breach",
                "hint": "保持零警告记录" if em.get("warn_count", 0) == 0 else "已记录偏离警告，机构LP正在流失",
            })

        elif self.role_id == "quant_manager":
            qs = self.eng.quant_sys.snapshot()
            hft = qs["hft"]
            ok_hft = hft["day_orders"] < 16000 and hft["rate_1s"] < 200
            if not ok_hft:
                breach_count += 1
            checks.append({
                "key": "hft_redline", "label": "高频申报红线 (日<20000 / 秒<300)",
                "value": f"日 {hft['day_orders']} / 秒 {hft['rate_1s']}",
                "status": "ok" if ok_hft else "breach",
                "hint": "频率安全" if ok_hft else "逼近高频认定红线，已自动降频",
            })
            running = sum(1 for x in qs["strategies"] if x["status"] in ("RUNNING", "THROTTLED"))
            checks.append({
                "key": "strat_active", "label": "在跑策略状态",
                "value": f"{running} / {len(qs['strategies'])} 运行中",
                "status": "ok" if running > 0 else "warn",
                "hint": "在量化台启动或调参策略",
            })
            checks.append({
                "key": "net_exp", "label": "组合净敞口 (对冲中性参考)",
                "value": f"{d.snapshot()['net_exposure_pct']:.1f}%",
                "status": "ok",
                "hint": "可空单股指期货 IF/IC/IM 构建 Alpha 中性组合",
            })

        elif self.role_id == "private_hedge":
            st_nav = "ok" if nav >= 0.85 else ("warn" if nav >= 0.75 else "breach")
            if st_nav != "ok":
                breach_count += 1 if st_nav == "warn" else 3
            checks.append({
                "key": "hedge_nav", "label": "净值生死线 (预警0.85 / 清盘0.75)",
                "value": f"{nav:.4f}", "status": st_nav,
                "hint": "安全运行" if st_nav == "ok" else ("触及0.85预警线！请立即压降净敞口至≤50%" if st_nav == "warn" else "跌破0.75清盘线！产品面临强制清盘"),
            })
            mr = d.maintenance_ratio()
            ok_mr = mr is None or mr >= 145.0
            if not ok_mr:
                breach_count += 1
            checks.append({
                "key": "margin_mr", "label": "两融维持担保比例 (≥130%)",
                "value": f"{mr:.1f}%" if mr is not None else "无负债",
                "status": "ok" if ok_mr else "breach",
                "hint": "杠杆安全" if ok_mr else "维保比逼近130%强平线，请还款或减仓",
            })
            checks.append({
                "key": "hwm_carry", "label": "高水位业绩报酬 (20% Carry)",
                "value": f"HWM {f.high_water_mark:.4f} / 提成 ¥{f.carry_earned:,.0f}",
                "status": "ok", "hint": "净值创新高自动计提业绩报酬",
            })

        elif self.role_id == "main_force":
            own_eq = f.main_force_own_equity()
            own_nav = own_eq / max(1.0, f.own_equity_init) if f.own_equity_init > 0 else 1.0
            st_lv = "ok" if own_nav >= f.peizi_warn_ratio else ("warn" if own_nav >= f.peizi_liq_ratio else "breach")
            if st_lv != "ok":
                breach_count += 1 if st_lv == "warn" else 2
            checks.append({
                "key": "peizi_nav", "label": f"配资劣后净值 (预警{f.peizi_warn_ratio}/平仓{f.peizi_liq_ratio})",
                "value": f"{own_nav:.3f}", "status": st_lv,
                "hint": "杠杆安全" if st_lv == "ok" else "劣后安全垫告急！请止损或归还配资",
            })
            min_due = min((b.due_day - self.eng.day_index for b in f.bridges), default=None)
            st_br = "ok" if (min_due is None or min_due > 3) else ("warn" if min_due > 0 else "breach")
            if st_br == "breach":
                breach_count += 2
            checks.append({
                "key": "bridge_due", "label": "过桥资金到期倒计时",
                "value": f"剩余 {min_due} 日" if min_due is not None else "无过桥负债",
                "status": st_br,
                "hint": "停牌期间也照常计息倒计时！" if min_due is not None else "资金无到期压力",
            })
            max_tier = max((self.eng.regulator.stock_tier_level(s) for s, h in u.holdings.items() if h.total > 0), default=0)
            checks.append({
                "key": "surv_hold", "label": "持仓最高监管等级 (控异动)",
                "value": f"Lv.{max_tier}",
                "status": "ok" if max_tier <= 1 else ("warn" if max_tier == 2 else "breach"),
                "hint": "注意控制3日/10日涨幅偏离，防被强制停牌锁死配资！" if max_tier >= 2 else "当前持仓监管安全",
            })

        elif self.role_id == "market_maker":
            cov = self.mm_desk.coverage_pct()
            ok_cov = cov >= 80.0
            if not ok_cov:
                breach_count += 1
            checks.append({
                "key": "mm_cov", "label": "双边有效报价覆盖率 (≥80%)",
                "value": f"{cov:.1f}%", "status": "ok" if ok_cov else "warn",
                "hint": "覆盖率达标，享做市返佣" if ok_cov else "请开启自动做市或手动双边挂单补足覆盖率",
            })
            checks.append({
                "key": "mm_rebate", "label": "累计做市成交返佣",
                "value": f"¥{self.mm_desk.rebate_earned:,.0f}", "status": "ok",
                "hint": "双边成交越多，返佣越丰厚",
            })

        return {
            "role_id": self.role_id, "tier": self.tier_index,
            "breach_count": breach_count, "style_drift": style_drift,
            "checks": checks,
            "stock_pct": round(stock_pct, 1), "liq_pct": round(liq_pct, 1),
        }

    # ------------------------------------------------------------------ Guidance Layer 1: Virtual Assistant
    def assistant_tips(self, active_symbol: Optional[str] = None) -> list[dict[str, Any]]:
        if not self.guide_enabled:
            return []
        tips: list[dict[str, Any]] = []
        reg_key, reg_p = R.session_regime(self.eng.t)
        comp = self.compliance_snapshot()

        # Compliance urgent warnings first
        for c in comp["checks"]:
            if c["status"] == "breach":
                tips.append({
                    "id": f"comp_{c['key']}", "level": "danger",
                    "title": f"合规红线预警 · {c['label']}",
                    "body": f"当前值 {c['value']} — {c['hint']}",
                })

        # Session rhythm awareness
        if reg_key == "MIDDAY_LULL":
            tips.append({
                "id": "sess_lull", "level": "info",
                "title": "当前处于午盘冷清分化期 (盯盘率 42%)",
                "body": "大量场外散户和主力午间离场休息，此时硬拉极易无人接盘。建议降低换手、观察真实成交承接，等 14:00 尾盘再聚焦期博弈。",
            })
        elif reg_key == "CLOSE_FOCUS":
            tips.append({
                "id": "sess_close", "level": "tip",
                "title": "尾盘再聚焦期 (14:00–14:57)",
                "body": "全天第二次流动性高峰，公募调仓、游资抢筹与核按钮博弈集中上演；美股 T+0 策略可留意尾盘平仓窗口。",
            })

        # Active stock microstructure / multi-market hint
        if active_symbol and active_symbol in self.eng.markets:
            m = self.eng.markets[active_symbol]
            sp = m.spoof_pressure()
            tier = self.eng.regulator.stock_tier_level(active_symbol)
            if abs(sp) > 0.32:
                side_cn = "买盘" if sp > 0 else "卖盘"
                tips.append({
                    "id": f"spoof_{active_symbol}", "level": "warn",
                    "title": f"盘口疑似{side_cn}假墙 (可信度偏低)",
                    "body": f"{m.spec.name} 出现孤立大挂单或高频撤单痕迹。未吃进的挂单不会形成真实支撑，切勿盲目追单，请观察逐笔真实成交！",
                })
            if tier >= 2:
                tips.append({
                    "id": f"surv_{active_symbol}", "level": "danger",
                    "title": f"{m.spec.name} 处于 Lv.{tier} 重点监控状态",
                    "body": "高监管等级标的已暂停融资买入且随时可能收到问询或停牌核查，重仓配资账户务必留足逃生余量。",
                })
            if m.is_us:
                tips.append({
                    "id": "us_rules", "level": "info",
                    "title": f"美股 T+0 体验 · {m.spec.code}",
                    "body": f"美股 1 股起买、当日买入可随时卖出(T+0)、无固定涨跌停(设LULD熔断带)，USD 报价自动按 {R.USD_CNY_FX:.2f} 折算人民币净值。",
                })
            elif m.spec.board == "BSE":
                tips.append({
                    "id": "bse_rules", "level": "info",
                    "title": f"北交所 30cm · {m.spec.name}",
                    "body": "北交所涨跌幅达 ±30%，100股起买且超出部分可按 1 股递增，弹性大但波动剧烈，注意控制仓位。",
                })

        # Role onboarding starter nudge
        if not tips:
            role_hints = {
                "public_fund": "作为公募经理，先保持 ≥80% 股票仓位达标，市场走弱时请到「衍生品工具箱」用股指期货空单或债券/可转债降波，而不是空仓违约。",
                "etf_manager": "打开「角色工作台」点击【一键篮子再平衡】即可按基准权重建仓并消除现金拖累；遇到涨停/停牌股请保持 PCF 现金替代开启。",
                "quant_manager": "打开「角色工作台」即可一键启动「防诱骗微观套利」或「美股 T+0」策略，并实时设置止盈止损、盈利锁股与风控黑名单。",
                "private_hedge": "在「衍生品工具箱」灵活组合融资做多 + 股指期货/融券做空，把净值稳守在 0.85 预警线之上，冲刺高水位 20% 提成。",
                "main_force": "留意「LP/资金压力」里的每日配资利息与过桥到期日，盯紧标头「控异动红线余量」，学会在早尾盘借势而非硬顶假墙。",
                "market_maker": "打开「角色工作台」一键开启【自动双边做市】，维持 ≥80% 报价覆盖率赚取返佣，净头寸偏大时用股指期货对冲。",
            }
            tips.append({
                "id": f"role_intro_{self.role_id}", "level": "tip",
                "title": f"副手简报 · {self.role_meta()['name']}",
                "body": role_hints.get(self.role_id, ""),
            })
        return [t for t in tips if t["id"] not in self.dismissed_tips][:3]

    # ------------------------------------------------------------------ Guidance Layer 2: Interactive Quests
    def quests(self) -> list[dict[str, Any]]:
        has_fill = len(self.eng.user_fills) > 0
        has_us = any(R.is_us_symbol(f["symbol"]) for f in self.eng.user_fills)
        has_bse = any(f["symbol"].startswith("bj") for f in self.eng.user_fills)
        comp = self.compliance_snapshot()
        comp_clean = comp["breach_count"] == 0
        quant_running = any(s.status in ("RUNNING", "THROTTLED") for s in self.eng.quant_sys.strategies.values())
        has_lock = len(self.eng.quant_sys.locks) > 0
        has_deriv = (
            self._used_deriv
            or any(p.qty != 0 for p in self.eng.derivatives.futures.values())
            or len(self.eng.derivatives.options) > 0
            or self.eng.derivatives.repo_balance > 0
            or self.eng.derivatives.bond_balance > 0
            or self.eng.derivatives.margin_loan > 0
            or len(self.eng.derivatives.shorts) > 0
        )

        items = [
            {"id": "q_role", "stage": "第一阶段 · 身份启航", "title": "在身份大厅选择主控角色与资金规模",
             "done": self._switched_role or "q_role" in self.manual_done_quests},
            {"id": "q_first_trade", "stage": "第一阶段 · 身份启航", "title": "完成首笔真实撮合成交（感受防诱骗盘口）",
             "done": has_fill},
            {"id": "q_compliance", "stage": "第二阶段 · 角色合规", "title": f"满足「{self.role_meta()['short']}」全部风控红线零违约",
             "done": comp_clean and (has_fill or self.role_id != "public_fund")},
            {"id": "q_tool", "stage": "第二阶段 · 角色合规", "title": "启用任意一项放大或降波工具（期货/期权/两融/逆回购/ETF篮子）",
             "done": has_deriv},
            {"id": "q_quant", "stage": "第二阶段 · 角色合规", "title": "体验四段式量化策略或锁股状态机",
             "done": quant_running or has_lock},
            {"id": "q_multimkt", "stage": "第三阶段 · 跨市场进阶", "title": "完成一笔美股 T+0 或北交所 30cm 交易",
             "done": has_us or has_bse},
            {"id": "q_dayclose", "stage": "第三阶段 · 跨市场进阶", "title": "完整经历一个交易日收盘并查看每日复盘体检报告",
             "done": len(self.debriefs) > 0},
        ]
        return items

    # ------------------------------------------------------------------ Step & End-of-Day Debrief
    def step(self, dt: float) -> None:
        if self.role_id == "market_maker":
            self.mm_desk.step(dt)

    def end_of_day(self, deriv_res: dict[str, Any], fund_res: dict[str, Any]) -> dict[str, Any]:
        comp = self.compliance_snapshot()
        score = 85
        score -= comp["breach_count"] * 15
        if self.eng.regulator.level_of("U") >= 0:
            score -= (self.eng.regulator.level_of("U") + 1) * 12
        if fund_res.get("dd_pct", 0) > 5.0:
            score -= 10
        score = max(10, min(100, score))

        grade = "S" if score >= 92 else ("A" if score >= 80 else ("B" if score >= 68 else ("C" if score >= 50 else "D")))
        bc = comp["breach_count"]
        comp_txt = "全部红线达标" if bc == 0 else f"存在 {bc} 项红线违约/预警"
        summary_lines = [
            f"今日净值 {fund_res.get('nav', 1.0):.4f}（回撤 {fund_res.get('dd_pct', 0):.2f}%），同类分位前 {self.eng.funding.peer_rank_pct:.0f}%。",
            f"合规体检：{comp_txt}。",
        ]
        if deriv_res.get("yield", 0) > 0 or deriv_res.get("interest", 0) > 0:
            summary_lines.append(
                f"工具损益：逆回购/债券/出借收益 +¥{deriv_res.get('yield', 0):,.0f}，融资融券息费 -¥{deriv_res.get('interest', 0):,.0f}。"
            )
        if fund_res.get("daily_cost", 0) > 0:
            summary_lines.append(f"主力配资/过桥日息支出 -¥{fund_res['daily_cost']:,.0f}。")
        if fund_res.get("net_lp_flow", 0) != 0:
            fl = fund_res["net_lp_flow"]
            summary_lines.append(f"LP 资金申赎：{'净申购 +' if fl > 0 else '净赎回 '}¥{fl:,.0f}。")

        card = {
            "day": self.eng.day_index + 1, "date": self.eng.date,
            "role_name": self.role_meta()["name"],
            "score": score, "grade": grade,
            "nav": fund_res.get("nav", 1.0), "dd_pct": fund_res.get("dd_pct", 0.0),
            "breach_count": comp["breach_count"],
            "fills_today": sum(1 for f in self.eng.user_fills if f["date"] == self.eng.date),
            "lines": summary_lines,
        }
        self.debriefs.append(card)
        if len(self.debriefs) > 30:
            del self.debriefs[0]
        self.mm_desk.reset_day()
        return card

    def workbench_snapshot(self, active_symbol: Optional[str] = None) -> dict[str, Any]:
        return {
            "role": {
                "id": self.role_id,
                "name": self.role_meta()["name"],
                "short": self.role_meta()["short"],
                "badge": self.role_meta()["badge"],
                "tagline": self.role_meta()["tagline"],
                "accent": self.role_meta()["accent"],
                "tier": self.tier_index,
                "tier_info": self.tier_meta(),
                "public_fund_style": self.public_fund_style,
                "unlocked_tools": self.unlocked_tools(),
                "redlines": self.role_meta()["redlines"],
            },
            "roles_catalog": list(ROLES.values()),
            "tools_catalog": TOOLS_META,
            "compliance": self.compliance_snapshot(),
            "derivatives": self.eng.derivatives.snapshot(),
            "funding": self.eng.funding.snapshot(),
            "quant": self.eng.quant_sys.snapshot(),
            "market_maker": self.mm_desk.snapshot(),
            "guidance": {
                "enabled": self.guide_enabled,
                "tips": self.assistant_tips(active_symbol),
                "quests": self.quests(),
                "glossary": GLOSSARY,
                "debriefs": list(reversed(self.debriefs[-10:])),
            },
        }
