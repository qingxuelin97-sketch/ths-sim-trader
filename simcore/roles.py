"""6 Master-Control Roles × 3 Capital Tiers × Compliance Redlines, Market Maker Desk,
and 3-Layer Beginner Guidance System (Contextual Assistant + Interactive Quests + Debrief + Glossary).

100% pure Python stdlib for both FastAPI and Pyodide browser execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .regulation import TIER_CN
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
        "tagline": "股票基金仓位≥80%、双十、5%现金或一年内国债（运作管理办法）；熊市不能空仓，用股指期货套保",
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
            "股票基金：80% 以上基金资产投资于股票（运作管理办法第三十条）；偏股混合 60% 为合同约定",
            "双十：单只基金持有一家公司证券 ≤ 基金净值 10%；同一管理人全部基金持有 ≤ 该证券 10%（第三十二条）",
            "开放式基金保持 ≥ 基金净值 5% 的现金或一年内政府债券（第二十八条，逆回购不计入）",
            "同一管理人全部开放式基金持有一家公司流通股 ≤ 15%（流动性风险管理规定第十五条）",
            "不投 ST：基金合同/公司投资禁止池（合同约定，非法规）；美股仅限 QDII",
        ],
    },
    "etf_manager": {
        "id": "etf_manager",
        "name": "ETF 指数基金管理员",
        "short": "ETF 管理员",
        "badge": "被动·指数",
        "tagline": "盯住合同约定的跟踪偏离/误差目标；涨停、停牌买不进时用 PCF 现金替代与股指期货补敞口",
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
            "日均跟踪偏离度 ≤ 0.2%、年化跟踪误差 ≤ 2%：基金合同目标（不是交易所红线），超出影响申赎与评价",
            "PCF 逐只标注禁止/允许/必须现金替代；停牌、涨停买不到可现金替代（交易所 ETF 业务细则）",
            "完全复制指数的基金不受单只 10% 限制（运作管理办法第三十二条第二款）",
        ],
    },
    "quant_manager": {
        "id": "quant_manager",
        "name": "系统化量化管理员",
        "short": "量化管理员",
        "badge": "算法·量化",
        "tagline": "先报告再程序化交易；每秒 300 笔或每日 2 万笔即认定高频（2025 实施细则）；四段式策略状态机",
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
            "程序化交易须先向券商报告账户、资金、策略类型、软件（程序化交易管理规定 2024）",
            "单账户每秒申报+撤单 ≥300 笔或单日 ≥20,000 笔认定高频交易，适用差异化监管与收费（2025 实施细则）",
            "四类程序化异常：瞬时申报速率异常、频繁瞬时撤单、频繁拉抬打压、短时间大额成交",
        ],
    },
    "private_hedge": {
        "id": "private_hedge",
        "name": "多空对冲私募经理",
        "short": "对冲私募",
        "badge": "私募·绝对收益",
        "tagline": "两融（保证金 80%、维保常见 130%）、股指期货与期权对冲；合同预警/清盘线，冲击高水位业绩报酬",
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
            "预警线 0.85 / 清盘线 0.75：私募合同约定（常见 0.8–0.9 / 0.7–0.8），非法规",
            "融资保证金最低比例 80%（2026-11-30 起）；维持担保比例由券商约定，常见 130%",
            "融券：限售股不得出借、转融券 2024-07 起暂停；股指期货 IF/IH 300 元/点、IC/IM 200 元/点",
            "高水位以上提取 20% 业绩报酬（合同约定）",
        ],
    },
    "main_force": {
        "id": "main_force",
        "name": "主力 / 游资操盘手",
        "short": "主力/游资",
        "badge": "博弈·主力",
        "tagline": "举牌 5% 与短线交易、龙虎榜公开席位、异常波动/严重异常波动、账户异常交易监控；配资违法风险自担",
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
            "持股达 5% 举牌：3 日内公告且不得买卖；每触及 5% 刻度同样停买卖；5% 以上每触及 1% 次日公告（证券法第六十三条）",
            "持股 5% 以上 6 个月内反向交易，收益归公司（第四十四条）；个人账户先于本人管理的产品交易按老鼠仓查（第五十四条）",
            "3 日偏离值 ±20%（双创 ±30%）异常波动；10 日 +100% 等严重异常波动 → 核查公告/停牌核查/关注函",
            "虚假申报、拉抬打压、维持涨跌停、对倒 → 警示、重点监控、限制交易（异常交易监控细则）",
            "场外配资合同无效、出借账户违法（证券法第五十八条）：配资与过桥仅供体验风险",
        ],
    },
    "market_maker": {
        "id": "market_maker",
        "name": "持牌做市商交易台",
        "short": "做市商",
        "badge": "流动性·做市",
        "tagline": "只在科创板/北交所做市股票上有义务：价差 1.5%/2%/3%、单边 ≥10 万元、连续竞价参与率 ≥60%（上交所指南）",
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
            "做市义务仅限科创板、北交所做市股票（主板、创业板无做市商制度）",
            "最大买卖价差：高/中/低类 1.5%/2%/3%；单边累计报价 ≥10 万元才算有效报价（上交所指南第 8 号 表1）",
            "连续竞价参与率 ≥60%，开盘/收盘集合竞价参与率各 ≥80%；涨跌停时可单边报价",
            "月度评价 A/B/C/D（价差率 + 参与率）；单只做市股票持股不超过总股本 5%",
        ],
    },
}

TOOLS_META: dict[str, dict[str, str]] = {
    "spot_cn":       {"name": "A股/北证现货", "cat": "现货", "desc": "沪深主板、创业板、科创板、北交所30cm、ST 全板交易"},
    "spot_us":       {"name": "美股 T+0 现货", "cat": "现货", "desc": "1股起买、T+0日内回转、无涨跌停（LULD 价格带 5%/10% + 5 分钟暂停；标普跌 7/13/20% 熔断）"},
    "repo_bond":     {"name": "逆回购 & 债券底仓", "cat": "降波", "desc": "国债逆回购(年化2.4%计入流动性)与高评级债基(年化3.8%降波)"},
    "cb_sleeve":     {"name": "可转债仓位", "cat": "降波", "desc": "下有债底保护、上享约65%正股弹性的进可攻退可守工具"},
    "index_futures": {"name": "股指期货 (IF/IC/IM/ES)", "cat": "对冲/放大", "desc": "做空对冲大盘Beta波动，或做多贴水替代现货补仓"},
    "options":       {"name": "黑天鹅期权 (BS定价)", "cat": "对冲/放大", "desc": "买入看跌期权锁死黑天鹅下行，或卖出备兑看涨增厚权利金"},
    "margin_short":  {"name": "融资融券两融", "cat": "放大/做空", "desc": "融资保证金最低比例80%（2026-11-30起），维持担保比例常见130%（券商约定），年化约6.8%；融券做空"},
    "block_trade":   {"name": "大宗交易通道", "cat": "大资金", "desc": "≥200万单笔折价3.5%~4.5%建仓/减持，零盘口冲击"},
    "sec_lending":   {"name": "转融通出借", "cat": "增厚", "desc": "出借底仓股票赚取年化2.8%无风险券息，可随时召回"},
    "etf_basket":    {"name": "ETF 篮子 & PCF替代", "cat": "ETF", "desc": "一键按成分权重配仓，涨停/停牌股自动切入期货替代"},
    "quant_engine":  {"name": "四段式量化引擎", "cat": "量化", "desc": "自动化选股买入、止盈止损、盈利/风险锁股、策略衰减离场"},
    "peizi_bridge":  {"name": "场外配资 & 过桥", "cat": "主力杠杆", "desc": "场外配资违法（合同无效、出借账户违法），仅供体验：日息、预警/平仓线、到期罚息"},
}

GLOSSARY: list[dict[str, str]] = [
    {"term": "虚假申报 / 诱多假墙", "cat": "微观结构",
     "explain": "在买一/买二挂出巨大买单制造支撑假象但不愿真实成交。本引擎对挂单按存活时长与真实成交确认打折，未吃进的孤立假墙不会抬升价格，还会被量化反向收割并招致散户免疫。"},
    {"term": "四时段盘面节律", "cat": "交易节律",
     "explain": "真实市场并非全天匀速！开盘(9:30-10:30)与尾盘(14:00-14:57)盯盘率高、博弈剧烈；午盘(11:00-14:00)大量资金离场休息，缩量分化，此时强行拉升极易无人接盘。"},
    {"term": "异常波动与严重异常波动", "cat": "监管规则",
     "explain": "连续3个交易日收盘价偏离值累计±20%（主板）/±30%（双创）为异常波动：公司公告、交易所公布3日龙虎榜；10个交易日偏离+100%/−50%、30日+200%/−70%（主板另含10日内3次同向异常波动）为严重异常波动：公司须披露核查公告，无法披露的停牌核查，交易所可发关注函、对该股重点监控。暂停融资买入只看融资余额是否达到流通市值25%。"},
    {"term": "举牌与短线交易", "cat": "监管规则",
     "explain": "本人及一致行动人合计持股达到5%：3日内报告公告，期间不得买卖；之后每触及5%刻度同样停止买卖至公告后3日；5%以上每触及1%刻度次日公告。持股5%以上6个月内买入又卖出（或卖出又买入），收益归公司。"},
    {"term": "关联账户", "cat": "监管规则",
     "explain": "同一个人控制的多个账户被视为一个投资者：异常交易、ST股50万股买入上限、举牌持股都合并计算；账户之间互相成交算对倒；个人账户抢在自己管理的基金之前买卖，是老鼠仓（利用未公开信息交易）。"},
    {"term": "公募 80% 仓位底线与双十限制", "cat": "合规红线",
     "explain": "股票型公募基金法规要求股票仓位不得低于80%；单只股票市值不得超基金净值10%且持股不超流通股10%。遇熊市不能空仓，需借助股指期货做空、可转债或看跌期权来降波。"},
    {"term": "ETF 跟踪偏离与 PCF 现金替代", "cat": "ETF运作",
     "explain": "ETF 合同通常约定日均跟踪偏离度≤0.2%、年化跟踪误差≤2%（目标，不是交易所红线）。现金留太多会造成上涨跑输(现金拖累)；成分股停牌或涨停买不进时，PCF 可标注允许/必须现金替代，并用股指期货多头临时补足敞口。"},
    {"term": "四段式量化生命周期", "cat": "量化体系",
     "explain": "专业量化包含四环：1)何时买(防假墙+时段过滤)；2)何时卖(止盈/止损/时间止损)；3)何时锁股(涨停强封盈利锁防卖飞，连亏/监控股黑名单锁防接飞刀)；4)何时离场(胜率衰减/回撤/高频红线自动停机)。"},
    {"term": "LP 负债结构与申赎潮", "cat": "资金博弈",
     "explain": "基金经理的钱来自不同出资人(LP)：险资看重合规和低回撤；银行散户基民追涨杀跌，大跌时集中赎回逼你割肉。表现落后端还有上级/投委会绩效问询施压。"},
    {"term": "主力配资流血与过桥到期", "cat": "主力资金",
     "explain": "游资主力常混用自有劣后资金、优先级配资与过桥借款。利息按天扣血——即便重仓股被强制停牌核查也照扣不误！过桥到期没钱还罚息飙升至30%，劣后跌破0.65会被通道强平。"},
    {"term": "北交所 30cm 与美股 T+0", "cat": "多市场规则",
     "explain": "北交所涨跌幅±30%、100股起买超出部分可1股递增；美股 T+0、1股起买、没有涨跌停：个股有 LULD 价格带（Tier 1 ±5%，触及15秒暂停5分钟），标普500跌7%/13%暂停15分钟、跌20%全天休市；2026-06 起取消2.5万美元日内交易门槛。"},
]


# ---------------------------------------------------------------------------
# Market Maker Desk (for market_maker role)
# ---------------------------------------------------------------------------

# 上交所《证券交易业务指南第8号——科创板股票做市》表1/表2/表3 — evidence [STAR-MM-2022]
MM_CLASS_SPREAD = {"高": 0.015, "中": 0.02, "低": 0.03}
MM_MIN_QUOTE_AMT = 100_000.0
MM_CONT_PARTICIPATION = 0.60
MM_AUCTION_PARTICIPATION = 0.80
MM_PART_GRADE = {"高": (0.85, 0.80, 0.70), "中": (0.80, 0.70, 0.60), "低": (0.70, 0.60, 0.50)}
MM_GRADE_TABLE = {   # [参与率档][价差率档] → 评级（0 优秀 1 良好 2 合格 3 不合格）
    0: "AABD", 1: "ABCD", 2: "BCCD", 3: "DDDD",
}
MM_SAMPLE_SEC = 3.0   # 指南按秒采样；模拟每 3 秒采样一次（ASSUMPTION：降低计算量）
# 北交所《股票做市交易业务细则》（北证公告〔2023〕64号）— evidence [BSE-MM-2023]
BSE_MM_SPREAD_CONT = 0.02       # 连续竞价：2% 或两个最小价格变动单位，取大
BSE_MM_SPREAD_AUCTION = 0.03    # 集合竞价：3% 或两个最小价格变动单位，取大
BSE_MM_MIN_QTY = 1000           # 买卖双向各自累计申报数量不低于 1000 股（第十九条）


def mm_max_spread(m) -> float:
    """Largest bid-ask spread (as a fraction) that still counts as a valid two-sided quote."""
    if m.spec.board == "BSE":
        px = max(0.01, m.last_or_prev() / 100.0)
        return max(BSE_MM_SPREAD_CONT, 0.02 / px)            # 两个最小价位 = 0.02 元
    return MM_CLASS_SPREAD[mm_class(m)]


def mm_class(m) -> str:
    """北交所不分类（统一 2% 价差）。科创板 ASSUMPTION：交易所按近半年日均换手率、成交额、日内波动把科创板股票分高/中/低三类（每年 6 月、12 月公布）；
    此处用日均成交额近似：≥5 亿为高、≥1 亿为中，其余为低。"""
    if m.spec.board == "BSE":
        return "北交所"
    amt = m.spec.adv_shares * m.prev_close / 100.0 * m.fx_rate
    return "高" if amt >= 5e8 else ("中" if amt >= 1e8 else "低")


def mm_eligible(m) -> bool:
    """做市义务只存在于科创板、北交所的做市股票（主板、创业板没有做市商制度）。"""
    return m.spec.board in ("STAR", "BSE")


class MarketMakerDesk:
    """做市台：按上交所科创板做市指南计算有效双边报价、参与率与月度评价（北交所做市规则数值未核实，同口径近似）。"""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.auto_quote: bool = False
        self.symbols: list[str] = ["sh688981", "bj920799"]
        self.half_spread_bps: float = 40.0
        self.quote_value: float = 200_000.0
        self._last_step_t: float = -1e9
        self._last_quote_t: float = -1e9
        self.stats: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []         # daily results (for the monthly evaluation)
        self.rebate_earned: float = 0.0
        self.toxicity_alerts: int = 0
        self.total_checks: int = 0
        self.covered_checks: int = 0

    # -- obligations -------------------------------------------------------------------
    def _st(self, sym: str) -> dict[str, Any]:
        x = self.stats.get(sym)
        if x is None:
            x = {"samples": 0, "valid": 0, "spread_sum": 0.0, "exempt": 0, "open_auction": False,
                 "close_auction": False}
            self.stats[sym] = x
        return x

    def reset_day(self) -> None:
        self.stats = {}
        self.total_checks = 0
        self.covered_checks = 0
        self._last_step_t = -1e9

    def _own_quote(self, m, side: int) -> Optional[int]:
        """Price at which the account's own resting orders reach the minimum quote amount (指南：累加至最小报价金额)."""
        owner = self.eng.user.aid
        levels = sorted(m.book.levels[side].keys(), reverse=(side == BUY))
        acc = 0.0
        bse = m.spec.board == "BSE"
        for p in levels:
            q = m.book.owner_qty_at(side, p, owner)
            if q <= 0:
                continue
            acc += q if bse else q * p / 100.0 * m.fx_rate     # 北交所按股数 ≥1000 股，科创板按金额 ≥10 万元
            if acc >= (BSE_MM_MIN_QTY if bse else MM_MIN_QUOTE_AMT):
                return p
        return None

    def sample(self) -> None:
        ph = R.phase(self.eng.t)
        for s in self.symbols:
            m = self.eng.markets.get(s)
            if m is None or m.suspended or not mm_eligible(m):
                continue
            st = self._st(s)
            owner = self.eng.user.aid
            if ph in ("OPEN_AUCTION", "OPEN_AUCTION_NC"):
                if any(o.owner == owner for o in m.book.orders.values()):
                    st["open_auction"] = True
                continue
            if ph == "CLOSE_AUCTION":
                if any(o.owner == owner for o in m.book.orders.values()):
                    st["close_auction"] = True
                continue
            if ph != "CONTINUOUS":
                continue
            if m.sealed_up() or m.sealed_dn():
                st["exempt"] += 1                     # 涨跌停时可仅单边报价（豁免）
                continue
            st["samples"] += 1
            self.total_checks += 1
            bid = self._own_quote(m, BUY)
            ask = self._own_quote(m, SELL)
            if bid is None or ask is None or bid <= 0:
                continue
            spread = (ask - bid) / ask if m.spec.board == "BSE" else (ask - bid) / bid   # 北交所按卖价计
            max_sp = mm_max_spread(m)
            st["spread_sum"] += min(spread / max_sp, 2.0)
            if spread <= max_sp + 1e-9:
                st["valid"] += 1
                self.covered_checks += 1

    def metrics(self, sym: str) -> dict[str, Any]:
        m = self.eng.markets.get(sym)
        st = self._st(sym)
        cls = mm_class(m) if m is not None else "中"
        max_sp = mm_max_spread(m) if m is not None else MM_CLASS_SPREAD["中"]
        cont = st["valid"] / st["samples"] if st["samples"] else 0.0
        sp_rate = st["spread_sum"] / st["valid"] if st["valid"] else None
        part = 0.05 * (1.0 if st["open_auction"] else 0.0) + 0.05 * (1.0 if st["close_auction"] else 0.0) + 0.90 * cont
        g_part = MM_PART_GRADE.get(cls, MM_PART_GRADE["中"])     # 北交所评价细则未读到：按科创板中类近似
        pi = 0 if part >= g_part[0] else 1 if part >= g_part[1] else 2 if part >= g_part[2] else 3
        si = 3 if sp_rate is None else (0 if sp_rate <= 0.6 else 1 if sp_rate <= 0.8 else 2 if sp_rate <= 1.0 else 3)
        return {"symbol": sym, "class": cls, "max_spread_pct": round(max_sp * 100, 2),
                "min_quote_amt": MM_MIN_QUOTE_AMT, "min_quote_qty": BSE_MM_MIN_QTY if cls == "北交所" else None,
                "cont_participation": round(cont, 4),
                "open_auction": st["open_auction"], "close_auction": st["close_auction"],
                "weighted_participation": round(part, 4), "spread_rate": None if sp_rate is None else round(sp_rate, 3),
                "samples": st["samples"], "exempt_samples": st["exempt"],
                "grade": MM_GRADE_TABLE[pi][si],
                "meets_daily": cont >= MM_CONT_PARTICIPATION}

    def coverage_pct(self) -> float:
        if self.total_checks <= 0:
            return 100.0
        return round(self.covered_checks / self.total_checks * 100.0, 1)

    # -- quoting helper ----------------------------------------------------------------
    def step(self, dt: float) -> None:
        t = self.eng.t
        if t - self._last_step_t >= MM_SAMPLE_SEC:
            self._last_step_t = t
            self.sample()
        if not self.auto_quote or R.phase(t) not in ("CONTINUOUS", "OPEN_AUCTION", "CLOSE_AUCTION"):
            return
        if t - self._last_quote_t < 20.0:
            return
        self._last_quote_t = t
        for s in self.symbols:
            m = self.eng.markets.get(s)
            if m is None or m.suspended:
                continue
            for o in list(self.eng.user_orders.values()):
                if o["symbol"] == s and o["status"] in ("已报", "部成") and R.phase(t) == "CONTINUOUS":
                    self.eng.cancel_order(o["oid"])
            mid_c = m.mid_c()
            tox = abs(m.spoof_pressure())
            if tox > 0.35:
                self.toxicity_alerts += 1
            max_sp = mm_max_spread(m) if mm_eligible(m) else 0.02
            # half-spread within the obligation; widen (still inside the cap) when flow is toxic
            half = min(max_sp * 0.45, self.half_spread_bps / 10000.0 * (1.6 if tox > 0.35 else 1.0))
            delta_c = max(1, int(round(mid_c * half)))
            bid_c = max(m.dn, int(mid_c - delta_c))
            ask_c = min(m.up, int(mid_c + delta_c))
            px_cny = (mid_c / 100.0) * m.fx_rate
            val = max(self.quote_value, MM_MIN_QUOTE_AMT * 1.1)
            raw_q = val / max(0.01, px_cny)
            q = max(1, int(raw_q)) if m.is_us else max(100, int(raw_q // 100) * 100)
            if m.spec.board == "STAR" and q < 200:
                q = 200
            self.eng.place_order(s, "BUY", "LIMIT", bid_c / 100.0, q)
            h = self.eng.user.h(s)
            if h.sellable >= q:
                self.eng.place_order(s, "SELL", "LIMIT", ask_c / 100.0, q)

    def on_user_fill(self, symbol: str, amt_cny: float) -> None:
        if symbol in self.symbols and self.eng.role_mgr.role_id == "market_maker":
            reb = amt_cny * 0.00015          # ASSUMPTION：做市成交的经手费优惠/返还（以交易所做市商收费安排为准）
            self.rebate_earned += reb
            self.eng.user.post_cash(reb, "做市返还")

    def end_of_day(self) -> None:
        day = {"date": self.eng.date, "items": [self.metrics(s) for s in self.symbols if s in self.eng.markets]}
        self.history.append(day)
        if len(self.history) > 22:
            del self.history[0]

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
            met = self.metrics(s) if mm_eligible(m) else None
            items.append({
                "symbol": s, "name": m.spec.name, "board": m.spec.board, "price": round(m.last_or_prev() / 100.0, 2),
                "pos_shares": h.total, "pos_val": round(val, 0),
                "toxicity": round(abs(m.spoof_pressure()) * 100.0, 1),
                "obligation": met, "eligible": mm_eligible(m),
            })
        return {
            "auto_quote": self.auto_quote,
            "half_spread_bps": self.half_spread_bps,
            "coverage_pct": self.coverage_pct(),
            "target_coverage_pct": MM_CONT_PARTICIPATION * 100,
            "rebate_earned": round(self.rebate_earned, 2),
            "toxicity_alerts": self.toxicity_alerts,
            "net_pos_cny": round(net_pos_cny, 0),
            "symbols": items,
            "rules": {"source": "上交所证券交易业务指南第8号——科创板股票做市（2022-07）",
                      "class_spread_pct": {k: v * 100 for k, v in MM_CLASS_SPREAD.items()},
                      "min_quote_amt": MM_MIN_QUOTE_AMT, "cont_participation": MM_CONT_PARTICIPATION,
                      "auction_participation": MM_AUCTION_PARTICIPATION},
            "history": self.history[-5:],
        }


# ---------------------------------------------------------------------------
# Role Manager + Compliance Engine + 3-Layer Guidance + Daily Debrief
# ---------------------------------------------------------------------------

class RoleManager:
    """Role logic for ONE role account (eng is that account's EngineView)."""

    def __init__(self, eng: "SimEngine", role_id: str = "main_force", tier: int = 0) -> None:
        self.eng = eng
        self.role_id: str = role_id
        self.tier_index: int = int(tier)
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

    def open_account(self, quick_deploy: bool = False) -> None:
        """Set up a freshly opened role account (its cash is already in place)."""
        cap = self.eng.user.cash
        self._switched_role = True
        self.eng.funding.configure_for_role(self.role_id, cap)
        self.mm_desk.reset_day()
        self.mm_desk.auto_quote = False
        self.mm_desk.quote_value = max(100_000.0, cap * 0.008)
        u = self.eng.user
        # 做市商：做市需要库存，开户时按现价配置底仓（科创板做市标的）
        if self.role_id == "market_maker":
            for s in self.mm_desk.symbols:
                m = self.eng.markets.get(s) or self.eng.ensure_l1(s)
                if not m:
                    continue
                px_cny = (m.last_or_prev() / 100.0) * m.fx_rate
                alloc = cap * 0.12
                q = max(1, int(alloc / max(0.01, px_cny))) if m.is_us else max(200, int(alloc / max(0.01, px_cny) // 100) * 100)
                cost = q * px_cny
                if u.free_cash > cost:
                    u.post_cash(-cost, "做市底仓", s, q)
                    h = u.h(s)
                    h.old = q
                    h.bought_today = q
                    h.net_cash_today = -cost
                    h.cost = cost
        if quick_deploy and self.role_id in ("public_fund", "etf_manager"):
            if self.role_id == "etf_manager":
                self._seed_basket_holdings("ETF_HS300", 0.94, max_single=0.25)
            else:
                self._seed_basket_holdings("ETF_HS300", 0.84, max_single=0.092)
                self.eng.derivatives.allocate_sleeve("repo", cap * 0.08)

    def _seed_basket_holdings(self, etf_code: str, invest_ratio: float, max_single: float = 0.25) -> None:
        from .derivatives import ETF_BASKETS
        b = ETF_BASKETS.get(etf_code)
        if not b:
            return
        u = self.eng.user
        total_cap = u.cash
        # holdings are always fully simulated: promote the basket (a fund needs ≥ 9 names to hold 80% in
        # stocks under the 10% single-stock limit, so the few default stocks of the web build are not enough)
        for s in b["weights"]:
            if s not in self.eng.markets:
                self.eng.ensure_l1(s)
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
                u.post_cash(-cost, "快速建仓", s, q)
                h = u.h(s)
                h.old = q
                h.bought_today = q
                h.net_cash_today = -cost
                h.cost = cost

    # ------------------------------------------------------------------ Compliance Engine
    def compliance_snapshot(self) -> dict[str, Any]:
        """The role's own rules (from the rule card), with live values and status."""
        from . import rulecards as RC
        prof = self.eng._prof
        eq = max(1.0, self.eng.derivatives.total_net_equity())
        u = self.eng.user
        stock_mv = sum(h.total * (self.eng.markets[s].last_or_prev() / 100.0) * self.eng.markets[s].fx_rate
                       for s, h in u.holdings.items() if h.total > 0 and s in self.eng.markets)
        items = RC.role_items(self.eng, prof, None) + RC.person_items(self.eng, prof)
        checks = [{"key": x["key"], "label": x["title"], "value": x["value"] or "-", "status": x["status"],
                   "hint": x["rule"], "source": x["source"], "kind": x["kind"], "limit": x["limit"],
                   "usage": x["usage"], "note": x["note"]}
                  for x in items if x["status"] != "info" or x["value"]]
        breach = sum(1 for c in checks if c["status"] == "breach")
        style_drift = any(c["key"] == "no_st" and c["status"] == "breach" for c in checks)
        return {
            "role_id": self.role_id, "tier": self.tier_index,
            "breach_count": breach, "style_drift": style_drift,
            "checks": checks,
            "stock_pct": round(stock_mv / eq * 100.0, 1),
            "liq_pct": round(u.free_cash / eq * 100.0, 1),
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
                    "title": f"{m.spec.name} 处于{TIER_CN.get(tier, '监管关注')}状态",
                    "body": "严重异常波动的股票随时可能收到关注函或被停牌核查，重仓配资账户务必留足逃生余量。",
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
        if self.role_id == "market_maker":
            self.mm_desk.end_of_day()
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
