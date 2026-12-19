"""One person, six role accounts.

Each role (主力/游资, 公募, ETF, 量化, 对冲私募, 做市商) gets its own account the
first time it is opened: own cash, holdings, orders, fills and its own tool
desks (衍生品、资金压力、量化引擎、做市台).  Switching role only changes which
account the terminal shows; the other accounts keep their positions and resting
orders, and keep trading in the same market.

All six accounts belong to the same natural person, so the exchange treats them
as 关联账户 (accounts under common control): surveillance, the ST daily buy cap,
5% 举牌 and short-swing (短线交易) checks add them up — see regulation.py.
"""
from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, Any, Optional

from .accounts import Account
from .statement import Statement

if TYPE_CHECKING:
    from .engine import SimEngine

# account id (order owner) of each role; every id starts with "U" (本人)
ROLE_OWNER: dict[str, str] = {
    "main_force": "U.MF",
    "public_fund": "U.PF",
    "etf_manager": "U.ETF",
    "quant_manager": "U.QT",
    "private_hedge": "U.HF",
    "market_maker": "U.MM",
}
OWNER_ROLE: dict[str, str] = {v: k for k, v in ROLE_OWNER.items()}

# whose money the account manages: 个人自有资金 / 他人资金（产品）/ 券商自营
ACCOUNT_KIND: dict[str, tuple[str, str]] = {
    "main_force": ("personal", "个人证券账户（自有资金＋场外配资）"),
    "public_fund": ("product", "公募基金产品账户（基金份额持有人的钱）"),
    "etf_manager": ("product", "ETF 基金产品账户（基金份额持有人的钱）"),
    "quant_manager": ("product", "私募量化产品账户（投资者的钱）"),
    "private_hedge": ("product", "私募对冲产品账户（投资者的钱）"),
    "market_maker": ("proprietary", "证券公司做市专用账户（自营资金）"),
}

PERSON = "U"


def is_user(owner: str) -> bool:
    return owner[:1] == "U"


def person_of(owner: str) -> str:
    """关联账户合并：本人名下所有身份账户归到同一个投资者。"""
    return PERSON if owner[:1] == "U" else owner


def role_of(owner: str) -> Optional[str]:
    return OWNER_ROLE.get(owner)


_PROFILE_MAP = {
    "user": "account", "user_orders": "orders", "user_fills": "fills", "user_events": "events",
    "user_preopen": "preopen", "user_initial": "initial", "derivatives": "derivatives",
    "funding": "funding", "quant_sys": "quant_sys", "role_mgr": "role",
}


class EngineView:
    """The engine as seen by one role account: `user`, orders, desks … resolve
    to that account; everything else (markets, clock, regulator) is shared."""

    __slots__ = ("_eng", "_prof")

    def __init__(self, eng: "SimEngine", prof: "Profile") -> None:
        object.__setattr__(self, "_eng", eng)
        object.__setattr__(self, "_prof", prof)

    def __getattr__(self, name: str) -> Any:
        pn = _PROFILE_MAP.get(name)
        if pn is not None:
            return getattr(self._prof, pn)
        return getattr(self._eng, name)

    def __setattr__(self, name: str, value: Any) -> None:
        pn = _PROFILE_MAP.get(name)
        if pn is not None:
            setattr(self._prof, pn, value)
        else:
            setattr(self._eng, name, value)

    def place_order(self, symbol: str, side: str, otype: str, price: Optional[float], qty: int,
                    *, strategy: Optional[str] = None) -> dict:
        return self._eng.place_order(symbol, side, otype, price, qty, role=self._prof.role_id, strategy=strategy)

    def cancel_order(self, oid: int) -> dict:
        return self._eng.cancel_order(oid, role=self._prof.role_id)


class Profile:
    """One role account with its own desks."""

    career = None        # CareerSystem; class default also covers older checkpoints
    exercise = None
    exercise_seq = 0
    exercise_history = None
    alert_rules = None
    alert_seq = 0
    alert_history = None
    audit_log = None     # 审计日志：委托、撤单、成交、拒单、风控、监管、强平……（按时间顺序，只追加）
    audit_seq = 0
    guard = None         # 账户熔断与紧急停止（riskguard.RiskGuard）

    def __init__(self, eng: "SimEngine", role_id: str, tier: int, capital: float) -> None:
        from .derivatives import DerivativesDesk
        from .funding import FundingPressureSystem
        from .quant_sys import QuantStrategySystem
        from .roles import RoleManager

        self.eng = eng
        self.role_id = role_id
        self.owner = ROLE_OWNER[role_id]
        self.kind, self.kind_cn = ACCOUNT_KIND[role_id]
        self.tier = int(tier)
        self.statement = Statement(eng, float(capital))
        self.account = Account(self.owner, "U", float(capital), statement=self.statement)
        self.initial = float(capital)
        self.orders: dict[int, dict[str, Any]] = {}
        self.fills: list[dict[str, Any]] = []
        self.events: deque = deque(maxlen=200)
        self.preopen: list[tuple] = []
        self.opened_day = eng.day_index
        self.opened_date = eng.date
        self.view = EngineView(eng, self)
        self.derivatives = DerivativesDesk(self.view)
        self.funding = FundingPressureSystem(self.view)
        self.quant_sys = QuantStrategySystem(self.view)
        self.role = RoleManager(self.view, role_id=role_id, tier=self.tier)
        self.prog_reported = False          # 程序化交易报告（量化身份启动策略前须报告）
        from .algos import AlgoBook
        self.algos = AlgoBook(eng, self)     # 条件单与算法单（每个身份账户各一本）
        from .career import CareerSystem
        self.career = CareerSystem(eng, self)  # 机构考核、季度目标、成就称号、随机事件

    def audit(self, kind: str, summary: str, symbol: str = "", oid: Optional[int] = None,
              level: str = "信息") -> None:
        """Append one audit event (kept per account, newest last, 5000 at most)."""
        from . import rules as R
        if self.audit_log is None:
            self.audit_log = deque(maxlen=5000)
        self.audit_seq += 1
        self.audit_log.append({"id": self.audit_seq, "date": self.eng.date, "time": R.clock_str(self.eng.t),
                               "level": level, "kind": kind, "symbol": symbol, "oid": oid, "summary": summary})

    def get_guard(self):
        if self.guard is None:
            from .riskguard import RiskGuard
            self.guard = RiskGuard(self.eng, self)
        return self.guard

    def get_career(self) -> "CareerSystem":
        if self.career is None:
            from .career import CareerSystem
            self.career = CareerSystem(self.eng, self)
        return self.career

    # -- summary for the role switcher -------------------------------------------------
    def needs_quotes(self, symbol: str) -> bool:
        if self.alert_rules and any(r["active"] and r["symbol"] == symbol and r["metric"].startswith("OBI")
                                    for r in self.alert_rules.values()):
            return True
        return (symbol in self.algos.active_symbols() or symbol in self.derivatives.shorts or
                any(op.underlying == symbol for op in self.derivatives.options.values()))

    def equity(self) -> float:
        return float(self.funding.main_force_own_equity())

    def summary(self) -> dict[str, Any]:
        from .roles import ROLES
        meta = ROLES[self.role_id]
        tier = meta["tiers"][max(0, min(len(meta["tiers"]) - 1, self.tier))]
        eq = self.equity()
        n_pos = sum(1 for h in self.account.holdings.values() if h.total > 0)
        live = sum(1 for o in self.orders.values() if o["status"] in ("已报", "部成", "暂存"))
        return {
            "role_id": self.role_id, "name": meta["name"], "short": meta["short"], "owner": self.owner,
            "kind": self.kind, "kind_cn": self.kind_cn, "tier": self.tier, "tier_name": tier["name"],
            "initial": round(self.statement.basis, 2), "equity": round(eq, 2),
            "pnl": round(self.statement.profit(eq), 2), "positions": n_pos, "live_orders": live,
            "opened_date": self.opened_date,
        }
