"""Control of a listed company (游戏化): after a 举牌, the contest at the shareholders' meeting and on
the board.

Rules, from the verified texts:
* 公司法（2023年修订）第一百一十三条: a shareholder or group with 10% or more may request an
  extraordinary meeting, which must then be held within two months.
* 第一百一十四条: the board and the supervisory board decide within 10 days of the request and answer in
  writing; if neither convenes, holders of 10% or more for 90 consecutive days may convene and chair it.
* 第一百一十五条: notice 20 days before an annual meeting, 15 days before an extraordinary one; holders of
  1% or more may table a temporary proposal 10 days before the meeting; the company may not raise that 1%.
* 第一百一十六条: ordinary resolutions need more than half of the votes present; amending the articles,
  changing the capital, merging or dissolving need two thirds.
* 第一百一十七条: cumulative voting gives each share as many votes as there are seats to fill.
* 证券法（2019年修订）第六十三条第四款: shares bought in breach of the 5% / 5%-step halts carry no vote for
  36 months (the excess part).  第七十五条: after an acquisition the acquirer may not transfer the shares for
  18 months.  第九十条: holders of 1% or more may publicly solicit proxies; paid solicitation is prohibited.
* 上市公司收购管理办法: 第二十四条 above 30% through exchange trading only by tender offer; 第二十五条 an
  offer covers at least 5%; 第三十五条 the price is not below the highest price paid in the 6 months before
  the offer announcement; 第三十七条 the offer runs 30–60 days; 第八十四条 control includes deciding the
  election of more than half of the board, more than 30% of the votes, or 50% of the shares.
* 上市公司治理准则（2025，2026-01-01施行）第十七条: cumulative voting is required when a holder group has 30% or
  more and two or more non-independent directors are elected, or when two or more independent directors are.

Game design (ASSUMPTION, shown as such in the UI): a 9-seat board (6 non-independent, 3 independent), the
date of the annual meeting, turnout, how other large holders and retail vote, the incumbent's defences,
the solicitation fee, and that tendered shares come from the free float outside the modelled holders.
"""
from __future__ import annotations

import datetime as _dt
import math
import random
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R

if TYPE_CHECKING:
    from .engine import SimEngine
    from .profiles import Profile

PROPOSAL_PCT = 0.01
EGM_PCT = 0.10
SOLICIT_PCT = 0.01
OFFER_PCT = 0.30
OFFER_MIN = 0.05
NOTICE_ANNUAL = 20
NOTICE_EGM = 15
PROPOSAL_LEAD = 10
REPLY_DAYS = 10
SELF_CONVENE_DAYS = 90
FREEZE_MONTHS = 36
LOCK_MONTHS = 18
OFFER_DAYS = 30
BOARD_NON = 6                  # ASSUMPTION
BOARD_IND = 3                  # ASSUMPTION
TURNOUT_RETAIL = 0.12          # ASSUMPTION: share of retail-held shares voting at a meeting
TURNOUT_INST = 0.70            # ASSUMPTION
INST_WITH_INCUMBENT = 0.55     # ASSUMPTION: chance a large outside holder sides with the incumbent

BASIS = {
    "proposal": "公司法第一百一十五条：持股1%以上可在会议召开10日前提出临时提案",
    "solicit": "证券法第九十条：持股1%以上可公开征集股东权利，禁止有偿征集",
    "stake5": "证券法第六十三条：持股5%起每增减5%停止买卖并公告",
    "egm": "公司法第一百一十三、一百一十四条：持股10%以上可请求召开临时股东会，董事会、监事会10日内答复",
    "self": "公司法第一百一十四条：董事会、监事会都不召集的，连续90日以上持股10%以上可自行召集",
    "offer": "上市公司收购管理办法第二十四条：持股达30%后继续增持须发出要约",
    "lock": "证券法第七十五条：收购完成后18个月内不得转让",
    "freeze": "证券法第六十三条第四款：违规买入的超比例部分36个月内不得行使表决权",
    "cumulative": "上市公司治理准则（2025）第十七条：30%以上股东选举两名以上非独立董事、或选举两名以上独立董事，应采用累积投票制",
    "control": "上市公司收购管理办法第八十四条：能决定董事会半数以上成员选任，即拥有控制权",
}


def _d(s: str) -> _dt.date:
    return _dt.date.fromisoformat(s)


def _add_days(s: str, n: int) -> str:
    return (_d(s) + _dt.timedelta(days=n)).isoformat()


def _add_months(s: str, n: int) -> str:
    d = _d(s)
    y, mth = divmod(d.month - 1 + n, 12)
    y += d.year
    mth += 1
    day = min(d.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28, 31, 30, 31, 30,
                      31, 31, 30, 31, 30, 31][mth - 1])
    return _dt.date(y, mth, day).isoformat()


def _trading_on_or_after(s: str) -> str:
    d = _d(s)
    while d.weekday() >= 5:            # the simulator's calendar skips weekends only
        d += _dt.timedelta(days=1)
    return d.isoformat()


class ControlBook:
    """Companies in which the person holds 1% or more, their meetings, boards and offers."""

    def __init__(self, eng: "SimEngine") -> None:
        self.eng = eng
        self.rng = random.Random((int(getattr(eng, "seed", 0)) * 104729 + 31) & 0xFFFFFFFF)
        self.companies: dict[str, dict[str, Any]] = {}
        self.buys: dict[str, list[list]] = {}         # sym -> [[date, price CNY]] of the person's buys
        self._seq = 0

    # ------------------------------------------------------------------ stakes and votes
    def total(self, sym: str) -> float:
        return max(1.0, float(self.eng.total_shares(sym)))

    def holding(self, sym: str) -> int:
        return int(self.eng.person_holding(sym))

    def pct(self, sym: str) -> float:
        return self.holding(sym) / self.total(sym)

    def frozen(self, sym: str) -> int:
        """Shares without a vote: bought during a 举牌 halt within the last 36 months (证券法第六十三条第四款)."""
        st = self.eng.regulator.stakes.get(sym) or {}
        cut = _add_months(self.eng.date, -FREEZE_MONTHS)
        return int(sum(e.get("excess_shares", 0) for e in st.get("events", [])
                       if e.get("side") == "增持" and e.get("date", "") >= cut))

    def votes_user(self, sym: str) -> int:
        return max(0, self.holding(sym) - self.frozen(sym))

    def _insiders(self, sym: str) -> tuple[list[str], int]:
        from .holders import InsiderHolder
        m = self.eng.markets.get(sym)
        names, shares = [], 0
        if m is not None:
            for a in m.agents:
                if isinstance(a, InsiderHolder):
                    names.append(a.name)
                    shares += a.acct.h(sym).total
        if not names:
            tops = ((m.spec.holders if m is not None else None) or {}).get("top_holders") or []
            if tops:
                names, shares = [tops[0]["name"]], int(tops[0]["shares"])
        return names, shares

    def _outsiders(self, sym: str, c: dict[str, Any]) -> list[dict[str, Any]]:
        m = self.eng.markets.get(sym)
        tops = ((m.spec.holders if m is not None else None) or {}).get("top_holders") or []
        skip = set(c["incumbent_names"]) | {a["name"] for a in c["allies"]}
        return [{"name": t["name"], "shares": int(t["shares"])} for t in tops[1:] if t["name"] not in skip]

    # ------------------------------------------------------------------ company records
    def company(self, sym: str, create: bool = True) -> Optional[dict[str, Any]]:
        c = self.companies.get(sym)
        if c is not None or not create:
            return c
        m = self.eng.markets.get(sym) or self.eng.ensure_l1(sym)
        if m is None or m.is_us:
            return None
        names, shares = self._insiders(sym)
        info = m.spec.holders or {}
        rng = self.rng
        y = int(self.eng.date[:4])
        annual = f"{y}-05-20" if self.eng.date < f"{y}-04-20" else f"{y + 1}-05-20"    # ASSUMPTION
        c = {
            "symbol": sym, "name": m.spec.name, "total": self.total(sym),
            "controller": info.get("controller") or (names[0] if names else "原控股股东"),
            "incumbent_names": names, "incumbent_shares": shares, "allies": [],
            "board": {"non": {"incumbent": BOARD_NON, "user": 0}, "ind": {"incumbent": BOARD_IND, "user": 0}},
            "charter_cumulative": rng.random() < 0.5,                                   # ASSUMPTION
            "term_end_year": y + rng.randint(0, 2),                                      # ASSUMPTION
            "annual_date": _trading_on_or_after(annual),
            "meetings": [], "requests": [], "offers": [], "log": [],
            "hold10_since": None, "control": "incumbent", "control_date": None, "lock_until": None,
            "defended": False,
        }
        self.companies[sym] = c
        self._annual(c)
        self._log(c, f"建立股东档案：现任控股股东 {c['controller']}（及一致行动人合计约 {shares / c['total']:.1%}）")
        return c

    def _log(self, c: dict[str, Any], text: str) -> None:
        c["log"].append({"date": self.eng.date, "text": text})
        if len(c["log"]) > 80:
            del c["log"][:-80]

    def _annual(self, c: dict[str, Any]) -> None:
        if any(mt["kind"] == "年度股东会" and mt["status"] == "scheduled" for mt in c["meetings"]):
            return
        renew = int(c["annual_date"][:4]) >= c["term_end_year"]
        self._seq += 1
        agenda = []
        if renew:
            agenda.append({"kind": "renew", "by": "董事会", "label": "董事会换届：选举 6 名非独立董事、3 名独立董事"})
        c["meetings"].append({"id": f"M{self._seq}", "kind": "年度股东会", "convener": "董事会",
                              "notice": _add_days(c["annual_date"], -NOTICE_ANNUAL), "date": c["annual_date"],
                              "agenda": agenda, "status": "scheduled", "solicit": 0.0, "result": None})

    def _meeting(self, c: dict[str, Any], mid: str) -> Optional[dict[str, Any]]:
        return next((mt for mt in c["meetings"] if mt["id"] == mid), None)

    # ------------------------------------------------------------------ order checks (engine hook)
    def check_order(self, prof: "Profile", sym: str, side: str, qty: int) -> Optional[str]:
        m = self.eng.markets.get(sym)
        if m is None or m.is_us or qty <= 0:
            return None
        buy = side.upper() in ("BUY", "B", "买入")
        c = self.companies.get(sym)
        if not buy and c is not None and c.get("lock_until") and self.eng.date < c["lock_until"]:
            return f"{BASIS['lock']}（至 {c['lock_until']}）"
        if buy:
            total = self.total(sym)
            after = (self.holding(sym) + qty) / total
            if after > OFFER_PCT + 1e-12 and not self._offer_open(c):
                room = max(0, int(total * OFFER_PCT) - self.holding(sym))
                return (f"买入后合计持股将达 {after:.2%}：{BASIS['offer']}；集中竞价最多还能买 {room} 股，"
                        f"继续增持请在「董事会与考核 → 控制权」发出要约")
        return None

    def on_fill(self, sym: str, side: str, price_cny: float) -> None:
        if side != "买入":
            return
        rows = self.buys.setdefault(sym, [])
        rows.append([self.eng.date, round(price_cny, 4)])
        cut = _add_months(self.eng.date, -6)
        rows[:] = [r for r in rows if r[0] >= cut][-500:]
        if self.pct(sym) >= PROPOSAL_PCT:
            self.company(sym)

    def max_paid_6m(self, sym: str) -> float:
        cut = _add_months(self.eng.date, -6)
        return max((p for d, p in self.buys.get(sym, []) if d >= cut), default=0.0)

    def _offer_open(self, c: Optional[dict[str, Any]]) -> bool:
        return bool(c) and any(o["status"] == "open" for o in c["offers"])

    # ------------------------------------------------------------------ player actions
    def propose(self, sym: str, mid: str, seats: int) -> dict[str, Any]:
        c = self.company(sym)
        if c is None:
            return {"ok": False, "err": "该股票不能参与"}
        if self.pct(sym) < PROPOSAL_PCT:
            return {"ok": False, "err": f"持股 {self.pct(sym):.2%} 不足 1%：{BASIS['proposal']}"}
        mt = self._meeting(c, mid)
        if mt is None or mt["status"] != "scheduled":
            return {"ok": False, "err": "没有这场待召开的股东会"}
        if (_d(mt["date"]) - _d(self.eng.date)).days < PROPOSAL_LEAD:
            return {"ok": False, "err": f"距会议不足 10 日，不能再提临时提案（{BASIS['proposal']}）"}
        seats = max(1, min(BOARD_NON, int(seats)))
        if any(a["kind"] == "remove_elect" and a["by"] == "你" for a in mt["agenda"]):
            return {"ok": False, "err": "这场会议已有你的改选提案"}
        mt["agenda"].append({"kind": "remove_elect", "by": "你", "seats": seats,
                             "label": f"罢免 {seats} 名非独立董事，并选举你提名的 {seats} 名候选人"})
        self._log(c, f"你向{mt['kind']}（{mt['date']}）提交临时提案：改选 {seats} 名非独立董事；董事会应在 2 日内通知其他股东")
        self._defend(c, "临时提案")
        return {"ok": True, "meeting": mt}

    def request_egm(self, sym: str, seats: int) -> dict[str, Any]:
        c = self.company(sym)
        if c is None:
            return {"ok": False, "err": "该股票不能参与"}
        if self.pct(sym) < EGM_PCT:
            return {"ok": False, "err": f"持股 {self.pct(sym):.2%} 不足 10%：{BASIS['egm']}"}
        if any(r["status"] in ("董事会审议中", "监事会审议中") for r in c["requests"]):
            return {"ok": False, "err": "已有一份请求在审议中"}
        seats = max(1, min(BOARD_NON, int(seats)))
        req = {"date": self.eng.date, "seats": seats, "status": "董事会审议中",
               "reply_by": _add_days(self.eng.date, REPLY_DAYS), "history": []}
        c["requests"].append(req)
        self._log(c, f"你请求董事会召开临时股东会，议题：改选 {seats} 名非独立董事（{BASIS['egm']}）")
        self._defend(c, "临时股东会请求")
        return {"ok": True, "request": req}

    def self_convene(self, sym: str, seats: int) -> dict[str, Any]:
        c = self.company(sym)
        if c is None:
            return {"ok": False, "err": "该股票不能参与"}
        refused = any(r["status"] == "董事会、监事会均未召集" for r in c["requests"])
        if not refused:
            return {"ok": False, "err": "须先向董事会、监事会请求且两者都不召集（公司法第一百一十四条）"}
        since = c.get("hold10_since")
        held = (_d(self.eng.date) - _d(since)).days if since else 0
        if self.pct(sym) < EGM_PCT or held < SELF_CONVENE_DAYS:
            return {"ok": False, "err": f"已连续持股 10% 以上 {held} 日，不足 90 日（{BASIS['self']}）"}
        mt = self._schedule_egm(c, "股东自行召集", max(1, min(BOARD_NON, int(seats))))
        for r in c["requests"]:
            if r["status"] == "董事会、监事会均未召集":
                r["status"] = "已自行召集"
        return {"ok": True, "meeting": mt}

    def solicit(self, sym: str, mid: str) -> dict[str, Any]:
        c = self.company(sym)
        if c is None:
            return {"ok": False, "err": "该股票不能参与"}
        if self.pct(sym) < SOLICIT_PCT:
            return {"ok": False, "err": f"持股不足 1%：{BASIS['solicit']}"}
        mt = self._meeting(c, mid)
        if mt is None or mt["status"] != "scheduled":
            return {"ok": False, "err": "没有这场待召开的股东会"}
        if mt["solicit"] > 0:
            return {"ok": False, "err": "这场会议已经征集过"}
        m = self.eng.markets.get(sym)
        cap = c["total"] * ((m.last_or_prev() / 100.0) if m is not None else 10.0)
        fee = max(500_000.0, min(3_000_000.0, cap * 0.0002))        # ASSUMPTION: advisor and legal fees
        prof = self.eng.prof
        if prof.account.free_cash < fee:
            return {"ok": False, "err": f"征集需要聘请证券公司和律师，费用约 {fee:,.0f} 元，可用资金不足"}
        prof.account.post_cash(-fee, "公开征集投票权费用（券商、律师）")
        mt["solicit"] = round(self.rng.uniform(0.15, 0.35), 3)
        self._log(c, f"你为{mt['kind']}（{mt['date']}）公开征集投票权，费用 {fee:,.0f} 元（{BASIS['solicit']}）")
        return {"ok": True, "fee": fee, "meeting": mt}

    def tender(self, sym: str, pct: float, price: float) -> dict[str, Any]:
        c = self.company(sym)
        if c is None:
            return {"ok": False, "err": "该股票不能参与"}
        if self._offer_open(c):
            return {"ok": False, "err": "已有一份要约在期内"}
        pct = float(pct)
        if pct < OFFER_MIN - 1e-12:
            return {"ok": False, "err": "要约收购比例不得低于已发行股份的 5%（收购管理办法第二十五条）"}
        floor = self.max_paid_6m(sym)
        if price < floor - 1e-9:
            return {"ok": False, "err": f"要约价不得低于前 6 个月内你取得该股票的最高价 {floor:.2f} 元（收购管理办法第三十五条）"}
        qty = int(c["total"] * pct // 100 * 100)
        cost = qty * price
        prof = self.eng.prof
        if prof.account.free_cash < cost:
            return {"ok": False, "err": f"要约总价约 {cost:,.0f} 元，可用资金不足"}
        offer = {"date": self.eng.date, "end": _trading_on_or_after(_add_days(self.eng.date, OFFER_DAYS)),
                 "pct": pct, "qty": qty, "price": price, "status": "open", "role": prof.role_id,
                 "accepted": 0, "basis": "收购管理办法第二十四、二十五、三十五、三十七条"}
        c["offers"].append(offer)
        self._log(c, f"你发出部分要约：以 {price:.2f} 元收购 {pct:.0%}（{qty} 股），期限至 {offer['end']}")
        self._defend(c, "要约收购")
        return {"ok": True, "offer": offer}

    # ------------------------------------------------------------------ incumbent behaviour (game design)
    def _defend(self, c: dict[str, Any], why: str) -> None:
        if c["defended"] or c["control"] == "user":
            return
        c["defended"] = True
        outs = sorted(self._outsiders(c["symbol"], c), key=lambda x: -x["shares"])
        if outs and self.rng.random() < 0.6:
            ally = outs[0]
            c["allies"].append(ally)
            self._log(c, f"面对{why}，现任控股股东与 {ally['name']} 签署一致行动协议（约 {ally['shares'] / c['total']:.2%} 表决权）")
            self.eng.regulator.announcements.append({
                "kind": "一致行动协议公告", "level": 0, "day": self.eng.day_index, "date": self.eng.date,
                "symbol": c["symbol"], "name": c["name"], "suspend": False, "belief_shock": 0.0,
                "detail": f"控股股东与{ally['name']}签署一致行动协议（游戏情节）", "basis": "收购管理办法第八十三条（一致行动人）"})

    # ------------------------------------------------------------------ daily processing
    def end_of_day(self) -> None:
        for sym, c in list(self.companies.items()):
            p = self.pct(sym)
            if p >= EGM_PCT:
                c["hold10_since"] = c["hold10_since"] or self.eng.date
            else:
                c["hold10_since"] = None
            if p >= 0.05:
                for prof in self.eng.profiles.values():
                    if prof.account.holdings.get(sym) and prof.account.holdings[sym].total > 0:
                        prof.get_career().unlock("stake5", c["name"])
            self._requests(c)
            for mt in c["meetings"]:
                if mt["status"] == "scheduled" and self.eng.date >= mt["date"]:
                    self._hold(c, mt)
            for o in c["offers"]:
                if o["status"] == "open" and self.eng.date >= o["end"]:
                    self._settle_offer(c, o)
            if not any(mt["status"] == "scheduled" and mt["kind"] == "年度股东会" for mt in c["meetings"]):
                c["annual_date"] = _trading_on_or_after(f"{int(c['annual_date'][:4]) + 1}-05-20")
                self._annual(c)

    def _requests(self, c: dict[str, Any]) -> None:
        user_votes = self.votes_user(c["symbol"])
        inc = c["incumbent_shares"] + sum(a["shares"] for a in c["allies"])
        for r in c["requests"]:
            if r["status"] not in ("董事会审议中", "监事会审议中") or self.eng.date < r["reply_by"]:
                continue
            # ASSUMPTION: the incumbent-led board and supervisors agree more readily the larger your stake
            p_yes = 0.25 + 0.5 * (user_votes / max(1.0, user_votes + inc))
            if self.rng.random() < p_yes:
                r["history"].append(f"{self.eng.date} {r['status'][:3]}同意召开")
                r["status"] = "已同意"
                self._schedule_egm(c, "董事会" if "董事会" in r["history"][-1] else "监事会", r["seats"])
            elif r["status"] == "董事会审议中":
                r["history"].append(f"{self.eng.date} 董事会书面答复：不同意召开")
                r["status"] = "监事会审议中"
                r["reply_by"] = _add_days(self.eng.date, REPLY_DAYS)
                self._log(c, "董事会不同意召开临时股东会；你的请求转向监事会")
            else:
                r["history"].append(f"{self.eng.date} 监事会不召集")
                r["status"] = "董事会、监事会均未召集"
                self._log(c, f"董事会、监事会都不召集：连续持股 10% 以上满 90 日后可自行召集（{BASIS['self']}）")

    def _schedule_egm(self, c: dict[str, Any], convener: str, seats: int) -> dict[str, Any]:
        self._seq += 1
        date = _trading_on_or_after(_add_days(self.eng.date, NOTICE_EGM))
        mt = {"id": f"M{self._seq}", "kind": "临时股东会", "convener": convener, "notice": self.eng.date, "date": date,
              "agenda": [{"kind": "remove_elect", "by": "你", "seats": seats,
                          "label": f"罢免 {seats} 名非独立董事，并选举你提名的 {seats} 名候选人"}],
              "status": "scheduled", "solicit": 0.0, "result": None}
        c["meetings"].append(mt)
        self._log(c, f"{convener}发出临时股东会通知，{date} 召开（提前 15 日通知，{BASIS['egm']}）")
        return mt

    def _blocs(self, c: dict[str, Any], mt: dict[str, Any]) -> dict[str, float]:
        """Votes present for each side (game model: turnout and how outside holders vote)."""
        sym = c["symbol"]
        total = c["total"]
        user = float(self.votes_user(sym))
        names, ins = self._insiders(sym)
        c["incumbent_shares"] = ins
        inc = float(ins) + sum(a["shares"] for a in c["allies"])
        outs = self._outsiders(sym, c)
        u_inst = i_inst = 0.0
        for o in outs:
            if self.rng.random() < TURNOUT_INST:
                if self.rng.random() < INST_WITH_INCUMBENT:
                    i_inst += o["shares"]
                else:
                    u_inst += o["shares"]
        retail = max(0.0, total - self.holding(sym) - inc - sum(o["shares"] for o in outs))
        turnout = TURNOUT_RETAIL
        sol = float(mt.get("solicit") or 0.0)
        r_user = retail * (turnout * 0.5 + sol)
        r_inc = retail * turnout * 0.5
        return {"user": user + u_inst + r_user, "incumbent": inc + i_inst + r_inc,
                "present": user + u_inst + r_user + inc + i_inst + r_inc, "user_own": user,
                "frozen": float(self.frozen(sym)), "controller_pct": max(inc, self.holding(sym)) / total}

    @staticmethod
    def _cumulative_seats(share: float, seats: int) -> int:
        """Seats a bloc with `share` of the votes present can be sure of under cumulative voting."""
        return max(0, min(seats, int(math.floor(share * (seats + 1) - 1e-9))))

    def _hold(self, c: dict[str, Any], mt: dict[str, Any]) -> None:
        mt["status"] = "held"
        b = self._blocs(c, mt)
        share = b["user"] / max(1.0, b["present"])
        res = {"present_votes": round(b["present"]), "user_votes": round(b["user"]),
               "incumbent_votes": round(b["incumbent"]), "user_share": round(share, 4),
               "frozen_shares": round(b["frozen"]), "items": []}
        cum_non = b["controller_pct"] >= 0.30 or c["charter_cumulative"]
        for it in mt["agenda"]:
            if it["kind"] == "remove_elect":
                k = int(it["seats"])
                passed = share > 0.5
                won = 0
                if passed:
                    won = min(k, c["board"]["non"]["incumbent"])
                    c["board"]["non"]["incumbent"] -= won
                    c["board"]["non"]["user"] += won
                res["items"].append({"label": it["label"], "rule": "普通决议：出席表决权过半数（公司法第一百一十六条）",
                                     "for_pct": round(share * 100, 2), "passed": passed, "seats_won": won})
            elif it["kind"] == "renew":
                n_non = self._cumulative_seats(share, BOARD_NON) if cum_non else (BOARD_NON if share > 0.5 else 0)
                n_ind = self._cumulative_seats(share, BOARD_IND)                      # 2+ independents: cumulative
                c["board"] = {"non": {"incumbent": BOARD_NON - n_non, "user": n_non},
                              "ind": {"incumbent": BOARD_IND - n_ind, "user": n_ind}}
                res["items"].append({"label": it["label"],
                                     "rule": ("累积投票制（" + BASIS["cumulative"] + "）") if cum_non else
                                     "非独立董事按普通决议逐项表决；独立董事累积投票（治理准则第十七条）",
                                     "for_pct": round(share * 100, 2), "passed": n_non + n_ind > 0,
                                     "seats_won": n_non + n_ind})
        mt["result"] = res
        seats = c["board"]["non"]["user"] + c["board"]["ind"]["user"]
        self._log(c, f"{mt['kind']}（{mt['date']}）召开：出席表决权中你方占 {share:.1%}，你方董事 {seats}/{BOARD_NON + BOARD_IND} 席")
        self.eng.regulator.announcements.append({
            "kind": "股东会决议公告", "level": 0, "day": self.eng.day_index, "date": self.eng.date,
            "symbol": c["symbol"], "name": c["name"], "suspend": False, "belief_shock": 0.0,
            "detail": f"{mt['kind']}决议：持股方提名董事当选 {seats} 席（游戏情节）", "basis": "公司法第一百一十六、一百一十七条"})
        if seats > 0:
            for prof in self.eng.profiles.values():
                h = prof.account.holdings.get(c["symbol"])
                if h is not None and h.total > 0:
                    prof.get_career().unlock("board_seat", c["name"])
        if seats * 2 > BOARD_NON + BOARD_IND and c["control"] != "user":
            self._take_control(c, "能够决定董事会半数以上成员选任")

    def _take_control(self, c: dict[str, Any], why: str) -> None:
        c["control"] = "user"
        c["control_date"] = self.eng.date
        c["lock_until"] = _add_months(self.eng.date, LOCK_MONTHS)
        self._log(c, f"你取得 {c['name']} 控制权：{why}（{BASIS['control']}）；所持股份 {c['lock_until']} 前不得转让（{BASIS['lock']}）")
        self.eng.regulator.announcements.append({
            "kind": "控制权变更提示性公告", "level": 0, "day": self.eng.day_index, "date": self.eng.date,
            "symbol": c["symbol"], "name": c["name"], "suspend": False, "belief_shock": 0.3,
            "detail": "公司控制权发生变更（游戏情节）", "basis": "收购管理办法第八十四条"})
        for prof in self.eng.profiles.values():
            h = prof.account.holdings.get(c["symbol"])
            if h is not None and h.total > 0:
                prof.get_career().unlock("control", c["name"])

    def _settle_offer(self, c: dict[str, Any], o: dict[str, Any]) -> None:
        sym = c["symbol"]
        m = self.eng.markets.get(sym)
        mkt = (m.last_or_prev() / 100.0) if m is not None else o["price"]
        prem = o["price"] / max(0.01, mkt) - 1.0
        # ASSUMPTION: holders outside the incumbent's group tender in proportion to the premium
        free = max(0.0, c["total"] - self.holding(sym) - c["incumbent_shares"] - sum(a["shares"] for a in c["allies"]))
        offered = free * max(0.0, min(0.9, prem * 3.0 + 0.05 * self.rng.random()))
        qty = int(min(o["qty"], offered) // 100 * 100)
        prof = self.eng.profiles.get(o["role"]) or self.eng.prof
        cost = qty * o["price"]
        if qty > 0 and prof.account.free_cash >= cost:
            prof.account.post_cash(-cost, "要约收购支付对价")
            h = prof.account.h(sym)
            h.old += qty
            h.cost += cost
            o["accepted"] = qty
        o["status"] = "settled"
        self._log(c, f"要约期满：股东预受 {o['accepted']} 股（溢价 {prem:+.1%}），按 {o['price']:.2f} 元过户")
        if o["accepted"] > 0:
            c["lock_until"] = max(c.get("lock_until") or "", _add_months(self.eng.date, LOCK_MONTHS))
        if self.pct(sym) >= 0.5 and c["control"] != "user":
            self._take_control(c, "持股达到 50% 以上")

    # ------------------------------------------------------------------ view
    def snapshot(self, sym: Optional[str] = None) -> dict[str, Any]:
        out = []
        for s, c in self.companies.items():
            if sym and s != sym:
                continue
            p = self.pct(s)
            since = c.get("hold10_since")
            held = (_d(self.eng.date) - _d(since)).days if since else 0
            rights = [
                {"pct": 1, "name": "临时提案、公开征集投票权", "ok": p >= PROPOSAL_PCT,
                 "basis": BASIS["proposal"] + "；" + BASIS["solicit"]},
                {"pct": 5, "name": "举牌：权益披露，期间停止买卖", "ok": p >= 0.05, "basis": BASIS["stake5"]},
                {"pct": 10, "name": "请求召开临时股东会；满 90 日可自行召集", "ok": p >= EGM_PCT,
                 "basis": BASIS["egm"] + "；" + BASIS["self"], "held_days": held},
                {"pct": 30, "name": "继续增持须发出要约", "ok": p >= OFFER_PCT, "basis": BASIS["offer"]},
            ]
            out.append({
                "symbol": s, "name": c["name"], "pct": round(p * 100, 3), "holding": self.holding(s),
                "total": c["total"], "frozen": self.frozen(s), "votes": self.votes_user(s),
                "controller": c["controller"], "incumbent_pct": round(c["incumbent_shares"] / c["total"] * 100, 3),
                "allies": c["allies"], "board": c["board"], "control": c["control"],
                "control_date": c["control_date"], "lock_until": c["lock_until"],
                "charter_cumulative": c["charter_cumulative"], "term_end_year": c["term_end_year"],
                "meetings": c["meetings"][-10:], "requests": c["requests"][-5:], "offers": c["offers"][-5:],
                "max_paid_6m": self.max_paid_6m(s), "rights": rights, "log": list(reversed(c["log"][-30:])),
            })
        return {"companies": out, "basis": BASIS,
                "assumptions": "董事会 9 席（6 名非独立董事 + 3 名独立董事）、年度股东会日期、出席率、其他股东投票倾向、"
                               "现任方的防御和征集费用为游戏设定；法律门槛按公司法、证券法、收购管理办法和治理准则原文。"}
