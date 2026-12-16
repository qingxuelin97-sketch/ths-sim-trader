"""
Authentic Chinese A-Share Exchange Real-Time Market Manipulation & Abnormal Trading Surveillance Engine
(沪深交易所大数据异常交易实时监管与梯度处罚引擎 — 参照《上交所/深交所主板及创业板股票异常交易实时监控细则》).

Detects 7 authentic A-share market manipulation behaviors in real time:
  1. PULL_UP_DUMP        — 拉抬打压股价 (aggressive multi-level sweep / emptying book / moving price sharply)
  2. SPOOFING_CANCEL     — 虚假申报/撤托撤压诱多诱空 (large visible resting wall cancelled quickly)
  3. LIMIT_SEAL_CANCEL   — 涨跌停板大额申报后频繁撤销 (封板撤单诱多/撤压诱空)
  4. HIGH_FREQ_STORM     — 高频异常申报/程序化报撤率过高 (60s order/cancel storm)
  5. TAIL_MANIPULATION   — 尾盘拉抬或打压收盘价 (14:50-15:00 aggressive sweep)
  6. SELF_TRADE_WASH     — 对倒/自买自卖异常交易 (repeated STP self-trade attempts)
  7. DOMINANT_FLOW       — 盘中大比例成交占比操纵/疑似坐庄控制价格

Enforces 4-tier graduated exchange sanctions:
  - Level 1 (score 25-49):  VERBAL_WARNING     (券商合规电话/口头警示)
  - Level 2 (score 50-74):  WRITTEN_WARNING    (交易所书面警示函 · 列入重点监控账户)
  - Level 3 (score 75-94):  SYMBOL_RESTRICTED  (盘中暂停该标的买入/大额申报权限 60秒)
  - Level 4 (score >= 95):  ACCOUNT_RESTRICTED (限制账户买入交易仅允许平仓卖出 · 移交证监会稽查立案)
"""
from __future__ import annotations

from collections import deque
import time
import uuid
from typing import Optional

from backend.engine.rules import now_cn_str
from backend.models import (
    Side,
    SurveillanceStatusResponse,
    SurveillanceViolationEvent,
)


LEVEL_LABELS = {
    "NORMAL": "正常交易状态",
    "VERBAL_WARNING": "一级·券商合规口头警示",
    "WRITTEN_WARNING": "二级·交易所书面警示函（重点监控账户）",
    "SYMBOL_RESTRICTED": "三级·交易所盘中暂停单股交易权限",
    "ACCOUNT_RESTRICTED": "四级·交易所限制账户交易（移交证监会稽查）",
}


class ExchangeSurveillanceEngine:
    """Real-time SSE/SZSE abnormal-trading & market-manipulation monitor with graduated sanctions."""

    def __init__(self) -> None:
        self.enabled: bool = True
        self.enforcement_enabled: bool = True
        self.strict_mode: bool = False  # True = faster blocking (1st major violation restricts immediately)
        self.risk_score: float = 0.0
        self.violations: deque[SurveillanceViolationEvent] = deque(maxlen=120)

        # Rolling per-account & per-symbol telemetry windows
        self._order_events_60s: deque[float] = deque(maxlen=300)
        self._cancel_events_60s: deque[float] = deque(maxlen=300)
        self._spoof_cancels_5m: dict[str, deque[float]] = {}
        self._sweep_events_5m: dict[str, deque[tuple[float, float, float]]] = {}  # (ts, notional_rmb, chg_pct)
        self._self_trade_hits: dict[str, int] = {}
        self._symbol_user_turnover: dict[str, float] = {}
        self._last_violation_ts: dict[tuple[str, str], float] = {}

        # Active exchange restrictions
        self._symbol_restricted_until: dict[str, float] = {}  # sym -> wall-clock epoch
        self._account_restricted_until: float = 0.0
        self._key_monitored_symbols: set[str] = set()

    def _decay_risk(self, now: float) -> None:
        """Gentle natural cooling when account behaves cleanly over time."""
        # Prune expired symbol restrictions
        expired = [s for s, ts in self._symbol_restricted_until.items() if ts <= now]
        for s in expired:
            del self._symbol_restricted_until[s]

    def current_level(self, now: Optional[float] = None) -> str:
        t = now or time.time()
        self._decay_risk(t)
        if self.risk_score >= 95.0 or self._account_restricted_until > t:
            return "ACCOUNT_RESTRICTED"
        if self.risk_score >= 75.0 or bool(self._symbol_restricted_until):
            return "SYMBOL_RESTRICTED"
        if self.risk_score >= 50.0:
            return "WRITTEN_WARNING"
        if self.risk_score >= 25.0:
            return "VERBAL_WARNING"
        return "NORMAL"

    def check_pre_trade(
        self,
        symbol: str,
        name: str,
        side: Side,
        notional_rmb: float,
    ) -> Optional[str]:
        """
        Pre-trade exchange enforcement gate:
        - Returns a rejection message if the account or symbol is currently under SSE/SZSE Level 3/4 restriction!
        - Level 4 (`ACCOUNT_RESTRICTED`) still permits closing existing SELL positions (风控允许减仓平仓，禁止新开多仓/操盘买单!).
        """
        if not self.enabled or not self.enforcement_enabled:
            return None
        now = time.time()
        self._decay_risk(now)

        if self._account_restricted_until > now and side == Side.BUY:
            rem = int(max(1.0, self._account_restricted_until - now))
            return (
                f"🚫 [交易所四级监管限制] 账户因多次触发异常交易操盘监控（风险分 {self.risk_score:.0f}），"
                f"沪深交易所已限制新开买入权限（剩余 {rem}秒，仅允许卖出平仓；可在合规监管面板查看警示函或申诉解除）。"
            )

        sym_until = self._symbol_restricted_until.get(symbol, 0.0)
        if sym_until > now and (side == Side.BUY or notional_rmb >= 200_000.0):
            rem = int(max(1.0, sym_until - now))
            return (
                f"🚫 [交易所三级盘中停权] 账户在 {name}({symbol}) 存在拉抬打压/虚假申报异常行为（风险分 {self.risk_score:.0f}），"
                f"交易所已暂停该标的盘中买入及大额申报权限（剩余 {rem}秒）。"
            )
        return None

    def evaluate_pre_trade_risk(
        self,
        symbol: str,
        name: str,
        side: Side,
        notional_rmb: float,
        filled_notional_rmb: float,
        levels_cleared: int,
        emptied_book: bool,
        price_impact_pct: float,
        sim_hour: int,
        sim_minute: int,
    ) -> tuple[str, str, bool]:
        """
        Pure read-only pre-trade SSE/SZSE exchange surveillance risk preview (never mutates risk score or violations!):
        Returns (risk_level, warning_cn, recommend_algo) matching the exact live thresholds of `on_order_placed_and_matched()`.
        """
        if not self.enabled:
            return "SAFE", "", False

        block_msg = self.check_pre_trade(symbol, name, side, notional_rmb)
        if block_msg:
            return "BLOCKED", block_msg, False

        side_cn = "拉抬" if side == Side.BUY else "打压"
        abs_imp = abs(price_impact_pct)

        # 1. Tail-session 14:50-15:00 closing-price manipulation warning
        if sim_hour == 14 and sim_minute >= 50 and (levels_cleared >= 2 or emptied_book) and filled_notional_rmb >= 200_000.0:
            return (
                "HIGH",
                f"🛡️ 合规预检[高危]：14:50尾盘大单预计击穿 {levels_cleared} 档（¥{filled_notional_rmb / 1e4:.1f}万），易触发「尾盘异常{side_cn}收盘价」重点监控！",
                True,
            )

        # 2. Intraday PULL_UP_DUMP heavy sweep / book exhaustion warning
        if (
            emptied_book
            or (levels_cleared >= 3 and abs_imp >= 1.5 and filled_notional_rmb >= 200_000.0)
            or (abs_imp >= 3.0 and filled_notional_rmb >= 300_000.0)
        ):
            reason = "彻底扫空对手盘" if emptied_book else f"扫穿 {levels_cleared} 档并{side_cn} {price_impact_pct:+.2f}%"
            return (
                "HIGH",
                f"🛡️ 合规预检[高危]：此单预计{reason}，极易触发交易所「盘中异常{side_cn}股价」警示！建议改用拆单执行。",
                True,
            )

        # 3. Moderate multi-level sweep caution
        if (levels_cleared >= 3 and filled_notional_rmb >= 150_000.0) or (abs_imp >= 0.8 and filled_notional_rmb >= 250_000.0):
            return (
                "CAUTION",
                f"🛡️ 合规预检[提示]：预计穿透 {levels_cleared} 档（冲击 {price_impact_pct:+.2f}%），连续扫盘可能累积异常交易风险分。",
                True,
            )

        return "SAFE", "", False

    def _record_violation(
        self,
        symbol: str,
        name: str,
        rule_code: str,
        rule_cn: str,
        points: float,
        detail: str,
        severity: str = "HIGH",
        cooldown_sec: float = 8.0,
    ) -> Optional[SurveillanceViolationEvent]:
        now = time.time()
        k = (symbol, rule_code)
        if (now - self._last_violation_ts.get(k, 0.0)) < cooldown_sec:
            return None
        self._last_violation_ts[k] = now

        eff_pts = points * (1.45 if self.strict_mode else 1.0)
        self.risk_score = round(min(100.0, self.risk_score + eff_pts), 1)
        if self.risk_score >= 50.0:
            self._key_monitored_symbols.add(symbol)

        action_taken = "口头警示记录"
        if self.risk_score >= 95.0:
            self._account_restricted_until = max(self._account_restricted_until, now + 180.0)
            action_taken = "限制账户买入交易(180s)并移交证监会稽查"
        elif self.risk_score >= 75.0:
            self._symbol_restricted_until[symbol] = max(self._symbol_restricted_until.get(symbol, 0.0), now + 60.0)
            action_taken = f"盘中暂停 {name} 买入及大额申报权限(60s)"
        elif self.risk_score >= 50.0:
            action_taken = "出具交易所书面警示函并列入重点监控名单"
        elif self.risk_score >= 25.0:
            action_taken = "券商合规风控口头警示"

        ev = SurveillanceViolationEvent(
            event_id=f"SURV-{uuid.uuid4().hex[:8].upper()}",
            timestamp=now,
            time_str=now_cn_str(now),
            symbol=symbol,
            name=name,
            rule_code=rule_code,  # type: ignore[arg-type]
            rule_cn=rule_cn,
            severity=severity,  # type: ignore[arg-type]
            points_added=round(eff_pts, 1),
            total_risk_score=self.risk_score,
            enforcement_level=self.current_level(now),  # type: ignore[arg-type]
            action_taken=action_taken,
            detail=detail,
        )
        self.violations.appendleft(ev)
        return ev

    def on_order_placed_and_matched(
        self,
        symbol: str,
        name: str,
        side: Side,
        notional_rmb: float,
        filled_notional_rmb: float,
        levels_cleared: int,
        emptied_book: bool,
        price_impact_pct: float,
        stock_total_turnover_rmb: float,
        sim_hour: int,
        sim_minute: int,
        stp_triggered: bool = False,
        cap_tier: str = "MID",
    ) -> list[SurveillanceViolationEvent]:
        """Inspect a newly submitted/executed order for A-share manipulation patterns."""
        if not self.enabled:
            return []
        now = time.time()
        self._order_events_60s.append(now)
        while self._order_events_60s and (now - self._order_events_60s[0]) > 60.0:
            self._order_events_60s.popleft()

        out: list[SurveillanceViolationEvent] = []
        side_cn = "拉抬" if side == Side.BUY else "打压"

        # 1. PULL_UP_DUMP (拉抬打压股价): emptied opposing book OR cleared >=3 levels with significant impact/notional
        is_heavy_sweep = (
            emptied_book
            or (levels_cleared >= 3 and abs(price_impact_pct) >= 1.5 and filled_notional_rmb >= 200_000.0)
            or (abs(price_impact_pct) >= 3.0 and filled_notional_rmb >= 300_000.0)
        )
        if is_heavy_sweep:
            hist = self._sweep_events_5m.setdefault(symbol, deque(maxlen=20))
            hist.append((now, filled_notional_rmb, abs(price_impact_pct)))
            while hist and (now - hist[0][0]) > 300.0:
                hist.popleft()
            repeat_cnt = len(hist)
            pts = (28.0 if emptied_book else 20.0) + min(18.0, (repeat_cnt - 1) * 12.0)
            if cap_tier in ("MICRO", "SMALL"):
                pts += 6.0
            ev = self._record_violation(
                symbol=symbol,
                name=name,
                rule_code="PULL_UP_DUMP",
                rule_cn=f"盘中异常{side_cn}股价",
                points=pts,
                severity="CRITICAL" if (emptied_book or repeat_cnt >= 2) else "HIGH",
                detail=(
                    f"单笔{side_cn}成交 ¥{filled_notional_rmb / 1e4:.1f}万，击穿 {levels_cleared} 档盘口"
                    f"{'（彻底扫空对手盘）' if emptied_book else ''}，瞬时冲击 {price_impact_pct:+.2f}%（5分钟内第 {repeat_cnt} 次）。"
                ),
                cooldown_sec=0.0,
            )
            if ev:
                out.append(ev)

        # 2. TAIL_MANIPULATION (尾盘14:50-15:00拉抬/打压收盘价)
        if sim_hour == 14 and sim_minute >= 50 and (levels_cleared >= 2 or emptied_book) and filled_notional_rmb >= 200_000.0:
            ev = self._record_violation(
                symbol=symbol,
                name=name,
                rule_code="TAIL_MANIPULATION",
                rule_cn=f"尾盘异常{side_cn}收盘价",
                points=26.0,
                severity="CRITICAL",
                detail=f"14:50后尾盘敏感时段大单{side_cn} ¥{filled_notional_rmb / 1e4:.1f}万（击穿 {levels_cleared} 档），涉嫌操纵收盘价。",
                cooldown_sec=10.0,
            )
            if ev:
                out.append(ev)

        # 3. SELF_TRADE_WASH (对倒/自成交异常)
        if stp_triggered:
            self._self_trade_hits[symbol] = self._self_trade_hits.get(symbol, 0) + 1
            hits = self._self_trade_hits[symbol]
            if hits >= 2:
                ev = self._record_violation(
                    symbol=symbol,
                    name=name,
                    rule_code="SELF_TRADE_WASH",
                    rule_cn="涉嫌对倒自成交",
                    points=24.0,
                    severity="CRITICAL",
                    detail=f"当日在 {name} 连续第 {hits} 次触发防自成交(STP)拦截，涉嫌自买自卖对倒制造虚假成交量。",
                    cooldown_sec=0.0,
                )
                if ev:
                    out.append(ev)

        # 4. DOMINANT_FLOW (单账户日内成交占比过高 — 疑似坐庄控盘)
        if filled_notional_rmb > 0:
            self._symbol_user_turnover[symbol] = self._symbol_user_turnover.get(symbol, 0.0) + filled_notional_rmb
            u_turn = self._symbol_user_turnover[symbol]
            if stock_total_turnover_rmb >= 3_000_000.0 and u_turn >= 1_500_000.0:
                share_pct = (u_turn / stock_total_turnover_rmb) * 100.0
                if share_pct >= 28.0:
                    ev = self._record_violation(
                        symbol=symbol,
                        name=name,
                        rule_code="DOMINANT_FLOW",
                        rule_cn="盘中成交占比异常（疑似控盘）",
                        points=22.0,
                        severity="HIGH",
                        detail=f"账户在 {name} 日内累计成交 ¥{u_turn / 1e4:.0f}万，占全市场总成交额 {share_pct:.1f}%（超 28% 监管红线）。",
                        cooldown_sec=45.0,
                    )
                    if ev:
                        out.append(ev)

        # 5. HIGH_FREQ_STORM (高频异常申报 — 60秒内报单 >= 25 笔)
        if len(self._order_events_60s) >= 25:
            ev = self._record_violation(
                symbol=symbol,
                name=name,
                rule_code="HIGH_FREQ_STORM",
                rule_cn="高频异常申报（程序化监控）",
                points=18.0,
                severity="HIGH",
                detail=f"最近 60 秒累计申报达 {len(self._order_events_60s)} 笔，触及交易所程序化高频交易瞬时申报监控阈值。",
                cooldown_sec=20.0,
            )
            if ev:
                out.append(ev)

        return out

    def on_order_cancelled(
        self,
        symbol: str,
        name: str,
        side: Side,
        cancelled_notional_rmb: float,
        order_age_sec: float,
        top5_side_rmb: float,
        at_limit_price: bool,
    ) -> list[SurveillanceViolationEvent]:
        """Detect spoofing (虚假申报撤托/撤压) & limit-board seal-cancel manipulation (涨跌停板撤封单)."""
        if not self.enabled:
            return []
        now = time.time()
        self._cancel_events_60s.append(now)
        while self._cancel_events_60s and (now - self._cancel_events_60s[0]) > 60.0:
            self._cancel_events_60s.popleft()

        out: list[SurveillanceViolationEvent] = []
        side_cn = "托单" if side == Side.BUY else "压单"
        share_of_book = (cancelled_notional_rmb / max(1.0, top5_side_rmb)) if top5_side_rmb > 0 else 0.0

        # 1. LIMIT_SEAL_CANCEL (涨跌停板大额撤封单)
        if at_limit_price and cancelled_notional_rmb >= 600_000.0:
            ev = self._record_violation(
                symbol=symbol,
                name=name,
                rule_code="LIMIT_SEAL_CANCEL",
                rule_cn="涨跌停板大额虚假封单撤单",
                points=30.0,
                severity="CRITICAL",
                detail=f"在 {name} 涨跌停价位撤销 ¥{cancelled_notional_rmb / 1e4:.1f}万 大额排队{side_cn}（挂单仅 {order_age_sec:.1f}秒），涉嫌虚假封板诱多/诱空。",
                cooldown_sec=0.0,
            )
            if ev:
                out.append(ev)
        # 2. SPOOFING_CANCEL (盘中大额撤托/撤压虚假申报)
        elif order_age_sec <= 35.0 and (cancelled_notional_rmb >= 400_000.0 or (cancelled_notional_rmb >= 150_000.0 and share_of_book >= 0.25)):
            dq = self._spoof_cancels_5m.setdefault(symbol, deque(maxlen=20))
            dq.append(now)
            while dq and (now - dq[0]) > 300.0:
                dq.popleft()
            cnt = len(dq)
            if cnt >= 2 or cancelled_notional_rmb >= 1_200_000.0:
                pts = 22.0 + min(18.0, (cnt - 1) * 10.0)
                ev = self._record_violation(
                    symbol=symbol,
                    name=name,
                    rule_code="SPOOFING_CANCEL",
                    rule_cn=f"虚假申报（闪撤大额{side_cn}）",
                    points=pts,
                    severity="CRITICAL" if cnt >= 3 else "HIGH",
                    detail=(
                        f"挂出 ¥{cancelled_notional_rmb / 1e4:.1f}万大额{side_cn}后仅 {order_age_sec:.1f}秒即撤单"
                        f"（5分钟内第 {cnt} 次），涉嫌虚假申报诱导对手盘。"
                    ),
                    cooldown_sec=0.0,
                )
                if ev:
                    out.append(ev)

        # 3. High-frequency cancel storm
        if len(self._cancel_events_60s) >= 12:
            ev = self._record_violation(
                symbol=symbol,
                name=name,
                rule_code="HIGH_FREQ_STORM",
                rule_cn="高频频繁撤单异常",
                points=18.0,
                severity="HIGH",
                detail=f"最近 60 秒累计撤单 {len(self._cancel_events_60s)} 笔，触及交易所高频撤单监控标准。",
                cooldown_sec=20.0,
            )
            if ev:
                out.append(ev)

        return out

    def acknowledge_and_reset(self, reset_score: bool = True) -> None:
        if reset_score:
            self.risk_score = 0.0
            self._symbol_restricted_until.clear()
            self._account_restricted_until = 0.0
            self._key_monitored_symbols.clear()
            self._sweep_events_5m.clear()
            self._spoof_cancels_5m.clear()
            self._self_trade_hits.clear()
            self._symbol_user_turnover.clear()
            self._order_events_60s.clear()
            self._cancel_events_60s.clear()

    def get_status(self) -> SurveillanceStatusResponse:
        now = time.time()
        lvl = self.current_level(now)
        # Prune expired >60s timestamps so orders_last_60s / cancels_last_60s reflect true live sliding 60s windows
        cutoff_60s = now - 60.0
        while self._order_events_60s and self._order_events_60s[0] < cutoff_60s:
            self._order_events_60s.popleft()
        while self._cancel_events_60s and self._cancel_events_60s[0] < cutoff_60s:
            self._cancel_events_60s.popleft()

        rule_counts: dict[str, int] = {
            "PULL_UP_DUMP": 0,
            "SPOOFING_CANCEL": 0,
            "LIMIT_SEAL_CANCEL": 0,
            "HIGH_FREQ_STORM": 0,
            "TAIL_MANIPULATION": 0,
            "SELF_TRADE_WASH": 0,
            "DOMINANT_FLOW": 0,
        }
        for ev in self.violations:
            rule_counts[ev.rule_code] = rule_counts.get(ev.rule_code, 0) + 1

        restr_syms = {
            s: max(0, int(ts - now))
            for s, ts in self._symbol_restricted_until.items()
            if ts > now
        }
        acct_rem = max(0, int(self._account_restricted_until - now)) if self._account_restricted_until > now else 0
        summary = (
            f"交易所监管状态：{LEVEL_LABELS[lvl]}（综合风险分 {self.risk_score:.1f}/100，"
            f"累计警示 {len(self.violations)} 次，重点监控标的 {len(self._key_monitored_symbols)} 只，"
            f"受限标的 {len(restr_syms)} 只）。"
        )
        return SurveillanceStatusResponse(
            timestamp=now,
            cst_time=now_cn_str(now),
            enabled=self.enabled,
            enforcement_enabled=self.enforcement_enabled,
            strict_mode=self.strict_mode,
            risk_score=self.risk_score,
            enforcement_level=lvl,  # type: ignore[arg-type]
            enforcement_label=LEVEL_LABELS[lvl],
            key_monitored_symbols=sorted(self._key_monitored_symbols),
            restricted_symbols_sec=restr_syms,
            account_restricted_sec=acct_rem,
            orders_last_60s=len(self._order_events_60s),
            cancels_last_60s=len(self._cancel_events_60s),
            total_violations_count=len(self.violations),
            rule_hit_counts=rule_counts,
            recent_violations=list(self.violations)[:30],
            summary=summary,
        )
