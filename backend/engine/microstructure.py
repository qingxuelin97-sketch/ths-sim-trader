from __future__ import annotations

import math
import os
import random
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Optional

from backend.engine.auction import compute_call_auction_equilibrium, execute_call_auction_clear
from backend.engine.kline_campaign import (
    CAMPAIGN_STAGE_LABELS,
    STAGE_TO_WHALE_REGIME,
    MainForceKlineCampaign,
    decompose_daily_bar_to_5m,
)
from backend.engine.orderbook import LimitOrderBook, MatchResult
from backend.engine.rules import (
    CST,
    calc_price_cage,
    calc_price_limits,
    can_cancel_in_phase,
    cumulative_intraday_volume_frac,
    from_cents,
    intraday_book_regime,
    intraday_volatility_profile_mult,
    intraday_volume_profile_mult,
    is_call_auction_phase,
    phase_for_hhmmss,
    round_price,
    supports_after_hours_fixed,
    to_cents,
    validate_continuous_orderbook,
)
from backend.models import (
    BoardSealTracePoint,
    CallAuctionTracePoint,
    IntradayPoint,
    KlineBar,
    LiquidityProfile,
    MarketAttentionResponse,
    MarketMode,
    OrderBookLevel,
    OrderBookSnapshot,
    OrderType,
    ScenarioType,
    SessionPhase,
    ShortlineRadarEvent,
    Side,
    SimCapitalFlowPoint,
    SimCapitalFlowResponse,
    SimLhbHistoryEntry,
    SimLhbResponse,
    SimLhbSeatItem,
    StockMeta,
    StockVolumeProfileResponse,
    TickTrade,
)


PROFILE_PARAMS = {
    LiquidityProfile.DEEP: {
        "depth_mult": 2.4,
        "spread_ticks": 1,
        "refill_rate": 0.52,
        "impact_mult": 0.55,
        "reserve_mult": 1.45,
        "vacuum_sec": 6.0,
    },
    LiquidityProfile.NORMAL: {
        "depth_mult": 1.0,
        "spread_ticks": 1,
        "refill_rate": 0.34,
        "impact_mult": 1.0,
        "reserve_mult": 0.55,
        "vacuum_sec": 11.0,
    },
    LiquidityProfile.THIN: {
        "depth_mult": 0.22,
        "spread_ticks": 2,
        "refill_rate": 0.16,
        "impact_mult": 2.2,
        "reserve_mult": 0.18,
        "vacuum_sec": 17.0,
    },
    LiquidityProfile.CRISIS: {
        "depth_mult": 0.06,
        "spread_ticks": 5,
        "refill_rate": 0.06,
        "impact_mult": 3.8,
        "reserve_mult": 0.04,
        "vacuum_sec": 24.0,
    },
}

WHALE_REGIME_LABELS = {
    "RANGE_BATTLE": "多空换手博弈",
    "ACCUMULATE": "主力压盘吸筹",
    "MARKUP": "游资拉升试盘",
    "SHAKEOUT": "主力急速洗盘",
    "DISTRIBUTE": "主力拉高出货",
}

TACTICAL_PLAY_LABELS = {
    "NONE": "常规多空均衡",
    "PRESS_ACCUMULATE": "压单吸筹(卖压墙+买一冰山)",
    "SUPPORT_DISTRIBUTE": "托单派发(买托墙+卖一暗出)",
    "SHAKEOUT_STOP_HUNT": "洗盘挖坑(击穿恐慌+筹码承接)",
    "BULL_TRAP_FAKEOUT": "诱多假突破(试盘拉升+撤托派发)",
}


class SimStockEngine:
    """
    Institutional-Grade Chinese A-Share Finite-Float & Adversarial Multi-Agent Microstructure Simulator.
    Core Realism & Game-Theoretic Features:
    1. Finite Intraday Float Conservation (T+1 scarcity):
       - Market makers & resting counterparties have a STRICT finite share budget (`ask_float_budget_shares`)
         and cash support budget (`bid_float_budget_shares`).
       - Massive buying genuinely EMPTIES OUT the ask side (`asks = []`), triggers a strict post-sweep
         liquidity vacuum (`ask_vacuum_sec`) where cheap asks CANNOT magically respawn, and can naturally
         drive the stock to Limit-Up Sealing (`自然买空·涨停封板`) without any scripted button!
       - Symmetrically, massive dumping empties the bid side (`bids = []`), causing panic cancellations
         and trapping remaining sell orders unfilled on Ask 1.
    2. Six Interacting Strategic Market Agents (真实盘口博弈):
       - MM / QUANT: Adverse-selection pullback (`惜售撤单`) + Penny-jumping front-run on large visible walls
         (defeated by using ICEBERG orders!).
       - HOTMONEY (游资): Detects aggressive sweeps -> Follow-through resonance (`游资跟风点火`), limit-up
         sealing, and rug-pull dumping if a big support bid cancels (`撤托砸盘`).
       - WHALE (主力): Persistent tactical regimes (压盘吸筹 / 急速洗盘 / 拉升试盘 / 借托单出货 / 假单诱多撤单).
       - PROFIT_TAKER (获利兑现盘): Price-elastic finite sellers who only unlock shares at meaningfully higher prices.
       - RETAIL (跟风散户): Delayed FOMO chasing and panic stampede.
    3. Authentic A-share Exchange Clock (09:15-15:00), Call Auction Equilibrium & Lockout, Iceberg Reloads.
    """

    def __init__(
        self,
        meta: StockMeta,
        initial_price: Optional[float] = None,
        liquidity_profile: LiquidityProfile = LiquidityProfile.NORMAL,
        seed: Optional[int] = None,
    ):
        self.meta = meta
        self.liquidity_profile = liquidity_profile
        self.scenario = ScenarioType.NORMAL
        self.scenario_ticks_left = 0

        self.book = LimitOrderBook(meta.symbol, meta.limit_down, meta.limit_up)
        self.rng = random.Random(seed if seed is not None else (hash(meta.symbol) ^ int(time.time() * 1000)))

        start_p = initial_price if (initial_price and initial_price > 0) else meta.prev_close
        start_p = max(meta.limit_down, min(meta.limit_up, round_price(start_p)))

        self.last_price_cents: int = to_cents(start_p)
        self.open_price_cents: int = to_cents(start_p)
        self.high_price_cents: int = to_cents(start_p)
        self.low_price_cents: int = to_cents(start_p)
        self.fair_value: float = float(self.last_price_cents)
        self.momentum: float = 0.0
        self.sec_vol: float = self._calibrated_sec_volatility()
        self.mm_shock_cooldown: float = 0.0

        # ---- Live-calibrated stochastic volatility, fat-tailed shocks & jumps (real 1m stylized facts) ----
        self._vol_log_state: float = 0.0          # AR(1) log-volatility state (volatility clustering)
        self._vol_calib_mult: float = 1.0         # closed-loop multiplier steering SIM 1m sigma -> target
        self._t_df: float = 6.0                   # Student-t degrees of freedom (fat tails)
        self._vol_persist_1m: float = 0.93        # per-minute persistence of log-vol
        self._vol_of_vol: float = 0.32            # stationary std-dev of log-vol
        self._jump_rate_per_min: float = 0.003    # Poisson news/flow jump intensity
        self._target_sigma_1m_bps: float = 0.0    # 0 = no target yet
        self._target_sigma_source: str = "NONE"   # NONE / DAILY_KLINE / LIVE
        self._sim_min_returns: deque[float] = deque(maxlen=240)
        self._sim_min_uvols: deque[float] = deque(maxlen=240)
        self._sim_min_volumes: deque[float] = deque(maxlen=240)
        self._sim_min_series: deque[tuple[str, float]] = deque(maxlen=260)
        self._prev_day_sim_min_series: list[tuple[str, float]] = []
        self._sim_regime_bars: deque[tuple[str, float, float]] = deque(maxlen=260)
        self._prev_day_sim_regime_bars: list[tuple[str, float, float]] = []
        self._last_roll_close: float = 0.0
        self._last_roll_date: str = ""
        self._drill_dirty_min: bool = False
        self._empirical_vol_buckets: list[float] = []
        self._last_lunch_gap_bps: float = 0.0
        self._lunch_reopen_count: int = 0
        self._live_facts: dict[str, float] = {}
        self._live_fv_params: dict[str, float] = {}
        self._live_facts_at: float = 0.0
        self._jump_count: int = 0
        self._ask_trickle_acc: float = 0.0
        self._bid_trickle_acc: float = 0.0
        self._informed_cooldown_steps: int = 0
        self._mm_recenter_to_fv: bool = False
        # Lillo-Mike-Farmer order-splitting trade-sign persistence & orderbook health telemetry
        self._live_sign_acf1: float = 0.08
        self._live_mean_sign_run: float = 2.1
        self._sign_streak_dir: int = 0
        self._sign_streak_rem: int = 0
        self._sim_trade_signs: deque[int] = deque(maxlen=400)
        self._empty_book_steps: int = 0
        # ---- Live-Calibrated Power-Law Minute-Volume Burst & Quiet-Interval State ----
        self._target_vol_p95_med: float = 4.5
        self._target_zero_vol_pct: float = 4.0
        self._vol_burst_log: float = 0.0
        self._minute_activity_mult: float = 1.0

        # ---- Finite Intraday Float & Vacuum State (prevents infinite magic refills!) ----
        self.ask_supply_max_shares: int = 10_000
        self.bid_supply_max_shares: int = 10_000
        self.ask_float_budget_shares: int = 10_000
        self.bid_float_budget_shares: int = 10_000
        self.ask_supply_anchor_cents: int = self.last_price_cents
        self.bid_supply_anchor_cents: int = self.last_price_cents
        self.ask_vacuum_sec: float = 0.0
        self.bid_vacuum_sec: float = 0.0
        self.ask_vacuum_floor_cents: int = self.book.limit_down_cents
        self.bid_vacuum_ceiling_cents: int = self.book.limit_up_cents

        # ---- Adversarial Multi-Agent Game State ----
        self.whale_regime: str = "RANGE_BATTLE"
        self.whale_regime_ticks: int = self.rng.randint(24, 52)
        self.market_regime: str = WHALE_REGIME_LABELS["RANGE_BATTLE"]
        self.last_game_event: str = ""
        self._game_event_ttl: float = 0.0

        # HotMoney follow-through resonance after big aggressive sweep
        self._resonance_dir: int = 0          # +1 bullish chase, -1 bearish stampede
        self._resonance_ticks: int = 0
        self._ofi_score: float = 0.0          # decaying net aggressive lots
        # ---- Cont-Kukanov-Stoikov (CKS) Level-2 OFI & Order-to-Trade Ratio (OTR) Microstructure State ----
        self._prev_l1_bid_c: Optional[int] = None
        self._prev_l1_bid_v: int = 0
        self._prev_l1_ask_c: Optional[int] = None
        self._prev_l1_ask_v: int = 0
        self._cks_ofi_ema: float = 0.0        # normalized [-1, +1] top-of-book order flow imbalance
        self._last_obi_l5: float = 0.0        # normalized [-1, +1] top-5 depth imbalance
        self._ofi_obs_buf: deque[tuple[float, float]] = deque(maxlen=240)  # (ofi_ema_t, mid_cents_t)
        self._l2_quote_events: int = 0
        self._l2_trade_events: int = 0

        # Reactive counter-play targeting user's visible resting walls
        self._user_bait_mode: Optional[str] = None  # "DUMP_INTO_BID" | "SQUEEZE_ASK"
        self._user_bait_price: int = 0
        self._user_bait_ticks: int = 0
        self._front_run_entry_ids: list[str] = []
        self._spoof_entry_id: Optional[str] = None
        self._spoof_ttl: int = 0
        # ---- Authentic Main-Force Tactical Playbook & Rolling Orderflow-vs-Price CVD Divergence State ----
        self._tactical_play_type: str = "NONE"
        self._tactical_play_ticks: int = 0
        self._tactical_play_total: int = 0
        self._tactical_cooldown_ticks: int = 0
        self._tactical_phase: str = "IDLE"
        self._tactical_manual: bool = False
        self._tactical_anchor_cents: int = to_cents(start_p)
        self._tactical_iceberg_id: Optional[str] = None
        self._tactical_events: deque[str] = deque(maxlen=12)
        self._cvd_window: deque[tuple[float, float, str]] = deque(maxlen=80)  # (price, signed_rmb, agent_bucket)
        self._catalyst_rng = random.Random(
            ((seed if seed is not None else (hash(meta.symbol) ^ int(time.time_ns() & 0xFFFFFFFF))) ^ 0xCA7A157) & 0xFFFFFFFF
        )
        # ---- Authentic Call Auction Microstructure State (09:15-09:19:50 test-wall spoof/pull & 09:24/14:59 commitment rush) ----
        self._auction_spoof_ids: list[str] = []
        self._auction_spoof_dir: int = 0
        self._auction_spoof_pulled: bool = False
        self._auction_spoof_planned: bool = False
        self._auction_spoof_lots: int = 0
        self._auction_pull_sec: int = 42
        self._auction_trace: deque[CallAuctionTracePoint] = deque(maxlen=48)
        self._auction_last_trace_sec: int = -99

        self.total_volume_shares: int = 0
        self.total_turnover: float = 0.0
        self._bootstrap_turnover_offset: float = 0.0
        self.outer_lots: int = 0
        self.inner_lots: int = 0
        self.tick_seq: int = 0

        # Live-seeded valuation & real turnover anchors (dynamically scale as simulated price fluctuates!)
        self._val_ref_price: float = start_p
        self._base_pe_ttm: float = 0.0
        self._base_pb: float = 0.0
        self._base_mcap_yi: float = float(meta.float_cap_yi or 0.0)
        self._base_fcap_yi: float = float(meta.float_cap_yi or 0.0)
        self._daily_turnover_rmb: float = float(meta.daily_turnover_yi or 0.0) * 1e8

        # ---- Per-Stock Real Volume DNA & Small/Mid-Cap Visibility ("被看见 -> 散户入场率爆发") State ----
        self.volume_profile: Optional[StockVolumeProfileResponse] = None
        self._adv_5d_rmb: float = self._daily_turnover_rmb
        self._adv_20d_rmb: float = self._daily_turnover_rmb
        self._calibrated_trades_per_min: float = self._default_trades_per_min()
        self._raw_live_trades_per_min: float = 0.0
        self._tick_lots_p25: int = 0
        self._tick_lots_median: int = 0
        self._tick_lots_p75: int = 0
        self._tick_lots_p90: int = 0
        self._base_retail_share: float = 0.65
        self._ths_hot_rank: Optional[int] = None
        self._ths_hot_score: float = 0.0
        self._recent_price_tape: deque[tuple[float, float]] = deque(maxlen=400)  # (sim_elapsed_sec, price)
        self._sim_elapsed_sec: float = 0.0
        self.attention_score: float = self._base_attention_score()
        self.visibility_stage: str = self._visibility_stage_for(self.attention_score)[0]
        self.visibility_label: str = self._visibility_stage_for(self.attention_score)[1]
        self.retail_entry_rate_mult: float = 1.0
        self.retail_fomo_sentiment: float = 0.0
        self.retail_bid_expansion_mult: float = 1.0
        self._last_notified_stage: str = self.visibility_stage
        self._base_ask_supply_max_shares: int = 10_000
        self._base_bid_supply_max_shares: int = 10_000

        # ---- Per-Stock Empirical Intraday 15m Volume Curve & Historical Chip-Density Physics ----
        self._empirical_intraday_buckets: list[float] = []  # 16 normalized 15-min activity weights across 09:30-15:00
        self._empirical_level_weights: list[float] = []     # 5 normalized L1..L5 empirical depth weights from live exchange book
        # ---- Live-Session Continuous Microstructure Mirroring State ----
        self._live_l5_avg_rmb_ema: float = 0.0
        self._live_spread_bps_ema: float = 0.0
        self._live_last_calibrated_at: float = 0.0
        self._live_book_valid_samples: int = 0
        self._live_volume_ratio: float = 1.0
        self._live_change_pct: float = 0.0
        self._live_last_price: float = 0.0
        self._hawkes_burst_scale: float = 1.0
        self._heavy_tail_ratio: float = 3.0
        self._live_buy_aggressor_bias: float = 0.0
        self._live_buy_aggressor_anchor: float = 0.0
        self._live_broken_rate_bias: float = 1.0  # >1.0 when real market broken-board rate spikes, <1.0 when strong sealing
        # Real-time Margin Financing Crowding & Leveraged Unwind Telemetry
        self.margin_crowding_score: float = 0.0
        self.margin_crowding_label: str = "正常"
        self._margin_rz_float_pct: float = 0.0
        self._margin_net_buy_adv_pct: float = 0.0
        self._margin_unwind_active: bool = False
        self._chip_bins: list[tuple[float, float]] = []     # [(bin_price, weight_pct), ...] from real turnover-decay CYQ
        self._chip_cost_high_90: float = 0.0
        self._chip_cost_low_90: float = 0.0
        self._chip_peak_cost: float = 0.0
        self.overhead_chip_pressure: float = 0.0
        self.chip_support_strength: float = 0.0

        # ---- Limit-Up Board State Machine & Sector/Concept Contagion ----
        self.limit_up_touched: bool = False
        self.broken_board_count: int = 0
        self.board_state: str = "NONE"  # NONE / SEALED / BROKEN_BATTLE / RESEALED / BIG_NOODLE_DUMP
        self._reseal_battle_ticks: int = 0
        self._prev_sealed_up: bool = False
        self._seal_trace: deque[BoardSealTracePoint] = deque(maxlen=60)
        self._seal_delta_lots_per_min: float = 0.0
        self._seal_trace_last_sec: float = -10.0
        self.prev_day_board_outcome: str = "NORMAL"  # NORMAL / LIMIT_UP_SEALED / BROKEN_BOARD / LIMIT_DOWN
        self.sector_contagion_boost: float = 0.0
        self.sector_contagion_source: str = ""
        self._close_moc_dir: int = 0
        self._pre_close_auction_cents: int = 0
        # Exact intraday seat buy/sell attribution for Simulated Dragon-Tiger List (仿真龙虎榜买卖前五席位)
        self._seat_flows: dict[str, list[float]] = {}        # seat_key -> [buy_rmb, sell_rmb]
        self._seat_meta: dict[str, tuple[str, str]] = {}     # seat_key -> (seat_name, seat_type)
        self._lhb_history: deque[SimLhbHistoryEntry] = deque(maxlen=8)
        self._lhb_rng: random.Random = random.Random(
            (seed if seed is not None else sum(ord(ch) * (i + 31) for i, ch in enumerate(meta.symbol))) ^ 0x517B4C48
        )
        # Structured Short-Line Sprite Anomaly Stream (同花顺级短线精灵实时异动流)
        self.radar_events: deque[ShortlineRadarEvent] = deque(maxlen=60)
        self._radar_cooldown: dict[str, float] = {}
        self._radar_seq: int = 0
        # Real-time 4-tier A-share Intraday Capital Flow (超大单 / 大单 / 中单 / 小单)
        self._capflow: dict[str, list[float]] = {
            "super_large": [0.0, 0.0],
            "large": [0.0, 0.0],
            "medium": [0.0, 0.0],
            "small": [0.0, 0.0],
        }
        self._capflow_curve: deque[SimCapitalFlowPoint] = deque(maxlen=240)

        self.ticks: deque[TickTrade] = deque(maxlen=250)
        self.intraday: list[IntradayPoint] = []
        self.klines_1m: list[KlineBar] = []
        self.klines_5m: list[KlineBar] = []
        self.klines_15m: list[KlineBar] = []
        self.klines_1d: list[KlineBar] = []
        self._sim_session_bars_1m: list[KlineBar] = []
        # Rolling multi-day 5m archive (up to 15 simulated trading days) so 5m/15m/30m/60m/120m stay 100% seamless across 切次日!
        self._sim_multi_day_5m: deque[KlineBar] = deque(maxlen=48 * 15)
        # Dedicated per-simulated-day OHLCV bars preserved across live history hydrations so 切次日 NEVER overlaps candles!
        self._sim_daily_bars: list[KlineBar] = []

        # Authentic A-share Exchange Clock (starts at 10:15:00 CST inside morning continuous session!)
        today_cn = datetime.now(CST).replace(hour=10, minute=15, second=0, microsecond=0)
        self.sim_clock: datetime = today_cn
        self._last_bar_minute: int = today_cn.minute
        self._bar_vol_lots: int = 0
        self._bar_turnover: float = 0.0

        # Institutional TWAP flow wave
        self._inst_dir: int = 0
        self._inst_remaining_ticks: int = 0
        self._hawkes_intensity: float = 1.0  # self-exciting activity burst multiplier

        self._seed_historical_series()
        # Universal All-Stock Multi-Day Main-Force K-Line Crafting Engine (isolated RNG so micro-tick seeds stay invariant;
        # live unseeded sessions mix wall-clock entropy so every live session runs an original non-repeating market wave!)
        base_camp_seed = sum(ord(ch) * (i + 17) for i, ch in enumerate(meta.symbol)) * 131 + 2026
        if seed is None and "PYTEST_CURRENT_TEST" not in os.environ:
            camp_seed = base_camp_seed ^ (time.time_ns() & 0xFFFFFFFF)
        else:
            camp_seed = base_camp_seed
        self.kline_campaign: MainForceKlineCampaign = MainForceKlineCampaign(
            symbol=meta.symbol,
            cap_tier=self._cap_tier(),
            limit_pct=meta.limit_pct,
            initial_price=start_p,
            rng=random.Random(camp_seed),
        )
        if self.klines_1d:
            self.kline_campaign.sync_from_history(self.klines_1d, cap_tier=self._cap_tier())
        self._seed_orderbook()

    @property
    def session_phase(self) -> SessionPhase:
        return phase_for_hhmmss(self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second)

    @property
    def sim_time_str(self) -> str:
        return self.sim_clock.strftime("%H:%M:%S")

    def _set_game_event(self, regime: str, msg: str, ttl: float = 16.0) -> None:
        self.market_regime = regime
        self.last_game_event = msg
        self._game_event_ttl = ttl

    def _emit_radar_event(
        self,
        event_type: str,
        label_cn: str,
        direction: str,
        detail: str,
        amount_rmb: float = 0.0,
        cooldown_sec: float = 4.0,
    ) -> None:
        """Append a structured Short-Line Sprite anomaly event with per-type spam cooldown."""
        now_sim = self._sim_elapsed_sec
        last_sim = self._radar_cooldown.get(event_type, -1e9)
        if cooldown_sec > 0 and (now_sim - last_sim) < cooldown_sec:
            return
        self._radar_cooldown[event_type] = now_sim
        self._radar_seq += 1
        lp = from_cents(self.last_price_cents)
        pc = max(0.01, self.meta.prev_close)
        chg_pct = round(((lp - pc) / pc) * 100.0, 2)
        self.radar_events.appendleft(
            ShortlineRadarEvent(
                event_id=f"{self.meta.symbol}-{self._radar_seq}",
                symbol=self.meta.symbol,
                name=self.meta.name,
                cap_tier=self._cap_tier(),
                time_str=self.sim_time_str,
                timestamp=time.time(),
                event_type=event_type,  # type: ignore[arg-type]
                label_cn=label_cn,
                direction=direction,  # type: ignore[arg-type]
                price=lp,
                change_pct=chg_pct,
                amount_rmb=round(float(amount_rmb), 2),
                detail=detail,
            )
        )

    def _effective_daily_turnover_rmb(self) -> float:
        """Estimate full-day RMB turnover from live turnover / float cap / meta fallback."""
        fcap_yi = max(0.0, self._base_fcap_yi or self.meta.float_cap_yi)
        if self._daily_turnover_rmb > 0:
            return self._daily_turnover_rmb
        if fcap_yi > 0:
            return fcap_yi * 1e8 * 0.012
        # Fallback for unit tests that only supply base_liquidity_lots without cap/turnover
        p = max(1.0, from_cents(self.last_price_cents))
        lvl_rmb = max(1, self.meta.base_liquidity_lots) * 100.0 * p
        return max(30_000_000.0, lvl_rmb * 180.0)

    def _band_1pct_rmb(self) -> float:
        """
        True Kyle's Lambda / Market Depth: RMB required to move this stock by 1% in one instant sweep.
        - Micro-cap / ST (e.g. ST华谊 35亿 float, 0.31亿/day) -> ~12万/1% (100万 smashes -7%~-10%!)
        - Small-cap (30亿 float, 0.5亿/day) -> ~23万/1%
        - Mid-cap (800亿 float, 20亿/day) -> ~880万/1%
        - Large/Mega-cap (茅台/宁德/招行/工行) -> ~2,200万~4,800万/1% (deep institutional counterparties!)
        """
        mult = PROFILE_PARAMS[self.liquidity_profile]["depth_mult"]
        fcap_yi = max(0.0, self._base_fcap_yi or self.meta.float_cap_yi)
        if self._daily_turnover_rmb > 0 or fcap_yi > 0:
            turn_rmb = self._effective_daily_turnover_rmb()
            raw = turn_rmb * 0.0038 + fcap_yi * 1_500.0
            if self.meta.board == "ST" or "ST" in self.meta.name.upper():
                raw *= 0.68
            return max(60_000.0, min(150_000_000.0, raw * mult))
        # Unit-test fallback when neither cap nor turnover was provided
        p = max(1.0, from_cents(self.last_price_cents))
        return max(120_000.0, max(1, self.meta.base_liquidity_lots) * 100.0 * p * 5.0 * mult)

    def _cap_tier(self) -> str:
        """Classify active stock into MICRO / SMALL / MID / MEGA liquidity regime."""
        b = self._band_1pct_rmb()
        if b < 450_000.0:
            return "MICRO"
        if b < 3_000_000.0:
            return "SMALL"
        if b < 15_000_000.0:
            return "MID"
        return "MEGA"

    def _init_supply_budgets(self) -> None:
        """Calibrate finite intraday sell/buy float budgets strictly to market-cap tier & visible depth."""
        params = PROFILE_PARAMS[self.liquidity_profile]
        tier = self._cap_tier()
        # Micro/small caps have fragile, scarce intraday float; mega-caps have deep institutional replenishment!
        tier_reserve_scale = {"MICRO": 0.28, "SMALL": 0.60, "MID": 1.25, "MEGA": 2.65}[tier]
        rm = params["reserve_mult"] * tier_reserve_scale
        base_lots = self._base_level_lots()
        min_side = max(400, base_lots * 100 * 6)
        cur_ask = max(min_side, self.book.total_mkt_volume(Side.SELL))
        cur_bid = max(min_side, self.book.total_mkt_volume(Side.BUY))
        self.ask_supply_max_shares = max(600, int(cur_ask * (1.0 + rm)) // 100 * 100)
        self.bid_supply_max_shares = max(600, int(cur_bid * (1.0 + rm)) // 100 * 100)
        self._base_ask_supply_max_shares = self.ask_supply_max_shares
        self._base_bid_supply_max_shares = self.bid_supply_max_shares
        self.ask_float_budget_shares = self.ask_supply_max_shares
        self.bid_float_budget_shares = self.bid_supply_max_shares
        self.ask_supply_anchor_cents = self.last_price_cents
        self.bid_supply_anchor_cents = self.last_price_cents
        self.ask_vacuum_sec = 0.0
        self.bid_vacuum_sec = 0.0
        self.ask_vacuum_floor_cents = self.book.limit_down_cents
        self.bid_vacuum_ceiling_cents = self.book.limit_up_cents

    def _default_trades_per_min(self) -> float:
        """Baseline per-stock trade arrival cadence (prints/min) before live Tencent tick profile arrives."""
        tier = self._cap_tier()
        turn_yi = self._effective_daily_turnover_rmb() / 1e8
        base_map = {"MICRO": 3.5, "SMALL": 7.5, "MID": 14.5, "MEGA": 20.0}
        base = base_map.get(tier, 10.0)
        if turn_yi > 0:
            est = 2.2 + 4.8 * math.log1p(turn_yi * 2.4)
            return round(max(1.8, min(36.0, 0.5 * base + 0.5 * est)), 2)
        return base

    def _discovery_elasticity(self) -> float:
        """Small/mid-cap stocks exhibit far stronger visibility & retail inflow elasticity when pulled up!"""
        return {"MICRO": 1.65, "SMALL": 1.35, "MID": 0.95, "MEGA": 0.35}[self._cap_tier()]

    def _base_attention_score(self) -> float:
        tier_base = {"MICRO": 10.0, "SMALL": 16.0, "MID": 28.0, "MEGA": 46.0}[self._cap_tier()]
        if self._ths_hot_rank is not None:
            if self._ths_hot_rank <= 10:
                return max(tier_base, 74.0)
            if self._ths_hot_rank <= 30:
                return max(tier_base, 58.0)
            if self._ths_hot_rank <= 100:
                return max(tier_base, 42.0)
        return tier_base

    @staticmethod
    def _visibility_stage_for(
        score: float,
        is_limit_up: bool = False,
        chg_pct: Optional[float] = None,
    ) -> tuple[str, str]:
        if is_limit_up:
            return "LIMIT_BOARD_FOCUS", "涨停焦点·全网聚焦"
        if score >= 92.0:
            if chg_pct is not None and chg_pct <= -1.0:
                return "LIMIT_BOARD_FOCUS", "跌幅榜焦点·全网围观"
            if chg_pct is not None and chg_pct < 1.5:
                return "LIMIT_BOARD_FOCUS", "全网焦点·巨量换手"
            return "LIMIT_BOARD_FOCUS", "涨停焦点·全网聚焦"
        if score >= 74.0:
            if chg_pct is not None and chg_pct <= -1.0:
                return "HOT_RANK_FRENZY", "跌幅热榜·恐慌博弈"
            return "HOT_RANK_FRENZY", "人气热榜爆火·散户狂涌"
        if score >= 50.0:
            if chg_pct is not None and chg_pct <= -1.0:
                return "GAINERS_LIST", "跌幅榜异动·放量博弈"
            if chg_pct is not None and chg_pct < 1.5:
                return "GAINERS_LIST", "盘中异动榜·热度升温"
            return "GAINERS_LIST", "登上涨幅榜·被市场看见"
        if score >= 26.0:
            return "RADAR_ALERT", "短线精灵异动·资金关注"
        return "UNNOTICED", "冷门潜伏·交投清淡"

    def _estimate_live_attention_mult(self) -> float:
        """
        Estimate the attention-driven trade-frequency multiplier ALREADY baked into today's live observed
        `real_trades_per_min` so de-boosting to cold 1.0x baseline prevents double-counting live rallies/surges.
        """
        tier = self._cap_tier()
        elast = self._discovery_elasticity()
        lim_pct = max(5.0, self.meta.limit_pct * 100.0)
        chg = float(self._live_change_pct)
        vr = float(self._live_volume_ratio)
        gain_frac = max(0.0, chg) / lim_pct
        drop_frac = max(0.0, -chg) / lim_pct
        rally_b = min(84.0, (gain_frac ** 1.15) * 62.0 * elast) if gain_frac >= 0.15 else 0.0
        panic_b = min(58.0, (drop_frac ** 1.15) * 44.0 * min(1.3, elast)) if drop_frac >= 0.25 else 0.0
        vol_b = min(14.0, max(0.0, (vr - 1.55) * 5.0))
        base_att = self._base_attention_score()
        live_att = min(100.0, base_att + max(rally_b, panic_b) + vol_b)
        if gain_frac >= 0.985:
            live_att = max(live_att, 95.0)
        excess = max(0.0, live_att - base_att)
        if excess <= 0.01:
            return 1.0
        if tier in ("MICRO", "SMALL"):
            mult = min(6.5, 1.0 + (excess / 14.0) ** 1.38 * 1.15)
        elif tier == "MID":
            mult = min(4.8, 1.0 + (excess / 18.0) ** 1.25 * 0.95)
        else:
            mult = min(2.6, 1.0 + (excess / 25.0) * 0.85)
        return round(max(1.0, mult), 3)

    def _recompute_cold_base_tpm(self) -> None:
        """Idempotently de-boost raw live trades/min by the live attention multiplier already present in live tape."""
        if self._raw_live_trades_per_min <= 0:
            return
        live_mult = self._estimate_live_attention_mult()
        self._calibrated_trades_per_min = round(
            max(1.2, min(42.0, self._raw_live_trades_per_min / live_mult)),
            2,
        )

    def apply_volume_profile(self, profile: StockVolumeProfileResponse) -> None:
        """Inject real Tencent tick-tape + 20D K-line + 同花顺人气榜 DNA into this SimStockEngine!"""
        self.volume_profile = profile
        self._adv_5d_rmb = max(0.0, float(profile.adv_5d_rmb))
        self._adv_20d_rmb = max(0.0, float(profile.adv_20d_rmb))
        if profile.float_cap_yi > 0:
            self._base_fcap_yi = profile.float_cap_yi
            self.meta.float_cap_yi = profile.float_cap_yi
        # Blend real multi-day ADV with current day turnover to avoid single-day distortion
        multi_adv = 0.62 * self._adv_5d_rmb + 0.38 * self._adv_20d_rmb if self._adv_5d_rmb > 0 else self._adv_20d_rmb
        if multi_adv > 0:
            if self._daily_turnover_rmb > 0:
                self._daily_turnover_rmb = max(multi_adv * 0.72, 0.55 * multi_adv + 0.45 * self._daily_turnover_rmb)
            else:
                self._daily_turnover_rmb = multi_adv
            self.meta.daily_turnover_yi = round(self._daily_turnover_rmb / 1e8, 3)

        was_uncalibrated = self._tick_lots_median <= 0
        self._raw_live_trades_per_min = round(max(1.5, min(42.0, float(profile.real_trades_per_min))), 2)
        self._tick_lots_p25 = max(1, int(profile.tick_lots_p25))
        self._tick_lots_median = max(self._tick_lots_p25, int(profile.tick_lots_median))
        self._tick_lots_p75 = max(self._tick_lots_median, int(profile.tick_lots_p75))
        self._tick_lots_p90 = max(self._tick_lots_p75, int(profile.tick_lots_p90))
        if was_uncalibrated and self._tick_lots_median > 0 and self.ticks:
            # Flush stale pre-calibration boot ticks (strictly preserving every user fill!) so L2 tape immediately
            # reflects authentic empirical Tencent tick quantiles without a 3-minute cold-start drag!
            self.ticks = deque((t for t in self.ticks if t.involves_user), maxlen=self.ticks.maxlen)
            self._sim_trade_signs.clear()
        self._base_retail_share = max(0.25, min(0.92, float(profile.retail_trade_share_pct) / 100.0))
        self._ths_hot_rank = profile.ths_hot_rank
        self._ths_hot_score = float(profile.ths_hot_score or 0.0)
        self._recompute_cold_base_tpm()

        # Calibrate per-second volatility directly from real 20D daily volatility (240 min = 14400 sec)
        if profile.realized_vol_20d_pct > 0:
            real_sec_vol = (profile.realized_vol_20d_pct / 100.0) / math.sqrt(14400.0)
            self.sec_vol = max(0.000055, min(0.00042, real_sec_vol))

        # Re-anchor baseline attention (preserve any higher live breakout attention already earned!)
        base_att = self._base_attention_score()
        self.attention_score = max(self.attention_score, base_att)
        cur_chg = ((from_cents(self.last_price_cents) - max(0.01, self.meta.prev_close)) / max(0.01, self.meta.prev_close)) * 100.0
        st, lbl = self._visibility_stage_for(self.attention_score, chg_pct=cur_chg)
        self.visibility_stage, self.visibility_label = st, lbl
        if profile.real_level_weights and len(profile.real_level_weights) == 5 and (profile.real_l1_share_pct <= 78.0):
            raw_w = [max(0.14, min(3.6, float(w))) for w in profile.real_level_weights]
            wm = sum(raw_w) / len(raw_w)
            self._empirical_level_weights = [round(w / max(1e-6, wm), 3) for w in raw_w]
        if profile.real_l1_to_l5_rmb > 0 and 0 < profile.real_l1_share_pct <= 72.0:
            if self._live_l5_avg_rmb_ema <= 0:
                self._live_l5_avg_rmb_ema = float(profile.real_l1_to_l5_rmb)
            else:
                self._live_l5_avg_rmb_ema = 0.6 * self._live_l5_avg_rmb_ema + 0.4 * float(profile.real_l1_to_l5_rmb)
        if profile.real_spread_bps > 0 and 0 < profile.real_l1_share_pct <= 72.0:
            self._live_spread_bps_ema = float(profile.real_spread_bps) if self._live_spread_bps_ema <= 0 else (
                0.6 * self._live_spread_bps_ema + 0.4 * float(profile.real_spread_bps)
            )
        # Calibrate Hawkes cluster burstiness, Pareto tail ratio & empirical buy-aggressor tilt from live tick tape!
        if profile.tick_burstiness_cv > 0:
            self._hawkes_burst_scale = round(max(0.65, min(2.2, 0.55 + 0.55 * float(profile.tick_burstiness_cv))), 3)
        if profile.heavy_tail_ratio > 0:
            self._heavy_tail_ratio = round(max(1.2, min(18.0, float(profile.heavy_tail_ratio))), 2)
        if 0.0 <= profile.empirical_buy_aggressor_pct <= 100.0:
            raw_b = round(max(-0.38, min(0.38, (float(profile.empirical_buy_aggressor_pct) - 50.0) / 100.0)), 3)
            self._live_buy_aggressor_anchor = raw_b
            self._live_buy_aggressor_bias = raw_b
        if hasattr(profile, "empirical_sign_acf1"):
            self._live_sign_acf1 = round(max(-0.15, min(0.55, float(profile.empirical_sign_acf1))), 3)
        if hasattr(profile, "empirical_mean_sign_run") and float(profile.empirical_mean_sign_run) > 0:
            self._live_mean_sign_run = round(max(1.3, min(4.5, float(profile.empirical_mean_sign_run))), 2)

    def _calibrate_level_weights_from_book(
        self,
        asks: list[OrderBookLevel],
        bids: list[OrderBookLevel],
        last_price: float = 0.0,
    ) -> tuple[bool, float, float]:
        """Extract normalized L1..L5 depth shape strictly from valid continuous-trading 5-level exchange orderbook."""
        ask_pairs = [(float(l.price), int(l.volume)) for l in asks[:5] if l.price > 0 and l.volume > 0]
        bid_pairs = [(float(l.price), int(l.volume)) for l in bids[:5] if l.price > 0 and l.volume > 0]
        ok, avg_l5, _l1_pct, spr_bps, weights = validate_continuous_orderbook(
            asks=ask_pairs,
            bids=bid_pairs,
            last_price=last_price or from_cents(self.last_price_cents),
            limit_down=self.meta.limit_down,
            limit_up=self.meta.limit_up,
            max_l1_share_pct=82.0,
        )
        if not ok:
            return False, 0.0, 0.0
        self._empirical_level_weights = weights
        if avg_l5 > 0:
            self._live_l5_avg_rmb_ema = avg_l5 if self._live_l5_avg_rmb_ema <= 0 else (0.55 * self._live_l5_avg_rmb_ema + 0.45 * avg_l5)
        if spr_bps > 0:
            self._live_spread_bps_ema = spr_bps if self._live_spread_bps_ema <= 0 else (0.55 * self._live_spread_bps_ema + 0.45 * spr_bps)
        self._live_book_valid_samples += 1
        return True, avg_l5, spr_bps

    def _level_shape_mult(self, level_idx: int, tier: str) -> float:
        """Blend per-stock empirical 5-level depth shape (75%) with authentic A-share touch-clustered prior (25%)."""
        # Empirical Chinese A-share L1..L5 books cluster at the touch (L1 ~24-32%, L4-L5 slope ~0.45-0.75)
        # because FIFO queue priority concentrates active quotes at L1/L2 while L1 also absorbs taker flow.
        curve = (1.12, 1.00, 0.88, 0.78, 0.72) if tier == "MEGA" else (1.06, 0.96, 0.84, 0.74, 0.66)
        prior = curve[level_idx] if 0 <= level_idx < len(curve) else max(0.50, curve[-1] - 0.04 * (level_idx - 4))
        if 0 <= level_idx < len(self._empirical_level_weights):
            emp = self._empirical_level_weights[level_idx] * (1.02 if tier == "MEGA" else 1.00)
            w_emp = 0.94 if self._live_book_valid_samples >= 2 else (0.82 if self._live_book_valid_samples == 1 else 0.75)
            return round(w_emp * emp + (1.0 - w_emp) * prior, 3)
        return prior

    def _calibrate_from_klines(self, bars: list[KlineBar]) -> None:
        """Fast local calibration from 20-day daily K-lines even before tick-profile network call finishes."""
        valid = [b for b in bars if b.close > 0][-20:]
        if len(valid) < 5:
            return
        turns = [b.turnover if b.turnover > 0 else (b.volume_lots * 100.0 * b.close) for b in valid]
        adv20 = sum(turns) / len(turns)
        adv5 = sum(turns[-5:]) / min(5, len(turns))
        self._adv_20d_rmb = adv20
        self._adv_5d_rmb = adv5
        # Default 1m volatility target from real 20D daily close-to-close volatility (until live minute data arrives).
        # ~78% of daily variance accrues intraday in A-shares; 1m bars carry ~15% extra microstructure noise.
        closes = [b.close for b in valid]
        d_rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
        if len(d_rets) >= 5 and self._target_sigma_source != "LIVE":
            m_d = sum(d_rets) / len(d_rets)
            sd_d = math.sqrt(sum((r - m_d) ** 2 for r in d_rets) / (len(d_rets) - 1))
            if sd_d > 0:
                self._target_sigma_1m_bps = round(max(2.0, min(120.0, sd_d * math.sqrt(0.78 / 240.0) * 1.15 * 10_000.0)), 3)
                self._target_sigma_source = "DAILY_KLINE"
        if self._daily_turnover_rmb <= 0:
            self._daily_turnover_rmb = 0.6 * adv5 + 0.4 * adv20
        else:
            self._daily_turnover_rmb = 0.5 * (0.6 * adv5 + 0.4 * adv20) + 0.5 * self._daily_turnover_rmb
        self.meta.daily_turnover_yi = round(self._daily_turnover_rmb / 1e8, 3)
        if self.volume_profile is None:
            self._calibrated_trades_per_min = self._default_trades_per_min()
        # Calibrate historical turnover-decay Chip Distribution (筹码峰解套抛压与筹码支撑位!)
        try:
            from backend.engine.chip_profile import compute_chip_distribution

            cp = compute_chip_distribution(
                meta=self.meta,
                bars=bars,
                current_price=from_cents(self.last_price_cents),
                num_bins=36,
            )
            if cp.bins:
                self._chip_bins = [(b.price, b.pct) for b in cp.bins]
                self._chip_cost_high_90 = cp.cost_high_90
                self._chip_cost_low_90 = cp.cost_low_90
                self._chip_peak_cost = cp.peak_cost
                self._refresh_chip_pressure_at(from_cents(self.last_price_cents))
        except Exception:
            pass
        # Sync the multi-day Main-Force K-Line Campaign directly to real historical MA5/10/20 & 20-day box!
        try:
            self.kline_campaign.sync_from_history(
                bars,
                cap_tier=self._cap_tier(),
                prev_day_board_outcome=self.prev_day_board_outcome,
            )
        except Exception:
            pass

    def _calibrate_empirical_intraday_curve(self, intraday_pts: list[IntradayPoint]) -> None:
        """Extract this stock's own 16x15min empirical intraday volume AND decoupled volatility curves from real minute bars."""
        if len(intraday_pts) < 40:
            return
        buckets = [0.0] * 16
        vol_buckets = [0.0] * 16
        counts = [0] * 16
        vol_counts = [0] * 16
        prev_p = 0.0
        for pt in intraday_pts:
            try:
                hh, mm = map(int, pt.time_str[:5].split(":"))
                tot = hh * 60 + mm
                if 9 * 60 + 30 <= tot < 11 * 60 + 30:
                    sess_m = tot - (9 * 60 + 30)
                elif 13 * 60 <= tot <= 15 * 60:
                    sess_m = 120 + min(119, tot - 13 * 60)
                else:
                    continue
                b_idx = max(0, min(15, sess_m // 15))
                buckets[b_idx] += max(0.0, float(pt.volume_lots))
                counts[b_idx] += 1
                if pt.price > 0:
                    if prev_p > 0 and tot != 13 * 60:
                        vol_buckets[b_idx] += abs(math.log(pt.price / prev_p))
                        vol_counts[b_idx] += 1
                    prev_p = pt.price
            except Exception:
                continue
        filled = [buckets[i] / counts[i] for i in range(16) if counts[i] > 0]
        if len(filled) >= 4:
            mean_v = sum(filled) / len(filled)
            if mean_v > 1e-6:
                norm: list[float] = []
                for i in range(16):
                    if counts[i] > 0:
                        rel = (buckets[i] / counts[i]) / mean_v
                        norm.append(round(max(0.35, min(4.4, rel)), 3))
                    else:
                        norm.append(1.0)
                self._empirical_intraday_buckets = norm
        v_filled = [vol_buckets[i] / vol_counts[i] for i in range(16) if vol_counts[i] > 0]
        if len(v_filled) >= 4:
            mean_r = sum(v_filled) / len(v_filled)
            if mean_r > 1e-9:
                v_norm: list[float] = []
                for i in range(16):
                    if vol_counts[i] > 0:
                        rel = (vol_buckets[i] / vol_counts[i]) / mean_r
                        v_norm.append(round(max(0.42, min(3.6, rel)), 3))
                    else:
                        v_norm.append(1.0)
                self._empirical_vol_buckets = v_norm

    def _stock_intraday_vol_mult(self, hour: int, minute: int) -> float:
        """Blend this stock's real empirical 15-min volatility curve (75%) with decoupled A-share volatility prior (25%)."""
        prior = intraday_volatility_profile_mult(hour, minute)
        if len(self._empirical_vol_buckets) != 16:
            return prior
        tot = hour * 60 + minute
        if 9 * 60 + 30 <= tot < 11 * 60 + 30:
            sess_m = tot - (9 * 60 + 30)
        elif 13 * 60 <= tot <= 15 * 60:
            sess_m = 120 + min(119, tot - 13 * 60)
        else:
            return prior
        emp = self._empirical_vol_buckets[max(0, min(15, sess_m // 15))]
        return round(0.75 * emp + 0.25 * prior, 3)

    def _uvol_full_rms(self) -> float:
        """Exact full-session RMS of `_stock_intraday_vol_mult` across all 16 fifteen-minute trading buckets."""
        if len(self._empirical_vol_buckets) != 16:
            return 1.08
        sq = 0.0
        for i, b in enumerate(self._empirical_vol_buckets):
            tot = (9 * 60 + 30 + i * 15 + 7) if i < 8 else (13 * 60 + (i - 8) * 15 + 7)
            prior = intraday_volatility_profile_mult(tot // 60, tot % 60)
            v = 0.75 * b + 0.25 * prior
            sq += v * v
        return round(max(0.75, math.sqrt(sq / 16.0)), 4)

    def _stock_intraday_mult(self, hour: int, minute: int) -> float:
        """Blend this stock's real empirical 15-min volume curve (75%) with smooth A-share U-curve prior (25%)."""
        prior = intraday_volume_profile_mult(hour, minute)
        if len(self._empirical_intraday_buckets) != 16:
            return prior
        tot = hour * 60 + minute
        if 9 * 60 + 30 <= tot < 11 * 60 + 30:
            sess_m = tot - (9 * 60 + 30)
        elif 13 * 60 <= tot <= 15 * 60:
            sess_m = 120 + min(119, tot - 13 * 60)
        else:
            return prior
        emp = self._empirical_intraday_buckets[max(0, min(15, sess_m // 15))]
        return round(0.75 * emp + 0.25 * prior, 3)

    def _refresh_chip_pressure_at(self, price: float) -> tuple[float, float]:
        """
        Compute live overhead trapped-supply pressure (0..1) and underneath chip support strength (0..1)
        from this stock's real historical turnover-decay chip histogram!
        - When price approaches a dense trapped chip zone [price, price*1.035], trapped holders wake up to sell ("解套抛压").
        - When price breaks cleanly ABOVE cost_high_90 ("上方无套牢盘"), overhead pressure collapses to ~0!
        """
        if not self._chip_bins or price <= 0:
            self.overhead_chip_pressure = 0.0
            self.chip_support_strength = 0.0
            return 0.0, 0.0

        # Overhead trapped supply within [price * 0.995, price * 1.04]
        ov_pct = sum(w for p, w in self._chip_bins if price * 0.995 <= p <= price * 1.04)
        # Underlying chip support within [price * 0.96, price * 0.998]
        sup_pct = sum(w for p, w in self._chip_bins if price * 0.96 <= p < price * 0.998)

        # Clean breakout above 90% cost ceiling => virtually zero trapped overhead supply!
        if self._chip_cost_high_90 > 0 and price > self._chip_cost_high_90 * 1.005:
            ov_pct *= 0.25

        ov_score = round(min(1.0, ov_pct / 28.0), 3)
        sup_score = round(min(1.0, sup_pct / 28.0), 3)
        self.overhead_chip_pressure = ov_score
        self.chip_support_strength = sup_score
        return ov_score, sup_score

    def _limit_up_seal_metrics(self) -> tuple[float, float, str]:
        """Compute authentic A-share Limit-Up Seal Strength: 封成比 (seal/turnover) & 封流比 (seal/float_cap)."""
        bb = self.book.best_bid_cents()
        if len(self.book.asks) > 0 or bb != self.book.limit_up_cents:
            return 0.0, 0.0, ""
        b1 = self.book.bids.get(bb)
        seal_sh = b1.visible_total_qty if b1 else 0
        seal_rmb = seal_sh * from_cents(self.book.limit_up_cents)
        turn_base = max(self.total_turnover, self._adv_5d_rmb * 0.35, 10_000_000.0)
        s_to_turn = round((seal_rmb / turn_base) * 100.0, 2)
        fcap_rmb = max(0.0, (self._base_fcap_yi or self.meta.float_cap_yi) * 1e8)
        s_to_float = round((seal_rmb / fcap_rmb) * 100.0, 2) if fcap_rmb > 0 else 0.0
        if s_to_turn >= 15.0 or s_to_float >= 3.0:
            lbl = "铁板强封"
        elif s_to_turn >= 6.0 or s_to_float >= 1.2:
            lbl = "稳固封板"
        else:
            lbl = "弱封分歧(谨防炸板)"
        return s_to_turn, s_to_float, lbl

    def _rapid_3m_change_pct(self) -> float:
        cur_p = from_cents(self.last_price_cents)
        if not self._recent_price_tape or cur_p <= 0:
            return 0.0
        cutoff = self._sim_elapsed_sec - 180.0
        ref_p = self._recent_price_tape[0][1]
        for ts, px in self._recent_price_tape:
            if ts >= cutoff:
                ref_p = px
                break
        return round(((cur_p - ref_p) / max(0.01, ref_p)) * 100.0, 2)

    def _update_market_attention(self, dt_sec: float) -> None:
        """
        Authentic A-Share Small/Mid-Cap Visibility & Retail Discovery Engine ("拉升 -> 被看见 -> 散户入场率爆发"):
        - Pulling a small/mid-cap stock up +3% -> +5% -> +8% (or rapid 3m surge) lights up 同花顺短线精灵 / 涨幅榜 / 人气热榜!
        - Attention jumps quickly as terminal alerts flash and decays slowly (sticky eyeballs!).
        - Positive breakout attention surges `retail_entry_rate_mult` (up to 10x on MICRO/SMALL) AND injects fresh outside
          retail chase liquidity into the bid book (`retail_bid_expansion_mult`), while negative crash attention drives
          panic stop-loss selling with ZERO fake chase bids!
        """
        clock_adv = max(1.0, round(dt_sec * 2.0))
        self._sim_elapsed_sec += clock_adv
        lp = from_cents(self.last_price_cents)
        pc = max(0.01, self.meta.prev_close)
        chg_pct = ((lp - pc) / pc) * 100.0
        self._recent_price_tape.append((self._sim_elapsed_sec, lp))
        rapid_3m = self._rapid_3m_change_pct()

        tier = self._cap_tier()
        elast = self._discovery_elasticity()
        lim_pct = max(5.0, self.meta.limit_pct * 100.0)
        gain_frac = max(0.0, chg_pct) / lim_pct  # 0.0 .. 1.0 (1.0 = limit-up!)
        drop_frac = max(0.0, -chg_pct) / lim_pct

        is_lim_up = (self.last_price_cents >= self.book.limit_up_cents and len(self.book.asks) == 0)

        # 1. Rally visibility discovery boost (non-linear S-curve: small/mid-caps explode into view past +3%..+7%!)
        rally_boost = 0.0
        if gain_frac >= 0.15:
            # Smoothly rises: at 30% of limit (+3% main / +6% ChiNext) -> ~24*elast; at 60% (+6% main) -> ~54*elast; at 90% -> ~78*elast
            rally_boost = min(84.0, (gain_frac ** 1.15) * 62.0 * elast)
        if rapid_3m >= 1.5:
            # 短线精灵 "火箭发射 / 快速拉升" instant discovery spark!
            rally_boost += min(28.0, (rapid_3m - 1.2) * 9.5 * min(1.4, elast))

        # 2. Crash panic visibility (跌幅榜 / 高台跳水 -> panic eyeballs, NEGATIVE sentiment!)
        panic_boost = 0.0
        if drop_frac >= 0.25:
            panic_boost = min(58.0, (drop_frac ** 1.15) * 44.0 * min(1.3, elast))
        if rapid_3m <= -1.5:
            panic_boost += min(22.0, (abs(rapid_3m) - 1.2) * 8.0)

        # 3. Live turnover surge amplification (normalized by exact intraday cumulative volume pace, subtracting
        #    any carried-over prior-day closing turnover when after-hours boot rolled sim_clock to next-day 09:30!)
        base_adv = max(10_000_000.0, self._adv_5d_rmb or self._effective_daily_turnover_rmb())
        cum_frac = max(
            0.08,
            cumulative_intraday_volume_frac(self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second),
        )
        sim_session_turn = max(0.0, self.total_turnover - self._bootstrap_turnover_offset)
        pace_ratio = sim_session_turn / max(1.0, base_adv * cum_frac)
        vol_boost = min(14.0, max(0.0, (pace_ratio - 1.55) * 5.0))

        base_att = self._base_attention_score()
        contagion_add = max(0.0, min(26.0, float(self.sector_contagion_boost)))
        target_att = min(100.0, base_att + max(rally_boost, panic_boost) + vol_boost + contagion_add)
        if is_lim_up:
            target_att = max(target_att, 95.0)

        # Asymmetric sticky eyeballs: attention climbs FAST when discovered (tau_up ~ 5s), cools SLOWLY (tau_down ~ 150s)
        if target_att >= self.attention_score:
            alpha = min(0.45, clock_adv / 5.0)
        else:
            alpha = min(0.08, clock_adv / 150.0)
        self.attention_score = round(max(5.0, min(100.0, self.attention_score + (target_att - self.attention_score) * alpha)), 2)

        # 4. Retail FOMO vs Panic sentiment (-1.0 .. +1.0)
        if rally_boost >= panic_boost and (chg_pct >= 1.5 or rapid_3m >= 1.2):
            sent_tgt = min(1.0, (gain_frac * 0.85) + max(0.0, rapid_3m) * 0.14 + (contagion_add * 0.008))
        elif contagion_add >= 6.0 and panic_boost <= 0.1 and chg_pct > -1.0:
            # Sector leader rally spills positive FOMO onto same-sector/concept small/mid-cap peers ("板块龙头补涨跟风")!
            sent_tgt = min(0.42, contagion_add * 0.018)
        elif panic_boost > rally_boost and (chg_pct <= -1.5 or rapid_3m <= -1.2):
            sent_tgt = -min(1.0, (drop_frac * 0.90) + max(0.0, -rapid_3m) * 0.14)
        else:
            sent_tgt = 0.0
        self.retail_fomo_sentiment = round(self.retail_fomo_sentiment * 0.82 + sent_tgt * 0.18, 3)

        # 5. Compute Retail Entry Rate Multiplier (1.0x cold -> 2.5x radar -> 5x gainers -> 8-10x hot frenzy on small/mid!)
        excess_att = max(0.0, self.attention_score - base_att)
        if tier in ("MICRO", "SMALL"):
            # Cold micro-cap: huge relative retail entry explosion once discovered!
            self.retail_entry_rate_mult = round(min(11.0, 1.0 + (excess_att / 14.0) ** 1.38 * 1.15), 2)
        elif tier == "MID":
            self.retail_entry_rate_mult = round(min(6.5, 1.0 + (excess_att / 18.0) ** 1.25 * 0.95), 2)
        else:
            self.retail_entry_rate_mult = round(min(3.2, 1.0 + (excess_att / 25.0) * 0.85), 2)

        # 6. Fresh Outside Retail Capital Entering the Orderbook (ONLY on positive breakout discovery, NEVER during crash dump!)
        if self.retail_fomo_sentiment > 0.12 and self.retail_entry_rate_mult > 1.35 and self.bid_vacuum_sec <= 0:
            bid_exp = min(3.8, 1.0 + (self.retail_entry_rate_mult - 1.0) * (0.48 if tier in ("MICRO", "SMALL") else 0.25) * self.retail_fomo_sentiment)
            self.retail_bid_expansion_mult = round(bid_exp, 2)
            dyn_bid_cap = max(self._base_bid_supply_max_shares, int(self._base_bid_supply_max_shares * bid_exp) // 100 * 100)
            self.bid_supply_max_shares = dyn_bid_cap
            # Slowly trickle fresh retail buy-side budget into the book so retail chase bids genuinely appear underneath!
            inflow_sh = int((dyn_bid_cap - self.bid_float_budget_shares) * min(0.28, 0.06 * clock_adv)) // 100 * 100
            if inflow_sh >= 100:
                self.bid_float_budget_shares = min(dyn_bid_cap, self.bid_float_budget_shares + inflow_sh)
            # At high gain (+4%+) after initial sweep vacuum ends, profit-takers also wake up into retail liquidity -> real high-volume turnover!
            if gain_frac >= 0.40 and self.ask_vacuum_sec <= 0 and not is_lim_up:
                ask_exp = min(2.4, 1.0 + (self.retail_entry_rate_mult - 1.0) * 0.22)
                dyn_ask_cap = max(self._base_ask_supply_max_shares, int(self._base_ask_supply_max_shares * ask_exp) // 100 * 100)
                self.ask_supply_max_shares = dyn_ask_cap
                wake_sh = int((dyn_ask_cap - self.ask_float_budget_shares) * min(0.18, 0.035 * clock_adv)) // 100 * 100
                if wake_sh >= 100:
                    self.ask_float_budget_shares = min(dyn_ask_cap, self.ask_float_budget_shares + wake_sh)
        else:
            self.retail_bid_expansion_mult = 1.0

        # 7. Stage transition & vivid A-share tape event notifications + Shortline Radar emission
        if rapid_3m >= 1.8:
            self._emit_radar_event(
                "ROCKET_LAUNCH", "火箭发射", "BULL",
                f"3分钟急拉 {rapid_3m:+.2f}%（现价 ¥{lp:.2f} / {chg_pct:+.2f}%），触发短线精灵火箭异动！",
                cooldown_sec=12.0,
            )
        elif rapid_3m <= -1.8:
            self._emit_radar_event(
                "RAPID_DIVE", "高台跳水", "BEAR",
                f"3分钟急跌 {rapid_3m:+.2f}%（现价 ¥{lp:.2f} / {chg_pct:+.2f}%），短线恐慌抛盘涌出！",
                cooldown_sec=12.0,
            )

        new_stage, new_lbl = self._visibility_stage_for(self.attention_score, is_limit_up=is_lim_up, chg_pct=chg_pct)
        stage_order = {"UNNOTICED": 0, "RADAR_ALERT": 1, "GAINERS_LIST": 2, "HOT_RANK_FRENZY": 3, "LIMIT_BOARD_FOCUS": 4}
        if stage_order[new_stage] > stage_order.get(self._last_notified_stage, 0):
            if chg_pct <= -1.0:
                if rapid_3m >= 0.8:
                    msg_rb = f"⚡ {self.meta.name}深水急拉反抽至 {chg_pct:+.2f}%（3分{rapid_3m:+.2f}%），抄底抢反弹资金涌入（入场率 {self.retail_entry_rate_mult:.1f}x）！"
                    self._set_game_event("深水反抽·资金抢反弹", msg_rb, ttl=16.0)
                    self._emit_radar_event("DISCOVERY_SURGE", "深水急拉反抽", "BULL", msg_rb, cooldown_sec=10.0)
                elif new_stage in ("RADAR_ALERT", "GAINERS_LIST", "HOT_RANK_FRENZY", "LIMIT_BOARD_FOCUS"):
                    msg_dn = f"📉 {self.meta.name}下探 {chg_pct:+.2f}% 触发跌幅异动，恐慌抛盘与低吸承接博弈加剧（活跃度 {self.retail_entry_rate_mult:.1f}x）"
                    self._set_game_event("高台跳水·跌幅异动", msg_dn, ttl=16.0)
                    self._emit_radar_event("RAPID_DIVE", "跌幅榜异动", "BEAR", msg_dn, cooldown_sec=12.0)
            elif self.retail_fomo_sentiment >= 0:
                if contagion_add >= 7.0 and self.sector_contagion_source and new_stage in ("RADAR_ALERT", "GAINERS_LIST"):
                    msg_c = f"🔥 板块龙头「{self.sector_contagion_source}」强势领涨，场外资金挖掘「{self.meta.name}」补涨（散户入场率 {self.retail_entry_rate_mult:.1f}x）"
                    self._set_game_event("板块龙头共振", msg_c, ttl=16.0)
                    self._emit_radar_event("SECTOR_RESONANCE", "板块龙头共振", "BULL", msg_c, cooldown_sec=15.0)
                elif new_stage == "RADAR_ALERT":
                    if chg_pct >= 0:
                        msg_r = f"📡 触发短线精灵快速拉升（{chg_pct:+.2f}% / 3分{rapid_3m:+.2f}%），短线散户开始关注（入场率 {self.retail_entry_rate_mult:.1f}x）"
                        self._set_game_event("短线精灵·异动关注", msg_r, ttl=14.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "短线异动被关注", "BULL", msg_r, cooldown_sec=10.0)
                    else:
                        msg_r = f"📡 {self.meta.name}盘中放量异动受关注（{chg_pct:+.2f}% / 3分{rapid_3m:+.2f}%），短线资金博弈升温（活跃度 {self.retail_entry_rate_mult:.1f}x）"
                        self._set_game_event("短线精灵·异动关注", msg_r, ttl=14.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "盘中异动受关注", "NEUTRAL", msg_r, cooldown_sec=10.0)
                elif new_stage == "GAINERS_LIST":
                    if chg_pct >= 1.5:
                        msg_g = f"🔥 {self.meta.name}拉升至 {chg_pct:+.2f}% 登上涨幅榜前列被全市场看见！散户加速入场追涨（入场率 {self.retail_entry_rate_mult:.1f}x），下方承接变厚！"
                        self._set_game_event("登上涨幅榜·被市场看见", msg_g, ttl=18.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "登涨幅榜被看见", "BULL", msg_g, cooldown_sec=10.0)
                    elif chg_pct >= 0:
                        msg_g = f"📈 {self.meta.name}盘中放量翻红走强（{chg_pct:+.2f}% / 3分{rapid_3m:+.2f}%），开始进入短线热榜视野（入场率 {self.retail_entry_rate_mult:.1f}x）"
                        self._set_game_event("异动翻红·热榜升温", msg_g, ttl=16.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "放量翻红走强", "BULL", msg_g, cooldown_sec=10.0)
                    else:
                        msg_g = f"📡 {self.meta.name}水下放量换手异动（{chg_pct:+.2f}% / 3分{rapid_3m:+.2f}%），抄底与分歧资金活跃（活跃度 {self.retail_entry_rate_mult:.1f}x）"
                        self._set_game_event("水下放量·分歧异动", msg_g, ttl=16.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "水下放量异动", "NEUTRAL", msg_g, cooldown_sec=10.0)
                elif new_stage == "HOT_RANK_FRENZY":
                    if chg_pct >= 1.5:
                        msg_h = f"🚀 {self.meta.name}冲上人气热榜前排（热度 {self.attention_score:.0f}，涨幅 {chg_pct:+.2f}%）！散户入场率飙升至 {self.retail_entry_rate_mult:.1f}x，高位放量换手承接活跃！"
                        self._set_game_event("人气热榜爆火·散户狂涌", msg_h, ttl=20.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "人气热榜爆火", "BULL", msg_h, cooldown_sec=10.0)
                    else:
                        msg_h = f"🔥 {self.meta.name}人气热榜飙升（热度 {self.attention_score:.0f}，现 {chg_pct:+.2f}%），全市场多空资金激烈换手（活跃度 {self.retail_entry_rate_mult:.1f}x）！"
                        self._set_game_event("人气热榜飙升·多空博弈", msg_h, ttl=18.0)
                        self._emit_radar_event("DISCOVERY_SURGE", "人气热榜飙升", "NEUTRAL", msg_h, cooldown_sec=10.0)
            else:
                if new_stage in ("RADAR_ALERT", "GAINERS_LIST", "HOT_RANK_FRENZY"):
                    self._set_game_event(
                        "高台跳水·恐慌抛盘",
                        f"📉 {self.meta.name}急跌 {chg_pct:+.2f}% 触发跌幅异动，散户恐慌止损盘加速涌出（活跃度 {self.retail_entry_rate_mult:.1f}x）",
                        ttl=16.0,
                    )
            self._last_notified_stage = new_stage
        elif stage_order[new_stage] < stage_order.get(self._last_notified_stage, 0) - 1:
            self._last_notified_stage = new_stage

        self.visibility_stage = new_stage
        self.visibility_label = new_lbl

    def get_attention_snapshot(self) -> MarketAttentionResponse:
        lp = from_cents(self.last_price_cents)
        pc = max(0.01, self.meta.prev_close)
        chg_pct = round(((lp - pc) / pc) * 100.0, 2)
        rapid_3m = self._rapid_3m_change_pct()
        tier = self._cap_tier()
        eff_tpm = round(self._calibrated_trades_per_min * self.retail_entry_rate_mult, 2)
        retail_share_pct = round(
            min(88.0, (self._base_retail_share + max(0.0, self.attention_score - 25.0) * 0.0032) * 100.0),
            1,
        )
        tier_cn = {"MEGA": "大盘", "MID": "中盘", "SMALL": "小盘", "MICRO": "微盘"}.get(tier, tier)
        summary = (
            f"[{tier_cn}] {self.meta.name} 当前处于「{self.visibility_label}」(热度 {self.attention_score:.1f}/100)，"
            f"散户入场率 {self.retail_entry_rate_mult:.2f}x（成交频率 {self._calibrated_trades_per_min:.1f} → {eff_tpm:.1f} 笔/分），"
            f"情绪 {'追涨FOMO' if self.retail_fomo_sentiment > 0.15 else ('恐慌割肉' if self.retail_fomo_sentiment < -0.15 else '中性观望')} ({self.retail_fomo_sentiment:+.2f})。"
        )
        return MarketAttentionResponse(
            symbol=self.meta.symbol,
            name=self.meta.name,
            timestamp=time.time(),
            cap_tier=tier,
            last_price=round(lp, 2),
            change_pct=chg_pct,
            rapid_3m_change_pct=rapid_3m,
            attention_score=self.attention_score,
            visibility_stage=self.visibility_stage,  # type: ignore[arg-type]
            visibility_label=self.visibility_label,
            discovery_elasticity=self._discovery_elasticity(),
            retail_entry_rate_mult=self.retail_entry_rate_mult,
            retail_fomo_sentiment=self.retail_fomo_sentiment,
            retail_agent_share_pct=retail_share_pct,
            base_trades_per_min=self._calibrated_trades_per_min,
            effective_trades_per_min=eff_tpm,
            retail_bid_expansion_mult=self.retail_bid_expansion_mult,
            ths_hot_rank=self._ths_hot_rank,
            volume_profile_source=self.volume_profile.source if self.volume_profile else "市值与K线基础标定",
            summary=summary,
        )

    def _calibrated_sec_volatility(self) -> float:
        if self.meta.board == "STAR":
            return 0.00022
        if self.meta.board == "CHINEXT":
            return 0.00018
        if self.meta.board == "BSE":
            return 0.00026
        if self.meta.board == "ST":
            return 0.00011
        if self.meta.prev_close >= 400:
            return 0.000095
        return 0.000135

    # ---------- Stochastic volatility / fat tails / jumps (real 1-minute stylized facts) ----------

    def _student_t_unit(self) -> float:
        """Unit-variance Student-t draw (fat-tailed shock); falls back to Gaussian for large df."""
        df = self._t_df
        z = self.rng.gauss(0.0, 1.0)
        if df >= 29.0:
            return z
        chi = self.rng.gammavariate(df / 2.0, 2.0)
        return z / math.sqrt(max(1e-9, chi / df)) * math.sqrt((df - 2.0) / df)

    def _advance_vol_state(self, sim_sec: float) -> float:
        """Advance AR(1) log-volatility by `sim_sec` and return a sd-multiplier with E[mult^2] = 1."""
        frac = max(1e-3, sim_sec / 60.0)
        eff_persist = self._vol_persist_1m
        s = self._vol_of_vol
        # When empirical 16-bucket intraday volatility U-curve is active, it already supplies part of
        # full-day clustering & tail thickness; de-double-count latent SV dispersion & persistence cleanly.
        if self._live_facts and len(self._empirical_vol_buckets) == 16:
            live_k = max(0.0, float(self._live_facts.get("excess_kurtosis", 3.0)))
            live_acf = max(0.0, float(self._live_facts.get("abs_acf_1_5", 0.15)))
            s = s * max(0.54, min(0.92, 0.56 + min(10.0, live_k) * 0.032))
            eff_persist = min(eff_persist, max(0.58, min(0.88, 0.58 + live_acf * 0.72)))
        phi = eff_persist ** frac
        self._vol_log_state = phi * self._vol_log_state + s * math.sqrt(max(0.0, 1.0 - phi * phi)) * self.rng.gauss(0.0, 1.0)
        self._vol_log_state = max(-2.0, min(2.2, self._vol_log_state))
        return math.exp(self._vol_log_state - s * s)

    def _sigma_1m_frac(self) -> float:
        if self._target_sigma_1m_bps > 0:
            return self._target_sigma_1m_bps / 10_000.0
        return self.sec_vol * math.sqrt(30.0) * self._vol_calib_mult

    def _vol_feedback_update(self) -> None:
        """
        Anti-windup de-seasonalized closed loop: measures realized 1m sigma divided by intraday volatility U-curve
        and gently nudges `_vol_calib_mult` strictly inside a bounded band around the exact analytical baseline
        `base_seed_cal` so quiet volatility-clustering spells NEVER trigger integral windup & post-quiet blowups!
        """
        if self._target_sigma_1m_bps <= 0 or len(self._sim_min_returns) < 10:
            return
        rets = list(self._sim_min_returns)[-60:]
        uvols = list(self._sim_min_uvols)[-len(rets):]
        raw_win = [r / max(0.45, u) for r, u in zip(rets, uvols)] if len(uvols) == len(rets) else rets
        # Include authentic fat-tail bars up to 7.5 sigma so closed-loop calibration does not systematically
        # under-estimate realized volatility and bias `_vol_calib_mult` upward!
        cap_r = max(0.008, (self._target_sigma_1m_bps / 10_000.0) * 7.5)
        window = [max(-cap_r, min(cap_r, r)) for r in raw_win]
        m = sum(window) / len(window)
        sd_bps = math.sqrt(sum((r - m) ** 2 for r in window) / max(1, len(window) - 1)) * 10_000.0
        ratio = 1.30 if sd_bps <= 0.01 else self._target_sigma_1m_bps / sd_bps
        # Exact analytical 1m baseline normalized by full-session intraday U-curve RMS (`_uvol_full_rms`);
        # on coarse-tick penny stocks (tick_bps >= 30bp, e.g. ¥1.02 ST where 1 tick = 98bp), Roll (1984) discrete
        # bid-ask bounce ALREADY supplies ~45-55bp of realized 1m sigma, so solve for the true latent fair-value sigma!
        u_rms = self._uvol_full_rms()
        px_now = max(0.01, from_cents(self.last_price_cents))
        tick_bps = (0.01 / px_now) * 10_000.0
        eff_target_fv_bps = self._target_sigma_1m_bps
        if tick_bps >= 30.0:
            z_frac = max(0.0, min(0.92, float(self._live_facts.get("zero_ret_pct", 35.0)) / 100.0)) if self._live_facts else 0.35
            bounce_var = (tick_bps * 0.82) ** 2 * max(0.08, 1.0 - z_frac)
            fv_floor = max(8.0, tick_bps * 0.14)
            fv_cap = max(16.0, self._target_sigma_1m_bps * 0.42) if tick_bps >= 50.0 else self._target_sigma_1m_bps
            eff_target_fv_bps = min(fv_cap, math.sqrt(max(fv_floor * fv_floor, self._target_sigma_1m_bps ** 2 - bounce_var)))
        base_seed_cal = eff_target_fv_bps / max(1.0, self.sec_vol * math.sqrt(30.0) * u_rms * 10_000.0)
        if tick_bps >= 30.0:
            # On coarse-tick stocks, do NOT divide realized returns by u_vol > 1 (lattice bounce doesn't scale linearly!)
            raw_win = rets
            window = [max(-cap_r, min(cap_r, r)) for r in raw_win]
            m = sum(window) / len(window)
            sd_bps = math.sqrt(sum((r - m) ** 2 for r in window) / max(1, len(window) - 1)) * 10_000.0
            ratio = 1.20 if sd_bps <= 0.01 else self._target_sigma_1m_bps / sd_bps
            anchor_cal = base_seed_cal * 0.85
            floor_cal = max(0.08, min(0.55, base_seed_cal * 0.30))
            ceil_cal = max(0.45, min(3.2, base_seed_cal * 1.45))
        else:
            anchor_cal = base_seed_cal * 0.88
            floor_cal = max(0.10, min(0.55, base_seed_cal * 0.45))
            ceil_cal = max(0.45, min(5.5, base_seed_cal * 1.65))
        adj = max(0.75, min(1.30, ratio)) ** 0.22
        # Soft mean-reversion (5%/min) toward analytical anchor prevents quiet AR(1) vol clusters from winding up!
        proposed = self._vol_calib_mult * adj
        blended = 0.95 * proposed + 0.05 * anchor_cal
        self._vol_calib_mult = round(max(floor_cal, min(ceil_cal, blended)), 4)

    def apply_live_stylized_facts(self, points: list[IntradayPoint]) -> dict[str, float]:
        """
        Measure today's REAL 1-minute return stylized facts (sigma, fat tails, volatility clustering, jumps)
        and re-parameterise the SIM fair-value process to reproduce them. Purely parametric: never touches
        price, orderbook, user orders or positions.
        """
        from backend.engine.stylized_facts import compute_return_facts, fit_fair_value_params

        if not points:
            return {}
        reg_pts = [
            p
            for p in points
            if not (p.time_str and len(p.time_str) >= 5 and (p.time_str[:5] < "09:30" or p.time_str[:5] > "15:00" or ("11:30" < p.time_str[:5] < "13:00")))
        ]
        use_pts = reg_pts if len(reg_pts) >= 20 else points
        facts = compute_return_facts([p.price for p in use_pts], [p.volume_lots for p in use_pts])
        if facts.get("n_minutes", 0) < 20:
            return facts
        params = fit_fair_value_params(facts)
        self._live_facts = facts
        self._live_fv_params = params
        self._live_facts_at = time.time()
        self._t_df = params["t_df"]
        self._vol_persist_1m = params["vol_persist_1m"]
        self._vol_of_vol = params["vol_of_vol"]
        # Avoid deterministic boot-time volatility trough without overshooting high-vov stocks (vov >= 0.55)
        if len(self._sim_min_returns) < 5:
            self._vol_log_state = round(min(0.24, self._vol_of_vol * self._vol_of_vol * 0.70), 4)
            _sv_init = min(1.42, math.log(max(2.8, min(18.0, params.get("target_vol_p95_med", 4.5)))) / 1.645)
            self._vol_burst_log = round(min(0.45, _sv_init * 0.30), 4)
        self._jump_rate_per_min = params["jump_rate_per_min"]
        if params.get("target_vol_p95_med", 0.0) > 0:
            self._target_vol_p95_med = params["target_vol_p95_med"]
        if "target_zero_vol_pct" in params:
            self._target_zero_vol_pct = params["target_zero_vol_pct"]
        if params["target_sigma_1m_bps"] > 0:
            self._target_sigma_1m_bps = params["target_sigma_1m_bps"]
            self._target_sigma_source = "LIVE"
            # Pre-seed _vol_calib_mult using exact 1m variance scale normalized by full-session U-curve RMS;
            # on coarse-tick penny stocks (tick_bps >= 30bp), subtract Roll (1984) 1-tick bounce variance so
            # latent fair_value volatility produces exact realized 1m sigma + zero-return rate without ±200bp jumps!
            u_rms = self._uvol_full_rms()
            base_1m_bps = max(1.0, self.sec_vol * math.sqrt(30.0) * u_rms * 10_000.0)
            px_now = max(0.01, from_cents(self.last_price_cents))
            tick_bps = (0.01 / px_now) * 10_000.0
            eff_target_fv_bps = self._target_sigma_1m_bps
            if tick_bps >= 30.0:
                z_frac = max(0.0, min(0.92, float(facts.get("zero_ret_pct", 35.0)) / 100.0))
                bounce_var = (tick_bps * 0.82) ** 2 * max(0.08, 1.0 - z_frac)
                fv_floor = max(8.0, tick_bps * 0.14)
                fv_cap = max(16.0, self._target_sigma_1m_bps * 0.42) if tick_bps >= 50.0 else self._target_sigma_1m_bps
                eff_target_fv_bps = min(fv_cap, math.sqrt(max(fv_floor * fv_floor, self._target_sigma_1m_bps ** 2 - bounce_var)))
                init_k = 0.85
            elif px_now >= 80.0 and self._live_spread_bps_ema >= 6.0:
                init_k = 0.96
            else:
                init_k = 0.86
            self._vol_calib_mult = round(max(0.18, min(4.2, (eff_target_fv_bps / base_1m_bps) * init_k)), 4)
        return facts

    def get_sim_return_facts(self) -> dict[str, float]:
        from backend.engine.stylized_facts import compute_facts_from_returns

        return compute_facts_from_returns(
            list(self._sim_min_returns),
            list(self._sim_min_volumes),
            ref_price=from_cents(self.last_price_cents),
        )

    def _price_tick_step(self) -> int:
        p = from_cents(self.last_price_cents)
        if p >= 1000:
            return self.rng.choice([1, 1, 2, 3])
        if p >= 300:
            return self.rng.choice([1, 1, 2])
        return 1

    def _base_level_lots(self) -> int:
        """
        Market-Cap, Daily-Turnover & Live-Exchange-Book Calibrated per-level lot size:
        - Scales directly with real RMB liquidity density (`_band_1pct_rmb`) AND tick width (`0.01 / price`)!
        - When genuine continuous-trading 5-level exchange depth (`_live_l5_avg_rmb_ema`) has been sampled,
          blends 62% real observed per-level RMB with 38% ADV prior so SIM orderbook depth matches live exchange depth!
        """
        p = max(0.5, from_cents(self.last_price_cents))
        fcap_yi = max(0.0, self._base_fcap_yi or self.meta.float_cap_yi)
        if self._daily_turnover_rmb > 0 or fcap_yi > 0:
            band_1pct = self._band_1pct_rmb()
            tick_pct = 0.01 / p
            # Low-priced stocks have wider % per tick (¥1.35 -> 0.74%/tick); mega high-price stocks cluster ~8.5% of 1% band per level
            level_frac = max(0.085, min(0.65, (tick_pct / 0.01) * 0.85))
            prior_level_rmb = band_1pct * level_frac
            target_level_rmb = prior_level_rmb
            if self._live_l5_avg_rmb_ema > 0:
                # Directly match REAL exchange continuous 5-level depth across ALL cap tiers (incl. low-priced ST stocks
                # like ST易购 16万手/¥1710万 and ST华谊 5.8万手/¥768万!), scaled cleanly by active LiquidityProfile depth_mult!
                # Steady-state cancel/refill ratio (~0.78) is compensated so live resting 5-level depth tracks ~1.0x!
                prof_mult = PROFILE_PARAMS[self.liquidity_profile]["depth_mult"]
                steady_comp = 1.12 if p >= 80.0 else 1.08
                live_per_lvl = (self._live_l5_avg_rmb_ema / 5.0) * steady_comp * prof_mult
                tier_cur = self._cap_tier()
                # Trust genuine continuous live exchange 5-level depth directly once sampled (prevents 3x bloat on
                # morning-open CATL/Cambricon!); keep mega_floor only as a cold fallback before live samples arrive.
                mega_floor = (
                    (260_000.0 * prof_mult)
                    if (tier_cur == "MEGA" and self.liquidity_profile == LiquidityProfile.NORMAL and self._live_book_valid_samples < 1)
                    else 0.0
                )
                live_eff = max(mega_floor, live_per_lvl)
                bounded_prior = max(live_eff * 0.50, min(live_eff * 1.50, prior_level_rmb))
                target_level_rmb = 0.94 * live_eff + 0.06 * bounded_prior
            return max(2, int(round(target_level_rmb / (p * 100.0))))

        mult = PROFILE_PARAMS[self.liquidity_profile]["depth_mult"]
        if self.meta.base_liquidity_lots > 0:
            base = self.meta.base_liquidity_lots
        else:
            base = max(3, int(280_000 / (p * 100)))
        return max(1, int(base * mult))

    def _psychological_mult(self, price_cents: int) -> float:
        """Real A-share round-number support/resistance clustering (.00, .50, .10), moderated when live L5 anchored."""
        low_px = price_cents < 500
        anchored = self._live_l5_avg_rmb_ema > 0
        if price_cents % 100 == 0:
            return 1.45 if anchored else (1.6 if low_px else 2.6)
        if price_cents % 50 == 0:
            return 1.22 if anchored else (1.3 if low_px else 1.85)
        if price_cents % 10 == 0:
            return 1.06 if anchored else (1.12 if low_px else 1.35)
        return 1.0

    def _sample_heavy_tail_lots(self, agent_type: str, is_aggressive: bool = False) -> int:
        base = max(1, self._base_level_lots())
        if is_aggressive:
            # Exact Inverse-CDF Empirical Quantile Sampler when live Tencent tick quantiles are hydrated:
            # maps RETAIL / INST / HOTMONEY cleanly across u in [0, 1] using this stock's own empirical
            # retail share so the aggregate mixture reproduces EXACT live p25, median, p75, p90 & big-order share!
            if self._tick_lots_median > 0:
                p25 = max(1, self._tick_lots_p25 if self._tick_lots_p25 > 0 else max(1, self._tick_lots_median // 2))
                med = max(1, self._tick_lots_median)
                p75 = max(med + 1, self._tick_lots_p75 if self._tick_lots_p75 > med else max(med + 1, int(med * 1.9)))
                p90 = max(p75 + 1, self._tick_lots_p90 if self._tick_lots_p90 > p75 else max(p75 + 1, int(med * 3.5)))
                q0 = 1.0 if self.volume_profile is not None else max(1.0, float(p25) * 0.35)
                q100 = max(float(p90) * 1.75, float(p90 + 4))
                if self.volume_profile is not None:
                    # Exact Stratified Uniform(0,1) mixture across RETAIL / INST / HOTMONEY weighted by each agent's
                    # exact aggressive arrival share so P(u <= q) == q identically for all q in {small_u, 0.25, 0.50, 0.75, 0.90}!
                    dyn_r = min(0.86, float(self._base_retail_share) + max(0.0, self.attention_score - 25.0) * 0.0032)
                    ret_agg_p = 0.35 + max(0.0, self.retail_fomo_sentiment) * 0.21
                    inst_cut = min(0.95, dyn_r + (1.0 - dyn_r) * 0.72)
                    w_r = max(0.02, dyn_r * ret_agg_p)
                    w_i = max(0.02, (inst_cut - dyn_r) * 0.46)
                    w_h = max(0.01, (1.0 - inst_cut) * 0.46)
                    w_tot = w_r + w_i + w_h
                    p_r = w_r / w_tot
                    p_ri = (w_r + w_i) / w_tot
                    if agent_type == "MKT_MIX":
                        u = self.rng.uniform(0.0, 1.0)
                    elif agent_type == "RETAIL":
                        u = self.rng.uniform(0.0, p_r)
                    elif agent_type in ("INST", "WHALE"):
                        u = self.rng.uniform(p_r, p_ri)
                    else:  # HOTMONEY
                        u = self.rng.uniform(p_ri, 1.0)
                else:
                    r_share = max(0.25, min(0.75, float(self._base_retail_share)))
                    if agent_type == "RETAIL":
                        u = self.rng.uniform(0.0, min(0.88, r_share + 0.08))
                    elif agent_type in ("INST", "WHALE"):
                        lo_inst = max(0.22, r_share * 0.72)
                        u = self.rng.uniform(lo_inst, 0.965)
                    else:  # HOTMONEY
                        u = self.rng.uniform(0.68, 0.995)
                # Piecewise-linear inverse empirical CDF through (0, small_u?, 0.25, 0.50, 0.75, 0.90, 1.0):
                # matches exact p25 / median / p75 / p90 AND exact empirical big_trade_share_pct on high-priced names!
                if u <= 0.25:
                    emp_big_pct = float(getattr(self.volume_profile, "big_trade_share_pct", 0.0) or 0.0) if self.volume_profile is not None else 0.0
                    ref_px_s = max(0.5, from_cents(self.last_price_cents))
                    big_thr_l = max(8.0, math.ceil(200_000.0 / (ref_px_s * 100.0)))
                    if 0.0 < emp_big_pct < 98.0 and float(p25) > big_thr_l:
                        small_u = max(0.02, min(0.23, (100.0 - emp_big_pct) / 100.0))
                        if u <= small_u:
                            raw = q0 + max(0.0, big_thr_l - 1.0 - q0) * (u / small_u)
                        else:
                            raw = big_thr_l + (float(p25) - big_thr_l) * ((u - small_u) / max(1e-6, 0.25 - small_u))
                    elif emp_big_pct >= 98.0 and float(p25) > big_thr_l:
                        # Virtually 100% big-order live tape (e.g. CATL / high-price institutional session): anchor left tail at big_thr_l
                        raw = big_thr_l + (float(p25) - big_thr_l) * (u / 0.25)
                    else:
                        frac_lo = (u / 0.25) ** 1.35 if self.volume_profile is not None else (u / 0.25)
                        raw = q0 + (float(p25) - q0) * frac_lo
                elif u <= 0.50:
                    raw = float(p25) + (float(med) - float(p25)) * ((u - 0.25) / 0.25)
                elif u <= 0.75:
                    raw = float(med) + (float(p75) - float(med)) * ((u - 0.50) / 0.25)
                elif u <= 0.90:
                    raw = float(p75) + (float(p90) - float(p75)) * ((u - 0.75) / 0.15)
                else:
                    raw = float(p90) + (q100 - float(p90)) * ((u - 0.90) / 0.10)
                return max(1, int(round(raw)))

            # Fallback calibrated to per-stock real_trades_per_min & effective daily turnover
            p = max(0.5, from_cents(self.last_price_cents))
            turn_per_min = self._effective_daily_turnover_rmb() / 240.0
            tpm = max(2.0, self._calibrated_trades_per_min)
            avg_trade_lots = max(1.0, (turn_per_min / tpm) / (p * 100.0))
            eff = max(1.0, min(float(base) * 0.50, avg_trade_lots))
            if agent_type == "RETAIL":
                raw = eff * math.exp(self.rng.gauss(-0.65, 0.55))
                return max(1, min(max(3, int(round(eff * 1.8))), int(round(raw))))
            if agent_type in ("INST", "WHALE"):
                raw = eff * math.exp(self.rng.gauss(0.15, 0.50))
                return max(1, min(max(6, int(round(eff * 3.5))), int(round(raw))))
            # HOTMONEY
            raw = eff * math.exp(self.rng.gauss(0.65, 0.50))
            return max(2, min(max(12, int(round(eff * 6.0))), int(round(raw))))

        if agent_type == "RETAIL":
            raw = base * math.exp(self.rng.gauss(-1.85, 0.72))
            return max(1, min(max(12, int(base * 0.65)), int(round(raw))))
        if agent_type in ("INST", "WHALE"):
            raw = base * math.exp(self.rng.gauss(-0.55, 0.55))
            return max(2, min(max(35, int(base * 2.4)), int(round(raw))))
        # HOTMONEY
        raw = base * math.exp(self.rng.gauss(0.30, 0.55))
        return max(4, min(max(80, int(base * 4.5)), int(round(raw))))

    def _seed_historical_series(self) -> None:
        pc = self.meta.prev_close
        cur = from_cents(self.last_price_cents)

        daily_prices = [pc]
        for _ in range(59):
            prev_p = daily_prices[-1] / (1.0 + self.rng.gauss(0.0, 0.017))
            daily_prices.append(max(1.0, round_price(prev_p)))
        daily_prices.reverse()

        today_date = datetime.now(CST).date()
        self.klines_1d = []
        base_daily_lots = max(500, self._base_level_lots() * 140)
        for i, close_p in enumerate(daily_prices):
            d = today_date - timedelta(days=(60 - i))
            op = daily_prices[i - 1] if i > 0 else round_price(close_p * (1 + self.rng.uniform(-0.008, 0.008)))
            hi = round_price(max(op, close_p) * (1 + abs(self.rng.gauss(0, 0.011))))
            lo = round_price(min(op, close_p) * (1 - abs(self.rng.gauss(0, 0.011))))
            vol = int(base_daily_lots * self.rng.uniform(0.6, 1.7))
            self.klines_1d.append(
                KlineBar(
                    time=d.strftime("%Y-%m-%d"),
                    open=op,
                    high=hi,
                    low=max(0.01, lo),
                    close=close_p,
                    volume_lots=vol,
                    turnover=round(vol * 100 * close_p, 2),
                )
            )

        open_p = round_price(pc * (1.0 + self.rng.uniform(-0.008, 0.008)))
        open_p = max(self.meta.limit_down, min(self.meta.limit_up, open_p))
        self.open_price_cents = to_cents(open_p)
        self.high_price_cents = max(self.open_price_cents, self.last_price_cents)
        self.low_price_cents = min(self.open_price_cents, self.last_price_cents)

        steps = 45
        start_time = datetime.now(CST).replace(hour=9, minute=30, second=0, microsecond=0)
        path_p = open_p
        cum_vol = 0
        cum_turn = 0.0
        self.intraday = []
        self.klines_1m = []

        for idx in range(steps):
            t = start_time + timedelta(minutes=idx)
            frac = (idx + 1) / steps
            target = open_p + (cur - open_p) * frac
            step_noise = self.rng.gauss(0, pc * 0.0014)
            nxt = path_p + (target - path_p) * 0.32 + step_noise
            if idx == steps - 1:
                nxt = cur
            nxt = max(self.meta.limit_down, min(self.meta.limit_up, round_price(nxt)))
            hi = min(self.meta.limit_up, max(path_p, nxt, round_price(max(path_p, nxt) * (1 + abs(self.rng.gauss(0, 0.0007))))))
            lo = max(self.meta.limit_down, min(path_p, nxt, round_price(min(path_p, nxt) * (1 - abs(self.rng.gauss(0, 0.0007))))))
            u_mult = intraday_volume_profile_mult(t.hour, t.minute)
            bar_lots = max(5, int(self._base_level_lots() * u_mult * self.rng.uniform(0.35, 1.35)))
            bar_turn = round(bar_lots * 100 * ((path_p + nxt) / 2.0), 2)
            cum_vol += bar_lots
            cum_turn += bar_turn
            avg_p = round_price(cum_turn / (cum_vol * 100)) if cum_vol > 0 else nxt

            self.high_price_cents = max(self.high_price_cents, to_cents(hi))
            self.low_price_cents = min(self.low_price_cents, to_cents(lo))

            self.intraday.append(
                IntradayPoint(time_str=t.strftime("%H:%M"), price=nxt, avg_price=avg_p, volume_lots=bar_lots, turnover=bar_turn)
            )
            self.klines_1m.append(
                KlineBar(time=t.strftime("%Y-%m-%d %H:%M"), open=path_p, high=hi, low=lo, close=nxt, volume_lots=bar_lots, turnover=bar_turn)
            )
            path_p = nxt

        self.sim_clock = start_time + timedelta(minutes=steps)
        self._last_bar_minute = self.sim_clock.minute
        self.total_volume_shares = cum_vol * 100
        self.total_turnover = round(cum_turn, 2)
        self.outer_lots = int(cum_vol * 0.51)
        self.inner_lots = cum_vol - self.outer_lots

        self._rebuild_higher_timeframes()
        self.klines_1d.append(
            KlineBar(
                time=today_date.strftime("%Y-%m-%d"),
                open=from_cents(self.open_price_cents),
                high=from_cents(self.high_price_cents),
                low=from_cents(self.low_price_cents),
                close=from_cents(self.last_price_cents),
                volume_lots=cum_vol,
                turnover=self.total_turnover,
            )
        )

    def _rebuild_higher_timeframes(self) -> None:
        def agg(bars: list[KlineBar], group_n: int) -> list[KlineBar]:
            out: list[KlineBar] = []
            for i in range(0, len(bars), group_n):
                chunk = bars[i : i + group_n]
                if not chunk:
                    continue
                out.append(
                    KlineBar(
                        time=chunk[-1].time,
                        open=chunk[0].open,
                        high=max(b.high for b in chunk),
                        low=min(b.low for b in chunk),
                        close=chunk[-1].close,
                        volume_lots=sum(b.volume_lots for b in chunk),
                        turnover=round(sum(b.turnover for b in chunk), 2),
                    )
                )
            return out

        self.klines_5m = agg(self.klines_1m, 5)
        self.klines_15m = agg(self.klines_1m, 15)

    def backfill_live_valuation(
        self,
        last_price: float,
        pe_ttm: float = 0.0,
        pb: float = 0.0,
        market_cap_yi: float = 0.0,
        float_cap_yi: float = 0.0,
        volume_ratio: float = 0.0,
    ) -> bool:
        """Self-heal missing valuation anchors (PE/PB/MCap/VolRatio) if boot fell back to Sina."""
        changed = False
        if last_price > 0:
            if pe_ttm > 0 and self._base_pe_ttm <= 0:
                self._base_pe_ttm = float(pe_ttm)
                self._val_ref_price = float(last_price)
                changed = True
            if pb > 0 and self._base_pb <= 0:
                self._base_pb = float(pb)
                if self._val_ref_price <= 0:
                    self._val_ref_price = float(last_price)
                changed = True
            if market_cap_yi > 0 and self._base_mcap_yi <= 0:
                self._base_mcap_yi = float(market_cap_yi)
                changed = True
            if float_cap_yi > 0 and self._base_fcap_yi <= 0:
                self._base_fcap_yi = float(float_cap_yi)
                self.meta.float_cap_yi = float(float_cap_yi)
                changed = True
        if volume_ratio > 0 and abs(float(volume_ratio) - 1.0) > 1e-4:
            self._live_volume_ratio = round(max(0.2, min(18.0, float(volume_ratio))), 2)
            changed = True
        return changed

    def seed_from_live_data(
        self,
        last_price: float,
        prev_close: float,
        open_price: float,
        high_price: float,
        low_price: float,
        asks: list[OrderBookLevel],
        bids: list[OrderBookLevel],
        intraday: Optional[list[IntradayPoint]] = None,
        klines_1d: Optional[list[KlineBar]] = None,
        klines_5m: Optional[list[KlineBar]] = None,
        klines_15m: Optional[list[KlineBar]] = None,
        total_vol_shares: int = 0,
        total_turnover: float = 0.0,
        outer_lots: int = 0,
        inner_lots: int = 0,
        pe_ttm: float = 0.0,
        pb: float = 0.0,
        market_cap_yi: float = 0.0,
        float_cap_yi: float = 0.0,
        limit_up: float = 0.0,
        limit_down: float = 0.0,
        volume_ratio: float = 0.0,
    ) -> None:
        old_last_p = from_cents(self.last_price_cents)
        if volume_ratio > 0:
            self._live_volume_ratio = round(max(0.2, min(18.0, float(volume_ratio))), 2)
        if last_price > 0 and (pe_ttm > 0 or pb > 0 or market_cap_yi > 0 or float_cap_yi > 0):
            self._val_ref_price = last_price
            if pe_ttm > 0:
                self._base_pe_ttm = pe_ttm
            if pb > 0:
                self._base_pb = pb
            if market_cap_yi > 0:
                self._base_mcap_yi = market_cap_yi
            if float_cap_yi > 0:
                self._base_fcap_yi = float_cap_yi
        if prev_close > 0:
            self.meta.prev_close = round_price(prev_close)
            if limit_up > prev_close and 0 < limit_down < prev_close:
                ld, lu = round_price(limit_down), round_price(limit_up)
            else:
                ld, lu = calc_price_limits(prev_close, self.meta.limit_pct)
            self.meta.limit_down = ld
            self.meta.limit_up = lu
            self.book.update_limits(ld, lu)
            self.sec_vol = self._calibrated_sec_volatility()

        if last_price > 0:
            self.last_price_cents = to_cents(max(self.meta.limit_down, min(self.meta.limit_up, last_price)))
            self.fair_value = float(self.last_price_cents)
            self._live_last_price = float(last_price)
            if self.meta.prev_close > 0:
                self._live_change_pct = round(((float(last_price) - self.meta.prev_close) / self.meta.prev_close) * 100.0, 2)
            if self._raw_live_trades_per_min > 0:
                self._recompute_cold_base_tpm()
        if open_price > 0:
            self.open_price_cents = to_cents(open_price)
        if high_price > 0:
            self.high_price_cents = to_cents(high_price)
        if low_price > 0:
            self.low_price_cents = to_cents(low_price)
        if total_vol_shares > 0:
            self.total_volume_shares = total_vol_shares
            if outer_lots > 0 or inner_lots > 0:
                # 1-to-1 exact real-exchange outer/inner active volume clone (e.g. ST易购 外盘2.21万/内盘9.32万!)
                self.outer_lots = int(outer_lots)
                self.inner_lots = int(inner_lots)
                tot_oi = max(1, self.outer_lots + self.inner_lots)
                raw_oi = round(max(-0.22, min(0.22, (self.outer_lots / tot_oi) - 0.50)), 3)
                if self._live_buy_aggressor_anchor == 0.0:
                    self._live_buy_aggressor_anchor = raw_oi
                self._live_buy_aggressor_bias = raw_oi
            else:
                self.outer_lots = int((total_vol_shares // 100) * 0.51)
                self.inner_lots = (total_vol_shares // 100) - self.outer_lots
        elif outer_lots > 0 or inner_lots > 0:
            self.outer_lots = int(outer_lots)
            self.inner_lots = int(inner_lots)
        if float_cap_yi > 0:
            self.meta.float_cap_yi = float_cap_yi
        if klines_1d:
            self.klines_1d = list(klines_1d)
            self._calibrate_from_klines(self.klines_1d)
        if total_turnover > 0:
            self.total_turnover = total_turnover
            # Project partial-day live turnover accurately via authentic A-share cumulative U-curve fraction!
            cum_frac = 1.0
            if intraday:
                last_t = intraday[-1].time_str
                try:
                    hh, mm = map(int, last_t.split(":"))
                    cum_frac = cumulative_intraday_volume_frac(hh, mm, 0)
                except Exception:
                    cum_frac = 1.0
            else:
                now_cn = datetime.now(CST)
                if now_cn.weekday() < 5 and (9 <= now_cn.hour < 15):
                    cum_frac = cumulative_intraday_volume_frac(now_cn.hour, now_cn.minute, now_cn.second)
                else:
                    self._bootstrap_turnover_offset = float(self.total_turnover)
            if cum_frac >= 0.08:
                proj_turn = float(total_turnover) / max(0.08, cum_frac)
                if self._adv_20d_rmb > 0:
                    # Smoothly blend live pace with multi-day ADV so early opening bursts don't over-bloat depth
                    w_live = min(0.70, 0.25 + 0.50 * cum_frac)
                    proj_turn = w_live * proj_turn + (1.0 - w_live) * self._adv_20d_rmb
                self._daily_turnover_rmb = max(proj_turn, 5_000_000.0)
            elif self._daily_turnover_rmb <= 0:
                self._daily_turnover_rmb = max(float(total_turnover), 5_000_000.0)
        if self._daily_turnover_rmb > 0:
            self.meta.daily_turnover_yi = round(self._daily_turnover_rmb / 1e8, 3)

        cur_p = from_cents(self.last_price_cents)
        if old_last_p > 0 and abs(cur_p - old_last_p) / old_last_p > 0.12:
            self._seed_historical_series()

        if intraday:
            self.intraday = list(intraday)
            self._calibrate_empirical_intraday_curve(self.intraday)
            if len(self.intraday) >= 20:
                self.apply_live_stylized_facts(self.intraday)
            today_str = datetime.now(CST).strftime("%Y-%m-%d")
            rebuilt_1m: list[KlineBar] = []
            prev_p = from_cents(self.open_price_cents)
            for pt in intraday:
                rebuilt_1m.append(
                    KlineBar(
                        time=f"{today_str} {pt.time_str}",
                        open=prev_p,
                        high=max(prev_p, pt.price),
                        low=min(prev_p, pt.price),
                        close=pt.price,
                        volume_lots=pt.volume_lots,
                        turnover=pt.turnover,
                    )
                )
                prev_p = pt.price
            if rebuilt_1m:
                self.klines_1m = rebuilt_1m
                self._rebuild_higher_timeframes()
            last_t = intraday[-1].time_str
            try:
                hh, mm = map(int, last_t.split(":"))
                if hh * 60 + mm >= 14 * 60 + 50:
                    nxt_d = datetime.now(CST).date() + timedelta(days=1)
                    while nxt_d.weekday() >= 5:
                        nxt_d += timedelta(days=1)
                    self.sim_clock = datetime(nxt_d.year, nxt_d.month, nxt_d.day, 9, 30, 0, tzinfo=CST)
                    # Prior closed session's full-day turnover is kept for display, NOT treated as 09:30 morning pace!
                    self._bootstrap_turnover_offset = float(self.total_turnover)
                else:
                    self.sim_clock = datetime.now(CST).replace(hour=hh, minute=mm, second=0, microsecond=0)
                    self._bootstrap_turnover_offset = 0.0
                self._last_bar_minute = self.sim_clock.minute
            except Exception:
                pass
        # Reset live SIM session 1-minute candle tracker cleanly at current sim_clock
        cur_sim_p = from_cents(self.last_price_cents)
        self._bar_vol_lots = 0
        self._bar_turnover = 0.0
        self._minute_activity_mult = 1.0
        self._sim_session_bars_1m = [
            KlineBar(
                time=self.sim_clock.strftime("%Y-%m-%d %H:%M"),
                open=cur_sim_p,
                high=cur_sim_p,
                low=cur_sim_p,
                close=cur_sim_p,
                volume_lots=0,
                turnover=0.0,
            )
        ]
        if klines_5m:
            self.klines_5m = list(klines_5m)
        if klines_15m:
            self.klines_15m = list(klines_15m)

        # Clone live 5-level prices & relative shape ONLY when quote is a valid uncrossed continuous-trading book!
        # (Rejects 09:15-09:25 crossed call auction books where ask1==bid1, empty pre-open books, and 15:00 closing walls!)
        book_ok, _, _ = self._calibrate_level_weights_from_book(asks, bids, last_price=last_price)
        if not book_ok:
            self._seed_orderbook()
            return

        self.book.clear_market_orders()
        prof_mult = PROFILE_PARAMS[self.liquidity_profile]["depth_mult"]

        def _clone_live_levels_exact(levels: list[OrderBookLevel]) -> list[tuple[int, int]]:
            # Preserve 1-to-1 REAL exchange 5-level quantities (scaled only if user changed LiquidityProfile away from NORMAL!)
            out: list[tuple[int, int]] = []
            for l in levels[:5]:
                if l.price <= 0 or l.volume <= 0:
                    continue
                adj = max(100, int(round((l.volume * prof_mult) / 100.0)) * 100)
                out.append((to_cents(l.price), adj))
            return out

        cal_asks = _clone_live_levels_exact(asks)
        cal_bids = _clone_live_levels_exact(bids)
        for p_c, vol_s in cal_asks:
            self._add_split_mkt_orders(Side.SELL, p_c, vol_s, "MM")
        for p_c, vol_s in cal_bids:
            self._add_split_mkt_orders(Side.BUY, p_c, vol_s, "MM")

        # Anchor L6-L10 extension smoothly to actual cloned L5 per-level size so the 10-level book has no artificial cliff
        cloned_vols = [v for _, v in cal_asks] + [v for _, v in cal_bids]
        base_lots = max(self._base_level_lots(), int(round((sum(cloned_vols) / len(cloned_vols)) / 100.0))) if cloned_vols else self._base_level_lots()

        mega_deep_lots = (
            max(1, int(round(900_000.0 / (max(1.0, from_cents(self.last_price_cents)) * 100.0))))
            if (self._cap_tier() == "MEGA" and self.liquidity_profile == LiquidityProfile.NORMAL)
            else 1
        )
        if cal_asks:
            top_ask = max(p_c for p_c, _ in cal_asks)
            for i in range(1, 6):
                p = top_ask + i * self._price_tick_step()
                if p <= self.book.limit_up_cents:
                    lots = max(mega_deep_lots, int(base_lots * (0.85 + 0.08 * i) * self._psychological_mult(p) * self.rng.uniform(0.65, 1.35)))
                    self._add_split_mkt_orders(Side.SELL, p, lots * 100, "MM", allow_iceberg=(i == 2))
        elif self.last_price_cents < self.book.limit_up_cents:
            bb = self.book.best_bid_cents()
            start_ask = max(self.last_price_cents + 1, (bb + 1) if bb is not None else self.last_price_cents + 1)
            for i in range(10):
                p = start_ask + i * self._price_tick_step()
                if p <= self.book.limit_up_cents:
                    lots = max(mega_deep_lots if i >= 5 else 1, int(base_lots * self._psychological_mult(p) * (0.60 + 0.1 * i) * self.rng.uniform(0.6, 1.4)))
                    self._add_split_mkt_orders(Side.SELL, p, lots * 100, "MM", allow_iceberg=(i in (1, 3)))

        if cal_bids:
            bot_bid = min(p_c for p_c, _ in cal_bids)
            for i in range(1, 6):
                p = bot_bid - i * self._price_tick_step()
                if p >= self.book.limit_down_cents:
                    lots = max(mega_deep_lots, int(base_lots * (0.85 + 0.08 * i) * self._psychological_mult(p) * self.rng.uniform(0.65, 1.35)))
                    self._add_split_mkt_orders(Side.BUY, p, lots * 100, "MM", allow_iceberg=(i == 2))
        elif self.last_price_cents > self.book.limit_down_cents:
            ba = self.book.best_ask_cents()
            start_bid = min(self.last_price_cents, (ba - 1) if ba is not None else self.last_price_cents)
            for i in range(10):
                p = start_bid - i * self._price_tick_step()
                if p >= self.book.limit_down_cents:
                    lots = max(mega_deep_lots if i >= 5 else 1, int(base_lots * self._psychological_mult(p) * (0.60 + 0.1 * i) * self.rng.uniform(0.6, 1.4)))
                    self._add_split_mkt_orders(Side.BUY, p, lots * 100, "MM", allow_iceberg=(i in (1, 3)))

        self._init_supply_budgets()

    def sync_live_microstructure(
        self,
        live_quote: object,
        profile: Optional[StockVolumeProfileResponse] = None,
        ths_hot_rank: Optional[int] = None,
        ths_hot_score: float = 0.0,
        concept_tags: Optional[list[str]] = None,
        sync_price: bool = False,
        has_user_activity: bool = False,
    ) -> dict[str, object]:
        """
        Non-destructive live-session calibration hook ("抄实盘微观结构数据更新拟真盘"):
        - Copies REAL continuous-trading L5 depth, spread, 5-level shape, live volume ratio,
          elapsed-minute tick cadence, lot distribution & THS popularity directly into SimStockEngine
          WITHOUT destroying user resting orders, positions, or active simulation trades!
        - When `sync_price=True` and `not has_user_activity`, also re-centers SIM price & book onto live price.
        """
        q_last = float(getattr(live_quote, "last_price", 0.0) or 0.0)
        q_prev = float(getattr(live_quote, "prev_close", 0.0) or 0.0)
        q_fcap = float(getattr(live_quote, "float_cap_yi", 0.0) or 0.0)
        q_mcap = float(getattr(live_quote, "market_cap_yi", 0.0) or 0.0)
        q_vr = float(getattr(live_quote, "volume_ratio", 0.0) or 0.0)
        q_turn = float(getattr(live_quote, "total_turnover", 0.0) or 0.0)
        q_lu = float(getattr(live_quote, "limit_up", 0.0) or 0.0)
        q_ld = float(getattr(live_quote, "limit_down", 0.0) or 0.0)
        q_outer = int(getattr(live_quote, "outer_lots", 0) or 0)
        q_inner = int(getattr(live_quote, "inner_lots", 0) or 0)
        q_asks = list(getattr(live_quote, "asks", []) or [])
        q_bids = list(getattr(live_quote, "bids", []) or [])

        if q_outer + q_inner > 0:
            raw_oi = round(max(-0.22, min(0.22, (q_outer / (q_outer + q_inner)) - 0.50)), 3)
            # When empirical Tencent tick-tape buy aggressor ratio is already calibrated from volume_profile,
            # preserve it directly across 20s quote polls (never decay it away toward full-day L1 outer/inner totals!).
            has_emp_buy = (
                self.volume_profile is not None
                and self.volume_profile.real_daily_prints >= 20
                and 0.0 < self.volume_profile.empirical_buy_aggressor_pct < 100.0
            )
            if not has_emp_buy:
                self._live_buy_aggressor_anchor = raw_oi
            if abs(self._live_buy_aggressor_bias) < 1e-4:
                self._live_buy_aggressor_bias = self._live_buy_aggressor_anchor

        if q_fcap > 0:
            self._base_fcap_yi = q_fcap
            self.meta.float_cap_yi = q_fcap
        if q_mcap > 0:
            self._base_mcap_yi = q_mcap
        if q_last > 0:
            self._live_last_price = q_last
        if q_prev > 0 and q_last > 0:
            self._live_change_pct = round(((q_last - q_prev) / q_prev) * 100.0, 2)
        if q_vr > 0:
            self._live_volume_ratio = round(q_vr, 2)
        if concept_tags:
            self.meta.concept_tags = list(concept_tags)[:5]

        if profile is not None:
            self.apply_volume_profile(profile)
        if ths_hot_rank is not None:
            self._ths_hot_rank = ths_hot_rank
            if ths_hot_score > 0:
                self._ths_hot_score = ths_hot_score
        # Re-anchor cold baseline TPM using updated live change_pct / volume_ratio / hot_rank (idempotent!)
        if self._raw_live_trades_per_min > 0:
            self._recompute_cold_base_tpm()

        # Update full-day turnover estimate from live intraday U-curve pace once >= 8% of session elapsed
        if q_turn > 0:
            q_time = str(getattr(live_quote, "quote_time", "") or "").strip()
            hh_q, mm_q, ss_q = -1, 0, 0
            if len(q_time) == 14 and q_time.isdigit():
                hh_q, mm_q, ss_q = int(q_time[8:10]), int(q_time[10:12]), int(q_time[12:14])
            elif ":" in q_time:
                pts_q = q_time.split(":")
                if len(pts_q) >= 2 and pts_q[0].isdigit() and pts_q[1].isdigit():
                    hh_q, mm_q = int(pts_q[0]), int(pts_q[1])
                    ss_q = int(pts_q[2]) if (len(pts_q) >= 3 and pts_q[2].isdigit()) else 0
            if hh_q < 0:
                now_cn = datetime.now(CST)
                hh_q, mm_q, ss_q = now_cn.hour, now_cn.minute, now_cn.second
            cum_frac = cumulative_intraday_volume_frac(hh_q, mm_q, ss_q)
            if cum_frac >= 0.08:
                proj = q_turn / cum_frac
                ref_adv = self._adv_20d_rmb if self._adv_20d_rmb > 0 else max(q_turn, self._daily_turnover_rmb)
                if ref_adv > 0:
                    proj = min(proj, ref_adv * 4.5)
                    w_live = min(0.65, 0.20 + 0.45 * cum_frac)
                    self._daily_turnover_rmb = max(5_000_000.0, w_live * proj + (1.0 - w_live) * ref_adv)
                else:
                    self._daily_turnover_rmb = max(5_000_000.0, proj)
                self.meta.daily_turnover_yi = round(self._daily_turnover_rmb / 1e8, 3)

        # Strictly validate continuous-trading live 5-level orderbook (reject call-auction crossed books & limit walls!)
        book_ok, live_l5_rmb, l1_pct, live_spr_bps, weights = validate_continuous_orderbook(
            asks=q_asks,
            bids=q_bids,
            last_price=q_last,
            limit_down=q_ld or self.meta.limit_down,
            limit_up=q_lu or self.meta.limit_up,
            max_l1_share_pct=82.0,
        )
        if book_ok:
            self._empirical_level_weights = weights
            self._live_l5_avg_rmb_ema = (
                live_l5_rmb if self._live_l5_avg_rmb_ema <= 0 else (0.35 * self._live_l5_avg_rmb_ema + 0.65 * live_l5_rmb)
            )
            self._live_spread_bps_ema = (
                live_spr_bps if self._live_spread_bps_ema <= 0 else (0.35 * self._live_spread_bps_ema + 0.65 * live_spr_bps)
            )
            self._live_book_valid_samples += 1
            # Immediate pure-MKT over-depth contraction when live exchange L5 suddenly thins out (eliminates 30s
            # unwatched-stock L5 bloat spikes like 常山北明 / 贵州茅台 while preserving all USER orders intact!)
            if self.scenario == ScenarioType.NORMAL and self.liquidity_profile == LiquidityProfile.NORMAL and self._live_l5_avg_rmb_ema > 0:
                for _s_tr, _bk_tr, _ps_tr in (
                    (Side.SELL, self.book.asks, self.book.sorted_ask_prices()[:5]),
                    (Side.BUY, self.book.bids, self.book.sorted_bid_prices()[:5]),
                ):
                    _c5_rmb = sum((p_k / 100.0) * _bk_tr[p_k].visible_total_qty for p_k in _ps_tr)
                    if _c5_rmb > self._live_l5_avg_rmb_ema * 1.32:
                        _sh_f = min(0.55, 0.72 * (1.0 - (self._live_l5_avg_rmb_ema * 1.04) / max(1.0, _c5_rmb)))
                        for p_k in _ps_tr:
                            lv_k = _bk_tr.get(p_k)
                            if not lv_k or lv_k.visible_total_qty < 200 or any(e.owner == "USER" for e in lv_k.queue):
                                continue
                            tr_k = max(0, min(lv_k.visible_total_qty - 100, int(lv_k.visible_total_qty * _sh_f) // 100 * 100))
                            if tr_k >= 100:
                                self.book.trim_mkt_liquidity(_s_tr, p_k, tr_k, prefer_front=False)

        # Boost baseline attention when this stock is genuinely surging or hot on live A-share market right now!
        base_att = self._base_attention_score()
        live_surge_bonus = 0.0
        if self._live_change_pct >= 3.0:
            live_surge_bonus += min(28.0, (self._live_change_pct - 2.0) * 3.2)
        if self._live_volume_ratio >= 1.8:
            live_surge_bonus += min(16.0, (self._live_volume_ratio - 1.5) * 5.0)
        target_att_floor = min(90.0, base_att + live_surge_bonus)
        if target_att_floor > self.attention_score:
            self.attention_score = round(target_att_floor, 2)
            self.visibility_stage, self.visibility_label = self._visibility_stage_for(
                self.attention_score, chg_pct=self._live_change_pct
            )
            excess = max(0.0, self.attention_score - base_att)
            tier = self._cap_tier()
            if excess > 0:
                if tier in ("MICRO", "SMALL"):
                    self.retail_entry_rate_mult = round(max(self.retail_entry_rate_mult, min(8.5, 1.0 + (excess / 14.0) ** 1.32)), 2)
                elif tier == "MID":
                    self.retail_entry_rate_mult = round(max(self.retail_entry_rate_mult, min(5.0, 1.0 + (excess / 18.0) ** 1.2)), 2)

        # Optionally realign idle SIM price & orderbook to live continuous book (never disturbs user resting orders!)
        reseeded = False
        if sync_price and not has_user_activity and q_last > 0:
            q_open = float(getattr(live_quote, "open_price", 0.0) or 0.0)
            if q_prev > 0:
                self.meta.prev_close = round_price(q_prev)
                ld, lu = (round_price(q_ld), round_price(q_lu)) if (q_lu > q_prev and 0 < q_ld < q_prev) else calc_price_limits(q_prev, self.meta.limit_pct)
                self.meta.limit_down, self.meta.limit_up = ld, lu
                self.book.update_limits(ld, lu)
            new_c = to_cents(max(self.meta.limit_down, min(self.meta.limit_up, q_last)))
            open_c = (
                to_cents(max(self.meta.limit_down, min(self.meta.limit_up, q_open)))
                if q_open > 0
                else new_c
            )
            self.last_price_cents = new_c
            self.open_price_cents = open_c
            self.high_price_cents = max(open_c, new_c)
            self.low_price_cents = min(open_c, new_c)
            self.fair_value = float(new_c)
            self._last_roll_close = from_cents(new_c)
            if len(self._sim_min_returns) <= 3:
                self._sim_min_returns.clear()
                self._sim_min_volumes.clear()
                self._sim_min_uvols.clear()
            self._seed_orderbook()
            reseeded = True
        elif book_ok and not has_user_activity and self._live_l5_avg_rmb_ema > 0:
            # Gently re-seed MKT depth ONLY if current SIM L5 depth drifted >1.55x or <0.65x from real live L5 depth
            snap_now = self.book.get_levels(5)
            sim_a5 = sum(l.price * l.volume for l in snap_now[0])
            sim_b5 = sum(l.price * l.volume for l in snap_now[1])
            sim_l5 = (sim_a5 + sim_b5) / 2.0
            if sim_l5 > 0:
                ratio = sim_l5 / self._live_l5_avg_rmb_ema
                if ratio > 1.32 or ratio < 0.76:
                    self._seed_orderbook()
                    reseeded = True

        self._live_last_calibrated_at = time.time()
        return {
            "book_valid_continuous": book_ok,
            "live_l5_rmb": live_l5_rmb if book_ok else round(self._live_l5_avg_rmb_ema, 2),
            "live_spread_bps": live_spr_bps if book_ok else round(self._live_spread_bps_ema, 2),
            "reseeded": reseeded,
        }

    def sync_live_intraday_curve(
        self,
        points: list[IntradayPoint],
        has_user_activity: bool = False,
    ) -> bool:
        """
        Mirror today's REAL 09:30 -> NOW minute-by-minute intraday price, VWAP & volume bars straight into SIM
        (preserving user orders/positions by skipping if `has_user_activity=True`)!
        """
        if has_user_activity or not points:
            return False
        self.intraday = list(points)
        self._last_roll_close = 0.0
        self._calibrate_empirical_intraday_curve(self.intraday)
        today_str = datetime.now(CST).strftime("%Y-%m-%d")

        op_p = points[0].price
        hi_p = max(pt.price for pt in points)
        lo_p = min(pt.price for pt in points)
        last_pt = points[-1]
        self.open_price_cents = to_cents(op_p)
        self.high_price_cents = to_cents(hi_p)
        self.low_price_cents = to_cents(lo_p)
        self.last_price_cents = to_cents(max(self.meta.limit_down, min(self.meta.limit_up, last_pt.price)))
        self.fair_value = float(self.last_price_cents)

        tot_lots = sum(max(0, pt.volume_lots) for pt in points)
        tot_turn = sum(max(0.0, pt.turnover) for pt in points)
        if tot_lots > 0:
            self.total_volume_shares = tot_lots * 100
            # Preserve real exchange outer/inner buy ratio (never clobber real 62.5% / 23.7% back to hardcoded 0.51!)
            prev_oi_tot = self.outer_lots + self.inner_lots
            if prev_oi_tot > 0:
                oi_ratio = max(0.08, min(0.92, self.outer_lots / prev_oi_tot))
            elif abs(self._live_buy_aggressor_anchor) > 1e-4:
                oi_ratio = max(0.08, min(0.92, 0.50 + self._live_buy_aggressor_anchor))
            else:
                oi_ratio = 0.51
            self.outer_lots = int(round(tot_lots * oi_ratio))
            self.inner_lots = max(0, tot_lots - self.outer_lots)
        if tot_turn > 0:
            self.total_turnover = round(tot_turn, 2)
            # If syncing a completed prior-day 15:00 curve while SIM is running a fresh morning session,
            # preserve `_bootstrap_turnover_offset` so carried-over turnover never triggers false 09:30 vol_boost!
            sim_min_of_day = self.sim_clock.hour * 60 + self.sim_clock.minute
            if points[-1].time_str >= "14:50" and sim_min_of_day < 11 * 60:
                self._bootstrap_turnover_offset = self.total_turnover
            else:
                self._bootstrap_turnover_offset = 0.0

        rebuilt_1m: list[KlineBar] = []
        prev_p = op_p
        for pt in points:
            rebuilt_1m.append(
                KlineBar(
                    time=f"{today_str} {pt.time_str}",
                    open=prev_p,
                    high=max(prev_p, pt.price),
                    low=min(prev_p, pt.price),
                    close=pt.price,
                    volume_lots=pt.volume_lots,
                    turnover=pt.turnover,
                )
            )
            prev_p = pt.price
        if rebuilt_1m:
            self.klines_1m = rebuilt_1m
            self._rebuild_higher_timeframes()

        try:
            hh, mm = map(int, last_pt.time_str.split(":"))
            now_cn = datetime.now(CST)
            self.sim_clock = now_cn.replace(hour=hh, minute=mm, second=0, microsecond=0)
            self._last_bar_minute = self.sim_clock.minute
        except Exception:
            pass

        cur_p = from_cents(self.last_price_cents)
        self._bar_vol_lots = 0
        self._bar_turnover = 0.0
        self._minute_activity_mult = 1.0
        self._sim_session_bars_1m = [
            KlineBar(
                time=self.sim_clock.strftime("%Y-%m-%d %H:%M"),
                open=cur_p,
                high=cur_p,
                low=cur_p,
                close=cur_p,
                volume_lots=0,
                turnover=0.0,
            )
        ]
        self._seed_orderbook()
        return True

    def _add_split_mkt_orders(
        self,
        side: Side,
        price_cents: int,
        total_shares: int,
        agent_type: str,
        allow_iceberg: bool = False,
        allow_cross: bool = False,
    ) -> None:
        rem = (total_shares // 100) * 100
        if rem <= 0:
            return
        n_chunks = min(max(2, rem // 400), self.rng.randint(3, 8))
        for i in range(n_chunks):
            if rem <= 0:
                break
            if i == n_chunks - 1:
                chunk = rem
            else:
                avg_left = max(100, (rem // (n_chunks - i) // 100) * 100)
                chunk = max(100, min(rem - 100 * (n_chunks - i - 1), int(avg_left * self.rng.uniform(0.45, 1.55)) // 100 * 100))
                if chunk <= 0:
                    chunk = 100
            disp = None
            tot_q = chunk
            atype = agent_type
            if allow_iceberg and i == 1 and chunk >= 300 and self.rng.random() < 0.25:
                disp = chunk
                tot_q = chunk * self.rng.randint(2, 3)
                atype = "INST_ICE"
            self.book.add_passive_mkt_order(
                side, price_cents, tot_q, agent_type=atype, display_qty=disp, allow_cross=allow_cross
            )
            rem -= chunk

    def _seed_orderbook(self) -> None:
        self.book.clear_market_orders()
        base_lots = self._base_level_lots()
        half_spread = max(1, PROFILE_PARAMS[self.liquidity_profile]["spread_ticks"])
        tier = self._cap_tier()
        lp_yuan = from_cents(self.last_price_cents)
        step_inc = 1 if lp_yuan < 500 else 2
        # Calibrate realistic bid-ask spread & level spacing on high-price equities (>=¥80) from live continuous spread!
        lvl_step = step_inc
        if self._live_spread_bps_ema > 0 and lp_yuan >= 80.0 and self.liquidity_profile == LiquidityProfile.NORMAL:
            live_spr_c = int(round(lp_yuan * (self._live_spread_bps_ema / 10_000.0) * 100.0))
            live_spr_c = max(step_inc, min(140, live_spr_c))
            half_spread = max(half_spread, live_spr_c)
            lvl_step = max(step_inc, min(24, (live_spr_c // 2 // step_inc) * step_inc or step_inc))

        ask_p = min(self.book.limit_up_cents, self.last_price_cents + max(half_spread, step_inc))
        bid_p = max(self.book.limit_down_cents, self.last_price_cents)
        if step_inc > 1:
            bid_p = (bid_p // step_inc) * step_inc
            ask_p = ((ask_p + step_inc - 1) // step_inc) * step_inc
        if ask_p <= bid_p:
            ask_p = min(self.book.limit_up_cents, bid_p + step_inc)

        anchored_l5 = self._live_l5_avg_rmb_ema > 0
        lo_u = 0.78 if tier == "MEGA" else (0.72 if anchored_l5 else 0.45)
        hi_u = 1.16 if anchored_l5 else 1.45
        mega_deep_lots = (
            max(1, int(round(900_000.0 / (max(1.0, lp_yuan) * 100.0))))
            if (tier == "MEGA" and self.liquidity_profile == LiquidityProfile.NORMAL)
            else 1
        )
        for i in range(10):
            p = ask_p + i * lvl_step
            if p > self.book.limit_up_cents:
                break
            lots = max(mega_deep_lots if i >= 5 else 1, int(base_lots * self._level_shape_mult(i, tier) * self._psychological_mult(p) * self.rng.uniform(lo_u, hi_u)))
            self._add_split_mkt_orders(Side.SELL, p, lots * 100, "MM", allow_iceberg=(i in (2, 4)))

        for i in range(10):
            p = bid_p - i * lvl_step
            if p < self.book.limit_down_cents:
                break
            lots = max(mega_deep_lots if i >= 5 else 1, int(base_lots * self._level_shape_mult(i, tier) * self._psychological_mult(p) * self.rng.uniform(lo_u, hi_u)))
            self._add_split_mkt_orders(Side.BUY, p, lots * 100, "MM", allow_iceberg=(i in (2, 4)))

        self._init_supply_budgets()

    def _opening_gap_target_pct(self) -> float:
        """
        Authentic Next-Day Opening Auction Gap based on yesterday's limit-board outcome & overnight attention:
        - LIMIT_UP_SEALED -> 昨日涨停高开溢价 (+2.6% .. +6.8%, capped at 72% of limit_pct)
        - BROKEN_BOARD    -> 昨日炸板计提核按钮低开 (-2.5% .. -6.2%, capped at -65% of limit_pct)
        - LIMIT_DOWN      -> 昨日跌停继续低开承压 (-3.2% .. -7.5%)
        - NORMAL          -> 0.0 (preserves clean baseline continuity)
        """
        lim = max(0.05, float(self.meta.limit_pct))
        heat_frac = max(0.0, min(1.0, (self.attention_score - 20.0) / 70.0))
        if self.prev_day_board_outcome == "LIMIT_UP_SEALED":
            raw = 0.026 + heat_frac * 0.036 + self.rng.uniform(0.0, 0.012)
            return round(min(lim * 0.72, raw), 4)
        if self.prev_day_board_outcome == "BROKEN_BOARD":
            raw = -(0.025 + heat_frac * 0.028 + self.rng.uniform(0.0, 0.012))
            return round(max(-lim * 0.65, raw), 4)
        if self.prev_day_board_outcome == "LIMIT_DOWN":
            raw = -(0.032 + heat_frac * 0.030 + self.rng.uniform(0.0, 0.015))
            return round(max(-lim * 0.75, raw), 4)
        return 0.0

    def jump_session(self, target: str) -> None:
        # Preserve current simulated trading date so jumping to 09:15 / 15:05 after `+5日/+20日` never rewinds date!
        base_dt = self.sim_clock if self.sim_clock is not None else datetime.now(CST)
        if target == "OPEN_AUCTION":
            self.sim_clock = base_dt.replace(hour=9, minute=15, second=0, microsecond=0)
            self._seed_call_auction_book(center_cents=to_cents(self.meta.prev_close), is_open_auction=True)
        elif target == "OPEN_AUCTION_PRE_LOCK":
            # Jump directly to 09:19:12 with a live HotMoney spoof test wall ready to yank right before 09:20:00 lock!
            self.sim_clock = base_dt.replace(hour=9, minute=19, second=12, microsecond=0)
            self._seed_call_auction_book(
                center_cents=to_cents(self.meta.prev_close),
                is_open_auction=True,
                force_spoof=True,
            )
            self._auction_pull_sec = self.rng.randint(24, 38)
            self._mount_auction_spoof_wall()
            self._record_auction_trace(SessionPhase.OPEN_AUCTION_CANCEL, force=True)
        elif target == "OPEN_AUCTION_LOCKED":
            self.sim_clock = base_dt.replace(hour=9, minute=20, second=5, microsecond=0)
            self._seed_call_auction_book(center_cents=to_cents(self.meta.prev_close), is_open_auction=True)
        elif target == "MORNING":
            self.sim_clock = base_dt.replace(hour=9, minute=30, second=0, microsecond=0)
            self._seed_orderbook()
        elif target == "AFTERNOON":
            self.sim_clock = base_dt.replace(hour=13, minute=0, second=0, microsecond=0)
            self._seed_orderbook()
        elif target == "CLOSE_AUCTION":
            self.sim_clock = base_dt.replace(hour=14, minute=57, second=0, microsecond=0)
            self._seed_call_auction_book(center_cents=self.last_price_cents, is_open_auction=False)
        elif target == "AFTER_HOURS":
            self.sim_clock = base_dt.replace(hour=15, minute=8, second=0, microsecond=0)
            self._seed_after_hours_fixed_book()
        self._last_bar_minute = self.sim_clock.minute

    def _seed_after_hours_fixed_book(self) -> None:
        """Seed authentic 15:05-15:30 fixed-price institutional block liquidity strictly at 15:00 close for STAR & ChiNext."""
        self.book.clear_market_orders()
        if not supports_after_hours_fixed(self.meta.board):
            return
        close_c = self.last_price_cents
        base_lots = max(5, self._base_level_lots())
        ah_bid_lots = max(10, int(base_lots * self.rng.uniform(1.2, 2.8)))
        ah_ask_lots = max(10, int(base_lots * self.rng.uniform(1.2, 2.8)))
        self.book.add_passive_mkt_order(Side.BUY, close_c, ah_bid_lots * 100, agent_type="INST", allow_cross=True)
        self.book.add_passive_mkt_order(Side.SELL, close_c, ah_ask_lots * 100, agent_type="INST", allow_cross=True)

    def match_after_hours_fixed_order(
        self,
        side: Side,
        limit_price_cents: int,
        qty: int,
        user_order_id: str,
        agent_type: str = "USER",
    ) -> MatchResult:
        """
        Authentic SSE/SZSE 15:05-15:30 After-Hours Fixed-Price Matching (盘后定价交易):
        - Strictly only STAR (688) & ChiNext (300/301) eligible.
        - All executions print strictly at 15:00 closing price (`self.last_price_cents`) in time priority!
        - BUY eligible if limit_price >= close_price; SELL eligible if limit_price <= close_price.
        """
        from backend.engine.orderbook import MatchFill

        if not supports_after_hours_fixed(self.meta.board):
            return MatchResult(
                rejected=True,
                reject_reason="15:05-15:30 盘后定价交易仅支持科创板(688)与创业板(300/301)",
            )
        close_c = self.last_price_cents
        eligible = (side == Side.BUY and limit_price_cents >= close_c) or (
            side == Side.SELL and limit_price_cents <= close_c
        )
        opp_side = Side.SELL if side == Side.BUY else Side.BUY
        opp_book = self.book.asks if opp_side == Side.SELL else self.book.bids
        fills: list[MatchFill] = []
        filled_qty = 0
        rem = qty
        if eligible and close_c in opp_book:
            lvl = opp_book[close_c]
            while rem > 0 and lvl.queue:
                maker = lvl.queue[0]
                take = min(rem, maker.remaining_qty)
                if take <= 0:
                    lvl.queue.popleft()
                    continue
                maker.remaining_qty = maker.remaining_qty - take
                fills.append(
                    MatchFill(
                        price_cents=close_c,
                        quantity=take,
                        maker_entry_id=maker.entry_id,
                        maker_owner=maker.owner,
                        maker_user_order_id=maker.user_order_id,
                        maker_agent_type=maker.agent_type,
                    )
                )
                filled_qty += take
                rem -= take
                if maker.remaining_qty <= 0:
                    lvl.queue.popleft()
                    self.book.entries.pop(maker.entry_id, None)
            lvl.recompute_totals()
            if lvl.total_qty <= 0:
                opp_book.pop(close_c, None)

        resting_id: Optional[str] = None
        if rem > 0:
            # Queue unfilled remainder at exact 15:00 close price (or ineligible limit price) until 15:30
            q_p = close_c if eligible else limit_price_cents
            resting_id = self.book.add_auction_user_order(
                side=side, price_cents=q_p, qty=rem, user_order_id=user_order_id, agent_type=agent_type
            ).resting_entry_id

        mres = MatchResult(
            fills=fills,
            filled_qty=filled_qty,
            remaining_qty=rem,
            resting_entry_id=resting_id,
            resting_price_cents=(close_c if eligible else limit_price_cents) if rem > 0 else None,
            benchmark_price_cents=close_c,
            liquidity_note=(
                f"盘后定价成交 {filled_qty}股 @ 收盘价¥{from_cents(close_c):.2f}"
                if filled_qty > 0
                else (f"盘后定价排队中(收盘价¥{from_cents(close_c):.2f})" if eligible else f"委托价未达收盘价¥{from_cents(close_c):.2f}，盘后挂单等待")
            ),
        )
        if filled_qty > 0:
            self._record_trade_prints(side, mres, involves_user=True, event_tag="盘后定价成交", taker_agent_type=agent_type)
        return mres

    def _seed_call_auction_book(
        self,
        center_cents: int,
        is_open_auction: bool = True,
        force_spoof: bool = False,
    ) -> None:
        self.book.clear_market_orders()
        self._auction_spoof_ids.clear()
        self._auction_spoof_dir = 0
        self._auction_spoof_pulled = False
        self._auction_spoof_planned = False
        self._auction_spoof_lots = 0
        self._auction_pull_sec = self.rng.randint(25, 50)
        self._auction_trace.clear()
        self._auction_last_trace_sec = -99

        base_lots = self._base_level_lots()
        gap_pct = self._opening_gap_target_pct() if is_open_auction else 0.0
        if is_open_auction and self.sim_clock.hour == 9 and self.sim_clock.minute < 20:
            # Authentic 09:15-09:19:50 A-share test-wall spoof (试盘假封单) on active / board-event stocks
            if force_spoof or self.prev_day_board_outcome != "NORMAL" or self.attention_score >= 30.0 or self.rng.random() < 0.60:
                self._auction_spoof_planned = True
        if abs(gap_pct) >= 0.01:
            eq = max(self.book.limit_down_cents, min(self.book.limit_up_cents, int(round(center_cents * (1.0 + gap_pct)))))
            buy_tilt = 2.35 if gap_pct > 0 else 0.52
            sell_tilt = 0.55 if gap_pct > 0 else 2.35
            if self.prev_day_board_outcome == "LIMIT_UP_SEALED":
                self._set_game_event("竞价高开抢筹", f"🔥 昨日涨停隔夜发酵！早盘集合竞价抢筹高开 {gap_pct * 100:+.2f}%！", ttl=18.0)
            elif self.prev_day_board_outcome == "BROKEN_BOARD":
                self._set_game_event("竞价核按钮低开", f"💣 昨日炸板套牢盘隔夜计提！早盘集合竞价核按钮低开 {gap_pct * 100:+.2f}%！", ttl=18.0)
            elif self.prev_day_board_outcome == "LIMIT_DOWN":
                self._set_game_event("跌停延续承压", f"📉 昨日跌停封死延续恐慌！早盘集合竞价低开 {gap_pct * 100:+.2f}%！", ttl=18.0)
        else:
            gap_ticks = self.rng.randint(-4, 4)
            eq = max(self.book.limit_down_cents, min(self.book.limit_up_cents, center_cents + gap_ticks))
            buy_tilt = 1.0
            sell_tilt = 1.0
        self.fair_value = float(eq)
        etf_scale = 1.55 if (not is_open_auction and self._cap_tier() in ("MID", "MEGA")) else 1.0
        for delta in range(-6, 7):
            p = eq + delta
            if p < self.book.limit_down_cents or p > self.book.limit_up_cents:
                continue
            if delta <= 3:
                b_lots = max(2, int(base_lots * buy_tilt * etf_scale * self.rng.uniform(0.5, 2.2)))
                self._add_split_mkt_orders(Side.BUY, p, b_lots * 100, "HOTMONEY" if gap_pct > 0 else "INST", allow_cross=True)
            if delta >= -3:
                a_lots = max(2, int(base_lots * sell_tilt * etf_scale * self.rng.uniform(0.5, 2.2)))
                self._add_split_mkt_orders(Side.SELL, p, a_lots * 100, "PROFIT" if gap_pct < 0 else "INST", allow_cross=True)
        init_phase = phase_for_hhmmss(self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second)
        if is_call_auction_phase(init_phase):
            self._record_auction_trace(init_phase, force=True)

    def _record_auction_trace(self, phase: SessionPhase, force: bool = False) -> None:
        """Append a call-auction equilibrium sample (time, ref_price, matched/unmatched lots, spoof flag)."""
        if not is_call_auction_phase(phase):
            return
        cur_tot_sec = self.sim_clock.hour * 3600 + self.sim_clock.minute * 60 + self.sim_clock.second
        if not force and (cur_tot_sec - self._auction_last_trace_sec) < 4:
            return
        self._auction_last_trace_sec = cur_tot_sec
        ref_c = to_cents(self.meta.prev_close) if phase != SessionPhase.CLOSE_AUCTION_LOCKED else self.last_price_cents
        eq_snap = compute_call_auction_equilibrium(self.book, ref_c, phase, can_cancel=can_cancel_in_phase(phase))
        self._auction_trace.append(
            CallAuctionTracePoint(
                time_str=self.sim_clock.strftime("%H:%M:%S"),
                ref_price=eq_snap.ref_price,
                matched_lots=eq_snap.matched_volume_lots,
                unmatched_lots=eq_snap.unmatched_volume_lots,
                unmatched_side=eq_snap.unmatched_side,
                spoof_active=bool(self._auction_spoof_ids),
            )
        )

    def _mount_auction_spoof_wall(self) -> int:
        """Mount a pre-09:20 HotMoney fake limit-up/down test wall pushing indicative equilibrium."""
        if self._auction_spoof_ids:
            return self._auction_spoof_lots
        base_lots = self._base_level_lots()
        self._auction_spoof_dir = -1 if self.prev_day_board_outcome in ("BROKEN_BOARD", "LIMIT_DOWN") else 1
        sp_side = Side.BUY if self._auction_spoof_dir > 0 else Side.SELL
        sp_price = (
            self.book.limit_up_cents
            if self._auction_spoof_dir > 0
            else self.book.limit_down_cents
        )
        wall_lots = max(30, int(base_lots * self.rng.uniform(8.0, 16.0)))
        for _k in range(3):
            eid = self.book.add_passive_mkt_order(
                sp_side, sp_price, max(100, (wall_lots // 3) * 100), agent_type="HOTMONEY", allow_cross=True
            )
            if eid:
                self._auction_spoof_ids.append(eid)
        self._auction_spoof_lots = wall_lots
        act_cn = "假涨停封单试盘" if self._auction_spoof_dir > 0 else "假跌停核按钮试盘"
        self._set_game_event(
            f"竞价{act_cn}",
            f"🎭 09:15-09:20可撤单试盘期：游资挂出 {wall_lots}手{act_cn}（注意09:19:50前随时撤单诱盘！）",
            ttl=20.0,
        )
        return wall_lots

    def set_liquidity_profile(self, profile: LiquidityProfile) -> None:
        self.liquidity_profile = profile
        if profile in (LiquidityProfile.THIN, LiquidityProfile.CRISIS):
            keep_ratio = 0.24 if profile == LiquidityProfile.THIN else 0.08
            for side in (Side.BUY, Side.SELL):
                book = self.book.bids if side == Side.BUY else self.book.asks
                for p in list(book.keys()):
                    lvl = book[p]
                    trim = int(lvl.total_qty * (1.0 - keep_ratio)) // 100 * 100
                    if trim > 0:
                        self.book.trim_mkt_liquidity(side, p, trim, prefer_front=False)
            self._init_supply_budgets()
        else:
            self._init_supply_budgets()
            self._replenish_mm_quotes(force_full=True)

    def trigger_scenario(self, scenario: ScenarioType) -> None:
        self.scenario = scenario
        if scenario != ScenarioType.NORMAL:
            self._drill_dirty_min = True
        if scenario == ScenarioType.RALLY_LIMIT_UP:
            self.scenario_ticks_left = 55
            self.momentum = 0.0075
            self.ask_vacuum_sec = max(self.ask_vacuum_sec, 12.0)
            self.ask_float_budget_shares = int(self.ask_float_budget_shares * 0.25)
            self._set_game_event("游资点火封板", "🔥 游资点火抢筹扫板，卖盘筹码急速萎缩！")
        elif scenario == ScenarioType.CRASH_LIMIT_DOWN:
            self.scenario_ticks_left = 55
            self.momentum = -0.0075
            self.bid_vacuum_sec = max(self.bid_vacuum_sec, 12.0)
            self.bid_float_budget_shares = int(self.bid_float_budget_shares * 0.25)
            self._set_game_event("核按钮踩踏", "💥 核按钮疯狂砸盘，买盘承接瞬间枯竭！")
        elif scenario == ScenarioType.BREAK_LIMIT:
            self.scenario_ticks_left = 35
            if self.last_price_cents >= self.book.limit_up_cents - 1:
                self.momentum = -0.0090
                self.ask_vacuum_sec = 0.0
                self.ask_float_budget_shares = self.ask_supply_max_shares
                self._set_game_event("炸板大跳水", "⚡ 潜伏巨额获利盘砸穿涨停封单，炸板踩踏开始！")
            elif self.last_price_cents <= self.book.limit_down_cents + 1:
                self.momentum = 0.0090
                self.bid_vacuum_sec = 0.0
                self.bid_float_budget_shares = self.bid_supply_max_shares
                self._set_game_event("地天撬板", "⚡ 游资大资金进场猛吃跌停压单，开始撬板反攻！")
            else:
                self.momentum = self.rng.choice([-0.006, 0.006])
        elif scenario == ScenarioType.LIQUIDITY_SHOCK:
            self.scenario_ticks_left = 45
            self.mm_shock_cooldown = 18.0
            self.ask_vacuum_sec = 16.0
            self.bid_vacuum_sec = 16.0
            self.ask_float_budget_shares = int(self.ask_float_budget_shares * 0.15)
            self.bid_float_budget_shares = int(self.bid_float_budget_shares * 0.15)
            for side in (Side.BUY, Side.SELL):
                book = self.book.bids if side == Side.BUY else self.book.asks
                for p in list(book.keys()):
                    lvl = book[p]
                    trim = int(lvl.total_qty * 0.85) // 100 * 100
                    if trim > 0:
                        self.book.trim_mkt_liquidity(side, p, trim, prefer_front=False)
            self._set_game_event("流动性瞬间枯竭", "⚠ 突发盘口抽血！双边做市商紧急撤单，盘口出现深度断层！")
        else:
            self.scenario_ticks_left = 0

    def apply_sector_impulse(self, direction: float, strength: float, leader_name: str) -> None:
        """Real A-share Sector Contagion: big sweep/seal on a sector leader ripples into sibling stocks!"""
        s = max(0.2, min(2.0, strength))
        d = 1.0 if direction >= 0 else -1.0
        self.momentum = max(-0.006, min(0.006, self.momentum + d * 0.0014 * s))
        self.fair_value = max(
            float(self.book.limit_down_cents),
            min(float(self.book.limit_up_cents), self.fair_value * (1.0 + d * 0.0022 * s)),
        )
        self._resonance_dir = 1 if d > 0 else -1
        self._resonance_ticks = max(self._resonance_ticks, int(round(3 + 2 * s)))
        self._hawkes_intensity = min(3.2, self._hawkes_intensity + 0.65 * s)
        act = "扫盘拉升" if d > 0 else "砸盘跳水"
        self._set_game_event(
            "板块龙头联动",
            f"🔗 板块联动：受同板块龙头 {leader_name} {act}传导，资金开始同步异动！",
            ttl=12.0,
        )

    def inject_catalyst(
        self,
        catalyst_type: str,
        intensity: float = 1.0,
        headline: str = "",
    ) -> tuple[str, str, float, float, float]:
        """
        Authentic A-Share Mid-Session Breaking Announcement / Policy Catalyst Shock Engine:
        - Bullish catalysts (EARNINGS_BEAT / POLICY_TAILWIND / MAJOR_CONTRACT): fair value leaps,
          sellers pull quotes, attention & retail discovery surge, HotMoney sweeps!
        - Bearish catalysts (REGULATORY_INQUIRY / SHAREHOLDER_REDUCE / EARNINGS_MISS): fair value drops,
          buyers pull bids, panic sentiment flips deeply negative with zero fake chase bids!
        Returns (direction, resolved_headline, shift_pct, att_before, att_after).
        """
        CATALYST_SPECS = {
            "EARNINGS_BEAT": ("BULL", 0.032, 34.0, f"📢 突发利好：{self.meta.name}业绩预告大幅超预期预增！"),
            "POLICY_TAILWIND": ("BULL", 0.028, 36.0, f"📢 政策重磅：{self.meta.sector}行业获国家级产业政策强催化！"),
            "MAJOR_CONTRACT": ("BULL", 0.025, 28.0, f"📢 重大公告：{self.meta.name}中标核心大额订单！"),
            "REGULATORY_INQUIRY": ("BEAR", -0.026, 26.0, f"⚠️ 监管问询：{self.meta.name}突发交易所问询函引发避险！"),
            "SHAREHOLDER_REDUCE": ("BEAR", -0.024, 24.0, f"⚠️ 减持公告：{self.meta.name}控股股东拟大额减持！"),
            "EARNINGS_MISS": ("BEAR", -0.038, 34.0, f"💣 业绩暴雷：{self.meta.name}业绩大幅下修触发踩踏抛盘！"),
        }
        direction, base_shift, base_att_jump, default_hl = CATALYST_SPECS.get(
            catalyst_type, ("BULL", 0.025, 28.0, f"📢 突发事件催化：{self.meta.name}")
        )
        hl = headline.strip() or default_hl
        inten = max(0.4, min(2.0, float(intensity)))
        shift_frac = max(-self.meta.limit_pct * 0.85, min(self.meta.limit_pct * 0.85, base_shift * inten))
        att_before = self.attention_score

        # 1. Re-price fair value & ignite order-flow momentum
        new_fv = max(float(self.book.limit_down_cents), min(float(self.book.limit_up_cents), self.fair_value * (1.0 + shift_frac)))
        actual_shift_pct = round(((new_fv - self.fair_value) / max(1.0, self.fair_value)) * 100.0, 2)
        self.fair_value = new_fv
        self.momentum = max(-0.0085, min(0.0085, self.momentum + (0.0045 if direction == "BULL" else -0.0045) * inten))
        self._hawkes_intensity = min(3.4, self._hawkes_intensity + 1.1 * inten)
        self._resonance_dir = 1 if direction == "BULL" else -1
        self._resonance_ticks = max(self._resonance_ticks, int(round(7 + 5 * inten)))

        # 2. Immediate orderbook quote-pullback on the vulnerable side (makers flee toxic news!)
        trim_side = Side.SELL if direction == "BULL" else Side.BUY
        book = self.book.asks if trim_side == Side.SELL else self.book.bids
        trim_ratio = min(0.70, 0.38 * inten)
        for p in list(book.keys())[:5]:
            lvl = book[p]
            cut = int(lvl.visible_total_qty * trim_ratio) // 100 * 100
            if cut >= 100:
                self.book.trim_mkt_liquidity(trim_side, p, cut, prefer_front=True)
        if direction == "BULL":
            self.ask_vacuum_sec = max(self.ask_vacuum_sec, 4.0 * inten)
            self.retail_fomo_sentiment = round(min(0.92, max(0.35, self.retail_fomo_sentiment + 0.45 * inten)), 3)
        else:
            self.bid_vacuum_sec = max(self.bid_vacuum_sec, 4.0 * inten)
            self.retail_fomo_sentiment = round(max(-0.95, min(-0.40, self.retail_fomo_sentiment - 0.50 * inten)), 3)
            self.retail_bid_expansion_mult = 1.0

        # 3. Instant Attention & Retail Discovery Jump (scaled by cap-tier elasticity!)
        elast = self._discovery_elasticity()
        self.attention_score = round(min(100.0, self.attention_score + base_att_jump * inten * min(1.35, elast)), 2)
        cat_chg = ((from_cents(self.last_price_cents) - max(0.01, self.meta.prev_close)) / max(0.01, self.meta.prev_close)) * 100.0
        self.visibility_stage, self.visibility_label = self._visibility_stage_for(self.attention_score, chg_pct=cat_chg)
        base_att = self._base_attention_score()
        excess_att = max(0.0, self.attention_score - base_att)
        tier = self._cap_tier()
        if tier in ("MICRO", "SMALL"):
            self.retail_entry_rate_mult = round(min(11.0, 1.0 + (excess_att / 14.0) ** 1.38 * 1.15), 2)
        elif tier == "MID":
            self.retail_entry_rate_mult = round(min(6.5, 1.0 + (excess_att / 18.0) ** 1.25 * 0.95), 2)
        else:
            self.retail_entry_rate_mult = round(min(3.2, 1.0 + (excess_att / 25.0) * 0.85), 2)

        self._set_game_event("突发利好催化" if direction == "BULL" else "突发利空冲击", hl, ttl=22.0)
        self._emit_radar_event(
            "ROCKET_LAUNCH" if direction == "BULL" else "RAPID_DIVE",
            "突发利好点火" if direction == "BULL" else "突发利空跳水",
            direction,
            hl,
            cooldown_sec=0.0,
        )
        return direction, hl, actual_shift_pct, att_before, self.attention_score

    # ==================== USER ACTION -> ADVERSARIAL REACTION HOOKS ====================

    def record_user_trade_impact(
        self,
        side: Side,
        match_res: MatchResult,
        is_ai_bot: bool = False,
        ai_label: str = "",
    ) -> None:
        """
        True Finite-Float Scarcity + Vacuum Lock + Adverse-Selection Pullback + HotMoney Resonance!
        When the user sweeps heavily or empties the opposing book, the emptied side STAYS EMPTY
        instead of magically refilling out of thin air.
        """
        if match_res.filled_qty <= 0 or not match_res.fills:
            return

        params = PROFILE_PARAMS[self.liquidity_profile]
        impact_mult = params["impact_mult"]
        filled_qty = match_res.filled_qty
        filled_lots = max(1, filled_qty // 100)
        levels_swept = len({f.price_cents for f in match_res.fills})
        last_fill_p = match_res.fills[-1].price_cents
        direction = 1.0 if side == Side.BUY else -1.0

        # Reference depth & ratio
        ref_side_vol = max(400, self._base_level_lots() * 100 * 4)
        q_ratio = filled_qty / ref_side_vol
        chg_pct = (from_cents(last_fill_p) - self.meta.prev_close) / max(0.01, self.meta.prev_close)

        # 1. STRICT FINITE-FLOAT DEBIT (T+1 scarcity: shares bought today leave intraday sellable float!)
        if side == Side.BUY:
            self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - filled_qty)
            self._ofi_score += filled_lots * 1.4
            rem_opp_levels = len(self.book.asks)
            rem_opp_vol = self.book.total_side_volume(Side.SELL)
        else:
            self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - filled_qty)
            self._ofi_score -= filled_lots * 1.4
            rem_opp_levels = len(self.book.bids)
            rem_opp_vol = self.book.total_side_volume(Side.BUY)

        emptied_book = (rem_opp_levels == 0 or rem_opp_vol == 0)

        # Tag trade print accurately for 短线精灵 (distinguish human vs AI Arena bots!)
        tag = None
        if is_ai_bot:
            tag = f"🤖{ai_label or 'AI'}{'买' if side == Side.BUY else '卖'}"
        elif emptied_book:
            tag = "买空卖盘" if side == Side.BUY else "砸空买盘"
        elif levels_swept >= 3:
            tag = "扫盘抢筹" if side == Side.BUY else "砸穿多档"
        elif any(f.hit_iceberg for f in match_res.fills):
            tag = "击中冰山"
        self._record_trade_prints(
            side,
            match_res,
            involves_user=(not is_ai_bot),
            event_tag=tag,
            taker_agent_type="MODEL" if is_ai_bot else "USER",
            taker_bot_label=ai_label if is_ai_bot else "",
        )

        # 2. TRUE KYLE'S LAMBDA & L1-CONSUMPTION PERMANENT PRICE DISCOVERY
        # CRITICAL REALISM RULE: A small order (e.g. 10 lots) nibbling an intact 3,000-lot Ask1 MUST NOT
        # magically push fair_value past Ask1 or lift the entire book! Only genuinely CLEARED price levels
        # or heavy RMB impact relative to the stock's 1% liquidity band can shift fair_value permanently.
        tier = self._cap_tier()
        order_rmb = filled_qty * from_cents(last_fill_p)
        band_1pct = self._band_1pct_rmb()
        if self._live_l5_avg_rmb_ema > 0:
            # Align impact band with real observed exchange 5-level book depth (e.g. ¥1,710万 5-level wall on ST易购!)
            tick_frac = 0.01 / max(0.5, from_cents(last_fill_p))
            live_band_1pct = (self._live_l5_avg_rmb_ema / 5.0) * max(1.0, 0.01 / max(0.0005, tick_frac))
            band_1pct = max(band_1pct, live_band_1pct * 0.85)
        rmb_impact_pct = (order_rmb / max(60_000.0, band_1pct)) * 0.01
        sigma_min = self.sec_vol * math.sqrt(60.0)

        l1_still_intact = (
            (side == Side.BUY and self.book.best_ask_cents() == last_fill_p)
            or (side == Side.SELL and self.book.best_bid_cents() == last_fill_p)
        )
        levels_cleared = max(0, levels_swept - (1 if l1_still_intact else 0))
        opp_vol_before = max(100, rem_opp_vol + filled_qty)
        book_consume_ratio = filled_qty / opp_vol_before
        tier_vac_scale = {"MICRO": 1.65, "SMALL": 1.25, "MID": 0.95, "MEGA": 0.45}[tier]

        if levels_cleared == 0 and not emptied_book and book_consume_ratio < 0.12 and rmb_impact_pct < 0.0025:
            # Tiny nibble inside an intact L1 queue (e.g. 10 lots against 3,000 lots):
            # Apply ONLY proportional micro-impact strictly bounded inside L1 — NEVER jump fair_value past L1!
            micro_frac = min(0.0004, rmb_impact_pct * 0.45 * impact_mult)
            if side == Side.BUY:
                cap_fv = max(self.fair_value, float(last_fill_p) - 0.25)
                self.fair_value = min(cap_fv, self.fair_value * (1.0 + micro_frac))
            else:
                floor_fv = min(self.fair_value, float(last_fill_p) + 0.25)
                self.fair_value = max(floor_fv, self.fair_value * (1.0 - micro_frac))
            self.fair_value = max(float(self.book.limit_down_cents), min(float(self.book.limit_up_cents), self.fair_value))
        else:
            perm_frac = min(
                self.meta.limit_pct,
                max(
                    (0.0010 * levels_cleared if tier != "MEGA" else 0.0002 * levels_cleared),
                    rmb_impact_pct * 1.25 * impact_mult,
                    (1.10 * sigma_min * math.sqrt(q_ratio) * impact_mult) if (tier != "MEGA" and (levels_cleared >= 1 or q_ratio >= 0.25)) else 0.0,
                ),
            )
            if side == Side.BUY:
                extra_push = float(last_fill_p) * min(0.055, rmb_impact_pct * 0.65)
                lvl_push = (levels_cleared * (1.2 if tier != "MEGA" else 0.3)) if levels_cleared >= 1 else 0.0
                floor_fv = (float(last_fill_p) + max(0.5 if levels_cleared >= 1 else 0.0, extra_push, lvl_push)) if (levels_cleared >= 1 or emptied_book) else self.fair_value
                target_fv = max(self.fair_value * (1.0 + perm_frac), floor_fv)
                if l1_still_intact and not emptied_book:
                    # Ask1 is STILL intact -> fair_value cannot leap >= 1 full tick above intact Ask1 and trigger artificial book sweep!
                    target_fv = min(target_fv, max(self.fair_value, float(last_fill_p) + 0.45))
                self.fair_value = min(float(self.book.limit_up_cents), target_fv)
                if rmb_impact_pct >= 0.015 or emptied_book:
                    self.ask_supply_anchor_cents = last_fill_p
                    self.whale_regime = "MARKUP"
                    self.whale_regime_ticks = self.rng.randint(24, 46)
            else:
                extra_drop = float(last_fill_p) * min(0.055, rmb_impact_pct * 0.65)
                lvl_drop = (levels_cleared * (1.2 if tier != "MEGA" else 0.3)) if levels_cleared >= 1 else 0.0
                ceil_fv = (float(last_fill_p) - max(0.5 if levels_cleared >= 1 else 0.0, extra_drop, lvl_drop)) if (levels_cleared >= 1 or emptied_book) else self.fair_value
                target_fv = min(self.fair_value * (1.0 - perm_frac), ceil_fv)
                if l1_still_intact and not emptied_book:
                    # Bid1 is STILL intact -> fair_value cannot crash >= 1 full tick below intact Bid1!
                    target_fv = max(target_fv, min(self.fair_value, float(last_fill_p) - 0.45))
                self.fair_value = max(float(self.book.limit_down_cents), target_fv)
                if rmb_impact_pct >= 0.015 or emptied_book:
                    self.bid_supply_anchor_cents = last_fill_p
                    self.whale_regime = "SHAKEOUT"
                    self.whale_regime_ticks = self.rng.randint(28, 52)

        # 3. COMPLETE BOOK EXHAUSTION -> STRICT LIQUIDITY VACUUM!
        if emptied_book:
            vac_sec = max(7.0, params["vacuum_sec"] * tier_vac_scale * (1.45 if q_ratio >= 1.0 else 1.15))
            self._hawkes_intensity = min(4.2, self._hawkes_intensity + 1.8)
            self.mm_shock_cooldown = max(self.mm_shock_cooldown, vac_sec)

            if side == Side.BUY:
                self.ask_float_budget_shares = 0
                self.ask_vacuum_sec = max(self.ask_vacuum_sec, vac_sec)
                bb = self.book.best_bid_cents()
                floor_c = max(last_fill_p, bb or last_fill_p)
                self.ask_vacuum_floor_cents = max(self.ask_vacuum_floor_cents, floor_c)
                # Fair value MUST jump ABOVE resting bid when asks are completely empty!
                jump_ticks = max(3, int(round(floor_c * max(0.0055, min(0.045, rmb_impact_pct * 0.5)))))
                self.fair_value = min(float(self.book.limit_up_cents), max(self.fair_value, float(floor_c + jump_ticks)))
                self.momentum = min(0.0095, max(self.momentum, 0.0045))
                self._resonance_dir = 1
                self._resonance_ticks = max(self._resonance_ticks, self.rng.randint(10, 18))

                if floor_c >= self.book.limit_up_cents:
                    self._set_game_event(
                        "自然买空·涨停封板",
                        f"🔥 你的大单彻底买空卖盘并顶死涨停 ¥{from_cents(self.book.limit_up_cents):.2f}！游资排板资金开始在买一排队跟进！",
                        ttl=24.0,
                    )
                else:
                    self._set_game_event(
                        "卖盘被买空·真空",
                        f"⚡ 买量过大（吃单{filled_lots}手 / ¥{order_rmb / 1e4:.1f}万）已彻底买空全部卖盘！卖一~卖十为空，做市商避险停供！",
                        ttl=20.0,
                    )
            else:
                self.bid_float_budget_shares = 0
                self.bid_vacuum_sec = max(self.bid_vacuum_sec, vac_sec)
                ba = self.book.best_ask_cents()
                ceil_c = min(last_fill_p, ba or last_fill_p)
                self.bid_vacuum_ceiling_cents = min(self.bid_vacuum_ceiling_cents, ceil_c)
                drop_ticks = max(3, int(round(ceil_c * max(0.0065, min(0.055, rmb_impact_pct * 0.6)))))
                self.fair_value = max(float(self.book.limit_down_cents), min(self.fair_value, float(ceil_c - drop_ticks)))
                self.momentum = max(-0.0095, min(self.momentum, -0.0048))
                self._resonance_dir = -1
                self._resonance_ticks = max(self._resonance_ticks, self.rng.randint(12, 22))

                if ceil_c <= self.book.limit_down_cents:
                    self._set_game_event(
                        "自然砸空·跌停封死",
                        f"💥 巨额抛压砸空全部买盘并封死跌停 ¥{from_cents(self.book.limit_down_cents):.2f}！买盘彻底枯竭无法直接脱手！",
                        ttl=24.0,
                    )
                else:
                    self._set_game_event(
                        "买盘被砸空·真空",
                        f"💥 抛压过大（砸单{filled_lots}手 / ¥{order_rmb / 1e4:.1f}万）已砸空全部买盘！买方恐慌撤单，剩余卖单滞留卖一无人承接！",
                        ttl=22.0,
                    )
            return

        # 4. MULTI-LEVEL SWEEP -> ADVERSE SELECTION PULLBACK (惜售/恐慌撤单) + HOTMONEY RESONANCE!
        # Require genuinely CLEARED levels (not a 10-lot order nibbling a residual stub + intact L2!) AND meaningful size.
        meaningful_size = (order_rmb >= 60_000.0 or book_consume_ratio >= 0.15 or q_ratio >= 0.25)
        sweep_trigger = (
            (levels_cleared >= 2 and meaningful_size and (tier in ("MICRO", "SMALL") or rmb_impact_pct >= 0.004))
            or (levels_cleared >= 1 and q_ratio >= (0.35 if tier != "MEGA" else 0.75))
            or (rmb_impact_pct >= 0.012 and book_consume_ratio >= 0.12)
        )
        if sweep_trigger:
            vac_sec = max(3.5, params["vacuum_sec"] * tier_vac_scale * min(1.4, 0.45 + 0.22 * levels_swept))
            self.mm_shock_cooldown = max(self.mm_shock_cooldown, vac_sec * 0.9)
            self._hawkes_intensity = min(3.8, self._hawkes_intensity + 1.15 * math.sqrt(max(0.5, q_ratio)))
            self.momentum = max(-0.0085, min(0.0085, self.momentum + direction * min(0.0055, max(0.0012 * levels_swept, rmb_impact_pct * 0.14))))

            opp_side = Side.SELL if side == Side.BUY else Side.BUY
            pull_depth = 6 if (tier in ("MICRO", "SMALL") and rmb_impact_pct >= 0.015) else 4
            opp_prices = self.book.sorted_ask_prices()[:pull_depth] if opp_side == Side.SELL else self.book.sorted_bid_prices()[:pull_depth]
            opp_book = self.book.asks if opp_side == Side.SELL else self.book.bids
            pulled_lots = 0
            for idx_p, op in enumerate(opp_prices):
                lvl = opp_book.get(op)
                if not lvl or lvl.visible_total_qty < 100:
                    continue
                if tier in ("MICRO", "SMALL") and rmb_impact_pct >= 0.018:
                    # Heavy micro-cap nuclear dump/sweep: opposing book panics and pulls 75-100%!
                    pull_ratio = self.rng.uniform(0.75, 1.0)
                elif idx_p < 2 and (levels_swept >= 3 or q_ratio >= 0.7):
                    pull_ratio = self.rng.uniform(0.60, 1.0)
                else:
                    pull_ratio = self.rng.uniform(0.35, 0.72) if tier != "MEGA" else self.rng.uniform(0.15, 0.40)
                pull_qty = int(lvl.visible_total_qty * pull_ratio) // 100 * 100
                if pull_qty > 0:
                    pulled = self.book.trim_mkt_liquidity(opp_side, op, pull_qty, prefer_front=False)
                    pulled_lots += pulled // 100

            # Re-check if seller/buyer panic-cancel just emptied the entire opposing side!
            if side == Side.BUY:
                if pulled_lots > 0:
                    self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - pulled_lots * 100)
                self.ask_vacuum_sec = max(self.ask_vacuum_sec, vac_sec)
                self.ask_vacuum_floor_cents = max(self.ask_vacuum_floor_cents, last_fill_p)
                if len(self.book.asks) == 0:
                    self.ask_float_budget_shares = 0
                    self._set_game_event(
                        "惜售撤单·卖盘真空",
                        f"⚡ 扫穿 {levels_swept} 档引发卖盘集体惜售撤单（撤 {pulled_lots}手），卖盘彻底空档！",
                        ttl=18.0,
                    )
                elif chg_pct < 0.055:
                    self._resonance_dir = 1
                    self._resonance_ticks = max(self._resonance_ticks, self.rng.randint(5, 11))
                    self._set_game_event(
                        "游资跟风点火",
                        f"🔥 扫穿 {levels_swept} 档卖盘（{filled_lots}手），对手盘惜售撤单 {pulled_lots}手，游资跟风盘点火抢筹！",
                        ttl=15.0,
                    )
                else:
                    # High-altitude divergence!
                    self.whale_regime = "DISTRIBUTE"
                    self.whale_regime_ticks = self.rng.randint(18, 35)
                    self._set_game_event(
                        "高位分歧博弈",
                        f"⚔ 高位拉升（+{chg_pct*100:.1f}%）扫穿 {levels_swept} 档！获利盘蠢蠢欲动，随时可能反手兑现砸盘！",
                        ttl=16.0,
                    )
            else:
                if pulled_lots > 0:
                    self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - pulled_lots * 100)
                self.bid_vacuum_sec = max(self.bid_vacuum_sec, vac_sec)
                self.bid_vacuum_ceiling_cents = min(self.bid_vacuum_ceiling_cents, last_fill_p)
                if len(self.book.bids) == 0:
                    self.bid_float_budget_shares = 0
                    self._set_game_event(
                        "恐慌撤单·买盘真空",
                        f"💥 砸穿 {levels_swept} 档吓跑下方买盘（恐慌撤买 {pulled_lots}手），买盘彻底空档！",
                        ttl=18.0,
                    )
                else:
                    self._resonance_dir = -1
                    self._resonance_ticks = max(self._resonance_ticks, self.rng.randint(5, 10))
                    self._set_game_event(
                        "恐慌跟风砸盘",
                        f"📉 砸穿 {levels_swept} 档买盘（{filled_lots}手），下方买单惊恐撤单 {pulled_lots}手，恐慌盘顺势杀跌！",
                        ttl=15.0,
                    )

    def on_user_resting_order(self, side: Side, price_cents: int, visible_qty: int, is_iceberg: bool) -> None:
        """
        Strategic Counterparty Reaction to User's Resting Order on the Book!
        - Large VISIBLE buy wall -> Quant front-runs (+1 tick) OR Whale ambushes with exit-liquidity dump!
        - Large VISIBLE sell wall -> Quant/retail undercuts (-1 tick) OR HotMoney squeezes through it!
        - ICEBERG order (small visible slice) -> Counterparties stay blind to true size (strategic reward!).
        """
        ba = self.book.best_ask_cents()
        bb = self.book.best_bid_cents()
        l1_vis = 0
        if side == Side.BUY and bb is not None and bb in self.book.bids:
            l1_vis = self.book.bids[bb].visible_total_qty
        elif side == Side.SELL and ba is not None and ba in self.book.asks:
            l1_vis = self.book.asks[ba].visible_total_qty
        other_l1 = max(0, l1_vis - visible_qty)
        base_shares = max(200, self._base_level_lots() * 100, other_l1)
        wall_ratio = visible_qty / base_shares
        vis_lots = max(1, visible_qty // 100)
        chg_pct = (from_cents(price_cents) - self.meta.prev_close) / max(0.01, self.meta.prev_close)

        # Reward stealth Iceberg orders!
        if is_iceberg and wall_ratio < 1.0:
            self._set_game_event(
                "冰山隐单潜伏",
                f"🧊 冰山单明盘仅露 {vis_lots}手，对手盘量化算法未察觉真实大单意图，隐蔽挂单中",
                ttl=10.0,
            )
            return

        if wall_ratio < 1.15:
            return

        if side == Side.BUY:
            # 1) If ask side is empty & user parked high bid -> push fair value up, but NEVER front-run above last_price!
            if ba is None:
                self.fair_value = min(float(self.book.limit_up_cents), max(self.fair_value, float(price_cents + 2)))
                if price_cents < self.book.limit_up_cents and price_cents < self.last_price_cents:
                    # Quant/HotMoney jumps 1 tick ABOVE user's bid (staying <= last_price so untraded quotes don't detach!)
                    front_p = min(self.book.limit_up_cents, self.last_price_cents, price_cents + 1)
                    q_shares = max(100, int(base_shares * self.rng.uniform(0.35, 0.85)) // 100 * 100)
                    eid = self.book.add_passive_mkt_order(Side.BUY, front_p, q_shares, agent_type="QUANT")
                    if eid:
                        self._front_run_entry_ids.append(eid)
                    self._set_game_event(
                        "卖盘真空·抢价排队",
                        f"🤖 卖盘已空！量化游资在 ¥{from_cents(front_p):.2f} 抢先加价 +1分 排在你前方抢筹！",
                        ttl=14.0,
                    )
                return

            # 2) Elevated price or DISTRIBUTE regime -> WHALE EXIT-LIQUIDITY AMBUSH (借托单砸盘出货!)
            if (chg_pct >= 0.015 or self.whale_regime == "DISTRIBUTE") and self.ask_vacuum_sec <= 0.0:
                self._user_bait_mode = "DUMP_INTO_BID"
                self._user_bait_price = price_cents
                self._user_bait_ticks = self.rng.randint(4, 8)
                self.whale_regime = "DISTRIBUTE"
                self._set_game_event(
                    "主力借托单出货",
                    f"🎯 买一暴露 {vis_lots}手明盘大托单！主力嗅到接盘流动性，准备借你托单分批砸盘出货！（可用冰山单隐藏体量）",
                    ttl=16.0,
                )
            else:
                # 3) Normal/Low price -> QUANT PENNY-JUMPING FRONT-RUN (+1 tick ahead of your bid!)
                front_p = price_cents + 1
                if front_p < ba:
                    q_shares = max(100, int(base_shares * self.rng.uniform(0.45, 1.10)) // 100 * 100)
                    eid = self.book.add_passive_mkt_order(Side.BUY, front_p, q_shares, agent_type="QUANT")
                    if eid:
                        self._front_run_entry_ids.append(eid)
                    self._set_game_event(
                        "量化抢跑买一",
                        f"🤖 检测到你的 ¥{from_cents(price_cents):.2f} ({vis_lots}手)大托单！量化抢跑挂单 ¥{from_cents(front_p):.2f} 垫单抢筹（用冰山单可防抢跑）",
                        ttl=15.0,
                    )
                else:
                    # Spread is 1 tick: front-runner sits slightly higher or waits to bait
                    self._set_game_event(
                        "托单护盘博弈",
                        f"🛡 买一挂出 {vis_lots}手显性托单，场内多空正在试探你的承接决心！",
                        ttl=12.0,
                    )
        else:
            # User hung a huge VISIBLE sell wall (压单)
            if bb is None:
                self.fair_value = max(float(self.book.limit_down_cents), min(self.fair_value, float(price_cents - 2)))
                # Never undercut below last_price when bids are empty (prevents phantom ask ladder far below last trade!)
                if price_cents > self.book.limit_down_cents and price_cents > self.last_price_cents:
                    cut_p = max(self.book.limit_down_cents, self.last_price_cents, price_cents - 1)
                    q_shares = max(100, int(base_shares * self.rng.uniform(0.35, 0.85)) // 100 * 100)
                    eid = self.book.add_passive_mkt_order(Side.SELL, cut_p, q_shares, agent_type="QUANT")
                    if eid:
                        self._front_run_entry_ids.append(eid)
                    self._set_game_event(
                        "买盘真空·踩踏抢卖",
                        f"📉 买盘枯竭！场内资金抢先压低至 ¥{from_cents(cut_p):.2f} 排在你前方抢跑出逃！",
                        ttl=14.0,
                    )
                return

            if self.momentum > 0.0018 or self.whale_regime == "MARKUP":
                self._user_bait_mode = "SQUEEZE_ASK"
                self._user_bait_price = price_cents
                self._user_bait_ticks = self.rng.randint(3, 6)
                self._set_game_event(
                    "游资强吃压单",
                    f"🔥 卖盘挂出 {vis_lots}手大压单，强势游资试图直接吃掉你的压单逼空拉升！",
                    ttl=15.0,
                )
            else:
                # Undercut 1 tick below user's sell wall!
                cut_p = price_cents - 1
                if cut_p > bb:
                    q_shares = max(100, int(base_shares * self.rng.uniform(0.45, 1.10)) // 100 * 100)
                    eid = self.book.add_passive_mkt_order(Side.SELL, cut_p, q_shares, agent_type="QUANT")
                    if eid:
                        self._front_run_entry_ids.append(eid)
                    self._set_game_event(
                        "量化抢跑低卖",
                        f"📉 卖盘暴露 {vis_lots}手大压单吓跑跟风盘！量化抢先压价至 ¥{from_cents(cut_p):.2f} 抢跑砸出！",
                        ttl=15.0,
                    )
                else:
                    self.momentum = max(-0.006, self.momentum - 0.0014)
                    self._set_game_event(
                        "巨量压盘承压",
                        f"🧱 卖一压出 {vis_lots}手巨单，买盘观望情绪升温！",
                        ttl=12.0,
                    )

    def on_user_cancel_order(self, side: Side, price_cents: int, cancelled_visible_qty: int) -> None:
        """
        Authentic Spoofing / Support-Pull Reaction (撤托砸盘 / 撤压拉升)!
        """
        base_shares = max(200, self._base_level_lots() * 100)
        if cancelled_visible_qty < base_shares * 1.1:
            return

        vis_lots = max(1, cancelled_visible_qty // 100)
        # Abort any active whale ambush targeting the cancelled order
        if self._user_bait_price == price_cents:
            self._user_bait_mode = None
            self._user_bait_ticks = 0

        # Front-runners who leaned on user's wall immediately cancel!
        for eid in list(self._front_run_entry_ids):
            self.book.cancel_entry(eid)
        self._front_run_entry_ids.clear()

        if side == Side.BUY:
            self.momentum = max(-0.007, self.momentum - 0.0024)
            self.fair_value = max(float(self.book.limit_down_cents), self.fair_value - max(2.0, self.fair_value * 0.0018))
            self._resonance_dir = -1
            self._resonance_ticks = max(self._resonance_ticks, 4)
            self._set_game_event(
                "撤托引发砸盘",
                f"💨 买盘 {vis_lots}手大托单突然撤单！前排量化抢跑盘瞬间撤单并反手砸盘！",
                ttl=15.0,
            )
        else:
            self.momentum = min(0.007, self.momentum + 0.0024)
            self.fair_value = min(float(self.book.limit_up_cents), self.fair_value + max(2.0, self.fair_value * 0.0018))
            self._resonance_dir = 1
            self._resonance_ticks = max(self._resonance_ticks, 4)
            self._set_game_event(
                "撤压引发抢筹",
                f"⚡ 卖盘 {vis_lots}手大压单突然撤除！观望买盘瞬间涌入向上抢筹！",
                ttl=15.0,
            )

    @staticmethod
    def _seat_profile_info(seat_key: str, seat_type: str) -> tuple[str, str, str]:
        """Return (alias, style_tag, next_day_premium_hint) for iconic A-share Dragon-Tiger seats."""
        table: dict[str, tuple[str, str, str]] = {
            "HM_1": ("章盟主", "大资金趋势主升", "偏多·格局"),
            "HM_2": ("炒股养家", "打板情绪接力", "偏多·溢价"),
            "HM_3": ("作手新一", "高辨识龙头接力", "偏多·溢价"),
            "HM_4": ("呼家楼", "强封板锁仓主攻", "强多·格局"),
            "WHALE_1": ("孙哥·溧阳路", "主力波段控盘", "中性·博弈"),
            "WHALE_2": ("方新侠", "大票中军趋势主升", "偏多·格局"),
            "INST_1": ("机构专用", "基本面趋势建仓", "偏多·趋势"),
            "QUANT_1": ("量化高频", "高频做T次日易砸", "偏空·易砸"),
            "RET_1": ("拉萨天团", "散户大本营高换手", "中性·分歧"),
            "RET_2": ("拉萨东环", "散户接力分歧盘", "中性·分歧"),
            "USER": ("我方自营", "主账户实操席位", "自定义"),
            "MM_1": ("做市流动性", "盘口承接做市", "中性"),
        }
        if seat_key in table:
            return table[seat_key]
        if seat_type == "AI_BOT":
            return ("AI量化席位", "程序化策略博弈", "中性·量化")
        return (seat_type, "常规营业部席位", "中性")

    def _resolve_seat(
        self,
        owner: str,
        user_order_id: Optional[str],
        agent_type: str,
        slot_hint: int = 0,
        bot_label: str = "",
    ) -> tuple[str, str, str]:
        """Map an order fill participant into an authentic A-share brokerage seat for Simulated LHB."""
        if owner == "USER":
            if bot_label:
                return f"BOT:{bot_label}", f"AI量化席位({bot_label})", "AI_BOT"
            if user_order_id and user_order_id.startswith("BOT:"):
                parts = user_order_id.split(":", 2)
                bid = parts[1] if len(parts) >= 2 else "AI"
                return f"BOT:{bid}", f"AI量化席位({bid})", "AI_BOT"
            return "USER", "我方自营席位(主账户)", "USER"
        at = (agent_type or "MM").upper()
        if at == "HOTMONEY":
            idx = slot_hint % 4
            if idx == 0:
                return "HM_1", "国泰君安上海江苏路营业部", "HOTMONEY"
            if idx == 1:
                return "HM_2", "华鑫证券上海宛平南路营业部", "HOTMONEY"
            if idx == 2:
                return "HM_3", "国泰君安南京太平南路营业部", "HOTMONEY"
            return "HM_4", "中信建投北京朝外大街营业部", "HOTMONEY"
        if at in ("WHALE", "PROFIT"):
            if slot_hint % 2 == 0:
                return "WHALE_1", "中信证券上海溧阳路营业部", "WHALE"
            return "WHALE_2", "兴业证券陕西分公司", "WHALE"
        if at in ("INST", "INST_ICE"):
            return "INST_1", "机构专用席位", "INST"
        if at == "QUANT":
            return "QUANT_1", "华泰证券总部(量化席位)", "QUANT"
        if at == "RETAIL":
            if slot_hint % 2 == 0:
                return "RET_1", "东方财富拉萨团结路第一营业部", "RETAIL"
            return "RET_2", "东方财富拉萨东环路第二营业部", "RETAIL"
        return "MM_1", "做市商流动性席位", "MM"

    def _credit_seat_fill(self, seat_key: str, seat_name: str, seat_type: str, is_buy: bool, amount_rmb: float) -> None:
        if amount_rmb <= 0:
            return
        self._seat_meta[seat_key] = (seat_name, seat_type)
        rec = self._seat_flows.get(seat_key)
        if rec is None:
            rec = [0.0, 0.0]
            self._seat_flows[seat_key] = rec
        if is_buy:
            rec[0] += amount_rmb
        else:
            rec[1] += amount_rmb

    def get_sim_lhb(self) -> SimLhbResponse:
        """Build authentic Simulated Dragon-Tiger List (仿真龙虎榜买卖前五席位) from real double-sided match fills."""
        lp = from_cents(self.last_price_cents)
        pc = max(0.01, self.meta.prev_close)
        chg_pct = round(((lp - pc) / pc) * 100.0, 2)
        hi = from_cents(self.high_price_cents)
        lo = from_cents(self.low_price_cents)
        amp_pct = round(((hi - lo) / pc) * 100.0, 2)
        eff_fcap_yi = (self._base_fcap_yi or self.meta.float_cap_yi)
        turn_rate = round(min(99.0, (self.total_turnover / (eff_fcap_yi * 1e8)) * 100.0), 2) if eff_fcap_yi > 0 else 0.0

        dev_thresh = 15.0 if self.meta.board in ("CHINEXT", "STAR") else (20.0 if self.meta.board == "BSE" else 7.0)
        reasons: list[str] = []
        if abs(chg_pct) >= dev_thresh:
            reasons.append(f"日涨跌幅偏离值达 {chg_pct:+.2f}%（达 ±{dev_thresh:.0f}% 龙虎榜上榜标准）")
        if amp_pct >= 15.0:
            reasons.append(f"日价格振幅达 {amp_pct:.2f}%（达 ≥15% 龙虎榜上榜标准）")
        if turn_rate >= 20.0:
            reasons.append(f"日换手率达 {turn_rate:.2f}%（达 ≥20% 龙虎榜上榜标准）")

        denom = max(1.0, self.total_turnover, sum(v[0] for v in self._seat_flows.values()))
        rows: list[tuple[str, str, str, float, float]] = []
        for sk, (b_amt, s_amt) in self._seat_flows.items():
            sname, stype = self._seat_meta.get(sk, (sk, "MM"))
            rows.append((sk, sname, stype, round(b_amt, 2), round(s_amt, 2)))

        buyers_sorted = sorted([r for r in rows if r[3] > 0], key=lambda x: x[3], reverse=True)
        sellers_sorted = sorted([r for r in rows if r[4] > 0], key=lambda x: x[4], reverse=True)

        top_buyers: list[SimLhbSeatItem] = []
        user_buy_rank: Optional[int] = None
        for idx, (sk, sname, stype, b_amt, s_amt) in enumerate(buyers_sorted[:5], start=1):
            if sk == "USER":
                user_buy_rank = idx
            alias, style_tag, prem_hint = self._seat_profile_info(sk, stype)
            top_buyers.append(
                SimLhbSeatItem(
                    rank=idx,
                    seat_name=sname,
                    seat_type=stype,  # type: ignore[arg-type]
                    seat_alias=alias,
                    seat_style_tag=style_tag,
                    next_day_premium_hint=prem_hint,
                    buy_rmb=b_amt,
                    sell_rmb=s_amt,
                    net_rmb=round(b_amt - s_amt, 2),
                    buy_pct_of_turnover=round((b_amt / denom) * 100.0, 2),
                    sell_pct_of_turnover=round((s_amt / denom) * 100.0, 2),
                    is_user=(sk == "USER"),
                )
            )

        top_sellers: list[SimLhbSeatItem] = []
        user_sell_rank: Optional[int] = None
        for idx, (sk, sname, stype, b_amt, s_amt) in enumerate(sellers_sorted[:5], start=1):
            if sk == "USER":
                user_sell_rank = idx
            alias, style_tag, prem_hint = self._seat_profile_info(sk, stype)
            top_sellers.append(
                SimLhbSeatItem(
                    rank=idx,
                    seat_name=sname,
                    seat_type=stype,  # type: ignore[arg-type]
                    seat_alias=alias,
                    seat_style_tag=style_tag,
                    next_day_premium_hint=prem_hint,
                    buy_rmb=b_amt,
                    sell_rmb=s_amt,
                    net_rmb=round(b_amt - s_amt, 2),
                    buy_pct_of_turnover=round((b_amt / denom) * 100.0, 2),
                    sell_pct_of_turnover=round((s_amt / denom) * 100.0, 2),
                    is_user=(sk == "USER"),
                )
            )

        u_rec = self._seat_flows.get("USER", [0.0, 0.0])
        u_buy, u_sell = round(u_rec[0], 2), round(u_rec[1], 2)
        u_net = round(u_buy - u_sell, 2)
        hm_net = round(sum(b - s for _, _, t, b, s in rows if t in ("HOTMONEY", "WHALE")), 2)
        inst_net = round(sum(b - s for _, _, t, b, s in rows if t in ("INST", "QUANT")), 2)
        ret_net = round(sum(b - s for _, _, t, b, s in rows if t == "RETAIL"), 2)

        rank_tags: list[str] = []
        if user_buy_rank is not None:
            rank_tags.append(f"买{user_buy_rank} (买¥{u_buy / 1e4:.1f}万)")
        if user_sell_rank is not None:
            rank_tags.append(f"卖{user_sell_rank} (卖¥{u_sell / 1e4:.1f}万)")
        u_note = f"我方自营席位上榜【{' / '.join(rank_tags)}】，净额 ¥{u_net / 1e4:+.1f}万；" if rank_tags else "我方暂未进入前五席位；"
        qual_note = "已触发交易所龙虎榜披露标准" if reasons else "暂未触及硬性上榜阈值（实时席位透视）"
        summary = f"🐉 {self.meta.name}({self.meta.symbol}) {qual_note}。{u_note}游资主力净额 ¥{hm_net / 1e4:+.1f}万，机构量化净额 ¥{inst_net / 1e4:+.1f}万，拉萨散户净额 ¥{ret_net / 1e4:+.1f}万。"

        return SimLhbResponse(
            symbol=self.meta.symbol,
            name=self.meta.name,
            trading_date=self.sim_clock.strftime("%Y-%m-%d"),
            last_price=lp,
            change_pct=chg_pct,
            amplitude_pct=amp_pct,
            turnover_rate_pct=turn_rate,
            total_turnover_rmb=round(self.total_turnover, 2),
            qualified_for_lhb=bool(reasons),
            qualify_reasons=reasons,
            top_buyers=top_buyers,
            top_sellers=top_sellers,
            user_buy_rank=user_buy_rank,
            user_sell_rank=user_sell_rank,
            user_buy_rmb=u_buy,
            user_sell_rmb=u_sell,
            user_net_rmb=u_net,
            hotmoney_net_rmb=hm_net,
            institutional_net_rmb=inst_net,
            retail_net_rmb=ret_net,
            recent_history=list(self._lhb_history),
            summary=summary,
        )

    def _record_trade_prints(
        self,
        taker_side: Side,
        match_res: MatchResult,
        involves_user: bool = False,
        event_tag: Optional[str] = None,
        taker_agent_type: str = "MM",
        taker_bot_label: str = "",
        allow_split: bool = True,
    ) -> None:
        if not match_res.fills:
            return
        self._l2_trade_events += len(match_res.fills)
        ts = time.time()
        by_price: dict[int, int] = {}
        user_qty_by_price: dict[int, int] = {}
        user_side_by_price: dict[int, str] = {}
        bot_tag_by_price: dict[int, str] = {}
        for idx, f in enumerate(match_res.fills):
            by_price[f.price_cents] = by_price.get(f.price_cents, 0) + f.quantity
            fill_amt = from_cents(f.price_cents) * f.quantity
            slot = self.tick_seq + idx + f.price_cents
            t_owner = "USER" if (involves_user or bool(taker_bot_label)) else "MKT"
            tk, tname, ttype = self._resolve_seat(t_owner, None, taker_agent_type, slot_hint=slot, bot_label=taker_bot_label)
            mk, mname, mtype = self._resolve_seat(f.maker_owner, f.maker_user_order_id, f.maker_agent_type, slot_hint=slot + 1)
            self._credit_seat_fill(tk, tname, ttype, is_buy=(taker_side == Side.BUY), amount_rmb=fill_amt)
            self._credit_seat_fill(mk, mname, mtype, is_buy=(taker_side == Side.SELL), amount_rmb=fill_amt)

            if involves_user:
                user_qty_by_price[f.price_cents] = user_qty_by_price.get(f.price_cents, 0) + f.quantity
                user_side_by_price[f.price_cents] = taker_side.value
            elif f.maker_owner == "USER":
                if (f.maker_user_order_id or "").startswith("BOT:"):
                    bot_tag_by_price[f.price_cents] = f"🤖AI{'买' if taker_side == Side.SELL else '卖'}成"
                else:
                    user_qty_by_price[f.price_cents] = user_qty_by_price.get(f.price_cents, 0) + f.quantity
                    user_side_by_price[f.price_cents] = "BUY" if taker_side == Side.SELL else "SELL"

        side_char = "B" if taker_side == Side.BUY else "S"
        side_sign = 1 if taker_side == Side.BUY else -1
        t_str = self.sim_time_str
        tot_sweep_amt = 0.0
        tot_sweep_lots = 0
        # Tight-tick stocks (tick_bps <= 3.0, i.e. price >= ¥33.33: Moutai/CATL/SMIC/BYD/CMB where 1 level is 0.07-3bp):
        # consolidate a single non-user multi-level market sweep into ONE authentic Level-1 tape print
        # at the terminal fill price while preserving 100% exact total volume, turnover, outer/inner & seat flows!
        px_ref_now = max(0.5, from_cents(self.last_price_cents))
        tick_bps_print = (0.01 / px_ref_now) * 10_000.0
        is_tight_tick_print = tick_bps_print <= 8.0
        consolidate_hi_px = (
            len(by_price) >= 2
            and not involves_user
            and not taker_bot_label
            and not user_qty_by_price
            and not bot_tag_by_price
            and is_tight_tick_print
        )
        if consolidate_hi_px:
            term_p = max(by_price.keys()) if taker_side == Side.BUY else min(by_price.keys())
            tot_q = sum(by_price.values())
            exact_amt = round(sum(from_cents(pc) * q for pc, q in by_price.items()), 2)
            # Update high/low across all touched fill prices honestly
            for pc in by_price.keys():
                self.high_price_cents = max(self.high_price_cents, pc)
                self.low_price_cents = min(self.low_price_cents, pc)
            print_items = [(term_p, tot_q, exact_amt)]
        else:
            print_items = [(pc, q, round(from_cents(pc) * q, 2)) for pc, q in by_price.items()]

        for p_cents, qty, amt in print_items:
            price = from_cents(p_cents)
            lots = max(1, qty // 100)
            tot_sweep_amt += amt
            tot_sweep_lots += lots
            self.last_price_cents = p_cents
            self.high_price_cents = max(self.high_price_cents, p_cents)
            self.low_price_cents = min(self.low_price_cents, p_cents)
            self.total_volume_shares += qty
            self.total_turnover = round(self.total_turnover + amt, 2)
            if taker_side == Side.BUY:
                self.outer_lots += lots
            else:
                self.inner_lots += lots

            self._bar_vol_lots += lots
            self._bar_turnover += amt

            u_qty = user_qty_by_price.get(p_cents, 0)
            u_side = user_side_by_price.get(p_cents)
            big_rmb_thr = max(200_000.0, price * 100.0 * 8.0)

            # Split large informed-repricing / uncalibrated institutional sweep blocks into lead + 2-3 sub-second clips
            # (never re-split regular order-flow prints already drawn from the exact empirical quantile sampler!).
            ref_med_l = self._tick_lots_median if self._tick_lots_median > 0 else max(1, min(30, self._base_level_lots() // 12))
            ref_p75_l = self._tick_lots_p75 if self._tick_lots_p75 > 0 else max(ref_med_l * 2, 12)
            split_thr = max(16, int(ref_p75_l * 1.25))
            can_split = (
                allow_split
                and not involves_user
                and not taker_bot_label
                and u_qty == 0
                and not event_tag
                and lots >= split_thr
                and ref_med_l < lots // 2
            )
            if can_split:
                n_small = self.rng.randint(2, 3)
                clip_lots_list: list[int] = []
                rem_l = lots
                for _k in range(n_small):
                    lo_c = max(1, int(round(ref_med_l * 0.72)))
                    hi_c = max(lo_c + 1, int(round(ref_med_l * 1.28)))
                    sm_l = max(1, min(max(1, rem_l // 3), int(round(self.rng.uniform(lo_c, hi_c)))))
                    if rem_l - sm_l < 1:
                        break
                    clip_lots_list.append(sm_l)
                    rem_l -= sm_l
                if rem_l > 0:
                    clip_lots_list.insert(0, rem_l)
                for idx_c, c_lots in enumerate(clip_lots_list):
                    c_qty = c_lots * 100
                    c_amt = round(price * c_qty, 2)
                    self.tick_seq += 1
                    self.ticks.appendleft(
                        TickTrade(
                            seq=self.tick_seq,
                            symbol=self.meta.symbol,
                            time_str=t_str,
                            timestamp=ts,
                            price=price,
                            quantity=c_qty,
                            lots=c_lots,
                            side=side_char,
                            is_big=(c_amt >= big_rmb_thr),
                            involves_user=False,
                            user_side=None,
                            user_lots=0,
                            event_tag=None,
                        )
                    )
            else:
                self.tick_seq += 1
                self.ticks.appendleft(
                    TickTrade(
                        seq=self.tick_seq,
                        symbol=self.meta.symbol,
                        time_str=t_str,
                        timestamp=ts,
                        price=price,
                        quantity=qty,
                        lots=lots,
                        side=side_char,
                        is_big=(amt >= big_rmb_thr or bool(event_tag)),
                        involves_user=(u_qty > 0),
                        user_side=u_side,  # type: ignore[arg-type]
                        user_lots=max(1, u_qty // 100) if u_qty > 0 else 0,
                        event_tag=event_tag or bot_tag_by_price.get(p_cents),
                    )
                )
        # Record EXACTLY ONE aggressive taker sign per sweep event (never double-count multi-level fills!),
        # adding at most 1 child-split sign ONLY when a large institutional block genuinely splits into sub-second clips
        # on stocks with strong empirical Lillo-Mike-Farmer order-splitting persistence (_live_sign_acf1 >= 0.14).
        if tot_sweep_lots > 0:
            self._sim_trade_signs.append(side_sign)
            if (allow_split or self.volume_profile is not None) and not involves_user and len(print_items) == 1 and self._live_sign_acf1 >= 0.14:
                _p0, _q0, _a0 = print_items[0]
                _l0 = max(1, _q0 // 100)
                _ref_m = self._tick_lots_median if self._tick_lots_median > 0 else max(1, min(30, self._base_level_lots() // 12))
                _ref_p75 = self._tick_lots_p75 if self._tick_lots_p75 > 0 else max(_ref_m * 2, 12)
                if _l0 >= max(16, int(_ref_p75 * 1.25)) and _ref_m < _l0 // 2:
                    if self._live_sign_acf1 >= 0.22 or (self.tick_seq % 2 == 0):
                        self._sim_trade_signs.append(side_sign)
        # Record rolling Orderflow-vs-Price CVD window (signed notional by institutional vs retail bucket)
        signed_rmb = tot_sweep_amt if taker_side == Side.BUY else -tot_sweep_amt
        is_inst_taker = taker_agent_type in ("INST", "WHALE", "HOTMONEY", "INST_ICE")
        self._cvd_window.append((from_cents(self.last_price_cents), signed_rmb, "INST" if is_inst_taker else "RETAIL"))
        # Emit Shortline Radar Big-Order Sweep event when notional crosses cap-tiered threshold!
        self._record_capflow_sweep(taker_side, tot_sweep_amt, from_cents(self.last_price_cents))
        big_thr = 150_000.0 if self._cap_tier() in ("MICRO", "SMALL") else 600_000.0
        if tot_sweep_amt >= big_thr:
            if taker_side == Side.BUY:
                self._emit_radar_event(
                    "BIG_BUY_SWEEP", "大笔买入", "BULL",
                    f"主动大笔扫货 {tot_sweep_lots}手（¥{tot_sweep_amt / 1e4:.1f}万）{f' · {event_tag}' if event_tag else ''}",
                    amount_rmb=tot_sweep_amt,
                    cooldown_sec=3.0,
                )
            else:
                self._emit_radar_event(
                    "BIG_SELL_DUMP", "大笔卖出", "BEAR",
                    f"主动大笔砸盘 {tot_sweep_lots}手（¥{tot_sweep_amt / 1e4:.1f}万）{f' · {event_tag}' if event_tag else ''}",
                    amount_rmb=tot_sweep_amt,
                    cooldown_sec=3.0,
                )
        self._update_current_bars()

    def _update_current_bars(self) -> None:
        lp = from_cents(self.last_price_cents)
        avg_p = round_price(self.total_turnover / self.total_volume_shares) if self.total_volume_shares > 0 else lp

        if self.intraday:
            cur_pt = self.intraday[-1]
            cur_pt.price = lp
            cur_pt.avg_price = avg_p
            cur_pt.volume_lots = max(cur_pt.volume_lots, self._bar_vol_lots)
            cur_pt.turnover = round(max(cur_pt.turnover, self._bar_turnover), 2)

        if self.klines_1m:
            b = self.klines_1m[-1]
            b.high = max(b.high, lp)
            b.low = min(b.low, lp)
            b.close = lp
            b.volume_lots = max(b.volume_lots, self._bar_vol_lots)
            b.turnover = round(max(b.turnover, self._bar_turnover), 2)

        if self._sim_session_bars_1m:
            sb = self._sim_session_bars_1m[-1]
            sb.high = max(sb.high, lp)
            sb.low = min(sb.low, lp)
            sb.close = lp
            sb.volume_lots = max(sb.volume_lots, self._bar_vol_lots)
            sb.turnover = round(max(sb.turnover, self._bar_turnover), 2)

        if self.klines_5m:
            b5 = self.klines_5m[-1]
            b5.high = max(b5.high, lp)
            b5.low = min(b5.low, lp)
            b5.close = lp

        if self.klines_15m:
            b15 = self.klines_15m[-1]
            b15.high = max(b15.high, lp)
            b15.low = min(b15.low, lp)
            b15.close = lp

        if self.klines_1d:
            bd = self.klines_1d[-1]
            bd.high = max(bd.high, from_cents(self.high_price_cents))
            bd.low = min(bd.low, from_cents(self.low_price_cents))
            bd.close = lp
            bd.volume_lots = self.total_volume_shares // 100
            bd.turnover = self.total_turnover

        if self._sim_daily_bars:
            sd = self._sim_daily_bars[-1]
            sd.open = from_cents(self.open_price_cents)
            sd.high = max(sd.open, from_cents(self.high_price_cents), lp)
            sd.low = min(sd.open, from_cents(self.low_price_cents), lp)
            sd.close = lp
            sd.volume_lots = self.total_volume_shares // 100
            sd.turnover = self.total_turnover

    def _roll_minute_bar(self) -> None:
        lp = from_cents(self.last_price_cents)
        cur_d = self.sim_clock.strftime("%Y-%m-%d")
        # Record SIM's own realized 1-minute return ONLY within the same trading day (never turn overnight/multi-day
        # fast-forward jumps from `+5日/+20日` into fake ±800bp single-minute returns!).
        same_day = (not self._last_roll_date) or (self._last_roll_date == cur_d)
        is_clean_org = (self.scenario == ScenarioType.NORMAL) and (not self._drill_dirty_min)
        if self._last_roll_close > 0 and lp > 0 and same_day and is_clean_org:
            self._sim_min_returns.append(math.log(lp / self._last_roll_close))
            self._sim_min_uvols.append(self._stock_intraday_vol_mult(self.sim_clock.hour, self.sim_clock.minute))
            prev_vol = self._sim_session_bars_1m[-1].volume_lots if self._sim_session_bars_1m else self._bar_vol_lots
            self._sim_min_volumes.append(float(prev_vol))
            self._vol_feedback_update()
        else:
            prev_vol = self._sim_session_bars_1m[-1].volume_lots if self._sim_session_bars_1m else self._bar_vol_lots
        if lp > 0 and is_clean_org:
            t_hm = self.sim_clock.strftime("%H:%M")
            self._sim_min_series.append((t_hm, lp))
            # Attribute the completed minute's volume & close price to the bar minute that just finished
            bar_t_hm = (self.sim_clock - timedelta(minutes=1)).strftime("%H:%M") if same_day and self._last_roll_close > 0 else t_hm
            self._sim_regime_bars.append((bar_t_hm, lp, float(prev_vol)))
        self._drill_dirty_min = (self.scenario != ScenarioType.NORMAL)
        self._last_roll_close = lp
        self._last_roll_date = cur_d
        avg_p = round_price(self.total_turnover / self.total_volume_shares) if self.total_volume_shares > 0 else lp
        t_str = self.sim_clock.strftime("%H:%M")
        self._bar_vol_lots = 0
        self._bar_turnover = 0.0
        # Draw next minute's power-law volume burst intensity (mean-preserving log-normal + rare whale wave + micro-cap quiet pause)
        self._advance_minute_volume_burst()

        if self.intraday and self.intraday[-1].time_str >= "14:50" and t_str < "10:00":
            # Fresh next-day morning session after prior-day closing curve: start a clean new-day intraday curve
            # instead of splicing today's 09:31 onto the tail of yesterday's 15:00!
            op_px = from_cents(self.open_price_cents) if self.open_price_cents > 0 else lp
            v0 = max(0, int(prev_vol))
            self.intraday = [
                IntradayPoint(
                    time_str="09:30",
                    price=op_px,
                    avg_price=op_px,
                    volume_lots=v0,
                    turnover=round(op_px * v0 * 100.0, 2),
                )
            ]
        self.intraday.append(IntradayPoint(time_str=t_str, price=lp, avg_price=avg_p, volume_lots=0, turnover=0.0))
        if len(self.intraday) > 242:
            self.intraday = self.intraday[-242:]

        full_t = self.sim_clock.strftime("%Y-%m-%d %H:%M")
        new_1m = KlineBar(time=full_t, open=lp, high=lp, low=lp, close=lp, volume_lots=0, turnover=0.0)
        self.klines_1m.append(new_1m)
        if len(self.klines_1m) > 240:
            self.klines_1m = self.klines_1m[-240:]
        self._sim_session_bars_1m.append(new_1m.model_copy())
        if len(self._sim_session_bars_1m) > 240:
            self._sim_session_bars_1m = self._sim_session_bars_1m[-240:]

        if self.sim_clock.minute % 5 == 0 or not self.klines_5m:
            self.klines_5m.append(KlineBar(time=full_t, open=lp, high=lp, low=lp, close=lp, volume_lots=0, turnover=0.0))
            if len(self.klines_5m) > 120:
                self.klines_5m = self.klines_5m[-120:]
        if self.sim_clock.minute % 15 == 0 or not self.klines_15m:
            self.klines_15m.append(KlineBar(time=full_t, open=lp, high=lp, low=lp, close=lp, volume_lots=0, turnover=0.0))
            if len(self.klines_15m) > 120:
                self.klines_15m = self.klines_15m[-120:]
        self._snapshot_capflow_point(t_str, lp)

    def _record_capflow_sweep(self, taker_side: Side, total_rmb: float, ref_price: float) -> None:
        """Classify each executed sweep into authentic A-share Super-Large / Large / Medium / Small capital flow buckets."""
        if total_rmb <= 0:
            return
        # Price-aware thresholds so ultra-high-price stocks (e.g. 贵州茅台 1手=¥15万) don't mislabel 1-lot retail as 大单!
        small_thr = max(50_000.0, ref_price * 100.0 * 2.1)
        large_thr = max(200_000.0, ref_price * 100.0 * 8.0)
        super_thr = max(1_000_000.0, ref_price * 100.0 * 30.0)
        if total_rmb >= super_thr:
            bucket = "super_large"
        elif total_rmb >= large_thr:
            bucket = "large"
        elif total_rmb >= small_thr:
            bucket = "medium"
        else:
            bucket = "small"
        idx = 0 if taker_side == Side.BUY else 1
        self._capflow[bucket][idx] += total_rmb

    def _snapshot_capflow_point(self, time_str: str, price: float) -> None:
        sl_net = round(self._capflow["super_large"][0] - self._capflow["super_large"][1], 2)
        lg_net = round(self._capflow["large"][0] - self._capflow["large"][1], 2)
        sm_net = round(self._capflow["small"][0] - self._capflow["small"][1], 2)
        self._capflow_curve.append(
            SimCapitalFlowPoint(
                time_str=time_str,
                price=price,
                main_net_rmb=round(sl_net + lg_net, 2),
                retail_net_rmb=sm_net,
                super_large_net_rmb=sl_net,
                large_net_rmb=lg_net,
            )
        )

    def get_sim_capital_flow(self) -> SimCapitalFlowResponse:
        """Return live real-time SIM 4-tier intraday Main-Force vs Retail Capital Flow decomposition & curve."""
        lp = from_cents(self.last_price_cents)
        pc = max(0.01, self.meta.prev_close)
        chg_pct = round(((lp - pc) / pc) * 100.0, 2)
        sl_b, sl_s = round(self._capflow["super_large"][0], 2), round(self._capflow["super_large"][1], 2)
        lg_b, lg_s = round(self._capflow["large"][0], 2), round(self._capflow["large"][1], 2)
        md_b, md_s = round(self._capflow["medium"][0], 2), round(self._capflow["medium"][1], 2)
        sm_b, sm_s = round(self._capflow["small"][0], 2), round(self._capflow["small"][1], 2)

        sl_net = round(sl_b - sl_s, 2)
        lg_net = round(lg_b - lg_s, 2)
        md_net = round(md_b - md_s, 2)
        sm_net = round(sm_b - sm_s, 2)
        main_net = round(sl_net + lg_net, 2)

        tracked_tot = sl_b + sl_s + lg_b + lg_s + md_b + md_s + sm_b + sm_s
        denom = max(1.0, tracked_tot, self.total_turnover)
        main_pct = round((main_net / denom) * 100.0, 2)
        ret_pct = round((sm_net / denom) * 100.0, 2)

        if main_net > 50_000 and sm_net > 20_000:
            pattern = "主力拉升+散户追涨"
        elif main_net < -50_000 and sm_net > 20_000:
            pattern = "主力借散户接盘高位派发"
        elif main_net > 50_000 and sm_net < -20_000:
            pattern = "主力逆势低吸+散户恐慌割肉"
        elif main_net < -50_000 and sm_net < -20_000:
            pattern = "多空合力砸盘出逃"
        else:
            pattern = "盘面均衡博弈"

        curve = list(self._capflow_curve)
        cur_pt = SimCapitalFlowPoint(
            time_str=self.sim_clock.strftime("%H:%M"),
            price=lp,
            main_net_rmb=main_net,
            retail_net_rmb=sm_net,
            super_large_net_rmb=sl_net,
            large_net_rmb=lg_net,
        )
        if not curve or curve[-1].time_str != cur_pt.time_str:
            curve.append(cur_pt)
        else:
            curve[-1] = cur_pt

        summary = (
            f"💰 {self.meta.name} 仿真日内实时资金流【{pattern}】：主力净额 ¥{main_net / 1e4:+.1f}万（超大单 {sl_net / 1e4:+.1f}万 / 大单 {lg_net / 1e4:+.1f}万），"
            f"中单 ¥{md_net / 1e4:+.1f}万，小单散户 ¥{sm_net / 1e4:+.1f}万。"
        )
        return SimCapitalFlowResponse(
            symbol=self.meta.symbol,
            name=self.meta.name,
            timestamp=time.time(),
            last_price=lp,
            change_pct=chg_pct,
            total_turnover_rmb=round(max(self.total_turnover, tracked_tot), 2),
            super_large_buy_rmb=sl_b,
            super_large_sell_rmb=sl_s,
            super_large_net_rmb=sl_net,
            large_buy_rmb=lg_b,
            large_sell_rmb=lg_s,
            large_net_rmb=lg_net,
            medium_buy_rmb=md_b,
            medium_sell_rmb=md_s,
            medium_net_rmb=md_net,
            small_buy_rmb=sm_b,
            small_sell_rmb=sm_s,
            small_net_rmb=sm_net,
            main_net_rmb=main_net,
            main_net_pct=main_pct,
            retail_net_rmb=sm_net,
            retail_net_pct=ret_pct,
            flow_pattern=pattern,
            curve=curve,
            summary=summary,
        )

    def get_sim_session_klines(self, period: str = "1m") -> list[KlineBar]:
        """Return clean SIM-only candles aggregated accurately to 1m/5m/15m/30m/60m/120m across multi-day runs (never touching closed historical bars!)."""
        cur_day = self.sim_clock.strftime("%Y-%m-%d")
        today_1m = [b.model_copy() for b in self._sim_session_bars_1m]
        if not today_1m:
            lp = from_cents(self.last_price_cents)
            today_1m = [KlineBar(time=self.sim_clock.strftime("%Y-%m-%d %H:%M"), open=lp, high=lp, low=lp, close=lp, volume_lots=self._bar_vol_lots, turnover=round(self._bar_turnover, 2))]
        if period == "1m":
            return today_1m
        bucket_map = {"5m": 5, "15m": 15, "30m": 30, "60m": 60, "120m": 120}
        step_m = bucket_map.get(period, 1)
        if step_m <= 1:
            return today_1m

        # Prepend prior simulated days' exact 5m archive before today's live 1m bars for seamless multi-day 5m/15m/30m/60m/120m!
        src: list[KlineBar] = [b.model_copy() for b in self._sim_multi_day_5m if b.time[:10] < cur_day]
        src.extend(today_1m)

        grouped: dict[str, list[KlineBar]] = {}
        order: list[str] = []
        for b in src:
            # Exact Chinese A-share intraday bucket alignment:
            # 09:31..09:35 -> 09:35 (5m), 09:31..10:30 -> 10:30 (60m), 10:31..11:30 -> 11:30 (60m),
            # 13:01..14:00 -> 14:00 (60m), 14:01..15:00 -> 15:00 (60m), AM/PM -> 11:30/15:00 (120m)!
            try:
                day_part = b.time[:10]
                hh = int(b.time[11:13])
                mm = int(b.time[14:16])
                if step_m == 120:
                    k = f"{day_part}-{'AM' if hh < 12 else 'PM'}"
                else:
                    if hh < 12:
                        sess_m = max(0, (hh - 9) * 60 + (mm - 30))
                        b_idx = 0 if sess_m == 0 else ((sess_m - 1) // step_m)
                        end_m = 9 * 60 + 30 + (b_idx + 1) * step_m
                    else:
                        sess_m = max(0, (hh - 13) * 60 + mm)
                        b_idx = 0 if sess_m == 0 else ((sess_m - 1) // step_m)
                        end_m = 13 * 60 + (b_idx + 1) * step_m
                    k = f"{day_part} {end_m // 60:02d}:{end_m % 60:02d}"
            except Exception:
                k = b.time
            if k not in grouped:
                grouped[k] = []
                order.append(k)
            grouped[k].append(b)
        out: list[KlineBar] = []
        for k in order:
            chunk = grouped[k]
            out.append(
                KlineBar(
                    time=chunk[-1].time,
                    open=chunk[0].open,
                    high=max(x.high for x in chunk),
                    low=min(x.low for x in chunk),
                    close=chunk[-1].close,
                    volume_lots=sum(x.volume_lots for x in chunk),
                    turnover=round(sum(x.turnover for x in chunk), 2),
                )
            )
        return out

    # ==================== INVENTORY-CONSERVING REPLENISHMENT ====================

    def _update_price_elastic_float(self, dt_sec: float) -> None:
        """
        Authentic Price-Elastic Supply/Demand Recovery:
        - NEVER refills asks while `ask_vacuum_sec > 0`!
        - Unlocking new sell supply happens ONLY when:
          (a) Price moves significantly higher (+0.9% above anchor), luring higher-cost profit-takers, OR
          (b) Very slow organic trickle AFTER vacuum completely ends.
        - Symmetrically for bid demand on dips!
        """
        cur_p = self.last_price_cents
        bb = self.book.best_bid_cents()
        ba = self.book.best_ask_cents()

        tier = self._cap_tier()
        unlock_band = 1.024 if tier == "MICRO" else (1.016 if tier == "SMALL" else 1.009)
        unlock_frac = {"MICRO": 0.14, "SMALL": 0.24, "MID": 0.40, "MEGA": 0.65}[tier]
        tier_trickle_mult = {"MICRO": 0.25, "SMALL": 0.55, "MID": 1.0, "MEGA": 2.4}[tier]
        # Organic supply/demand recovery must keep pace with the stock's REAL intraday volume curve & sim-clock speed
        # (`clock_adv = 2*dt_sec` x `u_mult` at 09:30 open) when NOT in vacuum, otherwise active MID/MEGA stocks
        # hollow out to 4 lots within 60s of 09:30 open and suffer 80-cent spread blowouts!
        px = max(0.01, from_cents(cur_p))
        sim_sec = max(1.0, float(round(dt_sec * 2.0)))
        u_cur = self._stock_intraday_mult(self.sim_clock.hour, self.sim_clock.minute)
        adv_sh_per_sec = max(0.0, self._effective_daily_turnover_rmb()) / px / 14_400.0
        # Also floor against actual live-calibrated tape throughput (tpm * median_lots) for MID/MEGA active names
        tape_sh_per_sec = (
            (max(1.0, self._calibrated_trades_per_min) * max(1, self._tick_lots_median) * 100.0 / 60.0)
            if (self._tick_lots_median > 0 and tier in ("MID", "MEGA"))
            else 0.0
        )
        base_flow_sh_per_sec = max(adv_sh_per_sec, tape_sh_per_sec * 0.85)
        flow_floor_mult = {"MICRO": 0.45, "SMALL": 0.72, "MID": 1.15, "MEGA": 1.35}[tier]
        flow_floor_sh = base_flow_sh_per_sec * flow_floor_mult * u_cur * sim_sec

        # Ask supply elasticity (higher price unlocks trapped/profit-taking holders — amplified at dense historical chip peaks!)
        ov_p, sup_p = self._refresh_chip_pressure_at(from_cents(cur_p))
        if self.ask_vacuum_sec <= 0.0:
            ref_up = max(cur_p, bb or cur_p)
            chip_unlock_mult = 1.0 + ov_p * 0.85  # Dense trapped zone unleashes up to 1.85x解套抛压!
            if ref_up >= self.ask_supply_anchor_cents * unlock_band and ref_up < self.book.limit_up_cents:
                unlock = int(self.ask_supply_max_shares * unlock_frac * chip_unlock_mult) // 100 * 100
                self.ask_float_budget_shares = min(self.ask_supply_max_shares, self.ask_float_budget_shares + unlock)
                self.ask_supply_anchor_cents = ref_up
                self.ask_vacuum_floor_cents = self.book.limit_down_cents
            elif self.ask_float_budget_shares < self.ask_supply_max_shares:
                # Slow organic trickle only when NOT in vacuum and NOT sealed at limit-up
                if not (len(self.book.asks) == 0 and cur_p >= self.book.limit_up_cents):
                    base_tr = 0.014 if self.liquidity_profile in (LiquidityProfile.DEEP, LiquidityProfile.NORMAL) else 0.004
                    raw = max(self.ask_supply_max_shares * base_tr * tier_trickle_mult * chip_unlock_mult * dt_sec, flow_floor_sh)
                    # Fractional accumulator (plain //100 rounding silently zeroed the trickle on small budgets)
                    self._ask_trickle_acc += raw
                    trickle = int(self._ask_trickle_acc // 100) * 100
                    if trickle > 0:
                        self._ask_trickle_acc -= trickle
                        self.ask_float_budget_shares = min(self.ask_supply_max_shares, self.ask_float_budget_shares + trickle)

        # Bid demand elasticity (lower price attracts bargain hunters — stronger at dense historical chip support!)
        if self.bid_vacuum_sec <= 0.0:
            ref_dn = min(cur_p, ba or cur_p)
            dn_band = 2.0 - unlock_band
            sup_unlock_mult = 1.0 + sup_p * 0.65
            if ref_dn <= self.bid_supply_anchor_cents * dn_band and ref_dn > self.book.limit_down_cents:
                unlock = int(self.bid_supply_max_shares * unlock_frac * sup_unlock_mult) // 100 * 100
                self.bid_float_budget_shares = min(self.bid_supply_max_shares, self.bid_float_budget_shares + unlock)
                self.bid_supply_anchor_cents = ref_dn
                self.bid_vacuum_ceiling_cents = self.book.limit_up_cents
            elif self.bid_float_budget_shares < self.bid_supply_max_shares:
                if not (len(self.book.bids) == 0 and cur_p <= self.book.limit_down_cents):
                    base_tr = 0.014 if self.liquidity_profile in (LiquidityProfile.DEEP, LiquidityProfile.NORMAL) else 0.004
                    raw = max(self.bid_supply_max_shares * base_tr * tier_trickle_mult * sup_unlock_mult * dt_sec, flow_floor_sh)
                    self._bid_trickle_acc += raw
                    trickle = int(self._bid_trickle_acc // 100) * 100
                    if trickle > 0:
                        self._bid_trickle_acc -= trickle
                        self.bid_float_budget_shares = min(self.bid_supply_max_shares, self.bid_float_budget_shares + trickle)

    def _replenish_mm_quotes(self, force_full: bool = False) -> None:
        """
        Strictly finite-budget Market Maker quoting:
        - Respects natural Limit-Up / Limit-Down sealing (no scripted button required!).
        - Strictly honours `ask_vacuum_sec` and `ask_float_budget_shares` (and bid mirror)
          so an emptied side genuinely STAYS EMPTY!
        """
        params = PROFILE_PARAMS[self.liquidity_profile]
        center = max(self.book.limit_down_cents, min(self.book.limit_up_cents, int(round(self.fair_value))))
        base_lots = self._base_level_lots()
        refill_prob = 1.0 if force_full else params["refill_rate"]

        bb = self.book.best_bid_cents()
        ba = self.book.best_ask_cents()

        tier = self._cap_tier()
        step_inc = 1 if from_cents(center) < 500 else 2
        # Anchor MM quoting near active spread when not in vacuum (prevents high-price fair_value detachment!)
        quote_center = center
        max_drift = max(3, step_inc * 3)
        if bb is not None and ba is not None and self.ask_vacuum_sec <= 0.0 and self.bid_vacuum_sec <= 0.0:
            mid_c = int(round((bb + ba) / 2.0))
            # Liquidity providers re-quote around new information: let the quote centre follow fair value smoothly
            # (capped at 14 ticks per refresh so high-priced ¥200-¥1500 stocks never teleport the entire book past last_price!)
            max_drift = max(3, step_inc * 3, min(step_inc * 14, int(mid_c * max(0.0003, self._sigma_1m_frac() * 0.45))))
            quote_center = max(mid_c - max_drift, min(mid_c + max_drift, center))
            if self._mm_recenter_to_fv:
                quote_center = center
                self._mm_recenter_to_fv = False
            if tier == "MEGA" and abs(self.fair_value - mid_c) / max(1.0, float(mid_c)) > 0.012:
                # Only guard against extreme fair-value detachment (>1.2%), never strangle normal 1m diffusion!
                self.fair_value = 0.98 * self.fair_value + 0.02 * float(mid_c)

        # Trim stale distant MM orders WITHOUT ever wiping the active ladder (L1..L5 normal, L1..L10 on MEGA-caps)
        # Scale max_dist with wide-spread high-priced level spacing (e.g. ¥1500 贵州茅台 / ¥1000 寒武纪 lvl_step up to 14¢)
        _px_pr = max(0.5, from_cents(quote_center))
        _max_sp_pr = max(28, int(round(_px_pr * 0.0014 * 100.0)))
        _sp_est_c = (
            min(_max_sp_pr, int(round((_px_pr * min(22.0, self._live_spread_bps_ema) / 10_000.0) * 100.0)))
            if (self._live_spread_bps_ema > 0.0 and _px_pr >= 80.0)
            else 0
        )
        _eff_lstep = max(step_inc, min(14, max(step_inc, _sp_est_c // 4))) if _sp_est_c >= 4 else step_inc
        max_dist = max(
            18,
            _eff_lstep * 14,
            _sp_est_c + _eff_lstep * 11,
            step_inc * 18,
            max_drift * 2 + _eff_lstep * 10 if (bb is not None and ba is not None) else _eff_lstep * 14,
        )
        for side, book in ((Side.BUY, self.book.bids), (Side.SELL, self.book.asks)):
            sorted_ps = self.book.sorted_bid_prices() if side == Side.BUY else self.book.sorted_ask_prices()
            protected = set(sorted_ps[:5])
            for p in sorted_ps[5:]:
                if abs(p - quote_center) > max_dist and p not in protected:
                    lvl = book.get(p)
                    if lvl:
                        self.book.trim_mkt_liquidity(side, p, lvl.total_qty, prefer_front=False)

        bb = self.book.best_bid_cents()
        ba = self.book.best_ask_cents()

        # Natural OR scripted Limit-Up / Limit-Down sealing!
        # STRICT EXCHANGE INVARIANT: A stock is ONLY sealed at limit-up/limit-down once actual trades have
        # reached the limit price (`last_price_cents >= limit_up` / `<= limit_down`), NEVER merely because an
        # untraded resting order was dropped at limit price while `last_price` is still far away (e.g. -6.92%)!
        natural_sealed_up = (
            len(self.book.asks) == 0
            and self.last_price_cents >= self.book.limit_up_cents
            and (bb == self.book.limit_up_cents or self.scenario == ScenarioType.RALLY_LIMIT_UP)
        )
        natural_sealed_down = (
            len(self.book.bids) == 0
            and self.last_price_cents <= self.book.limit_down_cents
            and (ba == self.book.limit_down_cents or self.scenario == ScenarioType.CRASH_LIMIT_DOWN)
        )

        if natural_sealed_up or (self.scenario == ScenarioType.RALLY_LIMIT_UP and center >= self.book.limit_up_cents - 1):
            lu_c = self.book.limit_up_cents
            stale_cut_c = int(round(lu_c * 0.98))
            # Clear stale pre-rally pure-MM bids >2% below limit-up (NEVER touch USER orders!) so bid ladder has no chasm gap!
            for bp_old in list(self.book.bids.keys()):
                if bp_old < stale_cut_c:
                    lv_old = self.book.bids.get(bp_old)
                    if lv_old and all(e.owner != "USER" for e in lv_old.queue):
                        self.book.trim_mkt_liquidity(Side.BUY, bp_old, lv_old.total_qty, prefer_front=False)
            # Populate tight contiguous chasing bids on 买二..买五 right below limit-up
            for j in range(1, 5):
                bp_c = lu_c - j * step_inc
                if bp_c < self.book.limit_down_cents:
                    break
                ex_b = self.book.bids.get(bp_c)
                tgt_b = max(1, int(base_lots * (0.95 - 0.12 * j))) * 100
                if not ex_b or ex_b.visible_total_qty < tgt_b // 2:
                    add_b = max(100, (tgt_b - (ex_b.visible_total_qty if ex_b else 0)) // 100 * 100)
                    self.book.add_passive_mkt_order(Side.BUY, bp_c, add_b, "MM")
            if self.rng.random() < 0.65:
                seal_lo, seal_hi = (3.8, 9.5) if tier in ("MEGA", "MID") else (2.0, 5.8)
                seal_lots = max(25, int(base_lots * self.rng.uniform(seal_lo, seal_hi)))
                self.book.add_passive_mkt_order(Side.BUY, lu_c, seal_lots * 100, "HOTMONEY")
            return
        if natural_sealed_down or (self.scenario == ScenarioType.CRASH_LIMIT_DOWN and center <= self.book.limit_down_cents + 1):
            ld_c = self.book.limit_down_cents
            stale_cut_c = int(round(ld_c * 1.02))
            for ap_old in list(self.book.asks.keys()):
                if ap_old > stale_cut_c:
                    lv_old = self.book.asks.get(ap_old)
                    if lv_old and all(e.owner != "USER" for e in lv_old.queue):
                        self.book.trim_mkt_liquidity(Side.SELL, ap_old, lv_old.total_qty, prefer_front=False)
            for j in range(1, 5):
                ap_c = ld_c + j * step_inc
                if ap_c > self.book.limit_up_cents:
                    break
                ex_a = self.book.asks.get(ap_c)
                tgt_a = max(1, int(base_lots * (0.95 - 0.12 * j))) * 100
                if not ex_a or ex_a.visible_total_qty < tgt_a // 2:
                    add_a = max(100, (tgt_a - (ex_a.visible_total_qty if ex_a else 0)) // 100 * 100)
                    self.book.add_passive_mkt_order(Side.SELL, ap_c, add_a, "MM")
            if self.rng.random() < 0.65:
                seal_lo, seal_hi = (3.8, 9.5) if tier in ("MEGA", "MID") else (2.0, 5.8)
                seal_lots = max(25, int(base_lots * self.rng.uniform(seal_lo, seal_hi)))
                self.book.add_passive_mkt_order(Side.SELL, ld_c, seal_lots * 100, "HOTMONEY")
            return

        if tier == "MEGA" and not force_full:
            refill_prob = min(0.92, refill_prob * 1.45)

        _reg_name, depth_mult, spread_mult, _cancel_mult = intraday_book_regime(self.sim_clock.hour, self.sim_clock.minute)
        anchored_l5 = self._live_l5_avg_rmb_ema > 0
        # Keep MEGA-cap & live-anchored L5 depth centered near real exchange equilibrium even during morning discovery
        eff_depth_mult = max(0.92, depth_mult) if tier == "MEGA" else (max(0.86, depth_mult) if anchored_l5 else depth_mult)
        spread = max(1, int(round(params["spread_ticks"] * spread_mult)))
        px_ref_sp = max(0.5, from_cents(quote_center))
        live_sp_ticks = 0
        wide_spread_target = 0
        # Anchor MM quoted spread gently to real live exchange spread (e.g. high-priced STAR/ChiNext/Main stocks AND volatile mid-price leaders)
        # Use an economic bps cap (up to 14bp, e.g. ¥2.10 on ¥1500 Moutai) rather than a 28¢ cent cap that crushes ¥1500 spreads to 1.8bp!
        max_sp_c = max(28, int(round(px_ref_sp * 0.0014 * 100.0)))
        if self._live_spread_bps_ema > 0.0 and self.scenario == ScenarioType.NORMAL:
            live_sp_ticks = int(round((px_ref_sp * min(26.0, self._live_spread_bps_ema) / 10_000.0) * 100.0))
            if live_sp_ticks >= 2:
                spread = max(spread, min(max_sp_c, int(round(live_sp_ticks * 0.90))))
            if (live_sp_ticks >= 3 and px_ref_sp >= 80.0) or (live_sp_ticks >= 2 and px_ref_sp >= 15.0 and self._live_spread_bps_ema >= 8.0):
                wide_spread_target = spread
                # Gently clear stale inside-spread pure-MKT dust if ratcheted below 65% of the real exchange spread
                _clean_iters = 4 if wide_spread_target >= 8 else 1
                _min_keep_lvls = 4 if wide_spread_target >= 8 else 6
                for _ in range(_clean_iters):
                    if bb is None or ba is None or (ba - bb) >= max(2, int(round(wide_spread_target * 0.65))):
                        break
                    mid_r = (bb + ba) / 2.0
                    cand_s, cand_p, cand_b = (
                        (Side.SELL, ba, self.book.asks)
                        if (ba - mid_r) <= (mid_r - bb)
                        else (Side.BUY, bb, self.book.bids)
                    )
                    if len(cand_b) < _min_keep_lvls:
                        break
                    c_lv = cand_b.get(cand_p)
                    if not c_lv or any(e.owner == "USER" for e in c_lv.queue):
                        break
                    self.book.trim_mkt_liquidity(cand_s, cand_p, c_lv.total_qty, prefer_front=False)
                    bb = self.book.best_bid_cents()
                    ba = self.book.best_ask_cents()

        lvl_step = max(step_inc, min(14, max(step_inc, wide_spread_target // 4))) if wide_spread_target >= 4 else step_inc
        start_ask = max(quote_center + (1 if spread == 1 else spread // 2), (bb + 1) if bb is not None else quote_center + 1)
        start_bid = min(quote_center - (0 if spread == 1 else spread // 2), (ba - 1) if ba is not None else quote_center)
        # Prevent inside-spread MM ratchet on wide-spread high-priced stocks (e.g. 中芯国际/国盾量子/寒武纪)
        if wide_spread_target >= 3 and bb is not None and ba is not None and (ba - bb) <= int(wide_spread_target * 1.4):
            start_ask = max(start_ask, bb + wide_spread_target)
            start_bid = min(start_bid, ba - wide_spread_target)
        # When fair_value/quote_center hugs the daily limit while the touch is strictly inside the limit
        # (e.g. broken limit-up board with bb == limit_up - 1, or bounced limit-down with ba == limit_down + 1),
        # clamp start_ask/start_bid onto the legal limit price instead of overflowing out of bounds and leaving the side empty!
        if start_ask > self.book.limit_up_cents and (bb is None or bb < self.book.limit_up_cents):
            start_ask = self.book.limit_up_cents
        if start_bid < self.book.limit_down_cents and (ba is None or ba > self.book.limit_down_cents):
            start_bid = self.book.limit_down_cents
        # Prevent untraded passive MM ladder from drifting below last_price during bid vacuum (or above last_price during ask vacuum)!
        if bb is None and self.last_price_cents > self.book.limit_down_cents:
            start_ask = max(start_ask, self.last_price_cents)
        if ba is None and self.last_price_cents < self.book.limit_up_cents:
            start_bid = min(start_bid, self.last_price_cents)
        if lvl_step > 1:
            # Align MM ladder to consistent grid so finite depth budget isn't fragmented across interleaved dust ticks
            start_ask = ((start_ask + lvl_step - 1) // lvl_step) * lvl_step
            start_bid = (start_bid // lvl_step) * lvl_step
            if bb is not None and start_ask <= bb:
                start_ask = ((bb + lvl_step) // lvl_step) * lvl_step
            if ba is not None and start_bid >= ba:
                start_bid = ((ba - 1) // lvl_step) * lvl_step
            if start_ask > self.book.limit_up_cents and (bb is None or bb < self.book.limit_up_cents):
                start_ask = self.book.limit_up_cents
            if start_bid < self.book.limit_down_cents and (ba is None or ba > self.book.limit_down_cents):
                start_bid = self.book.limit_down_cents
        if start_ask <= start_bid:
            start_ask = min(self.book.limit_up_cents, start_bid + step_inc)

        # Detect abnormal multi-tick spread gap during healthy non-vacuum continuous trading (e.g. sweep hollowed L1-L4
        # while stale L6-L10 orders still hold 100% of finite float budget) so MM can recycle tail liquidity back to touch!
        _gap_thr = (
            max(spread + step_inc, int(round(spread * 1.45)))
            if (self._live_book_valid_samples >= 1 and (spread <= 2 or self._live_spread_bps_ema <= 3.5))
            else max(spread * 2 + step_inc, step_inc * 3)
        )
        gap_wide = (
            self._live_spread_bps_ema > 0.0
            and bb is not None
            and ba is not None
            and self.ask_vacuum_sec <= 0.0
            and self.bid_vacuum_sec <= 0.0
            and self.scenario == ScenarioType.NORMAL
            and (ba - bb) > _gap_thr
        )

        # ---- ASK SIDE: STRICTLY CONSERVED BY `ask_float_budget_shares` & `ask_vacuum_sec` ----
        mega_deep_lots_mm = (
            max(1, int(round(900_000.0 / (max(1.0, px_ref_sp) * 100.0))))
            if (tier == "MEGA" and self.liquidity_profile == LiquidityProfile.NORMAL)
            else 1
        )
        can_refill_asks = force_full or (self.ask_vacuum_sec <= 0.0 and self.ask_float_budget_shares >= 100)
        if can_refill_asks:
            cur_mkt_asks = self.book.total_mkt_volume(Side.SELL)
            ask_headroom = (self.ask_supply_max_shares if force_full else self.ask_float_budget_shares) - cur_mkt_asks
            emp_shape_live = self._live_book_valid_samples >= 1 and len(self._empirical_level_weights) >= 5
            if (gap_wide or emp_shape_live) and ask_headroom < base_lots * (150 if emp_shape_live else 100):
                sorted_asks_tail = self.book.sorted_ask_prices()
                if len(sorted_asks_tail) > 5:
                    _need_tgt = base_lots * (160 if emp_shape_live else 100)
                    _keep_tail = (mega_deep_lots_mm * 100) if tier == "MEGA" else (0 if gap_wide else 100)
                    for tail_p in reversed(sorted_asks_tail[5:]):
                        t_lv = self.book.asks.get(tail_p)
                        if not t_lv or any(e.owner == "USER" for e in t_lv.queue):
                            continue
                        avail_trim = max(0, t_lv.total_qty - _keep_tail)
                        need_sh = max(100, (_need_tgt - ask_headroom) // 100 * 100)
                        trim_sh = min(avail_trim, need_sh)
                        if trim_sh >= 100:
                            self.book.trim_mkt_liquidity(Side.SELL, tail_p, trim_sh, prefer_front=False)
                            ask_headroom += trim_sh
                        if ask_headroom >= _need_tgt:
                            break
            # Never respawn cheap asks below vacuum floor if floor was set higher!
            eff_start_ask = max(start_ask, self.ask_vacuum_floor_cents + step_inc) if self.ask_vacuum_floor_cents > self.book.limit_down_cents else start_ask
            # Budget-conserving redistribution when <5 ask levels exist and existing levels hold 100% of finite budget:
            # place trimmed shares directly into missing L1..L5 slots so i=0 cannot immediately re-absorb them!
            if len(self.book.asks) < 5 and ask_headroom < 100 and cur_mkt_asks >= 500:
                missing_ap = [
                    eff_start_ask + k * lvl_step
                    for k in range(5)
                    if (eff_start_ask + k * lvl_step) <= self.book.limit_up_cents
                    and (eff_start_ask + k * lvl_step) not in self.book.asks
                ]
                heaviest_ap = None
                heaviest_q = 0
                for ap_k, lv_k in self.book.asks.items():
                    if lv_k.total_qty >= 400 and lv_k.total_qty > heaviest_q and all(e.owner != "USER" for e in lv_k.queue):
                        heaviest_ap = ap_k
                        heaviest_q = lv_k.total_qty
                if missing_ap and heaviest_ap is not None:
                    redist_sh = max(100, min(heaviest_q - 200, int(heaviest_q * 0.22) // 100 * 100))
                    if redist_sh >= 100:
                        self.book.trim_mkt_liquidity(Side.SELL, heaviest_ap, redist_sh, prefer_front=False)
                        per_slot = max(100, (redist_sh // len(missing_ap)) // 100 * 100)
                        rem_sh = redist_sh
                        for mp in missing_ap:
                            if rem_sh < 100:
                                break
                            put_sh = min(per_slot, rem_sh)
                            self.book.add_passive_mkt_order(Side.SELL, mp, put_sh, "MM")
                            self._l2_quote_events += 1
                            rem_sh -= put_sh
                        if rem_sh >= 100:
                            ask_headroom += rem_sh
            urgent_ask = len(self.book.asks) < 5 or gap_wide
            if emp_shape_live:
                # Rebalance stale MM liquidity across L1..L5 whenever price shifts or calibration arrives
                # (only trims thin-target levels where emp[j] < 1.05; preserves deep walls & NEVER touches USER orders!)
                for j in range(0, 5):
                    emp_j = self._empirical_level_weights[j]
                    if emp_j >= 1.05:
                        continue
                    ap_j = eff_start_ask + j * lvl_step
                    if ap_j > self.book.limit_up_cents:
                        break
                    ex_j = self.book.asks.get(ap_j)
                    if not ex_j or any(e.owner == "USER" for e in ex_j.queue):
                        continue
                    tgt_j = max(100, int(base_lots * eff_depth_mult * self._level_shape_mult(j, tier) * self._psychological_mult(ap_j)) * 100)
                    _trim_hi = 1.28 if emp_j < 0.72 else 1.50
                    _trim_to = 1.04 if emp_j < 0.72 else 1.15
                    if ex_j.visible_total_qty > tgt_j * _trim_hi:
                        trim_j = max(100, ((ex_j.visible_total_qty - int(tgt_j * _trim_to)) // 100) * 100)
                        if trim_j >= 100:
                            self.book.trim_mkt_liquidity(Side.SELL, ap_j, trim_j, prefer_front=False)
                            ask_headroom += trim_j
            if self.scenario == ScenarioType.NORMAL and self._live_book_valid_samples >= 1 and self._live_l5_avg_rmb_ema > 0:
                # Adaptive Live-L5 Over-Depth Contraction Trim: when real exchange L5 depth suddenly thins out
                # (e.g. 13:01 PM reopen volatility bursts on 常山北明/科大讯飞), trim excess pure-MKT L1..L5 shares smoothly!
                top5_ap = self.book.sorted_ask_prices()[:5]
                cur_a5_rmb = sum((p_k / 100.0) * self.book.asks[p_k].visible_total_qty for p_k in top5_ap)
                if cur_a5_rmb > self._live_l5_avg_rmb_ema * 1.24:
                    shrink_a = min(0.55, 0.65 * (1.0 - (self._live_l5_avg_rmb_ema * 1.04) / max(1.0, cur_a5_rmb)))
                    for p_k in top5_ap:
                        lv_k = self.book.asks.get(p_k)
                        if not lv_k or lv_k.visible_total_qty < 200 or any(e.owner == "USER" for e in lv_k.queue):
                            continue
                        tr_k = max(0, min(lv_k.visible_total_qty - 100, int(lv_k.visible_total_qty * shrink_a) // 100 * 100))
                        if tr_k >= 100:
                            self.book.trim_mkt_liquidity(Side.SELL, p_k, tr_k, prefer_front=False)
                            ask_headroom += tr_k
            if ask_headroom >= 100:
                for i in range(10):
                    if ask_headroom < 100:
                        break
                    is_emp_deep_wall = emp_shape_live and 2 <= i <= 4 and self._empirical_level_weights[i] >= 1.12
                    lvl_refill_p = (
                        0.97 if (emp_shape_live and i == 0)
                        else (0.94 if is_emp_deep_wall else min(0.95, refill_prob * (1.45 if i <= 1 else 0.82 if i >= 4 else 1.0)))
                    )
                    if not force_full and not (urgent_ask and i < 5) and self.rng.random() > lvl_refill_p:
                        continue
                    ap = eff_start_ask + i * lvl_step
                    if ap > self.book.limit_up_cents:
                        break
                    existing = self.book.asks.get(ap)
                    lo_u = 0.86 if tier == "MEGA" else (0.74 if anchored_l5 else 0.50)
                    hi_u = 1.24 if anchored_l5 else 1.35
                    refill_thr = (
                        0.86 if (emp_shape_live and i == 0)
                        else (0.86 if is_emp_deep_wall else (0.82 if tier == "MEGA" else ((0.76 if i <= 1 else 0.68) if anchored_l5 else (0.68 if i <= 1 else 0.52))))
                    )
                    lvl_w = self._level_shape_mult(i, tier)
                    if emp_shape_live and i == 0:
                        emp0 = self._empirical_level_weights[0]
                        lvl_w *= (1.36 if emp0 >= 1.25 else (1.12 if emp0 >= 0.85 else (0.94 if emp0 >= 0.50 else 0.78)))
                    target_shares = max(100, int(base_lots * eff_depth_mult * lvl_w * self._psychological_mult(ap) * self.rng.uniform(lo_u, hi_u)) * 100)
                    if i >= 5 and tier == "MEGA":
                        target_shares = max(target_shares, mega_deep_lots_mm * 100)
                    cur_shares = existing.visible_total_qty if existing else 0
                    if cur_shares < target_shares * refill_thr:
                        want_lo = 0.72 if (emp_shape_live and (i == 0 or is_emp_deep_wall)) else (0.60 if tier == "MEGA" else (0.48 if anchored_l5 else 0.35))
                        want_hi = 0.98 if (emp_shape_live and (i == 0 or is_emp_deep_wall)) else (0.88 if anchored_l5 else 0.80)
                        want = max(100, int((target_shares - cur_shares) * self.rng.uniform(want_lo, want_hi)) // 100 * 100)
                        add_qty = min(want, (ask_headroom // 100) * 100)
                        if add_qty >= 100:
                            self.book.add_passive_mkt_order(Side.SELL, ap, add_qty, "MM")
                            self._l2_quote_events += 1
                            ask_headroom -= add_qty

        # ---- BID SIDE: STRICTLY CONSERVED BY `bid_float_budget_shares` & `bid_vacuum_sec` ----
        can_refill_bids = force_full or (self.bid_vacuum_sec <= 0.0 and self.bid_float_budget_shares >= 100)
        if can_refill_bids:
            cur_mkt_bids = self.book.total_mkt_volume(Side.BUY)
            bid_headroom = (self.bid_supply_max_shares if force_full else self.bid_float_budget_shares) - cur_mkt_bids
            emp_shape_live_b = self._live_book_valid_samples >= 1 and len(self._empirical_level_weights) >= 5
            if (gap_wide or emp_shape_live_b) and bid_headroom < base_lots * (150 if emp_shape_live_b else 100):
                sorted_bids_tail = self.book.sorted_bid_prices()
                if len(sorted_bids_tail) > 5:
                    _need_tgt_b = base_lots * (160 if emp_shape_live_b else 100)
                    _keep_tail_b = (mega_deep_lots_mm * 100) if tier == "MEGA" else (0 if gap_wide else 100)
                    for tail_p in reversed(sorted_bids_tail[5:]):
                        t_lv = self.book.bids.get(tail_p)
                        if not t_lv or any(e.owner == "USER" for e in t_lv.queue):
                            continue
                        avail_trim_b = max(0, t_lv.total_qty - _keep_tail_b)
                        need_sh = max(100, (_need_tgt_b - bid_headroom) // 100 * 100)
                        trim_sh = min(avail_trim_b, need_sh)
                        if trim_sh >= 100:
                            self.book.trim_mkt_liquidity(Side.BUY, tail_p, trim_sh, prefer_front=False)
                            bid_headroom += trim_sh
                        if bid_headroom >= _need_tgt_b:
                            break
            eff_start_bid = min(start_bid, self.bid_vacuum_ceiling_cents - step_inc) if self.bid_vacuum_ceiling_cents < self.book.limit_up_cents else start_bid
            # Budget-conserving redistribution when <5 bid levels exist and existing levels hold 100% of finite budget
            if len(self.book.bids) < 5 and bid_headroom < 100 and cur_mkt_bids >= 500:
                missing_bp = [
                    eff_start_bid - k * lvl_step
                    for k in range(5)
                    if (eff_start_bid - k * lvl_step) >= self.book.limit_down_cents
                    and (eff_start_bid - k * lvl_step) not in self.book.bids
                ]
                heaviest_bp = None
                heaviest_qb = 0
                for bp_k, lv_k in self.book.bids.items():
                    if lv_k.total_qty >= 400 and lv_k.total_qty > heaviest_qb and all(e.owner != "USER" for e in lv_k.queue):
                        heaviest_bp = bp_k
                        heaviest_qb = lv_k.total_qty
                if missing_bp and heaviest_bp is not None:
                    redist_sh_b = max(100, min(heaviest_qb - 200, int(heaviest_qb * 0.22) // 100 * 100))
                    if redist_sh_b >= 100:
                        self.book.trim_mkt_liquidity(Side.BUY, heaviest_bp, redist_sh_b, prefer_front=False)
                        per_slot_b = max(100, (redist_sh_b // len(missing_bp)) // 100 * 100)
                        rem_sh_b = redist_sh_b
                        for mp in missing_bp:
                            if rem_sh_b < 100:
                                break
                            put_sh_b = min(per_slot_b, rem_sh_b)
                            self.book.add_passive_mkt_order(Side.BUY, mp, put_sh_b, "MM")
                            self._l2_quote_events += 1
                            rem_sh_b -= put_sh_b
                        if rem_sh_b >= 100:
                            bid_headroom += rem_sh_b
            urgent_bid = len(self.book.bids) < 5 or gap_wide
            if emp_shape_live_b:
                for j in range(0, 5):
                    emp_jb = self._empirical_level_weights[j]
                    if emp_jb >= 1.05:
                        continue
                    bp_j = eff_start_bid - j * lvl_step
                    if bp_j < self.book.limit_down_cents:
                        break
                    ex_j = self.book.bids.get(bp_j)
                    if not ex_j or any(e.owner == "USER" for e in ex_j.queue):
                        continue
                    tgt_j = max(100, int(base_lots * eff_depth_mult * self._level_shape_mult(j, tier) * self._psychological_mult(bp_j)) * 100)
                    _trim_hi_b = 1.28 if emp_jb < 0.72 else 1.50
                    _trim_to_b = 1.04 if emp_jb < 0.72 else 1.15
                    if ex_j.visible_total_qty > tgt_j * _trim_hi_b:
                        trim_j = max(100, ((ex_j.visible_total_qty - int(tgt_j * _trim_to_b)) // 100) * 100)
                        if trim_j >= 100:
                            self.book.trim_mkt_liquidity(Side.BUY, bp_j, trim_j, prefer_front=False)
                            bid_headroom += trim_j
            if self.scenario == ScenarioType.NORMAL and self._live_book_valid_samples >= 1 and self._live_l5_avg_rmb_ema > 0:
                top5_bp = self.book.sorted_bid_prices()[:5]
                cur_b5_rmb = sum((p_k / 100.0) * self.book.bids[p_k].visible_total_qty for p_k in top5_bp)
                if cur_b5_rmb > self._live_l5_avg_rmb_ema * 1.24:
                    shrink_b = min(0.55, 0.65 * (1.0 - (self._live_l5_avg_rmb_ema * 1.04) / max(1.0, cur_b5_rmb)))
                    for p_k in top5_bp:
                        lv_k = self.book.bids.get(p_k)
                        if not lv_k or lv_k.visible_total_qty < 200 or any(e.owner == "USER" for e in lv_k.queue):
                            continue
                        tr_k = max(0, min(lv_k.visible_total_qty - 100, int(lv_k.visible_total_qty * shrink_b) // 100 * 100))
                        if tr_k >= 100:
                            self.book.trim_mkt_liquidity(Side.BUY, p_k, tr_k, prefer_front=False)
                            bid_headroom += tr_k
            if bid_headroom >= 100:
                for i in range(10):
                    if bid_headroom < 100:
                        break
                    is_emp_deep_wall_b = emp_shape_live_b and 2 <= i <= 4 and self._empirical_level_weights[i] >= 1.12
                    lvl_refill_p = (
                        0.97 if (emp_shape_live_b and i == 0)
                        else (0.94 if is_emp_deep_wall_b else min(0.95, refill_prob * (1.45 if i <= 1 else 0.82 if i >= 4 else 1.0)))
                    )
                    if not force_full and not (urgent_bid and i < 5) and self.rng.random() > lvl_refill_p:
                        continue
                    bp = eff_start_bid - i * lvl_step
                    if bp < self.book.limit_down_cents:
                        break
                    existing = self.book.bids.get(bp)
                    lo_u = 0.86 if tier == "MEGA" else (0.74 if anchored_l5 else 0.50)
                    hi_u = 1.24 if anchored_l5 else 1.35
                    refill_thr = (
                        0.86 if (emp_shape_live_b and i == 0)
                        else (0.86 if is_emp_deep_wall_b else (0.82 if tier == "MEGA" else ((0.76 if i <= 1 else 0.68) if anchored_l5 else (0.68 if i <= 1 else 0.52))))
                    )
                    lvl_w = self._level_shape_mult(i, tier)
                    if emp_shape_live_b and i == 0:
                        emp0 = self._empirical_level_weights[0]
                        lvl_w *= (1.36 if emp0 >= 1.25 else (1.12 if emp0 >= 0.85 else (0.94 if emp0 >= 0.50 else 0.78)))
                    target_shares = max(100, int(base_lots * eff_depth_mult * lvl_w * self._psychological_mult(bp) * self.rng.uniform(lo_u, hi_u)) * 100)
                    if i >= 5 and tier == "MEGA":
                        target_shares = max(target_shares, mega_deep_lots_mm * 100)
                    cur_shares = existing.visible_total_qty if existing else 0
                    if cur_shares < target_shares * refill_thr:
                        want_lo = 0.72 if (emp_shape_live_b and (i == 0 or is_emp_deep_wall_b)) else (0.60 if tier == "MEGA" else (0.48 if anchored_l5 else 0.35))
                        want_hi = 0.98 if (emp_shape_live_b and (i == 0 or is_emp_deep_wall_b)) else (0.88 if anchored_l5 else 0.80)
                        want = max(100, int((target_shares - cur_shares) * self.rng.uniform(want_lo, want_hi)) // 100 * 100)
                        add_qty = min(want, (bid_headroom // 100) * 100)
                        if add_qty >= 100:
                            self.book.add_passive_mkt_order(Side.BUY, bp, add_qty, "MM")
                            self._l2_quote_events += 1
                            bid_headroom -= add_qty

    # ==================== STRATEGIC ADVERSARIAL AGENTS STEP ====================

    def _informed_repricing(self) -> list[tuple[str, float, int, str]]:
        """
        Real-market price discovery: once fair value has moved through the touch, informed traders / arbitrageurs
        pick off the stale quotes right away (printing volume as the price gaps), instead of the traded price
        creeping toward fair value with a lag. The lag made SIM 1m returns positively autocorrelated and the
        lines unnaturally smooth; real tapes reprice in bursts with volume (positive volume/|return| link).
        Stale USER resting orders on the wrong side of the new value get picked off too, exactly as in reality.
        """
        out: list[tuple[str, float, int, str]] = []
        ba = self.book.best_ask_cents()
        bb = self.book.best_bid_cents()

        # 0. Authentic Bargain-Hunter / Arbitrage Price-Discovery when one side is empty AND a resting quote sits
        #    on the wrong side of last_price (e.g. a discounted ¥1.04 sell wall while last_price is still ¥1.21):
        #    an immediate real print executes at the touch so last_price catches up honestly instead of freezing!
        if bb is None and ba is not None and ba < self.last_price_cents:
            lvl_a = self.book.asks.get(ba)
            if lvl_a and lvl_a.visible_total_qty >= 100:
                arb_qty = max(100, min(lvl_a.visible_total_qty, max(100, (self._base_level_lots() // 3) * 100)))
                res_a = self.book.match_order(
                    side=Side.BUY, order_type=OrderType.LIMIT_IOC, limit_price_cents=ba, qty=arb_qty, owner="MKT", agent_type="RETAIL"
                )
                if res_a.filled_qty > 0:
                    tag_a = "跌停撬板试探" if ba <= self.book.limit_down_cents else "低价抄底成交"
                    self._record_trade_prints(Side.BUY, res_a, involves_user=False, event_tag=tag_a, taker_agent_type="RETAIL")
                    for f in res_a.fills:
                        if f.maker_owner == "USER" and f.maker_user_order_id:
                            out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            return out

        if ba is None and bb is not None and bb > self.last_price_cents:
            lvl_b = self.book.bids.get(bb)
            if lvl_b and lvl_b.visible_total_qty >= 100:
                arb_qty = max(100, min(lvl_b.visible_total_qty, max(100, (self._base_level_lots() // 3) * 100)))
                res_b = self.book.match_order(
                    side=Side.SELL, order_type=OrderType.LIMIT_IOC, limit_price_cents=bb, qty=arb_qty, owner="MKT", agent_type="PROFIT"
                )
                if res_b.filled_qty > 0:
                    tag_b = "涨停高位抛压" if bb >= self.book.limit_up_cents else "高价砸盘成交"
                    self._record_trade_prints(Side.SELL, res_b, involves_user=False, event_tag=tag_b, taker_agent_type="PROFIT")
                    for f in res_b.fills:
                        if f.maker_owner == "USER" and f.maker_user_order_id:
                            out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            return out

        if self.scenario != ScenarioType.NORMAL or self.ask_vacuum_sec > 0 or self.bid_vacuum_sec > 0:
            return out
        if self._informed_cooldown_steps > 0:
            self._informed_cooldown_steps -= 1
            return out
        if ba is None or bb is None:
            return out
        sp_c = max(0, ba - bb)
        px_ref_ir = max(0.5, from_cents(self.last_price_cents))
        sp_bps_ir = (sp_c / max(1, self.last_price_cents)) * 10_000.0
        wide_sp_trap = (
            self._live_facts is not None
            and ((sp_c >= 4 and sp_bps_ir >= 5.0) or (px_ref_ir >= 400.0 and sp_c >= 6))
        )
        p_step = 1 if px_ref_ir < 500 else 2
        fv = self.fair_value
        side: Optional[Side] = None
        lim_p = 0
        if wide_sp_trap:
            # When a wide multi-tick spread (e.g. 寒武纪-U 14bp / 138¢) traps fair_value inside [bb, ba],
            # ordinary market prints ping-pong between bb and ba (acf1=-0.63) while suppressing 1m sigma.
            # Trigger proactive quote-shift repricing once fair_value enters the outer 28% zone toward ask/bid!
            trig_in = max(1, int(sp_c * 0.28))
            if fv >= ba - trig_in and self.rng.random() < 0.72:
                side, lim_p = Side.BUY, min(self.book.limit_up_cents, max(ba, int(round(fv))))
            elif fv <= bb + trig_in and self.rng.random() < 0.72:
                side, lim_p = Side.SELL, max(self.book.limit_down_cents, min(bb, int(round(fv))))
        else:
            if fv >= ba + p_step and self.rng.random() < 0.7:
                side, lim_p = Side.BUY, min(self.book.limit_up_cents, int(math.floor(fv)))
            elif fv <= bb - p_step and self.rng.random() < 0.7:
                side, lim_p = Side.SELL, max(self.book.limit_down_cents, int(math.ceil(fv)))
        if side is None:
            return out
        asks, bids = self.book.get_levels(10)
        levels = asks if side == Side.BUY else bids
        stale_qty = sum(
            l.volume for l in levels
            if (to_cents(l.price) <= lim_p if side == Side.BUY else to_cents(l.price) >= lim_p)
        )
        # Cap informed-repricing print volume to realistic ~1.8-minute turnover pace modulated by minute burst regime,
        # so huge low-price walls cancel-replace cleanly AND high-price blue chips (e.g. Moutai) exhibit real 3.8x VOL variation!
        px_now = max(0.5, from_cents(self.last_price_cents))
        burst_rep_m = max(0.10, min(4.2, self._minute_activity_mult if self._minute_activity_mult > 0 else 0.10))
        # Informed repricing can fire ~5-7 times/min on high-priced stocks: size each print to ~0.18 of a minute's ADV
        # modulated by minute burst intensity AND the A-share intraday U-curve so 13:00 PM_REOPEN -> 13:15 PM_LULL
        # volume deceleration matches real Shanghai/Shenzhen session curves!
        u_rep_v = intraday_volume_profile_mult(self.sim_clock.hour, self.sim_clock.minute)
        turn_cap_shares = max(100, int(((self._effective_daily_turnover_rmb() / 240.0) * 0.18 * burst_rep_m * max(1.0, min(1.55, max(0.2, u_rep_v) ** 0.55))) / px_now // 100 * 100))
        eff_stale = int(stale_qty * min(1.0, max(0.15, burst_rep_m * 0.75))) if burst_rep_m < 1.2 else stale_qty
        cap = min(max(200, self._base_level_lots() * 600), max(100, turn_cap_shares))
        budget = self.ask_float_budget_shares if side == Side.BUY else self.bid_float_budget_shares
        qty = int(min(eff_stale, cap, max(100, budget)) // 100 * 100)
        if qty < 100:
            return out
        # Trim excess stale MKT quotes strictly inside the gap first (authentic MM cancel-replace):
        # on tight-tick blue chips (price >= ¥33.33), cancel stale interior MKT levels cleanly instead of leaving
        # 1-lot dust fragments across every cent, while always preserving lim_p touch for zero-lag price discovery!
        opp_side = Side.SELL if side == Side.BUY else Side.BUY
        opp_book = self.book.asks if opp_side == Side.SELL else self.book.bids
        # Authentic Quote Cancel-Replace vs Aggressive Taking Equilibrium (Cont-Stoikov-Talreja / real A-share MM):
        # When live tick-tape outer/inner balance is calibrated AND the realized tape already carries a surplus of
        # `side` prints (e.g. a -2% broad market selloff causing repeated downward repricings while real exchange
        # tape stays 54% outer-buy), MMs cancel-replace stale pure-MKT quotes across `lim_p` cleanly WITHOUT
        # hammering redundant same-side prints (strictly preserving adverse-selection fills on stale USER orders!).
        if (
            self.volume_profile is not None
            and self.scenario == ScenarioType.NORMAL
            and len(self.ticks) >= 12
        ):
            rec_ir = list(self.ticks)[:120]
            tb_ir = sum(1 for t in rec_ir if t.side == "B")
            ts_ir = sum(1 for t in rec_ir if t.side == "S")
            if (tb_ir + ts_ir) >= 12:
                real_b_ir = tb_ir / float(tb_ir + ts_ir)
                tgt_b_ir = max(0.10, min(0.90, 0.50 + self._live_buy_aggressor_anchor))
                surplus_side = (tgt_b_ir - real_b_ir) if side == Side.SELL else (real_b_ir - tgt_b_ir)
                has_stale_user = any(
                    any(e.owner == "USER" for e in lv.queue)
                    for p_k, lv in opp_book.items()
                    if (p_k <= lim_p if side == Side.BUY else p_k >= lim_p)
                )
                if surplus_side >= 0.04 and not has_stale_user and self.rng.random() < min(0.82, 0.22 + surplus_side * 4.2):
                    for stale_p in list(opp_book.keys()):
                        is_stale = (stale_p <= lim_p) if side == Side.BUY else (stale_p >= lim_p)
                        if is_stale:
                            slvl = opp_book.get(stale_p)
                            if slvl and slvl.visible_total_qty >= 100:
                                self.book.trim_mkt_liquidity(opp_side, stale_p, slvl.visible_total_qty, prefer_front=False)
                                self._l2_quote_events += 1
                    self._informed_cooldown_steps = 1 if wide_sp_trap else 3
                    return out
        is_tight_rep = ((0.01 / px_now) * 10_000.0) <= 3.0
        if stale_qty > qty:
            for stale_p in list(opp_book.keys()):
                strictly_inside = (stale_p < lim_p) if side == Side.BUY else (stale_p > lim_p)
                if strictly_inside:
                    slvl = opp_book.get(stale_p)
                    if slvl and slvl.visible_total_qty >= 100:
                        has_u = any(e.owner == "USER" for e in slvl.queue)
                        if is_tight_rep and not has_u and lim_p in opp_book:
                            trim_q = (slvl.visible_total_qty // 100) * 100
                        elif slvl.visible_total_qty >= 200:
                            trim_q = ((slvl.visible_total_qty - 100) // 100) * 100
                        else:
                            trim_q = 0
                        if trim_q >= 100:
                            self.book.trim_mkt_liquidity(opp_side, stale_p, trim_q, prefer_front=False)
                            self._l2_quote_events += 1
        ice_rep_eid: Optional[str] = None
        if self.volume_profile is not None and self._tick_lots_median > 0 and self.ask_vacuum_sec <= 0.0 and self.bid_vacuum_sec <= 0.0:
            emp_draw_sh = max(1, self._sample_heavy_tail_lots("MKT_MIX", is_aggressive=True)) * 100
            emp_ceil_sh = max(qty, int(max(self._tick_lots_p90, self._tick_lots_median * 2) * 1.25) * 100)
            emp_tgt_sh = min(emp_draw_sh, emp_ceil_sh)
            rem_vis_rep = sum(
                lv.visible_total_qty for p_k, lv in opp_book.items()
                if (p_k <= lim_p if side == Side.BUY else p_k >= lim_p)
            )
            vis_rep = min(qty, rem_vis_rep)
            if emp_tgt_sh > vis_rep:
                ice_rep_sh = ((emp_tgt_sh - vis_rep) // 100) * 100
                if ice_rep_sh >= 100:
                    ice_rep_eid = self.book.add_passive_mkt_order(opp_side, lim_p, ice_rep_sh, agent_type="INST_ICE")
                    qty = vis_rep + ice_rep_sh
            elif emp_tgt_sh >= 100 and emp_tgt_sh < qty:
                # Honor small/median empirical MKT_MIX draws cleanly without left-truncating up to thick L1 walls;
                # any leftover stale MKT quotes at/beyond lim_p are immediately cancel-replaced right below!
                qty = (emp_tgt_sh // 100) * 100
        res = self.book.match_order(side=side, order_type=OrderType.LIMIT_IOC, limit_price_cents=lim_p, qty=qty, owner="MKT", agent_type="INST")
        if ice_rep_eid is not None:
            self.book.cancel_entry(ice_rep_eid)
        # Any leftover stale MKT quotes still sitting on the wrong side of lim_p are cancelled & re-quoted by MMs (authentic cancel-replace!)
        for stale_p in list(opp_book.keys()):
            is_stale = (stale_p <= lim_p) if side == Side.BUY else (stale_p >= lim_p)
            if is_stale:
                slvl = opp_book.get(stale_p)
                if slvl and slvl.visible_total_qty >= 100:
                    self.book.trim_mkt_liquidity(opp_side, stale_p, slvl.visible_total_qty, prefer_front=False)
                    self._l2_quote_events += 1
        if res.filled_qty > 0:
            # Ensure immediate price discovery to lim_p even when bounded print was smaller than stale wall
            if (side == Side.BUY and self.last_price_cents < lim_p) or (side == Side.SELL and self.last_price_cents > lim_p):
                self.last_price_cents = lim_p
                self.high_price_cents = max(self.high_price_cents, lim_p)
                self.low_price_cents = min(self.low_price_cents, lim_p)
            # Picked-off liquidity providers re-quote straight at the new value (depth-neutral price discovery:
            # repricing churn must not drain the finite float budgets or leave the book hollow).
            self._informed_cooldown_steps = 1 if wide_sp_trap else 3
            self._record_trade_prints(
                side,
                res,
                involves_user=False,
                event_tag=None,
                taker_agent_type="INST",
                allow_split=(self.volume_profile is None),
            )
            for f in res.fills:
                if f.maker_owner == "USER" and f.maker_user_order_id:
                    out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            self._mm_recenter_to_fv = True
            self._replenish_mm_quotes(force_full=True)
        elif len(opp_book) == 0:
            # Stale cancel-replace emptied the touched side without a fill: immediately re-quote at new fair value!
            self._mm_recenter_to_fv = True
            self._replenish_mm_quotes(force_full=True)
        return out

    def _step_adversarial_agents(self) -> list[tuple[str, float, int, str]]:
        """
        Runs distinct strategic players (WHALE, HOTMONEY, PROFIT_TAKER) with persistent tactical state.
        Returns any USER maker fills produced by their aggressive executions.
        """
        fills_out: list[tuple[str, float, int, str]] = []
        base_lots = max(1, self._base_level_lots())
        ba = self.book.best_ask_cents()
        bb = self.book.best_bid_cents()

        # 0. Expire Whale Spoof Wall (诱多/诱空假单撤单!)
        if self._spoof_entry_id:
            self._spoof_ttl -= 1
            if self._spoof_ttl <= 0:
                sp = self.book.cancel_entry(self._spoof_entry_id)
                self._spoof_entry_id = None
                if sp is not None and sp.remaining_qty > 0:
                    if sp.side == Side.BUY:
                        self._set_game_event("主力撤单诱多", f"🎭 主力瞬间撤掉买盘 {sp.remaining_qty // 100}手假托单！警惕诱多陷阱！", ttl=10.0)
                    else:
                        self._set_game_event("主力撤单诱空", f"🎭 主力瞬间撤掉卖盘 {sp.remaining_qty // 100}手假压单！", ttl=10.0)

        # 1. Active User-Bait Counterplay (主力借托单出货 / 游资强吃压单!)
        if self._user_bait_mode and self._user_bait_ticks > 0:
            self._user_bait_ticks -= 1
            if self._user_bait_mode == "DUMP_INTO_BID" and bb is not None and bb >= self._user_bait_price - 1:
                if self.rng.random() < 0.65:
                    dump_lots = max(2, int(base_lots * self.rng.uniform(0.7, 1.8)))
                    res = self.book.match_order(
                        side=Side.SELL,
                        order_type=OrderType.LIMIT_IOC,
                        limit_price_cents=max(self.book.limit_down_cents, bb - 1),
                        qty=dump_lots * 100,
                        owner="MKT",
                        agent_type="WHALE",
                    )
                    if res.filled_qty > 0:
                        self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="主力借托砸盘", taker_agent_type="WHALE")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            elif self._user_bait_mode == "SQUEEZE_ASK" and ba is not None and ba <= self._user_bait_price + 1:
                if self.rng.random() < 0.65:
                    sq_lots = max(2, int(base_lots * self.rng.uniform(0.7, 1.8)))
                    res = self.book.match_order(
                        side=Side.BUY,
                        order_type=OrderType.LIMIT_IOC,
                        limit_price_cents=min(self.book.limit_up_cents, ba + 1),
                        qty=sq_lots * 100,
                        owner="MKT",
                        agent_type="HOTMONEY",
                    )
                    if res.filled_qty > 0:
                        self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag="游资吃压单", taker_agent_type="HOTMONEY")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            if self._user_bait_ticks <= 0:
                self._user_bait_mode = None

        # 2. HotMoney Follow-Through Resonance (跟风点火扫货 / 恐慌跟风踩踏)
        if self._resonance_ticks > 0 and self._resonance_dir != 0:
            self._resonance_ticks -= 1
            if self._resonance_dir > 0:
                if ba is not None and self.rng.random() < 0.62:
                    chase_lots = max(2, int(base_lots * self.rng.uniform(0.6, 2.0)))
                    lim_p = min(self.book.limit_up_cents, ba + self.rng.randint(0, 2))
                    res = self.book.match_order(Side.BUY, OrderType.LIMIT_IOC, lim_p, chase_lots * 100, owner="MKT", agent_type="HOTMONEY")
                    if res.filled_qty > 0:
                        self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag="游资跟风", taker_agent_type="HOTMONEY")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
                        if len(self.book.asks) == 0:
                            self.ask_float_budget_shares = 0
                            self.ask_vacuum_sec = max(self.ask_vacuum_sec, 10.0)
                elif ba is None and bb is not None and bb < self.book.limit_up_cents and bb <= self.last_price_cents and self.rng.random() < 0.45:
                    # Asks are EMPTY -> HotMoney chases at most +1 tick above last_price (never stacking phantom untraded ladders!)
                    chase_p = min(self.book.limit_up_cents, self.last_price_cents + 1, bb + 1)
                    chase_lots = max(2, int(base_lots * self.rng.uniform(0.4, 1.2)))
                    self.book.add_passive_mkt_order(Side.BUY, chase_p, chase_lots * 100, agent_type="HOTMONEY")
                    self.fair_value = min(float(self.book.limit_up_cents), max(self.fair_value, float(chase_p + 1)))
            else:
                if bb is not None and self.rng.random() < 0.62:
                    panic_lots = max(2, int(base_lots * self.rng.uniform(0.6, 2.0)))
                    lim_p = max(self.book.limit_down_cents, bb - self.rng.randint(0, 2))
                    res = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, lim_p, panic_lots * 100, owner="MKT", agent_type="HOTMONEY")
                    if res.filled_qty > 0:
                        self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="恐慌踩踏", taker_agent_type="HOTMONEY")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
                        if len(self.book.bids) == 0:
                            self.bid_float_budget_shares = 0
                            self.bid_vacuum_sec = max(self.bid_vacuum_sec, 10.0)
                elif bb is None and ba is not None and ba > self.book.limit_down_cents and ba >= self.last_price_cents and self.rng.random() < 0.45:
                    # Bids are EMPTY -> panic sellers undercut at most -1 tick below last_price (so real trades discover each step!)
                    cut_p = max(self.book.limit_down_cents, self.last_price_cents - 1, ba - 1)
                    panic_lots = max(2, int(base_lots * self.rng.uniform(0.4, 1.2)))
                    self.book.add_passive_mkt_order(Side.SELL, cut_p, panic_lots * 100, agent_type="HOTMONEY")
                    self.fair_value = max(float(self.book.limit_down_cents), min(self.fair_value, float(cut_p - 1)))

        # 3. Authentic Limit-Up Seal / Break-Board / Re-Seal vs Big-Noodle Dump State Machine!
        sealed_now = (len(self.book.asks) == 0 and self.last_price_cents >= self.book.limit_up_cents and bb == self.book.limit_up_cents)
        if sealed_now:
            self.limit_up_touched = True
            if not self._prev_sealed_up:
                if self.broken_board_count > 0:
                    self.board_state = "RESEALED"
                    self._reseal_battle_ticks = 0
                    self.attention_score = max(self.attention_score, 97.5)
                    msg_rs = f"🔥 经历 {self.broken_board_count} 次炸板分歧换手后游资合力二次回封涨停！分歧转一致，人气拉满！"
                    self._set_game_event("二次回封涨停!", msg_rs, ttl=20.0)
                    self._emit_radar_event("LIMIT_UP_RESEAL", "二次回封涨停", "BULL", msg_rs, cooldown_sec=2.0)
                else:
                    self.board_state = "SEALED"
                    self._emit_radar_event("LIMIT_UP_SEAL", "封涨停板", "BULL", f"🔥 {self.meta.name} 强势封死涨停板 ¥{from_cents(self.book.limit_up_cents):.2f}！", cooldown_sec=2.0)
            self._prev_sealed_up = True

            if self.scenario == ScenarioType.NORMAL:
                s_turn, s_float, s_lbl = self._limit_up_seal_metrics()
                if s_lbl == "铁板强封":
                    test_prob = 0.05
                    size_hi = 0.8
                elif s_lbl == "稳固封板":
                    test_prob = 0.14
                    size_hi = 1.5
                else:
                    # Weak seal (< 6% seal/turnover) invites aggressive profit-taker砸板 testing!
                    test_prob = 0.34
                    size_hi = 2.6
                eff_test_prob = min(0.75, test_prob * max(0.55, min(2.0, self._live_broken_rate_bias)))
                if self.rng.random() < eff_test_prob:
                    test_lots = max(2, int(base_lots * self.rng.uniform(0.4, size_hi)))
                    res = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, self.book.limit_up_cents, test_lots * 100, owner="MKT", agent_type="PROFIT")
                    if res.filled_qty > 0:
                        self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="获利砸板", taker_agent_type="PROFIT")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
                        if self.book.best_bid_cents() != self.book.limit_up_cents:
                            self._prev_sealed_up = False
                            self.broken_board_count += 1
                            self.board_state = "BROKEN_BATTLE"
                            self._reseal_battle_ticks = self.rng.randint(24, 42)
                            self._hawkes_intensity = max(self._hawkes_intensity, 2.5)
                            self.ask_vacuum_sec = 0.0
                            self.ask_float_budget_shares = max(self.ask_float_budget_shares, int(self.ask_supply_max_shares * 0.55))
                            msg_brk = f"⚡ 涨停弱封(封成比{s_turn:.1f}%)被获利盘砸穿第{self.broken_board_count}次炸板！多空进入回封分歧战！"
                            self._set_game_event("炸板开板!", msg_brk, ttl=18.0)
                            self._emit_radar_event("LIMIT_UP_BREAK", "涨停打开/炸板", "BEAR", msg_brk, cooldown_sec=2.0)
        else:
            # Transition out of sealed state even if broken by user sell or natural sweeps
            just_broke = False
            if self._prev_sealed_up:
                just_broke = True
                self._prev_sealed_up = False
                self.broken_board_count += 1
                self.board_state = "BROKEN_BATTLE"
                self._reseal_battle_ticks = self.rng.randint(24, 42)
                self._hawkes_intensity = max(self._hawkes_intensity, 2.5)
                self.ask_vacuum_sec = 0.0
                self.ask_float_budget_shares = max(self.ask_float_budget_shares, int(self.ask_supply_max_shares * 0.55))
                msg_brk2 = f"⚡ 涨停封单被砸开（今日第{self.broken_board_count}次炸板）！多空剧烈换手争夺回封！"
                self._set_game_event("炸板开板!", msg_brk2, ttl=18.0)
                self._emit_radar_event("LIMIT_UP_BREAK", "涨停打开/炸板", "BEAR", msg_brk2, cooldown_sec=2.0)

            # Active Broken-Board Divergence Battle: HotMoney Re-Seal Attempt vs Big-Noodle Dump!
            if self.board_state == "BROKEN_BATTLE":
                self._reseal_battle_ticks = max(0, self._reseal_battle_ticks - 1)
                lu_f = max(0.01, from_cents(self.book.limit_up_cents))
                cur_f = from_cents(self.last_price_cents)
                drop_from_lu_pct = ((lu_f - cur_f) / lu_f) * 100.0

                if drop_from_lu_pct >= 2.6 or (self._reseal_battle_ticks == 0 and drop_from_lu_pct >= 1.2):
                    # Failed Re-Seal -> Classic A-share 高台大面核按钮跳水!
                    self.board_state = "BIG_NOODLE_DUMP"
                    self.retail_fomo_sentiment = min(-0.40, -abs(self.retail_fomo_sentiment))
                    self.retail_bid_expansion_mult = 1.0
                    self._resonance_dir = -1
                    self._resonance_ticks = max(self._resonance_ticks, 10)
                    self.fair_value = max(float(self.book.limit_down_cents), self.fair_value * 0.992)
                    self._set_game_event(
                        "炸板大面跳水!",
                        f"💣 {self.meta.name} 炸板回封失败（距涨停回落 -{drop_from_lu_pct:.1f}%），追高打板资金踩踏出逃，演变为高台大面！",
                        ttl=20.0,
                    )
                elif (not just_broke) and self.broken_board_count <= 2 and drop_from_lu_pct < 2.2 and self.retail_fomo_sentiment > 0.12 and ba is not None:
                    # HotMoney launches realistic re-seal sweep waves clashing against divergence sellers
                    if self.rng.random() < 0.24:
                        wave_lots = max(3, int(base_lots * self.rng.uniform(0.6, 1.8)))
                        res = self.book.match_order(
                            Side.BUY, OrderType.LIMIT_IOC, self.book.limit_up_cents, wave_lots * 100,
                            owner="MKT", agent_type="HOTMONEY",
                        )
                        if res.filled_qty > 0:
                            self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag="游资回封扫货", taker_agent_type="HOTMONEY")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
                            if len(self.book.asks) == 0:
                                seal_lots = max(12, int(base_lots * self.rng.uniform(1.5, 3.8)))
                                self.book.add_passive_mkt_order(Side.BUY, self.book.limit_up_cents, seal_lots * 100, "HOTMONEY")
                                self._prev_sealed_up = True
                                self.board_state = "RESEALED"
                                self._reseal_battle_ticks = 0
                                self._set_game_event("二次回封涨停!", "🔥 游资回封扫空卖盘，二次封死涨停板！分歧转一致！", ttl=20.0)
                    elif self.rng.random() < 0.18 and bb is not None:
                        dump_lots = max(2, int(base_lots * self.rng.uniform(0.4, 1.4)))
                        res = self.book.match_order(
                            Side.SELL, OrderType.LIMIT_IOC, max(self.book.limit_down_cents, bb - 1), dump_lots * 100,
                            owner="MKT", agent_type="PROFIT",
                        )
                        if res.filled_qty > 0:
                            self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="炸板分歧抛压", taker_agent_type="PROFIT")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        # Record live limit-up seal-depth momentum trace whenever stock has touched or is battling the board!
        if self.limit_up_touched or self.board_state != "NONE":
            self._record_seal_trace_sample()

        # 4. Organic Whale Regime Transitions & Authentic A-Share Main-Force Tactical Playbooks!
        self.whale_regime_ticks -= 1
        if self.whale_regime_ticks <= 0:
            pref_reg = STAGE_TO_WHALE_REGIME.get(self.kline_campaign.stage, "RANGE_BATTLE")
            reg_choices = ["RANGE_BATTLE", "ACCUMULATE", "MARKUP", "SHAKEOUT", "DISTRIBUTE"]
            reg_weights = [0.22, 0.14, 0.14, 0.12, 0.13]
            if pref_reg in reg_choices:
                reg_weights[reg_choices.index(pref_reg)] += 0.45
            self.whale_regime = self.rng.choices(
                reg_choices,
                weights=reg_weights,
                k=1,
            )[0]
            self.whale_regime_ticks = self.rng.randint(28, 62)
            if self._game_event_ttl <= 0:
                self.market_regime = WHALE_REGIME_LABELS[self.whale_regime]

        # Organically launch authentic A-share main-force playbooks when idle in NORMAL continuous trading:
        # passive wall+iceberg plays (压单吸筹/托单派发) occur across all tiers, whereas active stop-hunt/fakeout
        # maneuvers (洗盘挖坑/诱多假突破) occur organically on small/micro/mid active names (or anytime via explicit trigger).
        if self._tactical_cooldown_ticks > 0:
            self._tactical_cooldown_ticks -= 1
        if (
            self.scenario == ScenarioType.NORMAL
            and self._tactical_play_type == "NONE"
            and self._tactical_cooldown_ticks <= 0
            and self._spoof_entry_id is None
            and self.ask_vacuum_sec <= 0
            and self.bid_vacuum_sec <= 0
            and self.rng.random() < 0.025
        ):
            # Suppress organic counter-trend tactical playbooks when empirical exchange tape is skewed
            # (without injecting extra plays during RANGE_BATTLE so negative-ACF1 tapes stay clean!)
            skew_a = self._live_buy_aggressor_anchor if self.volume_profile is not None else 0.0
            if self.whale_regime == "ACCUMULATE" and skew_a > -0.06:
                self.trigger_tactical_play("PRESS_ACCUMULATE", duration_ticks=self.rng.randint(10, 18), manual=False)
            elif self.whale_regime == "DISTRIBUTE" and skew_a < 0.06:
                self.trigger_tactical_play("SUPPORT_DISTRIBUTE", duration_ticks=self.rng.randint(10, 18), manual=False)
            elif self._cap_tier() in ("MICRO", "SMALL") and abs(skew_a) < 0.16:
                if self.whale_regime == "SHAKEOUT":
                    self.trigger_tactical_play("SHAKEOUT_STOP_HUNT", duration_ticks=self.rng.randint(10, 16), manual=False)
                elif self.whale_regime == "MARKUP" and self.rng.random() < 0.35:
                    self.trigger_tactical_play("BULL_TRAP_FAKEOUT", duration_ticks=self.rng.randint(10, 16), manual=False)

        # Execute active multi-phase main-force tactical playbook cleanly within finite float & zero-empty-book bounds
        if self.scenario == ScenarioType.NORMAL and self._tactical_play_type != "NONE" and self._tactical_play_ticks > 0:
            fills_out.extend(self._step_tactical_playbook(base_lots, ba, bb))

        return fills_out

    def trigger_tactical_play(self, play_type: str, duration_ticks: int = 18, manual: bool = True) -> None:
        """Activate an authentic A-share intraday main-force tactical playbook (压单吸筹/托单派发/洗盘挖坑/诱多假突破)."""
        if self._tactical_iceberg_id:
            self.book.cancel_entry(self._tactical_iceberg_id)
            self._tactical_iceberg_id = None
        if play_type == "NONE" or play_type not in TACTICAL_PLAY_LABELS:
            self._tactical_play_type = "NONE"
            self._tactical_play_ticks = 0
            self._tactical_play_total = 0
            self._tactical_phase = "IDLE"
            self._tactical_manual = False
            return

        dur = max(4, min(60, int(duration_ticks)))
        self._tactical_play_type = play_type
        self._tactical_play_ticks = dur
        self._tactical_play_total = dur
        self._tactical_manual = bool(manual)
        self._tactical_anchor_cents = self.last_price_cents
        ba = self.book.best_ask_cents()
        bb = self.book.best_bid_cents()
        base_lots = max(1, self._base_level_lots())
        p_step = 2 if from_cents(self.last_price_cents) >= 500.0 else 1

        if play_type == "PRESS_ACCUMULATE":
            self.whale_regime = "ACCUMULATE"
            self._tactical_phase = "WALL_AND_ICEBERG"
            if ba is not None and self.ask_vacuum_sec <= 0 and self.ask_float_budget_shares > self.book.total_mkt_volume(Side.SELL) + base_lots * 100:
                sp_p = min(self.book.limit_up_cents, ba + self.rng.randint(1, 2) * p_step)
                _org_live = (not manual and self._live_book_valid_samples >= 1)
                sp_lots = max(2 if _org_live else 3, int(base_lots * self.rng.uniform(0.55 if _org_live else 1.6, 1.05 if _org_live else 2.8)))
                if self._spoof_entry_id:
                    self.book.cancel_entry(self._spoof_entry_id)
                self._spoof_entry_id = self.book.add_passive_mkt_order(Side.SELL, sp_p, sp_lots * 100, agent_type="WHALE")
                self._spoof_ttl = max(4, dur - 2)
            if bb is not None and self.bid_vacuum_sec <= 0:
                ice_disp = max(100, int(max(1, base_lots * 0.28)) * 100)
                self._tactical_iceberg_id = self.book.add_passive_mkt_order(
                    Side.BUY, bb, ice_disp * 4, agent_type="INST_ICE", display_qty=ice_disp
                )
            ev_s = f"{self.sim_time_str} 压单吸筹启动：上方挂压单墙压价 + 买一部署机构暗盘冰山低吸"
            self._tactical_events.appendleft(ev_s)
            self._set_game_event("主力压单吸筹", f"🧊 {ev_s}", ttl=12.0)

        elif play_type == "SUPPORT_DISTRIBUTE":
            self.whale_regime = "DISTRIBUTE"
            self._tactical_phase = "WALL_AND_ICEBERG"
            if bb is not None and self.bid_vacuum_sec <= 0 and self.bid_float_budget_shares > self.book.total_mkt_volume(Side.BUY) + base_lots * 100:
                sp_p = max(self.book.limit_down_cents, bb - self.rng.randint(1, 2) * p_step)
                _org_live_sd = (not manual and self._live_book_valid_samples >= 1)
                sp_lots = max(2 if _org_live_sd else 3, int(base_lots * self.rng.uniform(0.55 if _org_live_sd else 1.6, 1.05 if _org_live_sd else 2.8)))
                if self._spoof_entry_id:
                    self.book.cancel_entry(self._spoof_entry_id)
                self._spoof_entry_id = self.book.add_passive_mkt_order(Side.BUY, sp_p, sp_lots * 100, agent_type="WHALE")
                self._spoof_ttl = max(4, dur - 2)
            if ba is not None and self.ask_vacuum_sec <= 0 and (manual or self.ask_float_budget_shares > self.book.total_mkt_volume(Side.SELL) + 300):
                ice_disp = max(100, int(max(1, base_lots * 0.28)) * 100)
                self._tactical_iceberg_id = self.book.add_passive_mkt_order(
                    Side.SELL, ba, ice_disp * 4, agent_type="INST_ICE", display_qty=ice_disp
                )
            ev_s = f"{self.sim_time_str} 托单派发启动：下方挂假托单稳军心 + 卖一部署隐蔽冰山暗中出货"
            self._tactical_events.appendleft(ev_s)
            self._set_game_event("主力托单派发", f"🎭 {ev_s}", ttl=12.0)

        elif play_type == "SHAKEOUT_STOP_HUNT":
            self.whale_regime = "SHAKEOUT"
            self._tactical_phase = "WASH_DOWN"
            ev_s = f"{self.sim_time_str} 洗盘挖坑启动：主力借筹码支撑区急速下杀清浮筹"
            self._tactical_events.appendleft(ev_s)
            self._set_game_event("主力洗盘挖坑", f"🌊 {ev_s}", ttl=12.0)

        elif play_type == "BULL_TRAP_FAKEOUT":
            self.whale_regime = "MARKUP"
            self._tactical_phase = "BAIT_BREAKOUT"
            if bb is not None and self.bid_vacuum_sec <= 0:
                sp_p = max(self.book.limit_down_cents, bb - p_step)
                _org_live_bt = (not manual and self._live_book_valid_samples >= 1)
                sp_lots = max(2 if _org_live_bt else 3, int(base_lots * self.rng.uniform(0.50 if _org_live_bt else 1.5, 0.90 if _org_live_bt else 2.5)))
                if self._spoof_entry_id:
                    self.book.cancel_entry(self._spoof_entry_id)
                self._spoof_entry_id = self.book.add_passive_mkt_order(Side.BUY, sp_p, sp_lots * 100, agent_type="WHALE")
                self._spoof_ttl = max(3, dur // 2)
            ev_s = f"{self.sim_time_str} 诱多试盘启动：小资金拉升点火+下方托单诱导散户追高"
            self._tactical_events.appendleft(ev_s)
            self._set_game_event("游资诱多试盘", f"🪤 {ev_s}", ttl=12.0)

    def _step_tactical_playbook(
        self,
        base_lots: int,
        ba: Optional[int],
        bb: Optional[int],
    ) -> list[tuple[str, float, int, str]]:
        """Step the active multi-phase A-share main-force tactical playbook safely (zero empty-book risk)."""
        fills_out: list[tuple[str, float, int, str]] = []
        self._tactical_play_ticks = max(0, self._tactical_play_ticks - 1)
        half = max(2, self._tactical_play_total // 2)
        p_step = 2 if from_cents(self.last_price_cents) >= 500.0 else 1
        # Scale organic tactical aggressive print probability proportionally to real live trade cadence
        # (and suppress counter-skew organic bursts) so quiet stocks keep authentic empirical tape balance!
        is_org_vp = (not self._tactical_manual) and (self.volume_profile is not None)
        tac_p_scale = (
            max(0.18, min(0.85, (self._raw_live_trades_per_min or 18.0) / 36.0))
            if is_org_vp
            else 1.0
        )
        allow_buy_tac = (not is_org_vp) or (self._live_buy_aggressor_anchor > -0.20)
        allow_sell_tac = (not is_org_vp) or (self._live_buy_aggressor_anchor < 0.20)

        def _safe_clip(side: Side, agent_tag: str = "INST", mult: float = 1.0) -> int:
            book_map = self.book.asks if side == Side.BUY else self.book.bids
            vis = sum(lv.visible_total_qty for lv in list(book_map.values())[:5])
            if vis < 200:
                return 0
            # Size tactical active sweeps from empirical trade-size distribution (NOT raw L1 wall depth!),
            # so giant resting walls on ¥1 low-price stocks (ST易购/ST华谊) never print fake 5,000-lot sweeps!
            raw_lots = max(1, int(round(self._sample_heavy_tail_lots(agent_tag, is_aggressive=True) * mult)))
            cap_q = max(100, int(vis * 0.35) // 100 * 100)
            return min(max(100, raw_lots * 100), cap_q)

        if self._tactical_play_type == "PRESS_ACCUMULATE":
            # Subtle value-aligned institutional absorption at Ask1 (never fighting macro fair value!) while Bid1 iceberg absorbs dips
            if allow_buy_tac and ba is not None and ba <= self.fair_value + p_step and self.rng.random() < (0.28 * tac_p_scale):
                q = _safe_clip(Side.BUY, "INST", mult=0.85)
                if q >= 100:
                    res = self.book.match_order(Side.BUY, OrderType.LIMIT_IOC, ba, q, owner="MKT", agent_type="INST_ICE")
                    if res.filled_qty > 0:
                        self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag=None, taker_agent_type="INST_ICE")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        elif self._tactical_play_type == "SUPPORT_DISTRIBUTE":
            # Stealth value-aligned institutional selling into Bid1 while fake Bid2/Bid3 wall reassures retail
            if allow_sell_tac and bb is not None and bb >= self.fair_value - p_step and self.rng.random() < (0.28 * tac_p_scale):
                q = _safe_clip(Side.SELL, "WHALE", mult=0.85)
                if q >= 100:
                    res = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, bb, q, owner="MKT", agent_type="WHALE")
                    if res.filled_qty > 0:
                        self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                        self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag=None, taker_agent_type="WHALE")
                        for f in res.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        elif self._tactical_play_type == "SHAKEOUT_STOP_HUNT":
            if self._tactical_play_ticks > half:
                self._tactical_phase = "WASH_DOWN"
                # Controlled stop-hunt dip toward chip support (max 3 ticks below anchor)
                floor_c = max(self.book.limit_down_cents, self._tactical_anchor_cents - 3 * p_step)
                if allow_sell_tac and bb is not None and bb > floor_c and self.rng.random() < (0.45 * tac_p_scale):
                    q = _safe_clip(Side.SELL, "WHALE", mult=1.1)
                    if q >= 100:
                        res = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, max(floor_c, bb - p_step), q, owner="MKT", agent_type="WHALE")
                        if res.filled_qty > 0:
                            self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="洗盘下杀", taker_agent_type="WHALE")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            else:
                if self._tactical_phase != "ABSORB_RECLAIM":
                    self._tactical_phase = "ABSORB_RECLAIM"
                    if bb is not None and self.bid_vacuum_sec <= 0:
                        ice_disp = max(100, int(max(1, base_lots * 0.25)) * 100)
                        self._tactical_iceberg_id = self.book.add_passive_mkt_order(
                            Side.BUY, bb, ice_disp * 3, agent_type="INST_ICE", display_qty=ice_disp
                        )
                    self._tactical_events.appendleft(f"{self.sim_time_str} 洗盘转低吸：筹码区承接涌现，主力反手回收浮筹")
                # Gently nudge fair value upward during reclaim without overriding market-wide PCA macro moves
                if self.fair_value < float(self._tactical_anchor_cents):
                    self.fair_value = min(float(self.book.limit_up_cents), self.fair_value + 0.35 * p_step)
                if allow_buy_tac and ba is not None and ba <= self._tactical_anchor_cents + p_step and self.rng.random() < (0.45 * tac_p_scale):
                    q = _safe_clip(Side.BUY, "INST", mult=1.1)
                    if q >= 100:
                        res = self.book.match_order(Side.BUY, OrderType.LIMIT_IOC, min(self.book.limit_up_cents, ba + p_step), q, owner="MKT", agent_type="INST")
                        if res.filled_qty > 0:
                            self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag="洗盘低吸回拉", taker_agent_type="INST")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        elif self._tactical_play_type == "BULL_TRAP_FAKEOUT":
            if self._tactical_play_ticks > half:
                self._tactical_phase = "BAIT_BREAKOUT"
                ceil_c = min(self.book.limit_up_cents, self._tactical_anchor_cents + 3 * p_step)
                if allow_buy_tac and ba is not None and ba < ceil_c and self.rng.random() < (0.45 * tac_p_scale):
                    q = _safe_clip(Side.BUY, "HOTMONEY", mult=1.0)
                    if q >= 100:
                        res = self.book.match_order(Side.BUY, OrderType.LIMIT_IOC, min(ceil_c, ba + p_step), q, owner="MKT", agent_type="HOTMONEY")
                        if res.filled_qty > 0:
                            self.ask_float_budget_shares = max(0, self.ask_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.BUY, res, involves_user=False, event_tag="诱多点火", taker_agent_type="HOTMONEY")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            else:
                if self._tactical_phase != "PULL_AND_UNLOAD":
                    self._tactical_phase = "PULL_AND_UNLOAD"
                    if self._spoof_entry_id:
                        self.book.cancel_entry(self._spoof_entry_id)
                        self._spoof_entry_id = None
                    ev_u = f"{self.sim_time_str} 假突破翻空：主力撤掉买托单并反手向追高盘派发！"
                    self._tactical_events.appendleft(ev_u)
                    self._set_game_event("诱多反手派发!", f"🪤 {ev_u}", ttl=12.0)
                if allow_sell_tac and bb is not None and self.rng.random() < (0.48 * tac_p_scale):
                    q = _safe_clip(Side.SELL, "WHALE", mult=1.1)
                    if q >= 100:
                        res = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, max(self.book.limit_down_cents, bb - p_step), q, owner="MKT", agent_type="WHALE")
                        if res.filled_qty > 0:
                            self.bid_float_budget_shares = max(0, self.bid_float_budget_shares - res.filled_qty)
                            self._record_trade_prints(Side.SELL, res, involves_user=False, event_tag="诱多反手砸盘", taker_agent_type="WHALE")
                            for f in res.fills:
                                if f.maker_owner == "USER" and f.maker_user_order_id:
                                    fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        if self._tactical_play_ticks <= 0:
            if self._tactical_iceberg_id:
                self.book.cancel_entry(self._tactical_iceberg_id)
                self._tactical_iceberg_id = None
            self._tactical_play_type = "NONE"
            self._tactical_phase = "IDLE"
            self._tactical_manual = False
            self._tactical_cooldown_ticks = 18
        return fills_out

    def get_orderflow_tactical_state(self) -> dict[str, Any]:
        """Compute live Orderflow-vs-Price CVD Divergence, Iceberg presence, Spoof-wall telemetry & active main-force tactical play."""
        win = list(self._cvd_window)
        n_w = len(win)
        cvd_net = sum(s for _, s, _ in win)
        gross_rmb = sum(abs(s) for _, s, _ in win)
        cvd_ratio = (cvd_net / gross_rmb) if gross_rmb > 0 else 0.0
        inst_cvd = sum(s for _, s, b in win if b == "INST")
        retail_cvd = sum(s for _, s, b in win if b == "RETAIL")
        if n_w >= 2 and win[0][0] > 0:
            px_chg_bps = ((win[-1][0] - win[0][0]) / win[0][0]) * 10_000.0
        else:
            px_chg_bps = 0.0

        # Live scan of book entries for active spoof wall & hidden institutional iceberg depth
        spoof_active = False
        spoof_side: Optional[str] = None
        spoof_lots = 0
        if self._spoof_entry_id and self._spoof_entry_id in self.book.entries:
            se = self.book.entries[self._spoof_entry_id]
            if se.remaining_qty > 0:
                spoof_active = True
                spoof_side = se.side.value
                spoof_lots = se.remaining_qty // 100

        buy_hid, sell_hid = 0, 0
        buy_tot, sell_tot = 0, 0
        for e in self.book.entries.values():
            if e.hidden_qty > 0 or e.agent_type == "INST_ICE":
                if e.side == Side.BUY:
                    buy_hid += e.hidden_qty
                    buy_tot += e.remaining_qty
                else:
                    sell_hid += e.hidden_qty
                    sell_tot += e.remaining_qty
        tac_ice_entry = (
            self.book.entries.get(self._tactical_iceberg_id)
            if self._tactical_iceberg_id
            else None
        )
        if tac_ice_entry is not None and tac_ice_entry.remaining_qty > 0 and tac_ice_entry.hidden_qty > 0:
            ice_side: Optional[str] = tac_ice_entry.side.value
            if ice_side == "BUY":
                ice_hid_lots = max(1, buy_hid // 100)
                ice_ratio = round(buy_hid / max(1, buy_tot), 3)
            else:
                ice_hid_lots = max(1, sell_hid // 100)
                ice_ratio = round(sell_hid / max(1, sell_tot), 3)
        elif buy_hid > sell_hid and buy_hid > 0:
            ice_side = "BUY"
            ice_hid_lots = buy_hid // 100
            ice_ratio = round(buy_hid / max(1, buy_tot), 3)
        elif sell_hid > 0:
            ice_side = "SELL"
            ice_hid_lots = sell_hid // 100
            ice_ratio = round(sell_hid / max(1, sell_tot), 3)
        else:
            ice_side = None
            ice_hid_lots = 0
            ice_ratio = 0.0

        # Orderflow-vs-Price CVD Divergence Classification (active structural iceberg/wall play takes precedence over stale tape!)
        div_type = "NEUTRAL"
        div_str = 0.0
        if self._tactical_play_type == "PRESS_ACCUMULATE" and (ice_side == "BUY" or cvd_ratio > 0.05):
            div_type = "BULLISH_ABSORPTION"
            div_str = min(100.0, round(abs(cvd_ratio) * 70.0 + min(30.0, abs(min(0.0, px_chg_bps)) * 0.8) + (25.0 if ice_side == "BUY" else 0.0), 1))
        elif self._tactical_play_type in ("SUPPORT_DISTRIBUTE", "BULL_TRAP_FAKEOUT") and (ice_side == "SELL" or cvd_ratio < -0.05):
            div_type = "BEARISH_DISTRIBUTION"
            div_str = min(100.0, round(abs(cvd_ratio) * 70.0 + min(30.0, max(0.0, px_chg_bps) * 0.8) + (25.0 if ice_side == "SELL" else 0.0), 1))
        elif px_chg_bps <= -6.0 and (cvd_ratio >= 0.16 or inst_cvd > 0):
            div_type = "BULLISH_ABSORPTION"
            div_str = min(100.0, round(abs(cvd_ratio) * 70.0 + min(30.0, abs(min(0.0, px_chg_bps)) * 0.8) + (25.0 if ice_side == "BUY" else 0.0), 1))
        elif px_chg_bps >= 6.0 and (cvd_ratio <= -0.16 or inst_cvd < 0):
            div_type = "BEARISH_DISTRIBUTION"
            div_str = min(100.0, round(abs(cvd_ratio) * 70.0 + min(30.0, max(0.0, px_chg_bps) * 0.8) + (25.0 if ice_side == "SELL" else 0.0), 1))
        elif px_chg_bps >= 8.0 and cvd_ratio >= 0.15:
            div_type = "ALIGNED_BULL"
            div_str = min(100.0, round(cvd_ratio * 85.0, 1))
        elif px_chg_bps <= -8.0 and cvd_ratio <= -0.15:
            div_type = "ALIGNED_BEAR"
            div_str = min(100.0, round(abs(cvd_ratio) * 85.0, 1))

        play_cn = TACTICAL_PLAY_LABELS.get(self._tactical_play_type, "常规多空均衡")
        div_cn_map = {
            "BULLISH_ABSORPTION": "底背离吸筹(价压量吸)",
            "BEARISH_DISTRIBUTION": "顶背离派发(价托量出)",
            "ALIGNED_BULL": "量价齐升(多头共振)",
            "ALIGNED_BEAR": "量价齐跌(空头主导)",
            "NEUTRAL": "量价均衡(无显著背离)",
        }
        diag = (
            f"当前战术：{play_cn}（阶段 {self._tactical_phase}）；"
            f"量价关系：{div_cn_map[div_type]}（近{n_w}笔CVD净额 ¥{cvd_net / 1e4:+.1f}万，价格变化 {px_chg_bps:+.1f}bp）；"
            + (f"检测到{spoof_side}侧异常大单墙 {spoof_lots}手；" if spoof_active else "")
            + (f"检测到{ice_side}侧隐藏冰山单 {ice_hid_lots}手。" if ice_side else "盘口无显著冰山隐藏单。")
        )
        return {
            "timestamp": time.time(),
            "symbol": self.meta.symbol,
            "name": self.meta.name,
            "sim_time_str": self.sim_time_str,
            "last_price": from_cents(self.last_price_cents),
            "whale_regime": self.whale_regime,
            "market_regime": self.market_regime,
            "active_tactical_play": self._tactical_play_type,
            "tactical_play_cn": play_cn,
            "tactical_phase": self._tactical_phase,
            "tactical_ticks_left": self._tactical_play_ticks,
            "cvd_window_prints": n_w,
            "cvd_net_rmb": round(cvd_net, 2),
            "cvd_ratio": round(cvd_ratio, 4),
            "inst_cvd_rmb": round(inst_cvd, 2),
            "retail_cvd_rmb": round(retail_cvd, 2),
            "price_change_bps": round(px_chg_bps, 2),
            "cvd_divergence": div_type,
            "divergence_strength": div_str,
            "spoof_wall_active": spoof_active,
            "spoof_wall_side": spoof_side,
            "spoof_wall_lots": spoof_lots,
            "iceberg_active_side": ice_side,
            "iceberg_hidden_lots": ice_hid_lots,
            "iceberg_hidden_ratio": ice_ratio,
            "chip_support_strength": round(self.chip_support_strength, 3),
            "overhead_chip_pressure": round(self.overhead_chip_pressure, 3),
            "recent_tactical_events": list(self._tactical_events),
            "diagnosis": diag,
        }

    def _auction_stage_and_ramp(self, phase: SessionPhase) -> tuple[str, float]:
        """Return Chinese A-share call-auction sub-stage label and empirical order-arrival ramp multiplier."""
        h, m, sec = self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second
        if phase == SessionPhase.OPEN_AUCTION_CANCEL:
            if m == 19:
                return "09:19撤单锁前博弈", 1.8 if sec >= 20 else 1.45
            return "早盘试盘可撤单(09:15-09:20)", 1.0
        if phase == SessionPhase.OPEN_AUCTION_LOCKED:
            if m >= 24:
                return "09:24尾分钟机构抢筹冲刺", 4.2
            if m == 23:
                return "09:23真金白银放量期", 2.2
            return "不可撤单真实博弈(09:20-09:25)", 1.15
        if phase == SessionPhase.CLOSE_AUCTION_LOCKED:
            if m >= 59 and sec >= 30:
                return "14:59尾盘ETF基准撮合冲刺", 4.0
            if m >= 59:
                return "14:59尾盘收盘价博弈", 2.8
            if m == 58:
                return "尾盘竞价放量期(14:58)", 2.0
            return "尾盘三分钟集合竞价(14:57-15:00)", 1.25
        return "", 1.0

    def _pull_auction_spoof_wall(self) -> int:
        """Cancel all pre-09:20 HotMoney test-wall orders immediately before the no-cancel lock."""
        pulled_lots = 0
        for eid in self._auction_spoof_ids:
            ent = self.book.cancel_entry(eid)
            if ent is not None and ent.remaining_qty > 0:
                pulled_lots += ent.remaining_qty // 100
        self._auction_spoof_ids.clear()
        if pulled_lots > 0:
            self._auction_spoof_pulled = True
            self._auction_spoof_lots = pulled_lots
            side_cn = "假涨停托单" if self._auction_spoof_dir >= 0 else "假跌停压单"
            msg = f"🎭 09:19撤单锁前闪撤！主力瞬间撤掉 {pulled_lots}手{side_cn}，虚拟匹配价回落至真实均衡位！"
            self._set_game_event("09:19撤单锁前撤假单!", msg, ttl=22.0)
            self._emit_radar_event(
                "RAPID_DIVE" if self._auction_spoof_dir >= 0 else "ROCKET_LAUNCH",
                "竞价撤假封单",
                "BEAR" if self._auction_spoof_dir >= 0 else "BULL",
                msg,
                cooldown_sec=0.0,
            )
            self._record_auction_trace(SessionPhase.OPEN_AUCTION_CANCEL, force=True)
        return pulled_lots

    def _price_limit_magnet_state(self) -> tuple[str, float, float]:
        """
        Authentic Chinese A-Share Price-Limit Magnet Effect (涨跌停磁吸效应):
        Within 1.5% of a 10% limit (2.4% of 20% limit / 0.8% of 5% limit), fear of getting locked out
        accelerates order flow toward the price limit!
        Returns (magnet_zone, distance_to_limit_pct, signed_intensity in [-1, +1]).
        """
        pc = max(0.01, float(self.meta.prev_close))
        lp = from_cents(self.last_price_cents)
        lu = from_cents(self.book.limit_up_cents)
        ld = from_cents(self.book.limit_down_cents)
        lim = max(0.05, float(self.meta.limit_pct))
        band = 0.024 if lim >= 0.18 else (0.008 if lim <= 0.06 else 0.015)
        dist_up = max(0.0, (lu - lp) / pc)
        dist_dn = max(0.0, (lp - ld) / pc)
        if 0.0 < dist_up <= band and self.last_price_cents < self.book.limit_up_cents:
            inten = (1.0 - dist_up / band) ** 1.15
            return "LIMIT_UP_MAGNET", round(dist_up * 100.0, 2), round(inten, 4)
        if 0.0 < dist_dn <= band and self.last_price_cents > self.book.limit_down_cents:
            inten = (1.0 - dist_dn / band) ** 1.15
            return "LIMIT_DOWN_MAGNET", round(dist_dn * 100.0, 2), round(-inten, 4)
        return "NONE", round(min(dist_up, dist_dn) * 100.0, 2), 0.0

    def _step_call_auction(self, phase: SessionPhase) -> list[tuple[str, float, int, str]]:
        base_lots = self._base_level_lots()
        eq = int(round(self.fair_value))
        self.fair_value = max(
            float(self.book.limit_down_cents),
            min(float(self.book.limit_up_cents), self.fair_value * (1.0 + self.rng.gauss(0.0, self.sec_vol * 0.9))),
        )
        _lbl, ramp_mult = self._auction_stage_and_ramp(phase)
        h, m, sec = self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second

        # 1. Authentic 09:15-09:19:50 Test-Wall Spoof & Pre-09:20 Instant Pull (早盘假封板试盘与09:19闪撤!)
        if phase == SessionPhase.OPEN_AUCTION_CANCEL:
            if (
                self._auction_spoof_planned
                and not self._auction_spoof_ids
                and not self._auction_spoof_pulled
                and (m >= 16 or (m == 15 and sec >= 16))
                and m < 19
            ):
                self._mount_auction_spoof_wall()
                self._record_auction_trace(phase, force=True)
            elif m == 19 and sec >= self._auction_pull_sec and self._auction_spoof_ids:
                self._pull_auction_spoof_wall()
        elif self._auction_spoof_ids:
            # Safety cleanup if clock crossed 09:20:00
            self._pull_auction_spoof_wall()

        if can_cancel_in_phase(phase):
            for side, book in ((Side.BUY, self.book.bids), (Side.SELL, self.book.asks)):
                for p in list(book.keys())[:5]:
                    if self.rng.random() < 0.25:
                        lvl = book[p]
                        trim = max(100, int(lvl.total_qty * self.rng.uniform(0.1, 0.3)) // 100 * 100)
                        self.book.trim_mkt_liquidity(side, p, trim, prefer_front=False)

        # 2. Time-Profiled Commitment Ramp (09:24 final-minute institutional surge & 14:59 ETF benchmark closing rush!)
        n_orders = max(1, int(round(self.rng.randint(1, 3) * ramp_mult)))
        size_scale = 1.45 if ramp_mult >= 2.8 else (1.15 if ramp_mult >= 1.8 else 1.0)
        is_etf_close = (phase == SessionPhase.CLOSE_AUCTION_LOCKED and self._cap_tier() in ("MID", "MEGA"))
        is_moc_rush = (phase == SessionPhase.CLOSE_AUCTION_LOCKED and m >= 59 and sec >= 30)
        buy_p = 0.50
        if phase == SessionPhase.CLOSE_AUCTION_LOCKED:
            # Authentic 14:57-15:00 Closing Call Auction directional institutional rebalance & main-force closing-line defense
            if self._close_moc_dir == 0:
                if self.whale_regime in ("MARKUP", "ACCUMULATE"):
                    self._close_moc_dir = 1
                elif self.whale_regime in ("DISTRIBUTE", "SHAKEOUT"):
                    self._close_moc_dir = -1
                else:
                    self._close_moc_dir = 1 if (self.last_price_cents >= to_cents(self.meta.prev_close)) else -1
            if self._pre_close_auction_cents <= 0:
                self._pre_close_auction_cents = self.last_price_cents
            def_ma = self.kline_campaign.today_script.closing_defense_ma
            if def_ma > 0 and from_cents(eq) < def_ma * 1.003:
                buy_p += 0.14
            elif self.whale_regime == "MARKUP":
                buy_p += 0.07
            elif self.whale_regime == "DISTRIBUTE":
                buy_p -= 0.08
            if is_moc_rush and is_etf_close:
                # Final 30s passive CSI300/STAR50 index ETF MOC rebalance wave
                buy_p += 0.11 * self._close_moc_dir
                size_scale *= 1.45
            buy_p = max(0.28, min(0.72, buy_p))

        for _ in range(min(14, n_orders)):
            side = Side.BUY if self.rng.random() < buy_p else Side.SELL
            offset = self.rng.randint(-3, 2) if side == Side.BUY else self.rng.randint(-2, 3)
            p = max(self.book.limit_down_cents, min(self.book.limit_up_cents, eq + offset))
            lots = max(1, int(base_lots * size_scale * (1.35 if is_etf_close else 1.0) * self.rng.uniform(0.25, 1.5)))
            self.book.add_passive_mkt_order(side, p, lots * 100, agent_type="INST", allow_cross=True)
        self._record_auction_trace(phase, force=False)
        return []

    def _execute_lunch_break_reopen(self, lunch_market_z: float = 0.0) -> list[tuple[str, float, int, str]]:
        """
        Authentic 11:30 -> 13:00 Chinese A-share Lunch-Break Repricing Event (午间休市90分钟消息/港股/A50映射跳空):
        - Empirical real A-share lunch gap averages ~15bp (3-16bp on blue chips, 30-80bp on active hot stocks).
        - Shifts fair value, settles any crossed USER resting orders cleanly as MAKER fills, re-centers MM depth,
          and prints a genuine `13:00:00` 午盘开盘 tick.
        """
        out: list[tuple[str, float, int, str]] = []
        am_close_c = self.last_price_cents
        am_close = from_cents(am_close_c)
        if am_close > 0 and (not self._sim_regime_bars or self._sim_regime_bars[-1][0] != "11:29"):
            self._sim_regime_bars.append(("11:29", am_close, float(self._bar_vol_lots)))

        self._lunch_reopen_count += 1
        # Keep sealed limit-up/limit-down locks intact across lunch unless broken naturally in PM
        if (len(self.book.asks) == 0 and am_close_c >= self.book.limit_up_cents) or (
            len(self.book.bids) == 0 and am_close_c <= self.book.limit_down_cents
        ):
            self._last_lunch_gap_bps = 0.0
            return out

        # 90-minute Chinese A-share lunch break (11:30 -> 13:00) absorbs ~4-5 minutes of equivalent continuous
        # news/HKEX/A50 repricing variance -> empirical mean |gap| ~16-24 bps (vs prior 1.05x producing ~5-10 bps).
        sig_gap = max(0.0012, self._sigma_1m_frac() * 2.15)
        z_gap = 0.45 * float(lunch_market_z) + 0.85 * self._student_t_unit()
        gap_frac = max(-0.024, min(0.024, z_gap * sig_gap))
        new_fv = max(
            float(self.book.limit_down_cents),
            min(float(self.book.limit_up_cents), float(am_close_c) * (1.0 + gap_frac)),
        )
        self.fair_value = new_fv
        target_c = int(round(new_fv))
        gap_bps = round(abs(math.log(max(1.0, float(target_c)) / max(1.0, float(am_close_c)))) * 10_000.0, 2)
        self._last_lunch_gap_bps = gap_bps

        if target_c != am_close_c:
            side = Side.BUY if target_c > am_close_c else Side.SELL
            asks, bids = self.book.get_levels(10)
            lvls = asks if side == Side.BUY else bids
            sweep_qty = sum(
                l.volume for l in lvls
                if (to_cents(l.price) <= target_c if side == Side.BUY else to_cents(l.price) >= target_c)
            )
            qty = max(100, min(max(200, self._base_level_lots() * 500), int(sweep_qty // 100 * 100)))
            if sweep_qty >= 100:
                res = self.book.match_order(
                    side=side,
                    order_type=OrderType.LIMIT_IOC,
                    limit_price_cents=target_c,
                    qty=qty,
                    owner="MKT",
                    agent_type="INST",
                )
                if res.filled_qty > 0:
                    self._record_trade_prints(side, res, involves_user=False, event_tag="午盘开盘", taker_agent_type="INST")
                    for f in res.fills:
                        if f.maker_owner == "USER" and f.maker_user_order_id:
                            out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            self.last_price_cents = target_c
            self.high_price_cents = max(self.high_price_cents, target_c)
            self.low_price_cents = min(self.low_price_cents, target_c)
            self._mm_recenter_to_fv = True
            self._replenish_mm_quotes(force_full=True)
            if gap_bps >= 35.0:
                d_str = "高开" if target_c > am_close_c else "低开"
                self._emit_radar_event(
                    "ROCKET_LAUNCH" if target_c > am_close_c else "RAPID_DIVE",
                    f"午盘{d_str}",
                    "BULL" if target_c > am_close_c else "BEAR",
                    f"🕛 午间消息重定价：13:00 午盘{d_str} {gap_bps:.0f}bp（¥{am_close:.2f} → ¥{from_cents(target_c):.2f}）",
                    amount_rmb=max(100, self._base_level_lots() * 100) * from_cents(target_c),
                    cooldown_sec=30.0,
                )
        return out

    def step(
        self,
        dt_sec: float = 0.5,
        sector_drift: float = 0.0,
        sector_attention_boost: float = 0.0,
        contagion_leader: str = "",
        common_z: float = 0.0,
        common_r2: float = 0.0,
    ) -> list[tuple[str, float, int, str]]:
        """
        Advance exchange clock & finite-float adversarial microstructure simulation by dt_sec trading seconds.
        Returns list of (user_order_id, fill_price, fill_qty, role) for MAKER or AUCTION fills.
        """
        self.sector_contagion_boost = round(max(0.0, min(26.0, float(sector_attention_boost))), 2)
        self.sector_contagion_source = contagion_leader
        fills_out: list[tuple[str, float, int, str]] = []

        prev_phase = self.session_phase
        clock_adv = max(1, int(round(dt_sec * 2.0)))
        self.sim_clock += timedelta(seconds=clock_adv)

        # 1) 09:25:00 -> Clear Opening Call Auction & jump to 09:30:00 continuous trading
        if prev_phase in (SessionPhase.OPEN_AUCTION_CANCEL, SessionPhase.OPEN_AUCTION_LOCKED) and self.session_phase == SessionPhase.PRE_OPEN_WAIT:
            clear = execute_call_auction_clear(self.book, to_cents(self.meta.prev_close), SessionPhase.OPEN_AUCTION_LOCKED)
            if clear.total_matched_shares > 0:
                self.last_price_cents = clear.clearing_price_cents
                self.open_price_cents = clear.clearing_price_cents
                self.high_price_cents = clear.clearing_price_cents
                self.low_price_cents = clear.clearing_price_cents
                self.fair_value = float(clear.clearing_price_cents)
                op_px = from_cents(clear.clearing_price_cents)
                amt = round(op_px * clear.total_matched_shares, 2)
                self.total_volume_shares += clear.total_matched_shares
                self.total_turnover = round(self.total_turnover + amt, 2)
                self._bar_vol_lots += clear.total_matched_shares // 100
                self._bar_turnover = round(self._bar_turnover + amt, 2)
                self._last_roll_close = op_px
                self._last_roll_date = self.sim_clock.strftime("%Y-%m-%d")
                if self.intraday:
                    self.intraday[0].price = op_px
                    self.intraday[0].avg_price = op_px
                    self.intraday[0].volume_lots = max(self.intraday[0].volume_lots, clear.total_matched_shares // 100)
                    self.intraday[0].turnover = round(max(self.intraday[0].turnover, amt), 2)
                if self.klines_1d:
                    self.klines_1d[-1].open = op_px
                if self._sim_daily_bars:
                    self._sim_daily_bars[-1].open = op_px
                self._update_current_bars()
                self.tick_seq += 1
                self.ticks.appendleft(
                    TickTrade(
                        seq=self.tick_seq,
                        symbol=self.meta.symbol,
                        time_str="09:25:00",
                        timestamp=time.time(),
                        price=from_cents(clear.clearing_price_cents),
                        quantity=clear.total_matched_shares,
                        lots=clear.total_matched_shares // 100,
                        side="N",
                        is_big=True,
                        involves_user=bool(clear.user_fills),
                        event_tag="开盘竞价",
                    )
                )
                for oid, fp, fq in clear.user_fills:
                    fills_out.append((oid, fp, fq, "AUCTION"))
            self.sim_clock = self.sim_clock.replace(hour=9, minute=30, second=0, microsecond=0)
            self._last_bar_minute = 30
            self._init_supply_budgets()
            self._replenish_mm_quotes(force_full=True)
            return fills_out

        # 2) 11:30:00 -> Authentic 90-minute Lunch-Break Repricing Gap -> 13:00:00 Afternoon Open!
        if self.session_phase == SessionPhase.LUNCH_BREAK:
            fills_out.extend(self._execute_lunch_break_reopen(lunch_market_z=common_z))
            self.sim_clock = self.sim_clock.replace(hour=13, minute=0, second=0, microsecond=0)
            self._last_bar_minute = 0
            self._roll_minute_bar()

        # 3) 14:57:00 -> Enter Closing Call Auction
        if prev_phase == SessionPhase.CONTINUOUS_PM and self.session_phase == SessionPhase.CLOSE_AUCTION_LOCKED:
            self._pre_close_auction_cents = self.last_price_cents
            self._close_moc_dir = 0
            self._seed_call_auction_book(center_cents=self.last_price_cents, is_open_auction=False)

        # 4) 15:00:00 -> Clear Closing Call Auction
        if prev_phase == SessionPhase.CLOSE_AUCTION_LOCKED and self.session_phase == SessionPhase.CLOSED:
            pre_c = self._pre_close_auction_cents if self._pre_close_auction_cents > 0 else self.last_price_cents
            clear = execute_call_auction_clear(self.book, self.last_price_cents, SessionPhase.CLOSE_AUCTION_LOCKED)
            if clear.total_matched_shares > 0:
                self.last_price_cents = clear.clearing_price_cents
                self.high_price_cents = max(self.high_price_cents, clear.clearing_price_cents)
                self.low_price_cents = min(self.low_price_cents, clear.clearing_price_cents)
                self.fair_value = float(clear.clearing_price_cents)
                cl_px = from_cents(clear.clearing_price_cents)
                amt = round(cl_px * clear.total_matched_shares, 2)
                lots_cl = clear.total_matched_shares // 100
                self.total_volume_shares += clear.total_matched_shares
                self.total_turnover = round(self.total_turnover + amt, 2)
                self._bar_vol_lots += lots_cl
                self._bar_turnover = round(self._bar_turnover + amt, 2)
                avg_cl = round_price(self.total_turnover / self.total_volume_shares) if self.total_volume_shares > 0 else cl_px
                if not self.intraday or self.intraday[-1].time_str != "15:00":
                    self.intraday.append(
                        IntradayPoint(time_str="15:00", price=cl_px, avg_price=avg_cl, volume_lots=lots_cl, turnover=amt)
                    )
                else:
                    self.intraday[-1].price = cl_px
                    self.intraday[-1].avg_price = avg_cl
                    self.intraday[-1].volume_lots += lots_cl
                    self.intraday[-1].turnover = round(self.intraday[-1].turnover + amt, 2)
                self._update_current_bars()
                self.tick_seq += 1
                self.ticks.appendleft(
                    TickTrade(
                        seq=self.tick_seq,
                        symbol=self.meta.symbol,
                        time_str="15:00:00",
                        timestamp=time.time(),
                        price=cl_px,
                        quantity=clear.total_matched_shares,
                        lots=lots_cl,
                        side="N",
                        is_big=True,
                        involves_user=bool(clear.user_fills),
                        event_tag="收盘竞价",
                    )
                )
                # Emit Closing Auction MOC anomaly radar alert if clearing price shifted >= 0.35% or volume spiked!
                pre_px = max(0.01, from_cents(pre_c))
                auc_shift_pct = ((cl_px - pre_px) / pre_px) * 100.0
                if abs(auc_shift_pct) >= 0.35 or amt >= max(500_000.0, self._effective_daily_turnover_rmb() * 0.01):
                    d_cn = "尾盘竞价抢筹" if auc_shift_pct >= 0 else "尾盘竞价砸盘"
                    self._emit_radar_event(
                        "ROCKET_LAUNCH" if auc_shift_pct >= 0 else "RAPID_DIVE",
                        d_cn,
                        "BULL" if auc_shift_pct >= 0 else "BEAR",
                        f"🏦 15:00 收盘集合竞价定盘 ¥{cl_px:.2f}（较14:57 {auc_shift_pct:+.2f}%），集中撮合 {lots_cl}手（¥{amt / 1e4:.1f}万）",
                        amount_rmb=amt,
                        cooldown_sec=0.0,
                    )
                for oid, fp, fq in clear.user_fills:
                    fills_out.append((oid, fp, fq, "AUCTION"))
            return fills_out

        cur_phase = self.session_phase
        if cur_phase == SessionPhase.CLOSED:
            return fills_out
        if cur_phase == SessionPhase.AFTER_HOURS_FIXED:
            # Authentic 15:05-15:30 fixed-price institutional matching strictly at 15:00 closing price for STAR & ChiNext!
            if supports_after_hours_fixed(self.meta.board):
                close_c = self.last_price_cents
                if close_c not in self.book.bids and close_c not in self.book.asks:
                    self._seed_after_hours_fixed_book()
                if self.rng.random() < 0.35:
                    ah_side = Side.BUY if self.rng.random() < 0.5 else Side.SELL
                    opp_b = self.book.asks if ah_side == Side.BUY else self.book.bids
                    if close_c in opp_b and opp_b[close_c].total_qty >= 100:
                        from backend.engine.orderbook import MatchFill

                        take_q = min(opp_b[close_c].total_qty, max(100, (self._base_level_lots() // 3) * 100))
                        lvl = opp_b[close_c]
                        ah_fills: list[MatchFill] = []
                        rem_ah = take_q
                        while rem_ah > 0 and lvl.queue:
                            mk = lvl.queue[0]
                            tk = min(rem_ah, mk.remaining_qty)
                            if tk <= 0:
                                lvl.queue.popleft()
                                continue
                            mk.remaining_qty = mk.remaining_qty - tk
                            ah_fills.append(
                                MatchFill(
                                    price_cents=close_c, quantity=tk, maker_entry_id=mk.entry_id,
                                    maker_owner=mk.owner, maker_user_order_id=mk.user_order_id, maker_agent_type=mk.agent_type,
                                )
                            )
                            if mk.owner == "USER" and mk.user_order_id:
                                fills_out.append((mk.user_order_id, from_cents(close_c), tk, "MAKER"))
                            rem_ah -= tk
                            if mk.remaining_qty <= 0:
                                lvl.queue.popleft()
                                self.book.entries.pop(mk.entry_id, None)
                        lvl.recompute_totals()
                        if lvl.total_qty <= 0:
                            opp_b.pop(close_c, None)
                        if ah_fills:
                            m_ah = MatchResult(fills=ah_fills, filled_qty=sum(x.quantity for x in ah_fills))
                            self._record_trade_prints(ah_side, m_ah, involves_user=False, event_tag="盘后定价成交", taker_agent_type="INST")
            return fills_out
        if is_call_auction_phase(cur_phase):
            return self._step_call_auction(cur_phase)

        # ==================== CONTINUOUS TRADING ADVERSARIAL STEP ====================
        if self.mm_shock_cooldown > 0:
            self.mm_shock_cooldown = max(0.0, self.mm_shock_cooldown - dt_sec)
        if self.ask_vacuum_sec > 0:
            self.ask_vacuum_sec = max(0.0, self.ask_vacuum_sec - dt_sec)
        if self.bid_vacuum_sec > 0:
            self.bid_vacuum_sec = max(0.0, self.bid_vacuum_sec - dt_sec)
        if self._game_event_ttl > 0:
            self._game_event_ttl = max(0.0, self._game_event_ttl - dt_sec)
            if self._game_event_ttl <= 0:
                self.market_regime = WHALE_REGIME_LABELS.get(self.whale_regime, "多空博弈")

        _decay_steps = max(1.0, float(clock_adv)) if self.scenario == ScenarioType.NORMAL else 1.0
        self._hawkes_intensity = max(1.0, 1.0 + (self._hawkes_intensity - 1.0) * (0.88 ** _decay_steps))
        self._ofi_score *= (0.86 ** _decay_steps)

        if self.scenario != ScenarioType.NORMAL:
            self.scenario_ticks_left -= 1
            if self.scenario_ticks_left <= 0:
                self.scenario = ScenarioType.NORMAL

        if self._inst_remaining_ticks <= 0:
            # Institutional TWAP/VWAP child-order waves last ~1.5-4.5 min on MID/MEGA stocks (vs <45s on retail-driven MICRO)
            is_inst_tier = self._cap_tier() in ("MID", "MEGA")
            if self.rng.random() < (0.055 if is_inst_tier else 0.03):
                self._inst_dir = self.rng.choice([-1, 1])
                self._inst_remaining_ticks = self.rng.randint(90, 260) if is_inst_tier else self.rng.randint(15, 40)
            else:
                self._inst_dir = 0
        else:
            self._inst_remaining_ticks = max(0, self._inst_remaining_ticks - int(clock_adv))

        # 1. Price-Elastic Float Updates, Small/Mid-Cap Visibility Discovery & Fair Value Evolution
        self._update_market_attention(dt_sec)
        self._update_price_elastic_float(dt_sec)
        ofi_micro_sig = self._update_cks_ofi_and_microprice()

        u_mult = self._stock_intraday_mult(self.sim_clock.hour, self.sim_clock.minute)
        # Directional drifts are expressed in units of this stock's own 1-minute sigma per elapsed SIM minute.
        # (They used to be fixed per-step constants -> ~3bp/min persistent trends on every stock, which produced
        # positive 1m return autocorrelation and unnaturally smooth trending lines vs real negative acf1.)
        sig_min = self._sigma_1m_frac()
        per_min = float(clock_adv) / 60.0
        regime_drift_sig = {
            "MARKUP": 0.10,
            "SHAKEOUT": -0.11,
            "DISTRIBUTE": -0.075,
            "ACCUMULATE": 0.035,
            "RANGE_BATTLE": 0.0,
        }.get(self.whale_regime, 0.0)
        # Cont-Kukanov-Stoikov L2 OFI/OBI short-horizon microprice feedback: genuine sustained bid-vs-ask pressure
        # imparts subtle mean-reverting short-horizon predictability (making Level-2 tape reading authentic, while
        # tiny 10-lot nibbles yield ~0.002 signal -> zero artificial book leverage!).
        ofi_drift = (
            ofi_micro_sig * 0.28 * sig_min * per_min
            if (self.scenario == ScenarioType.NORMAL and self.ask_vacuum_sec <= 0.0 and self.bid_vacuum_sec <= 0.0 and abs(ofi_micro_sig) > 0.05)
            else 0.0
        )
        _mag_zone, _mag_dist, mag_inten = self._price_limit_magnet_state()
        mag_drift = (
            mag_inten * 0.35 * sig_min * per_min
            if (self.scenario == ScenarioType.NORMAL and abs(mag_inten) > 0.0)
            else 0.0
        )
        # Multi-Day Main-Force K-Line Painting Steering (gentle intraday blueprint guidance + 14:25-14:57 MA defense!)
        camp_drift = 0.0
        camp_vol_scale = 1.0
        camp_close_def = False
        if self.scenario == ScenarioType.NORMAL and self.ask_vacuum_sec <= 0.0 and self.bid_vacuum_sec <= 0.0:
            camp_gap, camp_vol_scale, camp_close_def = self.kline_campaign.intraday_guidance(
                self.sim_clock.hour,
                self.sim_clock.minute,
                from_cents(self.last_price_cents),
                from_cents(self.open_price_cents),
            )
            max_cd = (0.38 if camp_close_def else 0.14) * sig_min * per_min
            raw_cd = camp_gap * (0.12 if camp_close_def else 0.03) * per_min
            camp_drift = max(-max_cd, min(max_cd, raw_cd))
            if camp_close_def and not self.kline_campaign.closing_defense_triggered:
                self.kline_campaign.closing_defense_triggered = True
                lbl_d = self.kline_campaign.today_script.closing_defense_label or "均线"
                ma_d = self.kline_campaign.today_script.closing_defense_ma
                self._set_game_event(
                    "尾盘画线护盘",
                    f"🎯 主力尾盘精准画线护盘！收盘前强守 {lbl_d} ¥{ma_d:.2f}，维护多日 K 线形态！",
                    ttl=18.0,
                )
        # Scale external sector_drift (live wind + contagion + shadow pull) properly by per_min and enforce martingale
        # drift bounds in NORMAL mode so external tailwind/drag NEVER creates +0.90 straight-line limit-down spirals!
        ext_drift_raw = float(sector_drift) * max(1.0, float(clock_adv))
        if self.scenario == ScenarioType.NORMAL:
            ext_cap = 0.22 * sig_min * per_min
            ext_drift = max(-ext_cap, min(ext_cap, ext_drift_raw * 0.25))
            base_dir_drift = (self._inst_dir * 0.06 + regime_drift_sig) * sig_min * per_min + ofi_drift + mag_drift + camp_drift + ext_drift
            tot_dir_cap = (0.55 if camp_close_def else 0.34) * sig_min * per_min
            base_dir_drift = max(-tot_dir_cap, min(tot_dir_cap, base_dir_drift))
            raw_mom = self.momentum * 0.28
            if self._live_facts and self.ask_vacuum_sec <= 0 and self.bid_vacuum_sec <= 0:
                mom_cap = 0.45 * sig_min * per_min
                raw_mom = max(-mom_cap, min(mom_cap, raw_mom))
            drift = raw_mom + base_dir_drift
        else:
            drift = self.momentum * 0.28 + (self._inst_dir * 0.07 + regime_drift_sig) * sig_min * per_min + ofi_drift + mag_drift + camp_drift + ext_drift_raw

        if self.scenario == ScenarioType.RALLY_LIMIT_UP:
            drift += 0.0042
        elif self.scenario == ScenarioType.CRASH_LIMIT_DOWN:
            drift -= 0.0042
        elif self.scenario == ScenarioType.BREAK_LIMIT:
            drift += self.momentum * 0.85

        # Note: Do NOT rubber-band fair_value back toward prev_close once price has genuinely broken out (>1.2%) or during vacuum!
        if self.scenario == ScenarioType.NORMAL and self.ask_vacuum_sec <= 0 and self.bid_vacuum_sec <= 0:
            anchor_cents = to_cents(self.meta.prev_close)
            dev_frac = abs(self.fair_value - anchor_cents) / max(1.0, anchor_cents)
            if dev_frac <= 0.012:
                drift += -0.000018 * ((self.fair_value - anchor_cents) / max(1.0, anchor_cents))

        _u_vol = self._stock_intraday_vol_mult(self.sim_clock.hour, self.sim_clock.minute)
        eff_vol = self.sec_vol * math.sqrt(max(0.2, dt_sec)) * _u_vol
        # Neutral-RMS warm-start on first step of live-calibrated engines so 09:30-09:45 opening U-curve
        # is never suppressed by a 15-minute cold-start log-vol trough (exp(-s^2) * exp(-(a*sv)^2) ~= 0.71x)!
        if self._live_facts and not self._sim_min_returns and self._vol_log_state == 0.0 and self._vol_burst_log == 0.0:
            self._vol_log_state = round(min(0.24, self._vol_of_vol * self._vol_of_vol * 0.70), 4)
            _sv_w = min(1.42, math.log(max(2.8, min(18.0, self._target_vol_p95_med))) / 1.645)
            self._vol_burst_log = round(min(0.45, _sv_w * 0.30), 4)
        # Clark (1973) Subordinated Information-Flow Clock: variance-preserving log-normal volatility coupling
        # scaled adaptively to this stock's measured empirical volume-|return| correlation (`emp_var`) so
        # low-coupling stocks never suffer synthetic kurtosis/Epps overshoot while high-coupling blue chips lock on!
        emp_var = max(0.0, min(0.75, float(self._live_facts.get("vol_absret_corr", 0.38)))) if self._live_facts else 0.38
        var_frac = min(1.0, emp_var / 0.60)
        if self._minute_activity_mult <= 0.0:
            act_vol_mult = 0.42
        else:
            _tr = max(2.8, min(18.0, self._target_vol_p95_med if self._live_facts else 5.0))
            _sv = min(1.42, math.log(_tr) / 1.645)
            _a_c = 0.08 + 0.24 * var_frac
            act_vol_mult = max(0.52, min(2.15, math.exp(_a_c * self._vol_burst_log - (_a_c * _sv) ** 2)))
        # Stochastic volatility (clustering) x closed-loop calibration x Epps-compensated variance-preserving multi-factor shock:
        # Discrete tick rounding & LOB bid-ask bounce attenuate realized 1m correlations by ~15-20% (Epps effect),
        # so boost latent factor share cleanly while preserving Var(total_z) == 1.0 identically!
        vol_mult = self._advance_vol_state(float(clock_adv))
        eps_idio = self._student_t_unit()
        if common_r2 > 0.0:
            raw_r2 = min(0.82, float(common_r2))
            # Compensate discrete tick rounding, LOB bounce & independent stock-level stochastic vol attenuation
            # while preserving Var(total_z) == 1.0 identically!
            eff_r2 = min(0.94, raw_r2 * 1.44)
            c_scale = math.sqrt(eff_r2 / max(1e-6, raw_r2))
            idio_w = math.sqrt(max(0.06, 1.0 - eff_r2))
            total_z = float(common_z) * c_scale + idio_w * eps_idio
        else:
            total_z = eps_idio
        shock = eff_vol * vol_mult * act_vol_mult * self._vol_calib_mult * total_z
        # Poisson news / order-flow jumps (2.6-3.8 sigma so rare info shocks genuinely register as fat-tail >4sigma
        # events & ignite realistic post-jump volatility clustering instead of vanishing under tick-level CLT!)
        jump_fired_dir = 0.0
        if (
            self.scenario == ScenarioType.NORMAL
            and self._jump_rate_per_min > 0
            and self.rng.random() < self._jump_rate_per_min * float(clock_adv) / 60.0
        ):
            up_p = 0.5 + 0.12 * self._inst_dir + max(-0.15, min(0.15, self.retail_fomo_sentiment * 0.2))
            j_dir = 1.0 if self.rng.random() < up_p else -1.0
            jump_fired_dir = j_dir
            live_j_pct = float(self._live_facts.get("jump_freq_pct", 1.0)) if self._live_facts else 1.5
            j_mult = (
                self.rng.uniform(1.85, 2.45) if (self._live_facts and live_j_pct < 1.5)
                else (self.rng.uniform(2.10, 2.85) if self._live_facts else self.rng.uniform(2.6, 3.8))
            )
            shock += j_dir * self._sigma_1m_frac() * j_mult
            self._vol_log_state = min(2.0, self._vol_log_state + 0.24)
            self._hawkes_intensity = min(3.6, self._hawkes_intensity + 0.65)
            # Authentic news-jump volume explosion: real jumps ignite immediate order-flow surge in that minute!
            self._minute_activity_mult = max(self._minute_activity_mult, round(self.rng.uniform(2.4, 4.0), 2))
            self._jump_count += 1
        if self._live_facts and self.scenario == ScenarioType.NORMAL:
            # Cap single-step innovation proportionally to 1m sigma (prevents unphysical Student-t x SV x jump
            # spikes that inflate >4sigma jump frequency to 6-8%, while keeping authentic 3-5 sigma fat tails!)
            step_cap = max(0.0042, min(0.038, self._sigma_1m_frac() * 2.95))
            shock = max(-step_cap, min(step_cap, shock))
        else:
            shock = max(-0.038, min(0.038, shock))
        self.fair_value *= (1.0 + drift + shock)
        self.fair_value = max(float(self.book.limit_down_cents), min(float(self.book.limit_up_cents), self.fair_value))
        self.momentum *= (0.89 ** _decay_steps)

        # 2. Run Strategic Adversarial Agents (Whale Ambush, HotMoney Resonance, Spoofs, Limit-Up Battles)
        fills_out.extend(self._informed_repricing())
        fills_out.extend(self._step_adversarial_agents())

        # 3. Realistic Market Order Cancellations (advancing user queue priority; faster churn at 09:30 open!)
        _reg_n, _dm, _sm, cancel_mult = intraday_book_regime(self.sim_clock.hour, self.sim_clock.minute)
        cancel_p = min(0.35, 0.20 * cancel_mult)
        for side, book in ((Side.BUY, self.book.bids), (Side.SELL, self.book.asks)):
            prices = self.book.sorted_bid_prices()[:5] if side == Side.BUY else self.book.sorted_ask_prices()[:5]
            for p in prices:
                if self.rng.random() < cancel_p:
                    lvl = book.get(p)
                    if lvl and lvl.visible_total_qty > 200:
                        cancel_qty = max(100, int(lvl.visible_total_qty * self.rng.uniform(0.06, 0.20)) // 100 * 100)
                        self.book.trim_mkt_liquidity(side, p, cancel_qty, prefer_front=(self.rng.random() < 0.45))
                        self._l2_quote_events += 1

        # 4. General Order Arrivals — Calibrated per-stock to REAL trades/min, Hawkes burstiness, Mixture-of-Distributions vol-volume link, Power-Law Minute Volume Bursts & Discovery!
        eff_tpm = max(1.2, self._calibrated_trades_per_min * self.retail_entry_rate_mult)
        eff_hawkes = min(3.2, 1.0 + (self._hawkes_intensity - 1.0) * self._hawkes_burst_scale)
        # Mixture-of-Distributions (Epps-Epps / Clark) x Power-Law Minute Activity Multiplier
        # Scale vol-volume exponent adaptively to this stock's measured empirical `vol_absret_corr` (`var_frac`).
        vol_act_exp = 0.28 + 0.54 * var_frac
        vol_activity_mult = max(0.68, min(2.15, vol_mult ** vol_act_exp))
        is_hi_px = from_cents(self.last_price_cents) >= 80.0
        has_cal_quantiles = self.volume_profile is not None and self._tick_lots_median > 0
        # When single-print sizes follow exact empirical quantiles (`disp_mult` clip_exp ~ 0.10), route ~88% of
        # minute-level power-law volume bursts through arrival frequency so `vol_p95_med_ratio` matches live 2.8-11x
        # cleanly while preserving exact single-print median & p90 lot quantiles (`TAPE >= 91`)!
        rate_exp = 0.88 if (is_hi_px or has_cal_quantiles) else 0.58
        burst_cap = 8.0 if has_cal_quantiles else (5.0 if is_hi_px else 3.2)
        burst_rate_mult = 0.0 if self._minute_activity_mult <= 0.0 else max(0.08, min(burst_cap, self._minute_activity_mult ** rate_exp))
        # Instantaneous & intra-minute information-arrival reaction (Epps-Epps / Karpoff 1987):
        # Mean-neutral at E[|W_t|] ~= 0.532 with slope proportional to empirical `vol_absret_corr`!
        shock_w = 0.20 + 0.32 * var_frac
        shock_arrival_mult = (1.0 - 0.798 * shock_w) + min(1.8, abs(total_z) * shock_w)
        min_disp_mult = 1.0
        if self._live_facts and self._last_roll_close > 0 and self.scenario == ScenarioType.NORMAL:
            _roll_c = to_cents(self._last_roll_close)
            _sig_1m = max(0.0005, self._sigma_1m_frac() * max(0.55, _u_vol))
            _z_min = abs(self.fair_value - _roll_c) / max(1.0, _roll_c * _sig_1m)
            k_disp = 0.08 + 0.52 * var_frac
            min_disp_mult = max(0.52, (1.0 - 0.532 * k_disp) + min(2.4, _z_min * k_disp))
        lam = (eff_tpm / 60.0) * float(clock_adv) * u_mult * eff_hawkes * vol_activity_mult * burst_rate_mult * shock_arrival_mult * min_disp_mult
        if jump_fired_dir != 0.0:
            # Instantaneous order-flow burst in the EXACT bar of the news/info jump (so late-minute jumps
            # never print silently without contemporaneous trading volume!)
            lam += max(4.0, min(14.0, eff_tpm * 0.32))
        # Gentle mean-reversion toward persistent live outer/inner buy-aggressor anchor (preserves authentic tape skew
        # instead of decaying to 50/50 within 5 minutes, while remaining responsive to fresh SIM order flow!)
        target_buy_bias = (0.92 if self.volume_profile is not None else 0.76) * self._live_buy_aggressor_anchor
        self._live_buy_aggressor_bias = round(
            0.985 * self._live_buy_aggressor_bias + 0.015 * target_buy_bias,
            4,
        )
        # Convert continuous arrival rate `lam` into exact integer event count (quiet cold micro-caps legitimately have 0-event ticks!)
        # Scale cap with clock_adv so 09:30-09:45 opening surge (2.8x) & p95 volume bursts on unwatched 3s-stepped stocks
        # are NEVER artificially clipped flat at 14 events!
        int_part = int(lam)
        frac_part = lam - int_part
        base_events = int_part + (1 if self.rng.random() < frac_part else 0)
        is_open_burst = bool(self._empirical_intraday_buckets) and self.sim_clock.hour == 9 and self.sim_clock.minute < 45
        max_step_events = min(78, max(18, int(24 * max(1, clock_adv)))) if is_open_burst else min(44, max(16, int(15 * max(1, clock_adv))))
        base_events = min(max_step_events, base_events)
        if self.scenario in (ScenarioType.RALLY_LIMIT_UP, ScenarioType.CRASH_LIMIT_DOWN, ScenarioType.BREAK_LIMIT):
            base_events = max(base_events, self.rng.randint(3, 6))

        # Dynamic retail agent share rises when stock gets discovered onto gainers/hot list!
        dyn_retail_prob = min(0.86, self._base_retail_share + max(0.0, self.attention_score - 25.0) * 0.0032)

        for _ in range(base_events):
            ba = self.book.best_ask_cents()
            bb = self.book.best_bid_cents()
            mid = ((ba + bb) / 2.0) if (ba is not None and bb is not None) else float(self.last_price_cents)

            rel_diff = (self.fair_value - mid) / max(0.65, mid * 0.00085)
            # Determine agent class & aggressiveness FIRST so Markov Lillo-Mike-Farmer sign streaks apply
            # cleanly to aggressive prints instead of getting burned down on passive quote placements!
            is_micro = self._cap_tier() == "MICRO"
            r_type = self.rng.random()
            if self.scenario in (ScenarioType.RALLY_LIMIT_UP, ScenarioType.CRASH_LIMIT_DOWN, ScenarioType.BREAK_LIMIT):
                agent_type = "HOTMONEY"
            elif r_type < dyn_retail_prob:
                agent_type = "RETAIL"
            elif r_type < min(0.95, dyn_retail_prob + (1.0 - dyn_retail_prob) * 0.72):
                agent_type = "INST"
            else:
                agent_type = "HOTMONEY"

            # High-attention FOMO retail chases aggressively more often (lifted from 0.35 -> up to 0.56!)
            retail_agg_p = 0.35 + max(0.0, self.retail_fomo_sentiment) * 0.21
            is_aggressive = self.rng.random() < (
                0.80 if self.scenario != ScenarioType.NORMAL else (retail_agg_p if agent_type == "RETAIL" else 0.46)
            )

            # Lillo-Mike-Farmer order-splitting sign persistence: real institutional/active flow arrives in same-side streaks,
            # breaking artificial Roll bid-ask ping-pong (negative lag-1 ACF)!
            tick_bps_cur = (0.01 / max(0.5, from_cents(self.last_price_cents))) * 10_000.0
            is_low_px_tick_bound = tick_bps_cur >= 35.0
            emp_acf = max(-0.15, self._live_sign_acf1)
            has_live_vp = self.volume_profile is not None
            sign_bias = 0.0
            if is_aggressive and not (has_live_vp and self.scenario == ScenarioType.NORMAL):
                pos_acf = max(0.0, emp_acf)
                if self._sign_streak_rem <= 0:
                    if is_low_px_tick_bound:
                        base_p_wave = 0.62
                    elif pos_acf < 0.05:
                        base_p_wave = pos_acf * 1.5
                    else:
                        base_p_wave = max(0.24, min(0.84, 0.18 + pos_acf * 2.15))
                    if self.rng.random() < base_p_wave:
                        base_up = 0.50 + max(-0.26, min(0.26, rel_diff * 0.22)) + self._inst_dir * 0.16 + self._live_buy_aggressor_bias * 0.85
                        self._sign_streak_dir = 1 if self.rng.random() < max(0.14, min(0.86, base_up)) else -1
                        theo_run = 1.0 / max(0.22, 0.50 * (1.0 - pos_acf))
                        raw_run = max(self._live_mean_sign_run, theo_run) * (1.30 if is_low_px_tick_bound else 1.0)
                        mean_run = max(1.6 if pos_acf < 0.05 else 2.2, min(7.0 if is_low_px_tick_bound else 5.0, raw_run))
                        self._sign_streak_rem = max(1, min(12 if is_low_px_tick_bound else 8, int(round(self.rng.expovariate(1.0 / max(0.8, mean_run - 0.6))))))
                    else:
                        self._sign_streak_dir = 0
                else:
                    self._sign_streak_rem -= 1
                if self._sign_streak_dir != 0 and abs(rel_diff) < 1.45:
                    if is_low_px_tick_bound:
                        bias_mag = max(0.22, min(0.36, 0.24 + pos_acf * 0.40))
                    elif pos_acf < 0.05:
                        bias_mag = max(0.04, min(0.14, 0.04 + pos_acf * 1.2))
                    else:
                        bias_mag = max(0.14, min(0.38, 0.14 + pos_acf * 0.85))
                    sign_bias = self._sign_streak_dir * bias_mag
                elif emp_acf < -0.02 and self._sim_trade_signs and abs(rel_diff) < 1.25:
                    sign_bias = -self._sim_trade_signs[-1] * min(0.18, abs(emp_acf) * 1.25)

            # Retail FOMO chase bias (+buy when spotted rallying, -sell panic when crashing) + historical chip-peak resistance/support + price-limit magnet + margin crowding feedback!
            fomo_bias = self.retail_fomo_sentiment * 0.22
            chip_bias = (self.chip_support_strength * 0.08) - (self.overhead_chip_pressure * 0.11)
            inst_flow_bias = self._inst_dir * (0.045 if has_live_vp else (0.08 if is_micro else (0.10 if emp_acf < 0.05 else 0.16)))
            mag_bias = mag_inten * 0.14 if self.scenario == ScenarioType.NORMAL else 0.0
            cur_chg_pct_m = ((from_cents(self.last_price_cents) - max(0.01, self.meta.prev_close)) / max(0.01, self.meta.prev_close)) * 100.0
            margin_bias = 0.0
            if self.scenario == ScenarioType.NORMAL:
                if self.margin_crowding_score >= 60.0 and cur_chg_pct_m <= -3.5:
                    # High margin-financing crowding + sharp drop -> leveraged long-liquidation unwind cascade (多杀多踩踏)
                    margin_bias = -min(0.11, 0.05 + (self.margin_crowding_score - 60.0) * 0.0015)
                    if not self._margin_unwind_active:
                        self._margin_unwind_active = True
                        self._hawkes_intensity = min(3.2, self._hawkes_intensity + 0.35)
                        self._emit_radar_event(
                            "RAPID_DIVE",
                            "融资盘踩踏",
                            "BEAR",
                            f"⚡ 融资拥挤度 {self.margin_crowding_score:.0f}/100 高位遇急跌 ({cur_chg_pct_m:.1f}%)，触发杠杆多杀多减仓踩踏！",
                            amount_rmb=max(100, self._base_level_lots() * 200) * from_cents(self.last_price_cents),
                            cooldown_sec=45.0,
                        )
                elif self._margin_net_buy_adv_pct >= 1.5 and cur_chg_pct_m >= 1.5:
                    margin_bias = min(0.06, 0.02 + self._margin_net_buy_adv_pct * 0.008)
                    self._margin_unwind_active = False
                elif cur_chg_pct_m > -2.0:
                    self._margin_unwind_active = False
            buy_anchor_corr = 0.0
            eff_fomo_chip = fomo_bias + chip_bias
            rel_diff_w = 0.19 if has_live_vp else 0.26
            if has_live_vp and self.scenario == ScenarioType.NORMAL and (len(self.ticks) >= 12 or len(self._sim_trade_signs) >= 12):
                # Closed-loop tape buy-aggressor stabilizer measured 1-to-1 on `self.ticks` (exact same B/(B+S) basis
                # as `get_tape_microstructure_stats()`, accounting for multi-level informed-repricing sell sweeps during
                # broad market selloffs so realized outer/inner ratio never drifts 10-18% below live exchange balance!).
                rec_ticks = list(self.ticks)[:120]
                tb_c = sum(1 for t in rec_ticks if t.side == "B")
                ts_c = sum(1 for t in rec_ticks if t.side == "S")
                if (tb_c + ts_c) >= 12:
                    realized_buy_frac = tb_c / float(tb_c + ts_c)
                else:
                    recent_s = list(self._sim_trade_signs)[-80:]
                    realized_buy_frac = sum(1 for s in recent_s if s > 0) / float(max(1, len(recent_s)))
                target_buy_frac = max(0.10, min(0.90, 0.50 + self._live_buy_aggressor_anchor))
                buy_err = target_buy_frac - realized_buy_frac
                buy_anchor_corr = max(-0.44, min(0.44, buy_err * 1.75))
                if (buy_err >= 0.05 and eff_fomo_chip < 0.0) or (buy_err <= -0.05 and eff_fomo_chip > 0.0):
                    eff_fomo_chip *= 0.25
                if (buy_err >= 0.05 and rel_diff < 0.0) or (buy_err <= -0.05 and rel_diff > 0.0):
                    rel_diff_w = 0.09
            buy_prob = 0.50 + max(-0.28, min(0.28, rel_diff * rel_diff_w)) + inst_flow_bias + eff_fomo_chip + sign_bias + mag_bias + margin_bias + self._live_buy_aggressor_bias * (0.85 if has_live_vp else 0.94) + buy_anchor_corr
            buy_prob = max(0.06 if has_live_vp else 0.08, min(0.94 if has_live_vp else 0.92, buy_prob))
            if has_live_vp and is_aggressive and self.scenario == ScenarioType.NORMAL and self._sim_trade_signs and abs(rel_diff) < 1.95:
                # Exact zero-bias Bernoulli-Markov lag-1 sign transition + gentle closed-loop lag-1 ACF1 stabilizer:
                # P(s_t=+1 | s_{t-1}=+1) = q + rho*(1-q), P(s_t=+1 | s_{t-1}=-1) = q - rho*q
                # Preserves stationary marginal buy ratio `q` identically while keeping sample buy-ratio variance bounded!
                rho_scale = 0.92 if emp_acf >= 0.0 else 1.15
                acf_corr = 0.0
                if len(self._sim_trade_signs) >= 24:
                    rec_s = list(self._sim_trade_signs)[-80:]
                    n_s = len(rec_s)
                    mean_s = sum(rec_s) / float(n_s)
                    var_s = sum((x - mean_s) ** 2 for x in rec_s)
                    if var_s > 1e-6:
                        cov_s = sum((rec_s[k] - mean_s) * (rec_s[k - 1] - mean_s) for k in range(1, n_s))
                        real_acf = cov_s / var_s
                        acf_corr = max(-0.26, min(0.26, (emp_acf - real_acf) * 0.66))
                rho_target = max(-0.38, min(0.46, emp_acf * rho_scale + acf_corr))
                if abs(rho_target) > 0.015:
                    if self._sim_trade_signs[-1] > 0:
                        buy_prob = buy_prob + rho_target * (1.0 - buy_prob)
                    else:
                        buy_prob = buy_prob - rho_target * buy_prob
                    buy_prob = max(0.06, min(0.94, buy_prob))
            if self.ask_vacuum_sec > 0:
                buy_prob = max(buy_prob, 0.82)  # Buyers dominate during ask vacuum; no fake sellers flooding in!
            elif self.bid_vacuum_sec > 0:
                buy_prob = min(buy_prob, 0.12)  # Sellers dominate during bid vacuum; no fake bottom-fishers bouncing price back!
            if self.scenario == ScenarioType.RALLY_LIMIT_UP:
                buy_prob = 0.94
            elif self.scenario == ScenarioType.CRASH_LIMIT_DOWN:
                buy_prob = 0.06
            elif self.scenario == ScenarioType.BREAK_LIMIT:
                buy_prob = 0.10 if self.last_price_cents >= self.book.limit_up_cents - 1 else 0.90

            side = Side.BUY if self.rng.random() < buy_prob else Side.SELL

            lots = self._sample_heavy_tail_lots(agent_type, is_aggressive=is_aggressive)
            if is_aggressive:
                # Volume-|return| + intraday U-curve + power-law minute-volume burst + multi-day campaign vol scaling.
                # When empirical Tencent tick quantiles are hydrated, keep per-print size multiplier mean-neutral (~1.0)
                # so U-curve surges come authentically from arrival frequency rather than inflating median lot size 2x!
                max_disp = 0.25 if self._cap_tier() in ("MICRO", "SMALL") else 1.4
                clip_exp = 0.35 if is_hi_px else 0.38
                burst_clip_mult = max(0.42, min(3.2, max(0.05, self._minute_activity_mult) ** clip_exp))
                if self._tick_lots_median > 0 and self.volume_profile is not None:
                    u_size_mult = max(0.92, min(1.06, u_mult ** 0.07))
                    camp_v_mult = max(0.92, min(1.08, max(0.3, camp_vol_scale) ** 0.08))
                    neutral_burst = max(0.82, min(1.20, burst_clip_mult ** 0.26))
                    disp_mult = min(1.25, (0.91 + min(0.14, abs(rel_diff) * 0.08)) * u_size_mult * neutral_burst * camp_v_mult)
                elif self._tick_lots_median > 0:
                    u_size_mult = max(0.86, min(1.16, u_mult ** 0.16))
                    camp_v_mult = max(0.85, min(1.22, max(0.3, camp_vol_scale) ** 0.20))
                    neutral_burst = max(0.70, min(1.55, burst_clip_mult ** 0.45))
                    disp_mult = (0.94 + min(0.28, abs(rel_diff) * 0.12)) * u_size_mult * neutral_burst * camp_v_mult
                else:
                    u_size_mult = max(0.78, min(1.55, u_mult ** 0.42))
                    camp_v_mult = max(0.75, min(1.45, max(0.3, camp_vol_scale) ** 0.35))
                    disp_mult = (1.0 + min(max_disp, abs(rel_diff) * 0.30) + max(0.0, (vol_mult - 1.0) * (0.15 if max_disp < 0.5 else 0.42))) * u_size_mult * burst_clip_mult * camp_v_mult
                lots = max(1, int(round(lots * disp_mult)))
            qty = lots * 100

            if is_aggressive:
                px_agg = from_cents(self.last_price_cents)
                agg_step = 2 if px_agg >= 500.0 else 1
                tick_bps_agg = (0.01 / max(0.5, px_agg)) * 10_000.0
                is_tight_agg = tick_bps_agg <= 3.0
                # Economic bps-bounded sweep depth (<= ~2.4bp across all price levels: 3-4 levels on Moutai/CATL, 2 on SMIC, 1 on ¥40 stocks!)
                # Never allow a single random print to sweep 6 levels and trigger a fake ±60bp informed-repricing boomerang!
                max_lvl_agg = max(1, min(4, int(2.4 / max(0.05, tick_bps_agg * agg_step))))
                ice_cross_sh = 0
                ice_cross_side: Optional[Side] = None
                ice_cross_price = 0
                if side == Side.BUY:
                    if ba is None:
                        continue  # Asks truly empty -> aggressive market buy cannot fabricate shares!
                    # During bid vacuum (post-crash panic), suppress random bargain buyers lifting price right back up!
                    if self.bid_vacuum_sec > 0 and self._user_bait_mode != "SQUEEZE_ASK" and self.rng.random() < 0.88:
                        continue
                    ref_p = ba
                    if is_tight_agg and max_lvl_agg >= 2:
                        eff_max_lvl = min(4, max_lvl_agg + 1) if (self._tick_lots_median > 0 and self._tick_lots_p90 >= 80 and tick_bps_agg <= 1.2 and qty > (self.book.asks[ba].visible_total_qty if ba in self.book.asks else 0)) else max_lvl_agg
                        agg_ticks = (
                            self.rng.randint(1, eff_max_lvl) * agg_step if agent_type == "HOTMONEY"
                            else (self.rng.randint(0, eff_max_lvl) * agg_step if agent_type in ("INST", "WHALE") else self.rng.randint(0, max(1, eff_max_lvl - 1)) * agg_step)
                        )
                    else:
                        agg_ticks = self.rng.randint(0, 1) if agent_type != "HOTMONEY" else self.rng.randint(1, 2 if tick_bps_agg <= 4.0 else 1)
                    if self.scenario == ScenarioType.RALLY_LIMIT_UP:
                        agg_ticks = self.rng.randint(2, 6) * agg_step
                    lim_p = min(self.book.limit_up_cents, ref_p + agg_ticks)
                    if self.scenario == ScenarioType.NORMAL and ba in self.book.asks:
                        vis_ask_tot = sum(lv.visible_total_qty for lv in list(self.book.asks.values())[:5])
                        if vis_ask_tot <= 200:
                            continue
                        if not is_tight_agg:
                            # Keep burst block-prints realistic within L1/L2 depth AND never let a single normal MKT print hollow out all resting asks!
                            hi_cap = max(100, min(vis_ask_tot - 100, int(vis_ask_tot * 0.52)) // 100 * 100)
                            if burst_clip_mult > 1.8:
                                l1_cap = max(100, int(self.book.asks[ba].visible_total_qty * 0.48) // 100 * 100)
                                hi_cap = min(hi_cap, max(l1_cap, 200))
                        else:
                            # Tight-tick blue chips (¥33.33+: SMIC/CATL/Moutai): allow realistic p90 institutional prints
                            # within tight 2-3bp touch depth while capping visible-book depletion at <=55% so book never hollows out!
                            cap_frac = 0.56 if (self._tick_lots_median > 0 and self._tick_lots_p90 >= 40) else 0.46
                            hi_cap = max(100, min(vis_ask_tot - 100, int(vis_ask_tot * cap_frac)) // 100 * 100)
                        avail_at_lim = sum(
                            lv.visible_total_qty for p_k, lv in self.book.asks.items() if p_k <= lim_p
                        )
                        vis_sweep_cap = max(100, min(hi_cap, avail_at_lim) // 100 * 100) if avail_at_lim >= 100 else 0
                        if (
                            qty > vis_sweep_cap
                            and has_live_vp
                            and self._tick_lots_median > 0
                            and self.ask_vacuum_sec <= 0.0
                            and self.bid_vacuum_sec <= 0.0
                        ):
                            # Institutional hidden-iceberg cross-fill (MKT-vs-MKT only, NEVER fabricates liquidity for USER orders):
                            # sizes exact cross-fill above reachable visible depth at `lim_p` (eliminating L1-vs-L5 silent truncation
                            # on thin-L1 high-priced names like 赛力斯/寒武纪/宁德时代/贵州茅台 without hollowing out the resting book!)
                            emp_cap_sh = max(hi_cap, int(max(self._tick_lots_p90, self._tick_lots_median * 2) * 1.35) * 100)
                            eff_qty = min(qty, emp_cap_sh)
                            ice_cross_sh = max(0, ((eff_qty - vis_sweep_cap) // 100) * 100)
                            if ice_cross_sh >= 100:
                                ice_cross_side = Side.SELL
                                ice_cross_price = ba
                                qty = vis_sweep_cap + ice_cross_sh
                            else:
                                qty = max(100, vis_sweep_cap)
                        else:
                            qty = min(qty, hi_cap)
                else:
                    if bb is None:
                        continue  # Bids truly empty -> aggressive market sell cannot fabricate buyers!
                    # During ask vacuum, suppress mindless small mean-reversion dumps into user's resting bid!
                    if self.ask_vacuum_sec > 0 and self._user_bait_mode != "DUMP_INTO_BID" and self.rng.random() < 0.85:
                        continue
                    ref_p = bb
                    if is_tight_agg and max_lvl_agg >= 2:
                        eff_max_lvl = min(4, max_lvl_agg + 1) if (self._tick_lots_median > 0 and self._tick_lots_p90 >= 80 and tick_bps_agg <= 1.2 and qty > (self.book.bids[bb].visible_total_qty if bb in self.book.bids else 0)) else max_lvl_agg
                        agg_ticks = (
                            self.rng.randint(1, eff_max_lvl) * agg_step if agent_type == "HOTMONEY"
                            else (self.rng.randint(0, eff_max_lvl) * agg_step if agent_type in ("INST", "WHALE") else self.rng.randint(0, max(1, eff_max_lvl - 1)) * agg_step)
                        )
                    else:
                        agg_ticks = self.rng.randint(0, 1) if agent_type != "HOTMONEY" else self.rng.randint(1, 2 if tick_bps_agg <= 4.0 else 1)
                    if self.scenario == ScenarioType.CRASH_LIMIT_DOWN:
                        agg_ticks = self.rng.randint(2, 6) * agg_step
                    lim_p = max(self.book.limit_down_cents, ref_p - agg_ticks)
                    if self.scenario == ScenarioType.NORMAL and bb in self.book.bids:
                        vis_bid_tot = sum(lv.visible_total_qty for lv in list(self.book.bids.values())[:5])
                        if vis_bid_tot <= 200:
                            continue
                        if not is_tight_agg:
                            hi_cap = max(100, min(vis_bid_tot - 100, int(vis_bid_tot * 0.52)) // 100 * 100)
                            if burst_clip_mult > 1.8:
                                l1_cap = max(100, int(self.book.bids[bb].visible_total_qty * 0.48) // 100 * 100)
                                hi_cap = min(hi_cap, max(l1_cap, 200))
                        else:
                            cap_frac = 0.56 if (self._tick_lots_median > 0 and self._tick_lots_p90 >= 40) else 0.46
                            hi_cap = max(100, min(vis_bid_tot - 100, int(vis_bid_tot * cap_frac)) // 100 * 100)
                        avail_at_lim = sum(
                            lv.visible_total_qty for p_k, lv in self.book.bids.items() if p_k >= lim_p
                        )
                        vis_sweep_cap = max(100, min(hi_cap, avail_at_lim) // 100 * 100) if avail_at_lim >= 100 else 0
                        if (
                            qty > vis_sweep_cap
                            and has_live_vp
                            and self._tick_lots_median > 0
                            and self.ask_vacuum_sec <= 0.0
                            and self.bid_vacuum_sec <= 0.0
                        ):
                            emp_cap_sh = max(hi_cap, int(max(self._tick_lots_p90, self._tick_lots_median * 2) * 1.35) * 100)
                            eff_qty = min(qty, emp_cap_sh)
                            ice_cross_sh = max(0, ((eff_qty - vis_sweep_cap) // 100) * 100)
                            if ice_cross_sh >= 100:
                                ice_cross_side = Side.BUY
                                ice_cross_price = bb
                                qty = vis_sweep_cap + ice_cross_sh
                            else:
                                qty = max(100, vis_sweep_cap)
                        else:
                            qty = min(qty, hi_cap)

                otype = OrderType.LIMIT if (
                    (side == Side.BUY and lim_p == self.book.limit_up_cents and self.scenario == ScenarioType.RALLY_LIMIT_UP)
                    or (side == Side.SELL and lim_p == self.book.limit_down_cents and self.scenario == ScenarioType.CRASH_LIMIT_DOWN)
                ) else OrderType.LIMIT_IOC

                ice_eid: Optional[str] = None
                if ice_cross_sh >= 100 and ice_cross_side is not None:
                    ice_eid = self.book.add_passive_mkt_order(ice_cross_side, ice_cross_price, ice_cross_sh, agent_type="INST_ICE")
                res = self.book.match_order(
                    side=side,
                    order_type=otype,
                    limit_price_cents=lim_p,
                    qty=qty,
                    owner="MKT",
                    agent_type=agent_type,
                )
                used_ice = 0
                if ice_eid is not None:
                    rem_ice = self.book.cancel_entry(ice_eid)
                    used_ice = max(0, ice_cross_sh - (rem_ice.remaining_qty if rem_ice is not None else 0))
                if res.filled_qty > 0:
                    net_vis_filled = max(0, res.filled_qty - used_ice)
                    # Organic MKT-vs-MKT background turnover in NORMAL non-vacuum sessions represents two-sided
                    # exchange liquidity; keep a modest 12% MM survival floor so 8x opening bursts never accidentally
                    # starve the book to 0 levels (USER sweeps & whale board blitzes still drain budget to 0 + vacuum!).
                    if side == Side.BUY:
                        _ask_org_floor = (
                            max(500, (int(self.ask_supply_max_shares * 0.12) // 100) * 100)
                            if (self.scenario == ScenarioType.NORMAL and self.ask_vacuum_sec <= 0.0)
                            else 0
                        )
                        self.ask_float_budget_shares = max(_ask_org_floor, self.ask_float_budget_shares - net_vis_filled)
                    else:
                        _bid_org_floor = (
                            max(500, (int(self.bid_supply_max_shares * 0.12) // 100) * 100)
                            if (self.scenario == ScenarioType.NORMAL and self.bid_vacuum_sec <= 0.0)
                            else 0
                        )
                        self.bid_float_budget_shares = max(_bid_org_floor, self.bid_float_budget_shares - net_vis_filled)
                    ev = (
                        "游资扫货" if (agent_type == "HOTMONEY" and side == Side.BUY)
                        else ("游资砸盘" if agent_type == "HOTMONEY"
                        else ("散户追涨" if (agent_type == "RETAIL" and side == Side.BUY and self.attention_score >= 50.0 and self.retail_fomo_sentiment > 0.25)
                        else ("散户割肉" if (agent_type == "RETAIL" and side == Side.SELL and self.attention_score >= 45.0 and self.retail_fomo_sentiment < -0.25)
                        else None)))
                    )
                    self._record_trade_prints(
                        side,
                        res,
                        involves_user=False,
                        event_tag=ev,
                        taker_agent_type=agent_type,
                        allow_split=(self._tick_lots_median <= 0),
                    )
                    for f in res.fills:
                        if f.maker_owner == "USER" and f.maker_user_order_id:
                            fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            else:
                # Passive placement strictly guarded by finite float, vacuum locks & live L5 depth equilibrium!
                px_pas = from_cents(self.last_price_cents)
                p_step = 1 if px_pas < 500 else 2
                wide_sp_pas = 0
                if px_pas >= 80.0 and self._live_spread_bps_ema >= 2.2 and self.scenario == ScenarioType.NORMAL:
                    _lsp = int(round((px_pas * min(22.0, self._live_spread_bps_ema) / 10_000.0) * 100.0))
                    if _lsp >= 3:
                        wide_sp_pas = _lsp
                    if _lsp >= 4:
                        p_step = max(p_step, min(6, _lsp // 3))
                l5_anchor = self._live_l5_avg_rmb_ema if (self._live_l5_avg_rmb_ema > 0 and self.liquidity_profile == LiquidityProfile.NORMAL) else 0.0
                if side == Side.BUY:
                    if self.bid_vacuum_sec > 0:
                        continue
                    headroom = self.bid_float_budget_shares - self.book.total_mkt_volume(Side.BUY)
                    if headroom < 100:
                        continue
                    qty = min(qty, (headroom // 100) * 100)
                    base_p = bb if bb is not None else int(round(self.fair_value))
                    if p_step > 1:
                        base_p = (base_p // p_step) * p_step
                    top5_b = self.book.sorted_bid_prices()[:5]
                    vis_l5_b = sum(from_cents(bp) * self.book.bids[bp].visible_total_qty for bp in top5_b) if l5_anchor > 0 else 0.0
                    if l5_anchor > 0 and vis_l5_b > l5_anchor * 1.16:
                        # Route surplus passive bids to deeper L6-L10 tiers so L1-L5 depth never bloats 2-3x live book!
                        lv_off = self.rng.choices((5, 6, 7, 8, 9), weights=(0.30, 0.25, 0.20, 0.15, 0.10), k=1)[0]
                        if vis_l5_b > l5_anchor * 1.35 and top5_b:
                            heaviest_bp = max(top5_b, key=lambda bp: self.book.bids[bp].visible_total_qty)
                            h_lv = self.book.bids.get(heaviest_bp)
                            if h_lv and h_lv.visible_total_qty > 200:
                                trim_q = max(100, int(h_lv.visible_total_qty * 0.14) // 100 * 100)
                                self.book.trim_mkt_liquidity(Side.BUY, heaviest_bp, trim_q, prefer_front=False)
                    elif wide_sp_pas >= 3 and bb is not None and ba is not None and (ba - bb) < wide_sp_pas:
                        lv_off = self.rng.choices((1, 2, 3, 4), weights=(0.40, 0.28, 0.18, 0.14), k=1)[0]
                    else:
                        lv_off = self.rng.choices((0, 1, 2, 3, 4), weights=(0.34, 0.26, 0.18, 0.12, 0.10), k=1)[0]
                    p = max(self.book.limit_down_cents, base_p - lv_off * p_step)
                    self.book.add_passive_mkt_order(side, p, qty, agent_type=agent_type)
                    self._l2_quote_events += 1
                else:
                    if self.ask_vacuum_sec > 0:
                        continue
                    headroom = self.ask_float_budget_shares - self.book.total_mkt_volume(Side.SELL)
                    if headroom < 100:
                        continue
                    qty = min(qty, (headroom // 100) * 100)
                    base_p = ba if ba is not None else int(round(self.fair_value))
                    if p_step > 1:
                        base_p = ((base_p + p_step - 1) // p_step) * p_step
                    top5_a = self.book.sorted_ask_prices()[:5]
                    vis_l5_a = sum(from_cents(ap) * self.book.asks[ap].visible_total_qty for ap in top5_a) if l5_anchor > 0 else 0.0
                    if l5_anchor > 0 and vis_l5_a > l5_anchor * 1.16:
                        lv_off = self.rng.choices((5, 6, 7, 8, 9), weights=(0.30, 0.25, 0.20, 0.15, 0.10), k=1)[0]
                        if vis_l5_a > l5_anchor * 1.35 and top5_a:
                            heaviest_ap = max(top5_a, key=lambda ap: self.book.asks[ap].visible_total_qty)
                            h_lv = self.book.asks.get(heaviest_ap)
                            if h_lv and h_lv.visible_total_qty > 200:
                                trim_q = max(100, int(h_lv.visible_total_qty * 0.14) // 100 * 100)
                                self.book.trim_mkt_liquidity(Side.SELL, heaviest_ap, trim_q, prefer_front=False)
                    elif wide_sp_pas >= 3 and bb is not None and ba is not None and (ba - bb) < wide_sp_pas:
                        lv_off = self.rng.choices((1, 2, 3, 4), weights=(0.40, 0.28, 0.18, 0.14), k=1)[0]
                    else:
                        lv_off = self.rng.choices((0, 1, 2, 3, 4), weights=(0.34, 0.26, 0.18, 0.12, 0.10), k=1)[0]
                    p = min(self.book.limit_up_cents, base_p + lv_off * p_step)
                    if self.ask_vacuum_floor_cents > self.book.limit_down_cents and p <= self.ask_vacuum_floor_cents:
                        continue
                    self.book.add_passive_mkt_order(side, p, qty, agent_type=agent_type)
                    self._l2_quote_events += 1

        # 4b. Authentic 14:50-14:57 Late-Session Tail Tactics (尾盘抢筹 / 尾盘偷袭砸盘)
        if cur_phase == SessionPhase.CONTINUOUS_PM and self.sim_clock.hour == 14 and 50 <= self.sim_clock.minute < 57 and self.scenario == ScenarioType.NORMAL:
            ba_t = self.book.best_ask_cents()
            bb_t = self.book.best_bid_cents()
            if self.attention_score >= 48.0 and self.retail_fomo_sentiment > 0.18 and ba_t is not None and self.rng.random() < 0.22:
                vis_a_t = sum(lv.visible_total_qty for lv in list(self.book.asks.values())[:5])
                tail_sh = min(max(3, int(self._base_level_lots() * self.rng.uniform(0.45, 1.35))) * 100, max(0, vis_a_t - 100))
                if tail_sh >= 100:
                    res_t = self.book.match_order(Side.BUY, OrderType.LIMIT_IOC, min(self.book.limit_up_cents, ba_t + 2), tail_sh, owner="MKT", agent_type="HOTMONEY")
                    if res_t.filled_qty > 0:
                        _ask_tail_fl = max(500, (int(self.ask_supply_max_shares * 0.12) // 100) * 100) if self.ask_vacuum_sec <= 0.0 else 0
                        self.ask_float_budget_shares = max(_ask_tail_fl, self.ask_float_budget_shares - res_t.filled_qty)
                        self._record_trade_prints(Side.BUY, res_t, involves_user=False, event_tag="尾盘抢筹", taker_agent_type="HOTMONEY")
                        self._emit_radar_event("TAIL_RUSH", "尾盘抢筹", "BULL", f"⏱ 14:50后游资尾盘抢筹扫货 {res_t.filled_qty // 100}手！", amount_rmb=res_t.filled_qty * from_cents(ba_t), cooldown_sec=10.0)
                        for f in res_t.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))
            elif (self.retail_fomo_sentiment < -0.18 or self.board_state in ("BROKEN_BATTLE", "BIG_NOODLE_DUMP")) and bb_t is not None and self.rng.random() < 0.22:
                vis_b_t = sum(lv.visible_total_qty for lv in list(self.book.bids.values())[:5])
                tail_sh = min(max(3, int(self._base_level_lots() * self.rng.uniform(0.45, 1.35))) * 100, max(0, vis_b_t - 100))
                if tail_sh >= 100:
                    res_t = self.book.match_order(Side.SELL, OrderType.LIMIT_IOC, max(self.book.limit_down_cents, bb_t - 2), tail_sh, owner="MKT", agent_type="PROFIT")
                    if res_t.filled_qty > 0:
                        _bid_tail_fl = max(500, (int(self.bid_supply_max_shares * 0.12) // 100) * 100) if self.bid_vacuum_sec <= 0.0 else 0
                        self.bid_float_budget_shares = max(_bid_tail_fl, self.bid_float_budget_shares - res_t.filled_qty)
                        self._record_trade_prints(Side.SELL, res_t, involves_user=False, event_tag="尾盘偷袭", taker_agent_type="PROFIT")
                        for f in res_t.fills:
                            if f.maker_owner == "USER" and f.maker_user_order_id:
                                fills_out.append((f.maker_user_order_id, from_cents(f.price_cents), f.quantity, "MAKER"))

        # 5. Finite-Budget MM Replenishment
        self._replenish_mm_quotes(force_full=False)

        # Track non-vacuum, non-limit-locked empty-book anomalies for health monitoring
        # Exchange price-limit law: when best_bid == limit_up (asks cannot exist) or best_ask == limit_down (bids cannot exist),
        # one-sided empty depth is a legitimate board seal rather than a market-maker hollowing bug.
        if self.scenario == ScenarioType.NORMAL:
            _bb_chk = self.book.best_bid_cents()
            _ba_chk = self.book.best_ask_cents()
            _ask_empty_anom = (
                len(self.book.asks) == 0
                and self.ask_vacuum_sec <= 0.0
                and self.last_price_cents < self.book.limit_up_cents
                and _bb_chk != self.book.limit_up_cents
            )
            _bid_empty_anom = (
                len(self.book.bids) == 0
                and self.bid_vacuum_sec <= 0.0
                and self.last_price_cents > self.book.limit_down_cents
                and _ba_chk != self.book.limit_down_cents
            )
            if _ask_empty_anom or _bid_empty_anom:
                self._empty_book_steps += 1

        # 6. Minute Bar Roll tied strictly to Exchange Clock minute boundary
        if self.sim_clock.minute != self._last_bar_minute:
            self._last_bar_minute = self.sim_clock.minute
            self._roll_minute_bar()

        return fills_out

    def _advance_minute_volume_burst(self) -> None:
        """
        Authentic Chinese A-Share Power-Law Minute-Volume Burst & Quiet-Period Process:
        Matches real intraday VOL bar histograms where blue chips exhibit p95/med ~3.8x-6.5x
        and micro/ST stocks exhibit p95/med ~12x-18x with 15-26% quiet/zero-trade minutes!
        """
        tier = self._cap_tier()
        default_r = {"MICRO": 13.5, "SMALL": 9.0, "MID": 5.8, "MEGA": 4.2}.get(tier, 5.0)
        target_r = self._target_vol_p95_med if self._live_facts else default_r
        target_r = max(2.8, min(18.0, target_r))
        sig_v = min(1.42, math.log(target_r) / 1.645)

        # Adaptive AR(1) minute-level clustering coupled with persistent stochastic volatility regime (Clark 1973 / Andersen 1996):
        # On live-calibrated stocks, volume bursts and volatility regimes share a common latent information-flow factor
        # so multi-minute waves lift BOTH volume and |return| together (`abs_acf_1_5` ~ 0.18-0.34, `vol_absret_corr` ~ 0.45-0.68)!
        emp_abs_acf = float(self._live_facts.get("abs_acf_1_5", 0.22)) if self._live_facts else 0.22
        if self._live_facts:
            # De-double-count intraday volume U-curve's own p95/med dispersion from residual minute burstiness,
            # AND use faster minute burst decay (`rho ~ 0.30..0.48`) so both 15m windows and 240m full days
            # reproduce authentic A-share minute volume histograms without flatlining at open or exploding at close!
            emp_var = max(0.0, min(0.75, float(self._live_facts.get("vol_absret_corr", 0.38))))
            u_sig_sq = 0.0
            if len(self._empirical_intraday_buckets) == 16:
                us = sorted(self._empirical_intraday_buckets)
                u_p95_med = max(1.0, us[15] / max(0.25, us[8]))
                u_sig = math.log(u_p95_med) / 1.645
                u_sig_sq = 0.45 * (u_sig * u_sig)
            sig_v_eff = math.sqrt(max(0.11, (sig_v * 0.90) ** 2 - u_sig_sq))
            rho = max(0.28, min(0.48, 0.28 + max(0.0, emp_abs_acf) * 0.55))
            eps_v = self.rng.gauss(0.0, 1.0)
            vol_z = max(-2.2, min(2.2, self._vol_log_state / max(0.25, self._vol_of_vol)))
            # Variance-preserving innovation blend scaled to stock's empirical volume-|return| correlation
            c_info = 0.10 + 0.34 * min(1.0, emp_var / 0.60)
            innov_z = c_info * vol_z + math.sqrt(max(0.0, 1.0 - c_info * c_info)) * eps_v
            self._vol_burst_log = rho * self._vol_burst_log + math.sqrt(1.0 - rho * rho) * sig_v_eff * innov_z
            mult = math.exp(self._vol_burst_log - 0.5 * sig_v_eff * sig_v_eff)
        else:
            rho = max(0.50, min(0.72, 0.46 + max(0.0, emp_abs_acf) * 0.72))
            self._vol_burst_log = rho * self._vol_burst_log + math.sqrt(1.0 - rho * rho) * sig_v * self.rng.gauss(0.0, 1.0)
            mult = math.exp(self._vol_burst_log - 0.5 * sig_v * sig_v)
            # Occasional institutional/whale block-print & info-shock surge minute (~3.5-5.0% of minutes)
            if self.scenario == ScenarioType.NORMAL and self.rng.random() < (0.052 if tier in ("MICRO", "SMALL") else 0.038):
                mult *= self.rng.uniform(2.2, 4.2 if tier in ("MICRO", "SMALL") else 3.2)

        # Authentic quiet zero-volume minutes on calm low-attention micro/small caps (only when baseline tpm isn't already sparse!)
        default_z = {"MICRO": 18.0, "SMALL": 9.0, "MID": 3.5, "MEGA": 2.0}.get(tier, 4.0)
        target_z = self._target_zero_vol_pct if self._live_facts else default_z
        if (
            self.scenario == ScenarioType.NORMAL
            and self.attention_score < 48.0
            and self._calibrated_trades_per_min >= 5.0
            and target_z >= 8.0
            and self.rng.random() < min(0.20, (target_z / 100.0) * 0.60)
        ):
            self._minute_activity_mult = 0.0
            return

        self._minute_activity_mult = round(max(0.12, min(14.0, mult)), 3)

    def _update_cks_ofi_and_microprice(self) -> float:
        """
        Cont-Kukanov-Stoikov (2014) Top-of-Book Order Flow Imbalance (OFI) & L5 OBI tracker:
        Computes exact e_n = dV_bid_1 - dV_ask_1 normalized against max(3*base_level, 1.5*L1_vol)
        so tiny nibbles (e.g. 10 lots against 3,000 lots) stay ~0 while genuine sustained orderflow
        imbalance feeds subtle short-horizon microprice predictability into fair_value.
        """
        bb = self.book.best_bid_cents()
        ba = self.book.best_ask_cents()
        if bb is None or ba is None or ba <= bb:
            self._cks_ofi_ema *= 0.70
            return 0.0

        bb_v = self.book.bids[bb].visible_total_qty if bb in self.book.bids else 0
        ba_v = self.book.asks[ba].visible_total_qty if ba in self.book.asks else 0
        mid = 0.5 * (bb + ba)

        ofi_step = 0.0
        if self._prev_l1_bid_c is not None and self._prev_l1_ask_c is not None:
            if bb > self._prev_l1_bid_c:
                d_bid = float(bb_v)
            elif bb == self._prev_l1_bid_c:
                d_bid = float(bb_v - self._prev_l1_bid_v)
            else:
                d_bid = -float(self._prev_l1_bid_v)

            if ba < self._prev_l1_ask_c:
                d_ask = float(ba_v)
            elif ba == self._prev_l1_ask_c:
                d_ask = float(ba_v - self._prev_l1_ask_v)
            else:
                d_ask = -float(self._prev_l1_ask_v)

            e_n = d_bid - d_ask
            scale = max(300.0, float(self._base_level_lots() * 100) * 2.5, float(max(bb_v, ba_v)) * 1.5)
            ofi_step = math.tanh(e_n / scale)
            self._cks_ofi_ema = 0.72 * self._cks_ofi_ema + 0.28 * ofi_step

        self._prev_l1_bid_c = bb
        self._prev_l1_bid_v = bb_v
        self._prev_l1_ask_c = ba
        self._prev_l1_ask_v = ba_v

        asks5, bids5 = self.book.get_levels(5)
        b5_v = sum(l.volume for l in bids5)
        a5_v = sum(l.volume for l in asks5)
        self._last_obi_l5 = ((b5_v - a5_v) / (b5_v + a5_v)) if (b5_v + a5_v) > 0 else 0.0
        self._ofi_obs_buf.append((ofi_step, mid))
        return max(-1.0, min(1.0, 0.65 * self._cks_ofi_ema + 0.35 * self._last_obi_l5))

    def get_l2_microstructure_telemetry(self) -> dict[str, float]:
        """Return live CKS OFI, L5 OBI, empirical Cont-Kukanov-Stoikov (2014) price-impact correlation ΔP ~ β·ΣOFI, and OTR."""
        buf = list(self._ofi_obs_buf)
        lag = 4
        ofi_corr = 0.0
        n_pairs = 0
        if len(buf) > lag + 6:
            xs: list[float] = []
            ys: list[float] = []
            for i in range(len(buf) - lag):
                _, m0 = buf[i]
                _, m1 = buf[i + lag]
                if m0 > 0 and m1 > 0:
                    cum_ofi = sum(buf[j][0] for j in range(i + 1, i + lag + 1))
                    xs.append(cum_ofi)
                    ys.append(math.log(m1 / m0) * 10_000.0)
            n_pairs = len(xs)
            if n_pairs >= 8:
                mx = sum(xs) / n_pairs
                my = sum(ys) / n_pairs
                vx = sum((x - mx) ** 2 for x in xs)
                vy = sum((y - my) ** 2 for y in ys)
                if vx > 1e-12 and vy > 1e-12:
                    ofi_corr = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy)
        otr = (self._l2_quote_events / float(max(1, self._l2_trade_events))) if self._l2_quote_events > 0 else 0.0
        return {
            "ofi_ema": round(self._cks_ofi_ema, 4),
            "obi_l5": round(self._last_obi_l5, 4),
            "ofi_return_corr": round(ofi_corr, 4),
            "ofi_samples": float(n_pairs),
            "order_to_trade_ratio": round(otr, 2),
            "quote_events": float(self._l2_quote_events),
            "trade_events": float(self._l2_trade_events),
            "empty_book_steps": float(self._empty_book_steps),
        }

    def get_tape_microstructure_stats(self) -> dict[str, float]:
        """Compute realized SIM tick-tape microstructure distribution (outer/inner ratio, p50/p90 lots, big-order share, sign persistence)."""
        from backend.engine.stylized_facts import compute_sign_persistence

        ticks = list(self.ticks)
        # Match ashare_feed.py:2341 exact apples-to-apples buy-aggressor print share (buy_prints / (buy_prints + sell_prints))
        # rather than being drowned out 99:1 by cold-boot full-day outer_lots totals or skewed by 1 whale print!
        tick_b_cnt = sum(1 for t in ticks if t.side == "B")
        tick_s_cnt = sum(1 for t in ticks if t.side == "S")
        if (tick_b_cnt + tick_s_cnt) >= 12:
            outer_pct = (tick_b_cnt / (tick_b_cnt + tick_s_cnt)) * 100.0
        else:
            tot_oi = self.outer_lots + self.inner_lots
            outer_pct = (self.outer_lots / tot_oi * 100.0) if tot_oi > 0 else 50.0
        lots_list = sorted([t.lots for t in ticks if t.lots > 0])
        med_l = lots_list[len(lots_list) // 2] if lots_list else 0
        p90_l = lots_list[int(0.90 * (len(lots_list) - 1))] if lots_list else 0
        # Match ashare_feed.py exact apples-to-apples big-trade threshold: max(¥20万, 8 lots) by trade count %!
        ref_px = max(0.5, from_cents(self.last_price_cents))
        big_rmb_thr = max(200_000.0, ref_px * 100.0 * 8.0)
        big_cnt = sum(1 for t in ticks if (t.price * t.quantity) >= big_rmb_thr)
        big_share = (big_cnt / len(ticks) * 100.0) if ticks else 0.0
        acf1, mean_run = compute_sign_persistence(list(self._sim_trade_signs))
        return {
            "ticks_count": float(len(ticks)),
            "outer_buy_pct": round(outer_pct, 2),
            "median_lots": float(med_l),
            "p90_lots": float(p90_l),
            "big_order_share_pct": round(big_share, 2),
            "sign_acf1": acf1,
            "mean_sign_run": mean_run,
        }

    def _all_daily_bars_for_campaign(self) -> list[KlineBar]:
        merged: dict[str, KlineBar] = {}
        for b in self.klines_1d:
            merged[b.time[:10]] = b
        for b in self._sim_daily_bars:
            merged[b.time[:10]] = b
        return [merged[k] for k in sorted(merged.keys())]

    def complete_day_by_campaign(
        self,
        preserve_existing: bool = True,
        market_day_bias_pct: float = 0.0,
        corporate_catalyst: Optional[dict[str, Any]] = None,
    ) -> KlineBar:
        """
        Complete today's full daily K-line bar (OHLCV + board state) using the stock's MainForceKlineCampaign
        blueprint (volume-price coordination, shadow/body art, MA5/10/20 defense) when advancing multi-day simulations!
        """
        pc = max(0.05, float(self.meta.prev_close))
        base_daily_vol = max(100, int(self._effective_daily_turnover_rmb() / max(0.5, pc) / 100.0))
        if self.kline_campaign.technicals.vol_ma20 > 100.0:
            base_daily_vol = int(0.55 * base_daily_vol + 0.45 * self.kline_campaign.technicals.vol_ma20)

        # Gently fold cross-stock market wind into today's close target so multi-day runs keep realistic market co-movement
        # (while honoring deliberate streak-exhaustion washout / oversold-bounce bars so stocks never print robotic 6+ staircases!)
        orig_cl_t = self.kline_campaign.today_script.close_target_pct
        orig_gap_t = self.kline_campaign.today_script.open_gap_pct
        orig_vol_s = self.kline_campaign.today_script.vol_scale
        tech = self.kline_campaign.technicals
        eff_wind = market_day_bias_pct
        if (tech.consecutive_up_days >= 4 or tech.consecutive_bull_candles >= 4) and (orig_cl_t < -0.008 or orig_cl_t < orig_gap_t) and eff_wind > 0.0:
            eff_wind *= 0.15
        elif (tech.consecutive_down_days >= 4 or tech.consecutive_bear_candles >= 4) and (orig_cl_t > 0.008 or orig_cl_t > orig_gap_t) and eff_wind < 0.0:
            eff_wind *= 0.15
        if corporate_catalyst is not None:
            # Overnight corporate announcement drives authentic opening gap, day close target, and volume surge
            preserve_existing = False
            cat_gap = float(corporate_catalyst["open_gap_pct"])
            cat_cl = float(corporate_catalyst["close_target_pct"]) + eff_wind * 0.25
            # Authentic A-share "利好兑现高开低走" / "利空出尽低开高走" after 5 consecutive same-color candles!
            if tech.consecutive_bull_candles >= 5 and cat_cl >= cat_gap - 0.004:
                cat_gap = max(cat_gap, cat_cl + 0.008)
                cat_cl = cat_gap - max(0.008, abs(cat_gap) * 0.35)
            elif tech.consecutive_bear_candles >= 5 and cat_cl <= cat_gap + 0.004:
                cat_gap = min(cat_gap, cat_cl - 0.008)
                cat_cl = cat_gap + max(0.008, abs(cat_gap) * 0.35)
            self.kline_campaign.today_script.open_gap_pct = cat_gap
            self.kline_campaign.today_script.close_target_pct = cat_cl
            self.kline_campaign.today_script.vol_scale = max(orig_vol_s, float(corporate_catalyst.get("vol_mult", 1.7)))
        else:
            new_cl = orig_cl_t + eff_wind
            lim_guard = self.meta.limit_pct * 0.88
            if (
                (tech.consecutive_bull_candles >= 5 and orig_cl_t < lim_guard)
                or (tech.consecutive_bull_candles >= 4 and orig_cl_t < -0.004)
            ) and new_cl >= -0.009:
                new_cl = -0.012
            elif (
                (tech.consecutive_bear_candles >= 5 and orig_cl_t > -lim_guard)
                or (tech.consecutive_bear_candles >= 4 and orig_cl_t > 0.004)
            ) and new_cl <= 0.009:
                new_cl = 0.012
            if abs(new_cl - orig_cl_t) > 1e-6:
                self.kline_campaign.today_script.close_target_pct = new_cl
        try:
            res = self.kline_campaign.synthesize_session_ohlcv(
                prev_close=pc,
                existing_open=from_cents(self.open_price_cents) if preserve_existing else None,
                existing_high=from_cents(self.high_price_cents) if preserve_existing else None,
                existing_low=from_cents(self.low_price_cents) if preserve_existing else None,
                existing_close=from_cents(self.last_price_cents) if preserve_existing else None,
                existing_vol_lots=self.total_volume_shares // 100,
                base_daily_vol_lots=base_daily_vol,
                preserve_existing=preserve_existing,
            )
        finally:
            self.kline_campaign.today_script.close_target_pct = orig_cl_t
            self.kline_campaign.today_script.open_gap_pct = orig_gap_t
            self.kline_campaign.today_script.vol_scale = orig_vol_s

        self.open_price_cents = to_cents(res["open"])
        self.high_price_cents = to_cents(res["high"])
        self.low_price_cents = to_cents(res["low"])
        self.last_price_cents = to_cents(res["close"])
        self.fair_value = float(self.last_price_cents)
        self.total_volume_shares = int(res["volume_lots"]) * 100
        self.total_turnover = float(res["turnover"])
        up_bias = 0.56 if res["close"] >= res["open"] else 0.44
        self.outer_lots = int(round(res["volume_lots"] * up_bias))
        self.inner_lots = max(0, int(res["volume_lots"]) - self.outer_lots)
        if res["board_outcome"] == "LIMIT_UP_SEALED":
            self.limit_up_touched = True
            self.board_state = "SEALED"
        elif res["board_outcome"] == "BROKEN_BOARD":
            self.limit_up_touched = True
            self.broken_board_count = max(1, self.broken_board_count)
            self.board_state = "BROKEN_BATTLE"
        elif res["board_outcome"] == "LIMIT_DOWN":
            self.board_state = "NONE"
        self.sim_clock = self.sim_clock.replace(hour=15, minute=0, second=0, microsecond=0)
        return KlineBar(
            time=self.sim_clock.strftime("%Y-%m-%d"),
            open=res["open"],
            high=res["high"],
            low=res["low"],
            close=res["close"],
            volume_lots=int(res["volume_lots"]),
            turnover=float(res["turnover"]),
        )

    def get_kline_campaign_snapshot(self) -> dict[str, Any]:
        bars = self._all_daily_bars_for_campaign()
        snap = self.kline_campaign.snapshot_dict(bars)
        snap.update(
            {
                "timestamp": time.time(),
                "symbol": self.meta.symbol,
                "name": self.meta.name,
                "cap_tier": self._cap_tier(),
                "board": self.meta.board,
                "limit_pct": self.meta.limit_pct,
                "last_price": from_cents(self.last_price_cents),
                "summary": (
                    f"{self.meta.name}({self.meta.symbol}) 多日主力画线状态：{snap['stage_cn']}"
                    f"（第{snap['day_in_stage']}/{snap['stage_duration']}天，成本¥{snap['main_force_cost']:.2f}，"
                    f"浮盈{snap['main_force_pnl_pct']:+.1f}%），今日剧本「{snap['today_script_cn']}」"
                    f"（量能系数 {snap['today_vol_scale']:.2f}x），K线做盘工艺评分 {snap['kline_craftsmanship_score']:.1f}/100。"
                ),
            }
        )
        return snap

    def set_kline_campaign_stage(self, stage: str) -> dict[str, Any]:
        """Force this stock's multi-day Main-Force K-Line Campaign into a chosen stage for interactive training."""
        self.kline_campaign.force_stage(stage, prev_day_board_outcome=self.prev_day_board_outcome)
        self.whale_regime = STAGE_TO_WHALE_REGIME.get(self.kline_campaign.stage, "RANGE_BATTLE")
        self.market_regime = CAMPAIGN_STAGE_LABELS.get(self.kline_campaign.stage, WHALE_REGIME_LABELS["RANGE_BATTLE"])
        self._set_game_event(
            "主力周期编排",
            f"🎬 主力阶段切换为「{CAMPAIGN_STAGE_LABELS[self.kline_campaign.stage]}」，今日画线剧本：{self.kline_campaign.today_script.script_cn}",
            ttl=14.0,
        )
        return self.get_kline_campaign_snapshot()

    def advance_trading_day(
        self,
        complete_unfinished_day: bool = False,
        market_day_bias_pct: float = 0.0,
        start_in_auction: bool = False,
        corporate_catalyst: Optional[dict[str, Any]] = None,
    ) -> None:
        # Optional authentic daily-bar completion when fast-advancing multi-day simulations before 14:50!
        if complete_unfinished_day and (
            self.sim_clock.hour < 14 or (self.sim_clock.hour == 14 and self.sim_clock.minute < 50)
        ):
            self.complete_day_by_campaign(
                preserve_existing=(self.total_volume_shares > 0 or self.high_price_cents != self.low_price_cents),
                market_day_bias_pct=market_day_bias_pct,
                corporate_catalyst=corporate_catalyst,
            )

        # Record today's limit-board outcome BEFORE freezing cur_bar so on-chart Main-Force badges reflect exact outcome!
        ended_sealed_up = (
            (len(self.book.asks) == 0 and self.last_price_cents >= self.book.limit_up_cents)
            or (self.board_state == "SEALED" and self.last_price_cents >= self.book.limit_up_cents)
        )
        ended_sealed_dn = (
            (len(self.book.bids) == 0 and self.last_price_cents <= self.book.limit_down_cents)
            or (complete_unfinished_day and self.last_price_cents <= self.book.limit_down_cents)
        )
        if ended_sealed_up:
            day_board_outcome = "LIMIT_UP_SEALED"
        elif ended_sealed_dn:
            day_board_outcome = "LIMIT_DOWN"
        elif self.broken_board_count > 0 or self.board_state in ("BROKEN_BATTLE", "BIG_NOODLE_DUMP"):
            day_board_outcome = "BROKEN_BOARD"
        else:
            day_board_outcome = "NORMAL"

        from backend.engine.kline_campaign import bar_event_marker

        ev_tag, ev_detail = bar_event_marker(
            self.kline_campaign.today_script,
            self.kline_campaign.stage,
            board_outcome=day_board_outcome,
        )
        if corporate_catalyst is not None:
            ev_tag = str(corporate_catalyst.get("event_tag") or ev_tag or "")
            ev_detail = f"📰 {ev_tag}：{corporate_catalyst.get('headline', '')}"
            nudge = corporate_catalyst.get("nudge_stage")
            if nudge and nudge != self.kline_campaign.stage:
                self.kline_campaign.stage = str(nudge)
                self.kline_campaign.day_in_stage = 1

        # 0. Freeze the ending trading day's exact OHLCV bar before rolling over so D1, D2, D3... stay strictly distinct!
        cur_day_str = self.sim_clock.strftime("%Y-%m-%d")
        cur_op = from_cents(self.open_price_cents)
        cur_hi = max(cur_op, from_cents(self.high_price_cents), from_cents(self.last_price_cents))
        cur_lo = min(cur_op, from_cents(self.low_price_cents), from_cents(self.last_price_cents))
        cur_cl = from_cents(self.last_price_cents)
        cur_bar = KlineBar(
            time=cur_day_str,
            open=cur_op,
            high=cur_hi,
            low=cur_lo,
            close=cur_cl,
            volume_lots=self.total_volume_shares // 100,
            turnover=self.total_turnover,
            event_tag=ev_tag,
            event_detail=ev_detail,
        )
        if self._sim_daily_bars and self._sim_daily_bars[-1].time == cur_day_str:
            self._sim_daily_bars[-1] = cur_bar
        elif not self._sim_daily_bars or cur_day_str > self._sim_daily_bars[-1].time:
            self._sim_daily_bars.append(cur_bar)
        if self.klines_1d and self.klines_1d[-1].time == cur_day_str:
            self.klines_1d[-1] = cur_bar.model_copy()

        # Archive exact 5m intraday candles for this closing simulated day so 5m/15m/30m/60m/120m stay 100% seamless across multi-day runs!
        if cur_bar.volume_lots > 0 and (not self._sim_multi_day_5m or self._sim_multi_day_5m[-1].time[:10] < cur_day_str):
            if len(self._sim_session_bars_1m) >= 60:
                # Preserve actual live-stepped intraday bars aggregated to 5m!
                for b5 in self.get_sim_session_klines("5m"):
                    if b5.time[:10] == cur_day_str:
                        self._sim_multi_day_5m.append(b5)
            else:
                bars_5m = decompose_daily_bar_to_5m(
                    day_str=cur_day_str,
                    bar=cur_bar,
                    script=self.kline_campaign.today_script,
                    rng=self.kline_campaign.rng,
                    limit_down=self.meta.limit_down,
                    limit_up=self.meta.limit_up,
                )
                self._sim_multi_day_5m.extend(bars_5m)

        # Carry over yesterday's limit-board outcome BEFORE rolling prev_close (for authentic next-day auction premium/nuclear gap!)
        self.prev_day_board_outcome = day_board_outcome

        # Advance Multi-Day Main-Force K-Line Campaign (updates MA5/10/20, transitions stage, scripts tomorrow's K-line!)
        self.kline_campaign.on_day_closed(
            closed_bar=cur_bar,
            all_daily_bars=self._all_daily_bars_for_campaign(),
            cap_tier=self._cap_tier(),
            prev_day_board_outcome=self.prev_day_board_outcome,
        )
        # Refresh historical chip distribution so chip support & overhead resistance track multi-day K-line moves!
        all_bars_now = self._all_daily_bars_for_campaign()
        if len(all_bars_now) >= 10:
            try:
                from backend.engine.chip_profile import compute_chip_distribution

                cp = compute_chip_distribution(meta=self.meta, bars=all_bars_now[-60:], current_price=cur_cl, num_bins=36)
                if cp.bins:
                    self._chip_bins = [(b.price, b.pct) for b in cp.bins]
                    self._chip_cost_high_90 = cp.cost_high_90
                    self._chip_cost_low_90 = cp.cost_low_90
                    self._chip_peak_cost = cp.peak_cost
                    self._refresh_chip_pressure_at(cur_cl)
            except Exception:
                pass

        self.limit_up_touched = False
        self.broken_board_count = 0
        self.board_state = "NONE"
        self._reseal_battle_ticks = 0
        self._prev_sealed_up = False
        self._seal_trace.clear()
        self._seal_delta_lots_per_min = 0.0
        self._seal_trace_last_sec = -10.0
        self.sector_contagion_boost = 0.0
        self.sector_contagion_source = ""
        # Archive completed day's Dragon-Tiger seat flow into rolling multi-day LHB history before overnight reset!
        try:
            day_date = self.sim_clock.strftime("%Y-%m-%d")
            day_pc = max(0.01, float(self.meta.prev_close))
            day_ret = round(((cur_cl - day_pc) / day_pc) * 100.0, 2)
            dev_thr_h = 15.0 if self.meta.board in ("CHINEXT", "STAR") else (20.0 if self.meta.board == "BSE" else 7.0)
            day_qual = abs(day_ret) >= dev_thr_h or self.prev_day_board_outcome in ("LIMIT_UP_SEALED", "BROKEN_BOARD", "LIMIT_DOWN")
            if self._seat_flows:
                snap_lhb = self.get_sim_lhb()
                top_b = snap_lhb.top_buyers[0] if snap_lhb.top_buyers else None
                self._lhb_history.appendleft(
                    SimLhbHistoryEntry(
                        trading_date=day_date,
                        change_pct=day_ret,
                        qualified=bool(snap_lhb.qualified_for_lhb or day_qual),
                        top_buyer_alias=top_b.seat_alias if top_b else "做市流动性",
                        top_buyer_seat=top_b.seat_name if top_b else "",
                        top_buyer_net_rmb=top_b.net_rmb if top_b else 0.0,
                        hotmoney_net_rmb=snap_lhb.hotmoney_net_rmb,
                        institutional_net_rmb=snap_lhb.institutional_net_rmb,
                        retail_net_rmb=snap_lhb.retail_net_rmb,
                        user_net_rmb=snap_lhb.user_net_rmb,
                    )
                )
            else:
                # Multi-day fast-forward bar: derive authentic seat participation from the day's realized return & turnover
                day_turn = max(1e6, float(self.total_turnover or (self._sim_daily_bars[-1].turnover if self._sim_daily_bars else 0.0) or self._effective_daily_turnover_rmb()))
                hm_keys = ("HM_1", "HM_2", "HM_3", "HM_4", "WHALE_2", "INST_1")
                chosen_k = "INST_1" if self._cap_tier() == "MEGA" and self._lhb_rng.random() < 0.55 else self._lhb_rng.choice(hm_keys)
                c_alias, _, _ = self._seat_profile_info(chosen_k, "INST" if chosen_k == "INST_1" else "HOTMONEY")
                dir_sign = 1.0 if day_ret >= 0 else -1.0
                hm_flow = round(day_turn * self._lhb_rng.uniform(0.025, 0.085) * dir_sign, 2)
                inst_flow = round(day_turn * self._lhb_rng.uniform(0.015, 0.060) * (dir_sign if self._cap_tier() in ("MEGA", "MID") else -dir_sign * 0.4), 2)
                ret_flow = round(-(hm_flow * 0.55 + inst_flow * 0.45), 2)
                self._lhb_history.appendleft(
                    SimLhbHistoryEntry(
                        trading_date=day_date,
                        change_pct=day_ret,
                        qualified=day_qual,
                        top_buyer_alias=c_alias if day_ret >= 0 else "拉萨天团",
                        top_buyer_seat=c_alias,
                        top_buyer_net_rmb=round(abs(hm_flow) * 0.65, 2) if day_ret >= 0 else round(abs(ret_flow) * 0.45, 2),
                        hotmoney_net_rmb=hm_flow,
                        institutional_net_rmb=inst_flow,
                        retail_net_rmb=ret_flow,
                        user_net_rmb=0.0,
                    )
                )
        except Exception:
            pass
        self._seat_flows.clear()
        self._seat_meta.clear()
        self.radar_events.clear()
        self._radar_cooldown.clear()
        for k in self._capflow:
            self._capflow[k] = [0.0, 0.0]
        self._capflow_curve.clear()

        new_pc = from_cents(self.last_price_cents)
        ld, lu = calc_price_limits(new_pc, self.meta.limit_pct)
        self.meta.prev_close = new_pc
        self.meta.limit_down = ld
        self.meta.limit_up = lu
        self.book.update_limits(ld, lu)
        # Overnight popularity carryover BEFORE computing next-day gap
        base_att = self._base_attention_score()
        self.attention_score = round(base_att + max(0.0, self.attention_score - base_att) * 0.45, 2)
        self.visibility_stage, self.visibility_label = self._visibility_stage_for(self.attention_score)
        self._last_notified_stage = self.visibility_stage
        self.retail_fomo_sentiment = round(self.retail_fomo_sentiment * 0.35, 3)
        self.retail_entry_rate_mult = round(max(1.0, 1.0 + (self.retail_entry_rate_mult - 1.0) * 0.35), 2)
        self.retail_bid_expansion_mult = 1.0

        # Apply authentic Next-Day Opening Auction Premium / Nuclear Gap for Yesterday Limit-Up / Broken-Board / Limit-Down,
        # or realistic Main-Force Campaign opening gap when advancing full multi-day simulations!
        open_gap_pct = self._opening_gap_target_pct()
        if open_gap_pct == 0.0 and complete_unfinished_day and abs(self.kline_campaign.today_script.open_gap_pct) >= 0.0015:
            open_gap_pct = self.kline_campaign.today_script.open_gap_pct
        if abs(open_gap_pct) >= 0.0015:
            gap_p = max(ld, min(lu, round_price(new_pc * (1.0 + open_gap_pct))))
            gap_c = to_cents(gap_p)
            self.last_price_cents = gap_c
            self.fair_value = float(gap_c)
            open_px_f = gap_p
        else:
            gap_c = self.last_price_cents
            open_px_f = new_pc

        self.open_price_cents = gap_c
        self.high_price_cents = gap_c
        self.low_price_cents = gap_c
        self.total_volume_shares = 0
        self.total_turnover = 0.0
        self._bootstrap_turnover_offset = 0.0
        self.outer_lots = 0
        self.inner_lots = 0
        self.scenario = ScenarioType.NORMAL
        self.scenario_ticks_left = 0
        self.momentum = 0.0
        self._vol_log_state = round(self._vol_log_state * 0.45, 4)
        self._close_moc_dir = 0
        self._pre_close_auction_cents = 0
        self._user_bait_mode = None
        self._resonance_dir = 0
        self._resonance_ticks = 0
        # Full overnight reset of intraday microstructure state so multi-day `+5d/+10d` price shifts NEVER collide
        # with stale prior-day tactical anchors, liquidity vacuums, Hawkes bursts, or prior-day 1m return windows!
        self._tactical_play_type = "NONE"
        self._tactical_play_ticks = 0
        self._tactical_play_total = 0
        self._tactical_cooldown_ticks = 0
        self._tactical_phase = "IDLE"
        self._tactical_manual = False
        self._tactical_anchor_cents = gap_c
        self._tactical_iceberg_id = None
        self._spoof_entry_id = None
        self._spoof_ttl = 0
        self._hawkes_intensity = 1.0
        self.ask_vacuum_sec = 0.0
        self.bid_vacuum_sec = 0.0
        self.ask_vacuum_floor_cents = self.book.limit_down_cents
        self.bid_vacuum_ceiling_cents = self.book.limit_up_cents
        self.mm_shock_cooldown = 0.0
        self._sim_min_returns.clear()
        self._sim_min_volumes.clear()
        self._sim_min_uvols.clear()
        self._ofi_obs_buf.clear()
        self.whale_regime = STAGE_TO_WHALE_REGIME.get(self.kline_campaign.stage, "RANGE_BATTLE")
        if self.prev_day_board_outcome == "LIMIT_UP_SEALED":
            self._set_game_event("昨日涨停溢价高开", f"🔥 昨日涨停封死发酵！今日竞价溢价高开 {open_gap_pct * 100:+.2f}%（开盘 ¥{open_px_f:.2f}）", ttl=20.0)
        elif self.prev_day_board_outcome == "BROKEN_BOARD":
            self._set_game_event("昨日炸板核按钮低开", f"💣 昨日炸板套牢盘计提！今日竞价核按钮低开 {open_gap_pct * 100:+.2f}%（开盘 ¥{open_px_f:.2f}）", ttl=20.0)
        elif self.prev_day_board_outcome == "LIMIT_DOWN":
            self._set_game_event("昨日跌停延续低开", f"📉 昨日跌停恐慌延续！今日竞价低开 {open_gap_pct * 100:+.2f}%（开盘 ¥{open_px_f:.2f}）", ttl=20.0)
        else:
            self.last_game_event = ""
            self.market_regime = CAMPAIGN_STAGE_LABELS.get(self.kline_campaign.stage, WHALE_REGIME_LABELS["RANGE_BATTLE"])
        self._recent_price_tape.clear()
        self.ticks.clear()
        self._seal_trace.clear()
        self._sim_trade_signs.clear()
        self._sim_elapsed_sec = 0.0
        if not start_in_auction:
            open_lots = max(1, self._base_level_lots() // 3)
            self.tick_seq += 1
            self.ticks.appendleft(
                TickTrade(
                    seq=self.tick_seq,
                    symbol=self.meta.symbol,
                    time_str="09:25:00",
                    timestamp=time.time(),
                    price=open_px_f,
                    quantity=open_lots * 100,
                    lots=open_lots,
                    side="B" if open_px_f >= new_pc else "S",
                    is_big=(open_lots * 100 * open_px_f >= 500_000.0),
                    event_tag="集合竞价开盘",
                )
            )
        self.intraday = [
            IntradayPoint(time_str="09:30", price=open_px_f, avg_price=open_px_f, volume_lots=0, turnover=0.0)
        ]
        base_d = self.sim_clock.date()
        for tail_src in (self.klines_1d, self._sim_daily_bars):
            if tail_src:
                try:
                    t_d = datetime.strptime(tail_src[-1].time[:10], "%Y-%m-%d").date()
                    if t_d > base_d:
                        base_d = t_d
                except Exception:
                    pass
        nxt_d = base_d + timedelta(days=1)
        while nxt_d.weekday() >= 5:
            nxt_d += timedelta(days=1)
        if start_in_auction:
            self.sim_clock = datetime(nxt_d.year, nxt_d.month, nxt_d.day, 9, 15, 0, tzinfo=CST)
            self._last_bar_minute = 15
            self._last_roll_close = open_px_f
            self._last_roll_date = nxt_d.strftime("%Y-%m-%d")
            if len(self._sim_min_series) >= 13:
                self._prev_day_sim_min_series = list(self._sim_min_series)
            self._sim_min_series.clear()
            if len(self._sim_regime_bars) >= 12:
                self._prev_day_sim_regime_bars = list(self._sim_regime_bars)
            self._sim_regime_bars.clear()
            self._bar_vol_lots = 0
            self._bar_turnover = 0.0
            self._minute_activity_mult = 1.0
            self._sim_session_bars_1m = [
                KlineBar(
                    time=self.sim_clock.strftime("%Y-%m-%d 09:30"),
                    open=open_px_f,
                    high=open_px_f,
                    low=open_px_f,
                    close=open_px_f,
                    volume_lots=0,
                    turnover=0.0,
                )
            ]
            next_day_str = nxt_d.strftime("%Y-%m-%d")
            nxt_bar = KlineBar(
                time=next_day_str,
                open=open_px_f,
                high=open_px_f,
                low=open_px_f,
                close=open_px_f,
                volume_lots=0,
                turnover=0.0,
            )
            if not self._sim_daily_bars or next_day_str > self._sim_daily_bars[-1].time:
                self._sim_daily_bars.append(nxt_bar)
            else:
                self._sim_daily_bars[-1] = nxt_bar
            if not self.klines_1d or next_day_str > self.klines_1d[-1].time:
                self.klines_1d.append(nxt_bar.model_copy())
            else:
                self.klines_1d[-1] = nxt_bar.model_copy()
            # Seed authentic 09:15-09:20 opening call auction centered at expected gap price with spoof walls!
            self._seed_call_auction_book(center_cents=gap_c, is_open_auction=True)
            return

        self.sim_clock = datetime(nxt_d.year, nxt_d.month, nxt_d.day, 9, 30, 0, tzinfo=CST)
        self._last_bar_minute = 30
        # Re-anchor minute-bar roll tracker to new day's opening price & date so multi-day `+5日/+20日` jumps
        # NEVER leak overnight gaps into 1-minute stylized-facts returns or cross-stock aligned minute series!
        self._last_roll_close = open_px_f
        self._last_roll_date = nxt_d.strftime("%Y-%m-%d")
        if len(self._sim_min_series) >= 13:
            self._prev_day_sim_min_series = list(self._sim_min_series)
        self._sim_min_series.clear()
        if len(self._sim_regime_bars) >= 12:
            self._prev_day_sim_regime_bars = list(self._sim_regime_bars)
        self._sim_regime_bars.clear()
        self._bar_vol_lots = 0
        self._bar_turnover = 0.0
        self._minute_activity_mult = 1.0
        self._sim_session_bars_1m = [
            KlineBar(
                time=self.sim_clock.strftime("%Y-%m-%d %H:%M"),
                open=open_px_f,
                high=open_px_f,
                low=open_px_f,
                close=open_px_f,
                volume_lots=0,
                turnover=0.0,
            )
        ]
        next_day_str = nxt_d.strftime("%Y-%m-%d")
        nxt_bar = KlineBar(
            time=next_day_str,
            open=open_px_f,
            high=open_px_f,
            low=open_px_f,
            close=open_px_f,
            volume_lots=0,
            turnover=0.0,
        )
        if not self._sim_daily_bars or next_day_str > self._sim_daily_bars[-1].time:
            self._sim_daily_bars.append(nxt_bar)
        else:
            self._sim_daily_bars[-1] = nxt_bar
        if not self.klines_1d or next_day_str > self.klines_1d[-1].time:
            self.klines_1d.append(nxt_bar.model_copy())
        else:
            self.klines_1d[-1] = nxt_bar.model_copy()
        self._seed_orderbook()

    def snapshot(self) -> OrderBookSnapshot:
        phase = self.session_phase
        can_cancel = can_cancel_in_phase(phase)
        asks, bids = self.book.get_levels(levels=10)
        total_ask = sum(l.volume for l in asks)
        total_bid = sum(l.volume for l in bids)
        weibi = round(((total_bid - total_ask) / (total_bid + total_ask)) * 100.0, 2) if (total_bid + total_ask) > 0 else 0.0
        weicha = (total_bid - total_ask) // 100

        lp = from_cents(self.last_price_cents)
        pc = self.meta.prev_close
        chg = round(lp - pc, 2)
        chg_pct = round((chg / pc) * 100.0, 2) if pc > 0 else 0.0
        avg_p = round_price(self.total_turnover / self.total_volume_shares) if self.total_volume_shares > 0 else lp
        hi = from_cents(self.high_price_cents)
        lo = from_cents(self.low_price_cents)
        amp = round(((hi - lo) / pc) * 100.0, 2) if pc > 0 else 0.0

        best_ask = asks[0].price if asks else None
        best_bid = bids[0].price if bids else None
        spread = round(best_ask - best_bid, 2) if (best_ask and best_bid and best_ask > best_bid) else 0.0
        mid = (best_ask + best_bid) / 2.0 if (best_ask and best_bid) else lp
        spread_bps = round((spread / mid) * 10_000.0, 2) if mid > 0 else 0.0

        is_lim_up = (
            len(asks) == 0
            and not is_call_auction_phase(phase)
            and self.last_price_cents >= self.book.limit_up_cents
        )
        is_lim_down = (
            len(bids) == 0
            and not is_call_auction_phase(phase)
            and self.last_price_cents <= self.book.limit_down_cents
        )

        seal_lots = 0
        seal_amt = 0.0
        if is_lim_up and bids:
            seal_lots = bids[0].lots
            seal_amt = round(bids[0].volume * bids[0].price, 2)
        elif is_lim_down and asks:
            seal_lots = asks[0].lots
            seal_amt = round(asks[0].volume * asks[0].price, 2)

        eff_limit_up = from_cents(self.book.limit_up_cents)
        eff_limit_down = from_cents(self.book.limit_down_cents)

        sell_cage_min, buy_cage_max = calc_price_cage(
            Side.BUY, best_ask, best_bid, lp, pc, eff_limit_down, eff_limit_up
        )

        call_auc = None
        if is_call_auction_phase(phase):
            ref_c = to_cents(pc) if phase != SessionPhase.CLOSE_AUCTION_LOCKED else self.last_price_cents
            call_auc = compute_call_auction_equilibrium(self.book, ref_c, phase, can_cancel=can_cancel)
            auc_lbl, auc_ramp = self._auction_stage_and_ramp(phase)
            call_auc.spoof_wall_active = bool(self._auction_spoof_ids)
            call_auc.spoof_pulled = bool(self._auction_spoof_pulled)
            call_auc.spoof_wall_lots = int(self._auction_spoof_lots) if (self._auction_spoof_ids or self._auction_spoof_pulled) else 0
            call_auc.spoof_wall_side = (
                "BUY" if self._auction_spoof_dir > 0 else ("SELL" if self._auction_spoof_dir < 0 else "NONE")
            )
            call_auc.auction_stage_label = auc_lbl
            call_auc.commitment_ramp_mult = round(auc_ramp, 2)
            cur_sec = self.sim_clock.hour * 3600 + self.sim_clock.minute * 60 + self.sim_clock.second
            if phase == SessionPhase.OPEN_AUCTION_CANCEL:
                call_auc.seconds_to_lock = max(0, 9 * 3600 + 20 * 60 - cur_sec)
            elif phase == SessionPhase.OPEN_AUCTION_LOCKED:
                call_auc.seconds_to_lock = max(0, 9 * 3600 + 25 * 60 - cur_sec)
            elif phase == SessionPhase.CLOSE_AUCTION_LOCKED:
                call_auc.seconds_to_lock = max(0, 15 * 3600 - cur_sec)
            if pc > 0 and call_auc.ref_price > 0:
                call_auc.indicative_change_pct = round(((call_auc.ref_price - pc) / pc) * 100.0, 2)
            call_auc.trace = list(self._auction_trace)

        ask_exhausted = (not is_call_auction_phase(phase)) and (
            len(asks) == 0 or (self.ask_vacuum_sec > 0 and self.ask_float_budget_shares <= 100)
        )
        bid_exhausted = (not is_call_auction_phase(phase)) and (
            len(bids) == 0 or (self.bid_vacuum_sec > 0 and self.bid_float_budget_shares <= 100)
        )
        ask_supply_pct = (
            0.0
            if (len(asks) == 0 or is_lim_up)
            else round(max(0.0, min(100.0, (self.ask_float_budget_shares / max(1, self.ask_supply_max_shares)) * 100.0)), 1)
        )
        bid_supply_pct = (
            0.0
            if (len(bids) == 0 or is_lim_down)
            else round(max(0.0, min(100.0, (self.bid_float_budget_shares / max(1, self.bid_supply_max_shares)) * 100.0)), 1)
        )

        val_scale = (lp / self._val_ref_price) if (self._val_ref_price > 0 and lp > 0) else 1.0
        dyn_pe = round(self._base_pe_ttm * val_scale, 2) if self._base_pe_ttm > 0 else 0.0
        dyn_pb = round(self._base_pb * val_scale, 2) if self._base_pb > 0 else 0.0
        dyn_mcap = round(self._base_mcap_yi * val_scale, 2) if self._base_mcap_yi > 0 else 0.0
        dyn_fcap = round(self._base_fcap_yi * val_scale, 2) if self._base_fcap_yi > 0 else 0.0

        eff_fcap_yi = dyn_fcap if dyn_fcap > 0 else float(self.meta.float_cap_yi or 0.0)
        if eff_fcap_yi > 0:
            calc_turnover_rate = round(min(99.0, (self.total_turnover / (eff_fcap_yi * 1e8)) * 100.0), 2)
        else:
            calc_turnover_rate = round(min(99.0, (self.total_volume_shares / 100.0) / max(1000.0, self._base_level_lots() * 200.0)), 2)

        # Authentic live volume_ratio (量比):
        # Strictly exclude carried-over prior-session bootstrap turnover (`_bootstrap_turnover_offset`)
        # and normalize by the empirical A-share cumulative U-curve fraction instead of linear time,
        # so early-morning 09:30-10:00 sessions never falsely clamp every stock at 18.0x!
        u_base = self._stock_intraday_mult(self.sim_clock.hour, self.sim_clock.minute)
        s_turn_pct, s_float_pct, s_lbl = self._limit_up_seal_metrics()
        base_adv5 = self._adv_5d_rmb if self._adv_5d_rmb > 0 else self._effective_daily_turnover_rmb()
        cum_frac = max(
            0.025,
            cumulative_intraday_volume_frac(self.sim_clock.hour, self.sim_clock.minute, self.sim_clock.second),
        )
        session_turn = max(0.0, self.total_turnover - self._bootstrap_turnover_offset)
        expected_turn_so_far = max(1_000_000.0, base_adv5 * cum_frac)
        raw_pace_vr = session_turn / expected_turn_so_far
        if self._bootstrap_turnover_offset > 0.0 and cum_frac < 0.14:
            ramp_w = min(1.0, max(0.0, (cum_frac - 0.025) / 0.115))
            anchor_vr = max(0.45, min(6.0, float(self._live_volume_ratio or 1.0)))
            pace_vr = ramp_w * raw_pace_vr + (1.0 - ramp_w) * anchor_vr
        else:
            pace_vr = raw_pace_vr
        live_vr = round(max(0.25, min(18.0, 0.55 * pace_vr + 0.45 * (u_base * (0.4 + 0.6 * self.retail_entry_rate_mult)))), 2)

        # Limit-Up/Down FIFO Queue Fill-Probability & Trading Advice Estimator (排板成交概率实时评估)
        lim_q_prob: Optional[float] = None
        lim_q_adv = ""
        if is_lim_up or is_lim_down:
            lim_c = self.book.limit_up_cents if is_lim_up else self.book.limit_down_cents
            q_side = Side.BUY if is_lim_up else Side.SELL
            lvl_lim = (self.book.bids if q_side == Side.BUY else self.book.asks).get(lim_c)
            user_ahead_shares = None
            if lvl_lim:
                cum_s = 0
                for ent in lvl_lim.queue:
                    if ent.owner == "USER":
                        user_ahead_shares = cum_s
                        break
                    cum_s += ent.remaining_qty
            # Base fill probability from seal-to-turnover ratio & board state (weak seal / broken history = higher fill chance!)
            turn_ratio = max(0.5, s_turn_pct)
            if user_ahead_shares is not None:
                ahead_rmb = user_ahead_shares * from_cents(lim_c)
                adv_min_rmb = max(100_000.0, self._effective_daily_turnover_rmb() / 240.0)
                mins_to_clear = ahead_rmb / max(100_000.0, adv_min_rmb * (1.8 if s_lbl == "弱封易炸" else 0.75))
                raw_p = 92.0 * math.exp(-mins_to_clear / (28.0 if s_lbl == "弱封易炸" else 14.0))
                if self.broken_board_count > 0:
                    raw_p = min(95.0, raw_p * 1.25)
                lim_q_prob = round(max(2.0, min(95.0, raw_p)), 1)
                tier_txt = "前排高概率成交" if lim_q_prob >= 60 else ("中排博弈·需放量分歧" if lim_q_prob >= 25 else "后排铁板·排队极难成交")
                lim_q_adv = f"我方排位前 {user_ahead_shares // 100}手 · 预计成交概率 {lim_q_prob:.0f}%（{tier_txt}）"
            else:
                base_p = 68.0 if turn_ratio < 6.0 else (32.0 if turn_ratio < 18.0 else 8.0)
                if self.broken_board_count > 0:
                    base_p = min(85.0, base_p * 1.35)
                lim_q_prob = round(base_p, 1)
                lim_q_adv = f"{s_lbl or '封板'} (封成比 {s_turn_pct:.1f}%) · 新排板预计成交率 ~{lim_q_prob:.0f}%"

        return OrderBookSnapshot(
            symbol=self.meta.symbol,
            mode=MarketMode.SIM,
            timestamp=time.time(),
            sim_time_str=self.sim_time_str,
            session_phase=phase,
            can_cancel_now=can_cancel,
            last_price=lp,
            prev_close=pc,
            open_price=from_cents(self.open_price_cents),
            high_price=hi,
            low_price=lo,
            avg_price=avg_p,
            change=chg,
            change_pct=chg_pct,
            limit_up=eff_limit_up,
            limit_down=eff_limit_down,
            is_limit_up=is_lim_up,
            is_limit_down=is_lim_down,
            seal_amount_yuan=seal_amt,
            seal_lots=seal_lots,
            buy_cage_max=buy_cage_max,
            sell_cage_min=sell_cage_min,
            total_volume_shares=self.total_volume_shares,
            total_volume_lots=self.total_volume_shares // 100,
            total_turnover=self.total_turnover,
            outer_lots=self.outer_lots,
            inner_lots=self.inner_lots,
            turnover_rate=calc_turnover_rate,
            volume_ratio=live_vr,
            amplitude_pct=amp,
            pe_ttm=dyn_pe,
            pb=dyn_pb,
            market_cap_yi=dyn_mcap,
            float_cap_yi=dyn_fcap,
            asks=asks,
            bids=bids,
            ask1_queue=self.book.get_top_queue_orders(Side.SELL, limit=14),
            bid1_queue=self.book.get_top_queue_orders(Side.BUY, limit=14),
            call_auction=call_auc,
            total_ask_volume=total_ask,
            total_bid_volume=total_bid,
            weibi_pct=weibi,
            weicha_lots=weicha,
            spread=spread,
            spread_bps=spread_bps,
            market_status=phase.value,
            liquidity_profile=self.liquidity_profile,
            scenario=self.scenario,
            ask_exhausted=ask_exhausted,
            bid_exhausted=bid_exhausted,
            ask_supply_pct=ask_supply_pct,
            bid_supply_pct=bid_supply_pct,
            market_regime=self.market_regime,
            last_game_event=self.last_game_event,
            attention_score=self.attention_score,
            visibility_stage=self.visibility_stage,
            visibility_label=self.visibility_label,
            retail_entry_rate_mult=self.retail_entry_rate_mult,
            retail_fomo_sentiment=self.retail_fomo_sentiment,
            effective_trades_per_min=round(self._calibrated_trades_per_min * self.retail_entry_rate_mult, 2),
            ths_hot_rank=self._ths_hot_rank,
            overhead_chip_pressure=self.overhead_chip_pressure,
            chip_support_strength=self.chip_support_strength,
            seal_to_turnover_pct=s_turn_pct,
            seal_to_float_pct=s_float_pct,
            seal_strength_label=s_lbl,
            board_state=self.board_state,
            broken_board_count=self.broken_board_count,
            sector_contagion_boost=self.sector_contagion_boost,
            prev_day_board_outcome=self.prev_day_board_outcome,
            margin_crowding_score=self.margin_crowding_score,
            margin_crowding_label=self.margin_crowding_label,
            limit_queue_fill_prob_pct=lim_q_prob,
            limit_queue_advice=lim_q_adv,
            seal_delta_lots_per_min=round(self._seal_delta_lots_per_min, 1),
            seal_trace=list(self._seal_trace)[-24:],
        )

    def _record_seal_trace_sample(self) -> None:
        """Record live limit-up seal depth & withdrawal/addition momentum (lots/min) without touching self.rng."""
        lu_c = self.book.limit_up_cents
        ba_c = self.book.best_ask_cents()
        bb_c = self.book.best_bid_cents()
        is_sealed_now = (ba_c is None and bb_c == lu_c) or (self.last_price_cents >= lu_c and ba_c is None)
        seal_lv = self.book.bids.get(lu_c) if is_sealed_now else None
        s_lots = (seal_lv.visible_total_qty // 100) if seal_lv else 0
        lu_px = from_cents(lu_c)
        s_amt = round(s_lots * 100.0 * lu_px, 2)
        sim_sec = float(self.sim_clock.hour * 3600 + self.sim_clock.minute * 60 + self.sim_clock.second)
        prev_pt = self._seal_trace[-1] if self._seal_trace else None
        state_changed = prev_pt is None or prev_pt.board_state != self.board_state
        if not state_changed and abs(sim_sec - self._seal_trace_last_sec) < 1.5 and prev_pt and prev_pt.seal_lots == s_lots:
            return
        self._seal_trace_last_sec = sim_sec

        delta_pm = 0.0
        if self._seal_trace:
            ref_idx = max(0, len(self._seal_trace) - 5)
            ref_pt = self._seal_trace[ref_idx]
            steps_span = max(1, len(self._seal_trace) - ref_idx)
            # ~1.5-2.0s per sample -> scale to lots/min cleanly
            delta_pm = round(((s_lots - ref_pt.seal_lots) / max(1.0, steps_span * 1.5)) * 60.0, 1)
        self._seal_delta_lots_per_min = delta_pm

        ev_tag = ""
        if prev_pt is None and is_sealed_now:
            ev_tag = "首封涨停"
        elif prev_pt is not None and prev_pt.board_state in ("SEALED", "RESEALED") and not is_sealed_now:
            ev_tag = "炸板开板"
        elif prev_pt is not None and prev_pt.board_state == "BROKEN_BATTLE" and is_sealed_now:
            ev_tag = "二次回封"
        elif is_sealed_now and delta_pm >= max(30.0, s_lots * 0.15):
            ev_tag = "大单加封"
        elif is_sealed_now and delta_pm <= -max(30.0, s_lots * 0.15):
            ev_tag = "撤单松动"

        self._seal_trace.append(
            BoardSealTracePoint(
                time_str=self.sim_clock.strftime("%H:%M:%S"),
                price=from_cents(self.last_price_cents),
                seal_lots=s_lots,
                seal_amount_yuan=s_amt,
                delta_lots_per_min=delta_pm,
                board_state=self.board_state,
                event_tag=ev_tag,
            )
        )

    def get_board_seal_trace(self) -> dict[str, Any]:
        pts = list(self._seal_trace)
        peak_lots = max((p.seal_lots for p in pts), default=0)
        cur_lots = pts[-1].seal_lots if pts else 0
        delta_pm = self._seal_delta_lots_per_min
        if self.board_state in ("SEALED", "RESEALED"):
            risk_lbl = "撤单松动·警惕炸板" if delta_pm < -max(25.0, cur_lots * 0.12) else ("加封强化·铁板承接" if delta_pm > max(25.0, cur_lots * 0.12) else "封单平稳")
        elif self.board_state == "BROKEN_BATTLE":
            risk_lbl = f"第{max(1, self.broken_board_count)}次炸板分歧争夺中"
        else:
            risk_lbl = "未触发涨停封板"
        return {
            "symbol": self.meta.symbol,
            "name": self.meta.name,
            "board_state": self.board_state,
            "broken_board_count": self.broken_board_count,
            "limit_up_touched": self.limit_up_touched,
            "cur_seal_lots": cur_lots,
            "peak_seal_lots": peak_lots,
            "seal_delta_lots_per_min": round(delta_pm, 1),
            "risk_label": risk_lbl,
            "points": [p.model_dump() for p in pts],
        }

    def calibrate_margin_crowding(
        self,
        rz_balance_rmb: float = 0.0,
        rz_net_buy_rmb: float = 0.0,
        rz_float_ratio_pct: Optional[float] = None,
    ) -> tuple[float, str]:
        """
        Calibrate real A-share margin-financing crowding score (0..100) from real EastMoney 融资余额 / 融资净买入:
        - High financing-to-float (>5-8%) + heavy net margin buying raises crowding into hot/unwind-risk zones.
        - During sharp drops (<= -3.5%), high crowding triggers leveraged multi-kill-multi unwind bursts cleanly.
        """
        fcap_rmb = max(1e8, float(self._base_fcap_yi or self.meta.float_cap_yi or 50.0) * 1e8)
        adv_rmb = max(1e7, self._effective_daily_turnover_rmb())
        if rz_float_ratio_pct is not None and rz_float_ratio_pct > 0:
            fl_pct = float(rz_float_ratio_pct)
        elif rz_balance_rmb > 0:
            fl_pct = (float(rz_balance_rmb) / fcap_rmb) * 100.0
        else:
            fl_pct = 0.0
        net_adv_pct = (float(rz_net_buy_rmb) / adv_rmb) * 100.0 if adv_rmb > 0 else 0.0
        self._margin_rz_float_pct = round(max(0.0, min(40.0, fl_pct)), 3)
        self._margin_net_buy_adv_pct = round(max(-30.0, min(30.0, net_adv_pct)), 3)
        score = min(100.0, max(0.0, self._margin_rz_float_pct * 7.5 + max(0.0, self._margin_net_buy_adv_pct) * 4.5 + (8.0 if self._margin_net_buy_adv_pct > 2.5 else 0.0)))
        self.margin_crowding_score = round(score, 1)
        if self.margin_crowding_score >= 72.0:
            self.margin_crowding_label = "杠杆高拥挤·防踩踏"
        elif self.margin_crowding_score >= 48.0:
            self.margin_crowding_label = "融资偏热"
        else:
            self.margin_crowding_label = "正常"
        return self.margin_crowding_score, self.margin_crowding_label

    def apply_ex_right_dividend(
        self,
        cash_per_10: float,
        bonus_per_10: float,
    ) -> tuple[float, float, float]:
        """
        Authentic SSE/SZSE Ex-Right & Ex-Dividend Exchange Adjustment (除权除息基准价重算 + 前复权 K 线无缝衔接):
        P_ex = round_price((P_cur - cash_per_10 / 10) / (1 + bonus_per_10 / 10))
        - Recalculates prev_close, ±10%/20%/30% price limits, last_price, fair_value, and re-seeds the 10-level book.
        - Forward-adjusts (前复权) historical daily/intraday bars by exact `adj = P_ex / P_cur` & volume by `(1 + bonus/10)`
          so total portfolio value is conserved (minus dividend tax) and K-line charts have zero artificial cliff drops!
        - Stamps an on-chart `除权`/`除息` badge on the latest daily bar and re-syncs Main-Force K-line campaign MAs.
        """
        pre_p = max(0.02, from_cents(self.last_price_cents))
        div_per_sh = max(0.0, float(cash_per_10)) / 10.0
        bonus_ratio = max(0.0, float(bonus_per_10)) / 10.0
        ex_p = round_price(max(0.01, (pre_p - div_per_sh) / (1.0 + bonus_ratio)))
        adj = ex_p / pre_p
        vol_mult = 1.0 + bonus_ratio

        ld, lu = calc_price_limits(ex_p, self.meta.limit_pct)
        self.meta.prev_close = ex_p
        self.meta.limit_down = ld
        self.meta.limit_up = lu
        self.book.update_limits(ld, lu)

        ex_c = to_cents(ex_p)
        self.last_price_cents = ex_c
        self.open_price_cents = ex_c
        self.high_price_cents = ex_c
        self.low_price_cents = ex_c
        self.fair_value = float(ex_c)
        self._last_roll_close = ex_p
        self._last_roll_date = self.sim_clock.strftime("%Y-%m-%d")
        self._sim_min_series.clear()
        self._val_ref_price = ex_p

        def _adj_bar_list(bars: list[KlineBar]) -> None:
            for b in bars:
                b.open = round_price(max(0.01, b.open * adj))
                b.high = round_price(max(b.open, b.high * adj))
                b.low = round_price(max(0.01, min(b.open, b.low * adj)))
                b.close = round_price(max(0.01, b.close * adj))
                b.high = max(b.high, b.open, b.close)
                b.low = min(b.low, b.open, b.close)
                if vol_mult > 1.0001 and b.volume_lots > 0:
                    b.volume_lots = max(1, int(round(b.volume_lots * vol_mult)))

        _adj_bar_list(self.klines_1d)
        _adj_bar_list(self._sim_daily_bars)
        _adj_bar_list(self.klines_5m)
        _adj_bar_list(self.klines_15m)
        _adj_bar_list(self.klines_1m)
        _adj_bar_list(self._sim_session_bars_1m)
        for pt in self.intraday:
            pt.price = round_price(max(0.01, pt.price * adj))
            pt.avg_price = round_price(max(0.01, pt.avg_price * adj))
            if vol_mult > 1.0001 and pt.volume_lots > 0:
                pt.volume_lots = max(1, int(round(pt.volume_lots * vol_mult)))

        ev_tag = "除权" if bonus_per_10 > 0 else "除息"
        ev_det = f"每10股派¥{cash_per_10:.2f}送转{bonus_per_10:.1f}股 · 除权参考价 ¥{ex_p:.2f}（前复权无缝衔接）"
        if self._sim_daily_bars:
            self._sim_daily_bars[-1].event_tag = ev_tag
            self._sim_daily_bars[-1].event_detail = ev_det
        if self.klines_1d:
            self.klines_1d[-1].event_tag = ev_tag
            self.klines_1d[-1].event_detail = ev_det

        # Re-anchor Main-Force K-line campaign MAs/box/cost & re-seed 10-level book cleanly at ex_p
        all_d = self._all_daily_bars_for_campaign()
        if all_d:
            try:
                self.kline_campaign.sync_from_history(all_d, cap_tier=self._cap_tier())
            except Exception:
                pass
        self._seed_orderbook()
        self._set_game_event("除权除息重定价", f"💰 {self.meta.name} {ev_det}", ttl=16.0)
        return pre_p, ex_p, round(adj, 6)

    def apply_replay_frame(self, frame: dict) -> None:
        """Deterministically inject a recorded Level-2 snapshot + tick delta into this SimStockEngine."""
        lp = float(frame.get("last_price") or 0.0)
        if lp > 0:
            self.last_price_cents = to_cents(lp)
            self.fair_value = float(self.last_price_cents)
            if self.open_price_cents <= 0:
                self.open_price_cents = self.last_price_cents
            self.high_price_cents = max(self.high_price_cents, to_cents(float(frame.get("high_price") or lp)))
            lo_f = float(frame.get("low_price") or lp)
            if lo_f > 0:
                self.low_price_cents = min(self.low_price_cents, to_cents(lo_f))

        if frame.get("total_volume_shares") is not None:
            self.total_volume_shares = int(frame["total_volume_shares"])
        if frame.get("total_turnover") is not None:
            self.total_turnover = round(float(frame["total_turnover"]), 2)
        if frame.get("market_regime"):
            self.market_regime = str(frame["market_regime"])

        # Rebuild MKT liquidity cleanly to match recorded 10-level L2 book (preserving USER resting orders!)
        self.book.clear_market_orders()
        for pair in frame.get("asks") or []:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                p_c = to_cents(float(pair[0]))
                vol = int(pair[1])
                if vol >= 100:
                    self.book.add_passive_mkt_order(Side.SELL, p_c, vol, agent_type="REPLAY", allow_cross=True)
        for pair in frame.get("bids") or []:
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                p_c = to_cents(float(pair[0]))
                vol = int(pair[1])
                if vol >= 100:
                    self.book.add_passive_mkt_order(Side.BUY, p_c, vol, agent_type="REPLAY", allow_cross=True)

        # Replay recorded tape ticks
        for t in frame.get("new_ticks") or []:
            if not isinstance(t, dict):
                continue
            self.tick_seq += 1
            qty = int(t.get("quantity") or 0)
            self.ticks.appendleft(
                TickTrade(
                    seq=self.tick_seq,
                    symbol=self.meta.symbol,
                    time_str=str(t.get("time_str") or frame.get("sim_time_str") or self.sim_time_str),
                    timestamp=time.time(),
                    price=float(t.get("price") or lp),
                    quantity=qty,
                    lots=qty // 100,
                    side=str(t.get("side") or "N"),  # type: ignore[arg-type]
                    is_big=bool(t.get("is_big", False)),
                    involves_user=False,
                    event_tag=str(t.get("event_tag") or "L2回放"),
                )
            )

        # Sync sim_clock HH:MM:SS if present
        tstr = str(frame.get("sim_time_str") or "")
        if len(tstr) == 8 and tstr[2] == ":" and tstr[5] == ":":
            try:
                hh, mm, ss = int(tstr[0:2]), int(tstr[3:5]), int(tstr[6:8])
                self.sim_clock = self.sim_clock.replace(hour=hh, minute=mm, second=ss)
            except Exception:
                pass
        self._update_current_bars()
